"""Getting each document to local disk.

A file on a website is read only where its robots.txt allows, on every redirect
hop. A file in Apify storage comes through Apify's API with the run's token. A
file the buyer passes inline (base64) is written as given.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import unquote, urlsplit

from doc_to_markdown.http import Robots
from doc_to_markdown.models import Download, SourceStatus

MAX_REDIRECTS = 5


class Reader(Protocol):
    api_base: str

    async def robots(self, origin: str) -> Robots | None: ...
    async def download(self, url: str, dest: Path, max_bytes: int) -> Download: ...
    async def apify(self, url: str, dest: Path, max_bytes: int) -> Download: ...


@dataclass
class Source:
    label: str  # what the buyer gave: a URL or an inline file's name
    url: str = ""
    via_api: bool = False
    inline: str = ""  # base64 content of an inline file

    @property
    def name(self) -> str:
        if self.inline or not self.url:
            return self.label
        return unquote(urlsplit(self.url).path.rsplit("/", 1)[-1]) or urlsplit(self.url).netloc


def api_host(api_base: str) -> str:
    return (urlsplit(api_base).hostname or "").lower()


def url_source(url: str, api_base: str) -> Source:
    parts = urlsplit(url)
    on_api = parts.scheme == "https" and (parts.hostname or "").lower() == api_host(api_base)
    return Source(url, url, on_api)


def origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def write_inline(source: Source, dest: Path, max_bytes: int) -> Download:
    payload = source.inline.split(",", 1)[1] if source.inline.startswith("data:") else source.inline
    if len(payload) * 3 // 4 > max_bytes:
        return Download(SourceStatus.TOO_LARGE, f"larger than {max_bytes // 1_000_000:,} MB")
    try:
        data = base64.b64decode(payload, validate=False)
    except (binascii.Error, ValueError):
        return Download(SourceStatus.UNREADABLE, "the inline file is not valid base64")
    dest.write_bytes(data)
    return Download(SourceStatus.LOADED, path=str(dest), size=len(data), final_url=source.label)


async def fetch_one(reader: Reader, source: Source, dest: Path, max_bytes: int) -> Download:
    """One document to ``dest``. A website file is read only where its robots.txt allows, on every hop."""
    if source.inline:
        return write_inline(source, dest, max_bytes)
    if source.via_api:
        return await reader.apify(source.url, dest, max_bytes)
    url = source.url
    for _ in range(MAX_REDIRECTS + 1):
        robots = await reader.robots(origin(url))
        if robots is None:
            return Download(
                SourceStatus.UNREACHABLE,
                f"{origin(url)}/robots.txt could not be read, so nothing on that site is read",
            )
        if not robots.allows(url):
            return Download(
                SourceStatus.DISALLOWED_BY_ROBOTS, f"{origin(url)}/robots.txt does not allow bots to read it"
            )
        result = await reader.download(url, dest, max_bytes)
        if result.reason != "redirect":
            return result
        url = result.final_url
        if urlsplit(url).scheme not in ("http", "https"):
            return Download(SourceStatus.UNREACHABLE, "redirected to an address that is not a web page")
    return Download(SourceStatus.UNREACHABLE, f"more than {MAX_REDIRECTS} redirects")
