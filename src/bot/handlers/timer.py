"""One persistent alternative-speed timer per server. Night mode uses qBittorrent's scheduler."""

from datetime import timedelta, datetime, timezone
from time import time
import asyncio
import logging

from aiogram import Router, F
from aiogram.types import InlineKeyboardMarkup

from src.bot.filters import HasRole
from src.bot.filters.callbacks import Menu
from src.bot.handlers.common import tr, button, _edit_or_send
from src.bot.handlers.intake import session
from src.fleet import marker, prefix
from src.settings.enums import UserRolesEnum
from src.utils import convert_speed


def deadline(now, mode):
    if mode == "morning":
        end = now.replace(hour=8, minute=0, second=0, microsecond=0)
        return (end if end > now else end + timedelta(days=1)).timestamp()
    return (now + timedelta(minutes=int(mode))).timestamp()


async def restore(settings, redis, now, force=False):
    key = marker(settings, "speed:until")
    until = await redis.get(key)
    if not until or not force and float(until) > now:
        return
    client = session(settings)
    prefs = await client.call("app_preferences")
    if not prefs.get("scheduler_enabled") and str(await client.call("transfer_speed_limits_mode")) == "1":
        await client.call("transfer_set_speed_limits_mode", intended_state=False)
    await redis.delete(key)


async def timers(settings, redis):
    while True:
        settings._timer_wake.clear()
        timeout = None
        try:
            if redis.persistent:
                async with settings._speed_lock:
                    until = await redis.get(marker(settings, "speed:until"))
                    if until:
                        timeout = float(until) - time()
                        if timeout <= 0:
                            await restore(settings, redis, time())
                            timeout = None
        except Exception as exc:
            logging.warning("Speed timer will retry: %s", type(exc).__name__)
            timeout = 30
        try:
            await asyncio.wait_for(settings._timer_wake.wait(), timeout=timeout)
        except TimeoutError:
            pass


def get_router():
    router = Router()

    @router.callback_query(F.data.startswith("timer:"), HasRole(UserRolesEnum.Administrator))
    async def control(callback_query, settings, redis):
        q = callback_query
        client = session(settings)
        key = marker(settings, "speed:until")
        op = q.data.split(":")[1]
        zone = timezone(timedelta(hours=settings.utc_offset))
        async with settings._speed_lock:
            until = await redis.get(key)
            pref = await client.call("app_preferences")
            schedule = pref.get("scheduler_enabled", False)
            enabled = str(await client.call("transfer_speed_limits_mode")) == "1"
            if op in {"30", "60", "morning"}:
                if not redis.persistent:
                    return await q.answer(tr("Для таймера нужен Redis", "Timer requires Redis"), show_alert=True)
                if schedule or enabled and not until:
                    return await q.answer(
                        tr(
                            "Сначала отключи расписание или ручной режим 🐢",
                            "Disable the schedule or manual limits first",
                        ),
                        show_alert=True,
                    )
                end = deadline(datetime.now(zone), op)
                await redis.set(key, str(end))
                settings._timer_wake.set()
                await client.call("transfer_set_speed_limits_mode", intended_state=True)
                until = end
            elif op == "off" and until:
                await restore(settings, redis, time(), force=True)
                settings._timer_wake.set()
                until = None
            elif op in {"night", "disable"} and not until:
                if op == "night" and schedule:
                    return await q.answer(tr("Расписание уже включено", "Schedule already enabled"))
                params = {"scheduler_enabled": op == "night"}
                if op == "night":
                    params.update(
                        schedule_from_hour=23,
                        schedule_from_min=0,
                        schedule_to_hour=8,
                        schedule_to_min=0,
                        scheduler_days=0,
                    )
                await client.call("app_set_preferences", prefs=params)
                pref = await client.call("app_preferences")
                schedule = pref.get("scheduler_enabled", False)
        text = prefix(settings) + tr("🐢 Альтернативные лимиты", "🐢 Alternative limits")
        for field, sign in [("alt_dl_limit", "⬇"), ("alt_up_limit", "⬆")]:
            value = pref.get(field, 0)
            text += f"\n{sign} " + (convert_speed(value) if value > 0 else "∞")
        text += "\n" + tr("Настрой их в разделе «Скорость».", "Set these under Speed.")
        rows = []
        if until:
            end = datetime.fromtimestamp(float(until), zone)
            text += tr("\nТаймер до ", "\nTimer until ") + f"{end:%H:%M} UTC{settings.utc_offset:+}"
            rows.append([button(tr("Вернуть обычную скорость", "Restore normal speed"), "timer:off")])
        elif schedule:
            text += (
                tr("\nРасписание клиента включено", "\nClient schedule enabled")
                + f" · {pref.get('schedule_from_hour', 0):02}:{pref.get('schedule_from_min', 0):02}–{pref.get('schedule_to_hour', 0):02}:{pref.get('schedule_to_min', 0):02}"
            )
            rows.append([button(tr("Отключить расписание", "Disable schedule"), "timer:disable")])
        elif op == "ask":
            text += tr(
                "\nЗаменить расписание клиента? Ежедневно с 23:00 до 08:00 по времени qBittorrent.",
                "\nReplace client schedule? Every day 23:00–08:00, qBittorrent time.",
            )
            rows.append(
                [button(tr("Включить", "Enable"), "timer:night"), button(tr("Отмена", "Cancel"), "timer:show")]
            )
        else:
            rows.append(
                [
                    button(tr("30 мин", "30 min"), "timer:30"),
                    button(tr("1 час", "1 hour"), "timer:60"),
                    button(tr("До 08:00", "Until 08:00"), "timer:morning"),
                ]
            )
            rows.append([button(tr("🌙 Ночное расписание", "🌙 Night schedule"), "timer:ask")])
        rows.append([button(tr("🏠 Меню", "🏠 Menu"), Menu())])
        await _edit_or_send(
            q.bot, q.from_user.id, q.message.message_id, text, InlineKeyboardMarkup(inline_keyboard=rows)
        )
        await q.answer()

    return router
