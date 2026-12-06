"""OCR with Tesseract, for scanned PDF pages and image files.

A PDF page is rendered at 200 dpi (pypdfium2) before reading: enough for body
text, and about half the time of 300 dpi. Text comes back in paragraphs.
"""

from __future__ import annotations

import re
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


def _paragraphs(text: str) -> str:
    blocks = [re.sub(r"[ \t]*\n[ \t]*", " ", b).strip() for b in re.split(r"\n\s*\n", text)]
    return "\n\n".join(b for b in blocks if b)


def read_image(picture: Image.Image, languages: str) -> str:
    image: Any = picture
    if image.width * image.height > MAX_IMAGE_PIXELS:
        scale = (MAX_IMAGE_PIXELS / (image.width * image.height)) ** 0.5
        image = image.resize((int(image.width * scale), int(image.height * scale)))
    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    return _paragraphs(str(cast(Any, pytesseract).image_to_string(image, lang=languages)))


def pdf_page(path: Path, index: int, languages: str) -> str:
    document = pypdfium2.PdfDocument(path)
    try:
        page: Any = document[index]
        bitmap: Any = page.render(scale=DPI / 72)
        return read_image(bitmap.to_pil(), languages)
    finally:
        document.close()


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
