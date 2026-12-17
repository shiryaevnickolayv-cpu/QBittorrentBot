import asyncio
from aiogram import Bot
from qbittorrentapi.exceptions import APIError
from aiogram.utils.i18n import gettext as _

from logging import getLogger
from pathlib import Path
from watchfiles import awatch

from src.fleet import marker, prefix
from src.utils import escape_html
from src.redis_helper.wrapper import RedisWrapper
from src.settings import Settings
from src.preflight import validate
from src.settings.enums import UserRolesEnum
from src.client_manager.live import snapshot, stream
from src.settings.user import User
from src.bot.middlewares.custom_i18n import CustomI18nMiddleware


logger = getLogger(__name__)


def user_filters(users: list[User], category: str):
    for user in users:
        if not user.notification_filter:
            yield user

        elif category in user.notification_filter:
            yield user


async def torrent_finished(bot: Bot, redis: RedisWrapper, settings: Settings,
                           i18n_middleware: CustomI18nMiddleware, completed):
    for torrent in completed:
        # Respect existing installations' completion markers.
        if await redis.exists(marker(settings, torrent.hash)):
            continue
        delivered = True
        for user in user_filters(settings.users, torrent.category):
            if not user.notify:
                continue
            key = marker(settings, f"delivered:{torrent.hash}:{user.user_id}")
            if await redis.exists(key):
                continue
            try:
                with i18n_middleware.i18n.context() as ctx:
                    with ctx.use_locale(user.locale or ctx.default_locale):
                        text = _("Torrent {name} has finished downloading!").format(name=escape_html(torrent.name))
                        await bot.send_message(user.user_id, prefix(settings) + text)
            except Exception:
                delivered = False
                logger.exception("Completion notification failed for user %s", user.user_id)
            else:
                await redis.set(key, 1)
        if delivered:
            await redis.set(marker(settings, torrent.hash), 1)


async def monitor_server(bot: Bot, settings: Settings):
    source = stream(settings)
    try:
        current = await snapshot(settings, max_age=2)
    except APIError as exc:
        logger.warning("Server sync failed: %s", type(exc).__name__)
        current = None
        change = source.record_check(False)
    else:
        change = source.record_check(True)
    if source is not settings._sync:
        return None
    if not change:
        return current

    for user in settings.users:
        if user.role != UserRolesEnum.Administrator or not user.notify:
            continue
        if change == "offline":
            text = ("⚠️ Не удалось обновить данные qBittorrent три раза подряд."
                    if user.locale == "ru" else "⚠️ Three consecutive qBittorrent sync checks failed.")
        else:
            text = ("🟢 Связь с qBittorrent восстановлена."
                    if user.locale == "ru" else "🟢 qBittorrent sync restored.")
        try:
            await bot.send_message(user.user_id, prefix(settings) + text)
        except Exception as exc:
            logger.warning("Server alert delivery failed: %s", type(exc).__name__)

    return current


async def poll_server(settings, bot, redis, i18n_middleware, collect):
    source = stream(settings)
    next_report = float("-inf")
    previous = set()
    while True:
        await source.wait_due()
        try:
            current = await monitor_server(bot, settings)
        except Exception as exc:
            logger.warning("Poll failed: %s", type(exc).__name__)
            source.record_check(False)
            continue
        if current is None:
            continue
        completed = current.select("completed")
        hashes = {item.hash for item in completed}
        periodic = source.clock() >= next_report
        jobs = []
        if periodic or hashes - previous:
            jobs.append(torrent_finished(bot, redis, settings, i18n_middleware, completed))
        previous = hashes
        if periodic:
            next_report = source.clock() + 60
            jobs.append(collect(bot, redis, settings, current))
        results = await asyncio.gather(*jobs, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                logger.warning("Snapshot consumer failed: %s", type(result).__name__)


async def run_pollers(fleet, bot, redis, i18n_middleware, collect):
    while True:
        fleet.refresh()
        fleet.root._changed.clear()
        workers = [asyncio.create_task(poll_server(profile, bot, redis, i18n_middleware, collect))
                   for profile in fleet.profiles.values() if profile.users]
        try:
            await fleet.root._changed.wait()
        finally:
            for worker in workers:
                worker.cancel()
            await asyncio.gather(*workers, return_exceptions=True)


async def watch_config(path: Path, settings: Settings):
    async for _ in awatch(path):
        try:
            new_settings = validate(path)
            settings.update_from(new_settings)
            logger.debug("Settings reloaded successfully")
        except Exception as exc:
            logger.error("Config reload rejected: %s", type(exc).__name__)
