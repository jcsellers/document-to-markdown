"""OCR with Tesseract, for scanned PDF pages and image files.

A PDF page is rendered at 200 dpi (pypdfium2) before reading: enough for body
text, and about half the time of 300 dpi. Text comes back in paragraphs.
"""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import pypdfium2
import pytesseract
from PIL import Image, ImageSequence, UnidentifiedImageError

from doc_to_markdown.models import Converted, DocStatus, Page

DPI = 200
LANGUAGES = (  # installed in the Docker image
    "eng", "deu", "fra", "spa", "ita", "por", "nld", "pol", "rus", "tur", "jpn", "chi_sim", "chi_tra", "kor",
    "ara", "hin", "vie",
)  # fmt: skip
MAX_IMAGE_PIXELS = 60_000_000  # about 7,700 x 7,700: larger is downscaled before reading


GARBLED = 0.75  # below this share of word-like tokens, the page is tried at other orientations
WORDLIKE = re.compile(r"^[^\W\d_]{2,}[.,;:!?)\u2019']*$")


def readable_share(text: str) -> float:
    """Share of tokens that look like words, a cheap test for OCR that read noise."""
    tokens = text.split()
    if not tokens:
        return 0.0
    return sum(1 for t in tokens if WORDLIKE.match(t)) / len(tokens)


# Tesseract reads a printed bullet as one of these. Taken as a bullet only before
# a capital letter, and only when a page has two or more, so "e Bay" or a lone
# "\u00a9 2024" stays text.
OCR_BULLET = re.compile(
    "(?:^|(?<=\\s))[\u2022\u25cf\u25aa\u25a0\u00a2\u00b0\u00a9\u00ae\u00ab\u00bbe*+] (?=[A-Z])"
)
SENTENCE_END = re.compile(r"[.!?:;)\]\"\u201d]$")


def _paragraphs(text: str) -> str:
    """Tesseract's lines joined into paragraphs, its split sentences rejoined, bullets as a list."""
    blocks = [re.sub(r"[ \t]*\n[ \t]*", " ", b).strip() for b in re.split(r"\n\s*\n", text)]
    merged: list[str] = []
    for block in (b for b in blocks if b):
        # a paragraph break in mid-sentence is Tesseract misreading line spacing
        if merged and not SENTENCE_END.search(merged[-1]) and block[:1].islower():
            merged[-1] += " " + block
        else:
            merged.append(block)
    if sum(len(OCR_BULLET.findall(b)) for b in merged) < 2:
        return "\n\n".join(merged)
    out: list[str] = []
    for block in merged:
        items = [i.strip() for i in OCR_BULLET.split(block)]
        if len(items) == 1:
            out.append(block)
            continue
        lead, rest = items[0], [i for i in items[1:] if i]
        listed = "\n".join(f"- {i}" for i in rest)
        out.append(f"{lead}\n\n{listed}" if lead else listed)
    return "\n\n".join(out)


def read_image(picture: Image.Image, languages: str) -> str:
    image: Any = picture
    if image.width * image.height > MAX_IMAGE_PIXELS:
        scale = (MAX_IMAGE_PIXELS / (image.width * image.height)) ** 0.5
        image = image.resize((int(image.width * scale), int(image.height * scale)))
    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    tesseract = cast(Any, pytesseract)
    text = str(tesseract.image_to_string(image, lang=languages))
    if readable_share(text) < GARBLED:
        # Text that reads as noise is often a page scanned sideways or upside down.
        try:
            angle = int(tesseract.image_to_osd(image, output_type=tesseract.Output.DICT)["rotate"])
        except (pytesseract.TesseractError, KeyError, ValueError):
            angle = 0
        if angle:
            turned = str(tesseract.image_to_string(image.rotate(-angle, expand=True), lang=languages))
            if readable_share(turned) > readable_share(text):
                text = turned
    return _paragraphs(text)


_PDFIUM = threading.Lock()  # PDFium is not thread-safe: one render at a time, OCR side by side


def workers(env: Mapping[str, str] = os.environ) -> int:
    """Pages to OCR side by side: Apify gives a run one core per 4 GB of memory."""
    try:
        memory = int(env.get("ACTOR_MEMORY_MBYTES", "") or 0)
    except ValueError:
        memory = 0
    return max(1, memory // 4096)


def pdf_page(path: Path, index: int, languages: str) -> str:
    with _PDFIUM:
        document = pypdfium2.PdfDocument(path)
        try:
            page: Any = document[index]
            bitmap: Any = page.render(scale=DPI / 72)
            image = bitmap.to_pil()
        finally:
            document.close()
    return read_image(image, languages)


def convert_image(path: Path, languages: str, max_pages: int) -> Converted:
    """An image file (each frame of a multi-page TIFF is a page), read by OCR."""
    try:
        image = Image.open(path)
    except (UnidentifiedImageError, OSError) as exc:
        return Converted("image", status=DocStatus.UNREADABLE, reason=f"not a readable image: {exc}")
    result = Converted("image")
    with image:
        for number, frame in enumerate(ImageSequence.Iterator(image), start=1):
            if number > max_pages:
                break
            result.pages.append(Page(number, read_image(frame.copy(), languages), ocr=True))
        result.page_count = getattr(image, "n_frames", 1)
    if not any(p.markdown for p in result.pages):
        result.status, result.reason = DocStatus.EMPTY, "no text found in the image"
    return result
