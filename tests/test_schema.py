"""The input schema and actor.json describe what the code does."""

from __future__ import annotations

import json
from pathlib import Path

from doc_to_markdown.languages import ALL
from doc_to_markdown.ocr import LANGUAGES
from doc_to_markdown.run import MAX_DOCUMENTS, parse_input

ROOT = Path(__file__).resolve().parents[1]
INPUT = json.loads((ROOT / ".actor" / "input_schema.json").read_text())
ACTOR = json.loads((ROOT / ".actor" / "actor.json").read_text())
DATASET = json.loads((ROOT / ".actor" / "dataset_schema.json").read_text())


def test_the_prefill_reads_this_repos_sample_from_the_public_samples_store() -> None:
    """Through Apify's API (the store is readable by name), so no link names the owner."""
    prefill = {k: v["prefill"] for k, v in INPUT["properties"].items() if "prefill" in v}
    params = parse_input(prefill)
    (source,) = params.sources
    assert source.via_api
    assert source.url.endswith(
        "/key-value-stores/fabricable_steel~storewatch-samples/records/quarterly-report.pdf"
    )
    assert (ROOT / "samples" / "quarterly-report.pdf").exists()


def test_every_language_is_offered_and_the_built_in_ones_are_installed() -> None:
    offered = INPUT["properties"]["ocrLanguages"]["items"]["enum"]
    assert sorted(offered) == sorted(ALL)
    assert offered[: len(LANGUAGES)] == list(LANGUAGES)  # the built-in ones first
    dockerfile = (ROOT / ".actor" / "Dockerfile").read_text()
    for lang in LANGUAGES:
        assert f"tesseract-ocr-{lang.replace('_', '-')}" in dockerfile, lang


def test_defaults_match_the_code() -> None:
    props = INPUT["properties"]
    params = parse_input({"documents": ["https://a.test/x.pdf"]})
    assert props["maxOcrPages"]["default"] == params.options.max_ocr_pages
    assert props["maxFileSizeMb"]["default"] * 1_000_000 == params.max_bytes
    assert props["ocr"]["default"] == "auto" and params.options.ocr
    assert props["password"]["isSecret"] is True
    assert MAX_DOCUMENTS >= 100


def test_the_store_description_states_the_price_and_no_proxies() -> None:
    assert "$2 per 1,000 documents" in ACTOR["description"] and "No proxies" in ACTOR["description"]
    assert len(ACTOR["description"]) <= 300


def test_every_field_a_row_can_have_is_declared() -> None:
    declared = set(DATASET["fields"]["properties"])
    assert {"markdown", "tables", "pages", "chunks", "markdown_url", "metadata", "tokens"} <= declared
    assert set(DATASET["views"]["overview"]["transformation"]["fields"]) <= declared
