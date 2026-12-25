from aiogram import Bot, Router
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.types import BufferedInputFile, CallbackQuery
from aiogram.utils.i18n import gettext as _, get_i18n
from src.bot.presentation import card

from src.client_manager.client_repo import ClientRepo
from src.settings import Settings
from aiogram.fsm.context import FSMContext
from src.bot.dialog import Dialog, begin
from src.utils import get_user_from_config, is_rename_blocked

from src.bot.filters.callbacks import TorrentInfo, Export, Pause, Resume, DeleteOne, Menu, EditTorrentCategory
from src.bot.filters.callbacks import RenameMenu, RenameTorrent, RenameFiles, RenamePath
from src.bot.filters import HasRole
from src.settings.enums import UserRolesEnum
from src.bot.handlers.common import _edit_or_send, list_categories, button, tr

STATE_LABELS = {
    "downloading": "Downloading",
    "forcedDL": "Downloading",
    "metaDL": "Downloading",
    "stalledDL": "Stalled, no peers",
    "queuedDL": "Queued",
    "uploading": "Seeding",
    "forcedUP": "Seeding",
    "stalledUP": "Seeding, no peers",
    "queuedUP": "Queued",
    "stoppedDL": "Paused",
    "stoppedUP": "Paused",
    "checkingUP": "Checking",
    "checkingDL": "Checking",
    "checkingResumeData": "Checking",
    "moving": "Moving",
    "error": "Error",
    "missingFiles": "Missing files",
}


def state_label(state: str) -> str:
    return _(STATE_LABELS.get(state, "Unknown"))


def top_level_paths(files) -> list[tuple[str, bool]]:
    paths = {}
    for file in files:
        name = file.name
        top_level = name.split("/", 1)[0]
        paths[top_level] = paths.get(top_level, False) or "/" in name
    return sorted(paths.items())


async def show_torrent_info(bot: Bot, chat_id: int, message_id: int, settings: Settings, torrent_hash: str, *, current=None, live=False) -> None:
    repository_class = ClientRepo.get_client_manager(settings.client.type)
    torrent = current or await repository_class(settings).get_torrent(torrent_hash)

    text_to_send = card(torrent, state_label(torrent.state), get_i18n().current_locale == "ru")
    viewer = get_user_from_config(chat_id, settings)
    buttons = []
    if viewer and viewer.role in {UserRolesEnum.Manager, UserRolesEnum.Administrator}:
        stopped = torrent.state in {"stoppedDL", "stoppedUP", "pausedDL", "pausedUP"}
        toggle = (button(_("▶️ Resume"), Resume(torrent_hash=torrent_hash)) if stopped
                  else button(_("⏸ Pause"), Pause(torrent_hash=torrent_hash)))
        buttons.append([toggle, button(_("📝 Edit Category"), EditTorrentCategory(torrent_hash=torrent_hash))])
        buttons.append([button(_("✏️ Rename"), RenameMenu(torrent_hash=torrent_hash)),
                        button(_("💾 Export torrent"), Export(torrent_hash=torrent_hash))])
        buttons.append([button(tr("↕ Очередь", "↕ Queue"), f"queue:show:{torrent_hash}")])
        if viewer.role == UserRolesEnum.Administrator:
            buttons.append([button(_("🗑 Delete"), DeleteOne(torrent_hash=torrent_hash))])
    else:
        buttons.append([button(_("💾 Export torrent"), Export(torrent_hash=torrent_hash))])
    buttons.append([button(tr("📁 Файлы","📁 Files"),"files:"+torrent_hash),button(tr("🛠 Инструменты","🛠 Tools"),"tools:show:"+torrent_hash)])
    buttons.append([button(tr("⏹ Остановить обновление","⏹ Stop refresh") if live else tr("▶ Обновлять 2 мин","▶ Refresh for 2 min"),
                           ("tools:end:" if live else "tools:live:")+torrent_hash)])
    buttons.append([button(tr("‹ К списку", "‹ Back"), "browse:back"),
                    button("🔄", TorrentInfo(torrent_hash=torrent_hash)), button(_("🏠 Menu"), Menu())])
    markup = InlineKeyboardMarkup(inline_keyboard=buttons)
    if current is not None:
        await bot.edit_message_text(chat_id=chat_id,message_id=message_id,text=text_to_send,reply_markup=markup)
    else:
        await _edit_or_send(bot, chat_id, message_id, text_to_send, markup)


def get_router():
    router = Router()

    @router.callback_query(TorrentInfo.filter())
    async def torrent_info_callback(
        callback_query: CallbackQuery,
        callback_data: TorrentInfo,
        settings: Settings,
        bot: Bot,
        state: FSMContext,
    ) -> None:
        if await state.get_state() is not None:
            await state.clear()
        await show_torrent_info(
            bot,
            callback_query.from_user.id,
            callback_query.message.message_id,
            settings,
            callback_data.torrent_hash,
        )
        await callback_query.answer()

    @router.callback_query(RenameMenu.filter(), HasRole(UserRolesEnum.Manager))
    @router.callback_query(RenameMenu.filter(), HasRole(UserRolesEnum.Administrator))
    async def rename_menu_callback(
        callback_query: CallbackQuery,
        callback_data: RenameMenu,
        settings: Settings,
        state: FSMContext,
    ) -> None:
        repository_class = ClientRepo.get_client_manager(settings.client.type)
        torrent = await repository_class(settings).get_torrent(callback_data.torrent_hash)
        if is_rename_blocked(torrent.state):
            await callback_query.answer(_("Stop the torrent before renaming it"), show_alert=True)
            return

        await state.clear()
        buttons = [
            [InlineKeyboardButton(text=_("📛 Torrent name"), callback_data=RenameTorrent(torrent_hash=callback_data.torrent_hash).pack())],
            [InlineKeyboardButton(text=_("📁 Folder/file on disk"), callback_data=RenameFiles(torrent_hash=callback_data.torrent_hash).pack())],
            [InlineKeyboardButton(text=_("🔙 Back"), callback_data=TorrentInfo(torrent_hash=callback_data.torrent_hash).pack())],
            [InlineKeyboardButton(text=_("🏠 Menu"), callback_data=Menu().pack())],
        ]
        await callback_query.message.edit_text(_("Choose what to rename"), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
        await callback_query.answer()

    @router.callback_query(RenameTorrent.filter(), HasRole(UserRolesEnum.Manager))
    @router.callback_query(RenameTorrent.filter(), HasRole(UserRolesEnum.Administrator))
    async def rename_torrent_callback(
        callback_query: CallbackQuery,
        callback_data: RenameTorrent,
        settings: Settings,
        state: FSMContext,
    ) -> None:
        repository_class = ClientRepo.get_client_manager(settings.client.type)
        torrent = await repository_class(settings).get_torrent(callback_data.torrent_hash)
        if is_rename_blocked(torrent.state):
            await callback_query.answer(_("Stop the torrent before renaming it"), show_alert=True)
            return

        await begin(state, Dialog.rename_torrent, torrent_hash=callback_data.torrent_hash)
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=_("Cancel"), callback_data=RenameMenu(torrent_hash=callback_data.torrent_hash).pack())
        ]])
        await callback_query.message.edit_text(
            _("Send the new torrent name. The name will change only in the client; files on disk will remain unchanged."),
            reply_markup=markup,
        )
        await callback_query.answer()

    @router.callback_query(RenameFiles.filter(), HasRole(UserRolesEnum.Manager))
    @router.callback_query(RenameFiles.filter(), HasRole(UserRolesEnum.Administrator))
    async def rename_files_callback(
        callback_query: CallbackQuery,
        callback_data: RenameFiles,
        settings: Settings,
        state: FSMContext,
    ) -> None:
        repository_class = ClientRepo.get_client_manager(settings.client.type)
        manager = repository_class(settings)
        torrent = await manager.get_torrent(callback_data.torrent_hash)
        if is_rename_blocked(torrent.state):
            await callback_query.answer(_("Stop the torrent before renaming it"), show_alert=True)
            return

        files = await manager.get_torrent_files(callback_data.torrent_hash)
        paths = top_level_paths(files)
        buttons = [
            [InlineKeyboardButton(
                text=("📁 " if is_folder else "📄 ") + path,
                callback_data=RenamePath(torrent_hash=callback_data.torrent_hash, path_index=index).pack(),
            )]
            for index, (path, is_folder) in enumerate(paths)
        ]
        buttons.append([InlineKeyboardButton(text=_("🔙 Back"), callback_data=RenameMenu(torrent_hash=callback_data.torrent_hash).pack())])
        await state.clear()
        await callback_query.message.edit_text(_("Choose a folder or file"), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
        await callback_query.answer()

    @router.callback_query(RenamePath.filter(), HasRole(UserRolesEnum.Manager))
    @router.callback_query(RenamePath.filter(), HasRole(UserRolesEnum.Administrator))
    async def rename_path_callback(
        callback_query: CallbackQuery,
        callback_data: RenamePath,
        settings: Settings,
        state: FSMContext,
    ) -> None:
        repository_class = ClientRepo.get_client_manager(settings.client.type)
        manager = repository_class(settings)
        torrent = await manager.get_torrent(callback_data.torrent_hash)
        if is_rename_blocked(torrent.state):
            await callback_query.answer(_("Stop the torrent before renaming it"), show_alert=True)
            return

        paths = top_level_paths(await manager.get_torrent_files(callback_data.torrent_hash))
        if not 0 <= callback_data.path_index < len(paths):
            await callback_query.answer(_("The selected path no longer exists"), show_alert=True)
            return
        old_path = paths[callback_data.path_index][0]
        await begin(state, Dialog.rename_path, torrent_hash=callback_data.torrent_hash, old_path=old_path)
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=_("Cancel"), callback_data=RenameFiles(torrent_hash=callback_data.torrent_hash).pack())
        ]])
        await callback_query.message.edit_text(_("Send only the new name, without a path"), reply_markup=markup)
        await callback_query.answer()

    @router.callback_query(Export.filter())
    async def export_callback(callback_query: CallbackQuery, callback_data: Export, settings: Settings, bot: Bot) -> None:
        repository_class = ClientRepo.get_client_manager(settings.client.type)
        file_bytes = await repository_class(settings).export_torrent(callback_data.torrent_hash)
        await bot.send_document(callback_query.from_user.id, BufferedInputFile(file_bytes.read(), file_bytes.name))
        await callback_query.answer()

    @router.callback_query(EditTorrentCategory.filter(), HasRole(UserRolesEnum.Manager))
    @router.callback_query(EditTorrentCategory.filter(), HasRole(UserRolesEnum.Administrator))
    async def edit_torrent_category(callback_query: CallbackQuery, callback_data: EditTorrentCategory, settings: Settings, bot: Bot, state: FSMContext):
        await list_categories(bot, callback_query.from_user.id, callback_query.message.message_id, settings, state, "assign", callback_data.torrent_hash)
        await callback_query.answer()

    return router
