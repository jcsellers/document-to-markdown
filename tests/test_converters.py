from __future__ import annotations

import re
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from doc_to_markdown.convert import Options, convert, page_filter
from doc_to_markdown.models import DocStatus
from tests.helpers import (
    PRICING_HTML,
    deck_pptx,
    form_pdf,
    paper_pdf,
    policy_docx,
    report_pdf,
    sales_xlsx,
    scan_image,
    scanned_pdf,
    two_column_pdf,
)


def test_a_report_pdf_keeps_headings_lists_and_tables_and_drops_running_lines(tmp_path: Path) -> None:
    done = convert(report_pdf(tmp_path / "r.pdf"), "pdf", "r.pdf", Options())
    text = done.markdown
    assert done.status is DocStatus.OK and done.page_count == 3 and done.ocr_pages == 0
    assert "# Quarterly Report" in text and "## Results by region" in text
    assert "- Europe up 20%\n- US up 8%" in text and "(cid:" not in text
    assert "| Region | Q2 | Q3 |" in text and done.tables[0].rows[1] == ["Europe", "1,200", "1,440"]
    assert text.count("Europe | 1,200") == 1, "a table's text is not repeated as prose"
    assert "ACME Corp - Quarterly Report" not in text, "running header"
    assert done.metadata["title"] == "Q3 Report" and done.metadata["author"] == "ACME"


def test_two_columns_are_read_column_by_column(tmp_path: Path) -> None:
    done = convert(two_column_pdf(tmp_path / "c.pdf"), "pdf", "c.pdf", Options())
    order = re.findall(r"(LEFT\d+|RIGHT\d+)", done.markdown)
    assert order == [f"LEFT{i}" for i in range(14)] + [f"RIGHT{i}" for i in range(14)]


def test_scanned_pages_are_read_by_ocr_only_when_allowed(tmp_path: Path) -> None:
    scan = scanned_pdf(tmp_path / "s.pdf", pages=2)
    done = convert(scan, "pdf", "s.pdf", Options())
    assert done.ocr_pages == 2 and "Scanned Invoice 4470" in done.markdown and "$1,250.00" in done.markdown
    off = convert(scan, "pdf", "s.pdf", Options(ocr=False))
    assert off.status is DocStatus.EMPTY and "OCR" in off.reason and off.ocr_pages == 0
    capped = convert(scan, "pdf", "s.pdf", Options(max_ocr_pages=1))
    assert capped.ocr_pages == 1


def test_only_the_requested_pages_are_converted(tmp_path: Path) -> None:
    wanted = page_filter("2-")
    assert wanted is not None
    done = convert(report_pdf(tmp_path / "r.pdf", pages=4), "pdf", "r.pdf", Options(wanted=wanted))
    assert [p.number for p in done.pages] == [2, 3, 4] and done.page_count == 4
    assert "Quarterly Report" not in done.markdown


def test_a_password_protected_pdf(tmp_path: Path) -> None:
    writer = PdfWriter(clone_from=PdfReader(report_pdf(tmp_path / "r.pdf")))
    writer.encrypt("s3cret")
    locked = tmp_path / "locked.pdf"
    with locked.open("wb") as out:
        writer.write(out)
    assert convert(locked, "pdf", "x", Options()).status is DocStatus.PASSWORD
    assert convert(locked, "pdf", "x", Options(password="nope")).reason == "wrong password"
    assert "Quarterly Report" in convert(locked, "pdf", "x", Options(password="s3cret")).markdown


def test_a_damaged_pdf_is_unreadable(tmp_path: Path) -> None:
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.7\nnot really")
    assert convert(bad, "pdf", "bad.pdf", Options()).status is DocStatus.UNREADABLE


def test_word_keeps_its_own_structure(tmp_path: Path) -> None:
    done = convert(policy_docx(tmp_path / "p.docx"), "docx", "p.docx", Options())
    assert done.markdown.startswith("# Travel Policy\n\n## Booking")
    assert "Book flights through the **portal**" in done.markdown
    assert "- Economy under 6 hours\n- Business above 6 hours" in done.markdown
    assert done.tables[0].rows == [["Grade", "Hotel cap"], ["Staff", "$200"]]
    assert done.metadata["title"] == "Travel Policy"


def test_slides_are_pages_with_titles_and_notes(tmp_path: Path) -> None:
    deck = deck_pptx(tmp_path / "d.pptx")
    done = convert(deck, "pptx", "d.pptx", Options())
    assert done.page_count == 2
    assert done.pages[0].markdown == "## Slide 1: Roadmap 2027\n- Point 1a\n- Point 1b\n> Notes: Say note 1."
    quiet = convert(deck, "pptx", "d.pptx", Options(notes=False, wanted=lambda n: n == 2))
    assert [p.number for p in quiet.pages] == [2] and "Notes" not in quiet.markdown


def test_sheets_are_tables_and_empty_sheets_add_nothing(tmp_path: Path) -> None:
    done = convert(sales_xlsx(tmp_path / "s.xlsx"), "xlsx", "s.xlsx", Options())
    assert done.markdown == "## Sheet: Sales\n\n| Month | Units |\n| --- | --- |\n| Jan | 10 |\n| Feb | 12 |"
    assert done.page_count == 2 and done.tables[0].rows[2] == ["Feb", "12"]


def test_csv_with_semicolons(tmp_path: Path) -> None:
    path = tmp_path / "x.csv"
    path.write_text("name;city\nAda;London\nAlan;Wilmslow\n")
    done = convert(path, "csv", "x.csv", Options())
    assert done.tables[0].rows == [["name", "city"], ["Ada", "London"], ["Alan", "Wilmslow"]]


def test_a_web_page_keeps_its_main_content_and_tables(tmp_path: Path) -> None:
    path = tmp_path / "p.html"
    path.write_text(PRICING_HTML)
    done = convert(path, "html", "https://acme.test/pricing", Options())
    assert done.markdown.startswith("# Pricing") and "$10 per month" in done.markdown
    assert "Login" not in done.markdown and "Copyright" not in done.markdown
    assert done.tables[0].rows == [["Plan", "Price"], ["Basic", "$10"], ["Pro", "$30"]]


def test_images_are_read_by_ocr(tmp_path: Path) -> None:
    path = tmp_path / "i.png"
    scan_image(["Hello from a photo", "Line two"]).save(path)
    done = convert(path, "image", "i.png", Options())
    assert "Hello from a photo" in done.markdown and done.ocr_pages == 1
    assert convert(path, "image", "i.png", Options(ocr=False)).status is DocStatus.EMPTY


def test_text_and_empty_files(tmp_path: Path) -> None:
    path = tmp_path / "t.txt"
    path.write_text("# Notes\n\nplain")
    assert convert(path, "text", "t.txt", Options()).markdown == "# Notes\n\nplain"
    path.write_text("   ")
    assert convert(path, "text", "t.txt", Options()).status is DocStatus.EMPTY


def test_narrow_columns_a_centred_title_and_a_rules_only_table(tmp_path: Path) -> None:
    done = convert(paper_pdf(tmp_path / "p.pdf"), "pdf", "p.pdf", Options())
    text = done.markdown
    assert "# Field Notes on Tides" in text
    assert "Ana Lee" in text, "a centred name is not split at the gutter"
    assert text.index("WEST29") < text.index("EAST00"), "the left column is read before the right one"
    assert "WEST00 " in text and "EAST00" not in text.split("WEST01")[0], "lines are not mixed across columns"
    assert done.tables[-1].rows == [
        ["Country", "Population (millions)", "Capital"],
        ["Austria", "8.9", "Vienna"],
        ["Czech Republic", "10.7", "Prague"],
        ["Denmark", "5.8", "Copenhagen"],
    ], "a table ruled only across is read by its columns; a space inside a cell is not a column"
    assert text.count("Copenhagen") == 1, "table text is not repeated as prose"


def test_labels_and_values_are_not_two_columns(tmp_path: Path) -> None:
    text = convert(form_pdf(tmp_path / "f.pdf"), "pdf", "f.pdf", Options()).markdown
    assert text.index("Field 0") < text.index("value number 0") < text.index("Field 1")


def test_an_upside_down_scan_is_turned_before_reading(tmp_path: Path) -> None:
    lines = [
        "The quarterly report covers sales in every region.",
        "Revenue grew in the north and the west this year.",
        "Costs fell because the new warehouse opened early.",
        "The board approved the budget for the coming year.",
        "Hiring will continue in the second half of the year.",
    ]
    path = tmp_path / "u.png"
    scan_image(lines).rotate(180).save(path)
    text = convert(path, "image", "u.png", Options()).markdown
    assert "quarterly report covers sales" in text
    assert "approved the budget" in text


def test_readable_share_tells_words_from_noise() -> None:
    from doc_to_markdown.ocr import readable_share

    assert readable_share("The board approved the budget.") == 1.0
    assert readable_share("") == 0.0
    assert readable_share("8E3 £5% gE: 2Z ;;") < 0.3


def test_the_prefill_sample_converts_cleanly() -> None:
    """The sample is the first output every user and Apify's tester sees."""
    sample = Path(__file__).resolve().parents[1] / "samples" / "quarterly-report.pdf"
    done = convert(sample, "pdf", sample.name, Options())
    text = done.markdown
    assert "Northwind Outdoor Co. - Q3 2026 Report" not in text, "running header removed"
    assert "steady recovery in direct sales in the United States, where" in text, "one column, in order"
    assert "1. Open a second distributor" in text and "- Europe up 20%" in text
    assert len(done.tables) == 2 and done.tables[0].rows[-1] == ["Total", "4,000", "4,390", "+10%"]


def test_one_column_of_repeated_phrases_is_not_two_columns(tmp_path: Path) -> None:
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    path = tmp_path / "r.pdf"
    body = getSampleStyleSheet()["BodyText"]
    SimpleDocTemplate(str(path), pagesize=letter).build(
        [Paragraph("We expect steady growth. " * 40, body) for _ in range(3)]
    )
    text = convert(path, "pdf", "r.pdf", Options()).markdown
    assert "steady steady" not in text and "growth. growth." not in text


def test_scanned_pages_read_side_by_side_keep_their_order(tmp_path: Path) -> None:
    import threading
    import time

    from doc_to_markdown import pdf

    scan = scanned_pdf(tmp_path / "s.pdf", pages=4)
    active = peak = 0
    lock = threading.Lock()

    def slow_ocr(_path: Path, index: int) -> str:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05 * (4 - index))  # the first page finishes last
        with lock:
            active -= 1
        return f"page {index + 1} text"

    done = pdf.convert(scan, lambda _n: True, slow_ocr, max_ocr_pages=10, ocr_workers=3)
    assert [p.markdown for p in done.pages] == [f"page {n} text" for n in range(1, 5)]
    assert all(p.ocr for p in done.pages) and peak == 3
    capped = pdf.convert(scan, lambda _n: True, slow_ocr, max_ocr_pages=2, ocr_workers=3)
    assert [p.markdown for p in capped.pages] == ["page 1 text", "page 2 text", "", ""]


def test_ocr_workers_follow_the_cores_memory_buys() -> None:
    from doc_to_markdown.ocr import workers

    assert workers({}) == 1 and workers({"ACTOR_MEMORY_MBYTES": "2048"}) == 1
    assert workers({"ACTOR_MEMORY_MBYTES": "8192"}) == 2 and workers({"ACTOR_MEMORY_MBYTES": "x"}) == 1
