"""Generate synthetic pitch decks used by the tests and the demo workflow.

The content is deliberately fictional; it exists to exercise extraction, not to
represent any real company.
"""

from __future__ import annotations

from pathlib import Path

SAMPLE_SLIDES: list[tuple[str, list[str]]] = [
    (
        "Helio Grid Systems",
        [
            "Grid-edge battery orchestration for mid-size utilities",
            "Seed round investor presentation - Confidential",
        ],
    ),
    (
        "The Problem",
        [
            "US distribution utilities curtailed 8.4 TWh of renewable generation in 2024.",
            "Existing SCADA tooling cannot dispatch distributed storage below the substation.",
            "Utilities pay peaker penalties averaging $1.9M per summer season.",
        ],
    ),
    (
        "Our Solution",
        [
            "Helio Grid Orchestrator is a control layer that dispatches distributed batteries.",
            "Deployed as software on existing utility hardware - no new field equipment.",
            "Unlike incumbent SCADA vendors, we model each feeder in real time.",
        ],
    ),
    (
        "Traction",
        [
            "$1.4M ARR as of Q2 2025, growing 140% year-over-year.",
            "9 paying customers across 4 states.",
            "2 paid pilots underway with investor-owned utilities.",
            "3 LOIs signed for 2026 deployments.",
            "Qualified pipeline of $6.2M.",
            "Net revenue retention of 118%.",
        ],
    ),
    (
        "Market",
        [
            "TAM of $18B across North American distribution utilities.",
            "SAM of $2.4B for utilities with 100k-1M meters.",
            "Market growing 21% CAGR through 2030 per industry analysts.",
        ],
    ),
    (
        "Business Model",
        [
            "SaaS subscription priced per managed megawatt.",
            "Gross margin of 78% at current scale.",
            "CAC of $84,000 with LTV / CAC ratio of 5.1 : 1.",
            "Average sales cycle of 9 months through utility procurement.",
        ],
    ),
    (
        "Competition",
        [
            "Competitive landscape: legacy SCADA incumbents and two venture-backed startups.",
            "Alternatives today are manual dispatch spreadsheets.",
            "Our advantage over incumbents is feeder-level modeling accuracy.",
        ],
    ),
    (
        "Defensibility",
        [
            "2 issued US patents covering feeder-level state estimation.",
            "Patent-pending dispatch optimization method filed in 2024.",
            "Proprietary data set of 41 million feeder telemetry hours.",
        ],
    ),
    (
        "Team",
        [
            "Dana Whitfield, CEO - co-founder, formerly at a grid analytics company acquired in 2021.",
            "Ravi Menon, CTO - PhD in power systems, 11 years at a national laboratory.",
            "We are recruiting a VP of Sales to lead utility channel expansion.",
        ],
    ),
    (
        "Financing",
        [
            "Raising $4.0M seed round.",
            "Pre-money valuation of $16M.",
            "Instrument: priced equity round, Series Seed preferred stock.",
            "$1.6M already committed by two existing investors.",
            "Previously raised $1.1M to date across pre-seed and grants.",
            "Use of proceeds: 55% engineering, 25% utility sales, 20% deployment operations.",
            "Projected 22 months runway from close.",
        ],
    ),
    (
        "Exit",
        [
            "Exit strategy: strategic acquisition by grid software or utility OEM buyers.",
            "Comparable: a grid analytics vendor was acquired by a European OEM for $340M in 2023.",
            "Expected exit window of 5-7 years.",
        ],
    ),
]


def build_sample_pdf(path: str | Path) -> Path:
    """Render the sample deck as a text-based PDF."""
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.pdfgen import canvas

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    width, height = landscape(letter)
    pdf = canvas.Canvas(str(target), pagesize=landscape(letter))
    for title, lines in SAMPLE_SLIDES:
        pdf.setFont("Helvetica-Bold", 24)
        pdf.drawString(60, height - 80, title)
        pdf.setFont("Helvetica", 14)
        y = height - 130
        for line in lines:
            pdf.drawString(60, y, line)
            y -= 26
        pdf.showPage()
    pdf.save()
    return target


def build_sample_pptx(path: str | Path) -> Path:
    """Render the sample deck as a .pptx with a table and speaker notes."""
    from pptx import Presentation
    from pptx.util import Inches, Pt

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    presentation = Presentation()
    layout = presentation.slide_layouts[1]  # Title and Content

    for index, (title, lines) in enumerate(SAMPLE_SLIDES):
        slide = presentation.slides.add_slide(layout)
        slide.shapes.title.text = title
        body = slide.placeholders[1].text_frame
        body.text = lines[0]
        for line in lines[1:]:
            paragraph = body.add_paragraph()
            paragraph.text = line
            paragraph.font.size = Pt(16)
        if index == 3:  # Traction slide gets a table too
            table_shape = slide.shapes.add_table(
                3, 2, Inches(5.5), Inches(4.6), Inches(3.6), Inches(1.2)
            )
            table = table_shape.table
            table.cell(0, 0).text = "Metric"
            table.cell(0, 1).text = "Value"
            table.cell(1, 0).text = "ARR"
            table.cell(1, 1).text = "$1.4M"
            table.cell(2, 0).text = "Paying customers"
            table.cell(2, 1).text = "9"
        slide.notes_slide.notes_text_frame.text = f"Speaker notes for {title}."
    presentation.save(str(target))
    return target


def build_blank_pptx(path: str | Path, slides: int = 3) -> Path:
    """A presentation with slides but no text -- the 'empty deck' error case."""
    from pptx import Presentation

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    presentation = Presentation()
    blank_layout = presentation.slide_layouts[6]
    for _ in range(slides):
        presentation.slides.add_slide(blank_layout)
    presentation.save(str(target))
    return target


def build_image_only_pdf(path: str | Path, pages: int = 3) -> Path:
    """A PDF whose pages contain only vector graphics (no extractable text)."""
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.pdfgen import canvas

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(target), pagesize=landscape(letter))
    for index in range(pages):
        pdf.setFillColorRGB(0.2, 0.3 + index * 0.1, 0.6)
        pdf.rect(100, 100, 400, 300, fill=1, stroke=0)
        pdf.circle(600, 300, 120, fill=1, stroke=0)
        pdf.showPage()
    pdf.save()
    return target


if __name__ == "__main__":  # pragma: no cover - manual helper
    out = Path(__file__).resolve().parent
    print(build_sample_pdf(out / "sample_deck.pdf"))
    print(build_sample_pptx(out / "sample_deck.pptx"))
