from __future__ import annotations

from pathlib import Path

import pytest

from doc_to_markdown.detect import detect
from tests.helpers import deck_pptx, policy_docx, report_pdf, sales_xlsx


def test_office_files_are_told_apart_by_their_contents(tmp_path: Path) -> None:
    assert detect(report_pdf(tmp_path / "a.bin"), "a.bin", "application/octet-stream") == "pdf"
    assert detect(policy_docx(tmp_path / "b"), "b", "") == "docx"
    assert detect(deck_pptx(tmp_path / "c"), "c", "") == "pptx"
    assert detect(sales_xlsx(tmp_path / "d"), "d", "") == "xlsx"


@pytest.mark.parametrize(
    ("data", "name", "content_type", "expected"),
    [
        (b"\x89PNG\r\n\x1a\n....", "x", "", "image"),
        (b"<!DOCTYPE html><html>", "report.pdf", "", "html"),  # a .pdf link that returns a web page
        (b"a,b\n1,2\n", "data.csv", "", "csv"),
        (b"hello", "notes.md", "", "text"),
        (b"hello", "page", "text/html", "html"),
        (b"\xd0\xcf\x11\xe0old office", "old.doc", "", None),
        (b"\x00\x01\x02binary", "blob", "", None),
        (b"PKnot a real zip", "x.docx", "", None),
    ],
)
def test_bytes_first_then_type_then_name(
    tmp_path: Path, data: bytes, name: str, content_type: str, expected: str | None
) -> None:
    path = tmp_path / "f"
    path.write_bytes(data)
    assert detect(path, name, content_type) == expected
