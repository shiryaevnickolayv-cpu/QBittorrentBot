import logging
import tempfile
from pathlib import Path

from aiogram import F
from aiogram import Bot
from aiogram.types import Message
from aiogram.dispatcher.router import Router
from aiogram.filters import Command
from aiogram.utils.i18n import gettext as _

from src.client_manager.client_repo import ClientRepo
from src.settings import Settings
from src.settings.enums import UserRolesEnum
from src.bot.filters import IsAuthorizedUser, IsCommand
from aiogram.fsm.context import FSMContext
from src.bot.dialog import Dialog, begin, allowed
from src.utils import escape_html, get_user_from_config, is_rename_blocked, parse_setting_value, validate_name

from .common import send_menu, list_active_torrents, tr
from src.bot.dialog import Search
from src.bot.presentation import View
from .callbacks.settings.settings_callbacks import setting_label
from .callbacks.torrent_info import show_torrent_info


logger = logging.getLogger(__name__)


def get_router():
    router = Router()

    async def on_magnet(message: Message, state: FSMContext, bot: Bot, settings: Settings):
        if message.text.startswith("magnet:?xt"):
            magnet_link = message.text.split("\n")
            category = (await state.get_data()).get("category")

            repository_class = ClientRepo.get_client_manager(settings.client.type)
            response = await repository_class(settings).add_magnet(
                magnet_link=magnet_link,
                category=category
            )

            if not response:
                await message.reply(_("Unable to add magnet link"))
                return

            await send_menu(bot, state, settings, message.chat.id)

        else:
            await message.reply(
                _("This magnet link is invalid! Retry")
            )


    async def on_torrent(message: Message, state: FSMContext, bot: Bot, settings: Settings):
        if (message.document.file_name or "").lower().endswith(".torrent"):
            with tempfile.TemporaryDirectory() as tempdir:
                name = str(Path(tempdir) / "upload.torrent")
                category = (await state.get_data()).get("category")

                file = await bot.get_file(message.document.file_id)
                file_path = file.file_path
                await bot.download_file(file_path, name)

                repository_class = ClientRepo.get_client_manager(settings.client.type)
                response = await repository_class(settings).add_torrent(file_name=name, category=category)

                if not response:
                    await message.reply(_("Unable to add torrent file"))
                    return

            await send_menu(bot, state, settings, message.chat.id)

        else:
            await message.reply(
                _("This is not a torrent file! Retry")
            )


    async def on_category_name(message: Message, state: FSMContext):
        await begin(state, Dialog.category_dir, category=message.text)
        await message.reply(
            _("Please, send the path for the category {category_name}").format(category_name=escape_html(message.text))
        )


    async def on_category_directory(message: Message, action, state: FSMContext, bot: Bot, settings: Settings):
        name = (await state.get_data())["category"]

        repository_class = ClientRepo.get_client_manager(settings.client.type)

        if action == Dialog.category_dir_modify.state:
            await repository_class(settings).edit_category(name=name, save_path=message.text.replace("\\", ""))
            await send_menu(bot, state, settings, message.chat.id)
            return

        await repository_class(settings).create_category(name=name, save_path=message.text.replace("\\", ""))
        await send_menu(bot, state, settings, message.chat.id)


    async def on_rename(message: Message, action: str, state: FSMContext, bot: Bot, settings: Settings):
        new_name = message.text
        if not validate_name(new_name):
            await message.reply(_("Invalid name: use 1-255 characters without path separators, reserved characters, or control characters"))
            return

        repository_class = ClientRepo.get_client_manager(settings.client.type)
        manager = repository_class(settings)
        payload = await state.get_data()
        torrent_hash = payload["torrent_hash"]
        torrent = await manager.get_torrent(torrent_hash)
        if is_rename_blocked(torrent.state):
            await message.reply(_("Stop the torrent before renaming it"))
            return

        if action == Dialog.rename_torrent.state:
            await manager.rename_torrent(torrent_hash, new_name)
            success_text = _("Torrent name updated")
        else:
            old_path = payload["old_path"]
            path_parts = old_path.split("/")
            path_parts[-1] = new_name
            new_path = "/".join(path_parts)
            files = await manager.get_torrent_files(torrent_hash)
            is_folder = any(file.name.startswith(old_path + "/") for file in files)
            if is_folder:
                await manager.rename_torrent_folder(torrent_hash, old_path, new_path)
            else:
                await manager.rename_torrent_file(torrent_hash, old_path, new_path)
            success_text = _("Folder or file renamed")

        await state.clear()
        await message.reply(success_text)
        await show_torrent_info(bot, message.chat.id, message.message_id, settings, torrent_hash)

    async def on_setting(message: Message, state: FSMContext, settings: Settings):
        user = get_user_from_config(message.from_user.id, settings)
        if user.role != UserRolesEnum.Administrator:
            await message.reply(_("You are not allowed to change client settings"))
            return

        key = (await state.get_data())["key"]
        try:
            value = parse_setting_value(key, message.text)
        except ValueError as error:
            await message.reply(_("Invalid value: {error}").format(error=str(error)))
            return

        repository_class = ClientRepo.get_client_manager(settings.client.type)
        manager = repository_class(settings)
        await manager.set_preferences({key: value})
        preferences = await manager.get_preferences()
        actual_value = preferences[key]
        if key in {"dl_limit", "up_limit"}:
            actual_value = f"{actual_value / 1024 / 1024:g} MB/s"
        await state.clear()
        await message.reply(
            _("{label}: now {value}").format(label=setting_label(key), value=actual_value)
        )

    @router.message(Command("menu"), IsAuthorizedUser())
    async def menu_command(message: Message, state: FSMContext, bot: Bot, settings: Settings) -> None:
        await send_menu(bot, state, settings, message.chat.id)

    @router.message(Command("cancel"), IsAuthorizedUser())
    async def cancel_command(message: Message, state: FSMContext) -> None:
        await state.clear()
        await message.reply(_("Cancelled"))

    @router.message(~F.from_user.is_bot, ~IsCommand(), IsAuthorizedUser())
    async def on_message(message: Message, state: FSMContext, bot: Bot, settings: Settings) -> None:
        if message.text in {"🏠 Menu", "🏠 Меню"}:
            await send_menu(bot, state, settings, message.chat.id)
            return

        action = await state.get_state()
        if message.text in {"Cancel", "Отмена"} and action:
            await state.clear()
            await message.reply(_("Cancelled"))
            return

        if action == Search.text.state:
            query = (message.text or "").strip()
            if not 1 <= len(query) <= 100:
                await message.reply(tr("Введи от 1 до 100 символов.", "Enter 1 to 100 characters."))
                return
            saved = (await state.get_data()).get("browse")
            if not saved:
                await state.clear()
                await message.reply(_("Cancelled"))
                return
            view = View(**saved)
            view.query, view.page = query, 1
            await list_active_torrents(bot, message.from_user.id, view.message_id, settings,
                                       status_filter=view.status, view=view, state=state)
            return

        if action is None and message.document:
            await state.clear()
            action = Dialog.torrent.state

        user = get_user_from_config(message.from_user.id, settings)
        if action is None or action == Dialog.delete_batch.state:
            await message.reply(_("The command does not exist"))
        elif not user or not allowed(user.role, action):
            await state.clear()
            await message.reply(_("You are not authorized to use this bot"))
        elif action == Dialog.torrent.state and message.document:
            await on_torrent(message, state, bot, settings)
        elif not message.text:
            await message.reply(_("The command does not exist"))
        elif action == Dialog.magnet.state:
            await on_magnet(message, state, bot, settings)
        elif action == Dialog.setting.state:
            await on_setting(message, state, settings)
        elif action in {Dialog.rename_torrent.state, Dialog.rename_path.state}:
            await on_rename(message, action, state, bot, settings)
        elif action == Dialog.category_name.state:
            await on_category_name(message, state)
        elif action in {Dialog.category_dir.state, Dialog.category_dir_modify.state}:
            await on_category_directory(message, action, state, bot, settings)
        else:
            await message.reply(_("The command does not exist"))

    return router
