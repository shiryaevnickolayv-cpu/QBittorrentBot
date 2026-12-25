import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from src.bot.handlers import intake, timer, feeds
from src.bot.handlers.tools import diagnostics
from src.bot.presentation import View, dashboard
from src.client_manager.entities.torrent import Torrent
from src.file_selection import select_files, commit_files, live_files
from src.fleet import rule_matches
from src.settings import Rule
from src.server_sync import Snapshot


def test_selectors():
    names = ["Series/S01E01.mkv", "Series/S01E02.sample.mp4", "Season 2/S02E01.mkv", "art.jpg"]
    files = [dict(path=n, priority=1) for n in names]

    def selected():
        return [i for i, f in enumerate(files) if f["priority"]]

    select_files(files, "video")
    assert selected() == [0, 1, 2]
    select_files(files, "nosample")
    assert selected() == [0, 2]
    select_files(files, "season", 1)
    assert selected() == [0, 1]
    select_files(files, "folder", "Season 2")
    assert selected() == [2]
    select_files(files, "range", "1–2, 4")
    assert selected() == [0, 1, 3]
    for bad in ["-3", "1-5", "0", "3-2", "", "999999999"]:
        with pytest.raises(ValueError):
            select_files(files, "range", bad)
        assert selected() == [0, 1, 3]


def test_priorities_by_real_id_and_preconditions():
    async def run():
        raw = [dict(index=5, name="a", size=5, priority=1), dict(index=11, name="b", size=10, priority=0)]
        original = live_files(raw)
        client = NS(call=AsyncMock(return_value=raw))
        edits = deepcopy(original)
        edits[0]["priority"] = 0
        assert not await commit_files(client, "hash", original, edits)
        edits[1]["priority"] = 7
        assert await commit_files(client, "hash", original, edits)
        assert [(a.kwargs["priority"], a.kwargs["file_ids"]) for a in client.call.await_args_list[1:]] == [
            (7, [11]),
            (0, [5]),
        ]
        raw[1]["name"] = "renamed"
        assert not await commit_files(client, "hash", original, edits)
        assert client.call.await_count == 4

    asyncio.run(run())


def test_menu_and_cleanup():
    a = Torrent("a", "A", 0.4, 0, 0, "stalledDL", 10, 0, None)
    b = replace(a, hash="b", state="queuedDL")
    c = replace(a, hash="c", state="stoppedUP", category="Film", progress=1, added_on=123, last_activity=150)
    d = replace(c, hash="d", state="uploading", upspeed=500)
    items = [a, b, c, d]
    text = dashboard(Snapshot(1, {t.hash: t for t in items}), True)
    assert "Загружаются   <b>0" in text and "движения   <b>2" in text
    assert View(1, category="Film").apply(items) == [c, d]
    assert View(1, special="favorites", favorites=["a"]).apply(items) == [a]
    for mode in ("old", "large", "inactive"):
        assert View(1, special=mode).apply(items) == [c]


def test_estimate_only_for_consistent_paths():
    row = Torrent("a", "A", 0.25, 0, 0, "stalledDL", 100, 0, "", amount_left=75, save_path="/data")
    snap = Snapshot(1, {"a": row}, {"free_space_on_disk": 150})
    settings = NS(_sync=NS(snapshot=snap))
    assert intake.forecast(settings, "/data") == 75
    assert intake.forecast(settings, "/other") is None
    row.download_path = "/temp"
    assert intake.forecast(settings, "/data") is None


def test_preview_rules():
    d = {"title": "Film S01", "files": [dict(path="S01.MKV", size=1024**2)]}
    assert rule_matches(Rule(pattern="*s0?", extension="mkv", min_mib=1), d)
    assert not rule_matches(Rule(contains="film", min_mib=2), d)
    with pytest.raises(ValueError):
        Rule(category="Missing selector")


def test_time_and_restore():
    now = datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc)
    assert timer.deadline(now, "morning") == now.timestamp() + 8.5 * 3600
    assert timer.deadline(now, "30") == now.timestamp() + 1800

    async def run():
        redis = AsyncMock()
        redis.get.return_value = "70"
        api = AsyncMock()
        settings = NS(_intake=api)
        await timer.restore(settings, redis, 30)
        api.call.assert_not_called()
        api.call.side_effect = [{"scheduler_enabled": True}, {}, "1", None]
        await timer.restore(settings, redis, 90)
        assert api.call.await_count == 1
        await timer.restore(settings, redis, 90)
        api.call.assert_awaited_with("transfer_set_speed_limits_mode", intended_state=False)

    asyncio.run(run())


def test_rss_allowlist_and_nested_feeds():
    settings = NS(rss_hosts=["example.org"])
    magnet = "magnet:?xt=urn:btih:" + "a" * 40
    assert feeds.source({"link": magnet}, settings) == magnet
    for value in (
        "http://example.org/a",
        "https://example.org.invalid/file",
        "https://user@example.org",
        "file:///tmp/test",
    ):
        assert not feeds.source({"torrentURL": value}, settings)
    data = {"group": {"feed": {"url": "https://example.org", "articles": [{"id": "a", "title": "A"}]}}}
    key, name, items = next(feeds.feeds(data))
    assert name == "group / feed" and len(feeds.articles(items)) == 1


def test_tracker_secrets_hidden(monkeypatch):
    monkeypatch.setattr("src.bot.handlers.tools.tr", lambda ru, en: ru)
    text = diagnostics(
        {"name": "A&B"}, [{"url": "https://secret@demo.example/abc?passkey=secret", "msg": "secret"}]
    )
    assert "demo.example" in text and "secret" not in text and "A&amp;B" in text
