"""Markdown shared by every converter: tables, clean-up across pages, and chunks.

Clean-up removes what a reader skips and a language model pays for: running
headers and footers repeated on most pages, bare page numbers, and words split
by a line-end hyphen. Chunks split a document at headings first, then at
paragraphs, so each carries its page numbers and the heading it sits under.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from doc_to_markdown.models import Page

HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
PAGE_NUMBER = re.compile(r"^\s*(?:page\s*)?\d{1,4}(?:\s*(?:/|of)\s*\d{1,4})?\s*$", re.IGNORECASE)
HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)")
CHARS_PER_TOKEN = 4  # the usual rule of thumb for English with GPT-style tokenizers
EDGE_LINES = 2  # lines at the top and bottom of a page that may be a running header or footer


def tokens(text: str) -> int:
    """An estimate of tokens, so an agent can budget its context before reading."""
    return (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN


def cell(value: object) -> str:
    text = "" if value is None else str(value)
    return re.sub(r"\s+", " ", text).replace("|", "\\|").strip()


def table_markdown(rows: list[list[str]]) -> str:
    """Rows of cells as a Markdown table; the first row is the header."""
    width = max((len(r) for r in rows), default=0)
    if not rows or width == 0:
        return ""
    padded = [[cell(c) for c in r] + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(padded[0]) + " |", "|" + " --- |" * width]
    lines += ["| " + " | ".join(r) + " |" for r in padded[1:]]
    return "\n".join(lines)


def unstack(rows: list[list[object]]) -> list[list[object]]:
    """A row whose filled cells each hold the same number of lines is that many rows.

    Tables ruled every few rows (government statistics) come out of the PDF
    with several data rows stacked in one cell. Three or more filled cells
    must agree, so a row whose text merely wraps stays one row.
    """
    out: list[list[object]] = []
    for row in rows:
        parts = [str(c).split("\n") if c not in (None, "") else None for c in row]
        counts = {len(p) for p in parts if p is not None}
        filled = sum(1 for p in parts if p is not None)
        if filled >= 3 and len(counts) == 1 and (n := counts.pop()) > 1:
            out.extend([p[i] if p is not None else "" for p in parts] for i in range(n))
        else:
            out.append(row)
    return out


def clean_rows(rows: list[list[object]]) -> list[list[str]]:
    """Cells as text, with stacked rows split and rows and columns that are empty throughout dropped."""
    text = [[cell(c) for c in r] for r in unstack(rows)]
    text = [r for r in text if any(r)]
    if not text:
        return []
    width = max(len(r) for r in text)
    keep = [i for i in range(width) if any(i < len(r) and r[i] for r in text)]
    return [[r[i] if i < len(r) else "" for i in keep] for r in text]


LIST_ITEM = re.compile(r"^\s*(?:[-*]|\d+\.)\s")
TABLE_LINE = re.compile(r"^\s*\|.*\|\s*$")
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}")


def join_blocks(blocks: list[str]) -> str:
    """Blocks separated by a blank line, except consecutive list items, which stay one list."""
    out: list[str] = []
    for block in blocks:
        if out and LIST_ITEM.match(block) and LIST_ITEM.match(out[-1].splitlines()[-1]):
            out[-1] += "\n" + block
        else:
            out.append(block)
    return "\n\n".join(out)


def tables_in(markdown: str) -> list[list[list[str]]]:
    """The Markdown tables in a text, as rows of cells (for converters that write Markdown directly)."""
    found: list[list[list[str]]] = []
    rows: list[list[str]] = []
    for line in [*markdown.splitlines(), ""]:
        if TABLE_LINE.match(line):
            if not TABLE_RULE.match(line):
                rows.append([c.strip() for c in line.strip().strip("|").split("|")])
            continue
        if len(rows) >= 2:
            found.append(rows)
        rows = []
    return found


def unhyphenate(text: str) -> str:
    return HYPHEN_BREAK.sub(r"\1\2", text)


def _edges(page: Page) -> list[str]:
    lines = [ln.strip() for ln in page.markdown.splitlines() if ln.strip()]
    return lines[:EDGE_LINES] + lines[-EDGE_LINES:]


def strip_running_lines(pages: list[Page]) -> list[Page]:
    """Drop lines that repeat at the top or bottom of most pages, and bare page numbers there.

    Only with three pages or more: on fewer, a repeated line is as likely content,
    and only a page's own number standing alone at its top or bottom goes.
    """
    if len(pages) < 3:
        return [
            Page(
                page.number,
                "\n".join(
                    ln
                    for ln in page.markdown.splitlines()
                    if not (ln.strip() == str(page.number) and ln.strip() in _edges(page))
                ).strip(),
                page.ocr,
            )
            for page in pages
        ]
    seen = Counter(line for page in pages for line in set(_edges(page)))
    running = {line for line, count in seen.items() if count >= max(3, len(pages) // 2 + 1)}
    cleaned: list[Page] = []
    for page in pages:
        lines = page.markdown.splitlines()
        edge = set(_edges(page))
        kept = [
            ln
            for ln in lines
            if not (ln.strip() in edge and (ln.strip() in running or PAGE_NUMBER.match(ln)))
        ]
        cleaned.append(Page(page.number, "\n".join(kept).strip(), page.ocr))
    return cleaned


@dataclass
class Chunk:
    index: int
    text: str
    pages: list[int]
    heading: str | None

    def to_dict(self) -> dict[str, object]:
        return {
            "index": self.index,
            "text": self.text,
            "pages": self.pages,
            "heading": self.heading,
            "tokens": tokens(self.text),
        }


def _blocks(pages: list[Page]) -> list[tuple[int, str]]:
    """(page, paragraph) in reading order; a table stays one block."""
    found: list[tuple[int, str]] = []
    for page in pages:
        for block in re.split(r"\n\s*\n", page.markdown):
            if block.strip():
                found.append((page.number, block.strip()))
    return found


def chunks(pages: list[Page], max_tokens: int) -> list[Chunk]:
    """Paragraph-aligned chunks of at most ``max_tokens`` (a single longer paragraph is cut)."""
    limit = max_tokens * CHARS_PER_TOKEN
    made: list[Chunk] = []
    heading: str | None = None
    parts: list[str] = []
    on_pages: list[int] = []

    def close() -> None:
        if parts:
            made.append(Chunk(len(made), "\n\n".join(parts), sorted(set(on_pages)), heading))
        parts.clear()
        on_pages.clear()

    for number, block in _blocks(pages):
        title = HEADING.match(block.splitlines()[0])
        if title:
            close()
            heading = title.group(2).strip()
        pieces = (
            [block[i : i + limit] for i in range(0, len(block), limit)] if len(block) > limit else [block]
        )
        for piece in pieces:
            if parts and sum(len(p) + 2 for p in parts) + len(piece) > limit:
                close()
            parts.append(piece)
            on_pages.append(number)
    close()
    return made
