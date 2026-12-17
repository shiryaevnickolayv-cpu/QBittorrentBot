from aiogram import Bot
from qbittorrentapi.exceptions import APIError
from aiogram.utils.i18n import gettext as _

from logging import getLogger
from pathlib import Path
from watchfiles import awatch

from src.utils import escape_html
from src.redis_helper.wrapper import RedisWrapper
from src.client_manager.client_repo import ClientRepo
from src.settings import Settings
from src.settings.user import User
from src.bot.middlewares.custom_i18n import CustomI18nMiddleware


logger = getLogger(__name__)


def user_filters(users: list[User], category: str):
    for user in users:
        if not user.notification_filter:
            yield user

        elif category in user.notification_filter:
            yield user


async def torrent_finished(bot: Bot, redis: RedisWrapper, settings: Settings, i18n_middleware: CustomI18nMiddleware):
    repository_class = ClientRepo.get_client_manager(settings.client.type)

    try:
        completed = await repository_class(settings).get_torrents(status_filter="completed")
    except APIError as exc:
        logger.warning("Completion check skipped: %s", type(exc).__name__)
        return

    for torrent in completed:
        # Respect existing installations' completion markers.
        if await redis.exists(torrent.hash):
            continue
        delivered = True
        for user in user_filters(settings.users, torrent.category):
            if not user.notify:
                continue
            key = f"delivered:{torrent.hash}:{user.user_id}"
            if await redis.exists(key):
                continue
            try:
                with i18n_middleware.i18n.context() as ctx:
                    with ctx.use_locale(user.locale or ctx.default_locale):
                        text = _("Torrent {name} has finished downloading!").format(name=escape_html(torrent.name))
                        await bot.send_message(user.user_id, text)
            except Exception:
                delivered = False
                logger.exception("Completion notification failed for user %s", user.user_id)
            else:
                await redis.set(key, 1)
        if delivered:
            await redis.set(torrent.hash, 1)


async def watch_config(path: Path, settings: Settings):
    async for _ in awatch(path):
        try:
            new_settings = Settings.load_settings()
            settings.update_from(new_settings)
            logger.debug("Settings reloaded successfully")
        except Exception as e:
            logger.exception(e)
