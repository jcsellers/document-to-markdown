"""PDFium's fast path reads text pages exactly as pdfplumber does, and leaves drawn pages to it."""

from __future__ import annotations

from pathlib import Path

import pytest

from doc_to_markdown import fastpage, pdf
from doc_to_markdown.convert import Options, convert
from tests.helpers import form_pdf, paper_pdf, report_pdf, two_column_pdf


def _both(path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, str]:
    def text() -> str:
        result = convert(path, "pdf", path.name, Options(ocr=False))
        return "\n\n".join(p.markdown for p in result.pages) + repr([t.rows for t in result.tables])

    fast = text()
    monkeypatch.setattr(pdf, "fast_pages", lambda *_: {})
    return fast, text()


@pytest.mark.parametrize("build", [two_column_pdf, paper_pdf, report_pdf, form_pdf])
def test_the_fast_path_reads_every_page_as_pdfplumber_does(
    build: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = build(tmp_path / "doc.pdf")  # type: ignore[operator]
    fast, plumber = _both(path, monkeypatch)
    assert fast == plumber and fast.strip()


def test_text_pages_take_the_fast_path_and_drawn_pages_do_not(tmp_path: Path) -> None:
    text_only = fastpage.fast_pages(two_column_pdf(tmp_path / "a.pdf"), "", [0])
    assert 0 in text_only and text_only[0].chars and text_only[0].find_tables() == []
    words = text_only[0].filter(lambda c: True).extract_words(extra_attrs=["size"])
    assert words and all("size" in w for w in words)
    report = fastpage.fast_pages(report_pdf(tmp_path / "b.pdf"), "", [0, 1, 2])
    assert sorted(report) == [1, 2]  # page 1 draws a table grid: pdfplumber reads it


def test_an_unreadable_file_falls_back_to_pdfplumber(tmp_path: Path) -> None:
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 not really")
    assert fastpage.fast_pages(broken, "", [0]) == {}
