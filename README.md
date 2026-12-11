Turn PDFs, Word files, PowerPoint decks, Excel sheets, CSV files, web pages
and scanned images into **clean Markdown an AI agent can read**: headings,
lists and **real tables**, with the running headers, footers and page numbers
taken out. Scanned pages are read by OCR in 125 languages. Ask for chunks and
every chunk comes with its page numbers and the heading it sits under, ready for
a RAG pipeline.

> **Try it free:** press **Start**: the example input returns real results in
> under 10 seconds. Apify's free plan ($5 of usage a month) covers about
> **2,500 documents** of up to 20 pages a month with this Actor, and anything
> that fails or is refused is never charged.

> **No proxies, no logins, no tricks.** Links are read only where the site's
> robots.txt lets any bot read them, under this Actor's own name. A document that
> cannot be read is reported with the reason and never charged.

## Why this one

- **Every common format in one Actor.** PDF (text and scanned), Word (.docx),
  PowerPoint (.pptx), Excel (.xlsx), CSV, HTML pages, text, Markdown, and
  images (PNG, JPG, TIFF including multi-page faxes). Most document Actors on
  the Store read PDF only.
- **Tables stay tables.** Tables with cell borders, tables ruled only across
  (the LaTeX and annual-report style), and statistics tables ruled every few
  rows all become Markdown tables in the text and rows of cells in `tables`,
  so an agent can sum a column instead of guessing from a jumble of numbers.
  Their text is not repeated as prose.
- **Layout-aware PDFs.** Headings from font sizes, bullet lists as lists,
  two-column papers read column by column (even with columns only 10 points
  apart), words split across lines rejoined, and running headers, footers
  and page numbers removed.
- **OCR only where it is needed, at a fraction of the price.** Only pages with
  no text layer are read by OCR, and they cost **$5 per 1,000 pages**, a third
  of the next OCR actor's price. Pages scanned upside down or sideways are
  turned before reading, sentences Tesseract breaks are rejoined, and printed bullets become a list.
- **Built for agents.** Every row has a `tokens` estimate, so an agent can budget
  its context before reading. Files can be sent inline as base64, which suits an
  agent that already holds the file. Optional `chunks` for RAG.
- **Honest output.** Password-protected, damaged, empty and unsupported files
  are reported in the `RESULT` record with the reason, and are free.

## Tested side by side

We ran the two most-used PDF Actors on the Store and this one on the same six
public PDFs on December 6, 2026: a government statistics table, a court
transcript, a two-column LaTeX paper with a table, and three scans (one
straight, one skewed, one with pages upside down and sideways). Proxies were
off for everyone.

| | This Actor | PDF Text Extractor (memo23) | PDF Text Extractor (automation-lab) |
|---|---|---|---|
| Formats | PDF, scans, Word, PowerPoint, Excel, CSV, HTML, images | PDF | PDF |
| Statistics table (55 states and territories, 25 columns) | a table, one row per state | one paragraph of numbers; `98452` read as `98 452` | one paragraph; numbers run together (`02,2481,135`) |
| Two-column paper | columns in order, headings, table as a table | the two columns interleaved line by line | columns in order, no headings, table as text |
| Scans (6 pages) | all 6 read; upside-down pages turned | 3 of 6 read; the turned pages came out as noise | no OCR: the 3 scanned files returned no text |
| Bullets in scans | a Markdown list | `©`, `®` and `¢` symbols | none |
| Run time on Apify | 72 s at 2 GB (59 s of it the 4-page turned scan) | 74 s at 4 GB | 3 s (no OCR) |
| Price for this test | $0.042 (6 documents, 6 OCR pages) | $0.14 (with 4 start events at 4 GB) | $0.014 for the 3 it read |
| Price per 1,000 PDFs (+1,000 OCR pages) | $2 (+$5) | $5 (+$15, + proxy MB) | $3 (no OCR) |

The numbers above are from those runs; the price rows use each Actor's
published per-event prices.

## Quick start

1. Paste links into **Document links**: PDFs, Office files, web pages or images.
2. Run. Each document becomes one row with its `markdown`, `tables` and metadata.
3. For RAG, set **Chunk size for RAG** to 500-1,000 tokens.

## Who uses it

- **AI agents and assistants** that need to read a document a user links to.
- **RAG and search pipelines** that index reports, manuals, policies and decks.
- **Analysts** pulling tables out of annual reports, filings and price lists.
- **Ops teams** turning scanned invoices and forms into text.

## What you get

One row per document converted:

| field | example |
|---|---|
| `file_name`, `format`, `source` | `annual-report.pdf`, `pdf`, the link |
| `title`, `author` | from the document's own properties |
| `page_count`, `pages_converted`, `ocr_pages` | `48`, `48`, `3` |
| `characters`, `tokens` | `91,200`, `22,800` (estimate: characters / 4) |
| `markdown` | the whole document as Markdown |
| `tables` | `[{"page": 7, "rows": [["Region", "Q2", "Q3"], ["Europe", "1,200", "1,440"]]}]` |
| `table_count` | `5` |
| `chunks` | with **Chunk size**: `[{"index": 0, "text": "...", "pages": [1, 2], "heading": "Revenue", "tokens": 610}]` |
| `pages` | with **Markdown per page**: `[{"page": 1, "markdown": "...", "ocr": false}]` |
| `metadata` | subject, creator, producer, created and modified dates |
| `markdown_url`, `markdown_truncated` | for very long documents: the full Markdown is in the run's key-value store |

A slide is a page (`## Slide 3: Title`, its text, tables and speaker notes); a
sheet is a page holding one table (`## Sheet: Sales`).

The run's `RESULT` record lists every document with its status: `ok`, `empty`,
`password_required`, `unsupported_format`, `unreadable`, `blocked`,
`disallowed_by_robots`, `not_found`, `rate_limited`, `unreachable`,
`too_large` or `not_reached`, and what was charged.

## Pricing

Pay per event: you pay only for documents converted.

| Event | Price |
|---|---|
| Document converted (includes its first 20 pages) | **$2 per 1,000 documents** |
| Each page beyond the first 20 | $0.10 per 1,000 pages |
| Each page read by OCR | $5 per 1,000 pages |

A 10-page PDF costs $0.002; a 100-page PDF $0.01; a 10-page scan $0.052. A Word
file or web page counts one page per 3,000 characters.

**Never charged:** documents that could not be fetched or read, empty documents,
ones needing a password you did not give, unsupported formats, duplicate links,
and documents not reached before the run's time or spending limit. A document is
delivered whole or not at all, so a spending limit never leaves you half a file.

## Input

```json
{
  "documents": ["https://example.com/annual-report.pdf", "https://example.com/deck.pptx"],
  "ocr": "auto",
  "ocrLanguages": ["eng", "deu"],
  "pages": "1-20",
  "chunkTokens": 800
}
```

Files can also be sent inline:
`"base64Documents": [{"filename": "invoice.pdf", "data": "<base64>"}]`.
Links to records in your Apify key-value stores work too.

## Use it from Claude, Cursor or any MCP client

Add this Actor as a tool through Apify's MCP server, and your assistant can read
any PDF, Word file, deck or spreadsheet you link to, on its own:

```json
{
  "mcpServers": {
    "apify": {
      "url": "https://mcp.apify.com?tools=fabricable_steel/document-to-markdown"
    }
  }
}
```

It appears as the tool `fabricable_steel--document-to-markdown`. Sign in with
Apify when asked (or add an `Authorization: Bearer <your Apify token>` header). To
keep Apify's general Store search and docs tools as well, use
`?tools=actors,docs,fabricable_steel/document-to-markdown`.

## For AI agents

Input: `documents` (links), `base64Documents` (`[{filename, data}]`), `ocr`
(`auto` or `off`), `ocrLanguages`, `pages` (`"1-5, 8, 12-"`), `password`,
`chunkTokens` (0 for none), `includeTables`, `includePages`. Output: one dataset
item per converted document with `markdown`, `tokens` and `tables`; the
`RESULT` record lists every document's status and reason. Check `tokens` before
reading `markdown` into a context window.

## What it will not do

It does not log in anywhere, use proxies, solve CAPTCHAs or get around a site
that refuses it; it does not crack passwords (it opens a PDF only with the
password you give); and it does not follow links inside documents. A web page
is converted from the single copy it downloaded. Old binary Office files (.doc,
.xls, .ppt) are reported as unsupported: save them as .docx, .xlsx or .pptx.

## Data access policy

- **Robots.txt first.** Before reading a link, and again on every redirect, the
  Actor asks that site's robots.txt and follows the rules for all bots
  (`User-agent: *`) or for its own name. A site that allows only named crawlers
  is not read.
- **One honest identity.** Every request names this Actor in its User-Agent. No
  proxies, no rotating identities, no cookies, no logins.
- **No means no.** A 401 or 403, a bot challenge or a robots.txt disallow is
  reported as `blocked` or `disallowed_by_robots`, not charged, and never
  retried another way.
- **Your files stay yours.** Documents are converted in the run's own container
  and deleted when converted. Nothing is sent anywhere else.

## Works well with

- [Merge, Dedupe & SQL over Datasets](https://apify.com/fabricable_steel/sql-query-files): query the tables this actor pulls out of PDFs and spreadsheets with SQL.
- [RSS & Podcast Feed Reader](https://apify.com/fabricable_steel/feed-monitor): pick up new reports from a feed, then convert them here.
- [Website Change Monitor](https://apify.com/fabricable_steel/website-change-monitor): get told when a document page changes.

All of them follow the same rules: robots.txt respected, our own name on every request, and you pay only for results.

## FAQ

**How accurate is OCR?** It uses Tesseract at 200 dpi: very good on clean scans
and printed text, weaker on handwriting and low-quality photos. Pick the
document's languages in **OCR languages**.

**Which OCR languages are there?** All 125 that Tesseract publishes, from
Afrikaans to Yoruba, including Ukrainian, Thai, Hebrew, Greek and vertical
Chinese, Japanese and Korean. Seventeen common ones are built in (English,
German, French, Spanish, Italian, Portuguese, Dutch, Polish, Russian, Turkish,
Japanese, Chinese simplified and traditional, Korean, Arabic, Hindi and
Vietnamese); any other is loaded at the start of the run, which adds a few
seconds and costs nothing extra.

**Does it keep images?** No. It returns text and tables. Scanned images are read
by OCR.

**What about a very long document?** Each row holds up to 1.5 million
characters. Beyond that, the row has the start, `markdown_truncated: true` and a
`markdown_url` to the whole document in the run's key-value store.

**Can I convert part of a document?** Yes: **Pages** takes ranges like
`1-5, 8, 12-` for PDF pages, slides or sheets.
