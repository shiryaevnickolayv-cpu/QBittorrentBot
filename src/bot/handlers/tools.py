import asyncio
from html import escape
import json
import logging
from urllib.parse import urlsplit

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardMarkup

from src.bot.filters.callbacks import TorrentInfo
from src.bot.handlers.callbacks.torrent_info import show_torrent_info
from src.bot.handlers.common import button, tr, _edit_or_send
from src.bot.handlers.file_ui import open_files
from src.bot.handlers.intake import session
from src.bot.preferences import prefs, save, toggle
from src.client_manager.live import snapshot
from src.fleet import server_id
from src.settings.enums import UserRolesEnum as Role
from src.utils import convert_speed

log = logging.getLogger(__name__)


async def refresh(q, settings, fleet, key):
    uid, mid = q.from_user.id, q.message.message_id
    try:
        # Use the same stream as the background poller. Never refresh faster than 15 s.
        for remaining in range(105, -1, -15):
            await asyncio.sleep(15)
            if fleet.current(uid, mid) is not settings:
                return
            snap = await snapshot(settings, max_age=12)
            if key not in snap.torrents:
                return
            try:
                await show_torrent_info(
                    q.bot, uid, mid, settings, key, current=snap.torrents[key], live=remaining > 0
                )
            except TelegramBadRequest as exc:
                if "message is not modified" not in exc.message.lower():
                    raise
    except Exception as exc:
        log.warning("Card refresh stopped: %s", type(exc).__name__)
    finally:
        if fleet.live.get(uid) is asyncio.current_task():
            fleet.live.pop(uid, None)


def diagnostics(info, trackers):
    names = {0: "⏸", 1: "⌛", 2: "✅", 3: "🔄", 4: "❌"}
    lines = [
        f"<b>{escape(info['name'][:240])}</b>",
        tr("Состояние", "State") + " · " + escape(info.get("state", "—")),
        tr("Сиды", "Seeds") + f" · {info.get('num_seeds', 0)} / {info.get('num_complete', '—')}",
    ]
    av = info.get("availability", -1)
    if av >= 0:
        lines.append(tr("Доступность", "Availability") + f" · {av:.2f}")
    hint = {
        "queuedDL": tr("Ожидает места в очереди.", "Waiting for a queue slot."),
        "stalledDL": tr("Нет обмена. Проверь сидов и трекеры.", "No traffic. Check seeds and trackers."),
        "missingFiles": tr("Проверь диск и путь к файлам.", "Check storage and paths."),
        "error": tr("Проверь место и права на запись.", "Check free space and write permissions."),
        "stoppedDL": tr("Загрузка остановлена.", "Download stopped."),
        "metaDL": tr("Ожидание метаданных от пиров.", "Waiting for metadata."),
    }
    if info.get("state") in hint:
        lines.append(hint[info["state"]])
    for t in trackers[:15]:
        url = t.get("url", "")
        try:
            host = urlsplit(url).hostname
        except ValueError:
            host = None
        if not host:
            host = next((x for x in ("DHT", "PeX", "LSD") if x in url), "—")
        lines.append(f"{names.get(t.get('status'), '·')} {escape(host[:80])} · {t.get('num_peers', 0)}")
    if len(trackers) > 15:
        lines.append(f"+ {len(trackers) - 15}")
    return "\n".join(lines)


def get_router():
    router = Router()

    @router.callback_query(F.data.startswith("notice:"))
    async def notice(callback_query, settings, state, redis, user):
        q = callback_query
        _, token, op = q.data.split(":")
        raw = await redis.get("notice:" + token)
        stale = tr("Открой раздачу через меню выбранного сервера", "Open via the selected server menu")
        if not raw:
            return await q.answer(stale, show_alert=True)
        uid, sid, key, added = json.loads(raw)
        if uid != user.user_id or sid != server_id(settings):
            return await q.answer(stale, show_alert=True)
        client = session(settings)
        items = await client.call("torrents_info", torrent_hashes=key)
        if not items or items[0].get("added_on") != added:
            return await q.answer(stale, show_alert=True)
        if op == "stop" and user.role in {Role.Manager, Role.Administrator}:
            if items[0]["state"] not in {"uploading", "forcedUP", "queuedUP", "stalledUP"}:
                return await q.answer(stale)
            await client.call("torrents_stop", torrent_hashes=key)
        if op == "files":
            return await open_files(q, state, settings, user, key)
        await show_torrent_info(q.bot, uid, q.message.message_id, settings, key)
        await q.answer()

    @router.callback_query(F.data.regexp(r"^tools:[a-z0-9]+:[0-9a-fA-F]{40}$"))
    async def tools(callback_query, user, settings, redis, fleet):
        q = callback_query
        _, op, key = q.data.split(":")
        uid, mid = user.user_id, q.message.message_id
        manage = user.role in {Role.Manager, Role.Administrator}
        if op in {"live", "end"}:
            await show_torrent_info(q.bot, uid, mid, settings, key, live=op == "live")
            if op == "live":
                fleet.live[uid] = asyncio.create_task(refresh(q, settings, fleet, key))
            return await q.answer()
        if not manage and op not in {"show", "diag", "favorites", "watch", "only"}:
            return await q.answer()
        client = session(settings)
        cfg = await prefs(redis, settings, uid)

        def btn(name, action):
            return button(name, f"tools:{action}:{key}")

        rows = []
        if op == "only" and user.notify:
            cfg["only"] = not cfg.get("only")
            await save(redis, settings, uid, cfg)
        if op in {"favorites", "watch"}:
            if op == "watch" and not user.notify:
                return await q.answer(
                    tr("Разреши уведомления в config.yml", "Enable notifications in config.yml"), show_alert=True
                )
            toggle(cfg, op, key)
            await save(redis, settings, uid, cfg)
        if op == "top":
            await client.call("torrents_top_priority", torrent_hashes=key)
        if op in {"announce", "check"}:
            await client.call(
                "torrents_reannounce" if op == "announce" else "torrents_recheck", torrent_hashes=key
            )
            op = "diag"
        if op.startswith(("dl", "ul")):
            direction = "download" if op.startswith("dl") else "upload"
            if op[2:] in {"0", "1", "2", "5", "10", "20", "50"}:
                limit = int(op[2:]) * 1024**2 or -1
                await client.call(f"torrents_set_{direction}_limit", limit=limit, torrent_hashes=key)
            op = "limits"
        if op in {"diag", "limits"}:
            items = await client.call("torrents_info", torrent_hashes=key)
            if not items:
                return await q.answer(tr("Нет раздачи", "Torrent not found"))
            info = items[0]
            if op == "diag":
                text = diagnostics(info, await client.call("torrents_trackers", torrent_hash=key))
                if manage:
                    rows.append(
                        [
                            btn(tr("Обновить трекеры", "Reannounce"), "announce"),
                            btn(tr("Перепроверить…", "Recheck…"), "ask"),
                        ]
                    )
            else:
                text = tr("Ограничения этой раздачи · МиБ/с", "Torrent limits · MiB/s")
                for name, icon in [("dl", "⬇"), ("ul", "⬆")]:
                    val = info.get(name + "_limit", -1)
                    text += f"\n{icon} " + (convert_speed(val) if val > 0 else "∞")
                    rows.append(
                        [btn(icon + (str(v) if v else "∞"), name + str(v)) for v in (1, 2, 5, 10, 20, 50, 0)]
                    )
            rows.append([btn(tr("‹ Назад", "‹ Back"), "show")])
        elif op == "ask":
            text = tr(
                "Перепроверить файлы? Проверка создаёт нагрузку на диск.",
                "Recheck files? This uses disk bandwidth.",
            )
            rows = [[btn(tr("Перепроверить", "Recheck"), "check"), btn(tr("Отмена", "Cancel"), "diag")]]
        else:
            text = tr("🛠 Инструменты раздачи", "🛠 Torrent tools")
            for name, ru, en in [
                ("favorites", "⭐ Избранное", "⭐ Favorites"),
                ("watch", "🔔 Следить", "🔔 Watch"),
            ]:
                rows.append([btn(("✓ " if key in cfg.get(name, []) else "") + tr(ru, en), name)])
            if user.notify:
                rows.append(
                    [
                        btn(
                            ("✅ " if cfg.get("only") else "⬜ ")
                            + tr("Оповещать только по подписке", "Watched completions only"),
                            "only",
                        )
                    ]
                )
            rows.append([btn(tr("🩺 Диагностика", "🩺 Diagnostics"), "diag")])
            if manage:
                rows.append(
                    [
                        btn(tr("🚀 Скачать первым", "🚀 Top of queue"), "top"),
                        btn(tr("Лимиты", "Limits"), "limits"),
                    ]
                )
        rows.append([button(tr("‹ К раздаче", "‹ Torrent"), TorrentInfo(torrent_hash=key))])
        await _edit_or_send(q.bot, uid, mid, text, InlineKeyboardMarkup(inline_keyboard=rows))
        await q.answer(tr("Запрошено начало очереди", "Requested top of queue") if op == "top" else None)

    return router
