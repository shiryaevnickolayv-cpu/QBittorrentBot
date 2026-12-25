import asyncio
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from src.bot.handlers import feeds, monitor
from src.bot.preferences import save
from src.client_manager.entities.torrent import Torrent
from src.completion import CompletionBook
from src.redis_helper.emulator import RedisEmulator
from src.redis_helper.wrapper import RedisWrapper
from src.server_sync import Snapshot, Polling
from src.settings.enums import UserRolesEnum


def settings():
    return NS(
        users=[NS(user_id=2, notify=True, notification_filter=[], locale="ru", role=UserRolesEnum.Manager)],
        _server_id="main",
        polling=Polling(),
        stalled_minutes=30,
        free_gib=100,
        utc_offset=3,
        digest_hour=21,
    )


def row(i):
    return Torrent(str(i), "test", 1, 0, 0, "stoppedUP", 2, 0, "", added_on=10, completion_on=15)


def test_quiet_baseline_readd_and_idle_cost():
    async def run():
        cfg = settings()
        db = RedisEmulator()
        db.get = AsyncMock(wraps=db.get)
        db.set = AsyncMock(wraps=db.set)
        db.exists = AsyncMock(wraps=db.exists)
        bot = AsyncMock()
        book = CompletionBook()
        rows = [row(i) for i in range(500)]
        for _ in range(3):
            await book.process(bot, db, cfg, rows)
        assert db.get.await_count == db.set.await_count == 1
        db.exists.assert_not_called()
        bot.send_message.assert_not_called()
        await book.process(bot, db, cfg, rows[:-1])
        await book.process(bot, db, cfg, rows)
        await CompletionBook().process(bot, db, cfg, rows)
        assert bot.send_message.await_count == 1
        rows[0].added_on = 100
        await book.process(bot, db, cfg, rows)
        assert bot.send_message.await_count == 2
        cfg.users[0].notify = False
        db.get.reset_mock()
        db.set.reset_mock()
        await CompletionBook().process(bot, db, cfg, rows)
        db.get.assert_not_called()
        db.set.assert_not_called()

    asyncio.run(run())


def test_watched_only():
    async def run():
        db, bot, cfg = RedisEmulator(), AsyncMock(), settings()
        await save(db, cfg, 2, {"only": True, "watch": ["2"]})
        book = CompletionBook()
        await book.process(bot, db, cfg, [])
        await book.process(bot, db, cfg, [row(1), row(2)])
        assert bot.send_message.await_count == 1
        keyboard = bot.send_message.await_args.kwargs["reply_markup"]
        assert keyboard.inline_keyboard[0][1].callback_data.endswith(":files")

    asyncio.run(run())


def test_incident_overflow_is_delivered_next_time():
    async def run():
        db, bot, cfg = RedisEmulator(), AsyncMock(), settings()
        await save(db, cfg, 2, {"error": True})
        snap = Snapshot(1, {str(i): replace(row(i), state="error") for i in range(12)})
        for _ in range(3):
            await monitor.collect(bot, db, cfg, snap)
        assert [x.args[1].count("⚠️") for x in bot.send_message.await_args_list] == [10, 2]

    asyncio.run(run())


def test_rss_quiet_baseline_retry_and_no_unsubscribed_poll():
    async def run():
        db, bot, cfg = RedisEmulator(), AsyncMock(), settings()
        cfg._intake = AsyncMock()
        await feeds.collect_rss(cfg, bot, db)
        cfg._intake.call.assert_not_called()
        await save(db, cfg, 2, {"rss": [feeds.identifier("test")]})
        rows = [{"id": "a", "title": "Old"}]
        cfg._intake.call.return_value = {"My feed": {"url": "test", "articles": rows}}
        await feeds.collect_rss(cfg, bot, db)
        bot.send_message.assert_not_called()
        rows.append({"title": "<New>", "id": "b", "torrentURL": "magnet:?xt=urn:btih:" + "a" * 40})
        bot.send_message.side_effect = [RuntimeError(), None]
        for _ in range(3):
            await feeds.collect_rss(cfg, bot, db)
        assert bot.send_message.await_count == 2
        assert "&lt;New&gt;" in bot.send_message.await_args.args[1]
        assert "magnet" not in str(bot.send_message.await_args)

    asyncio.run(run())


def test_recovery_resets_dialogs():
    async def run():
        db = RedisWrapper()
        await db.connect()
        db._remote = AsyncMock()
        dp = NS(fsm=NS(storage=db.dialog_storage()))
        fleet = NS(profiles={}, live={}, sessions={3: ("main", 4)})
        assert await db.probe(dp, fleet)
        assert db.persistent and not fleet.sessions
        assert not await db.probe(dp, fleet)
        db._remote.ping.side_effect = ConnectionError()
        assert await db.probe(dp, fleet)
        assert not db.persistent

    asyncio.run(run())
