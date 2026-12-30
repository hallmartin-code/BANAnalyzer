"""One-page PDF renderer for the BAN investment screening report.

Rendering is deterministic and two-pass: the same code measures the layout with
``canvas=None`` and then draws it.  A fit loop tries progressively tighter
:class:`~pdf.layout.LayoutConfig` variants until every section fits on a single
US-Letter landscape page; the document is never silently allowed to spill onto a
second page.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from reportlab.pdfgen.canvas import Canvas

from config import NOT_STATED
from models.investment_report import InvestmentReport, Risk
from pdf import layout as L
from pdf.report_structure import DOCUMENT_STRUCTURE
from utils.file_utils import output_path_for

logger = logging.getLogger(__name__)

#: Section titles that must be present in the finished PDF, taken from the
#: document structure template so the two can never drift apart.
REQUIRED_SECTIONS: tuple[str, ...] = DOCUMENT_STRUCTURE.required_section_titles()

NO_DEAL_KILLER = DOCUMENT_STRUCTURE.section("deal_killers").empty_state


def _slot(cfg: L.LayoutConfig, value: str, placeholder: str) -> str:
    """Return ``value``, or a bracketed placeholder in blank-template mode."""
    return placeholder if cfg.template_mode else value

#: Successive (scale, condense) attempts for the page-fit loop, largest first.
#: Scales above 1.0 let a sparse report grow into the page instead of leaving a
#: half-empty sheet; scales below 1.0 pull a dense report back onto one page.
FIT_STEPS: tuple[tuple[float, int], ...] = (
    (1.18, 0),
    (1.12, 0),
    (1.06, 0),
    (1.00, 0),
    (0.97, 0),
    (0.94, 1),
    (0.91, 1),
    (0.88, 2),
    (0.85, 2),
    (0.82, 3),
    (0.78, 3),
)


class PDFGenerationError(RuntimeError):
    """Raised when a valid one-page PDF could not be produced."""


@dataclass
class PDFResult:
    """Outcome of a render, including the page-fit audit trail."""

    path: Path
    page_count: int
    scale: float
    condense: int
    attempts: int
    overflow: float
    warnings: list[str] = field(default_factory=list)

    @property
    def is_single_page(self) -> bool:
        return self.page_count == 1


# --------------------------------------------------------------------------
# Section renderers -- each returns the vertical space it consumed
# --------------------------------------------------------------------------


def _header(canvas: Canvas | None, report: InvestmentReport, cfg: L.LayoutConfig) -> float:
    x, width = cfg.margin_x, cfg.content_width
    y = cfg.content_top
    used = 0.0

    name = L.truncate_to_width(report.company_name, L.FONT_BOLD, cfg.font_header, width * 0.62)
    if canvas is not None:
        canvas.setFont(L.FONT_BOLD, cfg.font_header)
        canvas.setFillColor(L.INK)
        canvas.drawString(x, y - cfg.font_header, name)

    # Right-hand readiness block: the score and the one verdict.
    fit_label = _slot(cfg, report.recommendation.value, "[VERDICT]")
    readiness = _slot(cfg, f"{report.overall_score:.0f}/100", "[XX]/100")
    if canvas is not None:
        canvas.setFont(L.FONT_BOLD, cfg.font_header * 0.86)
        canvas.setFillColor(L.score_color(report.investor_readiness))
        canvas.drawRightString(x + width, y - cfg.font_header, readiness)
        label = "INVESTOR READINESS"
        canvas.setFont(L.FONT_BOLD, cfg.font_micro)
        canvas.setFillColor(L.MUTED)
        canvas.drawRightString(x + width, y - cfg.font_header - cfg.font_micro - 1.5, label)

    badge_width, badge_height = L.draw_badge(
        None, fit_label, 0, 0, cfg, L.fit_color(fit_label), size=cfg.font_small
    )
    if canvas is not None:
        readiness_width = L.text_width(readiness, L.FONT_BOLD, cfg.font_header * 0.86)
        # Sit the badge alongside the digits, clear of the label underneath.
        L.draw_badge(
            canvas,
            fit_label,
            x + width - readiness_width - badge_width - 9,
            y - cfg.font_header * 0.34,
            cfg,
            L.fit_color(fit_label),
            size=cfg.font_small,
        )
    used += cfg.font_header + 2.0

    tagline = report.tagline or (
        report.investment_thesis if report.investment_thesis != NOT_STATED else ""
    )
    if tagline:
        used += L.draw_paragraph(
            canvas,
            tagline,
            x,
            y - used,
            width * 0.62,
            cfg,
            size=cfg.font_small,
            font=L.FONT_OBLIQUE,
            color=L.INK_SOFT,
            max_lines=1,
        )
    used += 3.0

    # Metric strip.
    cells: list[tuple[str, str]] = [
        ("INDUSTRY", report.industry.display),
        ("STAGE", report.stage.display),
        ("RAISE", report.raise_amount.display),
        ("VALUATION", report.valuation.display),
        ("SECURITY", report.security_type.display),
        ("NETWORK", report.investor_network),
    ]
    strip_height = cfg.font_label + cfg.font_body * cfg.line_gap + 6.0
    L.draw_panel(canvas, x, y - used, width, strip_height, fill=L.BAND)
    cell_width = width / len(cells)
    for index, (label, value) in enumerate(cells):
        cell_x = x + index * cell_width + 5.0
        inner_width = cell_width - 10.0
        if canvas is not None:
            canvas.setFont(L.FONT_BOLD, cfg.font_label)
            canvas.setFillColor(L.MUTED)
            canvas.drawString(cell_x, y - used - cfg.font_label - 3.0, label)
            canvas.setFont(L.FONT_BOLD, cfg.font_body)
            canvas.setFillColor(L.value_color(value))
            canvas.drawString(
                cell_x,
                y - used - cfg.font_label - cfg.font_body - 5.0,
                L.truncate_to_width(value, L.FONT_BOLD, cfg.font_body, inner_width),
            )
            if index:
                canvas.setStrokeColor(L.RULE)
                canvas.setLineWidth(0.4)
                canvas.line(
                    x + index * cell_width, y - used - strip_height + 3, x + index * cell_width, y - used - 3
                )
    used += strip_height + cfg.section_gap
    return used


def _thesis(canvas: Canvas | None, report: InvestmentReport, cfg: L.LayoutConfig) -> float:
    x, width = cfg.margin_x, cfg.content_width
    y = cfg.content_top - _header(None, report, cfg)
    used = L.draw_section_header(canvas, "Investment Thesis", x, y, width, cfg)
    used += L.draw_paragraph(
        canvas,
        report.investment_thesis,
        x,
        y - used,
        width,
        cfg,
        size=cfg.font_body,
        color=L.INK,
        max_lines=3 if cfg.condense < 2 else 2,
    )
    return used + cfg.section_gap


def _snapshot(
    canvas: Canvas | None, report: InvestmentReport, x: float, y: float, width: float, cfg: L.LayoutConfig
) -> float:
    from analysis.scoring import SNAPSHOT_CATEGORIES

    used = L.draw_section_header(canvas, "Investment Snapshot", x, y, width, cfg)
    scores = report.scores.as_dict()
    per_row = 4
    gap = 6.0
    cell_width = (width - gap * (per_row - 1)) / per_row
    row_height = 0.0
    for index, (key, label) in enumerate(SNAPSHOT_CATEGORIES):
        column = index % per_row
        row = index // per_row
        if column == 0 and row:
            used += row_height + 4.0
        cell_x = x + column * (cell_width + gap)
        row_height = L.draw_score_cell(
            canvas, label, scores[key].score, cell_x, y - used, cell_width, cfg
        )
    used += row_height
    return used + cfg.section_gap


def _metrics(
    canvas: Canvas | None, report: InvestmentReport, x: float, y: float, width: float, cfg: L.LayoutConfig
) -> float:
    rows: list[tuple[str, str]] = [
        ("Revenue", report.revenue.display),
        ("Revenue growth", report.growth.display),
        ("Customers", report.customers.display),
        ("TAM", report.tam.display),
        ("Gross margin", report.gross_margin.display),
        ("Capital raised", report.capital_raised.display),
        ("Current raise", report.raise_amount.display),
        ("Valuation", report.valuation.display),
        ("Runway (round)", report.runway.display),
    ]
    used = L.draw_section_header(canvas, "Key Deal Metrics", x, y, width, cfg)
    for label, value in rows:
        used += L.draw_kv_row(canvas, label, value, x, y - used, width, cfg)
    return used + cfg.section_gap


def _bullet_section(
    canvas: Canvas | None,
    title: str,
    items: Sequence[str],
    x: float,
    y: float,
    width: float,
    cfg: L.LayoutConfig,
    limit: int = 5,
    color: L.Color = L.INK_SOFT,
    accent: L.Color | None = None,
) -> float:
    used = L.draw_section_header(canvas, title, x, y, width, cfg, accent=accent)
    body = L.condense_items(items, cfg, limit)
    if not body:
        body = [NOT_STATED]
    used += L.draw_bullets(
        canvas,
        body,
        x,
        y - used,
        width,
        cfg,
        size=cfg.font_body,
        color=color,
        max_lines_per_item=3 if cfg.condense < 2 else 2,
    )
    return used + cfg.section_gap


def _risks(
    canvas: Canvas | None, risks: Sequence[Risk], x: float, y: float, width: float, cfg: L.LayoutConfig
) -> float:
    used = L.draw_section_header(canvas, "Top Risks", x, y, width, cfg)
    if not risks:
        used += L.draw_paragraph(canvas, NOT_STATED, x, y - used, width, cfg, color=L.UNKNOWN)
        return used + cfg.section_gap

    for risk in risks[:5]:
        tag = _slot(cfg, f"{risk.severity.value[0]}/{risk.probability.value[0]}", "[S/P]")
        tag_width = L.text_width("H/H", L.FONT_BOLD, cfg.font_micro) + 7.0
        if canvas is not None:
            color = {
                "HIGH": L.CONCERN,
                "MEDIUM": L.WATCH,
                "LOW": L.POSITIVE,
            }.get(risk.severity.value, L.UNKNOWN)
            canvas.setFillColor(color)
            canvas.setFont(L.FONT_BOLD, cfg.font_micro)
            canvas.drawString(x, y - used - cfg.font_body, tag)
        text = risk.risk
        if cfg.condense == 0 and risk.evidence and risk.evidence != NOT_STATED:
            text = f"{risk.risk} — {risk.evidence}"
        used += L.draw_paragraph(
            canvas,
            text,
            x + tag_width,
            y - used,
            width - tag_width,
            cfg,
            size=cfg.font_body,
            color=L.INK_SOFT,
            max_lines=2 if cfg.condense < 2 else 1,
        )
        used += cfg.bullet_gap
    return used + cfg.section_gap


def _milestone(
    canvas: Canvas | None, report: InvestmentReport, x: float, y: float, width: float, cfg: L.LayoutConfig
) -> float:
    used = L.draw_section_header(canvas, "Next Milestone", x, y, width, cfg)
    used += L.draw_paragraph(
        canvas,
        report.next_milestone,
        x,
        y - used,
        width,
        cfg,
        size=cfg.font_body,
        color=L.value_color(report.next_milestone),
        max_lines=2,
    )
    used += 2.0

    label = "ROUND SUFFICIENT TO REACH IT?"
    sufficiency = _slot(cfg, report.round_sufficiency.value, "[YES / NO / UNCLEAR]")
    label_width = L.text_width(label, L.FONT_BOLD, cfg.font_label) + 5.0
    badge_width, badge_height = L.draw_badge(
        None, sufficiency, 0, 0, cfg, L.fit_color(sufficiency), size=cfg.font_micro
    )
    if canvas is not None:
        canvas.setFont(L.FONT_BOLD, cfg.font_label)
        canvas.setFillColor(L.MUTED)
        canvas.drawString(x, y - used - badge_height + 2.2, label)
        L.draw_badge(
            canvas,
            sufficiency,
            x + label_width,
            y - used,
            cfg,
            L.fit_color(sufficiency),
            size=cfg.font_micro,
        )
    used += badge_height + 2.0
    used += L.draw_paragraph(
        canvas,
        report.round_sufficiency_rationale,
        x,
        y - used,
        width,
        cfg,
        size=cfg.font_small,
        color=L.INK_SOFT,
        max_lines=2 if cfg.condense < 2 else 1,
    )
    return used + cfg.section_gap


def _recommendation(
    canvas: Canvas | None, report: InvestmentReport, x: float, y: float, width: float, cfg: L.LayoutConfig
) -> float:
    used = L.draw_section_header(canvas, "Final Recommendation", x, y, width, cfg)

    rec_label = _slot(cfg, report.recommendation.value, "[VERDICT]")
    _, badge_height = L.draw_badge(None, rec_label, 0, 0, cfg, L.fit_color(rec_label))
    if canvas is not None:
        L.draw_badge(canvas, rec_label, x, y - used, cfg, L.fit_color(rec_label))
        readiness = _slot(cfg, f"{report.investor_readiness:.1f}/10", "[X.X]/10")
        canvas.setFont(L.FONT_BOLD, cfg.font_body)
        canvas.setFillColor(L.score_color(report.investor_readiness))
        canvas.drawRightString(x + width, y - used - badge_height + 2.2, readiness)
    used += badge_height + 3.0

    band = _slot(cfg, report.score_band.value, "[SCORE BAND]")
    if not cfg.template_mode:
        from models.investment_report import band_range

        band = f"{band} ({band_range(report.score_band)})"
        if report.recommendation is not report.band_verdict:
            band += f"; without the findings below it would be {report.band_verdict.value}"
    meaning = report.recommendation.meaning if not cfg.template_mode else "[What the verdict means]"
    used += L.draw_paragraph(
        canvas,
        f"{meaning} Score band: {band}.",
        x,
        y - used,
        width,
        cfg,
        size=cfg.font_small,
        color=L.INK_SOFT,
        max_lines=2 if cfg.condense < 2 else 1,
    )
    if report.score_overridden and report.override_reasons:
        reasons = "; ".join(r.rstrip(".") for r in report.override_reasons)
        used += L.draw_paragraph(
            canvas,
            f"{report.override_heading}: {reasons}.",
            x,
            y - used,
            width,
            cfg,
            size=cfg.font_small,
            color=L.CONCERN,
            max_lines=3 if cfg.condense < 2 else 2,
        )
    return used + cfg.section_gap


def _footer(canvas: Canvas | None, report: InvestmentReport, cfg: L.LayoutConfig) -> float:
    x, width = cfg.margin_x, cfg.content_width
    y = cfg.content_bottom + cfg.font_micro + 3.0
    slide_count = _slot(cfg, str(report.slide_count), "[N]")
    parts = [
        f"Source: {report.source_filename or 'n/a'} ({slide_count} slides)",
        f"Analysis: {report.analysis_engine_label}",
        report.generated_at or "",
        f"{report.investor_network} screening",
    ]
    left = "  |  ".join(p for p in parts if p)
    if canvas is not None:
        L.draw_rule(canvas, x, y + cfg.font_micro + 1.5, width)
        canvas.setFont(L.FONT_REGULAR, cfg.font_micro)
        canvas.setFillColor(L.MUTED)
        canvas.drawString(x, y, L.truncate_to_width(left, L.FONT_REGULAR, cfg.font_micro, width * 0.7))
        canvas.drawRightString(
            x + width,
            y,
            '"Not stated" means the fact is absent from the deck; nothing is inferred.',
        )
    return cfg.font_micro + 6.0


# --------------------------------------------------------------------------
# Page assembly
# --------------------------------------------------------------------------


@dataclass
class _Fit:
    overflow: float
    left_used: float
    right_used: float
    available: float


def _render_page(canvas: Canvas | None, report: InvestmentReport, cfg: L.LayoutConfig) -> _Fit:
    """Measure (canvas=None) or draw one page; returns the fit measurement."""
    header_used = _header(canvas, report, cfg)
    thesis_used = _thesis(canvas, report, cfg)
    footer_used = _footer(canvas, report, cfg)

    top = cfg.content_top - header_used - thesis_used
    available = top - cfg.content_bottom - footer_used
    left_x, left_width, right_x, right_width = L.columns(cfg, ratio=0.52)

    deal_killers = report.deal_killers or [NO_DEAL_KILLER]

    left_used = 0.0
    left_used += _snapshot(canvas, report, left_x, top, left_width, cfg)
    left_used += _bullet_section(
        canvas, "Investment Strengths", report.strengths, left_x, top - left_used, left_width, cfg,
        accent=L.POSITIVE,
    )
    left_used += _risks(canvas, report.risks, left_x, top - left_used, left_width, cfg)
    left_used += _milestone(canvas, report, left_x, top - left_used, left_width, cfg)

    right_used = 0.0
    right_used += _metrics(canvas, report, right_x, top, right_width, cfg)
    right_used += _bullet_section(
        canvas, "Investment Concerns", report.concerns, right_x, top - right_used, right_width, cfg,
        accent=L.WATCH,
    )
    right_used += _bullet_section(
        canvas, "Deal Killers", deal_killers, right_x, top - right_used, right_width, cfg,
        limit=3,
        color=L.CONCERN if report.deal_killers else L.UNKNOWN,
        accent=L.CONCERN,
    )
    right_used += _bullet_section(
        canvas, "Investor Questions", report.investor_questions, right_x, top - right_used,
        right_width, cfg,
    )
    right_used += _recommendation(canvas, report, right_x, top - right_used, right_width, cfg)

    overflow = max(left_used, right_used) - available
    return _Fit(overflow=overflow, left_used=left_used, right_used=right_used, available=available)


def _measure(report: InvestmentReport, cfg: L.LayoutConfig) -> _Fit:
    return _render_page(None, report, cfg)


def choose_layout(
    report: InvestmentReport, base: L.LayoutConfig | None = None
) -> tuple[L.LayoutConfig, _Fit, int]:
    """Find the largest layout variant whose content still fits on one page."""
    base = base or L.DEFAULT_LAYOUT
    last: tuple[L.LayoutConfig, _Fit] | None = None
    for attempt, (scale, condense) in enumerate(FIT_STEPS, start=1):
        cfg = base.scaled(scale, condense=condense)
        fit = _measure(report, cfg)
        logger.debug(
            "Fit attempt %s (scale=%.2f condense=%s): overflow=%.1fpt", attempt, scale, condense, fit.overflow
        )
        if fit.overflow <= 0:
            return cfg, fit, attempt
        last = (cfg, fit)
    assert last is not None
    logger.warning("Content still overflows by %.1f pt at the tightest layout", last[1].overflow)
    return last[0], last[1], len(FIT_STEPS)


def generate_pdf(
    report: InvestmentReport,
    output_path: str | Path | None = None,
    base_layout: L.LayoutConfig | None = None,
) -> PDFResult:
    """Render ``report`` to a single-page PDF and validate the result.

    Raises:
        PDFGenerationError: Rendering failed, or the output is not one page.
    """
    target = Path(output_path) if output_path else output_path_for(report.company_name)
    target.parent.mkdir(parents=True, exist_ok=True)

    cfg, fit, attempts = choose_layout(report, base_layout)
    warnings: list[str] = []
    if fit.overflow > 0:
        warnings.append(
            f"Content exceeded the page by {fit.overflow:.0f}pt at the tightest layout; "
            "the lowest-priority text was clipped."
        )

    try:
        canvas = Canvas(str(target), pagesize=(cfg.page_width, cfg.page_height))
        canvas.setTitle(f"{report.company_name} - {report.investor_network} Screening")
        canvas.setAuthor(report.investor_network)
        canvas.setSubject("One-page investment screening report")
        _render_page(canvas, report, cfg)
        canvas.showPage()
        canvas.save()
    except Exception as exc:
        logger.exception("PDF rendering failed")
        raise PDFGenerationError(
            "The report could not be rendered. See the application log for details."
        ) from exc

    validation = validate_pdf(target)
    warnings.extend(validation.problems)
    if validation.page_count != 1:
        raise PDFGenerationError(
            f"Rendering produced {validation.page_count} pages; a one-page report is required."
        )

    logger.info(
        "Wrote %s (scale attempt %s, condense %s, overflow %.1fpt)",
        target,
        attempts,
        cfg.condense,
        fit.overflow,
    )
    return PDFResult(
        path=target,
        page_count=validation.page_count,
        scale=round(cfg.font_body / L.DEFAULT_LAYOUT.font_body, 3),
        condense=cfg.condense,
        attempts=attempts,
        overflow=fit.overflow,
        warnings=warnings,
    )


# --------------------------------------------------------------------------
# Post-render validation
# --------------------------------------------------------------------------


@dataclass
class PageValidation:
    """Result of inspecting the produced PDF file."""

    page_count: int
    problems: list[str] = field(default_factory=list)
    missing_sections: list[str] = field(default_factory=list)
    out_of_bounds: int = 0

    @property
    def ok(self) -> bool:
        return self.page_count == 1 and not self.problems


def validate_pdf(
    path: str | Path, required_sections: Sequence[str] = REQUIRED_SECTIONS, tolerance: float = 1.0
) -> PageValidation:
    """Verify page count, in-bounds text, and section completeness."""
    import pymupdf

    problems: list[str] = []
    missing: list[str] = []
    out_of_bounds = 0

    try:
        with pymupdf.open(str(path)) as doc:
            page_count = doc.page_count
            if page_count != 1:
                problems.append(f"Expected 1 page, found {page_count}.")
            text = ""
            for page in doc:
                rect = page.rect
                text += page.get_text("text")
                for block in page.get_text("blocks"):
                    x0, y0, x1, y1 = block[:4]
                    if (
                        x0 < rect.x0 - tolerance
                        or y0 < rect.y0 - tolerance
                        or x1 > rect.x1 + tolerance
                        or y1 > rect.y1 + tolerance
                    ):
                        out_of_bounds += 1
            if out_of_bounds:
                problems.append(f"{out_of_bounds} text block(s) extend outside the page.")
            upper = text.upper()
            missing = [s for s in required_sections if s.upper() not in upper]
            if missing:
                problems.append("Missing section(s): " + ", ".join(missing))
    except Exception as exc:
        logger.exception("Could not validate rendered PDF")
        return PageValidation(page_count=0, problems=[f"PDF could not be re-opened: {exc}"])

    return PageValidation(
        page_count=page_count,
        problems=problems,
        missing_sections=missing,
        out_of_bounds=out_of_bounds,
    )
