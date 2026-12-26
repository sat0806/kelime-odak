import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from importlib.util import find_spec


@unittest.skipUnless(find_spec("PySide6"), "PySide6 kurulu değil")
class WindowTests(unittest.TestCase):
    def test_reader(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import kelime_odak as ko
        app = ko.QApplication.instance() or ko.QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(ko, "BASE", root), patch.object(ko, "STATE_FILE", root / "test.json"):
                window = ko.Reader()
                window.show()
                words = "İlk iki. Üç dört beş.".split()
                window.group = 3
                window.loaded((root / "test.txt", 1, None, words, [5], ["Metin"],
                               None, 0, 0, ko.Timing(words)))
                app.processEvents()
                self.assertEqual(window.group_end(), 2)
                window.play_pause()
                window.advance()
                self.assertEqual(window.pos, 2)
                window.advance()
                self.assertTrue(window.complete)
                self.assertIn("Kalan ≈ 0 dk 00 sn", window.eta.text())
                self.assertEqual(sum(day["words"] for day in window.state["_stats"].values()), 5)
                window.back_sentence()
                self.assertEqual(window.pos, 2)
                window.close()
