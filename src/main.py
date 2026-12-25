import asyncio
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import SimpleEventIsolation
from src.bot.filters import IsAuthorizedUser
from src.bot.middlewares.client_errors import ClientErrors
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.utils.i18n import I18n

from src.fleet import Fleet
from src.bot.handlers import feeds, file_ui, library_ui, timer, tools
from src.bot.handlers.servers import SelectServer, get_router as servers_router
from src.bot.handlers.monitor import collect, get_router as monitor_router
from src.bot.handlers.intake import get_router as intake_router
from src.bot.handlers import get_commands_router, get_on_message_router
from src.bot.handlers.callbacks import (
    get_category_router,
    get_add_torrents_router,
    get_list_router,
    get_torrent_info_router,
    get_resume_router,
    get_pause_router,
    get_delete_one_router,
    get_delete_all_router,
    get_settings_router,
)

from src.bot.middlewares import UserMiddleware, CustomI18nMiddleware

from src.tasks import run_pollers, watch_config
from src.redis_helper.wrapper import RedisWrapper
from src.settings import Settings
from src.preflight import load_runtime
from src.logger import configure_logger


def create_dispatcher(settings, redis_client, i18n):
    dp = Dispatcher(storage=redis_client.dialog_storage(), events_isolation=SimpleEventIsolation())
    dp.callback_query.filter(IsAuthorizedUser())
    fleet = Fleet(settings)
    dp["fleet"] = fleet
    dp["settings"] = settings
    dp["redis"] = redis_client

    dp.message.middleware(UserMiddleware(settings))
    dp.callback_query.middleware(UserMiddleware(settings))
    dp.message.middleware(CustomI18nMiddleware(i18n))
    dp.callback_query.middleware(CustomI18nMiddleware(i18n))

    dp.message.middleware(SelectServer())
    dp.callback_query.middleware(SelectServer())
    dp.message.middleware(ClientErrors())
    dp.callback_query.middleware(ClientErrors())

    # register routers
    dp.include_router(servers_router())
    dp.include_router(monitor_router())
    for module in (feeds, file_ui, library_ui, timer, tools):
        dp.include_router(module.get_router())
    dp.include_router(intake_router())
    dp.include_router(get_on_message_router())
    dp.include_router(get_commands_router())
    dp.include_router(get_add_torrents_router())
    dp.include_router(get_list_router())
    dp.include_router(get_torrent_info_router())

    dp.include_router(get_category_router())
    dp.include_router(get_resume_router())
    dp.include_router(get_pause_router())
    dp.include_router(get_delete_one_router())
    dp.include_router(get_delete_all_router())
    dp.include_router(get_settings_router())

    return dp, fleet


async def main(base_path: Path) -> None:
    config = base_path / "data/config.yml"
    if not config.exists():
        Settings.load_settings()  # Retain legacy JSON import and first-run template creation.
    settings = load_runtime()

    # Initialize Bot instance with default bot properties which will be passed to all API calls
    session = None

    if settings.telegram.proxy is not None:
        session = AiohttpSession(proxy=settings.telegram.proxy.connection_string)

    bot = Bot(
        token=settings.telegram.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        session=session,
    )

    locales_path = Path(__file__).parent / "locales"
    i18n = I18n(path=locales_path, default_locale="en", domain="messages")

    # create Redis client
    redis_client = RedisWrapper(url=settings.redis.url)
    await redis_client.connect()

    dp, fleet = create_dispatcher(settings, redis_client, i18n)
    supervisor = asyncio.create_task(redis_client.supervise(dp, fleet, bot))
    pollers = asyncio.create_task(run_pollers(fleet, bot, redis_client, CustomI18nMiddleware(i18n), collect))

    # create background task for file watching
    watcher_task = asyncio.create_task(watch_config(base_path / "data/config.yml", settings))

    # start bot polling (this runs forever)
    try:
        await dp.start_polling(bot)
    finally:
        pollers.cancel()
        watcher_task.cancel()
        supervisor.cancel()
        cards = list(fleet.live.values())
        for uid in list(fleet.live):
            fleet.stop_live(uid)
        await asyncio.gather(watcher_task, pollers, supervisor, *cards, return_exceptions=True)


if __name__ == "__main__":
    base_path = Path(__file__).parent.parent

    configure_logger(base_path)
    asyncio.run(main(base_path))
