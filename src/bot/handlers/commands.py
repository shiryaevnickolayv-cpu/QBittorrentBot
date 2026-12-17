import os

from aiogram import Bot
from aiogram.types import Message
from aiogram.types.inline_keyboard_markup import InlineKeyboardMarkup
from aiogram.types.inline_keyboard_button import InlineKeyboardButton
from aiogram.types import ReplyKeyboardRemove
from aiogram.dispatcher.router import Router
from aiogram.filters import CommandStart, Command
from aiogram.utils.i18n import gettext as _

import psutil

from aiogram.fsm.context import FSMContext
from src.utils import convert_size, convert_speed
from src.client_manager.live import snapshot
from src.settings import Settings

from ..filters import IsAuthorizedUser
from .common import send_menu


def get_router():
    router = Router()

    @router.message(~IsAuthorizedUser())
    async def access_denied_message(message: Message) -> None:
        buttons = [
            [
                InlineKeyboardButton(
                    text="Github",
                    url="https://github.com/shiryaevnickolayv-cpu/QBittorrentBot/"
                )
            ]
        ]

        markup = InlineKeyboardMarkup(inline_keyboard=buttons)

        await message.reply(_("You are not authorized to use this bot"), reply_markup=markup)


    @router.message(CommandStart(), IsAuthorizedUser())
    async def start_command(message: Message, state: FSMContext, bot: Bot, settings: Settings) -> None:
        """Start the bot."""
        await state.clear()
        # Снимаем у клиента старую нижнюю клавиатуру, если она осталась от прежней версии
        sent = await message.answer(
            _("Welcome to QBittorrent Bot"),
            reply_markup=ReplyKeyboardRemove(),
        )
        await send_menu(bot, state, settings, message.chat.id, sent.message_id)


    @router.message(Command("server"), IsAuthorizedUser())
    async def server_command(message: Message, settings: Settings, i18n) -> None:
        current = await snapshot(settings, max_age=0)
        server = current.server
        ru = i18n.current_locale == "ru"
        free = server.get("free_space_on_disk", -1)
        down = server.get("dl_info_speed", -1)
        up = server.get("up_info_speed", -1)
        await message.answer("\n".join([
            "🟢 <b>qBittorrent Web API</b>",
            f"⬇️ {convert_speed(down) if down >= 0 else '—'} · ⬆️ {convert_speed(up) if up >= 0 else '—'}",
            f"📋 {'Торренты' if ru else 'Torrents'} · {len(current.torrents)}",
            f"✅ {'Завершено' if ru else 'Completed'} · {len(current.select('completed'))}",
            f"💾 {'Свободно' if ru else 'Free'} · {convert_size(free) if free >= 0 else '—'}",
        ]))

    @router.message(Command("stats"), IsAuthorizedUser())
    async def stats_command(message: Message, i18n) -> None:
        ru = i18n.current_locale == "ru"
        disk = psutil.disk_usage(os.path.abspath("data"))
        ram = psutil.virtual_memory()
        lines = [
            "<b>Система бота</b>" if ru else "<b>Bot host</b>",
            f"CPU · {psutil.cpu_percent(interval=None)}%",
            f"RAM · {convert_size(ram.available)} / {convert_size(ram.total)}",
            f"💾 {convert_size(disk.free)} / {convert_size(disk.total)}",
            "Указано свободное место и общий объём." if ru else "Free / total capacity.",
        ]
        await message.reply("\n".join(lines))

    return router
