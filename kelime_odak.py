#!/usr/bin/env python3
"""Kelime Odak: offline EPUB/PDF/TXT reader with one-word RSVP display.

MIT License. PySide6; PDF extraction uses PyMuPDF.
"""
from __future__ import annotations

import bisect
import hashlib
import html
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
import faulthandler
import zipfile

BASE = Path.home() / ".local" / "share" / "kelime-odak"
STATE_FILE = BASE / "ilerleme.json"
COLORS = {
    "bg": "#101827", "panel": "#1C2839", "ink": "#F1F5F9",
    "sub": "#9EB0C4", "accent": "#55C8D4", "gold": "#F7B86B",
    "line": "#354358", "green": "#98DBAE", "button": "#29394D",
}


def read_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_state(data):
    try:
        BASE.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(STATE_FILE)
    except OSError:
        pass


def storage_id(path, first, last):
    canonical = str(path.expanduser().resolve()) + ":" + str(first) + ":" + str(last)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


from PySide6.QtCore import Qt, QTimer, QObject, QThread, Signal, QSignalBlocker, Slot
from PySide6.QtGui import QKeySequence, QShortcut, QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QLineEdit, QSpinBox, QComboBox, QSlider, QProgressBar,
    QFileDialog, QMessageBox, QTextEdit, QInputDialog, QCheckBox, QDialog, QListWidget, QListWidgetItem)

from extractor import parse_document as extract_document
from okuma import build_tokens, Timing, duration, group_stop, sentence_start
from PySide6.QtGui import QPainter, QFontMetricsF, QColor, QFont
from PySide6.QtCore import QPointF
from datetime import date, timedelta

BG, FG, PALE, ACCENT, GOLD = "#101827", "#F1F5F9", "#9EB0C4", "#55C8D4", "#F7B86B"
SUPPORTED = {".pdf", ".epub", ".txt", ".md"}
EPUB_WORDS_PER_PAGE = 250


def pdf_page_total(path):
    try:
        info = subprocess.run(["pdfinfo", str(path)], capture_output=True, check=False, timeout=30)
        match = re.search(r"^Pages:\s*(\d+)", info.stdout.decode(errors="replace"), re.M)
        return int(match.group(1)) if match else None
    except (OSError, subprocess.TimeoutExpired):
        return None


class ReadWorker(QObject):
    ready = Signal(object)
    failed = Signal(str)
    finished = Signal()

    progress = Signal(str)

    def __init__(self, path, first, last, skip_notes=False, use_ocr=False, columns=False):
        super().__init__()
        self.path, self.first, self.last = path, first, last
        self.skip_notes = skip_notes
        self.use_ocr = use_ocr
        self.columns = columns

    @Slot()
    def work(self):
        try:
            sections, removed, ocr_pages = extract_document(
                self.path, self.first, self.last, self.skip_notes, self.use_ocr,
                progress_cb=self.progress.emit, columns=self.columns)
            words, ends, labels = build_tokens(sections)
            timing = Timing(words)
            if not words:
                raise ValueError("Metin çıkarılamadı. Taranmış PDF ise OCR gerekebilir.")
            total = pdf_page_total(self.path) if self.path.suffix.lower() == ".pdf" else None
            # Include path/range in data: the receiving @Slot executes on the GUI thread.
            self.ready.emit((self.path, self.first, self.last, words, ends, labels,
                             total, removed, ocr_pages, timing))
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.finished.emit()


class DropArea(QWidget):
    def __init__(self, reader):
        super().__init__()
        self.reader = reader
        self.setAcceptDrops(True)
        self.setMinimumHeight(145)
        self.setObjectName("drop")

    def dragEnterEvent(self, e):
        e.acceptProposedAction() if self.reader.good_drop(e.mimeData()) else e.ignore()

    def dragMoveEvent(self, e):
        e.acceptProposedAction() if self.reader.good_drop(e.mimeData()) else e.ignore()

    def dropEvent(self, e):
        self.reader.handle_drop(e)


class FocusStrip(QWidget):
    def __init__(self):
        super().__init__()
        self.parts = ("", "", "")
        self.fixed = True
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def display(self, words, fixed, before="", after=""):
        self.parts = before, " ".join(words), after
        self.fixed = fixed
        self.update()

    def paintEvent(self, event):
        before, text, after = self.parts
        if not text:
            return
        painter = QPainter(self)
        cx, cy = self.width()/2, self.height()/2
        focus = int(len(text) * (0.33 if " " not in text else 0.5))
        while focus > 0 and text[focus].isspace():
            focus -= 1
        pieces = text[:focus], text[focus], text[focus+1:]
        font = QFont("DejaVu Sans")
        font.setBold(True)
        for size in range(68, 7, -2):
            font.setPixelSize(size)
            fm = QFontMetricsF(font)
            widths = [fm.horizontalAdvance(t) for t in pieces]
            start = cx - (widths[0] + widths[1]/2 if self.fixed else sum(widths)/2)
            stop = start + sum(widths)
            if start >= 12 and stop <= self.width()-12:
                break
        if start < 0 or stop > self.width():
            painter.translate(cx, 0)
            painter.scale(max(1, cx-8) / max(cx-start, stop-cx), 1)
            painter.translate(-cx, 0)
        painter.setFont(font)
        baseline = cy + (fm.ascent()-fm.descent())/2
        x = start
        for piece, color, w in zip(pieces, (FG, GOLD, FG), widths):
            painter.setPen(QColor(color))
            painter.drawText(QPointF(x, baseline), piece)
            x += w
        font.setPixelSize(22)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor(PALE))
        fm = QFontMetricsF(font)
        y = cy + (fm.ascent()-fm.descent())/2
        if fm.horizontalAdvance(before) < start - 30:
            painter.drawText(QPointF(start - 24 - fm.horizontalAdvance(before), y), before)
        if stop + 30 + fm.horizontalAdvance(after) < self.width():
            painter.drawText(QPointF(stop + 24, y), after)
        painter.end()


class Reader(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Kelime Odak – PDF / EPUB")
        self.resize(1050, 760)
        self.setMinimumSize(790, 610)
        self.setAcceptDrops(True)
        self.words, self.ends, self.labels = [], [], []
        self.path = self.key = self.pdf_total = None
        self.first, self.last, self.pos = 1, None, 0
        self.state = read_state()
        self.pref = self.state.setdefault("_preferences", {})
        self.resume = False
        self.group = int(self.pref.get("group", 1))
        self.active = self.loading = False
        self.elapsed, self.last_tick = 0.0, None
        self.thread = self.worker = None
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setSingleShot(True)
        self.complete = False
        self.timer.timeout.connect(self.advance)
        self.setup()
        self.redraw()
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self.open_dialog)
        QShortcut(QKeySequence("Space"), self, activated=self.play_pause)
        QShortcut(QKeySequence("Left"), self, activated=lambda: self.skip(-10))
        QShortcut(QKeySequence("Right"), self, activated=lambda: self.skip(10))

    def setup(self):
        self.setStyleSheet(f"""
        QWidget {{ background:{BG}; color:{FG}; font:11pt 'DejaVu Sans'; }}
        QLabel#page {{ color:{GOLD}; font-size:20pt; font-weight:bold; }}
        QWidget#drop {{ border:2px dashed #40546C; border-radius:13px; }}
        QCheckBox {{ color:{PALE}; font-size:10pt; spacing:9px; }}
        QCheckBox::indicator {{ width:17px; height:17px; }}
        QPushButton {{ background:#2B3A50; border:none; border-radius:8px; padding:10px; font-weight:bold; }}
        QPushButton:hover {{ background:#40546C; }}
        QPushButton#primary {{ background:{ACCENT}; color:{BG}; }}
        QLineEdit,QSpinBox,QComboBox {{ background:#1C293B; border:1px solid #40546C; border-radius:5px; padding:5px; }}
        QProgressBar {{ background:#354358; border:0; border-radius:5px; height:10px; }}
        QProgressBar::chunk {{ background:{ACCENT}; border-radius:5px; }}
        QSlider::groove:horizontal {{ height:6px; background:#354358; }}
        QSlider::handle:horizontal {{ background:{ACCENT}; width:16px; margin:-5px 0; border-radius:8px; }}
        """)
        main = QWidget()
        main.setAcceptDrops(False)
        self.setCentralWidget(main)
        layout = QVBoxLayout(main)
        layout.setContentsMargins(25, 20, 25, 18)
        layout.setSpacing(9)
        head = QHBoxLayout()
        title = QLabel("KELİME ODAK")
        title.setStyleSheet("font-size:22pt; font-weight:bold")
        head.addWidget(title)
        head.addStretch()
        self.button(head, "Okuma ayarları", self.options)
        self.button(head, "Süre planla", self.plan)
        self.button(head, "İstatistikler", self.statistics)
        layout.addLayout(head)

        top = QHBoxLayout()
        open_btn = QPushButton("Dosya aç")
        open_btn.setObjectName("primary")
        open_btn.clicked.connect(self.open_dialog)
        top.addWidget(open_btn)
        self.open_btn = open_btn
        library_btn = QPushButton("Kitaplık")
        library_btn.clicked.connect(self.open_library)
        top.addWidget(library_btn)
        top.addWidget(QLabel("PDF sayfa aralığı:"))
        self.first_edit = QLineEdit("1")
        self.first_edit.setMaximumWidth(60)
        top.addWidget(self.first_edit)
        top.addWidget(QLabel("–"))
        self.last_edit = QLineEdit("")
        self.last_edit.setPlaceholderText("Son")
        self.last_edit.setMaximumWidth(75)
        top.addWidget(self.last_edit)
        self.columns = QCheckBox("Çift sütun")
        self.columns.setChecked(self.pref.get("columns", False))
        self.columns.setToolTip("Metin katmanlı PDF için açmadan önce seç. Sol sütun önce okunur.")
        self.columns.toggled.connect(self.extraction_settings_changed)
        top.addWidget(self.columns)
        top.addStretch()
        layout.addLayout(top)

        self.filename = QLabel("Henüz dosya seçilmedi")
        self.filename.setStyleSheet(f"color:{PALE}")
        layout.addWidget(self.filename)
        self.page = QLabel()
        self.page.setObjectName("page")
        self.page.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.page)
        self.section = QLabel()
        self.section.setStyleSheet(f"color:{PALE}")
        self.section.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.section)
        self.reader_area = DropArea(self)
        reading_row = QHBoxLayout(self.reader_area)
        self.strip = FocusStrip()
        reading_row.addWidget(self.strip)
        layout.addWidget(self.reader_area, 1)

        progress_row = QHBoxLayout()
        self.counter = QLabel("0 / 0 kelime")
        self.percent = QLabel("%0")
        progress_row.addWidget(self.counter)
        progress_row.addStretch()
        self.eta = QLabel("Kalan süre —")
        self.eta.setStyleSheet(f"color:{ACCENT}; font-weight:bold")
        self.eta.setToolTip("Seçili metin için tahmin. Noktalama beklemeleri dahil, molalar hariç.")
        progress_row.addWidget(self.eta)
        progress_row.addStretch()
        progress_row.addWidget(self.percent)
        layout.addLayout(progress_row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        self.scrub = QSlider(Qt.Horizontal)
        self.scrub.setRange(0, 0)
        self.scrub.sliderReleased.connect(self.scrub_done)
        layout.addWidget(self.scrub)

        actions = QHBoxLayout()
        self.button(actions, "← 10", lambda: self.skip(-10))
        self.play_btn = self.button(actions, "Başlat", self.play_pause)
        self.play_btn.setObjectName("primary")
        self.button(actions, "10 →", lambda: self.skip(10))
        self.button(actions, "↶ Cümle", self.back_sentence).setToolTip("Cümle başına dön · Ctrl+Sol")
        QShortcut(QKeySequence("Ctrl+Left"), self, activated=self.back_sentence)
        actions.addStretch()
        actions.addWidget(QLabel("Sayfa:"))
        self.jump = QSpinBox()
        self.jump.setRange(1, 1)
        actions.addWidget(self.jump)
        self.button(actions, "Git", self.jump_page)
        self.button(actions, "Metni göster", self.show_excerpt)
        self.button(actions, "Notlarım", self.show_notes)
        layout.addLayout(actions)

        settings = QHBoxLayout()
        settings.addWidget(QLabel("Hız"))
        self.speed = QSlider(Qt.Horizontal)
        self.speed.setRange(100, 650)
        self.speed.setValue(self.state.get("_preferences", {}).get("speed", 190))
        self.speed.setMaximumWidth(240)
        settings.addWidget(self.speed)
        self.speed_text = QLabel(f"{self.speed.value()} kelime/dk")
        self.speed.valueChanged.connect(self.speed_changed)
        settings.addWidget(self.speed_text)
        settings.addStretch()
        settings.addWidget(QLabel("Odak seansı"))
        self.session = QComboBox()
        for n in (2, 5, 10):
            self.session.addItem(f"{n} dakika", n)
        self.session.addItem("Sonsuz", 0)  # Limitsiz: yalnızca kullanıcı veya metin sonu durdurur.
        preferences = self.state.get("_preferences", {})
        try:
            preferred_minutes = int(preferences.get("session_minutes", 5))
        except (ValueError, TypeError):
            preferred_minutes = 5
        preferred_index = self.session.findData(preferred_minutes)
        self.session.setCurrentIndex(preferred_index if preferred_index >= 0 else 1)
        self.session.currentIndexChanged.connect(self.session_changed)
        settings.addWidget(self.session)
        layout.addLayout(settings)
        self.neighbor_toggle = QCheckBox("Önceki ve sonraki kelimeyi göster")
        self.neighbor_toggle.setChecked(bool(preferences.get("show_neighbors", True)))
        self.neighbor_toggle.toggled.connect(self.toggle_neighbors)
        layout.addWidget(self.neighbor_toggle)
        extra = QHBoxLayout()
        self.notes_toggle = QCheckBox("Dipnot ve kaynakçayı atla (deneysel)")
        self.notes_toggle.setChecked(bool(preferences.get("skip_notes", True)))
        self.notes_toggle.toggled.connect(self.extraction_settings_changed)
        extra.addWidget(self.notes_toggle)
        self.ocr_toggle = QCheckBox("Taranmış PDF için OCR")
        self.ocr_toggle.setChecked(bool(preferences.get("use_ocr", True)))
        self.ocr_toggle.toggled.connect(self.extraction_settings_changed)
        extra.addWidget(self.ocr_toggle)
        extra.addStretch()
        layout.addLayout(extra)
        self.status = QLabel("")
        self.status.setStyleSheet("color:#98dbae")
        layout.addWidget(self.status)

    @staticmethod
    def button(layout, text, callback):
        button = QPushButton(text)
        button.clicked.connect(callback)
        layout.addWidget(button)
        return button

    def good_drop(self, mime):
        return not self.loading and mime.hasUrls() and any(
            u.isLocalFile() and Path(u.toLocalFile()).suffix.lower() in SUPPORTED
            for u in mime.urls())

    def dragEnterEvent(self, event):
        event.acceptProposedAction() if self.good_drop(event.mimeData()) else event.ignore()

    def dragMoveEvent(self, event):
        event.acceptProposedAction() if self.good_drop(event.mimeData()) else event.ignore()

    def dropEvent(self, event):
        self.handle_drop(event)

    def handle_drop(self, event):
        for url in event.mimeData().urls():
            if url.isLocalFile():
                target = Path(url.toLocalFile())
                if target.is_file() and target.suffix.lower() in SUPPORTED:
                    event.acceptProposedAction()
                    self.load(target)
                    return
        event.ignore()

    def open_dialog(self):
        if self.loading:
            return
        name, _ = QFileDialog.getOpenFileName(self, "Kitap seç", str(Path.home()),
            "Kitaplar (*.pdf *.epub *.txt *.md);;PDF (*.pdf);;EPUB (*.epub)")
        if name:
            self.load(Path(name))

    def load(self, path):
        if self.loading:
            return
        self.pause()
        try:
            if not path.is_file() or path.suffix.lower() not in SUPPORTED:
                raise ValueError("PDF, EPUB, TXT veya MD dosyası seç.")
            first = last = None
            if path.suffix.lower() == ".pdf":
                first = max(1, int(self.first_edit.text().strip() or "1"))
                last = int(self.last_edit.text()) if self.last_edit.text().strip() else None
                if last is not None and last < first:
                    raise ValueError("Son sayfa ilk sayfadan küçük olamaz.")
            else:
                first = 1
        except Exception as exc:
            QMessageBox.warning(self, "Dosya açılamadı", str(exc))
            return
        self.loading = True
        self.open_btn.setEnabled(False)
        self.status.setText("Dosya okunuyor...")
        self.thread = QThread(self)
        self.worker = ReadWorker(path, first, last,
                                 self.notes_toggle.isChecked(), self.ocr_toggle.isChecked(), self.columns.isChecked())
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.work)
        # Critical: connecting to bound, decorated QObject slots ensures that widgets
        # are only modified on the GUI thread, not from the PDF/EPUB worker thread.
        self.worker.ready.connect(self.loaded, Qt.QueuedConnection)
        self.worker.failed.connect(self.open_failed, Qt.QueuedConnection)
        self.worker.progress.connect(self.loading_status, Qt.QueuedConnection)
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.loading_finished)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.start()

    @Slot(str)
    def loading_status(self, message):
        if self.loading:
            self.status.setText(message)

    @Slot(object)
    def loaded(self, data):
        path, first, last, self.words, self.ends, self.labels, self.pdf_total, removed, ocr_pages, self.timing = data
        self.path, self.first, self.last = path, first, last
        self.key = storage_id(path, first, last)
        saved = self.state.get(self.key, {})
        resume_pos = int(saved.get("pos", 0))
        prev_total = int(saved.get("total", 0))
        if prev_total > 1 and prev_total != len(self.words):
            # Changing the note filter changes token counts; retain approximate progress.
            resume_pos = round(resume_pos * len(self.words) / prev_total)
        self.pos = max(0, min(len(self.words)-1, resume_pos))
        self.complete = bool(saved.get("complete")) and self.pos == len(self.words)-1
        self.resume = False
        self.elapsed = 0.0
        self.scrub.setRange(0, len(self.words)-1)
        if path.suffix.lower() == ".pdf":
            last_pdf_page = self.pdf_total or self.current_pdf_page(len(self.words)-1)
            self.jump.setRange(first, max(first, min(last or last_pdf_page, last_pdf_page)))
        else:
            total_estimate = max(1, (len(self.words)+EPUB_WORDS_PER_PAGE-1)//EPUB_WORDS_PER_PAGE)
            self.jump.setRange(1, total_estimate)
        self.filename.setText(path.name)
        self.setWindowTitle("Kelime Odak – " + path.name)
        message = f"{len(self.words):,} kelime hazır".replace(",", ".")
        if removed:
            message += f" · {removed} dipnot/kaynakça satırı atlandı"
        if ocr_pages:
            message += f" · {ocr_pages} sayfa OCR ile okundu"
        self.status.setText(message)
        self.redraw()
        self.save()
        self.ensure_cover(path)

    @Slot(str)
    def open_failed(self, problem):
        self.status.setText("Dosya açma hatası")
        QMessageBox.warning(self, "Dosya açılamadı", problem)

    @Slot()
    def loading_finished(self):
        self.loading = False
        self.open_btn.setEnabled(True)
        self.thread = self.worker = None

    def current_pdf_page(self, position):
        section = min(bisect.bisect_right(self.ends, position), len(self.labels)-1)
        number = re.search(r"\d+", self.labels[section])
        return int(number.group()) if number else 1

    def toggle_neighbors(self, enabled):
        self.state.setdefault("_preferences", {})["show_neighbors"] = bool(enabled)
        write_state(self.state)
        self.redraw()

    def session_changed(self, index):
        # Zero denotes unlimited reading. Store the choice across launches.
        minutes = int(self.session.itemData(index))
        self.state.setdefault("_preferences", {})["session_minutes"] = minutes
        write_state(self.state)
        # Switching the timer mode starts a fresh focus interval.
        if self.active:
            self.tick(time.monotonic(), 0)
        self.elapsed = 0.0
        self.status.setText("Sonsuz okuma: yalnızca duraklatınca veya metin bitince durur."
                            if minutes == 0 else f"Odak seansı: {minutes} dakika")

    def redraw(self):
        if not self.words:
            self.strip.display(["Dosyayı buraya bırak"], False)
            self.page.setText("")
            self.section.setText("")
            return
        self.update_time()
        if not self.active:
            self.play_btn.setText("Baştan oku" if self.complete else "Başlat")
        stop = self.group_end()
        show = self.neighbor_toggle.isChecked()
        before = self.words[self.pos-1] if show and self.pos else ""
        after = self.words[stop] if show and stop < len(self.words) else ""
        self.strip.display(self.words[self.pos:stop], self.pref.get("fixed", True), before, after)
        index = min(bisect.bisect_right(self.ends, self.pos), len(self.labels)-1)
        if self.path.suffix.lower() == ".pdf":
            current = self.current_pdf_page(self.pos)
            total = self.pdf_total or self.current_pdf_page(len(self.words)-1)
            self.page.setText(f"PDF SAYFASI  {current} / {total}")
            self.section.setText(f"Çalışma aralığı: {self.first}–{self.last or total} · PDF sayfa numarası")
            to_jump = current
        elif self.path.suffix.lower() == ".epub":
            current = self.pos//EPUB_WORDS_PER_PAGE + 1
            total = (len(self.words)+EPUB_WORDS_PER_PAGE-1)//EPUB_WORDS_PER_PAGE
            self.page.setText(f"EPUB TAHMİNİ SAYFA  {current} / {total}")
            self.section.setText(f"{self.labels[index]} · EPUB'da sabit sayfa yok (yaklaşık 250 kelime/sayfa)")
            to_jump = current
        else:
            self.page.setText("METİN")
            self.section.setText("TXT/MD için sabit sayfa numarası bulunmuyor")
            to_jump = self.pos//EPUB_WORDS_PER_PAGE + 1
        self.counter.setText(f"{stop:,} / {len(self.words):,} kelime".replace(",", "."))
        percent = 100*stop/len(self.words)
        self.percent.setText(f"%{percent:.1f}")
        self.progress.setValue(round(percent))
        if not self.scrub.isSliderDown():
            with QSignalBlocker(self.scrub):
                self.scrub.setValue(self.pos)
        with QSignalBlocker(self.jump):
            self.jump.setValue(max(self.jump.minimum(), min(self.jump.maximum(), to_jump)))

    def group_end(self):
        boundary = self.ends[bisect.bisect_right(self.ends, self.pos)]
        return group_stop(self.words, self.pos, self.group, boundary)

    def back_sentence(self):
        if not self.words:
            return
        target = sentence_start(self.words, self.pos)
        if target == self.pos and target:
            target = sentence_start(self.words, target-1)
        self.skip(target-self.pos)

    def options(self):
        self.pause()
        dialog = QDialog(self)
        dialog.setWindowTitle("Okuma ayarları")
        layout = QVBoxLayout(dialog)
        layout.setSpacing(16)
        toggles = {}
        for key, title, default in [
            ("fixed", "Sabit ORP · renkli harfi ortada tut", True),
            ("adaptive", "Adaptif hız · uzun kelimelerde yavaşla", False),
            ("punctuation", "Akıllı noktalama · virgül ve cümle sonunda bekle", True),
            ("context", "Bağlam tekrarı · devam ederken 3 kelime geri al", False),
        ]:
            box = QCheckBox(title)
            box.setChecked(self.pref.get(key, default))
            toggles[key] = box
            layout.addWidget(box)
        group = QComboBox()
        group.addItems(["Tek kelime", "2 kelime", "3 kelime"])
        group.setCurrentIndex(self.group-1)
        layout.addWidget(group)
        self.button(layout, "Kaydet", dialog.accept)
        if dialog.exec():
            self.pref.update({key: box.isChecked() for key, box in toggles.items()})
            self.pref["group"] = self.group = group.currentIndex()+1
            write_state(self.state)
            self.redraw()

    def plan(self):
        if not self.words or self.complete:
            QMessageBox.information(self, "Süre planla", "Önce bir metin aç veya başa dön.")
            return
        self.pause()
        dialog = QDialog(self)
        dialog.setWindowTitle("Kalan metni planla")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(f"{len(self.words)-self.pos:,} kelime kaldı. Molalar hariç.".replace(",", ".")))
        minutes = QSpinBox()
        minutes.setRange(1, 100000)
        minutes.setSuffix(" dakika")
        minutes.setValue(max(1, (self.timing.remaining(self.pos, self.speed.value())+59999)//60000))
        layout.addWidget(minutes)
        result = QLabel()
        layout.addWidget(result)
        apply = self.button(layout, "Önerilen hızı uygula", dialog.accept)

        def preview(value):
            speed = self.timing.target_speed(self.pos, value)
            ms = self.timing.remaining(self.pos, speed or 650)
            finish = time.strftime("%H:%M", time.localtime(time.time()+ms/1000))
            label = f"{speed} kelime/dk" if speed else "Hedefe ulaşılamıyor. En hızlı ayar 650 kelime/dk"
            result.setText(f"{label}\nTahmini süre {duration(ms)} · Bitiş {finish}")
            apply.setEnabled(speed is not None)

        minutes.valueChanged.connect(preview)
        preview(minutes.value())
        if dialog.exec():
            speed = self.timing.target_speed(self.pos, minutes.value())
            if speed:
                self.speed.setValue(speed)
                write_state(self.state)

    def tick(self, now, count):
        seconds = now-self.last_tick
        self.elapsed += seconds
        self.last_tick = now
        day = self.state.setdefault("_stats", {}).setdefault(date.today().isoformat(),
                                                            {"seconds": 0.0, "words": 0})
        day["seconds"] += seconds
        day["words"] += count

    def statistics(self):
        self.pause()
        stats = self.state.get("_stats", {})
        week = (date.today()-timedelta(days=6)).isoformat()
        lines = []
        for label, start in [("Bugün", date.today().isoformat()), ("Son 7 gün", week), ("Toplam", "")]:
            rows = [row for key, row in stats.items() if key >= start]
            words = sum(row["words"] for row in rows)
            seconds = sum(row["seconds"] for row in rows)
            rate = round(words*60/seconds) if seconds else 0
            lines.append(f"{label}\n{words} kelime · {duration(round(seconds*1000))} · {rate} kelime/dk")
        QMessageBox.information(self, "Okuma istatistikleri",
                                "\n\n".join(lines)+"\n\nTekrarlar dahil. Bekleme ve atlanan kelimeler hariç.")

    def speed_changed(self, value):
        self.state.setdefault("_preferences", {})["speed"] = value
        self.speed_text.setText(f"{value} kelime/dk")
        if self.words:
            self.update_time()

    def update_time(self):
        self.timing.adaptive = self.pref.get("adaptive", False)
        self.timing.punctuation = self.pref.get("punctuation", True)
        speed = self.speed.value()
        remaining = 0 if self.complete else self.timing.remaining(self.pos, speed)
        total = self.timing.remaining(0, speed)
        self.eta.setText(f"Kalan ≈ {duration(remaining)}   ·   Toplam ≈ {duration(total)}")

    def next_delay(self):
        return self.timing.delay(self.pos, self.speed.value(), self.group_end()-self.pos)

    def play_pause(self):
        if self.active:
            self.pause()
            self.resume = True
        elif not self.words:
            self.open_dialog()
        elif not self.loading:
            if self.complete:
                self.complete = False
                self.pos = 0
                self.elapsed = 0
                self.status.clear()
                self.redraw()
            elif self.resume and self.pref.get("context", False):
                self.pos = max(0, self.pos-3)
                self.redraw()
            self.resume = False
            self.active = True
            self.last_tick = time.monotonic()
            self.play_btn.setText("Duraklat")
            self.timer.start(self.next_delay())

    def pause(self):
        self.resume = False
        self.timer.stop()
        if self.active and self.last_tick is not None:
            self.tick(time.monotonic(), 0)
        self.active = False
        self.last_tick = None
        self.play_btn.setText("Baştan oku" if self.complete else "Başlat")
        self.save()

    def advance(self):
        if not self.active:
            return
        now = time.monotonic()
        stop = self.group_end()
        self.tick(now, stop-self.pos)
        session_minutes = self.session.currentData()
        if stop >= len(self.words):
            self.pos = len(self.words)-1
            self.complete = True
            self.pause()
            self.redraw()
            self.status.setText("Seçili metin tamamlandı.")
            return
        self.pos = stop
        if session_minutes and self.elapsed >= 60 * session_minutes:
            self.pause()
            self.elapsed = 0
            self.redraw()
            self.resume = True
            self.remember()
            return
        self.redraw()
        if self.pos % 20 < self.group:
            self.save()
        self.timer.start(self.next_delay())

    def skip(self, count):
        if self.words:
            self.pause()
            self.complete = False
            self.status.clear()
            self.pos = max(0, min(len(self.words)-1, self.pos+count))
            self.redraw()
            self.save()

    def scrub_done(self):
        if self.words:
            self.pause()
            self.complete = False
            self.status.clear()
            self.pos = self.scrub.value()
            self.redraw()
            self.save()

    def jump_page(self):
        if not self.words:
            return
        self.pause()
        self.complete = False
        self.status.clear()
        target = self.jump.value()
        if self.path.suffix.lower() == ".pdf":
            pages = [int(re.search(r"\d+", label).group()) for label in self.labels]
            idx = min(bisect.bisect_left(pages, target), len(pages)-1)
            self.pos = 0 if idx == 0 else self.ends[idx-1]
            if target != pages[idx]:
                self.status.setText(f"{target}. sayfada metin yok veya seçili aralık dışında; {pages[idx]}. sayfaya gidildi.")
        else:
            self.pos = max(0, min(len(self.words)-1, (target-1)*EPUB_WORDS_PER_PAGE))
        self.redraw()
        self.save()

    def save(self):
        if self.key:
            entry = self.state.setdefault(self.key, {})
            entry.update({"complete": self.complete, "file": str(self.path), "pos": self.pos, "total": len(self.words),
                          "first": self.first, "last": self.last,
                          "skip_notes": self.notes_toggle.isChecked(),
                          "use_ocr": self.ocr_toggle.isChecked(),
                          "updated": time.strftime("%Y-%m-%d %H:%M")})
            write_state(self.state)

    def remember(self):
        note, ok = QInputDialog.getMultiLineText(
            self, "Odak kontrolü", "Okuduklarından hatırladığın 1–2 bilgiyi yaz (isteğe bağlı):")
        if self.key and ok and note.strip():
            entry = self.state.setdefault(self.key, {})
            entry.setdefault("notes", []).append({"date": time.strftime("%Y-%m-%d %H:%M"),
                                                    "position": self.pos+1, "note": note.strip()[:3000]})
            self.save()
        self.status.setText("Odak seansı tamamlandı. Hazır olduğunda devam et.")

    def extraction_settings_changed(self, _enabled):
        pref = self.state.setdefault("_preferences", {})
        pref["columns"] = self.columns.isChecked()
        pref["skip_notes"] = self.notes_toggle.isChecked()
        pref["use_ocr"] = self.ocr_toggle.isChecked()
        write_state(self.state)
        if self.path:
            self.status.setText("Değişikliği uygulamak için kitabı yeniden aç.")

    def ensure_cover(self, path):
        """Keep a small cached thumbnail for the user's library."""
        try:
            folder = BASE / "covers"
            folder.mkdir(parents=True, exist_ok=True)
            dest = folder / (hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()[:24] + ".png")
            if dest.is_file():
                return dest
            pix = QPixmap()
            if path.suffix.lower() == ".pdf":
                try:
                    import fitz
                except ImportError:
                    import pymupdf as fitz
                with fitz.open(path) as doc:
                    if len(doc):
                        p = doc[0].get_pixmap(matrix=fitz.Matrix(.6, .6), alpha=False)
                        pix.loadFromData(p.tobytes("png"))
            elif path.suffix.lower() == ".epub":
                with zipfile.ZipFile(path) as z:
                    choices = [name for name in z.namelist()
                               if name.lower().endswith((".png", ".jpg", ".jpeg")) and "cover" in name.lower()]
                    if choices and z.getinfo(choices[0]).file_size < 8_000_000:
                        pix.loadFromData(z.read(choices[0]))
            if not pix.isNull():
                pix.scaled(64, 86, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(str(dest), "PNG")
                return dest
        except Exception:
            pass
        return None

    def open_library(self):
        """Open any previously read book, retaining its read range and progress."""
        self.pause()
        entries = [(key, value) for key, value in self.state.items()
                   if isinstance(value, dict) and not key.startswith("_") and value.get("file")]
        entries.sort(key=lambda item: item[1].get("updated", ""), reverse=True)
        dialog = QDialog(self)
        dialog.setWindowTitle("Kitaplığım")
        dialog.resize(740, 540)
        main = QVBoxLayout(dialog)
        main.addWidget(QLabel("Kitaplığım — dosyalar bilgisayarında kalır"))
        search = QLineEdit()
        search.setPlaceholderText("Kitap ara...")
        main.addWidget(search)
        books = QListWidget()
        from PySide6.QtCore import QSize
        books.setIconSize(QSize(64, 86))
        main.addWidget(books, 1)
        for key, record in entries:
            path = Path(record["file"])
            done = int(record.get("pos", 0)) + 1
            total = max(1, int(record.get("total", 0)))
            pct = min(100, round(done * 100 / total))
            info = f"{path.suffix.upper()[1:]} · %{pct} okundu · {record.get('updated', '-')}"
            if not path.is_file():
                info += " · DOSYA BULUNAMADI"
            if record.get("first", 1) != 1 or record.get("last"):
                info += f" · PDF {record.get('first',1)}–{record.get('last') or 'son'}"
            item = QListWidgetItem(f"{path.stem}\n{info}")
            item.setData(Qt.UserRole, key)
            item.setSizeHint(QSize(560, 100))
            cover = self.ensure_cover(path) if path.is_file() else None
            if cover:
                item.setIcon(QIcon(str(cover)))
            books.addItem(item)
        def filter_books(value):
            v = value.casefold()
            for idx in range(books.count()):
                item = books.item(idx)
                item.setHidden(v not in item.text().casefold())
        search.textChanged.connect(filter_books)
        actions = QHBoxLayout()
        open_button = QPushButton("Seçili kitabı aç")
        remove_button = QPushButton("Kitaplıktan kaldır")
        close_button = QPushButton("Kapat")
        actions.addWidget(open_button)
        actions.addWidget(remove_button)
        self.button(actions, "↶ Cümle", self.back_sentence).setToolTip("Cümle başına dön · Ctrl+Sol")
        QShortcut(QKeySequence("Ctrl+Left"), self, activated=self.back_sentence)
        actions.addStretch()
        actions.addWidget(close_button)
        main.addLayout(actions)
        def open_selected():
            item = books.currentItem()
            if item is None:
                return
            entry = self.state.get(item.data(Qt.UserRole), {})
            path = Path(entry.get("file", ""))
            if not path.is_file():
                QMessageBox.warning(dialog, "Dosya bulunamadı", f"Bu kitap taşınmış veya silinmiş:\n{path}")
                return
            self.first_edit.setText(str(entry.get("first") or 1))
            self.last_edit.setText(str(entry.get("last") or ""))
            self.notes_toggle.setChecked(bool(entry.get("skip_notes", self.notes_toggle.isChecked())))
            self.ocr_toggle.setChecked(bool(entry.get("use_ocr", self.ocr_toggle.isChecked())))
            dialog.accept()
            self.load(path)
        def remove_selected():
            item = books.currentItem()
            if item is None:
                return
            key = item.data(Qt.UserRole)
            if QMessageBox.question(dialog, "Kitaplıktan kaldır", "Bu kitabın okuma konumu ve notları da silinsin mi?\nOrijinal dosya silinmeyecek.") != QMessageBox.Yes:
                return
            if key == self.key:
                self.key = None
            self.state.pop(key, None)
            write_state(self.state)
            books.takeItem(books.row(item))
        open_button.clicked.connect(open_selected)
        books.itemDoubleClicked.connect(lambda _: open_selected())
        remove_button.clicked.connect(remove_selected)
        close_button.clicked.connect(dialog.reject)
        dialog.exec()

    def show_excerpt(self):
        if not self.words:
            return
        self.pause()
        window = QTextEdit(self)
        window.setWindowFlag(Qt.Window, True)
        window.setReadOnly(True)
        window.setWindowTitle("Metni incele")
        window.resize(820, 560)
        window.setPlainText(" ".join(self.words[max(0,self.pos-220):min(len(self.words),self.pos+120)]))
        window.show()
        self.excerpt_window = window

    def show_notes(self):
        self.pause()
        notes = self.state.get(self.key, {}).get("notes", []) if self.key else []
        window = QTextEdit(self)
        window.setWindowFlag(Qt.Window, True)
        window.setReadOnly(True)
        window.setWindowTitle("Notlarım")
        window.resize(720, 500)
        window.setPlainText("\n\n".join(f"{n.get('date','')} · {n.get('position',0)}. kelime\n{n.get('note','')}" for n in notes)
                       if notes else "Henüz not yok.")
        window.show()
        self.notes_window = window

    def closeEvent(self, event):
        if self.loading and self.thread and self.thread.isRunning():
            QMessageBox.information(self, "Dosya işleniyor", "Dosyanın açılması tamamlandıktan sonra kapatabilirsin.")
            event.ignore()
            return
        self.pause()
        write_state(self.state)
        super().closeEvent(event)


def main():
    log_dir = Path.home() / ".local" / "state" / "kelime-odak"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "hata.log"
    fault_log = open(log_path, "a", encoding="utf-8", buffering=1)
    faulthandler.enable(file=fault_log, all_threads=True)

    def exception_handler(kind, value, tb):
        traceback.print_exception(kind, value, tb)
        traceback.print_exception(kind, value, tb, file=fault_log)
        fault_log.flush()
        try:
            QMessageBox.critical(None, "Beklenmeyen hata",
                f"Bir hata oluştu. Ayrıntı: {log_path}\n\n{value}")
        except Exception:
            pass

    sys.excepthook = exception_handler
    app = QApplication(sys.argv)
    app.setApplicationName("Kelime Odak")
    window = Reader()
    window.show()
    if len(sys.argv) > 1:
        target = Path(sys.argv[1]).expanduser()
        if target.is_file():
            QTimer.singleShot(200, lambda: window.load(target))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
