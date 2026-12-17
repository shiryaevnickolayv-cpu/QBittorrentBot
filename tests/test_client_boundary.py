import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

import pytest
from qbittorrentapi import exceptions as api

from src.bot.middlewares.client_errors import ClientErrors, error_text
from src.client_manager.mappers.qbittorrent_mapper import QBittorrentMapper
from src.client_manager.qbittorrent_manager.async_qbittorrent_client import AsyncQbittorrentClient
from src.client_manager.qbittorrent_manager.qbittorrent_manager import QbittorrentManager
from src.settings.enums import ClientTypeEnum


class Row(NS):
    @property
    def info(self):
        raise AssertionError("Unexpected extra HTTP request")


def test_no_per_torrent_requests():
    rows = [Row(hash=f"{i:040x}", name="abc", progress=0.25, dlspeed=5, upspeed=0,
                state="downloading", size=1024, eta=120, category="") for i in range(61)]
    assert [t.hash for t in QBittorrentMapper.map(rows)] == [r.hash for r in rows]
    assert QBittorrentMapper.map(rows[0]).hash == rows[0].hash


def test_timeout_overrides():
    assert AsyncQbittorrentClient()._connection_kwargs["REQUESTS_ARGS"]["timeout"] == (3.05, 12)
    opts = {"timeout": 21}
    assert AsyncQbittorrentClient(REQUESTS_ARGS=opts)._connection_kwargs["REQUESTS_ARGS"] == opts


def test_missing_torrent_and_filtered_list():
    manager = QbittorrentManager(NS(client=NS(type=ClientTypeEnum.QBittorrent)))
    client = MagicMock()
    client.__aenter__.return_value = client
    client.call = AsyncMock(return_value=[])
    manager._client = lambda: client
    with pytest.raises(api.NotFound404Error):
        asyncio.run(manager.get_torrent("abc"))
    assert asyncio.run(manager.get_torrents("abc", "completed")) == []
    client.call.assert_awaited_with(client.client.torrents_info, status_filter="completed", torrent_hashes="abc")


def test_error_boundary(caplog):
    event = NS(answer=AsyncMock())
    data = {"i18n": NS(current_locale="ru")}
    failure = api.LoginFailed("private-url-marker")
    middleware = ClientErrors()
    asyncio.run(middleware(AsyncMock(side_effect=failure), event, data))
    event.answer.assert_awaited_once_with(error_text(failure, "ru"))
    assert "private-url-marker" not in event.answer.await_args.args[0] + caplog.text
    with pytest.raises(RuntimeError):
        asyncio.run(middleware(AsyncMock(side_effect=RuntimeError()), event, data))


@pytest.mark.parametrize("exc", [api.LoginFailed, api.NotFound404Error, api.HTTP409Error,
                                 api.APIConnectionError, api.APIError])
def test_safe_errors(exc):
    error = exc("private-url-marker")
    assert error_text(error, "ru") != error_text(error, "en")
    for lang in ("ru", "en"):
        assert "private-url-marker" not in error_text(error, lang)
        assert len(error_text(error, lang)) <= 200
