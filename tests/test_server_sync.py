import asyncio
import unittest
from unittest.mock import AsyncMock, call

from src.server_sync import ServerSync, Snapshot


def full():
    row = dict(name="Test", progress=0.4, state="downloading", size=123,
               eta=100, dlspeed=11, upspeed=1, category="a")
    return dict(rid=1, full_update=True, torrents={"abc": row},
                server_state={"free_space_on_disk": 1234, "dl_info_speed": 11})


class TestSync(unittest.IsolatedAsyncioTestCase):
    def test_partial(self):
        first = Snapshot().merge(full())
        second = first.merge(dict(rid=2, torrents={"abc": {"progress": 1, "state": "stoppedUP"}},
                                  server_state={"dl_info_speed": 0}))
        self.assertEqual(second.select("completed"), second.select("stopped"))
        self.assertEqual(second.select("stopped")[0].name, "Test")
        self.assertEqual(second.select("downloading"), [])
        self.assertEqual(second.server, {"free_space_on_disk": 1234, "dl_info_speed": 0})
        self.assertEqual(first.select("downloading")[0].progress, 0.4)
        self.assertEqual(first.server["dl_info_speed"], 11)

    def test_removal(self):
        result = Snapshot().merge(full()).merge({"rid": 2, "torrents_removed": ["abc"]})
        self.assertEqual(result.torrents, {})
        self.assertTrue(result.server)

    def test_reset(self):
        result = Snapshot().merge(full()).merge({"rid": 1, "full_update": True})
        self.assertEqual(result.server, {})
        self.assertEqual(result.torrents, {})

    async def test_parallel_reads_and_expiry(self):
        now = [0]
        fetch = AsyncMock(side_effect=[full(), {"rid": 2}])
        cache = ServerSync(fetch, clock=lambda: now[0])
        snapshots = await asyncio.gather(*(cache.read() for _ in range(25)))
        fetch.assert_awaited_once_with(0)
        self.assertTrue(all(x is snapshots[0] for x in snapshots))
        now[0] = 4.99
        self.assertEqual((await cache.read()).rid, 1)
        fetch.assert_awaited_once_with(0)
        now[0] = 5
        self.assertEqual((await cache.read()).rid, 2)
        fetch.assert_awaited_with(1)

    async def test_failure_restarts_cursor(self):
        fetch = AsyncMock(side_effect=[full(), TimeoutError(), full()])
        cache = ServerSync(fetch)
        await cache.read()
        with self.assertRaises(TimeoutError):
            await cache.read(max_age=0)
        self.assertFalse(cache.snapshot.torrents)
        await cache.read()
        self.assertEqual(fetch.await_args_list, [call(0), call(1), call(0)])

    async def test_incomplete_delta_rejected(self):
        cache = ServerSync(AsyncMock(return_value={"rid": 3}))
        with self.assertRaises(ValueError):
            await cache.read()
        self.assertEqual(cache.snapshot.rid, 0)

    def test_outage_and_recovery(self):
        cache = ServerSync(AsyncMock())
        events = [cache.record_check(x) for x in [False, True, False, False, False, False, True, True]]
        self.assertEqual([x for x in events if x], ["offline", "online"])
