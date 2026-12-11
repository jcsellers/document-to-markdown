"""OCR languages beyond the 17 built in are downloaded once, at the start of a run."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from doc_to_markdown import languages
from doc_to_markdown.languages import ALL, MODEL_URL, LanguageError, prepare, to_download, use
from doc_to_markdown.ocr import LANGUAGES
from doc_to_markdown.run import InputError, parse_input


def test_every_built_in_language_is_a_published_one() -> None:
    assert set(LANGUAGES) <= set(ALL)
    assert len(ALL) >= 120


def test_built_in_languages_download_nothing() -> None:
    assert to_download(("eng", "deu")) == []
    assert to_download(("eng", "ukr", "tha")) == ["ukr", "tha"]


async def test_only_built_in_languages_keep_tesseracts_own_folder(tmp_path: Path) -> None:
    async def fetch(url: str, dest: Path) -> str | None:
        raise AssertionError("nothing to fetch")

    assert await prepare(("eng",), tmp_path / "t", fetch, tmp_path) is None


async def test_other_languages_are_fetched_next_to_the_built_in_models(tmp_path: Path) -> None:
    system = tmp_path / "system"
    system.mkdir()
    (system / "eng.traineddata").write_bytes(b"eng")
    (system / "osd.traineddata").write_bytes(b"osd")
    (system / "configs").mkdir()
    asked: list[str] = []

    async def fetch(url: str, dest: Path) -> str | None:
        asked.append(url)
        dest.write_bytes(b"model")
        return None

    folder = await prepare(("eng", "ukr"), tmp_path / "t", fetch, system)
    assert folder == tmp_path / "t"
    assert asked == [MODEL_URL.format("ukr")]
    names = {p.name for p in folder.iterdir()}
    assert names == {"configs", "eng.traineddata", "osd.traineddata", "ukr.traineddata"}
    assert (folder / "eng.traineddata").read_bytes() == b"eng"


async def test_a_model_that_cannot_be_read_stops_the_run_before_any_charge(tmp_path: Path) -> None:
    async def fetch(url: str, dest: Path) -> str | None:
        return "HTTP 404: no such file"

    with pytest.raises(LanguageError, match="ukr \\(Ukrainian\\): HTTP 404"):
        await prepare(("ukr",), tmp_path / "t", fetch, tmp_path)


def test_use_points_tesseract_at_the_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TESSDATA_PREFIX", "before")
    use(None)
    assert os.environ["TESSDATA_PREFIX"] == "before"
    monkeypatch.delenv("TESSDATA_PREFIX")
    use(None)
    assert "TESSDATA_PREFIX" not in os.environ
    use(tmp_path)
    assert os.environ["TESSDATA_PREFIX"] == str(tmp_path)


def test_system_folder_is_found(tmp_path: Path) -> None:
    assert (languages.system_tessdata() / "eng.traineddata").exists()
    with pytest.raises(LanguageError, match="language folder"):
        languages.system_tessdata(tmp_path)


def test_the_input_takes_any_published_language_and_refuses_others() -> None:
    params = parse_input({"documents": ["https://a.test/x.pdf"], "ocrLanguages": ["ukr", "eng"]})
    assert params.options.languages == ("ukr", "eng")
    with pytest.raises(InputError, match="Tesseract language codes"):
        parse_input({"documents": ["https://a.test/x.pdf"], "ocrLanguages": ["klingon"]})
