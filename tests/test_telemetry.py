import unittest
from datetime import date, timedelta
from types import SimpleNamespace as NS

from src.telemetry import incidents, pending, sample, totals


class TestTelemetry(unittest.TestCase):
    def test_windows_and_reset(self):
        day = date(2026, 12, 17)
        history = {}
        for n in range(40):
            sample(history, dict(alltime_dl=n*10, alltime_ul=n*2), day-timedelta(days=39-n))
        self.assertEqual(totals(history, day, 7), (7, 70, 14))
        self.assertEqual(totals(history, day, 30), (30, 300, 60))
        self.assertEqual(len(history["days"]), 30)
        sample(history, dict(alltime_dl=0, alltime_ul=0), day)
        self.assertEqual(totals(history, day, 1), (1, 10, 2))

    def test_alerts(self):
        torrent = NS(hash="abc", state="stalledDL", progress=.2, category="film", dlspeed=0)
        snap = NS(server={"free_space_on_disk": 0}, torrents={"abc": torrent})
        history = {}
        self.assertEqual(incidents(history, snap, 0, 100, 1), {"disk": None})
        active = incidents(history, snap, 60, 100, 1)
        self.assertIn("idle:abc", active)
        self.assertFalse(pending(active, {"disk"}, {"idle", "disk"}, ["other"]))
        self.assertEqual(pending(active, {"disk"}, {"idle"}, ["film"]), {"idle:abc": torrent})
        self.assertFalse(pending(active, set(active), {"disk", "idle"}, []))
        torrent.progress = .3
        self.assertNotIn("idle:abc", incidents(history, snap, 120, 100, 1))
        torrent.state = "error"
        self.assertIn("error:abc", incidents(history, snap, 180, 100, 1))

    def test_no_false_alarm_after_outage(self):
        t = NS(hash="a", state="downloading", progress=.5, dlspeed=0)
        snap = NS(server={}, torrents={"a": t})
        history = {}
        incidents(history, snap, 0, 10, 30)
        self.assertFalse(incidents(history, snap, 2000, 10, 30))
