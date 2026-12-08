"""One file in, one ``Converted`` out: picks the converter and applies the shared clean-up."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from doc_to_markdown import ocr, office, pdf, web
from doc_to_markdown.markdown import strip_running_lines
from doc_to_markdown.models import Converted, DocStatus

PAGE_EQUIVALENT_CHARS = 3000  # a Word file or web page counts one page per started 3,000 characters
RANGE = re.compile(r"^\s*(\d+)?\s*(-)?\s*(\d+)?\s*$")


@dataclass
class Options:
    ocr: bool = True
    languages: tuple[str, ...] = ("eng",)
    pages: str = ""  # "1-5, 8, 12-": pages, slides or sheets; empty means all
    password: str = ""
    max_ocr_pages: int = 100
    notes: bool = True
    wanted: Callable[[int], bool] = field(default=lambda _n: True)


def page_filter(spec: str) -> Callable[[int], bool] | None:
    """'1-5, 8, 12-' -> a test for 1-based page numbers; None when the spec cannot be read."""
    if not spec.strip():
        return lambda _n: True
    spans: list[tuple[int, int]] = []
    for part in spec.split(","):
        match = RANGE.match(part)
        if not match or not (match.group(1) or match.group(3)):
            return None
        low = int(match.group(1) or 1)
        high = int(match.group(3)) if match.group(3) else (10**9 if match.group(2) else low)
        if low < 1 or high < low:
            return None
        spans.append((low, high))
    return lambda n: any(low <= n <= high for low, high in spans)


def billable_pages(converted: Converted) -> int:
    """Pages that count toward the per-document allowance."""
    if converted.format in ("docx", "html", "text", "csv"):
        return max(1, -(-len(converted.markdown) // PAGE_EQUIVALENT_CHARS))
    return max(1, len(converted.pages))


def convert(path: Path, fmt: str, name: str, options: Options) -> Converted:
    languages = "+".join(options.languages)
    if fmt == "pdf":

        def read_page(file: Path, index: int) -> str:
            return ocr.pdf_page(file, index, languages)

        result = pdf.convert(
            path,
            options.wanted,
            read_page if options.ocr else None,
            options.max_ocr_pages,
            options.password,
            ocr.workers(),
        )
    elif fmt == "image":
        if not options.ocr:
            return Converted("image", status=DocStatus.EMPTY, reason="an image is read only with OCR on")
        result = ocr.convert_image(path, languages, options.max_ocr_pages)
    elif fmt == "docx":
        result = office.convert_docx(path)
    elif fmt == "pptx":
        result = office.convert_pptx(path, options.notes)
    elif fmt == "xlsx":
        result = office.convert_xlsx(path)
    elif fmt == "csv":
        result = office.convert_csv(path)
    elif fmt == "html":
        result = web.convert_html(path, name)
    else:
        result = web.convert_text(path)
    if fmt in ("pptx", "xlsx"):
        result.pages = [p for p in result.pages if options.wanted(p.number)]
    if fmt == "pdf" and result.status is DocStatus.OK:
        result.pages = strip_running_lines(result.pages)
    return result
