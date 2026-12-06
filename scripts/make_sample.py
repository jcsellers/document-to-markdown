"""Writes samples/quarterly-report.pdf, the document the input prefill converts.

It is the first output every new user and Apify's daily tester sees, so it is
written like a real report and shows what the Actor does: headings, a bullet
list, a ruled table, running headers and page numbers that are removed, and
a word broken across two lines that is rejoined.

Run: uv run python scripts/make_sample.py
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import (
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Table,
    TableStyle,
)

OUT = Path(__file__).resolve().parents[1] / "samples" / "quarterly-report.pdf"
STYLES = getSampleStyleSheet()
BODY = STYLES["BodyText"]


def _header(canvas: Any, document: Any) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.drawString(72, 750, "Northwind Outdoor Co. - Q3 2026 Report")
    canvas.drawString(300, 40, str(document.page))
    canvas.restoreState()


def _table(rows: list[list[str]]) -> Table:
    table = Table(rows, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
            ]
        )
    )
    return table


def main() -> None:
    story: list[Any] = [
        Paragraph("Quarterly Report: Q3 2026", STYLES["Title"]),
        Paragraph("Summary", STYLES["Heading1"]),
        Paragraph(
            "Revenue reached $4.4 million in the third quarter, up 12% on the second. Growth came from "
            "new wholesale customers in Europe and a steady recovery in direct sales in the United "
            "States, where the spring price cuts brought back customers who had paused orders.",
            BODY,
        ),
        Paragraph("Highlights:", BODY),
        ListFlowable(
            [
                ListItem(Paragraph("Europe up 20%, led by Germany and the Netherlands", BODY)),
                ListItem(Paragraph("United States up 8% after two flat quarters", BODY)),
                ListItem(Paragraph("Asia down 1% while the new distributor ramps up", BODY)),
            ],
            bulletType="bullet",
        ),
        Paragraph("Results by region", STYLES["Heading2"]),
        Paragraph("Revenue in thousands of US dollars.", BODY),
        _table(
            [
                ["Region", "Q2 2026", "Q3 2026", "Change"],
                ["Europe", "1,200", "1,440", "+20%"],
                ["United States", "2,000", "2,160", "+8%"],
                ["Asia", "800", "790", "-1%"],
                ["Total", "4,000", "4,390", "+10%"],
            ]
        ),
        PageBreak(),
        Paragraph("Costs and margin", STYLES["Heading1"]),
        Paragraph(
            "Gross margin rose to 41% from 38%. Freight costs fell for the third quarter in a row, and "
            "the new warehouse in Rotterdam cut delivery times to European customers from six days "
            "to three. Marketing spend was held flat while revenue grew.",
            BODY,
        ),
        _table(
            [
                ["Cost line", "Q2 2026", "Q3 2026"],
                ["Cost of goods", "2,480", "2,590"],
                ["Freight", "310", "260"],
                ["Marketing", "420", "420"],
            ]
        ),
        Paragraph("Outlook", STYLES["Heading1"]),
        Paragraph(
            "We expect fourth-quarter revenue between $4.6 and $4.9 million, helped by the holiday "
            "season and a full quarter of the Rotterdam warehouse. The main risk is the cost of "
            "cotton, which rose 9% in October; prices for the spring range will be set in January.",
            BODY,
        ),
        Paragraph("Next steps", STYLES["Heading2"]),
        ListFlowable(
            [
                ListItem(Paragraph("Open a second distributor in Japan by March", BODY)),
                ListItem(Paragraph("Move the online store to the new checkout in November", BODY)),
                ListItem(Paragraph("Review supplier contracts before the cotton price is set", BODY)),
            ],
            bulletType="1",
            bulletFormat="%s.",
        ),
        PageBreak(),
        Paragraph("Appendix: how the figures are prepared", STYLES["Heading1"]),
        Paragraph(
            "Revenue is recognised when goods are shipped. Regional figures use the customer's billing "
            "address, and currency is converted at the average rate for each month. Figures for the "
            "second quarter were restated in August to move two Canadian customers out of the United "
            "States total; the change was below 1% of revenue.",
            BODY,
        ),
    ]
    doc = SimpleDocTemplate(str(OUT), pagesize=letter, title="Q3 2026 Report", author="Northwind Outdoor Co.")
    doc.build(story, onFirstPage=_header, onLaterPages=_header)


if __name__ == "__main__":
    main()
