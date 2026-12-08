"""PDF -> Markdown, page by page.

Text pages: lines come from the PDF's own text layer (pdfplumber), in reading
order, with a two-column layout read column by column. Lines in a larger font
than the body become headings; bullets become list items; ruled tables become
Markdown tables (and rows of cells in ``tables``), and their text is not
repeated as prose. Pages with no text layer (scans) are read by OCR when the
buyer allows it, and only those pages count as OCR pages.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from statistics import median
from typing import Any, cast

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect

from doc_to_markdown.fastpage import fast_pages
from doc_to_markdown.markdown import clean_rows, join_blocks, table_markdown, unhyphenate
from doc_to_markdown.models import Converted, DocStatus, Page, Table
from doc_to_markdown.ruled import ruled_tables

Ocr = Callable[[Path, int], str]  # (pdf, 0-based page index) -> text
BULLET = re.compile(r"^\s*(?:[\u2022\u25aa\u25cf\u25e6\u2023\u2043\u2013\u2014*-]|o(?=\s)|\(cid:\d+\))\s*")
GLYPH = re.compile(r"\(cid:\d+\)")  # a character the PDF's font does not map to text
NUMBERED = re.compile(r"^\s*(?:\d{1,3}|[a-z])[.)]\s+")
MIN_TEXT_CHARS = 25  # a page with less text than this is treated as a scan
HEADING_RATIO = 1.2  # a line this much larger than the body text is a heading
PARAGRAPH_GAP = 1.6  # a vertical gap this many line heights apart starts a new paragraph
LINE_TOLERANCE = 3.0  # words whose tops are this close (points) sit on one line
MIN_GUTTER = 6.0  # points: LaTeX puts columns 10 apart, a word space is about 3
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


def _word_gap(words: list[dict[str, Any]]) -> float:
    """The median space between neighbouring words on a line."""
    gaps: list[float] = []
    ordered = sorted(words, key=lambda w: (round(float(w["top"])), float(w["x0"])))
    for a, b in pairwise(ordered):
        if (
            abs(float(a["top"]) - float(b["top"])) <= LINE_TOLERANCE
            and 0 < float(b["x0"]) - float(a["x1"]) < 20
        ):
            gaps.append(float(b["x0"]) - float(a["x1"]))
    return median(gaps) if gaps else 3.0


def _crossings(spans: list[tuple[float, float]], xs: range) -> dict[int, int]:
    """For each whole x in xs, how many spans have a < x < b: one pass, not one count per word per x."""
    lo, hi = xs.start, xs.stop  # xs is a step-1 range
    delta = [0] * (hi - lo + 1)
    for a, b in spans:
        first = max(math.floor(a) + 1, lo)  # smallest whole x above a
        last = min(math.ceil(b) - 1, hi - 1)  # largest whole x below b
        if first <= last:
            delta[first - lo] += 1
            delta[last - lo + 1] -= 1
    counts: dict[int, int] = {}
    running = 0
    for x in xs:
        running += delta[x - lo]
        counts[x] = running
    return counts


def _gutter(words: list[dict[str, Any]], width: float) -> float | None:
    """The x of a column gutter: a vertical strip near the middle that body text never crosses.

    Measured from where words sit, not from a fixed gap, because LaTeX and Word
    put columns only about one font size apart. Both sides must hold a quarter
    of the words in lines that fill their column, so a page of labels and
    values is not read as two columns.
    """
    if len(words) < 40 or width <= 0:
        return None
    spans = [(float(w["x0"]), float(w["x1"])) for w in words]
    candidates = range(int(width * 0.3), int(width * 0.7) + 1)
    crossing = _crossings(spans, candidates)
    allowed = len(words) * 0.03  # titles and captions may cross it
    runs: list[list[int]] = []
    for x in candidates:
        if crossing[x] <= allowed:
            if runs and runs[-1][-1] == x - 1:
                runs[-1].append(x)
            else:
                runs.append([x])
    if not runs:
        return None
    run = max(runs, key=len)  # the widest strip, not a chance alignment of word spaces
    if len(run) < max(MIN_GUTTER, _word_gap(words) * 2):
        return None  # as narrow as a word space: repeated words lining up, not a gutter
    least = min(crossing[x] for x in run)
    clear = [x for x in run if crossing[x] == least]  # within the strip, where the fewest words cross
    gutter = (clear[0] + clear[-1]) / 2
    left = [s for s in spans if s[1] <= gutter]
    right = [s for s in spans if s[0] >= gutter]
    if min(len(left), len(right)) < 0.25 * len(spans):
        return None
    left_margin = min(a for a, _ in left)
    right_margin = max(b for _, b in right)
    # each column's text must reach close to the gutter on many rows
    near_left = sum(1 for _, b in left if b >= gutter - (gutter - left_margin) * 0.15)
    near_right = sum(1 for a, _ in right if a <= gutter + (right_margin - gutter) * 0.15)
    if near_left < 5 or near_right < 5:
        return None
    return gutter


def _split_at_gaps(row: list[dict[str, Any]]) -> list[Line]:
    found: list[Line] = []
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


def _lines(page: Any, keep: Callable[[dict[str, Any]], bool]) -> tuple[list[Line], float | None]:
    """Words grouped into lines by height, split at a column gutter or a wide gap; and the gutter."""
    words = cast(
        list[dict[str, Any]], page.filter(keep).extract_words(extra_attrs=["size"], x_tolerance_ratio=0.2)
    )
    gutter = _gutter(words, float(page.width))
    first = min((float(w["x0"]) for w in words), default=0.0)
    last = max((float(w["x1"]) for w in words), default=0.0)
    rows: list[list[dict[str, Any]]] = []
    for word in sorted(words, key=lambda w: (float(w["top"]), float(w["x0"]))):
        if rows and abs(float(rows[-1][0]["top"]) - float(word["top"])) <= LINE_TOLERANCE:
            rows[-1].append(word)
        else:
            rows.append([word])
    found: list[Line] = []
    for row in rows:
        row.sort(key=lambda w: float(w["x0"]))
        if gutter is None:
            found.extend(_split_at_gaps(row))
            continue
        left = [w for w in row if float(w["x1"]) <= gutter]
        right = [w for w in row if float(w["x0"]) >= gutter]
        centred = (
            left
            and right
            and float(left[0]["x0"]) > first + (gutter - first) / 4
            and float(right[-1]["x1"]) < last - (last - gutter) / 4
        )
        if len(left) + len(right) < len(row) or centred:  # crosses the gutter, or a centred title
            found.extend(_split_at_gaps(row))
            continue
        for side in (left, right):
            if side:
                found.extend(_split_at_gaps(side))
    return found, gutter


def _reading_order(lines: list[Line], gutter: float | None) -> list[Line]:
    """Top to bottom; between full-width lines, the left column before the right one."""
    by_top: Callable[[Line], tuple[float, float]] = lambda ln: (round(ln.top), ln.x0)  # noqa: E731
    if gutter is None:
        return sorted(lines, key=by_top)
    ordered: list[Line] = []
    left: list[Line] = []
    right: list[Line] = []
    for line in sorted(lines, key=by_top):
        if line.x1 <= gutter + 1:
            left.append(line)
        elif line.x0 >= gutter - 1:
            right.append(line)
        else:  # a title, a figure caption or a footer across both columns
            ordered += left + right + [line]
            left, right = [], []
    return ordered + left + right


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
    ocr_workers: int = 1,
) -> Converted:
    """``wanted(n)`` says whether 1-based page ``n`` is converted; ``ocr`` None means no OCR.
    Scanned pages are read ``ocr_workers`` at a time, in page order in the result."""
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
        selected: list[tuple[int, Any]] = [(i, p) for i, p in enumerate(document.pages) if wanted(i + 1)]
        fast = fast_pages(path, password, [i for i, _ in selected])
        selected = [(i, fast.get(i, p)) for i, p in selected]
        sizes = Counter(
            round(float(c.get("size", 0)), 1)
            for _, p in selected[:20]
            for c in p.chars
            if str(c.get("text")).strip()
        )
        body = sizes.most_common(1)[0][0] if sizes else 10.0
        levels = _heading_levels(list(sizes), body)
        scans: list[tuple[int, int]] = []  # (position in result.pages, page index) to OCR
        for index, page in selected:
            if len(page.chars) < MIN_TEXT_CHARS:
                if ocr is not None and len(scans) < max_ocr_pages:
                    scans.append((len(result.pages), index))
                    result.pages.append(Page(index + 1, "", ocr=True))
                else:
                    result.pages.append(Page(index + 1, ""))
                continue
            tables: list[tuple[tuple[float, float, float, float], list[list[str]]]] = []
            for table in page.find_tables():
                rows = clean_rows(cast(list[list[object]], table.extract()))
                if len(rows) >= 2 and len(rows[0]) >= 2:
                    tables.append((cast(tuple[float, float, float, float], table.bbox), rows))
            tables += [
                (box, rows)
                for box, raw in ruled_tables(page, [b for b, _ in tables])
                if len(rows := clean_rows(cast(list[list[object]], raw))) >= 2 and len(rows[0]) >= 2
            ]
            boxes = [b for b, _ in tables]
            blocks = _paragraphs(
                _reading_order(*_lines(page, lambda o, b=boxes: not _inside(o, b))),
                body,
                levels,
            )
            for box, rows in sorted(tables, key=lambda t: t[0][1]):
                result.tables.append(Table(index + 1, rows))
                # Text keeps its reading order; a table goes before the first text below it.
                at = next((i for i, (t, _) in enumerate(blocks) if t > box[1]), len(blocks))
                blocks.insert(at, (box[1], table_markdown(rows)))
            result.pages.append(Page(index + 1, join_blocks([text for _, text in blocks])))
    if ocr is not None and scans:
        read = ocr

        def one(scan: tuple[int, int]) -> str:
            return read(path, scan[1]).strip()

        with ThreadPoolExecutor(max_workers=max(1, ocr_workers)) as pool:
            texts = list(pool.map(one, scans))
        for (position, index), text in zip(scans, texts, strict=True):
            result.pages[position] = Page(index + 1, text, ocr=True)
    if not any(p.markdown.strip() for p in result.pages):
        result.status = DocStatus.EMPTY
        result.reason = (
            "no text layer; turn OCR on to read scanned pages"
            if ocr is None
            else "no text found, even by OCR"
        )
    return result
