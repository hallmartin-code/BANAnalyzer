"""Word (.docx) and JSON versions of a screening report.

The one-page PDF is the presentation format. Reviewers who want to edit the
wording, add notes, or load the result into another tool use these instead.
Both carry the same content and provenance as the PDF, including the evidence
behind every extracted fact.
"""

from __future__ import annotations

import io
import json
from typing import Any

from analysis.ban_analyzer import AnalysisOutcome
from analysis.scoring import WEIGHTS
from config import NOT_STATED

#: Evidence fields shown in the Word export's deal-metrics table, in order.
_METRICS: tuple[tuple[str, str], ...] = (
    ("raise_amount", "Current raise"),
    ("security_type", "Instrument"),
    ("valuation", "Valuation"),
    ("runway", "Runway (round)"),
    ("current_runway", "Runway before the round"),
    ("revenue", "Revenue"),
    ("growth", "Revenue growth"),
    ("customers", "Customers"),
    ("revenue_model", "Revenue model"),
    ("gross_margin", "Gross margin"),
    ("tam", "TAM"),
    ("sam", "SAM"),
    ("competitors", "Competitors"),
    ("differentiation", "Differentiation"),
    ("intellectual_property", "IP"),
    ("team_summary", "Team"),
    ("exit_strategy", "Exit path"),
    ("named_acquirers", "Named acquirers"),
)


def report_json_bytes(outcome: AnalysisOutcome) -> bytes:
    """The full report plus validation notes, as UTF-8 JSON."""
    report = outcome.report
    payload: dict[str, Any] = {
        "verdict": {
            "recommendation": report.recommendation.value,
            "meaning": report.recommendation.meaning,
            "overall_score": report.overall_score,
            "score_band": report.score_band.value,
            "lowered_by": report.override_reasons,
            "explanation": report.verdict_explanation,
        },
        "analysis_engine": report.analysis_engine_label,
        "analysis_error": outcome.llm_error,
        "validation": {
            "summary": outcome.validation.summary(),
            "notes": outcome.notes,
        },
        "report": report.model_dump(mode="json"),
    }
    return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")


def report_docx_bytes(outcome: AnalysisOutcome) -> bytes:
    """An editable Word document with every section of the report."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    report = outcome.report
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10)

    doc.add_heading(report.company_name, level=0)
    if report.tagline:
        doc.add_paragraph().add_run(report.tagline).italic = True

    verdict = doc.add_paragraph()
    run = verdict.add_run(f"Verdict: {report.recommendation.value}")
    run.bold = True
    run.font.size = Pt(13)
    if "DECLINE" in report.recommendation.value or "REVISIT" in report.recommendation.value:
        run.font.color.rgb = RGBColor(0x9B, 0x2C, 0x2C)
    doc.add_paragraph(report.recommendation.meaning)
    doc.add_paragraph(report.verdict_explanation)
    if outcome.llm_error:
        warning = doc.add_paragraph()
        warning.add_run(
            f"AI analysis unavailable ({outcome.llm_error}). This report is rule-based."
        ).bold = True

    doc.add_heading("Investment thesis", level=1)
    doc.add_paragraph(report.investment_thesis)

    doc.add_heading("Key facts from the deck", level=1)
    table = doc.add_table(rows=1, cols=3)
    table.style = "Light Grid Accent 1"
    for cell, text in zip(table.rows[0].cells, ("Item", "Value", "Source")):
        cell.text = text
    for key, label in _METRICS:
        field = getattr(report, key)
        row = table.add_row().cells
        row[0].text = label
        row[1].text = field.display
        row[2].text = field.source or ("—" if field.display == NOT_STATED else "")

    doc.add_heading("Scorecard", level=1)
    table = doc.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    for cell, text in zip(table.rows[0].cells, ("Category", "Score", "Weight", "Rationale")):
        cell.text = text
    for key, score in report.scores.as_dict().items():
        row = table.add_row().cells
        row[0].text = key.replace("_", " ").title()
        row[1].text = f"{score.score:.1f}"
        row[2].text = f"{WEIGHTS[key]:.0%}"
        row[3].text = score.rationale

    doc.add_heading("BAN criteria", level=1)
    table = doc.add_table(rows=1, cols=3)
    table.style = "Light Grid Accent 1"
    for cell, text in zip(table.rows[0].cells, ("Criterion", "Rating", "Explanation")):
        cell.text = text
    for criterion in report.ban_criteria:
        row = table.add_row().cells
        row[0].text = criterion.criterion
        row[1].text = criterion.rating.value
        row[2].text = criterion.explanation

    for title, items in (
        ("Investment strengths", report.strengths),
        ("Investment concerns", report.concerns),
        ("Deal killers", report.deal_killers or ["No immediate deal killer identified."]),
        ("Investor questions", report.investor_questions),
    ):
        doc.add_heading(title, level=1)
        for item in items:
            doc.add_paragraph(item, style="List Bullet")

    doc.add_heading("Top risks", level=1)
    table = doc.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    for cell, text in zip(table.rows[0].cells, ("Risk", "Severity / probability", "Evidence",
                                                "Mitigation")):
        cell.text = text
    for risk in report.risks:
        row = table.add_row().cells
        row[0].text = risk.risk
        row[1].text = f"{risk.severity.value} / {risk.probability.value}"
        row[2].text = risk.evidence
        row[3].text = risk.mitigation

    doc.add_heading("Next milestone", level=1)
    doc.add_paragraph(report.next_milestone)
    doc.add_paragraph(
        f"Round sufficient to reach it? {report.round_sufficiency.value}. "
        f"{report.round_sufficiency_rationale}"
    )

    doc.add_heading("Evidence behind each fact", level=1)
    table = doc.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    for cell, text in zip(table.rows[0].cells, ("Field", "Value", "Status / source", "Quote")):
        cell.text = text
    for name, field in report.known_fields().items():
        row = table.add_row().cells
        row[0].text = name.replace("maturity.", "").replace("_", " ").title()
        row[1].text = str(field.value)
        row[2].text = f"{field.status.value.replace('_', ' ').title()}, {field.source or 'not cited'}"
        row[3].text = field.evidence or ""

    if outcome.notes:
        doc.add_heading("Validation adjustments", level=1)
        for note in outcome.notes:
            doc.add_paragraph(note, style="List Bullet")

    footer = doc.add_paragraph()
    footer.alignment = WD_ALIGN_PARAGRAPH.LEFT
    footer_run = footer.add_run(
        f"Source: {report.source_filename or 'n/a'} ({report.slide_count} slides) | "
        f"Analysis: {report.analysis_engine_label} | {report.generated_at or ''} | "
        f"{report.investor_network} screening. \"Not stated\" means the fact is absent from "
        "the deck; nothing is inferred."
    )
    footer_run.font.size = Pt(8)

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
