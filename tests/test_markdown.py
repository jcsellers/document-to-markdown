from __future__ import annotations

from doc_to_markdown.convert import billable_pages, page_filter
from doc_to_markdown.markdown import (
    chunks,
    clean_rows,
    join_blocks,
    strip_running_lines,
    table_markdown,
    tables_in,
    tokens,
    unhyphenate,
)
from doc_to_markdown.models import Converted, Page


def test_a_table_escapes_pipes_and_pads_short_rows() -> None:
    assert table_markdown([["a", "b|c"], ["1"]]) == "| a | b\\|c |\n| --- | --- |\n| 1 |  |"
    assert table_markdown([]) == ""


def test_empty_rows_and_columns_are_dropped() -> None:
    assert clean_rows([["a", None, "b"], [None, None, None], ["1", "", " 2 "]]) == [["a", "b"], ["1", "2"]]
    assert clean_rows([[None]]) == []


def test_markdown_tables_are_read_back_as_rows() -> None:
    text = "intro\n\n| Plan | Price |\n|---|---|\n| Basic | $10 |\n\nafter"
    assert tables_in(text) == [[["Plan", "Price"], ["Basic", "$10"]]]


def test_list_items_stay_one_list() -> None:
    assert join_blocks(["Intro", "- a", "- b", "Next"]) == "Intro\n\n- a\n- b\n\nNext"


def test_a_line_end_hyphen_is_joined() -> None:
    assert unhyphenate("recov-\nery and well-\nknown") == "recovery and wellknown"


def test_running_headers_footers_and_page_numbers_are_removed() -> None:
    pages = [Page(n, f"ACME Report\nBody {n} text.\nMore {n}.\n{n}") for n in range(1, 5)]
    cleaned = strip_running_lines(pages)
    assert [p.markdown for p in cleaned] == [f"Body {n} text.\nMore {n}." for n in range(1, 5)]
    short = [Page(1, "ACME\nx"), Page(2, "ACME\ny")]
    assert strip_running_lines(short) == short, "two pages are too few to call a line a header"
    numbered = [Page(1, "ACME\nx\n1"), Page(2, "ACME\ny\n2")]
    assert [p.markdown for p in strip_running_lines(numbered)] == ["ACME\nx", "ACME\ny"], (
        "own page numbers go"
    )


def test_chunks_split_at_headings_and_carry_pages() -> None:
    pages = [Page(1, "# Intro\n\nFirst para.\n\nSecond para."), Page(2, "# Details\n\n" + "word " * 300)]
    made = chunks(pages, 100)
    assert made[0].heading == "Intro" and made[0].pages == [1]
    assert all(c.heading == "Details" for c in made[1:]) and made[-1].pages == [2]
    assert all(tokens(c.text) <= 100 for c in made)
    assert made[1].to_dict()["tokens"] == tokens(made[1].text)


def test_page_ranges() -> None:
    wanted = page_filter("1-3, 8, 12-")
    assert wanted is not None
    assert [n for n in range(1, 16) if wanted(n)] == [1, 2, 3, 8, 12, 13, 14, 15]
    assert page_filter("") is not None and page_filter("")(99)  # type: ignore[misc]
    for bad in ("a", "5-2", "0", "1,,2"):
        assert page_filter(bad) is None, bad


def test_text_formats_count_one_page_per_3000_characters() -> None:
    assert billable_pages(Converted("docx", pages=[Page(1, "x" * 6001)])) == 3
    assert billable_pages(Converted("html", pages=[Page(1, "")])) == 1
    assert billable_pages(Converted("pdf", pages=[Page(n, "x") for n in range(1, 5)])) == 4


def test_rows_stacked_in_ruled_cells_are_split() -> None:
    from doc_to_markdown.markdown import clean_rows

    stacked = [["State", "Permit", "Handgun"], ["Alabama\nAlaska", "18,870\n209", "23,022\n3,062"]]
    assert clean_rows(stacked) == [
        ["State", "Permit", "Handgun"],
        ["Alabama", "18,870", "23,022"],
        ["Alaska", "209", "3,062"],
    ]
    wrapped = [["Name", "Note", "Qty"], ["Widget", "ships in\ntwo days", "4"]]
    assert clean_rows(wrapped)[1] == ["Widget", "ships in two days", "4"], (
        "text that wraps in one cell stays one row"
    )


def test_ocr_paragraphs_are_rejoined_and_bullets_become_a_list() -> None:
    from doc_to_markdown.ocr import _paragraphs  # pyright: ignore[reportPrivateUsage]

    text = (
        "Features include it is\n\nextremely fast:\n\n\u00a9 One track\n\u00a2 Two tracks\n\n\u00a9 2024 Acme"
    )
    assert (
        _paragraphs(text)
        == "Features include it is extremely fast:\n\n- One track\n- Two tracks\n\n\u00a9 2024 Acme"
    )
    assert _paragraphs("\u00a9 Acme Corp") == "\u00a9 Acme Corp", "one mark alone is not a list"
