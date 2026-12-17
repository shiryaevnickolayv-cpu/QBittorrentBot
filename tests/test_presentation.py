import unittest
from dataclasses import asdict, replace

from src.bot.presentation import View, card, dashboard
from src.client_manager.entities.torrent import Torrent
from src.server_sync import Snapshot
from src.utils import paginate


class TestPresentation(unittest.TestCase):
    def setUp(self):
        self.a = Torrent("a", "Море 2024", .5, 5, 0, "downloading", 2048, 120, "Кино", 7, 2, .4, 100)
        self.b = Torrent("b", "Атлас 2025", 1, 0, 20, "uploading", 1024, 0, "", 3, 5, 2, 200)

    def test_multi_word(self):
        self.assertEqual(View(1, query="24  МОРЕ").apply([self.a, self.b]), [self.a])
        self.assertFalse(View(1, query="24 атлас").apply([self.a, self.b]))

    def test_sorts_do_not_mutate_source(self):
        source = [self.a, self.b]
        for order in ["speed", "name", "progress", "added"]:
            self.assertEqual(View(1, order=order).apply(source), [self.b, self.a])
        self.assertEqual(View(1, order="size").apply(source), [self.a, self.b])
        self.assertEqual(source, [self.a, self.b])

    def test_restore_message_scope(self):
        old = View(10, "completed", 2, "2025", "name")
        payload = {"browse": asdict(old)}
        self.assertEqual(View.restore(payload, 10), old)
        self.assertEqual(View.restore(payload, 20), View(20))

    def test_page_after_filter(self):
        items = [replace(self.a, name=f"Море {i:02}", hash=str(i)) for i in range(11)] + [self.b]
        view = View(10, page=2, query="Море", order="name")
        rows, page, pages = paginate(view.apply(items), view.page)
        self.assertEqual(([t.hash for t in rows], page, pages), (["8", "9", "10"], 2, 2))

    def test_dashboard(self):
        snap = Snapshot(1, {"a": self.a, "b": replace(self.b, state="missingFiles")},
                        {"free_space_on_disk": 1024, "dl_info_speed": 5, "up_info_speed": 20})
        text = dashboard(snap, True)
        self.assertIn("Ошибки   <b>1</b>", text)
        self.assertIn("КБ", text)
        self.assertIn("🔴", dashboard(None, True))
        self.assertIn("—", dashboard(Snapshot(), True))

    def test_card(self):
        text = card(replace(self.a, name="<x>", category="A & B"), "Загрузка", True)
        for expected in ["&lt;x&gt;", "A &amp; B", "50%", "Сиды 7", "Пиры 2", "2 мин"]:
            self.assertIn(expected, text)
        self.assertNotIn("⏳", card(self.b, "Seeding", False))
