from copy import deepcopy
from html import escape
from secrets import token_hex
from time import time

from aiogram import F, Router
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup

from src.bot.dialog import begin
from src.bot.filters import IsAuthorizedUser
from src.bot.filters.callbacks import TorrentInfo
from src.bot.handlers.common import _edit_or_send, button, tr
from src.file_selection import commit_files, folders, live_files, season, select_files
from src.intake import selection
from src.settings.enums import UserRolesEnum as Role
from src.utils import paginate, convert_size


class FileEdit(StatesGroup):
    active = State()


def groups(files):
    seasons = sorted({n for f in files if (n := season(f)) is not None})
    return [("season", n) for n in seasons] + [("folder", name) for name in folders(files)]


def picker(d, btn, live=False, can_edit=True):
    rows = []
    files = d["files"]
    mode = d.get("mode")
    if mode == "range":
        return [[btn(tr("‹ К файлам", "‹ Files"), "files")]]
    grouped = mode == "groups"
    items = groups(files) if grouped else files
    page_items, page, total = paginate(items, d.get("page", 1), 7)
    for i, f in enumerate(page_items, (page - 1) * 7):
        if grouped:
            kind, value = f
            name = tr("Сезон ", "Season ") + str(value) if kind == "season" else "📂 " + value[-48:]
            rows.append([btn(name, f"group:{i}")])
        else:
            mark = {0: "⬜", 1: "✅", 6: "🔼", 7: "⚡"}.get(f["priority"], "✅")
            progress = f" · {int(100 * f['progress'])}%" if live else ""
            label = f"{mark} {i + 1} · {f['path'][-36:]} · {convert_size(f['size'])}{progress}"
            rows.append([btn(label, f"file:{i}")])
    if total > 1:
        rows.append(
            [
                btn("‹", f"page:{max(1, page - 1)}"),
                btn(f"{page}/{total}", f"page:{page}"),
                btn("›", f"page:{min(total, page + 1)}"),
            ]
        )
    if grouped:
        rows.append([btn(tr("‹ К файлам", "‹ Files"), "files")])
    elif can_edit:
        rows += [
            [
                btn(tr("Все", "All"), "all"),
                btn(tr("Снять все", "Clear"), "none"),
                btn(tr("Номера", "Numbers"), "range"),
            ],
            [
                btn(tr("🎬 Только видео", "🎬 Video only"), "video"),
                btn(tr("Без сэмплов", "No samples"), "nosample"),
            ],
            [btn(tr("📂 Папка или сезон", "📂 Folder or season"), "groups")],
        ]
    return rows


def update_picker(d, action, args):
    files = d["files"]
    if action in {"files", "groups", "range"}:
        if action == "groups" and not groups(files):
            raise ValueError
        d.update(mode=action, page=1)
    elif action in {"all", "none", "video", "nosample"}:
        select_files(files, action)
    elif action in {"group", "file", "page"}:
        if not args or not args[0].isdecimal():
            raise ValueError
        i = int(args[0])
        if action == "page":
            d["page"] = i
        elif action == "group":
            select_files(files, *groups(files)[i])
            d.update(mode="files", page=1)
        else:
            f = files[i]
            if "original" in d:
                f["priority"] = {0: 1, 1: 6, 6: 7, 7: 0}.get(f["priority"], 1)
            else:
                f["priority"] = int(not f["priority"])
    else:
        raise ValueError


def range_hint():
    return tr(
        "Пришли номера файлов по списку, например 1-3, 5, 9-12. Выбор заменит текущий.",
        "Send file numbers, e.g. 1-3, 5, 9-12. This replaces your selection.",
    )


def render_live(d, can_edit):
    def btn(label, op):
        return button(label, f"edit:{d['token']}:{op}")

    count, size = selection(d["files"])
    text = f"📁 <b>{escape(d['title'][:300])}</b>\n{count}/{len(d['files'])} · {convert_size(size)}"
    if d["mode"] == "range":
        text += "\n" + range_hint()
    elif can_edit:
        text += "\n" + tr(
            "Нажимай для смены приоритета\n✅ обычный → 🔼 высокий → ⚡ максимум → ⬜ пропустить",
            "Tap to cycle\n✅ normal → 🔼 high → ⚡ maximum → ⬜ skip",
        )
    rows = picker(d, btn, True, can_edit)
    if can_edit and count and d["files"] != d["original"] and d["mode"] == "files":
        rows.append([btn(tr("💾 Применить", "💾 Apply"), "apply")])
    rows.append([button(tr("‹ К раздаче", "‹ Torrent"), TorrentInfo(torrent_hash=d["key"]))])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def open_files(q, state, settings, user, key):
    from src.bot.handlers.intake import session

    client = session(settings)
    info = await client.call("torrents_info", torrent_hashes=key)
    if not info:
        return await q.answer(tr("Раздача удалена", "Torrent removed"), show_alert=True)
    files = live_files(await client.call("torrents_files", torrent_hash=key))
    if not files:
        return await q.answer(tr("Метаданных пока нет", "No metadata yet"))
    d = dict(
        key=key,
        title=info[0]["name"],
        added=info[0].get("added_on"),
        token=token_hex(6),
        message_id=q.message.message_id,
        mode="files",
        page=1,
        expires=time() + 900,
        files=files,
        original=deepcopy(files),
    )
    await begin(state, FileEdit.active, **d)
    await _edit_or_send(q.bot, user.user_id, d["message_id"], *render_live(d, user.role != Role.Reader))
    await q.answer()


def get_router():
    router = Router()

    @router.callback_query(F.data.regexp(r"^files:[a-fA-F0-9]{40}$"))
    async def show(callback_query, state, settings, user):
        await open_files(callback_query, state, settings, user, callback_query.data.split(":")[1])

    @router.callback_query(F.data.startswith("edit:"))
    async def change(callback_query, state, settings, user):
        from src.bot.handlers.intake import session
        from src.bot.handlers.callbacks.torrent_info import show_torrent_info

        q = callback_query
        d = await state.get_data()
        _, token, op, *args = q.data.split(":")
        if (
            await state.get_state() != FileEdit.active.state
            or d.get("token") != token
            or d.get("message_id") != q.message.message_id
            or time() >= d.get("expires", 0)
        ):
            return await q.answer(tr("Открой файлы заново", "Reopen files"), show_alert=True)
        edit = user.role in {Role.Manager, Role.Administrator}
        if not edit and op != "page":
            return await q.answer(tr("Только просмотр", "Read only"))
        if op == "apply":
            client = session(settings)
            async with settings._files_lock:
                info = await client.call("torrents_info", torrent_hashes=d["key"])
                await state.clear()
                ok = bool(info and info[0].get("added_on") == d["added"]) and await commit_files(
                    client, d["key"], d["original"], d["files"]
                )
            if not ok:
                return await q.answer(
                    tr("Список изменился. Открой файлы заново", "Files changed. Reopen files"), show_alert=True
                )
            await q.answer(tr("Приоритеты сохранены", "Priorities saved"))
            await show_torrent_info(q.bot, user.user_id, q.message.message_id, settings, d["key"])
            return
        try:
            update_picker(d, op, args)
        except (ValueError, IndexError):
            return await q.answer(tr("Нет подходящих файлов", "No matching files"))
        await state.set_data(d)
        await _edit_or_send(q.bot, user.user_id, d["message_id"], *render_live(d, edit))
        await q.answer()

    @router.message(FileEdit.active, F.text, ~F.text.startswith("/"), IsAuthorizedUser())
    async def numbers(message, state, user, bot):
        d = await state.get_data()
        if user.role == Role.Reader or d.get("mode") != "range" or time() >= d.get("expires", 0):
            return await message.reply(
                tr("Вернись к раздаче или нажми /cancel", "Return to the torrent or use /cancel")
            )
        try:
            select_files(d["files"], "range", message.text)
        except ValueError:
            return await message.reply(range_hint())
        d.update(mode="files", page=1)
        await state.set_data(d)
        await _edit_or_send(bot, user.user_id, d["message_id"], *render_live(d, True))

    return router
