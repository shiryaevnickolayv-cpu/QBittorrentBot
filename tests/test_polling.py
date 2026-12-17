import asyncio
import unittest
from unittest.mock import AsyncMock

from src.server_sync import Polling, ServerSync, Snapshot


def row(state, down=0, up=0):
    return dict(name="test", state=state, progress=.5, dlspeed=down, upspeed=up, size=1, eta=0)


def data(*rows):
    return dict(rid=1, full_update=True, torrents={str(i): r for i, r in enumerate(rows)})


class TestPolling(unittest.IsolatedAsyncioTestCase):
    def test_activity(self):
        def delay(*rows):
            return Polling().interval(Snapshot().merge(data(*rows)))
        self.assertEqual(delay(), 120)
        self.assertEqual(delay(row("stalledUP"), row("stoppedDL"), row("queuedDL")), 120)
        self.assertEqual(delay(row("uploading", up=800)), 60)
        self.assertEqual(delay(row("stalledUP", up=800)), 60)
        self.assertEqual(delay(row("forcedUP"), row("metaDL")), 15)
        self.assertEqual(delay(row("downloading", down=5), row("uploading")), 15)

    def test_custom_values(self):
        with self.assertRaises(ValueError):
            Polling(download=0)
        with self.assertRaises(ValueError):
            Polling(upload=200, idle=100)
        self.assertEqual(Polling(idle=140).interval(Snapshot()), 140)

    async def test_backoff_manual_recovery(self):
        now = [0]
        source = ServerSync(AsyncMock(return_value=data(row("uploading"))), clock=lambda: now[0])
        for delay in (15, 30, 60, 120, 240, 300, 300):
            source.record_check(False)
            self.assertEqual(source.due-now[0], delay)
            now[0] += delay
        now[0] -= 200
        sleeper = asyncio.create_task(source.wait_due())
        await asyncio.sleep(0)
        await source.read(max_age=0)
        await asyncio.wait_for(sleeper, 1)
        await source.read(max_age=2)
        source.fetch.assert_awaited_once()
        self.assertEqual(source.record_check(True), "online")
        self.assertEqual(source.due-now[0], 60)
        self.assertEqual(source.failures, 0)

    async def test_independent_servers_and_manual_override(self):
        now = [0]
        fetch = AsyncMock(side_effect=[data(), data(row("downloading")), data()])
        first = ServerSync(fetch, clock=lambda: now[0])
        second = ServerSync(AsyncMock(return_value=data()), clock=lambda: now[0])
        for server in (first, second):
            await server.read()
            server.record_check(True)
        now[0] = 4
        await first.read()
        fetch.assert_awaited_once()
        await first.read(max_age=0)
        self.assertEqual(first.due, 19)
        self.assertEqual(second.due, 120)
        await first.read(max_age=0)
        self.assertEqual(first.due, 19)
