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
