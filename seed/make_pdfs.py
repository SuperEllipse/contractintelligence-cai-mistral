"""Generate realistic, deterministic sample contract PDFs."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "sample_contracts"


def _money(value: Any) -> str:
    return f"${value:,.2f}"


def _footer(contract_ref: str):
    def draw(canvas: Any, document: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#59636E"))
        canvas.drawString(0.65 * inch, 0.4 * inch, contract_ref)
        canvas.drawRightString(
            7.85 * inch, 0.4 * inch, f"Page {document.page}"
        )
        canvas.restoreState()

    return draw


def _heading(story: list[Any], title: str, styles: Any) -> None:
    story.append(Paragraph(title, styles["Heading1"]))
    story.append(Spacer(1, 0.15 * inch))


def _paragraphs(story: list[Any], paragraphs: list[str], styles: Any) -> None:
    for text in paragraphs:
        story.append(Paragraph(text, styles["BodyText"]))
        story.append(Spacer(1, 0.13 * inch))


def _contract_pdf(
    contract: tuple[Any, ...],
    schedules: list[tuple[Any, ...]],
    output: Path,
) -> None:
    (
        contract_ref,
        _,
        vendor_name,
        contract_type,
        start_date,
        end_date,
        currency,
        ceiling,
        payment_days,
    ) = contract
    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="ContractTitle",
            parent=styles["Title"],
            fontSize=23,
            leading=29,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#17365D"),
        )
    )
    styles["BodyText"].fontSize = 10
    styles["BodyText"].leading = 15
    styles["Heading1"].textColor = colors.HexColor("#17365D")
    styles["Heading2"].textColor = colors.HexColor("#2F5597")

    document = SimpleDocTemplate(
        str(output),
        pagesize=LETTER,
        rightMargin=0.65 * inch,
        leftMargin=0.65 * inch,
        topMargin=0.65 * inch,
        bottomMargin=0.65 * inch,
        title=f"{contract_ref} - {vendor_name}",
        author="Northwind Energy Upstream Ltd.",
        invariant=1,
    )
    story: list[Any] = []

    story.extend(
        [
            Spacer(1, 1.0 * inch),
            Paragraph(contract_type.upper(), styles["ContractTitle"]),
            Spacer(1, 0.4 * inch),
            Paragraph(
                "between<br/><b>Northwind Energy Upstream Ltd.</b><br/>"
                f"and<br/><b>{vendor_name}</b>",
                ParagraphStyle(
                    "Parties",
                    parent=styles["BodyText"],
                    alignment=TA_CENTER,
                    fontSize=13,
                    leading=22,
                ),
            ),
            Spacer(1, 0.5 * inch),
            Paragraph(
                f"<b>Contract Number:</b> {contract_ref}<br/>"
                f"<b>Term:</b> {start_date:%d %B %Y} to {end_date:%d %B %Y}<br/>"
                f"<b>Currency:</b> {currency}<br/>"
                f"<b>Ceiling Value:</b> {_money(ceiling)}",
                ParagraphStyle(
                    "Summary",
                    parent=styles["BodyText"],
                    alignment=TA_CENTER,
                    leading=19,
                ),
            ),
            PageBreak(),
        ]
    )

    _heading(story, "1. Definitions and Interpretation", styles)
    _paragraphs(
        story,
        [
            f'"Services" means all work performed by {vendor_name} under an '
            'authorized call-off, including personnel, equipment, reports and '
            'deliverables. "Operator" means Northwind Energy Upstream Ltd. and '
            '"Contractor" means the vendor named on the cover.',
            '"Change Order" means a written amendment signed by authorized '
            "representatives of both parties. A field instruction, timesheet or "
            "purchase-order note does not by itself amend this Agreement.",
            "Headings aid reference only. References to days mean calendar days, "
            "and references to writing include approved electronic records.",
        ],
        styles,
    )
    story.append(PageBreak())

    _heading(story, "5. Term and Performance", styles)
    _paragraphs(
        story,
        [
            f"This Agreement starts on {start_date:%d %B %Y} and, unless "
            f"terminated earlier, ends on {end_date:%d %B %Y}. No work outside "
            "that period is authorized without a signed extension.",
            "Contractor shall perform the Services safely, diligently and in "
            "accordance with applicable law, Operator standards and each call-off. "
            "Contractor remains responsible for its personnel and subcontractors.",
            "Operator may suspend work for safety or operational reasons. The "
            "parties shall document any resulting adjustment through the Change "
            "Order process before additional amounts are invoiced.",
        ],
        styles,
    )
    story.append(PageBreak())

    _heading(story, "7. Rates and Compensation", styles)
    story.append(Paragraph("7.1 Agreed Compensation", styles["Heading2"]))
    _paragraphs(
        story,
        [
            "Compensation is limited to the rates in Schedule B. Those rates "
            "include all overhead, administration and profit unless Schedule B "
            "expressly states otherwise.",
            "Quantities must be supported by approved daily reports or other "
            "records specified in the call-off. Operator owes no minimum volume.",
        ],
        styles,
    )
    story.append(Paragraph("7.3 Escalation", styles["Heading2"]))
    _paragraphs(
        story,
        [
            f"Year 2 rates apply only from {date_text(start_date.year + 1, start_date.month, start_date.day)}. "
            "No escalated rate may be invoiced before that effective date.",
            "The Year 2 values in Schedule B are the sole permitted escalation. "
            "No index, fuel factor or other adjustment applies without a signed "
            "Change Order.",
        ],
        styles,
    )
    story.append(PageBreak())

    _heading(story, "8. Invoicing and Standby", styles)
    story.append(Paragraph("8.2 Invoicing", styles["Heading2"]))
    _paragraphs(
        story,
        [
            f"Invoices are payable {payment_days} days after receipt of a correct "
            "invoice. Each invoice must identify this contract, the call-off, "
            "service code, quantity, rate and supporting record.",
            "Only services and rates listed in Schedule B may be charged. Any "
            "other charge requires a Change Order signed by Operator before the "
            "cost is incurred.",
        ],
        styles,
    )
    story.append(Paragraph("8.4 Standby", styles["Heading2"]))
    _paragraphs(
        story,
        [
            "Standby days must be billed at the applicable Standby Rate in "
            "Schedule B and must not be billed at an operating rate.",
            "A standby claim must state the cause and duration and include the "
            "Operator representative's contemporaneous approval. Approval of time "
            "does not authorize use of a different rate.",
        ],
        styles,
    )
    story.append(PageBreak())

    _heading(story, "12. Audit Rights and Records", styles)
    _paragraphs(
        story,
        [
            "Contractor shall retain invoices, timesheets, equipment logs and "
            "other supporting records for at least five years after final payment.",
            "Operator may inspect and audit those records on reasonable notice. "
            "Contractor shall provide copies and reasonable assistance without "
            "additional charge.",
            "Operator may recover overpayments identified within twenty-four "
            "months after the relevant invoice. Contractor shall issue a credit "
            "within thirty days, without limiting any other remedy.",
        ],
        styles,
    )
    story.append(PageBreak())

    _heading(story, "Schedule B — Rate Schedule", styles)
    anniversary = date(start_date.year + 1, start_date.month, start_date.day)
    year_one_end = anniversary - timedelta(days=1)
    story.append(
        Paragraph(
            f"<b>Year 1:</b> {start_date:%d %B %Y} through "
            f"{year_one_end:%d %B %Y}.<br/><b>Year 2 rates take effect on "
            f"{anniversary:%d %B %Y}, as stated in clause 7.3.</b>",
            styles["BodyText"],
        )
    )
    story.append(Spacer(1, 0.2 * inch))

    by_code: dict[str, list[tuple[Any, ...]]] = defaultdict(list)
    for row in schedules:
        if row[0] == contract_ref:
            by_code[row[1]].append(row)
    table_data: list[list[Any]] = [
        ["Code", "Description", "Unit", "Year 1 rate", "Year 2 rate"]
    ]
    for code, rows in by_code.items():
        rows.sort(key=lambda item: item[5])
        year_one = rows[0]
        year_two = rows[1] if len(rows) > 1 else None
        table_data.append(
            [
                code,
                Paragraph(year_one[2], styles["BodyText"]),
                year_one[3],
                _money(year_one[4]),
                _money(year_two[4]) if year_two else "—",
            ]
        )
    table = Table(
        table_data,
        colWidths=[0.85 * inch, 2.45 * inch, 0.85 * inch, 1.15 * inch, 1.15 * inch],
        repeatRows=1,
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#17365D")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#7F8C8D")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#EEF3F8")]),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 0.25 * inch))
    story.append(
        Paragraph(
            "Rates are stated in USD. A lump-sum mobilization rate, where shown, "
            "applies once during the contract term and is not escalated.",
            styles["BodyText"],
        )
    )
    document.build(
        story,
        onFirstPage=_footer(contract_ref),
        onLaterPages=_footer(contract_ref),
    )


def date_text(year: int, month: int, day: int) -> str:
    """Format a contract date without locale-dependent behavior."""
    return date(year, month, day).strftime("%d %B %Y")


def make_pdfs(data: dict[str, Any], output_dir: Path = OUTPUT_DIR) -> list[Path]:
    """Write one seven-page PDF for each generated contract."""
    output_dir.mkdir(parents=True, exist_ok=True)
    expected_names = {f"{contract[0]}.pdf" for contract in data["contracts"]}
    for old_pdf in output_dir.glob("*.pdf"):
        if old_pdf.name not in expected_names:
            old_pdf.unlink()
    outputs = []
    for contract in data["contracts"]:
        output = output_dir / f"{contract[0]}.pdf"
        _contract_pdf(contract, data["contract_rate_schedule"], output)
        outputs.append(output)
    return outputs
