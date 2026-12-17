import asyncio
from html import escape
from secrets import token_hex
from time import time

import qbittorrentapi
from aiogram import F, Router
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup

from src.bot.dialog import begin
from src.bot.handlers.common import button, tr, send_menu, _edit_or_send
from src.client_manager.qbittorrent_manager.qbittorrent_manager import _added_ok
from src.fleet import apply_rules, prefix
from src.intake import add_options, preview, selection, valid_magnet
from src.settings.enums import UserRolesEnum as Role
from src.utils import convert_size, paginate


class Intake(StatesGroup):
    active = State()


class Session:
    def __init__(self, settings):
        self.lock = asyncio.Lock()
        self.api = qbittorrentapi.Client(**settings.client.connection_string,
                                       REQUESTS_ARGS={"timeout": (3.05, 15)})

    async def call(self, method, **kwargs):
        async with self.lock:
            return await asyncio.to_thread(getattr(self.api, method), **kwargs)


def session(settings):
    if settings._intake is None:
        settings._intake = Session(settings)
    return settings._intake


async def prepare(message, state, settings, category, *, path=None):
    client = session(settings)
    draft = dict(category=category, token=token_hex(6), expires=time() + 900)
    if path:
        raw = await client.call("torrents_parse_metadata", torrent_files=path)
        if not raw:
            await message.reply(tr("Файл не распознан", "Invalid file"))
            return
        draft.update(preview(raw[0]))
    else:
        source = (message.text or "").strip()
        if not valid_magnet(source):
            await message.reply(tr("Отправь одну Magnet-ссылку.", "Send one magnet link."))
            return
        raw = await client.call("torrents_fetch_metadata", source=source)
        if raw and raw.get("info"):
            draft.update(preview(raw))
        else:
            draft["source"] = source
    draft["categories"] = sorted(await client.call("torrents_categories") or {})
    draft["server"] = prefix(settings)
    apply_rules(settings, draft)
    text, markup = render(draft)
    sent = await message.answer(text, reply_markup=markup)
    await begin(state, Intake.active, message_id=sent.message_id, **draft)


def render(d):
    def btn(label, action):
        return button(label, f"draft:{d['token']}:{action}")

    rows = []
    mode = d.get("mode", "main")
    if "source" in d:
        text = tr("⏳ Получаем метаданные Magnet. Проверь через несколько секунд.",
                  "⏳ Waiting for magnet metadata. Check again in a few seconds.")
        rows.append([btn(tr("🔄 Проверить", "🔄 Check"), "retry")])
    else:
        files = d["files"]
        count, size = selection(files)
        text = (f"<b>{escape(d['title'][:400])}</b>\n"
                f"📦 {count}/{len(files)} · {convert_size(size)}\n"
                f"📂 {escape(d.get('category') or tr('Без категории', 'Uncategorized'))}")
        if mode in {"files", "categories"}:
            items = files if mode == "files" else [None] + d["categories"]
            page_items, page, total = paginate(items, d.get("page", 1), 7)
            for i, item in enumerate(page_items, (page - 1) * 7):
                if mode == "files":
                    mark = "✅" if item["priority"] else "⬜"
                    label = f"{mark} {i+1} · {item['path'][-36:]} · {convert_size(item['size'])}"
                    rows.append([btn(label, f"file:{i}")])
                else:
                    rows.append([btn(item or tr("Без категории", "Uncategorized"), f"cat:{i}")])
            if total > 1:
                rows.append([btn("‹", f"page:{max(1,page-1)}"), btn(f"{page}/{total}", f"page:{page}"),
                             btn("›", f"page:{min(total,page+1)}")])
            if mode == "files":
                rows.append([btn(tr("Все", "All"), "all"), btn(tr("Снять все", "None"), "none")])
            rows.append([btn(tr("‹ Назад", "‹ Back"), "main")])
        else:
            rows.append([btn(tr("📁 Файлы", "📁 Files"), "files"), btn(tr("📂 Категория", "📂 Category"), "categories")])
            for key, label in [("stopped", tr("Добавить на паузе", "Add stopped")),
                               ("top", tr("В начало очереди", "Top of queue")),
                               ("sequential", tr("Последовательно", "Sequential"))]:
                rows.append([btn(("✅ " if d.get(key) else "⬜ ") + label, key)])
            if count:
                rows.append([btn(tr("➕ Добавить", "➕ Add"), "confirm")])
    rows.append([btn(tr("Отмена", "Cancel"), "cancel")])
    return d.get("server", "") + text, InlineKeyboardMarkup(inline_keyboard=rows)


QUEUE = {"up": "torrents_increase_priority", "down": "torrents_decrease_priority",
         "top": "torrents_top_priority", "bottom": "torrents_bottom_priority"}


def get_router():
    router = Router()

    @router.callback_query(F.data.startswith("draft:"))
    async def change(callback_query, state, settings, user, bot):
        q = callback_query
        _, token, action, *args = q.data.split(":")
        d = await state.get_data()
        if (not user or user.role not in {Role.Manager, Role.Administrator}
                or await state.get_state() != Intake.active.state or d.get("token") != token
                or d.get("message_id") != q.message.message_id):
            await q.answer(tr("Открой новый предпросмотр", "Start a new preview"), show_alert=True)
            return
        if time() > d.get("expires", 0):
            await state.clear()
            await q.answer(tr("Время истекло. Отправь исходник заново.", "Expired. Send the source again."), show_alert=True)
            return
        client = session(settings)
        uid, mid = q.from_user.id, q.message.message_id
        if action == "cancel":
            await q.answer()
            await send_menu(bot, state, settings, uid, mid)
            return
        if action == "retry" and "source" in d:
            raw = await client.call("torrents_fetch_metadata", source=d["source"])
            if not raw or not raw.get("info"):
                await q.answer(tr("Метаданных пока нет", "Still waiting"))
                return
            d.update(preview(raw))
            d.pop("source")
            apply_rules(settings, d)
        elif "source" in d:
            await q.answer()
            return
        elif action in {"files", "categories", "main"}:
            d.update(mode=action, page=1)
        elif action in {"stopped", "top", "sequential"}:
            d[action] = not d.get(action)
        elif action in {"all", "none"}:
            for f in d["files"]:
                f["priority"] = int(action == "all")
        elif action in {"file", "cat", "page"} and args and args[0].isdecimal():
            i = int(args[0])
            if action == "page":
                d["page"] = i
            elif action == "file" and i < len(d["files"]):
                f = d["files"][i]
                f["priority"] = int(not f["priority"])
            elif action == "cat" and i <= len(d["categories"]):
                d.update(category=([None] + d["categories"])[i], mode="main")
        elif action == "confirm" and selection(d["files"])[0]:
            if await client.call("torrents_info", torrent_hashes=d["key"]):
                await q.answer(tr("Уже есть в списке", "Already in list"), show_alert=True)
                return
            await state.clear()
            result = await client.call("torrents_add", **add_options(d))
            if not _added_ok(result):
                await q.answer(tr("Не удалось добавить. Отправь исходник заново.", "Add failed. Send the source again."), show_alert=True)
                return
            await q.answer(tr("Добавлено", "Added"))
            await send_menu(bot, state, settings, uid, mid)
            return
        await state.set_data(d)
        text, markup = render(d)
        await _edit_or_send(bot, uid, mid, text, markup)
        await q.answer()

    @router.callback_query(F.data.startswith("queue:"))
    async def queue(callback_query, settings, user):
        import re
        from src.bot.filters.callbacks import TorrentInfo
        q = callback_query
        _, action, key = q.data.split(":")
        if not user or user.role not in {Role.Manager, Role.Administrator} or not re.fullmatch("[0-9a-fA-F]{40}", key):
            await q.answer()
            return
        client = session(settings)
        if action in QUEUE:
            await client.call(QUEUE[action], torrent_hashes=key)
        info = await client.call("torrents_info", torrent_hashes=key)
        pos = info[0].get("priority", -1) if info else -1
        rows = []
        if pos > 0:
            rows = [[button(label, f"queue:{op}:{key}") for op, label in pair] for pair in (
                (("top", "⏫"), ("up", "⬆️")), (("down", "⬇️"), ("bottom", "⏬")))]
        rows.append([button(tr("‹ Назад", "‹ Back"), TorrentInfo(torrent_hash=key))])
        text = (tr("Позиция в очереди", "Queue position") + f" · {pos}" if pos > 0
                else tr("Раздача вне очереди или очередь отключена.", "Not queued or queue disabled."))
        await _edit_or_send(q.bot, q.from_user.id, q.message.message_id, text, InlineKeyboardMarkup(inline_keyboard=rows))
        await q.answer()

    return router
