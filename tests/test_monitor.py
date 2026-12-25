import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from qbittorrentapi.exceptions import APIError

from src.client_manager.live import listing
from src.server_sync import ServerSync
from src.settings.enums import UserRolesEnum as Role
from src.tasks import monitor_server


def test_alerts_are_admin_only():
    async def run():
        fetch = AsyncMock(side_effect=[APIError() for _ in range(4)] + [{"rid": 1, "full_update": True}])
        settings = NS(_sync=ServerSync(fetch), users=[
            NS(user_id=1, role=Role.Administrator, notify=True, locale="ru"),
            NS(user_id=2, role=Role.Administrator, notify=False, locale="ru"),
            NS(user_id=3, role=Role.Reader, notify=True, locale="ru"),
        ])
        bot = AsyncMock()
        for _ in range(6):
            await monitor_server(bot, settings)
        calls = bot.send_message.await_args_list
        assert [c.args[0] for c in calls] == [1, 1]
        assert "⚠️" in calls[0].args[1] and "🟢" in calls[1].args[1]
    asyncio.run(run())


def test_unavailable_sync_uses_direct_list():
    settings = NS(_sync=ServerSync(AsyncMock(side_effect=APIError())))
    manager = AsyncMock()
    manager.get_torrents.return_value = ["direct"]
    assert asyncio.run(listing(settings, manager, "completed")) == (["direct"], None)
    manager.get_torrents.assert_awaited_once_with(status_filter="completed")


def test_background_consumers_share_one_snapshot(monkeypatch):
    from src import tasks

    async def run():
        now = [0]
        fetch = AsyncMock(return_value={"rid": 1, "full_update": True})
        source = ServerSync(fetch, clock=lambda: now[0])
        settings = NS(_sync=source, users=[])
        collect = AsyncMock()
        finished = AsyncMock()
        monkeypatch.setattr(tasks.CompletionBook, "process", finished)

        async def advance():
            if fetch.await_count == 3:
                raise asyncio.CancelledError
            now[0] = max(now[0], source.due)

        source.wait_due = advance
        try:
            await tasks.poll_server(settings, AsyncMock(), AsyncMock(), None, collect)
        except asyncio.CancelledError:
            pass
        assert now[0] == 240
        assert fetch.await_count == collect.await_count == finished.await_count == 3

    asyncio.run(run())
