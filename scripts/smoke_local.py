"""Run the real Apify entry point against local storage with the sample documents.

Exercises the SDK wiring (input, charging, dataset rows, RESULT record, status
message) without network. Usage: uv run python scripts/smoke_local.py
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from typing import Any

from doc_to_markdown import main as entry_point
from doc_to_markdown.http import Robots
from doc_to_markdown.models import Download, SourceStatus

ROOT = Path(__file__).resolve().parents[1]
STORAGE = Path("storage")
SAMPLE = (ROOT / "samples" / "quarterly-report.pdf").read_bytes()
INPUT = json.loads((ROOT / ".actor" / "input_schema.json").read_text())


async def fake_robots(_client: Any, _origin: str, _sleep: Any) -> Robots | None:
    return Robots(None)


async def fake_download(_client: Any, url: str, dest: Path, _max: int, _sleep: Any) -> Download:
    if "quarterly-report.pdf" not in url:
        return Download(SourceStatus.BLOCKED, "HTTP 403: the server refused access")
    dest.write_bytes(SAMPLE)
    return Download(SourceStatus.LOADED, path=str(dest), size=len(SAMPLE), content_type="application/pdf",
                    final_url=url)  # fmt: skip


async def fake_api_download(
    client: Any, url: str, dest: Path, max_bytes: int, _token: Any, sleep: Any
) -> Download:
    """The prefill reads the sample from the public samples store through Apify's API."""
    return await fake_download(client, url, dest, max_bytes, sleep)


def dataset() -> list[dict[str, Any]]:
    folder = STORAGE / "datasets" / "default"
    return [json.loads(p.read_text()) for p in sorted(folder.glob("*")) if not p.name.startswith("__")]


async def one(run_input: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    shutil.rmtree(STORAGE, ignore_errors=True)
    os.environ["APIFY_LOCAL_STORAGE_DIR"] = str(STORAGE)
    os.environ.setdefault("CRAWLEE_PURGE_ON_START", "0")
    path = STORAGE / "key_value_stores" / "default" / "INPUT.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(run_input))
    entry_point.download = fake_download  # type: ignore[assignment]
    entry_point.apify_download = fake_api_download  # type: ignore[assignment]
    entry_point.robots_for = fake_robots  # type: ignore[assignment]
    try:
        await entry_point.main()
    except SystemExit:
        pass  # the SDK exits the process when a run ends
    result = json.loads((STORAGE / "key_value_stores" / "default" / "RESULT").read_text())
    return dataset(), result


async def smoke() -> None:
    prefill = {k: v["prefill"] for k, v in INPUT["properties"].items() if "prefill" in v}
    rows, result = await one({**prefill, "chunkTokens": 300})
    (row,) = rows
    print(
        json.dumps({"row": {k: v for k, v in row.items() if k != "chunks"}, "result": result}, indent=2)[
            :3000
        ]
    )
    assert row["status"] == "ok" and row["format"] == "pdf" and row["table_count"] == 2, row
    assert row["markdown"].startswith("# Quarterly Report"), row["markdown"][:80]
    assert row["chunks"] and row["chunks"][0]["pages"] == [1]
    assert result["status"] == "1 of 1 documents converted (3 pages)", result["status"]
    # Local runs have no pricing, so the SDK charges nothing; tests/test_run.py pins the billing.
    assert set(result["charged"]) == {"document", "extra-pages", "ocr-page"}, result["charged"]

    rows, result = await one({"documents": ["https://refused.test/x.pdf"]})
    print(json.dumps({"rows": rows, "result": result}, indent=2))
    assert rows == [] and result["documents"][0]["status"] == "blocked"
    assert (
        result["status"] == "0 of 1 documents converted (0 pages); 1 not converted (not charged; see RESULT)"
    )


if __name__ == "__main__":
    asyncio.run(smoke())
