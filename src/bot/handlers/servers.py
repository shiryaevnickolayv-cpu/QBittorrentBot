from aiogram import BaseMiddleware, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup

from src.bot.filters import IsAuthorizedUser
from src.bot.filters.callbacks import Menu
from src.bot.handlers.common import button, send_menu, tr, _edit_or_send
from src.fleet import server_id


class SelectServer(BaseMiddleware):
    async def __call__(self, handler, event, data):
        if not data.get("user"):
            return await handler(event, data)
        fleet = data["fleet"]
        uid = event.from_user.id
        fleet.stop_live(uid)
        is_callback = isinstance(event, CallbackQuery)
        message = event.message if is_callback else event
        if not message or message.chat.id != uid:
            await event.answer(tr("Открой личный чат с ботом.", "Use a private chat."))
            return
        profile = fleet.current(uid, message.message_id)
        if profile is None:
            if is_callback:
                await event.answer(tr("Меню устарело. Открой /menu", "Menu expired. Use /menu"), show_alert=True)
                return
            if uid in fleet.sessions:
                return
            await data["state"].clear()
            profile = fleet.select(uid, "main", message.message_id)
        data["settings"] = profile
        return await handler(event, data)


def keyboard(fleet, uid, settings):
    rows = [[button(("✓ " if sid == server_id(settings) else "") + sid, "host:" + sid)]
            for sid in fleet.available(uid)]
    rows.append([button(tr("🏠 Меню", "🏠 Menu"), Menu())])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def get_router():
    router = Router()

    @router.message(Command("servers"), IsAuthorizedUser())
    async def servers(message, fleet, settings):
        await message.answer(tr("Серверы", "Servers"), reply_markup=keyboard(fleet, message.from_user.id, settings))

    @router.callback_query(F.data == "hosts")
    async def choose(callback_query, fleet, settings, bot):
        uid = callback_query.from_user.id
        await _edit_or_send(bot, uid, callback_query.message.message_id, tr("Серверы", "Servers"),
                            keyboard(fleet, uid, settings))
        await callback_query.answer()

    @router.callback_query(F.data.startswith("host:"))
    async def switch(callback_query, fleet, bot, state):
        uid = callback_query.from_user.id
        sid = callback_query.data.split(":", 1)[1]
        if sid not in fleet.available(uid):
            await callback_query.answer(tr("Нет доступа", "Access denied"), show_alert=True)
            return
        await callback_query.answer()
        await state.clear()
        sent = await bot.send_message(uid, "🖥 " + sid)
        profile = fleet.select(uid, sid, sent.message_id)
        await send_menu(bot, state, profile, uid, sent.message_id)

    return router
