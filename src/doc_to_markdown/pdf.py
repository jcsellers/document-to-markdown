"""PDF -> Markdown, page by page.

Text pages: lines come from the PDF's own text layer (pdfplumber), in reading
order, with a two-column layout read column by column. Lines in a larger font
than the body become headings; bullets become list items; ruled tables become
Markdown tables (and rows of cells in ``tables``), and their text is not
repeated as prose. Pages with no text layer (scans) are read by OCR when the
buyer allows it, and only those pages count as OCR pages.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any, cast

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect

from doc_to_markdown.markdown import clean_rows, join_blocks, table_markdown, unhyphenate
from doc_to_markdown.models import Converted, DocStatus, Page, Table

Ocr = Callable[[Path, int], str]  # (pdf, 0-based page index) -> text
BULLET = re.compile(r"^\s*(?:[\u2022\u25aa\u25cf\u25e6\u2023\u2043\u2013\u2014*-]|o(?=\s)|\(cid:\d+\))\s*")
GLYPH = re.compile(r"\(cid:\d+\)")  # a character the PDF's font does not map to text
NUMBERED = re.compile(r"^\s*(?:\d{1,3}|[a-z])[.)]\s+")
MIN_TEXT_CHARS = 25  # a page with less text than this is treated as a scan
HEADING_RATIO = 1.2  # a line this much larger than the body text is a heading
PARAGRAPH_GAP = 1.6  # a vertical gap this many line heights apart starts a new paragraph
LINE_TOLERANCE = 3.0  # words whose tops are this close (points) sit on one line
COLUMN_GAP = 18.0  # a horizontal gap this wide (points) between words separates two columns


@dataclass
class Line:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float


def _segment(words: list[dict[str, Any]]) -> Line | None:
    text = " ".join(str(w["text"]) for w in words).strip()
    if BULLET.match(text) and GLYPH.match(text.lstrip()):
        text = "- " + GLYPH.sub("", text).strip()
    text = GLYPH.sub("", text).strip()
    sizes = [float(w.get("size", 0)) for w in words if not GLYPH.fullmatch(str(w["text"]))]
    if not text:
        return None
    return Line(
        text,
        min(float(w["x0"]) for w in words),
        max(float(w["x1"]) for w in words),
        min(float(w["top"]) for w in words),
        max(float(w["bottom"]) for w in words),
        median(sizes) if sizes else 0.0,
    )


def _lines(page: Any, keep: Callable[[dict[str, Any]], bool]) -> list[Line]:
    """Words grouped into lines by height, and a line split where a column gap runs through it."""
    words = cast(list[dict[str, Any]], page.filter(keep).extract_words(extra_attrs=["size"]))
    rows: list[list[dict[str, Any]]] = []
    for word in sorted(words, key=lambda w: (float(w["top"]), float(w["x0"]))):
        if rows and abs(float(rows[-1][0]["top"]) - float(word["top"])) <= LINE_TOLERANCE:
            rows[-1].append(word)
        else:
            rows.append([word])
    found: list[Line] = []
    for row in rows:
        row.sort(key=lambda w: float(w["x0"]))
        segment: list[dict[str, Any]] = [row[0]]
        for word in row[1:]:
            gap = float(word["x0"]) - float(segment[-1]["x1"])
            if gap > max(COLUMN_GAP, float(word.get("size", 10)) * 2.5):
                line = _segment(segment)
                if line:
                    found.append(line)
                segment = []
            segment.append(word)
        line = _segment(segment)
        if line:
            found.append(line)
    return found


def _reading_order(lines: list[Line], width: float) -> list[Line]:
    """Top to bottom; on a two-column page, the left column before the right one."""
    mid = width / 2
    left = [ln for ln in lines if ln.x1 <= mid + 4]
    right = [ln for ln in lines if ln.x0 >= mid - 4]
    if len(lines) < 8 or min(len(left), len(right)) < 0.3 * len(lines):
        return sorted(lines, key=lambda ln: (round(ln.top), ln.x0))
    columns = {id(ln) for ln in left + right}
    spanning = [ln for ln in lines if id(ln) not in columns]
    body_top = min(ln.top for ln in left + right)
    above = [ln for ln in spanning if ln.top < body_top]
    below = [ln for ln in spanning if ln.top >= body_top]
    by_top: Callable[[Line], float] = lambda ln: ln.top  # noqa: E731
    return (
        sorted(above, key=by_top)
        + sorted(left, key=by_top)
        + sorted(right, key=by_top)
        + sorted(below, key=by_top)
    )


def _heading_levels(sizes: list[float], body: float) -> dict[float, int]:
    larger = sorted({round(s, 1) for s in sizes if s >= body * HEADING_RATIO}, reverse=True)
    return {size: min(i + 1, 4) for i, size in enumerate(larger[:4])}


def _paragraphs(lines: list[Line], body: float, levels: dict[float, int]) -> list[tuple[float, str]]:
    """(top, markdown block) for each heading, list item or paragraph."""
    blocks: list[tuple[float, str]] = []
    current: list[str] = []
    start = 0.0
    previous: Line | None = None

    def close() -> None:
        if current:
            blocks.append((start, unhyphenate("\n".join(current)).replace("\n", " ")))
        current.clear()

    for line in lines:
        level = levels.get(round(line.size, 1))
        height = max(line.bottom - line.top, 1.0)
        gap = previous is not None and (line.top - previous.bottom) > height * (PARAGRAPH_GAP - 1)
        if BULLET.match(line.text) or NUMBERED.match(line.text):
            close()
            start, current[:] = line.top, [BULLET.sub("- ", line.text, count=1)]
        elif level and len(line.text) < 160:
            close()
            blocks.append((line.top, "#" * level + " " + line.text))
        else:
            if gap or previous is None or (previous and levels.get(round(previous.size, 1))):
                close()
                start = line.top
            current.append(line.text)
        previous = line
    close()
    return blocks


def _metadata(info: dict[str, Any]) -> dict[str, Any]:
    def text(key: str) -> str | None:
        value = info.get(key)
        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")
        if value is None:
            return None
        cleaned = str(value).strip()
        return None if not cleaned or cleaned.lower() in ("(unspecified)", "unknown", "untitled") else cleaned

    def date(key: str) -> str | None:
        raw = text(key)
        match = re.match(r"D?:?(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?", raw or "")
        if not match:
            return None
        y, mo, d, h, mi, sec = (
            int(p) if p else default for p, default in zip(match.groups(), (0, 1, 1, 0, 0, 0), strict=True)
        )
        try:
            return datetime(y, mo, d, h, mi, sec).isoformat()
        except ValueError:
            return None

    return {
        "title": text("Title"),
        "author": text("Author"),
        "subject": text("Subject"),
        "creator": text("Creator"),
        "producer": text("Producer"),
        "created_at": date("CreationDate"),
        "modified_at": date("ModDate"),
    }


def _inside(obj: dict[str, Any], boxes: list[tuple[float, float, float, float]]) -> bool:
    x = (float(obj.get("x0", 0)) + float(obj.get("x1", 0))) / 2
    y = (float(obj.get("top", 0)) + float(obj.get("bottom", 0))) / 2
    return any(x0 <= x <= x1 and top <= y <= bottom for x0, top, x1, bottom in boxes)


def convert(
    path: Path,
    wanted: Callable[[int], bool],
    ocr: Ocr | None,
    max_ocr_pages: int,
    password: str = "",
) -> Converted:
    """``wanted(n)`` says whether 1-based page ``n`` is converted; ``ocr`` None means no OCR."""
    try:
        document = pdfplumber.open(path, password=password or None)
    except Exception as exc:  # pdfminer raises many unrelated types for a damaged file
        causes = [exc, exc.__cause__, *exc.args]
        if any(isinstance(c, PDFPasswordIncorrect) for c in causes):
            reason = "the PDF is password-protected; give its password" if not password else "wrong password"
            return Converted("pdf", status=DocStatus.PASSWORD, reason=reason)
        return Converted(
            "pdf", status=DocStatus.UNREADABLE, reason=f"not a readable PDF: {type(exc).__name__}"
        )
    result = Converted("pdf")
    with document:
        info: Any = getattr(document, "metadata", None)
        result.metadata = _metadata(cast(dict[str, Any], info or {}))
        result.page_count = len(document.pages)
        selected = [(i, p) for i, p in enumerate(document.pages) if wanted(i + 1)]
        sizes = Counter(
            round(float(c.get("size", 0)), 1)
            for _, p in selected[:20]
            for c in p.chars
            if str(c.get("text")).strip()
        )
        body = sizes.most_common(1)[0][0] if sizes else 10.0
        levels = _heading_levels(list(sizes), body)
        ocr_used = 0
        for index, page in selected:
            if len(page.chars) < MIN_TEXT_CHARS:
                if ocr is not None and ocr_used < max_ocr_pages:
                    text = ocr(path, index).strip()
                    ocr_used += 1
                    result.pages.append(Page(index + 1, text, ocr=True))
                else:
                    result.pages.append(Page(index + 1, ""))
                continue
            found = page.find_tables()
            boxes = [cast(tuple[float, float, float, float], t.bbox) for t in found]
            blocks = _paragraphs(
                _reading_order(_lines(page, lambda o, b=boxes: not _inside(o, b)), float(page.width)),
                body,
                levels,
            )
            for table in sorted(found, key=lambda t: float(t.bbox[1])):
                rows = clean_rows(cast(list[list[object]], table.extract()))
                if len(rows) >= 2 and len(rows[0]) >= 2:
                    result.tables.append(Table(index + 1, rows))
                    # Text keeps its reading order; a table goes before the first text below it.
                    top = float(table.bbox[1])
                    at = next((i for i, (t, _) in enumerate(blocks) if t > top), len(blocks))
                    blocks.insert(at, (top, table_markdown(rows)))
            result.pages.append(Page(index + 1, join_blocks([text for _, text in blocks])))
    if not any(p.markdown.strip() for p in result.pages):
        result.status = DocStatus.EMPTY
        result.reason = (
            "no text layer; turn OCR on to read scanned pages"
            if ocr is None
            else "no text found, even by OCR"
        )
    return result
