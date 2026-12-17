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
                    url="https://github.com/ch3p4ll3/QBittorrentBot/"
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
        current = await snapshot(settings)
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
    async def stats_command(message: Message) -> None:
        try:
            cpu_temp = psutil.sensors_temperatures()['coretemp'][0].current
        except KeyError:
            cpu_temp = 0

        disk_path = next((p for p in ("/pool", "/media", "/") if os.path.isdir(p)), "/")
        disk = psutil.disk_usage(disk_path)

        stats_text = _(
            "<b>============SYSTEM============</b>\n<b>CPU Usage:</b> {cpu_usage}%\n" \
            "<b>CPU Temp:</b> {cpu_temp}°C\n<b>Free Memory:</b> {free_memory} of {total_memory} ({memory_percent}%)\n" \
            "<b>Disks usage:</b> {disk_used} of {disk_total} ({disk_percent}%)"
            .format(
                cpu_usage=psutil.cpu_percent(interval=None),
                cpu_temp=cpu_temp,
                free_memory=convert_size(psutil.virtual_memory().available),
                total_memory=convert_size(psutil.virtual_memory().total),
                memory_percent=psutil.virtual_memory().percent,
                disk_used=convert_size(disk.used),
                disk_total=convert_size(disk.total),
                disk_percent=disk.percent
            )
        )

        await message.reply(stats_text)

    return router
