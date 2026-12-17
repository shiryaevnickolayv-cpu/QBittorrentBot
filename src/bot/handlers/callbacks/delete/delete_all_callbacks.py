from secrets import token_hex
from time import time
from src.bot.dialog import Dialog, begin
from aiogram import Bot, Router
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, CallbackQuery
from aiogram.utils.i18n import gettext as _

from src.bot.filters.callbacks import DeleteMenu, Menu, DeleteOne, DeleteAll, DeleteAllData, DeleteAllNoData
from src.bot.filters import HasRole
from src.client_manager.client_repo import ClientRepo
from src.bot.handlers.common import send_menu, tr

from src.settings import Settings
from src.settings.enums import UserRolesEnum
from src.settings.user import User
from aiogram.fsm.context import FSMContext


def get_router():
    router = Router()

    @router.callback_query(DeleteMenu.filter(), HasRole(UserRolesEnum.Administrator))
    async def menu_delete_callback(callback_query: CallbackQuery, callback_data: DeleteMenu, bot: Bot, user: User) -> None:
        await bot.edit_message_text(
            chat_id=callback_query.from_user.id,
            message_id=callback_query.message.message_id,
            text=_("Delete a torrent"),
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(text=_("🗑 Delete"), callback_data=DeleteOne(torrent_hash="").pack())
                    ],
                    [
                        InlineKeyboardButton(text=_("🗑 Delete All"), callback_data=DeleteAll().pack())
                    ],
                    [
                        InlineKeyboardButton(text=_("🏠 Menu"), callback_data=Menu().pack())
                    ]
                ]
            )
        )


    @router.callback_query(DeleteAll.filter(), HasRole(UserRolesEnum.Administrator))
    async def delete_all_callback(callback_query: CallbackQuery, callback_data: DeleteAll, bot: Bot, user: User, settings: Settings, state: FSMContext) -> None:
        manager = ClientRepo.get_client_manager(settings.client.type)(settings)
        hashes = sorted(t.hash for t in await manager.get_torrents())
        if not hashes:
            await callback_query.answer(_("There are no torrents"), show_alert=True)
            return
        token = token_hex(8)
        await begin(state, Dialog.delete_batch, hashes=hashes, token=token, expires=time() + 60)
        buttons = [
            [
                InlineKeyboardButton(text=_("🗑 Delete all torrents"), callback_data=DeleteAllNoData(token=token).pack())
            ],
            [
                InlineKeyboardButton(text=_("🗑 Delete all torrents and data"), callback_data=DeleteAllData(token=token).pack())
            ],
            [
                InlineKeyboardButton(text=_("🏠 Menu"), callback_data=Menu().pack())
            ]
        ]

        await bot.edit_message_text(
            chat_id=callback_query.from_user.id,
            message_id=callback_query.message.message_id,
            text=_("Delete all torrents?") + f" ({len(hashes)}) · " + tr("60 с", "60 s"),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
        )


    @router.callback_query(DeleteAllNoData.filter(), HasRole(UserRolesEnum.Administrator))
    @router.callback_query(DeleteAllData.filter(), HasRole(UserRolesEnum.Administrator))
    async def confirm(callback_query: CallbackQuery, callback_data, bot: Bot, settings: Settings, state: FSMContext):
        data = await state.get_data()
        if (await state.get_state() != Dialog.delete_batch.state
                or data.get("token") != callback_data.token or time() >= data.get("expires", 0)):
            await callback_query.answer(_("Cancelled"), show_alert=True)
            return

        await state.clear()
        manager = ClientRepo.get_client_manager(settings.client.type)(settings)
        hashes = sorted(t.hash for t in await manager.get_torrents())
        if not hashes or hashes != data.get("hashes") or time() >= data["expires"]:
            await callback_query.answer(_("Cancelled"), show_alert=True)
            return
        with_files = isinstance(callback_data, DeleteAllData)
        await manager.delete_batch(hashes, delete_files=with_files)
        await callback_query.answer(_("Deleted all torrents and data") if with_files else _("Deleted all torrents"))
        await send_menu(bot, state, settings, callback_query.from_user.id, callback_query.message.message_id)

    return router
