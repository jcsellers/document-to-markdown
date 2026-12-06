"""Shared types: what a document became, and what a run delivered."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class InputError(ValueError):
    """The run's input cannot be used; the message says how to fix it."""


class SourceStatus(StrEnum):
    LOADED = "loaded"
    BLOCKED = "blocked"
    DISALLOWED_BY_ROBOTS = "disallowed_by_robots"
    NOT_FOUND = "not_found"
    RATE_LIMITED = "rate_limited"
    UNREACHABLE = "unreachable"
    TOO_LARGE = "too_large"
    UNREADABLE = "unreadable"


class DocStatus(StrEnum):
    OK = "ok"
    EMPTY = "empty"  # read, but no text at all (an image-only file with OCR off, a blank page)
    PASSWORD = "password_required"  # noqa: S105 - a status, not a secret: an encrypted PDF without its password
    UNSUPPORTED = "unsupported_format"
    UNREADABLE = "unreadable"  # damaged, or not what its name says
    NOT_REACHED = "not_reached"  # the run's time or spending limit came first


@dataclass
class Download:
    """One file fetched to local disk, or why it was not."""

    status: SourceStatus
    reason: str = ""
    path: str = ""
    size: int = 0
    content_type: str = ""
    final_url: str = ""


@dataclass
class Table:
    """A table as rows of cells, the first row its header when it has one."""

    page: int | None
    rows: list[list[str]]

    def to_dict(self) -> dict[str, Any]:
        return {"page": self.page, "rows": self.rows}


@dataclass
class Page:
    """One page, slide or sheet as Markdown."""

    number: int
    markdown: str
    ocr: bool = False


@dataclass
class Converted:
    """What a converter made of one file."""

    format: str
    pages: list[Page] = field(default_factory=lambda: [])
    tables: list[Table] = field(default_factory=lambda: [])
    metadata: dict[str, Any] = field(default_factory=lambda: {})
    page_count: int = 0  # pages in the file, including pages outside the requested range
    status: DocStatus = DocStatus.OK
    reason: str = ""

    @property
    def ocr_pages(self) -> int:
        return sum(1 for p in self.pages if p.ocr)

    @property
    def markdown(self) -> str:
        return "\n\n".join(p.markdown for p in self.pages if p.markdown.strip())
