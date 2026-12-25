from dataclasses import asdict
from aiogram import Bot, Router, F
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.i18n import gettext as _
from src.bot.dialog import Search, begin
from src.bot.preferences import prefs,save
from src.bot.presentation import View, SECTIONS, SORTS
from src.bot.filters.callbacks import CategoryMenu, DeleteMenu, PauseResumeMenu
from src.bot.handlers.common import button, tr, _edit_or_send
from src.settings.enums import UserRolesEnum as Role
from aiogram.types import CallbackQuery

from src.bot.filters.callbacks import ListMenu, ListPage, ListSelect, Menu
from src.bot.handlers.common import list_active_torrents, send_menu
from src.settings import Settings
from aiogram.fsm.context import FSMContext


def get_router():
    router = Router()

    @router.callback_query(F.data == "browse:manage")
    async def manage(callback_query: CallbackQuery, user, state: FSMContext, bot: Bot):
        if not user or user.role not in {Role.Manager, Role.Administrator}:
            await callback_query.answer(_("You are not authorized to use this bot"), show_alert=True)
            return
        await state.clear()
        rows = [[button(_("⏯ Pause/Resume"), PauseResumeMenu())]]
        if user.role == Role.Administrator:
            rows.extend([[button(_("📂 Categories"), CategoryMenu())],
                         [button(_("🗑 Delete"), DeleteMenu())]])
        rows.append([button(_("🏠 Menu"), Menu())])
        await _edit_or_send(bot, callback_query.from_user.id, callback_query.message.message_id,
                            tr("🛠 Управление", "🛠 Manage"), InlineKeyboardMarkup(inline_keyboard=rows))
        await callback_query.answer()

    @router.callback_query(F.data.startswith("browse:"))
    async def browse(callback_query: CallbackQuery, state: FSMContext, settings: Settings, bot: Bot,redis):
        action = callback_query.data.split(":", 1)[1]
        mid = callback_query.message.message_id
        uid = callback_query.from_user.id
        view = View.restore(await state.get_data(), mid)
        if action in {"search", "global"}:
            if action == "global":
                view = View(mid)
            await begin(state, Search.text, browse=asdict(view))
            rows = [[button(_("Cancel"), "browse:back"), button(_("🏠 Menu"), Menu())]]
            await _edit_or_send(bot, uid, mid,
                                tr("🔎 Введи часть названия или несколько слов.",
                                   "🔎 Enter part of the title or several words."),
                                InlineKeyboardMarkup(inline_keyboard=rows))
        elif action == "sort":
            rows = [[button(("✓ " if key == view.order else "") + tr(*labels), "browse:by:" + key)]
                    for key, labels in SORTS.items()]
            rows.append([button(tr("‹ Назад", "‹ Back"), "browse:back")])
            await _edit_or_send(bot, uid, mid, tr("Сортировка", "Sort by"), InlineKeyboardMarkup(inline_keyboard=rows))
        else:
            if action.startswith("by:") and action[3:] in SORTS:
                view.order, view.page = action[3:], 1
                if view.special in {"old","inactive","large"}:
                    return await callback_query.answer(tr("Здесь порядок задаёт фильтр очистки","Cleanup uses its own sort order"))
                data=await prefs(redis,settings,uid)
                data["order"]=view.order
                await save(redis,settings,uid,data)
            elif action == "clear":
                view.query, view.page = "", 1
            elif action != "back":
                await callback_query.answer()
                return
            await list_active_torrents(bot, uid, mid, settings, status_filter=view.status,
                                       page=view.page, view=view, state=state,redis=redis)
        await callback_query.answer()

    @router.callback_query(ListMenu.filter())
    async def list_callback(callback_query: CallbackQuery, callback_data: ListMenu, settings: Settings, bot: Bot, state: FSMContext) -> None:
        await state.clear()
        await list_active_torrents(bot, callback_query.from_user.id, callback_query.message.message_id, settings)
        await callback_query.answer()

    @router.callback_query(ListPage.filter())
    async def list_by_status_callback(callback_query: CallbackQuery, callback_data: ListPage, settings: Settings, bot: Bot, state: FSMContext,redis) -> None:
        if callback_data.status not in SECTIONS:
            await callback_query.answer()
            return
        mid = callback_query.message.message_id
        view = View.restore(await state.get_data(), mid)
        if view.status != callback_data.status:
            view = View(mid, callback_data.status)
        await list_active_torrents(
            bot,
            callback_query.from_user.id,
            callback_query.message.message_id,
            settings,
            status_filter=callback_data.status,
            page=callback_data.page, view=view, state=state,redis=redis,
        )
        await callback_query.answer()

    @router.callback_query(ListSelect.filter())
    async def list_select_callback(callback_query: CallbackQuery, callback_data: ListSelect, settings: Settings, bot: Bot) -> None:
        await list_active_torrents(
            bot,
            callback_query.from_user.id,
            callback_query.message.message_id,
            settings,
            callback=callback_data.action,
            status_filter=callback_data.status,
            page=callback_data.page,
        )
        await callback_query.answer()

    @router.callback_query(Menu.filter())
    async def menu_callback(callback_query: CallbackQuery, callback_data: Menu, bot: Bot, state: FSMContext, settings: Settings) -> None:
        await send_menu(bot, state, settings, callback_query.from_user.id, callback_query.message.message_id)
        await callback_query.answer()

    return router
