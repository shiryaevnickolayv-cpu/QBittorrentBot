import json
import logging
from datetime import datetime, timedelta, timezone
from html import escape

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup

from src.bot.filters import IsAuthorizedUser
from src.bot.filters.callbacks import Menu
from src.bot.handlers.common import button, tr, _edit_or_send
from src.fleet import prefix
from src.telemetry import incidents, pending, sample, totals
from src.utils import convert_size

log = logging.getLogger(__name__)
LABELS = {
    "disk": ("Мало места", "Low disk space"),
    "error": ("Ошибки раздач", "Torrent errors"),
    "idle": ("Нет прогресса", "Stalled downloads"),
    "only": ("Завершения только по подписке", "Watched completions only"),
    "daily": ("Сводка за день", "Daily report"),
}


def key(settings, name):
    return f"monitor:{getattr(settings, '_server_id', 'main')}:{name}"


def clock(settings):
    return datetime.now(timezone(timedelta(hours=settings.utc_offset)))


def report(history, today, ru):
    lines = ["📊 <b>" + ("Трафик" if ru else "Traffic") + "</b>"]
    for days, label in [
        (1, "Сегодня" if ru else "Today"),
        (7, "7 дн." if ru else "7 days"),
        (30, "30 дн." if ru else "30 days"),
    ]:
        count, down, up = totals(history, today, days)
        lines.append(f"\n{label} · {count}/{days}")
        lines.append(f"⬇️ {convert_size(down)}   ⬆️ {convert_size(up)}" if count else "—")
    lines.append("\n" + ("Указано число дней с наблюдениями." if ru else "Coverage shows observed days."))
    return "\n".join(lines)


async def read(redis, name):
    return json.loads(await redis.get(name) or "{}")


async def collect(bot, redis, settings, snap):
    now = clock(settings)
    history_key = key(settings, "history")
    history = await read(redis, history_key)
    sample(history, snap.server, now.date())
    active = incidents(
        history,
        snap,
        now.timestamp(),
        settings.free_gib,
        settings.stalled_minutes,
        max_gap=max(180, settings.polling.idle + 60),
    )
    await redis.set(history_key, json.dumps(history))
    for user in settings.users:
        if not user.notify:
            continue
        prefs = await read(redis, key(settings, f"prefs:{user.user_id}"))
        enabled = {k for k in LABELS if prefs.get(k)}
        if not enabled.difference({"only"}):
            continue
        delivery_key = key(settings, f"sent:{user.user_id}")
        delivery = await read(redis, delivery_key)
        sent = set(delivery.get("active", [])) & active.keys()
        fresh = pending(active, sent, enabled, user.notification_filter)
        ru = user.locale == "ru"
        lines = []
        for event, item in list(fresh.items())[:10]:
            kind = event.split(":")[0]
            detail = escape(item.name[:120]) if item else convert_size(snap.server["free_space_on_disk"])
            lines.append(f"⚠️ {LABELS[kind][0 if ru else 1]} · {detail}")
        if len(fresh) > 10:
            lines.append(f"+ {len(fresh) - 10}")
        today = now.date().isoformat()
        daily = "daily" in enabled and now.hour == settings.digest_hour and delivery.get("day") != today
        if daily:
            lines.append(report(history, now.date(), ru))
        if lines:
            try:
                await bot.send_message(user.user_id, prefix(settings) + "\n".join(lines))
            except Exception as exc:
                log.warning("Monitor delivery failed: %s", type(exc).__name__)
                continue
            sent.update(list(fresh)[:10])
            if daily:
                delivery["day"] = today
        if set(delivery.get("active", [])) != sent or daily:
            delivery["active"] = sorted(sent)
            await redis.set(delivery_key, json.dumps(delivery))


async def screen(settings, redis, user):
    prefs = await read(redis, key(settings, f"prefs:{user.user_id}"))
    text = prefix(settings) + report(
        await read(redis, key(settings, "history")), clock(settings).date(), user.locale == "ru"
    )
    rows = []
    if user.notify:
        for name, labels in LABELS.items():
            suffix = {
                "disk": f" < {settings.free_gib} " + tr("ГиБ", "GiB"),
                "idle": f" · {settings.stalled_minutes} " + tr("мин", "min"),
                "daily": f" · {settings.digest_hour:02}:00 UTC{settings.utc_offset:+}",
            }.get(name, "")
            rows.append([button(("✅ " if prefs.get(name) else "⬜ ") + tr(*labels) + suffix, "alerts:" + name)])
    else:
        text += tr("\nУведомления отключены в конфигурации.", "\nNotifications disabled in configuration.")
    rows.append([button(tr("🏠 Меню", "🏠 Menu"), Menu())])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def get_router():
    router = Router()

    @router.message(Command("traffic"), IsAuthorizedUser())
    async def traffic(message, settings, redis, user):
        text, keyboard = await screen(settings, redis, user)
        await message.answer(text, reply_markup=keyboard)

    @router.callback_query(F.data.startswith("alerts:"))
    async def toggle(callback_query, settings, redis, user, bot):
        name = callback_query.data.split(":", 1)[1]
        if name in LABELS and user.notify:
            pref_key = key(settings, f"prefs:{user.user_id}")
            prefs = await read(redis, pref_key)
            prefs[name] = not prefs.get(name)
            await redis.set(pref_key, json.dumps(prefs))
        text, keyboard = await screen(settings, redis, user)
        await _edit_or_send(bot, user.user_id, callback_query.message.message_id, text, keyboard)
        await callback_query.answer()

    return router
