"""HTML and plain text -> Markdown.

A web page is reduced to its main content (trafilatura): navigation, cookie
banners and footers are left out; headings, lists, links and tables are kept.
Plain text and Markdown files pass through as they are.
"""

from __future__ import annotations

from pathlib import Path

import trafilatura

from doc_to_markdown.markdown import tables_in
from doc_to_markdown.models import Converted, DocStatus, Page, Table

ENCODINGS = ("utf-8-sig", "cp1252", "latin-1")


def _decode(raw: bytes) -> str:
    for encoding in ENCODINGS:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def convert_html(path: Path, url: str) -> Converted:
    html = _decode(path.read_bytes())
    body = trafilatura.extract(
        html,
        url=url or None,
        output_format="markdown",
        include_tables=True,
        include_links=True,
        include_formatting=True,
        favor_recall=True,
    )
    meta = trafilatura.extract_metadata(html, default_url=url or None)
    result = Converted("html", page_count=1)
    result.metadata = {
        "title": meta.title if meta else None,
        "author": meta.author if meta else None,
        "site": meta.sitename if meta else None,
    }
    title = result.metadata["title"]
    text = (body or "").strip()
    if text and title and not text.startswith("#"):
        text = f"# {title}\n\n{text}"
    result.pages = [Page(1, text)]
    result.tables = [Table(None, rows) for rows in tables_in(text)]
    if not text:
        result.status, result.reason = DocStatus.EMPTY, "no main content found on the page"
    return result


def convert_text(path: Path) -> Converted:
    text = _decode(path.read_bytes()).strip()
    result = Converted("text", page_count=1, pages=[Page(1, text)])
    if not text:
        result.status, result.reason = DocStatus.EMPTY, "the file is empty"
    return result
