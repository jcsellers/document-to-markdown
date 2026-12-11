"""Every language Tesseract publishes a model for, and loading the ones not built in.

The Docker image has the 17 most asked-for languages (``ocr.LANGUAGES``). Any
other language in ``ALL`` is downloaded at the start of a run from Tesseract's
own published models (tessdata_fast) through ``http.py``, like any document,
and put next to the built-in models in a folder Tesseract is pointed at. A
run that asks only for built-in languages downloads nothing.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from pathlib import Path

from doc_to_markdown.models import SourceStatus
from doc_to_markdown.ocr import LANGUAGES
from doc_to_markdown.sources import Reader, Source, fetch_one

MODEL_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/{}.traineddata"
MAX_MODEL_BYTES = 30_000_000  # the largest published model is about 12 MB

# tessdata_fast, December 2026 (osd, the orientation model, is not a language)
ALL: dict[str, str] = {
    "afr": "Afrikaans", "amh": "Amharic", "ara": "Arabic", "asm": "Assamese", "aze": "Azerbaijani",
    "aze_cyrl": "Azerbaijani (Cyrillic)", "bel": "Belarusian", "ben": "Bengali", "bod": "Tibetan",
    "bos": "Bosnian", "bre": "Breton", "bul": "Bulgarian", "cat": "Catalan", "ceb": "Cebuano",
    "ces": "Czech", "chi_sim": "Chinese (Simplified)", "chi_sim_vert": "Chinese (Simplified, vertical)",
    "chi_tra": "Chinese (Traditional)", "chi_tra_vert": "Chinese (Traditional, vertical)",
    "chr": "Cherokee", "cos": "Corsican", "cym": "Welsh", "dan": "Danish", "deu": "German",
    "deu_latf": "German (Fraktur)", "div": "Dhivehi", "dzo": "Dzongkha", "ell": "Greek",
    "eng": "English", "enm": "Middle English", "epo": "Esperanto", "equ": "Math equations",
    "est": "Estonian", "eus": "Basque", "fao": "Faroese", "fas": "Persian", "fil": "Filipino",
    "fin": "Finnish", "fra": "French", "frk": "Frankish", "frm": "Middle French", "fry": "Western Frisian",
    "gla": "Scottish Gaelic", "gle": "Irish", "glg": "Galician", "grc": "Ancient Greek", "guj": "Gujarati",
    "hat": "Haitian Creole", "heb": "Hebrew", "hin": "Hindi", "hrv": "Croatian", "hun": "Hungarian",
    "hye": "Armenian", "iku": "Inuktitut", "ind": "Indonesian", "isl": "Icelandic", "ita": "Italian",
    "ita_old": "Italian (old)", "jav": "Javanese", "jpn": "Japanese", "jpn_vert": "Japanese (vertical)",
    "kan": "Kannada", "kat": "Georgian", "kat_old": "Georgian (old)", "kaz": "Kazakh", "khm": "Khmer",
    "kir": "Kyrgyz", "kmr": "Kurmanji Kurdish", "kor": "Korean", "kor_vert": "Korean (vertical)",
    "lao": "Lao", "lat": "Latin", "lav": "Latvian", "lit": "Lithuanian", "ltz": "Luxembourgish",
    "mal": "Malayalam", "mar": "Marathi", "mkd": "Macedonian", "mlt": "Maltese", "mon": "Mongolian",
    "mri": "Maori", "msa": "Malay", "mya": "Burmese", "nep": "Nepali", "nld": "Dutch", "nor": "Norwegian",
    "oci": "Occitan", "ori": "Odia", "pan": "Punjabi", "pol": "Polish", "por": "Portuguese",
    "pus": "Pashto", "que": "Quechua", "ron": "Romanian", "rus": "Russian", "san": "Sanskrit",
    "sin": "Sinhala", "slk": "Slovak", "slv": "Slovenian", "snd": "Sindhi", "spa": "Spanish",
    "spa_old": "Spanish (old)", "sqi": "Albanian", "srp": "Serbian", "srp_latn": "Serbian (Latin)",
    "sun": "Sundanese", "swa": "Swahili", "swe": "Swedish", "syr": "Syriac", "tam": "Tamil",
    "tat": "Tatar", "tel": "Telugu", "tgk": "Tajik", "tha": "Thai", "tir": "Tigrinya", "ton": "Tongan",
    "tur": "Turkish", "uig": "Uyghur", "ukr": "Ukrainian", "urd": "Urdu", "uzb": "Uzbek",
    "uzb_cyrl": "Uzbek (Cyrillic)", "vie": "Vietnamese", "yid": "Yiddish", "yor": "Yoruba",
}  # fmt: skip

# Fetch one model to a path; returns an error message, or None when the file is there.
FetchModel = Callable[[str, Path], Awaitable[str | None]]


class LanguageError(Exception):
    """A language model could not be loaded: nothing is converted or charged."""


def to_download(languages: tuple[str, ...]) -> list[str]:
    return [lang for lang in languages if lang not in LANGUAGES]


def system_tessdata(root: Path = Path("/usr/share/tesseract-ocr")) -> Path:
    """The folder of the image's built-in models (Debian puts them under the major version)."""
    for folder in sorted(root.glob("*/tessdata"), reverse=True):
        if (folder / "eng.traineddata").exists():
            return folder
    raise LanguageError("Could not find Tesseract's language folder.")


async def prepare(
    languages: tuple[str, ...], folder: Path, fetch: FetchModel, built_in: Path | None = None
) -> Path | None:
    """Download the models not built in and return a folder holding every model.

    Returns None when every language is built in (Tesseract's own folder is used).
    """
    wanted = to_download(languages)
    if not wanted:
        return None
    _link_built_in(folder, built_in or system_tessdata())
    for lang in wanted:
        error = await fetch(MODEL_URL.format(lang), folder / f"{lang}.traineddata")
        if error:
            raise LanguageError(f"Could not load the OCR language {lang} ({ALL[lang]}): {error}.")
    return folder


def _link_built_in(folder: Path, built_in: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for entry in built_in.iterdir():  # models, and configs Tesseract may need
        link = folder / entry.name
        if not link.exists():
            link.symlink_to(entry)


def use(folder: Path | None) -> None:
    """Point Tesseract at the folder from ``prepare`` (or leave it on its own)."""
    if folder is not None:
        os.environ["TESSDATA_PREFIX"] = str(folder)


def fetcher(reader: Reader) -> FetchModel:
    """Models are read like any document: robots.txt first, on every hop."""

    async def fetch(url: str, dest: Path) -> str | None:
        got = await fetch_one(reader, Source(label=url, url=url), dest, MAX_MODEL_BYTES)
        return None if got.status is SourceStatus.LOADED else (got.reason or got.status.value)

    return fetch
