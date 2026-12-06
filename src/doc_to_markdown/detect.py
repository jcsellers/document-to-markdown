"""Which format a file is, from its first bytes first, then its type and name.

Magic bytes win: a server that calls every file ``application/octet-stream``,
or a ``.pdf`` link that returns an HTML error page, is judged by what it is.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

FORMATS = ("pdf", "docx", "pptx", "xlsx", "csv", "html", "image", "text")
IMAGE_MAGIC = (b"\x89PNG", b"\xff\xd8\xff", b"II*\x00", b"MM\x00*", b"GIF8", b"RIFF", b"BM")
TYPE_HINTS = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "text/csv": "csv",
    "text/html": "html",
    "application/xhtml+xml": "html",
    "text/plain": "text",
    "text/markdown": "text",
}
SUFFIXES = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".pptx": "pptx",
    ".xlsx": "xlsx",
    ".xlsm": "xlsx",
    ".csv": "csv",
    ".tsv": "csv",
    ".html": "html",
    ".htm": "html",
    ".txt": "text",
    ".md": "text",
    ".markdown": "text",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".tif": "image",
    ".tiff": "image",
    ".webp": "image",
    ".gif": "image",
    ".bmp": "image",
}
OOXML = {"word/": "docx", "ppt/": "pptx", "xl/": "xlsx"}
OLD_OFFICE = (".doc", ".ppt", ".xls")


def suffix(name: str) -> str:
    path = unquote(urlsplit(name).path if "://" in name else name).lower()
    return Path(path).suffix


def _ooxml(path: Path) -> str | None:
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
    except (zipfile.BadZipFile, OSError):
        return None
    for prefix, fmt in OOXML.items():
        if any(n.startswith(prefix) for n in names):
            return fmt
    return None


def detect(path: Path, name: str, content_type: str, hint: str = "") -> str | None:
    """The format to convert ``path`` as, or None when it is none we read."""
    if hint in FORMATS:
        return hint
    with path.open("rb") as f:
        head = f.read(2048)
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"PK"):
        return _ooxml(path)
    if head.startswith(IMAGE_MAGIC):
        return "image"
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return None  # .doc/.xls/.ppt from before 2007: not read
    by_type = TYPE_HINTS.get(content_type)
    by_name = SUFFIXES.get(suffix(name))
    sniff = head.lstrip().lower()
    if by_type == "html" or by_name == "html" or sniff.startswith((b"<!doctype html", b"<html")):
        return "html"
    if b"\x00" in head:
        return None  # binary we do not know
    return by_name or by_type or "text"
