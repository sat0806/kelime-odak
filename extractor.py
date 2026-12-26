#!/usr/bin/env python3
"""Book text extraction for Kelime Odak 6.

PDF: PyMuPDF extracts in page order with optional layout-aware footnote/reference
filtering, and uses Tesseract on pages without extractable text. All processing
is local. Filters are conservative heuristics, never a semantic guarantee.
"""
from __future__ import annotations

from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import html
import posixpath
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import unquote


def normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00ad", "")
    text = re.sub(r"(?<=[a-zA-ZçğıöşüÇĞİÖŞÜ])-\n(?=[a-zA-ZçğıöşüÇĞİÖŞÜ])", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


class EPUBText(HTMLParser):
    IGNORE = {"style", "script", "svg", "noscript", "head", "nav"}
    BREAK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "br", "tr", "section", "article"}

    def __init__(self, skip_notes=False):
        super().__init__(convert_charrefs=True)
        self.skip_notes = skip_notes
        self.depth = 0
        self.out = []
        self.refs = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        selectors = " ".join((attrs.get("class", ""), attrs.get("role", ""), attrs.get("epub:type", ""))).lower()
        markers = ("footnote", "endnote", "noteref", "doc-bibliography", "bibliography", "references")
        unwanted = self.skip_notes and (any(m in selectors for m in markers) or (tag in {"aside"} and "note" in selectors))
        if self.depth:
            self.depth += 1
        elif tag in self.IGNORE or unwanted:
            self.depth = 1
            if unwanted:
                self.refs += 1
        elif tag in self.BREAK:
            self.out.append("\n")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.depth:
            self.depth -= 1
        elif tag in self.BREAK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.depth:
            self.out.append(data)

    def text(self):
        return normalize_text(html.unescape("".join(self.out)))


def parse_epub(path, skip_notes=False, progress_cb=None):
    chapters = []
    count = 0
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        container = ET.fromstring(z.read("META-INF/container.xml"))
        rootfile = next((x.attrib.get("full-path") for x in container.iter() if x.tag.endswith("rootfile")), None)
        if not rootfile or rootfile not in names:
            raise ValueError("EPUB dosyasının içerik listesi okunamadı.")
        opf = ET.fromstring(z.read(rootfile))
        base = posixpath.dirname(rootfile)
        manifest = {}
        spine = []
        for node in opf.iter():
            if node.tag.endswith("item"):
                manifest[node.attrib.get("id", "")] = (unquote(node.attrib.get("href", "").split("#", 1)[0]),
                    node.attrib.get("media-type", ""), node.attrib.get("properties", ""))
            elif node.tag.endswith("itemref"):
                spine.append(node.attrib.get("idref", ""))
        for item_id in spine or list(manifest):
            href, mime, properties = manifest.get(item_id, ("", "", ""))
            if not href or "nav" in properties.split() or not ("html" in mime or href.lower().endswith((".xhtml", ".html", ".htm"))):
                continue
            entry = posixpath.normpath(posixpath.join(base, href))
            if entry not in names:
                continue
            parser = EPUBText(skip_notes)
            parser.feed(z.read(entry).decode("utf-8-sig", errors="replace"))
            count += parser.refs
            extracted = parser.text()
            if extracted:
                chapters.append((f"Bölüm {len(chapters)+1}", extracted))
    if not chapters:
        raise ValueError("EPUB içinde okunabilecek metin bulunamadı.")
    return chapters, count, 0


REFERENCE_HEAD = re.compile(r"^(?:kaynakça|kaynaklar|bibliyografya|references|bibliography|yararlanılan kaynaklar)\s*:?.*$", re.I)
REFERENCE_END = re.compile(r"^(?:(?:\d+\s*[.)]\s*)?bölüm\s+soruları|bu\s+bölümde\s+ne\s+öğrendik|\d{1,2}\.\s+[A-ZÇĞİÖŞÜ][A-ZÇĞİÖŞÜ\s]{4,}|[ivx]+\.\s+[A-ZÇĞİÖŞÜ][A-ZÇĞİÖŞÜ\s]{4,})$", re.I)
FOOT_MARK = re.compile(r"^(?:\d{1,3}|[¹²³⁴⁵⁶⁷⁸⁹⁰]{1,3})\s*$")
FOOT_PREFIX = re.compile(r"^(?:\d{1,3}|[¹²³⁴⁵⁶⁷⁸⁹⁰]{1,3})\s+[A-ZÇĞİÖŞÜ]")
PAGE_MARK = re.compile(r"^(?:(?:\d{1,4})|[ivxlcdm]{1,8})$", re.I)


def pdf_layout_lines(page, columns=False):
    # Request text only; embedded pictures would otherwise get copied into huge dicts.
    try:
        import fitz
    except ImportError:
        import pymupdf as fitz
    blocks = page.get_text("dict", sort=True, flags=fitz.TEXTFLAGS_TEXT).get("blocks", [])
    result = []
    for block in blocks:
        for ln in block.get("lines", []):
            spans = ln.get("spans", [])
            if not spans:
                continue
            txt = "".join(s.get("text", "") for s in spans).strip()
            if not txt:
                continue
            fontsize = sum(s.get("size", 0) * max(1, len(s.get("text", ""))) for s in spans) / sum(max(1, len(s.get("text", ""))) for s in spans)
            result.append({"t": txt, "x": ln["bbox"][0], "y": ln["bbox"][1],
                "right": ln["bbox"][2], "bottom": ln["bbox"][3], "size": fontsize, "spans": spans})
    # Order top-to-bottom; within each physical line, left-to-right.
    rows = sorted(result, key=lambda x: (round(x["y"] / 2) * 2, x["x"]))
    if not columns:
        return rows
    mid = page.rect.width / 2
    ordered, left, right = [], [], []
    for row in rows:
        if row["x"] >= mid - 3:
            right.append(row)
        elif row["right"] <= mid + 3:
            left.append(row)
        else:
            ordered.extend(left + right + [row])
            left, right = [], []
    return ordered + left + right


def _body_size(lines, height):
    # Prefer the most characters per font size among central page text.
    weights = Counter()
    for row in lines:
        if 0.1 * height <= row["y"] <= 0.8 * height and 7 <= row["size"] <= 25:
            weights[round(row["size"] * 2) / 2] += min(180, len(row["t"]))
    if not weights:
        return 10.0
    return weights.most_common(1)[0][0]


def _footnote_start(lines, page_height, body_font):
    """Identify the start of a clearly smaller-font bottom-of-page footnote cluster."""
    small = [r for r in lines if r["y"] >= page_height * .71 and
             5 <= r["size"] <= body_font * .88]
    if len(small) < 2:
        return None
    for row in small:
        if row["y"] > page_height * .965:
            continue
        if FOOT_MARK.match(row["t"]) or FOOT_PREFIX.match(row["t"]):
            # A citation marker must be accompanied by another small-font line
            # nearby, not an arbitrary standalone page/section number.
            near = [x for x in small if x is not row and
                    abs(x["y"] - row["y"]) <= 30 and len(x["t"]) >= 12]
            if near:
                return row["y"] - 2
    # Some books have a horizontal rule + several small reference lines without
    # a visible numeric marker. Avoid the more aggressive fallback to preserve content.
    return None


def _clean_inline_refs(row, body_font):
    """Remove a superscript citation marker if it is a separate, tiny digit span."""
    spans = row.get("spans", [])
    if len(spans) < 2:
        return row["t"]
    out = []
    for sp in spans:
        s = sp.get("text", "")
        if s.strip().isdigit() and len(s.strip()) <= 3 and sp.get("size", 99) <= body_font * .77:
            continue
        out.append(s)
    return "".join(out).strip()


def _filter_pdf_lines(lines, page_height, skip_notes, refs_active):
    if not skip_notes:
        return normalize_text("\n".join(x["t"] for x in lines)), refs_active, 0
    body = _body_size(lines, page_height)
    foot_y = _footnote_start(lines, page_height, body)
    kept = []
    ignored = 0
    for row in lines:
        txt = row["t"].strip()
        y = row["y"]
        # Page numbers on the top/bottom margin, separate from body numbers.
        if PAGE_MARK.fullmatch(txt) and (y < page_height * .085 or y > page_height * .935):
            ignored += 1
            continue
        # For a true footnote cluster, skip tiny text from that vertical point.
        if foot_y is not None and y >= foot_y and row["size"] <= body * .91:
            ignored += 1
            continue
        title = re.sub(r"\s+", " ", txt).strip().rstrip(".:")
        if REFERENCE_HEAD.fullmatch(title) and len(title) <= 36:
            refs_active = True
            ignored += 1
            continue
        if refs_active:
            if REFERENCE_END.fullmatch(title):
                refs_active = False
            else:
                ignored += 1
                continue
        txt = _clean_inline_refs(row, body)
        if txt:
            kept.append(txt)
    return normalize_text("\n".join(kept)), refs_active, ignored


def _pdf_ocr(page, ocr_lang, progress_cb=None):
    try:
        import fitz
    except ImportError:
        import pymupdf as fitz
    if shutil.which("tesseract") is None:
        raise RuntimeError("OCR için Tesseract eksik. Manjaro: sudo pacman -S tesseract tesseract-data-tur tesseract-data-eng")
    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False, colorspace=fitz.csRGB)
    image = pix.tobytes("png")
    try:
        run = subprocess.run(["tesseract", "stdin", "stdout", "-l", ocr_lang, "--psm", "3"],
                             input=image, capture_output=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise RuntimeError("OCR bir sayfada zaman aşımına uğradı.")
    if run.returncode:
        raise RuntimeError("OCR başarısız: " + run.stderr.decode(errors="replace")[-400:])
    return normalize_text(run.stdout.decode("utf-8", errors="replace"))


def parse_pdf(path, first=1, last=None, skip_notes=False, use_ocr=False, progress_cb=None, columns=False):
    try:
        import fitz
    except ImportError:
        try:
            import pymupdf as fitz
        except ImportError:
            raise RuntimeError("PDF okuma için PyMuPDF eksik. Manjaro: sudo pacman -S python-pymupdf")
    sections, removed, ocr_pages = [], 0, 0
    with fitz.open(path) as doc:
        if doc.needs_pass:
            raise ValueError("Şifreli PDF dosyaları desteklenmiyor.")
        end = min(last or len(doc), len(doc))
        if first > len(doc):
            raise ValueError(f"Dosya yalnızca {len(doc)} PDF sayfası içeriyor.")
        refs_active = False
        langs = subprocess.run(["tesseract", "--list-langs"], capture_output=True, timeout=15).stdout.decode(errors="replace") if use_ocr and shutil.which("tesseract") else ""
        has_tur = "tur" in langs.split()
        has_eng = "eng" in langs.split()
        language = "tur+eng" if has_tur and has_eng else "tur" if has_tur else "eng" if has_eng else None
        for n in range(first-1, end):
            if progress_cb and (n == first - 1 or n % 4 == 0):
                progress_cb(f"PDF sayfası {n+1}/{end} işleniyor...")
            page = doc[n]
            lines = pdf_layout_lines(page, columns)
            original = " ".join(row["t"] for row in lines)
            if len(original.strip()) < 45 and use_ocr:
                if language is None:
                    raise RuntimeError("OCR dil verisi yok. Manjaro: sudo pacman -S tesseract-data-tur tesseract-data-eng")
                if progress_cb:
                    progress_cb(f"OCR uygulanıyor: PDF sayfası {n+1}/{end}...")
                page_text = _pdf_ocr(page, language)
                ocr_pages += 1
                # OCR text doesn't retain reliable point sizes. Use conservative
                # line-oriented filtering only for obvious reference headings.
                if skip_notes and REFERENCE_HEAD.fullmatch(page_text.strip().split("\n", 1)[0].strip().rstrip(":.")):
                    refs_active = True
                if skip_notes and refs_active:
                    # Do not guess footnote boundaries in OCR pages.
                    content = page_text.splitlines()
                    for ln in content:
                        if REFERENCE_END.fullmatch(ln.strip()):
                            refs_active = False
                            break
                    if refs_active:
                        removed += len(content)
                        page_text = ""
            else:
                page_text, refs_active, count = _filter_pdf_lines(lines, float(page.rect.height), skip_notes, refs_active)
                removed += count
            if page_text.strip():
                sections.append((f"Sayfa {n+1}", page_text))
    if not sections:
        raise ValueError("PDF'den metin çıkarılamadı. OCR seçeneğini açıp yeniden dene.")
    return sections, removed, ocr_pages


def parse_document(path, first=1, last=None, skip_notes=False, use_ocr=False, progress_cb=None, columns=False):
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        return parse_pdf(path, first, last, skip_notes, use_ocr, progress_cb, columns)
    if ext == ".epub":
        return parse_epub(path, skip_notes, progress_cb)
    if ext in (".txt", ".md"):
        return [("Metin", normalize_text(path.read_text(encoding="utf-8-sig", errors="replace")))], 0, 0
    raise ValueError("PDF, EPUB, TXT veya MD dosyası seçin.")
