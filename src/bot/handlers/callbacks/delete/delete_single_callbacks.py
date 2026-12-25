from html import escape
from secrets import token_hex
from time import time

from aiogram import F, Router
from aiogram.types import InlineKeyboardMarkup

from src.bot.dialog import Dialog, begin
from src.bot.filters.callbacks import DeleteOne, Menu
from src.bot.filters import HasRole
from src.bot.handlers.common import send_menu, list_active_torrents, button, tr, _edit_or_send
from src.client_manager.client_repo import ClientRepo
from src.fleet import server_id, prefix
from src.settings.enums import UserRolesEnum
from src.utils import convert_size


async def confirm_selection(q, state, settings, items, *, cleanup=False):
    if not items:
        return await q.answer(tr("Список пуст", "Empty list"))
    token = token_hex(8)
    await begin(
        state,
        Dialog.delete_batch,
        token=token,
        expires=time() + 60,
        selected={item.hash: [item.added_on, item.name, item.save_path] for item in items},
        server=server_id(settings),
        mid=q.message.message_id,
        cleanup=cleanup,
    )
    names = "\n".join(escape(i.name[:180]) for i in items[:8])
    if len(items) > 8:
        names += f"\n+ {len(items) - 8}"
    text = (
        prefix(settings)
        + tr("Удалить выбранные раздачи?", "Delete selected torrents?")
        + f" <b>{len(items)}</b> · {convert_size(sum(max(t.size, 0) for t in items))}\n{names}\n\n"
        + tr(
            "Подтверждение действует 60 секунд. Удаление файлов необратимо.",
            "Confirm within 60 seconds. Deleting files is irreversible.",
        )
    )
    rows = [
        [button(tr("Убрать из списка, оставить файлы", "Remove, keep files"), f"erase:{token}:keep")],
        [button(tr("🗑 Удалить вместе с файлами", "🗑 Delete with files"), f"erase:{token}:data")],
        [button(tr("Отмена", "Cancel"), Menu())],
    ]
    await _edit_or_send(
        q.bot, q.from_user.id, q.message.message_id, text, InlineKeyboardMarkup(inline_keyboard=rows)
    )
    await q.answer()


def get_router():
    router = Router()
    admin = HasRole(UserRolesEnum.Administrator)

    @router.callback_query(DeleteOne.filter(), admin)
    async def choose(callback_query, callback_data, settings, state, bot):
        q = callback_query
        if not callback_data.torrent_hash:
            await list_active_torrents(bot, q.from_user.id, q.message.message_id, settings, "delete_one")
            return await q.answer()
        manager = ClientRepo.get_client_manager(settings.client.type)(settings)
        await confirm_selection(q, state, settings, [await manager.get_torrent(callback_data.torrent_hash)])

    @router.callback_query(F.data.startswith("erase:"), admin)
    async def confirm(callback_query, settings, state, bot):
        q = callback_query
        data = await state.get_data()
        parts = q.data.split(":")
        if (
            len(parts) != 3
            or parts[2] not in {"keep", "data"}
            or data.get("token") != parts[1]
            or await state.get_state() != Dialog.delete_batch.state
            or not data.get("selected")
            or data.get("server") != server_id(settings)
            or data.get("mid") != q.message.message_id
            or time() >= data.get("expires", 0)
        ):
            return await q.answer(tr("Открой подтверждение заново", "Confirmation expired"), show_alert=True)
        await state.clear()
        manager = ClientRepo.get_client_manager(settings.client.type)(settings)
        chosen = data["selected"]
        current = await manager.get_torrents(torrent_hash="|".join(chosen))
        active = data.get("cleanup") and any(
            i.progress < 1 or i.upspeed or i.state not in {"stoppedUP", "pausedUP", "stalledUP", "queuedUP"}
            for i in current
        )
        if (
            active
            or time() >= data["expires"]
            or {i.hash: [i.added_on, i.name, i.save_path] for i in current} != chosen
        ):
            return await q.answer(
                tr("Список изменился или время истекло", "List changed or expired"), show_alert=True
            )
        await manager.delete_batch(list(chosen), delete_files=parts[2] == "data")
        await q.answer(tr("Удалено", "Deleted"))
        await send_menu(bot, state, settings, q.from_user.id, q.message.message_id)

    return router
