import unittest
from types import SimpleNamespace as NS

from src.fleet import Fleet, apply_rules, marker, prefix


class Root(NS):
    def model_copy(self, update):
        return NS(**(vars(self) | update))


class TestFleet(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Root(client="default", servers={"nas": NS(allowed_users=[2])},
                         users=[NS(user_id=1), NS(user_id=2)], _generation=0)
        self.pool = Fleet(self.root)

    def test_denied(self):
        self.assertEqual(self.pool.available(1), ["main"])
        with self.assertRaises(PermissionError):
            self.pool.select(1, "nas", 11)
        self.assertEqual(self.pool.available(3), [])

    def test_old_buttons_and_reload(self):
        self.pool.select(2, "main", 1)
        self.pool.select(2, "nas", 20)
        self.assertIsNone(self.pool.current(2, 19))
        self.assertEqual(self.pool.current(2, 20)._server_id, "nas")
        self.root._generation += 1
        self.assertIsNone(self.pool.current(2, 21))

    def test_namespaces(self):
        a = self.pool.select(1, "main", 1)
        b = self.pool.select(2, "nas", 1)
        self.assertEqual(marker(a, "hash"), "hash")
        self.assertNotEqual(marker(a, "hash"), marker(b, "hash"))
        self.assertEqual(prefix(b), "[nas] ")
        a._sync = "cached"
        self.assertIsNone(b._sync)
        self.assertEqual(self.pool.current(1, 2).client, "default")

    def test_preview_rules(self):
        profile = self.pool.select(2, "nas", 1)
        profile.rules = [NS(server="nas", contains="КИНО", category="Films",
                            stopped=True, sequential=False, top=True)]
        d = dict(title="Кино 2026", categories=["Films"])
        apply_rules(profile, d)
        self.assertEqual(d["category"], "Films")
        self.assertTrue(d["stopped"])
        d["category"] = "Manual"
        apply_rules(profile, d)
        self.assertEqual(d["category"], "Manual")
        profile._server_id = "main"
        other = dict(title="Кино", categories=["Films"])
        apply_rules(profile, other)
        self.assertNotIn("category", other)

    async def test_job_recipients(self):
        seen = {}
        async def collect(settings):
            seen[settings._server_id] = [u.user_id for u in settings.users]
        await self.pool.run(collect)
        self.assertEqual(seen, {"main": [1, 2], "nas": [2]})
