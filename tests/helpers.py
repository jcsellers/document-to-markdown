"""Fakes for the reader and sink, and builders for real documents of every format."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import docx
import openpyxl
import pptx
from PIL import Image, ImageDraw, ImageFont
from protego import Protego
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    ListFlowable,
    ListItem,
    PageBreak,
    PageTemplate,
    Paragraph,
    SimpleDocTemplate,
    Table,
    TableStyle,
)

from doc_to_markdown.http import Robots
from doc_to_markdown.models import Download, SourceStatus

API = "https://api.apify.com"
STYLES = getSampleStyleSheet()
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


@dataclass
class FakeReader:
    """files: url -> bytes, a Download (a failure), or ("redirect", target)."""

    files: dict[str, Any] = field(default_factory=lambda: {})
    robots_txt: dict[str, str | None] = field(default_factory=lambda: {})
    api_base: str = API
    log: list[str] = field(default_factory=lambda: [])
    content_type: str = ""

    async def robots(self, origin: str) -> Robots | None:
        self.log.append(f"robots {origin}")
        text = self.robots_txt.get(origin, "")
        if text is None:
            return None
        return Robots(Protego.parse(text) if text else None)

    def _serve(self, url: str, dest: Path, max_bytes: int) -> Download:
        found = self.files.get(url)
        if found is None:
            return Download(SourceStatus.NOT_FOUND, "HTTP 404: no such file")
        if isinstance(found, Download):
            return found
        if isinstance(found, tuple):
            return Download(SourceStatus.LOADED, "redirect", final_url=found[1])
        if len(found) > max_bytes:
            return Download(SourceStatus.TOO_LARGE, "too large")
        dest.write_bytes(found)
        return Download(SourceStatus.LOADED, path=str(dest), size=len(found), final_url=url,
                        content_type=self.content_type)  # fmt: skip

    async def download(self, url: str, dest: Path, max_bytes: int) -> Download:
        self.log.append(f"get {url}")
        return self._serve(url, dest, max_bytes)

    async def apify(self, url: str, dest: Path, max_bytes: int) -> Download:
        self.log.append(f"api {url}")
        return self._serve(url, dest, max_bytes)


PRICES = {"document": Decimal("0.002"), "extra-pages": Decimal("0.0001"), "ocr-page": Decimal("0.002")}


@dataclass
class FakeSink:
    budget: Decimal | None = None  # the run's spending limit in USD; None = no limit
    rows: list[dict[str, Any]] = field(default_factory=lambda: [])
    charged: dict[str, int] = field(default_factory=lambda: {})
    saved: dict[str, str] = field(default_factory=lambda: {})

    def spent(self) -> Decimal:
        return sum((PRICES[e] * n for e, n in self.charged.items()), Decimal(0))

    def can_afford(self, due: dict[str, int]) -> bool:
        cost = sum((PRICES[e] * n for e, n in due.items()), Decimal(0))
        return self.budget is None or cost <= self.budget - self.spent()

    async def charge(self, event: str, count: int) -> int:
        self.charged[event] = self.charged.get(event, 0) + count
        return count

    async def push(self, rows: list[dict[str, Any]]) -> None:
        self.rows += rows

    async def save_markdown(self, key: str, text: str) -> str:
        self.saved[key] = text
        return f"https://api.apify.com/v2/key-value-stores/test/records/{key}"


def _running_header(canvas: Any, document: Any) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.drawString(72, 750, "ACME Corp - Quarterly Report")
    canvas.drawString(300, 40, str(document.page))
    canvas.restoreState()


def report_pdf(path: Path, pages: int = 3) -> Path:
    """A text PDF: title, headings, a bullet list, a ruled table, a running header and page numbers."""
    story: list[Any] = [
        Paragraph("Quarterly Report", STYLES["Title"]),
        Paragraph("Revenue overview", STYLES["Heading1"]),
        Paragraph(
            "Revenue grew in the third quarter, driven by new customers in Europe. " * 3, STYLES["BodyText"]
        ),
        ListFlowable(
            [
                ListItem(Paragraph("Europe up 20%", STYLES["BodyText"])),
                ListItem(Paragraph("US up 8%", STYLES["BodyText"])),
            ],
            bulletType="bullet",
        ),
        Paragraph("Results by region", STYLES["Heading2"]),
    ]
    table = Table([["Region", "Q2", "Q3"], ["Europe", "1,200", "1,440"], ["US", "2,000", "2,160"]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
    story.append(table)
    for number in range(2, pages + 1):
        story += [PageBreak(), Paragraph(f"Section {number}", STYLES["Heading1"]),
                  Paragraph(f"Body of section {number}. " * 30, STYLES["BodyText"])]  # fmt: skip
    doc = SimpleDocTemplate(str(path), pagesize=letter, title="Q3 Report", author="ACME")
    doc.build(story, onFirstPage=_running_header, onLaterPages=_running_header)
    return path


def two_column_pdf(path: Path) -> Path:
    width, height = letter
    doc = BaseDocTemplate(str(path), pagesize=letter)
    column = (width - 120) / 2
    doc.addPageTemplates(
        [
            PageTemplate(
                frames=[Frame(50, 50, column, height - 100), Frame(70 + column, 50, column, height - 100)]
            )
        ]
    )
    story = [Paragraph(f"LEFT{i} " + "alpha bravo charlie delta echo foxtrot. " * 3, STYLES["BodyText"])
             for i in range(14)]  # fmt: skip
    story += [
        Paragraph(f"RIGHT{i} " + "kilo lima mike november oscar. " * 3, STYLES["BodyText"]) for i in range(14)
    ]
    doc.build(story)
    return path


def scan_image(lines: list[str]) -> Image.Image:
    image = Image.new("RGB", (1700, 2200), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(FONT, 48)
    for number, line in enumerate(lines):
        draw.text((150, 200 + 120 * number), line, font=font, fill="black")
    return image


def scanned_pdf(path: Path, pages: int = 1) -> Path:
    images = [scan_image([f"Scanned Invoice {4470 + n}", "Total due: $1,250.00"]) for n in range(pages)]
    images[0].save(path, "PDF", resolution=200, save_all=True, append_images=images[1:])
    return path


def policy_docx(path: Path) -> Path:
    document = docx.Document()
    document.core_properties.title = "Travel Policy"
    document.add_heading("Travel Policy", 0)
    document.add_heading("Booking", 1)
    para = document.add_paragraph("Book flights through the ")
    para.add_run("portal").bold = True
    document.add_paragraph("Economy under 6 hours", style="List Bullet")
    document.add_paragraph("Business above 6 hours", style="List Bullet")
    table = document.add_table(rows=2, cols=2)
    for (r, c), text in {(0, 0): "Grade", (0, 1): "Hotel cap", (1, 0): "Staff", (1, 1): "$200"}.items():
        table.cell(r, c).text = text
    document.save(str(path))
    return path


def deck_pptx(path: Path) -> Path:
    deck = pptx.Presentation()
    for number, title in enumerate(["Roadmap 2027", "Budget"], start=1):
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        assert slide.shapes.title is not None
        slide.shapes.title.text = title
        slide.placeholders[1].text = f"Point {number}a\nPoint {number}b"
        slide.notes_slide.notes_text_frame.text = f"Say note {number}."  # type: ignore[union-attr]
    deck.save(str(path))
    return path


def sales_xlsx(path: Path) -> Path:
    book = openpyxl.Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.title = "Sales"
    for row in (["Month", "Units"], ["Jan", 10], ["Feb", 12]):
        sheet.append(row)
    book.create_sheet("Empty")
    book.save(path)
    return path


PRICING_HTML = (
    "<html><head><title>Pricing</title></head><body><nav>Home | About | Login</nav><article>"
    "<h1>Pricing</h1><p>Our plans start at $10 per month and include support for every customer, "
    "with no setup fees and no long contracts of any kind.</p><table><tr><th>Plan</th><th>Price</th></tr>"
    "<tr><td>Basic</td><td>$10</td></tr><tr><td>Pro</td><td>$30</td></tr></table></article>"
    "<footer>Copyright 2026</footer></body></html>"
)
