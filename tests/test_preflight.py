import tempfile
import unittest
from pathlib import Path

import yaml

from src.fleet import Fleet
from src.preflight import validate


class TestDeployment(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "config.yml"
        self.cfg = yaml.safe_load((Path(__file__).parents[1] / "config.example.yml").read_text(encoding="utf-8"))

    def load(self):
        self.path.write_text(yaml.safe_dump(self.cfg), encoding="utf-8")
        return validate(self.path)

    def complete(self):
        self.cfg["telegram"]["bot_token"] = "111111:fixture"
        self.cfg["users"][0]["user_id"] = 42
        self.cfg["client"].update(host="http://localhost:8080", user="test", password="fixture")

    def test_example_rejected(self):
        with self.assertRaises(ValueError):
            self.load()

    def test_validate_runtime(self):
        self.complete()
        self.cfg["servers"] = {"nas": dict(self.cfg["client"], host="http://nas:8080", allowed_users=[42])}
        self.cfg["rules"] = [dict(server="nas", contains="S01", category="Series")]
        settings = self.load()
        fleet = Fleet(settings)
        self.assertEqual(fleet.available(42), ["main", "nas"])
        self.assertEqual(fleet.select(42, "nas", 20).client.host.host, "nas")
        settings.update_from(self.load())
        self.assertIsNone(fleet.current(42, 21))
        self.assertNotIn("_sync", settings.model_dump())

    def test_invalid_access(self):
        self.complete()
        self.cfg["servers"] = {"nas": dict(self.cfg["client"], allowed_users=[88])}
        with self.assertRaises(ValueError):
            self.load()

    def test_legacy_config(self):
        self.complete()
        self.cfg = {k: self.cfg[k] for k in ("client", "telegram", "redis", "users")}
        self.assertEqual(Fleet(self.load()).available(42), ["main"])

    def test_duplicate_user(self):
        self.complete()
        self.cfg["users"] *= 2
        with self.assertRaises(ValueError):
            self.load()
