import asyncio
from html import escape
from secrets import token_hex
from time import time

import qbittorrentapi
from aiogram import F, Router
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup

from src.bot.dialog import begin
from src.bot.handlers.file_ui import picker, update_picker, range_hint
from src.file_selection import select_files
from qbittorrentapi.exceptions import APIError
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
        self.api = qbittorrentapi.Client(
            **settings.client.connection_string, REQUESTS_ARGS={"timeout": (3.05, 15)}
        )

    async def call(self, method, **kwargs):
        async with self.lock:
            return await asyncio.to_thread(getattr(self.api, method), **kwargs)


def session(settings):
    if settings._intake is None:
        settings._intake = Session(settings)
    return settings._intake


MAX_BATCH = 10


def pack(d):
    """Keep a single copy of each draft in the per-user FSM."""
    items = list(d.get("batch", [None]))
    items[d.get("pos", 0)] = {k: v for k, v in d.items() if k not in {"batch", "pos", "message_id", "token"}}
    return items


def focus(items, pos, mid=None):
    item = items[pos]
    items[pos] = None
    return dict(item, batch=items, pos=pos, message_id=mid, token=token_hex(6))


def forecast(settings, default_path):
    source = getattr(settings, "_sync", None)
    if not source or not default_path:
        return None
    snap = source.snapshot
    free = snap.server.get("free_space_on_disk")
    if free is None or free < 0:
        return None
    remaining = 0
    for t in snap.torrents.values():
        if t.progress >= 1:
            continue
        if not t.save_path or t.amount_left is None or t.amount_left < 0:
            return None
        if (
            t.save_path.rstrip("/\\") != default_path
            or t.download_path
            and t.download_path.rstrip("/\\") != default_path
        ):
            return None
        remaining += t.amount_left
    return free - remaining


async def prepare(message, state, settings, category, *, path=None, rss_source=None):
    existing = await state.get_data() if await state.get_state() == Intake.active.state else {}
    items = pack(existing) if existing and existing.get("expires", 0) > time() else []
    inputs = [rss_source] if rss_source else ([None] if path else (message.text or "").split())
    if not inputs or not path and not rss_source and not all(valid_magnet(s) for s in inputs):
        return await message.reply(
            tr("Пришли Magnet-ссылки через пробел или с новой строки.", "Send one or more Magnet links.")
        )
    if len(inputs) + len(items) > MAX_BATCH:
        return await message.reply(tr("До 10 раздач за один раз.", "Up to 10 torrents per batch."))
    client = session(settings)
    incoming = []
    for source in inputs:
        d = dict(category=category, expires=time() + 900, server=prefix(settings))
        if path:
            raw = await client.call("torrents_parse_metadata", torrent_files=path)
            if not raw:
                return await message.reply(tr("Файл не распознан", "Invalid torrent"))
            d.update(preview(raw[0]))
        else:
            raw = await client.call("torrents_fetch_metadata", source=source)
            if raw and raw.get("info"):
                d.update(preview(raw))
            else:
                d["source"] = source
        incoming.append(d)
    cats = await client.call("torrents_categories") or {}
    default = ""
    if getattr(settings, "_sync", None):
        try:
            pref = await client.call("app_preferences")
            if not pref.get("temp_path_enabled"):
                default = (pref.get("save_path") or "").rstrip("/\\")
        except APIError:
            pass
    reserve = forecast(settings, default)
    for d in incoming:
        d.update(categories=sorted(cats), reserve=reserve)
        apply_rules(settings, d)
    draft = focus(items + incoming, len(items))
    text, markup = render(draft)
    sent = await message.answer(text, reply_markup=markup)
    draft["message_id"] = sent.message_id
    await begin(state, Intake.active, **draft)


async def range_message(message, state, d, bot):
    try:
        select_files(d["files"], "range", message.text)
    except ValueError:
        return await message.reply(range_hint())
    d.update(mode="files", page=1)
    await state.set_data(d)
    await _edit_or_send(bot, message.from_user.id, d["message_id"], *render(d))


def ready(d):
    return not d.get("source") and d.get("expires", 0) > time() and selection(d["files"])[0] > 0


def render(d):
    def btn(label, action):
        return button(label, f"draft:{d['token']}:{action}")

    rows = []
    mode = d.get("mode", "main")
    batch = pack(d)
    if mode == "batch":
        text = tr("📦 Выбери раздачу для проверки", "📦 Choose a torrent to review")
        for i, item in enumerate(batch):
            status = "✅" if ready(item) else "⏳"
            rows.append([btn(f"{status} {i + 1} · " + item.get("title", "Magnet")[:48], f"choose:{i}")])
        if all(map(ready, batch)):
            rows.append([btn(tr("Добавить все", "Add all") + f" ({len(batch)})", "addall")])
        rows.append([btn(tr("‹ Назад", "‹ Back"), "main")])
    elif "source" in d:
        text = tr(
            "⏳ Получаем метаданные Magnet. Проверь через несколько секунд.",
            "⏳ Waiting for magnet metadata. Check again in a few seconds.",
        )
        rows.append([btn(tr("🔄 Проверить", "🔄 Check"), "retry")])
    else:
        files = d["files"]
        count, size = selection(files)
        text = (
            f"<b>{escape(d['title'][:400])}</b>\n"
            f"📦 {count}/{len(files)} · {convert_size(size)}\n"
            f"📂 {escape(d.get('category') or tr('Без категории', 'Uncategorized'))}"
        )
        if (
            not d.get("category")
            and d.get("reserve") is not None
            and all(x.get("files") and not x.get("category") for x in batch)
        ):
            left = d["reserve"] - sum(selection(x["files"])[1] for x in batch)
            label = (
                tr("⚠️ Может не хватить ", "⚠️ Potential shortage ")
                if left < 0
                else tr("💾 Останется ≈ ", "💾 Estimated free ")
            )
            text += "\n" + label + convert_size(abs(left)) + tr(" · папка по умолчанию", " · default path")
        if mode in {"files", "groups", "range"}:
            rows.extend(picker(d, btn))
            if mode == "range":
                text += "\n" + range_hint()
            rows.append([btn(tr("‹ Назад", "‹ Back"), "main")])
        elif mode == "categories":
            items = [None] + d["categories"]
            page_items, page, total = paginate(items, d.get("page", 1), 7)
            for i, item in enumerate(page_items, (page - 1) * 7):
                rows.append([btn(item or tr("Без категории", "Uncategorized"), f"cat:{i}")])
            if total > 1:
                rows.append(
                    [
                        btn("‹", f"page:{max(1, page - 1)}"),
                        btn(f"{page}/{total}", f"page:{page}"),
                        btn("›", f"page:{min(total, page + 1)}"),
                    ]
                )
            rows.append([btn(tr("‹ Назад", "‹ Back"), "main")])
        else:
            rows.append(
                [btn(tr("📁 Файлы", "📁 Files"), "files"), btn(tr("📂 Категория", "📂 Category"), "categories")]
            )
            for key, label in [
                ("stopped", tr("Добавить на паузе", "Add stopped")),
                ("top", tr("В начало очереди", "Top of queue")),
                ("sequential", tr("Последовательно", "Sequential")),
            ]:
                rows.append([btn(("✅ " if d.get(key) else "⬜ ") + label, key)])
            if count:
                rows.append([btn(tr("➕ Добавить", "➕ Add"), "confirm")])
    if len(batch) > 1 and mode != "batch":
        rows.append(
            [
                btn(tr("📦 Весь пакет", "📦 Review batch") + f" · {d['pos'] + 1}/{len(batch)}", "batch"),
                btn(tr("Убрать", "Remove"), "drop"),
            ]
        )
    rows.append([btn(tr("Отменить всё", "Cancel all") if len(batch) > 1 else tr("Отмена", "Cancel"), "cancel")])
    return d.get("server", "") + text, InlineKeyboardMarkup(inline_keyboard=rows)


QUEUE = {
    "up": "torrents_increase_priority",
    "down": "torrents_decrease_priority",
    "top": "torrents_top_priority",
    "bottom": "torrents_bottom_priority",
}


def get_router():
    router = Router()

    @router.callback_query(F.data.startswith("draft:"))
    async def change(callback_query, state, settings, user, bot):
        q = callback_query
        _, token, action, *args = q.data.split(":")
        d = await state.get_data()
        if (
            not user
            or user.role not in {Role.Manager, Role.Administrator}
            or await state.get_state() != Intake.active.state
            or d.get("token") != token
            or d.get("message_id") != q.message.message_id
        ):
            await q.answer(tr("Открой новый предпросмотр", "Start a new preview"), show_alert=True)
            return
        if time() > d.get("expires", 0) and len(pack(d)) == 1 and action != "cancel":
            await state.clear()
            await q.answer(
                tr("Время истекло. Отправь исходник заново.", "Expired. Send the source again."), show_alert=True
            )
            return
        client = session(settings)
        uid, mid = q.from_user.id, q.message.message_id
        if action == "cancel":
            await q.answer()
            await send_menu(bot, state, settings, uid, mid)
            return
        if action in {"batch", "main"}:
            d.update(mode=action, page=1)
        elif action == "choose" and args and args[0].isdecimal() and int(args[0]) < len(pack(d)):
            d = focus(pack(d), int(args[0]), mid)
            d["mode"] = "main"
        elif action == "drop" and len(pack(d)) > 1:
            items = pack(d)
            items.pop(d["pos"])
            d = focus(items, 0, mid)
        elif action in {"confirm", "addall"}:
            items = pack(d)
            indexes = list(range(len(items))) if action == "addall" and d.get("mode") == "batch" else [d["pos"]]
            if not all(ready(items[i]) for i in indexes):
                return await q.answer(
                    tr("Проверь файлы, метаданные и срок действия.", "Check files, metadata and expiry."),
                    show_alert=True,
                )
            await state.clear()
            await q.answer(tr("Проверяю…", "Checking…"))
            added = duplicates = 0
            failed = []
            seen = set()
            for i in indexes:
                item = items[i]
                try:
                    if item["key"] in seen or await client.call("torrents_info", torrent_hashes=item["key"]):
                        duplicates += 1
                        continue
                    if _added_ok(await client.call("torrents_add", **add_options(item))):
                        added += 1
                        seen.add(item["key"])
                        continue
                except APIError:
                    pass
                failed.append(i)
            keep = [item for i, item in enumerate(items) if i not in indexes or i in failed]
            summary = tr(
                f"Добавлено {added} · дубликатов {duplicates} · ошибок {len(failed)}",
                f"Added {added} · duplicates {duplicates} · failed {len(failed)}",
            )
            if keep:
                d = focus(keep, 0, mid)
                await begin(state, Intake.active, **d)
                text, markup = render(d)
                return await _edit_or_send(bot, uid, mid, summary + "\n\n" + text, markup)
            await bot.send_message(uid, summary)
            await send_menu(bot, state, settings, uid, mid)
            return
        elif action == "retry" and "source" in d:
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
        elif action == "cat" and args and args[0].isdecimal() and int(args[0]) <= len(d["categories"]):
            d.update(category=([None] + d["categories"])[int(args[0])], mode="main")
        else:
            try:
                update_picker(d, action, args)
            except (ValueError, IndexError):
                return await q.answer(tr("Нет подходящих файлов", "No matching files"))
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
        if (
            not user
            or user.role not in {Role.Manager, Role.Administrator}
            or not re.fullmatch("[0-9a-fA-F]{40}", key)
        ):
            await q.answer()
            return
        client = session(settings)
        if action in QUEUE:
            await client.call(QUEUE[action], torrent_hashes=key)
        info = await client.call("torrents_info", torrent_hashes=key)
        pos = info[0].get("priority", -1) if info else -1
        rows = []
        if pos > 0:
            rows = [
                [button(label, f"queue:{op}:{key}") for op, label in pair]
                for pair in ((("top", "⏫"), ("up", "⬆️")), (("down", "⬇️"), ("bottom", "⏬")))
            ]
        rows.append([button(tr("‹ Назад", "‹ Back"), TorrentInfo(torrent_hash=key))])
        text = (
            tr("Позиция в очереди", "Queue position") + f" · {pos}"
            if pos > 0
            else tr("Раздача вне очереди или очередь отключена.", "Not queued or queue disabled.")
        )
        await _edit_or_send(
            q.bot, q.from_user.id, q.message.message_id, text, InlineKeyboardMarkup(inline_keyboard=rows)
        )
        await q.answer()

    return router
