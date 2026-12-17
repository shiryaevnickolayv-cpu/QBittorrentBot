import unittest

from src.intake import valid_magnet, preview, selection, add_options


class TestIntake(unittest.TestCase):
    def test_links(self):
        link = "magnet:?xt=urn:btih:" + "a"*40
        self.assertTrue(valid_magnet(link))
        self.assertTrue(valid_magnet("magnet:?dn=X&xt=urn:btmh:1220" + "a"*64))
        self.assertFalse(valid_magnet(link + "\n" + link))
        self.assertFalse(valid_magnet("https://example.org"))
        self.assertFalse(valid_magnet("magnet:?xt=bad"))

    def test_priorities(self):
        draft = preview({"hash": "a"*40, "info": {"name": "x", "files": [
            {"length": 45, "path": "b"}, {"length": 50, "path": "a", "priority": 0}]}})
        self.assertEqual(selection(draft["files"]), (1, 45))
        self.assertEqual(add_options(draft)["file_priorities"], [1, 0])
        draft["files"][0]["priority"] = 0
        with self.assertRaises(ValueError):
            add_options(draft)

    def test_reject_empty(self):
        with self.assertRaises(ValueError):
            preview({"hash": "all", "info": {"files": []}})
