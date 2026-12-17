from aiogram import Bot, Router, F
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.i18n import gettext as _

from src.client_manager.client_repo import ClientRepo
from src.settings import Settings
from src.settings.enums import UserRolesEnum
from aiogram.fsm.context import FSMContext
from src.bot.dialog import Dialog, begin
from html import escape

from src.bot.filters import HasRole
from src.bot.filters.callbacks import AddCategory, SelectCategory, CategoryMenu, Menu
from src.bot.handlers.common import _edit_or_send, list_categories, category_page, send_menu, tr


def get_router():
    router = Router()

    @router.callback_query(CategoryMenu.filter(), HasRole(UserRolesEnum.Administrator))
    async def menu_category_callback(callback_query: CallbackQuery, callback_data: CategoryMenu, bot: Bot) -> None:
        await bot.edit_message_text(
            chat_id=callback_query.from_user.id,
            message_id=callback_query.message.message_id,
            text=_("📂 Categories"),
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(text=_("➕ Add Category"), callback_data=AddCategory().pack()),
                    ],
                    [
                        InlineKeyboardButton(text=_("🗑 Remove Category"), callback_data=SelectCategory(action="remove_category").pack())
                    ],
                    [
                        InlineKeyboardButton(text=_("📝 Modify Category"), callback_data=SelectCategory(action="modify_category").pack())],
                    [
                        InlineKeyboardButton(text=_("🏠 Menu"), callback_data=Menu().pack())
                    ]
                ]
            )
        )

    @router.callback_query(AddCategory.filter(), HasRole(UserRolesEnum.Administrator))
    async def add_category_callback(callback_query: CallbackQuery, bot: Bot, state: FSMContext) -> None:
        await begin(state, Dialog.category_name)
        button = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text=_("🏠 Menu"), callback_data=Menu().pack())
                ]
            ]
        )

        await _edit_or_send(
            bot, callback_query.from_user.id, callback_query.message.message_id,
            _("Send the category name"), button,
        )


    @router.callback_query(SelectCategory.filter(), HasRole(UserRolesEnum.Administrator))
    async def on_list_categories(callback_query, callback_data, bot, settings, state):
        if callback_data.action in {"remove_category", "modify_category"}:
            await list_categories(bot, callback_query.from_user.id, callback_query.message.message_id,
                                  settings, state, callback_data.action)
        await callback_query.answer()

    @router.callback_query(F.data.startswith("pick:"), HasRole(UserRolesEnum.Administrator))
    @router.callback_query(F.data.startswith("pick:"), HasRole(UserRolesEnum.Manager))
    async def choose(callback_query, bot, settings, state, user):
        q = callback_query
        uid, mid = q.from_user.id, q.message.message_id
        data = (await state.get_data()).get("picker", {})
        parts = q.data.split(":")
        op = data.get("operation")
        if (len(parts) != 4 or parts[1] != data.get("token") or not parts[3].isdecimal()
                or mid != data.get("message_id")
                or (op != "assign" and user.role != UserRolesEnum.Administrator)):
            await q.answer(tr("Открой список заново", "Reopen the list"), show_alert=True)
            return
        index = int(parts[3])
        if parts[2] == "page":
            await category_page(bot, uid, data, index)
            await q.answer()
            return
        if parts[2] != "use" or index >= len(data["names"]):
            await q.answer()
            return
        name = data["names"][index]
        manager = ClientRepo.get_client_manager(settings.client.type)(settings)
        if name and name not in (await manager.get_categories() or {}):
            await q.answer(tr("Категория уже удалена", "Category no longer exists"), show_alert=True)
            return
        if op == "modify_category":
            await begin(state, Dialog.category_dir_modify, category=name)
            await q.answer()
            await _edit_or_send(bot, uid, mid,
                                _("Send new path for category {category_name}").format(category_name=escape(name)),
                                InlineKeyboardMarkup(inline_keyboard=[[
                                    InlineKeyboardButton(text=_("🏠 Menu"), callback_data=Menu().pack())]]))
            return
        if op == "assign":
            await manager.set_torrents_category(category=name, torrent_hashes=data["torrent_hash"])
            text = tr("Категория изменена", "Category updated")
        elif op == "remove_category":
            await manager.remove_category(name)
            text = tr("Категория удалена", "Category removed")
        else:
            return
        await q.answer(text)
        await send_menu(bot, state, settings, uid, mid)

    return router
