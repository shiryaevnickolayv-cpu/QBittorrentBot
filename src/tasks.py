import asyncio
from aiogram import Bot
from qbittorrentapi.exceptions import APIError
from src.completion import CompletionBook, stamp
from src.bot.handlers.feeds import watch_rss
from src.bot.handlers.timer import timers

from logging import getLogger
from pathlib import Path
from watchfiles import awatch

from src.fleet import prefix
from src.settings import Settings
from src.preflight import validate
from src.settings.enums import UserRolesEnum
from src.client_manager.live import snapshot, stream


logger = getLogger(__name__)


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
            text = (
                "⚠️ Не удалось обновить данные qBittorrent три раза подряд."
                if user.locale == "ru"
                else "⚠️ Three consecutive qBittorrent sync checks failed."
            )
        else:
            text = (
                "🟢 Связь с qBittorrent восстановлена."
                if user.locale == "ru"
                else "🟢 qBittorrent sync restored."
            )
        try:
            await bot.send_message(user.user_id, prefix(settings) + text)
        except Exception as exc:
            logger.warning("Server alert delivery failed: %s", type(exc).__name__)

    return current


async def poll_server(settings, bot, redis, i18n_middleware, collect):
    source = stream(settings)
    next_report = float("-inf")
    previous = {}
    book = CompletionBook()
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
        hashes = {item.hash: stamp(item) for item in completed}
        periodic = source.clock() >= next_report
        jobs = []
        if periodic or hashes != previous:
            jobs.append(book.process(bot, redis, settings, completed, current.server.get("free_space_on_disk")))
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
        workers = [
            asyncio.create_task(poll_server(profile, bot, redis, i18n_middleware, collect))
            for profile in fleet.profiles.values()
            if profile.users
        ]
        for profile in fleet.profiles.values():
            if profile.users:
                workers.append(asyncio.create_task(timers(profile, redis)))
                workers.append(asyncio.create_task(watch_rss(profile, bot, redis)))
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
