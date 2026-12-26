from pathlib import Path
import tempfile
import unittest

from extractor import parse_document
from okuma import Timing, build_tokens, duration, group_stop, sentence_start


class ReadingTests(unittest.TestCase):
    def test_minutes(self):
        timing = Timing(["kelime"] * 600)
        self.assertEqual(timing.remaining(0, 200), 180000)
        self.assertEqual(timing.remaining(400, 200), 60000)
        self.assertEqual(timing.remaining(600, 200), 0)

    def test_punctuation(self):
        timing = Timing(["Merhaba,", "dünya!”", "Bitti"])
        self.assertEqual([timing.delay(i, 200) for i in range(3)], [375, 495, 300])
        self.assertEqual(timing.remaining(1, 200), 795)

    def test_speed_change_and_seek(self):
        words = ["bir", "iki:", "üç…", "dört?)", "beş;", "altı.", "son"]
        timing = Timing(words)
        for speed in (100, 190, 201, 650):
            for pos in range(len(words)+1):
                self.assertEqual(timing.remaining(pos, speed),
                                 sum(timing.delay(i, speed) for i in range(pos, len(words))))

    def test_groups(self):
        words = "Bu cümle. Sonraki üç kelime".split()
        self.assertEqual(group_stop(words, 0, 3, 5), 2)
        self.assertEqual(group_stop(words, 2, 3, 4), 4)
        self.assertEqual(group_stop(words, 2, 3, 5), 5)
        timing = Timing(words)
        self.assertEqual(timing.delay(0, 191, 2)+timing.delay(2, 191, 3), timing.remaining(0, 191))

    def test_sentence(self):
        words = "Merhaba! Dr. Kaya burada.".split()
        self.assertEqual(sentence_start(words, 3), 1)
        self.assertEqual(sentence_start(words, 0), 0)

    def test_options(self):
        timing = Timing(["okuyabileceklerimiz."])
        timing.punctuation = False
        self.assertEqual(timing.remaining(0, 200), 300)
        timing.adaptive = True
        self.assertEqual(timing.remaining(0, 200), 480)
        timing.punctuation = True
        self.assertEqual(timing.remaining(0, 200), 675)

    def test_budget(self):
        timing = Timing(["a"]*1000)
        self.assertEqual(timing.target_speed(0, 5), 200)
        self.assertEqual(timing.target_speed(10, 3), 330)
        self.assertIsNone(timing.target_speed(0, 1))
        self.assertEqual(timing.target_speed(990, 5), 100)

    def test_two_columns(self):
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "columns.pdf"
            with fitz.open() as doc:
                page = doc.new_page(width=600, height=800)
                for x, prefix in ((40, "L"), (340, "R")):
                    for i in range(3):
                        page.insert_text((x, 200+i*40), prefix+str(i))
                doc.save(path)
            sections = parse_document(path, columns=True)[0]
            self.assertEqual(build_tokens(sections)[0], "L0 L1 L2 R0 R1 R2".split())

    def test_display(self):
        self.assertEqual(duration(0), "0 dk 00 sn")
        self.assertEqual(duration(1), "0 dk 01 sn")
        self.assertEqual(duration(59999), "1 dk 00 sn")
        self.assertEqual(duration(3601000), "60 dk 01 sn")

    def test_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "örnek.txt"
            path.write_text("İlk satır.\nİkinci satır!", encoding="utf-8")
            words, ends, labels = build_tokens(parse_document(path)[0])
            self.assertEqual(ends, [4])
            self.assertEqual(Timing(words).remaining(0, 200), 1590)

    def test_pdf_range(self):
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.pdf"
            with fitz.open() as doc:
                for text in ("First page.", "Second page only."):
                    doc.new_page().insert_text((80, 300), text)
                doc.save(path)
            words, ends, labels = build_tokens(parse_document(path, 2, 2)[0])
            self.assertEqual(labels, ["Sayfa 2"])
            self.assertEqual(words, ["Second", "page", "only."])


if __name__ == "__main__":
    unittest.main()
