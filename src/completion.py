"""Per-server, bounded ledger of downloads, including pending deliveries."""

from html import escape
import json
import logging
from secrets import token_hex

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from src.bot.preferences import prefs
from src.fleet import marker, prefix, server_id
from src.settings.enums import UserRolesEnum
from src.utils import convert_size, convert_eta

log = logging.getLogger(__name__)


def stamp(t):
    return [t.added_on, t.completion_on]


def notice(t, settings, user, free, token):
    ru = user.locale == "ru"
    heading = "Загрузка завершена" if ru else "Download complete"
    lines = [
        prefix(settings) + f"✅ <b>{heading}</b>",
        escape(t.name[:500]),
        f"📦 {convert_size(max(0, t.size))}",
    ]
    if t.completion_on and t.added_on and t.completion_on > t.added_on > 0:
        lines.append("⏱ " + convert_eta(t.completion_on - t.added_on))
    if t.category:
        lines.append("📂 " + escape(t.category[:150]))
    if free is not None and free >= 0:
        lines.append(("💾 Свободно " if ru else "💾 Free ") + convert_size(free))

    def btn(label, op):
        return InlineKeyboardButton(text=label, callback_data=f"notice:{token}:{op}")

    rows = [[btn("Подробнее" if ru else "Details", "open"), btn("Файлы" if ru else "Files", "files")]]
    if user.role != UserRolesEnum.Reader and t.state in {"uploading", "forcedUP", "queuedUP", "stalledUP"}:
        rows.append([btn("⏸ Остановить" if ru else "⏸ Stop", "stop")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


class CompletionBook:
    def __init__(self):
        self.rows = None
        self.backend = None

    async def process(self, bot, redis, settings, completed, free=None):
        users = [u for u in settings.users if u.notify]
        if not users:
            return
        key = marker(settings, "completed:v2")
        backend = getattr(redis, "_client", redis)
        if self.rows is None or self.backend is not backend:
            raw = await redis.get(key)
            # Do not flood a new installation or a clean Redis with old downloads.
            self.rows = json.loads(raw) if raw else {t.hash: [stamp(t), []] for t in completed}
            self.backend = backend
            if not raw:
                await redis.set(key, json.dumps(self.rows))
                return
        next_rows = {}
        options = {}
        for t in completed:
            generation = stamp(t)
            old, pending = self.rows.get(t.hash, [None, []])
            if old == generation and not pending:
                next_rows[t.hash] = self.rows[t.hash]
                continue
            retry = []
            for u in users:
                if old == generation and u.user_id not in pending:
                    continue
                if u.notification_filter and t.category not in u.notification_filter:
                    continue
                if u.user_id not in options:
                    options[u.user_id] = await prefs(redis, settings, u.user_id)
                cfg = options[u.user_id]
                if cfg.get("only") and t.hash not in cfg.get("watch", []):
                    continue
                token = token_hex(9)
                data = [u.user_id, server_id(settings), t.hash, t.added_on]
                await redis.set(f"notice:{token}", json.dumps(data), ex=7 * 86400)
                text, markup = notice(t, settings, u, free, token)
                try:
                    await bot.send_message(u.user_id, text, reply_markup=markup)
                except Exception as exc:
                    retry.append(u.user_id)
                    log.warning("Completion delivery failed: %s", type(exc).__name__)
            next_rows[t.hash] = [generation, retry]
        if self.rows != next_rows:
            await redis.set(key, json.dumps(next_rows))
            self.rows = next_rows
