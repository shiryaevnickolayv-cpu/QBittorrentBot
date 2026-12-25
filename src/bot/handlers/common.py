from typing import Optional
from secrets import token_hex
from dataclasses import asdict
from html import escape
from aiogram.utils.i18n import get_i18n
from qbittorrentapi.exceptions import APIError
from src.bot.presentation import View, SORTS, dashboard
from src.bot.preferences import prefs
import logging

from src.client_manager.live import listing, snapshot
from src.server_sync import matches
from src.fleet import prefix
from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.i18n import gettext as _

from aiogram.fsm.context import FSMContext
from src.settings import Settings
from src.client_manager.client_repo import ClientRepo
from src.utils import convert_size, convert_speed, get_user_from_config, paginate, status_icon, truncate_name
from src.settings.enums import UserRolesEnum
from src.bot.filters.callbacks import (
    AddTorrent,
    AddMagnet,
    ListMenu,
    ListPage,
    ListSelect,
    TorrentInfo,
    SettingsMenu,
    Menu,
)

logger = logging.getLogger(__name__)


def tr(ru, en):
    return ru if get_i18n().current_locale == "ru" else en


def button(text, data):
    return InlineKeyboardButton(text=text, callback_data=data if isinstance(data, str) else data.pack())


async def send_menu(
    bot: Bot, state: FSMContext, settings: Settings, chat_id: int, message_id: Optional[int] = None
) -> None:
    user = get_user_from_config(chat_id, settings)

    await state.clear()
    try:
        current = await snapshot(settings, max_age=0)
    except APIError as exc:
        logger.warning("Dashboard unavailable: %s", type(exc).__name__)
        current = None
    buttons = [
        [
            button(tr("📋 Торренты", "📋 Torrents"), ListMenu()),
            button(tr("🔎 Поиск", "🔎 Search"), "browse:global"),
        ],
    ]
    if current and current.select("errors"):
        buttons.append([button(tr("⚠️ Показать ошибки", "⚠️ Show errors"), ListPage(status="errors", page=1))])
    if user and user.role in {UserRolesEnum.Manager, UserRolesEnum.Administrator}:
        buttons.append(
            [button("➕ Magnet", AddMagnet(category=None)), button("➕ .torrent", AddTorrent(category=None))]
        )
        tools = [button(tr("🛠 Управление", "🛠 Manage"), "browse:manage")]
        if user.role == UserRolesEnum.Administrator:
            tools.append(button(_("⚙️ Settings"), SettingsMenu()))
        buttons.append(tools)
    if getattr(settings, "servers", None):
        buttons.append([button("🖥 " + prefix(settings).strip() + tr(" · Сменить", " · Switch"), "hosts")])
    buttons.append(
        [
            button(tr("⭐ Избранное", "⭐ Favorites"), "library:favorites"),
            button(tr("📰 RSS", "📰 RSS"), "rss:menu:1"),
        ]
    )
    if user and user.role == UserRolesEnum.Administrator:
        buttons.append(
            [
                button(tr("🧹 Очистка", "🧹 Cleanup"), "library:cleanup"),
                button(tr("🐢 Таймер", "🐢 Timer"), "timer:show"),
            ]
        )
    buttons.append([button(tr("📊 Трафик и оповещения", "📊 Traffic & alerts"), "alerts:show")])
    buttons.append([button(tr("🔄 Обновить", "🔄 Refresh"), Menu())])
    markup = InlineKeyboardMarkup(inline_keyboard=buttons)
    text = prefix(settings) + dashboard(current, get_i18n().current_locale == "ru")
    if message_id:
        await _edit_or_send(bot, chat_id, message_id, text, markup)
    else:
        await bot.send_message(chat_id=chat_id, text=text, reply_markup=markup)


async def _edit_or_send(bot: Bot, chat_id: int, message_id: int, text: str, markup: InlineKeyboardMarkup) -> None:
    try:
        await bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=text, reply_markup=markup)
    except TelegramBadRequest as exc:
        reason = exc.message.lower()
        if "message is not modified" in reason:
            return
        if not any(msg in reason for msg in ("message to edit not found", "message can't be edited")):
            raise
        await bot.send_message(chat_id=chat_id, text=text, reply_markup=markup)


def _filter_counts(torrents) -> dict[str, int]:
    return {
        status: sum(matches(item, status) for item in torrents)
        for status in ("downloading", "seeding", "completed", "stopped", "all", "waiting")
    }


def _navigation_row(status: str, page: int, total_pages: int) -> list[InlineKeyboardButton]:
    previous_page = max(1, page - 1)
    next_page = min(total_pages, page + 1)
    return [
        InlineKeyboardButton(
            text="⬅️" if page > 1 else "·",
            callback_data=ListPage(status=status, page=previous_page).pack(),
        ),
        InlineKeyboardButton(
            text=f"{page}/{total_pages}",
            callback_data=ListPage(status=status, page=page).pack(),
        ),
        InlineKeyboardButton(
            text="➡️" if page < total_pages else "·",
            callback_data=ListPage(status=status, page=next_page).pack(),
        ),
    ]


def _torrent_button_text(torrent) -> str:
    text = f"{status_icon(torrent.state)} {torrent.progress:.0%} · {truncate_name(torrent.name)}"
    if torrent.state in {"downloading", "forcedDL", "metaDL"} and torrent.dlspeed > 0:
        text += f" · {convert_speed(torrent.dlspeed)}"
    elif torrent.state in {"uploading", "forcedUP"} and torrent.upspeed > 0:
        text += f" · {convert_speed(torrent.upspeed)}"
    return text


async def list_active_torrents(
    bot: Bot,
    chat_id: int,
    message_id: int,
    settings: Settings,
    callback: Optional[str] = None,
    status_filter: Optional[str] = None,
    page: int = 1,
    view: View | None = None,
    state: FSMContext | None = None,
    redis=None,
) -> None:
    repository_class = ClientRepo.get_client_manager(settings.client.type)
    manager = repository_class(settings)

    if callback is None and status_filter is None:
        torrents, _space = await listing(settings, manager)
        counts = _filter_counts(torrents)
        filter_buttons = [
            ("⬇️ Downloading", "downloading"),
            ("⬆️ Seeding", "seeding"),
            ("✅ Completed", "completed"),
            ("⏸ Paused", "stopped"),
            ("📋 All", "all"),
        ]
        if counts["waiting"]:
            filter_buttons.append((tr("🕓 Ожидают", "🕓 Waiting"), "waiting"))
        buttons = []
        for index in range(0, len(filter_buttons), 2):
            row = []
            for label, status in filter_buttons[index : index + 2]:
                text = _("{label} ({count})").format(label=_(label), count=counts[status])
                row.append(InlineKeyboardButton(text=text, callback_data=ListPage(status=status, page=1).pack()))
            buttons.append(row)
        buttons.append([button(tr("🔎 Поиск", "🔎 Search"), "browse:global"), button(_("🏠 Menu"), Menu())])
        await _edit_or_send(
            bot, chat_id, message_id, _("Choose a section"), InlineKeyboardMarkup(inline_keyboard=buttons)
        )
        return

    torrents, free_space = await listing(settings, manager, status_filter)
    back_and_menu = [
        InlineKeyboardButton(text=_("🔙 Sections"), callback_data=ListMenu().pack()),
        InlineKeyboardButton(text=_("🏠 Menu"), callback_data=Menu().pack()),
    ]

    if callback:
        if not torrents:
            await _edit_or_send(
                bot,
                chat_id,
                message_id,
                _("There are no torrents"),
                InlineKeyboardMarkup(inline_keyboard=[back_and_menu]),
            )
            return
        page_items, page, total_pages = paginate(torrents, page)
        select_nav = [
            InlineKeyboardButton(
                text="⬅️" if page > 1 else "·",
                callback_data=ListSelect(action=callback, status="all", page=max(1, page - 1)).pack(),
            ),
            InlineKeyboardButton(
                text=f"{page}/{total_pages}",
                callback_data=ListSelect(action=callback, status="all", page=page).pack(),
            ),
            InlineKeyboardButton(
                text="➡️" if page < total_pages else "·",
                callback_data=ListSelect(action=callback, status="all", page=min(total_pages, page + 1)).pack(),
            ),
        ]
        buttons = [select_nav]
        buttons.extend(
            [
                [
                    InlineKeyboardButton(
                        text=_torrent_button_text(torrent),
                        callback_data=f"{callback}:{torrent.hash}",
                    )
                ]
                for torrent in page_items
            ]
        )
        buttons.extend([select_nav, back_and_menu])
        await _edit_or_send(
            bot,
            chat_id,
            message_id,
            _("Choose a torrent: {count} · {page}/{pages}").format(
                count=len(torrents), page=page, pages=total_pages
            ),
            InlineKeyboardMarkup(inline_keyboard=buttons),
        )
        return

    view = view or View(message_id, status_filter or "all", page)
    if redis is not None:
        view.preferences(await prefs(redis, settings, chat_id))
    torrents = view.apply(torrents)
    page_items, page, total_pages = paginate(torrents, page)
    view.page = page
    if state is not None:
        await state.clear()
        await state.set_data({"browse": asdict(view)})
    controls = [
        button(tr("🔎 Поиск", "🔎 Search"), "browse:search"),
        button("↕ " + tr(*SORTS[view.order]), "browse:sort"),
    ]
    if view.query:
        controls.append(button(tr("✕ Сбросить", "✕ Clear"), "browse:clear"))
    extra = [
        button(tr("📂 Категория", "📂 Category"), "library:categories:1"),
        button(
            {"normal": "☰", "compact": "≡", "detail": "📖"}.get(view.mode, "☰") + tr(" Вид", " Display"),
            "library:mode",
        ),
    ]
    user = get_user_from_config(chat_id, settings)
    if user and user.role != UserRolesEnum.Reader:
        extra.append(
            button(
                tr("☑ Выбрать", "☑ Select") if not view.selecting else tr("✕ Выбор", "✕ Select"), "library:select"
            )
        )
    query_line = f"🔎 <b>{escape(view.query)}</b>\n" if view.query else ""
    if view.category is not None:
        query_line += "📂 " + escape(view.category[:120] or tr("Без категории", "Uncategorized")) + "\n"
    if view.special:
        labels = {
            "favorites": tr("⭐ Избранное", "⭐ Favorites"),
            "large": tr("По размеру", "Largest"),
            "old": tr("Добавлены больше 30 дней назад", "Added over 30 days ago"),
            "inactive": tr("Нет обмена больше 30 дней", "Inactive for over 30 days"),
        }
        query_line += labels[view.special] + "\n"
    if view.selecting:
        query_line += tr("Отмечено ", "Selected ") + str(len(view.selected)) + "\n"
    if not torrents:
        await _edit_or_send(
            bot,
            chat_id,
            message_id,
            query_line
            + (_("This section is empty") if not view.query else tr("Ничего не найдено", "No matches")),
            InlineKeyboardMarkup(inline_keyboard=[controls, extra, back_and_menu]),
        )
        return

    section_names = {
        "errors": tr("Ошибки", "Errors"),
        "waiting": tr("В очереди / без движения", "Queued / stalled"),
        "downloading": _("Downloading"),
        "seeding": _("Seeding"),
        "completed": _("Completed"),
        "stopped": _("Paused"),
        "all": _("All"),
    }
    header = query_line + _(
        "{section}: {count} · ⬇️ {download_speed} · ⬆️ {upload_speed} · Free {free_space}"
    ).format(
        section=section_names[status_filter],
        count=len(torrents),
        download_speed=convert_speed(sum(t.dlspeed for t in torrents)),
        upload_speed=convert_speed(sum(t.upspeed for t in torrents)),
        free_space=convert_size(free_space) if free_space is not None and free_space >= 0 else "—",
    )
    navigation = _navigation_row(status_filter, page, total_pages)
    buttons = [navigation]
    details = []
    for number, t in enumerate(page_items, 1):
        title = _torrent_button_text(t)
        if view.mode == "compact":
            title = f"{status_icon(t.state)} {truncate_name(t.name, 45)}"
        if view.mode == "detail" or view.special in {"large", "old", "inactive"}:
            from src.utils import convert_eta

            title = f"{number} · {title}"
            info = convert_size(max(0, t.size))
            if t.dlspeed > 0 and t.progress < 1:
                info += " · " + convert_eta(t.eta)
            if t.category:
                info += " · " + escape(t.category[:40])
            details.append(f"{number}. {escape(t.name[:80])}\n    {info}")
        if t.hash in view.favorites:
            title = "⭐ " + title
        action = TorrentInfo(torrent_hash=t.hash)
        if view.selecting:
            title = ("☑ " if t.hash in view.selected else "⬜ ") + title
            action = f"mark:{view.token}:{t.hash}"
        buttons.append([button(title, action)])
    if details:
        header += "\n\n" + "\n".join(details)
    if view.selecting and view.selected:
        row = [button("⏸", "library:pause"), button("▶️", "library:resume")]
        if user and user.role == UserRolesEnum.Administrator:
            row.append(button("🗑", "library:delete"))
        buttons.append(row)
    if state is not None:
        buttons.append(extra)
    buttons.extend([controls, back_and_menu])
    await _edit_or_send(bot, chat_id, message_id, header, InlineKeyboardMarkup(inline_keyboard=buttons))


async def list_categories(bot, chat_id, message_id, settings, state, action, torrent_hash=None):
    manager = ClientRepo.get_client_manager(settings.client.type)(settings)
    names = sorted(await manager.get_categories() or {})
    if action == "assign":
        names.insert(0, "")
    await state.clear()
    data = dict(
        names=names, operation=action, torrent_hash=torrent_hash, token=token_hex(8), message_id=message_id
    )
    await state.set_data({"picker": data})
    await category_page(bot, chat_id, data, 1)


async def category_page(bot, chat_id, data, page):
    # Telegram limits callback_data to 64 bytes. Names stay in the user's FSM.
    names, page, total = paginate(data["names"], page, 8)
    token = data["token"]
    rows = [
        [button(name or tr("Без категории", "Uncategorized"), f"pick:{token}:use:{index}")]
        for index, name in enumerate(names, (page - 1) * 8)
    ]
    if total > 1:
        rows.append(
            [
                button("‹", f"pick:{token}:page:{max(1, page - 1)}"),
                button(f"{page}/{total}", f"pick:{token}:page:{page}"),
                button("›", f"pick:{token}:page:{min(total, page + 1)}"),
            ]
        )
    rows.append([button(_("🏠 Menu"), Menu())])
    title = _("Choose a category:") if names else _("There are no categories")
    await _edit_or_send(bot, chat_id, data["message_id"], title, InlineKeyboardMarkup(inline_keyboard=rows))
