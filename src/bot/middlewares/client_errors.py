import logging

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery
from qbittorrentapi import exceptions as api

logger = logging.getLogger(__name__)


def error_text(error: api.APIError, locale: str) -> str:
    if isinstance(error, (api.LoginFailed, api.HTTP401Error, api.HTTP403Error)):
        messages = ("qBittorrent отклонил доступ. Проверь настройки подключения.",
                    "qBittorrent denied access. Check connection settings.")
    elif isinstance(error, api.HTTP404Error):
        messages = ("Объект не найден. Обнови список.", "Item not found. Refresh the list.")
    elif isinstance(error, api.HTTP4XXError):
        messages = ("qBittorrent отклонил запрос. Проверь данные.",
                    "qBittorrent rejected the request. Check the input.")
    elif isinstance(error, api.APIConnectionError):
        messages = ("Нет ответа от qBittorrent. Перед повтором проверь результат операции.",
                    "No response from qBittorrent. Check the result before retrying.")
    else:
        messages = ("Ошибка qBittorrent. Проверь состояние клиента.",
                    "qBittorrent error. Check the client status.")
    return messages[0 if locale == "ru" else 1]


class ClientErrors(BaseMiddleware):
    async def __call__(self, handler, event, data):
        try:
            return await handler(event, data)
        except api.APIError as exc:
            # Exception messages can contain URLs, credentials or torrent names.
            logger.warning("qBittorrent request failed: %s", type(exc).__name__)
            text = error_text(exc, data["i18n"].current_locale)

        if isinstance(event, CallbackQuery):
            try:
                return await event.answer(text, show_alert=True)
            except TelegramBadRequest as exc:
                if "query is too old" not in exc.message.lower() and "query id is invalid" not in exc.message.lower():
                    raise
                return await data["bot"].send_message(event.from_user.id, text)
        return await event.answer(text)
