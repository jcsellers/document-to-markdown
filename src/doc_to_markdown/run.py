"""Input, orchestration and billing. Platform-free: main.py wires it to Apify.

Billing (README promises it; change both together):
- ``document``: one per document delivered with status ``ok``; covers its first 20 pages.
- ``extra-pages``: one per page beyond the first 20 of a delivered document.
- ``ocr-page``: one per page read by OCR in a delivered document.
- Never billed: documents that could not be fetched or read, empty ones, ones
  needing a password, unsupported formats, duplicates, and documents not reached
  before the time or spending limit. A document is delivered whole or not at all.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, cast

from storewatch.deadline import RESERVE_SECONDS, TIMEOUT_REASON

from doc_to_markdown.convert import Options, billable_pages, convert, page_filter
from doc_to_markdown.detect import detect
from doc_to_markdown.languages import ALL as OCR_LANGUAGES
from doc_to_markdown.markdown import chunks, tokens
from doc_to_markdown.models import Converted, DocStatus, InputError, SourceStatus
from doc_to_markdown.sources import Reader, Source, fetch_one, url_source

DOCUMENT_EVENT = "document"
EXTRA_PAGES_EVENT = "extra-pages"
OCR_EVENT = "ocr-page"
INCLUDED_PAGES = 20
MAX_DOCUMENTS = 1000
MAX_INLINE_ROW_CHARS = 1_500_000  # longer Markdown goes to the key-value store, linked from the row
# Apify keeps a dataset row under 9 MB: with chunks and pages each repeating the text, 1.5M chars is safe.
LIMIT_REASON = "not reached: the run's spending limit was reached; nothing was charged for it"

__all__ = ["InputError", "parse_input", "run"]


class Sink(Protocol):
    def can_afford(self, due: dict[str, int]) -> bool:
        """Whether the run's spending limit still covers all of these charges together."""
        ...

    async def charge(self, event: str, count: int) -> int: ...
    async def push(self, rows: list[dict[str, Any]]) -> None: ...
    async def save_markdown(self, key: str, text: str) -> str: ...


@dataclass
class RunInput:
    sources: list[Source]
    options: Options
    chunk_tokens: int = 0
    include_pages: bool = False
    include_tables: bool = True
    max_bytes: int = 100_000_000
    duplicates: list[str] = field(default_factory=lambda: [])


def _int(data: dict[str, Any], key: str, default: int, low: int, high: int) -> int:
    value = data.get(key, default)
    if value is None:
        return default
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise InputError(f'"{key}" must be a whole number from {low:,} to {high:,}.')
    return value


def parse_input(raw: dict[str, Any] | None, api_base: str = "https://api.apify.com") -> RunInput:
    data = raw or {}
    urls: Any = data.get("documents") or data.get("urls") or data.get("startUrls") or []
    inline: Any = data.get("base64Documents") or []
    if not isinstance(urls, list) or not isinstance(inline, list):
        raise InputError('"documents" must be a list of links, and "base64Documents" a list of files.')
    sources: list[Source] = []
    seen: set[str] = set()
    duplicates: list[str] = []
    for item in cast(list[object], urls):
        link = cast(dict[str, object], item).get("url") if isinstance(item, dict) else item
        if not isinstance(link, str) or not link.strip().lower().startswith(("http://", "https://")):
            raise InputError(f"Each document must be a link starting with http:// or https://; got {link!r}.")
        if link.strip() in seen:
            duplicates.append(link.strip())
            continue
        seen.add(link.strip())
        sources.append(url_source(link.strip(), api_base))
    for number, item in enumerate(cast(list[object], inline), start=1):
        entry = cast(dict[str, object], item) if isinstance(item, dict) else {"data": item}
        content, name = entry.get("data"), entry.get("filename") or f"inline-{number}"
        if not isinstance(content, str) or not content.strip():
            raise InputError('Each item in "base64Documents" needs "data": the file as base64.')
        sources.append(Source(str(name), inline=content.strip()))
    if not sources:
        raise InputError('Give at least one link in "documents" (or a file in "base64Documents").')
    if len(sources) > MAX_DOCUMENTS:
        raise InputError(f"At most {MAX_DOCUMENTS:,} documents per run; split the list.")
    languages: Any = data.get("ocrLanguages") or ["eng"]
    if not isinstance(languages, list) or not all(
        lang in OCR_LANGUAGES for lang in cast(list[object], languages)
    ):
        raise InputError(
            '"ocrLanguages" must be a list of Tesseract language codes, such as eng, deu, fra or chi_sim '
            "(see the README for all of them)."
        )
    pages = str(data.get("pages") or "")
    wanted = page_filter(pages)
    if wanted is None:
        raise InputError('"pages" must look like "1-5, 8, 12-".')
    ocr_mode = data.get("ocr", "auto")
    if ocr_mode not in ("auto", "off"):
        raise InputError('"ocr" must be "auto" or "off".')
    options = Options(
        ocr=ocr_mode == "auto",
        languages=tuple(cast(list[str], languages)),
        pages=pages,
        password=str(data.get("password") or ""),
        max_ocr_pages=_int(data, "maxOcrPages", 100, 1, 2000),
        notes=data.get("includeSpeakerNotes") is not False,
        wanted=wanted,
    )
    return RunInput(
        sources=sources,
        options=options,
        chunk_tokens=_int(data, "chunkTokens", 0, 0, 8000),
        include_pages=data.get("includePages") is True,
        include_tables=data.get("includeTables") is not False,
        max_bytes=_int(data, "maxFileSizeMb", 100, 1, 500) * 1_000_000,
        duplicates=duplicates,
    )


@dataclass
class DocReport:
    source: str
    status: str
    reason: str = ""
    format: str = ""
    pages: int = 0
    ocr_pages: int = 0
    charged: dict[str, int] = field(default_factory=lambda: {})


@dataclass
class Summary:
    documents: list[DocReport] = field(default_factory=lambda: [])
    duplicates: list[str] = field(default_factory=lambda: [])
    limit_reached: bool = False

    def charged(self, event: str) -> int:
        return sum(d.charged.get(event, 0) for d in self.documents)

    def status_line(self) -> str:
        done = [d for d in self.documents if d.status == DocStatus.OK.value]
        pages, ocr_pages = sum(d.pages for d in done), sum(d.ocr_pages for d in done)
        line = f"{len(done)} of {len(self.documents)} documents converted ({pages:,} pages"
        line += f", {ocr_pages:,} by OCR)" if ocr_pages else ")"
        failed = len(self.documents) - len(done)
        if failed:
            line += f"; {failed} not converted (not charged; see RESULT)"
        return line

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status_line(),
            "charged": {e: self.charged(e) for e in (DOCUMENT_EVENT, EXTRA_PAGES_EVENT, OCR_EVENT)},
            "limit_reached": self.limit_reached,
            "duplicates": self.duplicates,
            "documents": [vars(d) for d in self.documents],
        }


def _fail_status(status: SourceStatus) -> str:
    return status.value if status is not SourceStatus.LOADED else DocStatus.UNREADABLE.value


def _row(source: Source, params: RunInput, done: Converted, file_format: str) -> dict[str, Any]:
    text = done.markdown
    meta = {k: v for k, v in done.metadata.items() if v is not None}
    row: dict[str, Any] = {
        "source": source.url or source.label,
        "file_name": source.name,
        "status": done.status.value,
        "reason": done.reason or None,
        "format": file_format,
        "title": meta.pop("title", None),
        "author": meta.pop("author", None),
        "page_count": done.page_count,
        "pages_converted": len(done.pages),
        "ocr_pages": done.ocr_pages,
        "characters": len(text),
        "tokens": tokens(text),
        "table_count": len(done.tables),
        "markdown": text,
        "metadata": meta,
    }
    if params.include_tables:
        row["tables"] = [t.to_dict() for t in done.tables]
    if params.include_pages:
        row["pages"] = [{"page": p.number, "markdown": p.markdown, "ocr": p.ocr} for p in done.pages]
    if params.chunk_tokens:
        row["chunks"] = [c.to_dict() for c in chunks(done.pages, params.chunk_tokens)]
    return row


def _shorten(row: dict[str, Any]) -> None:
    """Keep the row under Apify's size limit: the start of everything, the whole at markdown_url."""
    row["markdown"] = row["markdown"][:MAX_INLINE_ROW_CHARS]
    row["markdown_truncated"] = True
    for key, text_key in (("pages", "markdown"), ("chunks", "text")):
        if key in row:
            kept: list[dict[str, Any]] = []
            size = 0
            for item in cast(list[dict[str, Any]], row[key]):
                size += len(item[text_key])
                if size > MAX_INLINE_ROW_CHARS:
                    break
                kept.append(item)
            row[key] = kept


def _charges(done: Converted) -> dict[str, int]:
    found = {DOCUMENT_EVENT: 1, EXTRA_PAGES_EVENT: max(0, billable_pages(done) - INCLUDED_PAGES)}
    found[OCR_EVENT] = done.ocr_pages
    return {k: v for k, v in found.items() if v}


async def run(
    params: RunInput,
    reader: Reader,
    sink: Sink,
    workdir: Path,
    time_left: Callable[[], float] | None = None,
) -> Summary:
    summary = Summary(duplicates=params.duplicates)
    for number, source in enumerate(params.sources, start=1):
        if summary.limit_reached or (time_left is not None and time_left() < RESERVE_SECONDS):
            reason = LIMIT_REASON if summary.limit_reached else TIMEOUT_REASON
            summary.documents.append(DocReport(source.label, DocStatus.NOT_REACHED.value, reason))
            continue
        dest = workdir / f"doc-{number}"
        got = await fetch_one(reader, source, dest, params.max_bytes)
        if got.status is not SourceStatus.LOADED:
            summary.documents.append(DocReport(source.label, _fail_status(got.status), got.reason))
            continue
        fmt = detect(dest, got.final_url or source.label, got.content_type)
        if fmt is None:
            reason = "not a format this reads (PDF, Word, PowerPoint, Excel, CSV, HTML, text or an image)"
            summary.documents.append(DocReport(source.label, DocStatus.UNSUPPORTED.value, reason))
            continue
        done = await asyncio.to_thread(convert, dest, fmt, got.final_url or source.label, params.options)
        dest.unlink(missing_ok=True)
        report = DocReport(source.label, done.status.value, done.reason, fmt, len(done.pages), done.ocr_pages)
        summary.documents.append(report)
        if done.status is not DocStatus.OK:
            continue
        due = _charges(done)
        if not sink.can_afford(due):
            report.status, report.reason = DocStatus.NOT_REACHED.value, LIMIT_REASON
            summary.limit_reached = True
            continue
        row = _row(source, params, done, fmt)
        if len(row["markdown"]) > MAX_INLINE_ROW_CHARS:
            row["markdown_url"] = await sink.save_markdown(f"document-{number}.md", row["markdown"])
            _shorten(row)
        await sink.push([row])
        for event, count in due.items():
            report.charged[event] = await sink.charge(event, count)
    return summary
