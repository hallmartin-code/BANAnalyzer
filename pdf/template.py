"""Blank structure template for the one-page screening report.

The template is rendered by the *same* renderer that produces real reports, from
a placeholder-only report object built out of
:data:`pdf.report_structure.DOCUMENT_STRUCTURE`.  That guarantees the template
always matches the document the app actually generates, and it contains no
company data of any kind.

CLI::

    python -m pdf.template            # writes the PDF, the JSON spec and the Markdown

"""

from __future__ import annotations

import logging
from pathlib import Path

from models.investment_report import (
    BanFit,
    CriterionFit,
    EvidenceField,
    EvidenceStatus,
    InvestmentReport,
    MaturityAssessment,
    Recommendation,
    Risk,
    RoundSufficiency,
    Score,
    ScoreCard,
)
from pdf import layout as L
from pdf.pdf_generator import PDFResult, generate_pdf
from config import TEMPLATE_DIR
from pdf.report_structure import DOCUMENT_STRUCTURE, write_json, write_markdown

logger = logging.getLogger(__name__)

TEMPLATE_FILENAME = "BAN_One_Page_Report_TEMPLATE.pdf"


def _placeholders(section_id: str) -> dict[str, str]:
    """Map ``field key -> placeholder`` for one section of the structure."""
    section = DOCUMENT_STRUCTURE.section(section_id)
    if section is None:  # pragma: no cover - guarded by tests
        raise KeyError(f"Unknown section: {section_id}")
    return {spec.key: spec.placeholder for spec in section.fields}


def _slot_field(placeholder: str) -> EvidenceField:
    """An evidence slot showing its placeholder plus the citation envelope."""
    return EvidenceField(
        value=placeholder,
        status=EvidenceStatus.ANALYTICAL_CONCLUSION,
        source="[Slide N]",
        evidence="[Verbatim supporting text quoted from that slide]",
        confidence=0.5,
        method="template",
    )


def template_report() -> InvestmentReport:
    """An :class:`InvestmentReport` populated entirely with field placeholders."""
    identity = _placeholders("identity")
    strip = _placeholders("deal_strip")
    metrics = _placeholders("key_deal_metrics")
    milestone = _placeholders("next_milestone")
    footer = _placeholders("footer")

    report = InvestmentReport(
        company_name=identity["company_name"],
        tagline=identity["tagline"],
        investor_network=strip["investor_network"],
        investment_thesis=_placeholders("investment_thesis")["investment_thesis"],
    )

    # -- header strip and deal metrics ------------------------------------
    for key in ("industry", "stage", "raise_amount", "valuation", "security_type"):
        setattr(report, key, _slot_field(strip[key]))
    for key in ("revenue", "growth", "customers", "tam", "gross_margin", "capital_raised", "runway"):
        setattr(report, key, _slot_field(metrics[key]))

    # -- traction categories that are held separately, never merged -------
    for key, placeholder in (
        ("contracted_revenue", "[Contracted revenue]"),
        ("pipeline", "[Pipeline, unconverted]"),
        ("pilots", "[Pilots]"),
        ("letters_of_intent", "[Letters of intent]"),
        ("partnerships", "[Partnerships]"),
        ("retention", "[Retention / repeat purchase]"),
    ):
        setattr(report, key, _slot_field(placeholder))

    # -- remaining evidence slots inspected in the application ------------
    for key, placeholder in (
        ("headquarters", "[Headquarters]"),
        ("founded", "[Year founded]"),
        ("amount_committed", "[Amount committed to date]"),
        ("use_of_proceeds", "[Use of proceeds]"),
        ("sam", "[Serviceable market]"),
        ("som", "[Obtainable market]"),
        ("revenue_model", "[Revenue model]"),
        ("cac", "[Customer acquisition cost]"),
        ("ltv", "[Lifetime value]"),
        ("current_runway", "[Runway before the round]"),
        ("monthly_burn", "[Monthly burn]"),
        ("lead_investor", "[Lead investor status]"),
        ("competitors", "[Competitors and alternatives]"),
        ("differentiation", "[Differentiation]"),
        ("intellectual_property", "[IP position]"),
        ("team_summary", "[Founding team and relevant experience]"),
        ("leadership_gaps", "[Leadership gaps]"),
        ("exit_strategy", "[Exit strategy]"),
        ("named_acquirers", "[Named acquirers]"),
        ("comparable_transactions", "[Comparable transactions]"),
    ):
        setattr(report, key, _slot_field(placeholder))

    # -- maturity read-out (application only) -----------------------------
    maturity = MaturityAssessment()
    for key in type(maturity).model_fields:
        label = key.replace("_", " ").title()
        setattr(maturity, key, _slot_field(f"[{label}]"))
    report.maturity = maturity

    # -- scores ------------------------------------------------------------
    report.scores = ScoreCard(
        **{
            key: Score(score=0.0, rationale="[One-sentence rationale for this score]")
            for key in ScoreCard.model_fields
        }
    )
    report.ban_criteria = [
        CriterionFit(
            criterion=criterion,
            rating="INSUFFICIENT INFORMATION",
            explanation="[One sentence explaining the rating]",
        )
        for criterion in _BAN_CRITERIA
    ]

    # -- list sections -----------------------------------------------------
    report.strengths = _numbered("investment_strengths", "strengths", 5)
    report.concerns = _numbered("investment_concerns", "concerns", 5)
    report.deal_killers = []  # the template shows the empty state, as a real report may
    report.investor_questions = _numbered("investor_questions", "investor_questions", 5)

    risk_fields = _placeholders("top_risks")
    report.risks = [
        Risk(
            risk=risk_fields["risks[].risk"].replace("Risk N", f"Risk {index}"),
            severity="MEDIUM",
            probability="UNKNOWN",
            evidence=risk_fields["risks[].evidence"],
            mitigation=risk_fields["risks[].mitigation"],
        )
        for index in range(1, 6)
    ]

    # -- milestone and verdict --------------------------------------------
    report.next_milestone = milestone["next_milestone"]
    report.round_sufficiency = RoundSufficiency.UNCLEAR
    report.round_sufficiency_rationale = milestone["round_sufficiency_rationale"]
    report.ban_fit = BanFit.WEAK
    report.score_band = BanFit.WEAK
    report.recommendation = Recommendation.REVISIT
    report.overall_score = 0.0
    report.investor_readiness = 0.0

    # -- footer provenance -------------------------------------------------
    report.source_filename = footer["source_filename"]
    report.slide_count = 0
    report.analysis_provider = footer["analysis_provider"]
    report.generated_at = footer["generated_at"]
    return report


_BAN_CRITERIA: tuple[str, ...] = (
    "Proven entrepreneurial team",
    "Defensible and differentiated opportunity",
    "Paying customers or meaningful traction",
    "Fundable and scalable business",
    "Credible exit strategy",
    "Mission and ethics compatibility",
)


def _numbered(section_id: str, field_key: str, count: int) -> list[str]:
    """Expand a list placeholder into ``count`` numbered slots."""
    template = _placeholders(section_id)[field_key]
    return [template.replace(" N ", f" {index} ") for index in range(1, count + 1)]


def generate_template_pdf(output_path: str | Path | None = None) -> PDFResult:
    """Render the blank one-page structure template."""
    # The blank template is a project deliverable, so it lives alongside the spec
    # in templates/ rather than in the per-run output/ directory.
    target = Path(output_path) if output_path else TEMPLATE_DIR / TEMPLATE_FILENAME
    base = L.DEFAULT_LAYOUT.__class__(template_mode=True)
    result = generate_pdf(template_report(), target, base_layout=base)
    logger.info("Wrote structure template to %s", result.path)
    return result


def write_all(output_path: str | Path | None = None) -> tuple[Path, Path, Path]:
    """Write the PDF template, the JSON spec, and the Markdown field reference."""
    pdf_path = generate_template_pdf(output_path).path
    return pdf_path, write_json(), write_markdown()


if __name__ == "__main__":  # pragma: no cover - manual helper
    for path in write_all():
        print(path)
