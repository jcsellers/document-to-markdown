from __future__ import annotations

import base64
from decimal import Decimal
from pathlib import Path

import pytest

from doc_to_markdown import run as run_module
from doc_to_markdown.models import Download, SourceStatus
from doc_to_markdown.run import (
    DOCUMENT_EVENT,
    EXTRA_PAGES_EVENT,
    OCR_EVENT,
    InputError,
    RunInput,
    parse_input,
    run,
)
from tests.helpers import FakeReader, FakeSink, report_pdf, scanned_pdf

URL = "https://docs.test/report.pdf"


async def go(raw: dict[str, object], reader: FakeReader, sink: FakeSink, tmp: Path, **kw: object):
    params: RunInput = parse_input(raw)
    return await run(params, reader, sink, tmp, **kw)  # type: ignore[arg-type]


@pytest.fixture
def pdf_bytes(tmp_path: Path) -> bytes:
    return report_pdf(tmp_path / "src.pdf").read_bytes()


async def test_a_document_is_delivered_whole_and_charged_once(tmp_path: Path, pdf_bytes: bytes) -> None:
    sink = FakeSink()
    summary = await go({"documents": [URL]}, FakeReader({URL: pdf_bytes}), sink, tmp_path)
    (row,) = sink.rows
    assert row["status"] == "ok" and row["format"] == "pdf" and row["title"] == "Q3 Report"
    assert row["file_name"] == "report.pdf" and row["page_count"] == 3 and row["table_count"] == 1
    assert row["tokens"] == (row["characters"] + 3) // 4 and "# Quarterly Report" in row["markdown"]
    assert row["tables"][0]["rows"][0] == ["Region", "Q2", "Q3"]
    assert "pages" not in row and "chunks" not in row
    assert sink.charged == {DOCUMENT_EVENT: 1}
    assert summary.status_line() == "1 of 1 documents converted (3 pages)"
    assert not list(tmp_path.glob("doc-*")), "the downloaded copy is removed"


async def test_pages_beyond_twenty_and_ocr_pages_are_charged(tmp_path: Path) -> None:
    long_pdf = report_pdf(tmp_path / "long.pdf", pages=23).read_bytes()
    scan = scanned_pdf(tmp_path / "scan.pdf", pages=2).read_bytes()
    reader = FakeReader({URL: long_pdf, "https://docs.test/scan.pdf": scan})
    sink = FakeSink()
    summary = await go({"documents": [URL, "https://docs.test/scan.pdf"]}, reader, sink, tmp_path)
    assert sink.charged == {DOCUMENT_EVENT: 2, EXTRA_PAGES_EVENT: 3, OCR_EVENT: 2}
    assert summary.to_dict()["charged"] == {DOCUMENT_EVENT: 2, EXTRA_PAGES_EVENT: 3, OCR_EVENT: 2}
    assert "2 by OCR" in summary.status_line()


async def test_nothing_that_fails_is_charged(tmp_path: Path) -> None:
    files = {
        "https://a.test/blocked.pdf": Download(SourceStatus.BLOCKED, "HTTP 403: refused"),
        "https://a.test/old.doc": b"\xd0\xcf\x11\xe0legacy",
        "https://a.test/empty.txt": b"   ",
        "https://b.test/secret.pdf": b"%PDF never fetched",
    }
    reader = FakeReader(files, robots_txt={"https://b.test": "User-agent: *\nDisallow: /secret"})
    sink = FakeSink()
    urls = [*files, "https://a.test/missing.pdf", "https://a.test/old.doc"]
    summary = await go({"documents": urls}, reader, sink, tmp_path)
    statuses = {d.source.rsplit("/", 1)[-1]: d.status for d in summary.documents}
    assert statuses == {
        "blocked.pdf": "blocked",
        "old.doc": "unsupported_format",
        "empty.txt": "empty",
        "secret.pdf": "disallowed_by_robots",
        "missing.pdf": "not_found",
    }
    assert sink.rows == [] and sink.charged == {} and summary.duplicates == ["https://a.test/old.doc"]
    assert "get https://b.test/secret.pdf" not in reader.log
    assert (
        summary.status_line()
        == "0 of 5 documents converted (0 pages); 5 not converted (not charged; see RESULT)"
    )


async def test_robots_txt_is_asked_on_every_redirect_hop(tmp_path: Path, pdf_bytes: bytes) -> None:
    files = {URL: ("redirect", "https://cdn.test/r.pdf"), "https://cdn.test/r.pdf": pdf_bytes}
    reader = FakeReader(files, robots_txt={"https://cdn.test": "User-agent: *\nDisallow: /"})
    summary = await go({"documents": [URL]}, reader, FakeSink(), tmp_path)
    assert summary.documents[0].status == "disallowed_by_robots"
    assert reader.log == ["robots https://docs.test", f"get {URL}", "robots https://cdn.test"]


async def test_an_unreadable_robots_txt_means_nothing_is_read(tmp_path: Path, pdf_bytes: bytes) -> None:
    reader = FakeReader({URL: pdf_bytes}, robots_txt={"https://docs.test": None})
    summary = await go({"documents": [URL]}, reader, FakeSink(), tmp_path)
    assert summary.documents[0].status == "unreachable" and f"get {URL}" not in reader.log


async def test_apify_storage_links_go_through_the_api(tmp_path: Path, pdf_bytes: bytes) -> None:
    record = "https://api.apify.com/v2/key-value-stores/abc/records/report"
    reader = FakeReader({record: pdf_bytes})
    await go({"documents": [record]}, reader, FakeSink(), tmp_path)
    assert reader.log == [f"api {record}"]


async def test_inline_base64_files(tmp_path: Path, pdf_bytes: bytes) -> None:
    sink = FakeSink()
    data = base64.b64encode(pdf_bytes).decode()
    raw = {
        "base64Documents": [
            {"filename": "q3.pdf", "data": data},
            {"data": "data:application/pdf;base64," + data},
        ]
    }
    reader = FakeReader()
    await go(raw, reader, sink, tmp_path)
    assert [r["file_name"] for r in sink.rows] == ["q3.pdf", "inline-2"] and reader.log == []
    bad = await go({"base64Documents": [{"data": "%%%not base64"}]}, reader, FakeSink(), tmp_path)
    assert bad.documents[0].status in ("unreadable", "unsupported_format")


async def test_the_spending_limit_stops_before_delivery_never_halfway(
    tmp_path: Path, pdf_bytes: bytes
) -> None:
    files = {f"https://docs.test/{n}.pdf": pdf_bytes for n in range(3)}
    sink = FakeSink(budget=Decimal("0.005"))
    summary = await go({"documents": list(files)}, FakeReader(files), sink, tmp_path)
    assert len(sink.rows) == 2 and sink.charged == {DOCUMENT_EVENT: 2}
    assert summary.limit_reached and summary.documents[2].status == "not_reached"
    assert summary.to_dict()["limit_reached"] is True


async def test_the_time_limit_leaves_the_rest_unread_and_unbilled(tmp_path: Path, pdf_bytes: bytes) -> None:
    files = {f"https://docs.test/{n}.pdf": pdf_bytes for n in range(2)}
    clock = iter([300.0, 10.0])
    sink = FakeSink()
    summary = await go(
        {"documents": list(files)}, FakeReader(files), sink, tmp_path, time_left=lambda: next(clock)
    )
    assert len(sink.rows) == 1 and summary.documents[1].status == "not_reached"


async def test_pages_chunks_and_tables_are_options(tmp_path: Path, pdf_bytes: bytes) -> None:
    sink = FakeSink()
    raw = {
        "documents": [URL],
        "includePages": True,
        "chunkTokens": 200,
        "includeTables": False,
        "pages": "1-2",
    }
    await go(raw, FakeReader({URL: pdf_bytes}), sink, tmp_path)
    (row,) = sink.rows
    assert [p["page"] for p in row["pages"]] == [1, 2] and row["pages_converted"] == 2
    assert row["chunks"] and all(c["tokens"] <= 200 for c in row["chunks"]) and "tables" not in row
    assert row["chunks"][0]["pages"] == [1]


async def test_a_huge_document_is_linked_not_inlined(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pdf_bytes: bytes
) -> None:
    monkeypatch.setattr(run_module, "MAX_INLINE_ROW_CHARS", 100)
    sink = FakeSink()
    await go(
        {"documents": [URL], "includePages": True, "chunkTokens": 50},
        FakeReader({URL: pdf_bytes}),
        sink,
        tmp_path,
    )
    (row,) = sink.rows
    assert (
        row["markdown_truncated"]
        and len(row["markdown"]) == 100
        and row["markdown_url"].endswith("document-1.md")
    )
    assert (
        sum(len(p["markdown"]) for p in row["pages"]) <= 100
        and sum(len(c["text"]) for c in row["chunks"]) <= 100
    )
    assert sink.saved["document-1.md"].startswith("# Quarterly Report")


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"documents": "https://a.test/x.pdf"},
        {"documents": ["ftp://a.test/x.pdf"]},
        {"documents": [URL], "ocrLanguages": ["klingon"]},
        {"documents": [URL], "pages": "5-2"},
        {"documents": [URL], "ocr": "always"},
        {"documents": [URL], "chunkTokens": 9000},
        {"documents": [URL], "maxFileSizeMb": True},
        {"base64Documents": [{"filename": "x.pdf"}]},
        {"documents": [f"https://a.test/{n}.pdf" for n in range(1001)]},
    ],
)
def test_bad_inputs_say_what_to_fix(raw: dict[str, object]) -> None:
    with pytest.raises(InputError):
        parse_input(raw)


def test_crawler_style_start_urls_are_accepted() -> None:
    params = parse_input({"startUrls": [{"url": URL}], "ocr": "off", "ocrLanguages": ["eng", "deu"]})
    assert (
        params.sources[0].url == URL and not params.options.ocr and params.options.languages == ("eng", "deu")
    )
