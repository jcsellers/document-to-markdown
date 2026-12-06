"""Word, PowerPoint, Excel and CSV -> Markdown.

Word keeps its own structure: heading styles become headings, list styles list
items, bold and italic stay, tables stay tables, in document order. A slide is
a page (title, text, tables, speaker notes); a sheet is a page holding one
table. Nothing is guessed from fonts here: these formats say what they mean.
"""

from __future__ import annotations

import csv
import io
import itertools
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import docx
import openpyxl
import pptx
from docx.table import Table as DocxTable
from docx.text.paragraph import Paragraph

from doc_to_markdown.markdown import clean_rows, join_blocks, table_markdown
from doc_to_markdown.models import Converted, DocStatus, Page, Table

MAX_SHEET_ROWS = 10_000  # rows read per sheet; a bigger sheet is cut and says so
CSV_SAMPLE = 64_000


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else None


def _runs(paragraph: Paragraph) -> str:
    out: list[str] = []
    for run in paragraph.runs:
        text = run.text
        if not text.strip():
            out.append(text)
            continue
        if run.bold and run.italic:
            text = f"***{text.strip()}*** "
        elif run.bold:
            text = f"**{text.strip()}** "
        elif run.italic:
            text = f"*{text.strip()}* "
        out.append(text)
    return "".join(out).strip()


def _paragraph(paragraph: Paragraph) -> str:
    style = (paragraph.style.name if paragraph.style is not None else "") or ""
    text = _runs(paragraph) or paragraph.text.strip()
    if not text:
        return ""
    low = style.lower()
    if low == "title":
        return "# " + paragraph.text.strip()
    if low.startswith("heading"):
        level = (
            int(low.removeprefix("heading").strip() or 1)
            if low.removeprefix("heading").strip().isdigit()
            else 2
        )
        return "#" * min(level + 1, 6) + " " + paragraph.text.strip()
    properties: Any = getattr(getattr(paragraph, "_p", None), "pPr", None)
    numbered = properties is not None and getattr(properties, "numPr", None) is not None
    if "list number" in low:
        return "1. " + text
    if "list" in low or numbered:
        return "- " + text
    return text


def convert_docx(path: Path) -> Converted:
    try:
        document = docx.Document(str(path))
    except (zipfile.BadZipFile, KeyError, ValueError) as exc:
        return Converted("docx", status=DocStatus.UNREADABLE, reason=f"not a readable Word file: {exc}")
    result = Converted("docx", page_count=1)
    blocks: list[str] = []
    for item in document.iter_inner_content():
        if isinstance(item, Paragraph):
            text = _paragraph(item)
        else:
            rows = clean_rows(_docx_rows(item))
            text = table_markdown(rows) if rows else ""
            if rows:
                result.tables.append(Table(None, rows))
        if text:
            blocks.append(text)
    props = document.core_properties
    result.metadata = {
        "title": props.title or None,
        "author": props.author or None,
        "subject": props.subject or None,
        "created_at": _iso(props.created),
        "modified_at": _iso(props.modified),
    }
    result.pages = [Page(1, join_blocks(blocks))]
    return _empty_check(result, "the Word file has no text")


def _docx_rows(table: DocxTable) -> list[list[object]]:
    return [[c.text for c in row.cells] for row in table.rows]


def convert_pptx(path: Path, notes: bool = True) -> Converted:
    try:
        deck = pptx.Presentation(str(path))
    except (zipfile.BadZipFile, KeyError, ValueError) as exc:
        return Converted("pptx", status=DocStatus.UNREADABLE, reason=f"not a readable PowerPoint file: {exc}")
    result = Converted("pptx", page_count=len(deck.slides))
    for number, slide in enumerate(deck.slides, start=1):
        title_shape = slide.shapes.title
        title = (
            title_shape.text_frame.text.strip()
            if title_shape is not None and title_shape.has_text_frame
            else ""
        )
        blocks = [f"## Slide {number}" + (f": {title}" if title else "")]
        title_id = title_shape.shape_id if title_shape is not None else None
        for item in slide.shapes:
            shape: Any = item
            if shape.shape_id == title_id:
                continue
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    text = "".join(r.text for r in para.runs).strip()
                    if text:
                        blocks.append(
                            "  " * para.level + "- " + text if para.level or len(text) < 200 else text
                        )
            elif shape.has_table:
                rows = clean_rows([[c.text for c in row.cells] for row in shape.table.rows])
                if rows:
                    result.tables.append(Table(number, rows))
                    blocks.append(table_markdown(rows))
        if notes and slide.has_notes_slide:
            spoken = (
                slide.notes_slide.notes_text_frame.text.strip() if slide.notes_slide.notes_text_frame else ""
            )
            if spoken:
                blocks.append("> Notes: " + spoken.replace("\n", " "))
        result.pages.append(Page(number, "\n".join(blocks)))
    props: Any = deck.core_properties
    result.metadata = {"title": props.title or None, "author": props.author or None,
                       "created_at": _iso(props.created), "modified_at": _iso(props.modified)}  # fmt: skip
    return _empty_check(result, "the presentation has no text")


def convert_xlsx(path: Path) -> Converted:
    try:
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises many unrelated types for a damaged workbook
        return Converted("xlsx", status=DocStatus.UNREADABLE, reason=f"not a readable Excel file: {exc}")
    result = Converted("xlsx", page_count=len(book.worksheets))
    try:
        for number, sheet in enumerate(book.worksheets, start=1):
            raw: list[list[object]] = []
            for raw_row in sheet.iter_rows(values_only=True):
                if len(raw) >= MAX_SHEET_ROWS:
                    break
                raw.append(list(cast(tuple[object, ...], raw_row)))
            rows = clean_rows(raw)
            heading = f"## Sheet: {sheet.title}"
            if rows:
                result.tables.append(Table(number, rows))
                cut = "\n\n(first 10,000 rows)" if len(raw) >= MAX_SHEET_ROWS else ""
                result.pages.append(Page(number, f"{heading}\n\n{table_markdown(rows)}{cut}"))
            else:
                result.pages.append(Page(number, ""))
    finally:
        book.close()
    return _empty_check(result, "the workbook has no data")


def convert_csv(path: Path) -> Converted:
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(text[:CSV_SAMPLE], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = clean_rows(
        [list(r) for r in itertools.islice(csv.reader(io.StringIO(text), dialect), MAX_SHEET_ROWS)]
    )
    result = Converted("csv", page_count=1)
    if rows:
        result.tables.append(Table(1, rows))
        result.pages.append(Page(1, table_markdown(rows)))
    return _empty_check(result, "the CSV file has no data")


def _empty_check(result: Converted, reason: str) -> Converted:
    if not any(p.markdown.strip() for p in result.pages):
        result.status, result.reason = DocStatus.EMPTY, reason
    return result
