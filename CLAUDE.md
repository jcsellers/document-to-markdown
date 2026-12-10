# CLAUDE.md — document-to-markdown

An Apify actor that converts documents (PDF, scanned PDF, Word, PowerPoint,
Excel, CSV, HTML, text, images) to Markdown and tables for AI agents and sells
them by pay-per-event. Built from the same template as `jcsellers/sql-query-files`
and its siblings; a fix to shared scaffolding (CI, alert action, store test,
smoke pattern, `http.py`) usually belongs in all of them. Low-touch is the
point: everything that can break should tell us, and nothing should need a
human to keep running.

## The rule that is not negotiable

**Read what a site lets any bot read, as ourselves, and stop when it says
no.** This is the StoreWatch Tools access rule, changed by the owner on
2026-11-26 from "only what a site serves to any visitor, plain requests only".

- **Web pages:** robots.txt is asked first, and only the rules for
  `User-agent: *` (or our own name) count. A site that allows Googlebot but
  not everyone is closed to us.
- **APIs and feeds published for programs** are used as documented, within
  their published limits.
- **Official APIs that need a key** are allowed only with a key the buyer
  brings, under the buyer's own agreement with that platform. We never lend
  our own account or key.
- **As ourselves:** an honest User-Agent that names us. No proxies, no
  rotating identities, no cookies or logins, no CAPTCHA solving, no stealth
  or fingerprint evasion.
- **No means no:** a 401/403, a bot challenge (Cloudflare, DataDome and the
  like) or a robots.txt disallow ends that site for the run. It is reported
  (`blocked`, `disallowed_by_robots`) and unbilled, and never retried with a
  different identity.
- **Read the terms before building around one site.** If a site's terms
  forbid automated access, we do not build for it, whatever robots.txt says.
- **Business data, not people.** No profiles of people and no personal
  contact details collected in bulk.

The 2025 Google and Reddit suits against scraping vendors were brought over
circumventing blocks and hiding identities, and the owner is a federal
employee. A feature that needs any of the banned things is a feature we do
not build, and a refusal shown as `blocked` is the correct outcome, not a bug
to engineer around.

**This actor** reads only the documents the buyer names: links (robots.txt
asked on every redirect hop, `sources.fetch_one`; the client never follows
redirects itself), Apify key-value store records (through Apify's API with the
run's token, sent to that API's host only), and files sent inline as base64.
Converters work on the downloaded copy only: they never fetch, follow links in
a document or load its remote images. A PDF password is used only as given;
nothing is guessed or cracked.

`tests/test_policy.py` pins how this actor keeps the rule: only `http.py`
sends requests, robots.txt is asked before every download and hop, cookies are
refused, converters do no network I/O. Change a pin only together with the
feature that needs it, never to make a test pass.

## Billing rules (README promises them to buyers; change both together)

- `document`: one per document delivered with status `ok`; covers its first 20 pages.
- `extra-pages`: one per page beyond the first 20 (Word, HTML, CSV and text
  count one page per started 3,000 characters).
- `ocr-page`: one per page read by OCR in a delivered document.
- Never billed: fetch failures, unreadable, empty, password-required and
  unsupported documents, duplicate links, documents not reached before the
  time or spending limit. A document is delivered whole or not at all: the
  spending check covers all its charges together (`Sink.can_afford`).
- All pinned in `tests/test_run.py`.

## Shared code

The run deadline and the other modules every actor shares (memory store,
collapse guard, batched delivery, the access-rule client pieces, per-site
pacing) live in `jcsellers/storewatch-core`, pinned in `pyproject.toml` to a
release commit's archive. Fix them there, with a test, and move actors to the
new commit with its `scripts/bump.py`; never copy one back in. Shared setup
files (CI, dependency audit, Dependabot, pre-commit) come from its `template/`;
its `scripts/sync_template.py` reports drift. Files this repo keeps as its own
are listed in `.template-keep`.

## Before you push

Run `make verify`. CI runs exactly that: pre-commit hooks, strict pyright on
`src/`, a 90% coverage floor, and `make smoke`, which runs the real Apify entry
point on local storage. The tests need `tesseract` with the `eng` pack on the
machine (CI installs it).

## Layout

- `http.py`: the only code that sends requests; the access policy and robots.txt.
- `sources.py`: each document to disk (robots.txt on every hop), Apify records, base64.
- `detect.py`: which format a file is, magic bytes first.
- `pdf.py`: text-layer PDFs (pdfplumber): reading order, headings, lists, tables.
- `ocr.py`: Tesseract for scanned pages and images; the installed languages.
- `office.py`: Word, PowerPoint, Excel, CSV. `web.py`: HTML (trafilatura), text.
- `markdown.py`: tables, running-line removal, chunks, token estimates.
- `convert.py`: picks the converter; page ranges; billable pages.
- `run.py`: input, orchestration and billing, platform-free and fully tested.
- `main.py`: thin Apify SDK wiring.
- `samples/`: the input prefill and the Store examples read these files from the
  account's public key-value store `storewatch-samples` (readable by name), so
  example links never name the owner. `ops-publish-samples.yml` copies them
  there on every change to `samples/`.

## Things a human reads: render them

The status message, the RESULT record and the README are what buyers and
their AI agents read. After changing any of them, run `make smoke` and read the
output, not just the assertions.
