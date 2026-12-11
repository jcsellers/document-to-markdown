"""Apify entry point: wires ``run.run`` to the SDK. Keep logic out of this file."""

from __future__ import annotations

import os
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import httpx
from apify import Actor
from storewatch.deadline import platform_time_left
from storewatch.startup import bounded, started

from doc_to_markdown import languages
from doc_to_markdown.http import Robots, apify_download, download, make_client, real_sleep, robots_for
from doc_to_markdown.models import Download
from doc_to_markdown.run import InputError, parse_input, run


class ApifyReader:
    def __init__(self, client: httpx.AsyncClient, api_base: str) -> None:
        self._client = client
        self._robots: dict[str, Robots | None] = {}
        self.api_base = api_base
        self._token = os.environ.get("APIFY_TOKEN", "")

    async def robots(self, origin: str) -> Robots | None:
        if origin not in self._robots:
            self._robots[origin] = await robots_for(self._client, origin, real_sleep)
        return self._robots[origin]

    async def download(self, url: str, dest: Path, max_bytes: int) -> Download:
        got = await download(self._client, url, dest, max_bytes, real_sleep)
        Actor.log.info("%s: %s %s", url, got.status.value, got.reason)
        return got

    async def apify(self, url: str, dest: Path, max_bytes: int) -> Download:
        got = await apify_download(self._client, url, dest, max_bytes, self._token, real_sleep)
        Actor.log.info("%s: %s %s", url.split("?")[0], got.status.value, got.reason)
        return got


class ApifySink:
    def can_afford(self, due: dict[str, int]) -> bool:
        manager = Actor.get_charging_manager()
        info = manager.get_pricing_info()
        cost = sum(
            (info.per_event_prices.get(event, Decimal(0)) * count for event, count in due.items()), Decimal(0)
        )
        return cost <= info.max_total_charge_usd - manager.calculate_total_charged_amount()

    async def charge(self, event: str, count: int) -> int:
        result = await Actor.charge(event, count=count)
        return result.charged_count

    async def push(self, rows: list[dict[str, Any]]) -> None:
        await cast(Any, Actor).push_data(rows)

    async def save_markdown(self, key: str, text: str) -> str:
        store = await Actor.open_key_value_store()
        await store.set_value(key, text, content_type="text/markdown; charset=utf-8")
        return await store.get_public_url(key)


async def main() -> None:
    async with started(Actor):
        api_base = os.environ.get("APIFY_API_PUBLIC_BASE_URL") or "https://api.apify.com"
        try:
            params = parse_input(await bounded(Actor.get_input, "Reading the input"), api_base)
        except InputError as exc:
            await Actor.fail(status_message=str(exc))
            return
        Actor.log.info("Converting %d document(s)", len(params.sources))
        with tempfile.TemporaryDirectory() as tmp:
            async with make_client() as client:
                reader = ApifyReader(client, api_base)
                try:
                    folder = Path(tmp) / "tessdata"
                    languages.use(
                        await languages.prepare(params.options.languages, folder, languages.fetcher(reader))
                    )
                except languages.LanguageError as exc:
                    await Actor.fail(status_message=f"Not charged: {exc}")
                    return
                summary = await run(
                    params,
                    reader,
                    ApifySink(),
                    Path(tmp),
                    time_left=platform_time_left(),
                )
        await Actor.set_value("RESULT", summary.to_dict())
        await Actor.set_status_message(summary.status_line(), is_terminal=True)
