"""Text pages read through PDFium, about five times faster than pdfminer.

pdfplumber builds a Python object for every character with pdfminer, which was
nine tenths of a text PDF's conversion time. PDFium (C, via pypdfium2) gives the
same characters and boxes for a fraction of that, and pdfplumber's own word
grouping then runs on them unchanged, so layout, headings and reading order
come out the same.

Only pages with no drawn lines or shapes take this path. Tables are found from
their drawn borders, which needs pdfplumber's full parse, so a page with any
vector drawing is read by pdfplumber exactly as before.
"""

from __future__ import annotations

import ctypes
import math
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import pypdfium2
import pypdfium2.raw as _raw
from pdfplumber.utils.text import extract_words

Char = dict[str, Any]
pdfium: Any = _raw  # ctypes bindings generated at import: no types for pyright to read
SOFT_HYPHEN = "\x02"  # PDFium's mark for a hyphen that breaks a word at the end of a line


class FastPage:
    """The few parts of a pdfplumber page that ``pdf.convert`` uses, over PDFium's characters."""

    lines: list[Any] = []  # noqa: RUF012 - no drawings on a page that takes this path
    rects: list[Any] = []  # noqa: RUF012

    def __init__(self, chars: list[Char], width: float) -> None:
        self.chars = chars
        self.width = width

    def filter(self, keep: Callable[[Char], bool]) -> FastPage:
        return FastPage([c for c in self.chars if keep(c)], self.width)

    def extract_words(self, extra_attrs: list[str] | None = None, **settings: Any) -> list[Char]:
        words: list[Char] = extract_words(self.chars, extra_attrs=extra_attrs or [], **settings)
        return words

    def find_tables(self) -> list[Any]:
        return []


def has_drawings(page: Any) -> bool:
    return any(True for _ in page.get_objects(filter=[pdfium.FPDF_PAGEOBJ_PATH]))


def page_chars(page: Any) -> list[Char]:
    text = page.get_textpage()
    height = float(page.get_height())
    chars: list[Char] = []
    for i in range(text.count_chars()):
        if pdfium.FPDFText_IsGenerated(text, i):
            continue  # spaces and line breaks PDFium adds; pdfplumber never sees them
        letter = chr(pdfium.FPDFText_GetUnicode(text, i))
        if letter in "\r\n":
            continue
        _, low, right, _ = text.get_charbox(i, loose=True)
        matrix = pdfium.FS_MATRIX()
        pdfium.FPDFText_GetMatrix(text, i, ctypes.byref(matrix))
        # The font size times the text matrix's scale, as pdfminer measures it; PDFium's own
        # font size leaves the scale out (1.0 for text drawn at size 1 and scaled).
        size = pdfium.FPDFText_GetFontSize(text, i) * math.hypot(matrix.b, matrix.d)
        x, y = ctypes.c_double(), ctypes.c_double()
        pdfium.FPDFText_GetCharOrigin(text, i, ctypes.byref(x), ctypes.byref(y))
        bottom = height - low
        chars.append(
            {
                "text": "-" if letter == SOFT_HYPHEN else letter,
                "x0": x.value,
                "x1": right,
                "top": bottom - size,  # pdfplumber's box is one font size tall
                "bottom": bottom,
                "doctop": bottom - size,
                "size": size,
                "upright": abs(pdfium.FPDFText_GetCharAngle(text, i)) < 0.01,
            }
        )
    return chars


def fast_pages(path: Path, password: str, indexes: Iterable[int]) -> dict[int, FastPage]:
    """0-based index -> FastPage for the given pages that have no drawings; {} if PDFium cannot open it."""
    try:
        document = pypdfium2.PdfDocument(path, password=password or None)
    except Exception:  # pypdfium2 raises PdfiumError and friends; pdfplumber's path then reads every page
        return {}
    try:
        out: dict[int, FastPage] = {}
        for index in indexes:
            page = document[index]
            if not has_drawings(page):
                out[index] = FastPage(page_chars(page), float(page.get_width()))
        return out
    finally:
        document.close()
