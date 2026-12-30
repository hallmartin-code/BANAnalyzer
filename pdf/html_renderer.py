"""Jinja2 + (optional) WeasyPrint rendering path.

The ReportLab generator in :mod:`pdf.pdf_generator` is the default because it has
no system dependencies on Windows.  This module provides the HTML/CSS route the
spec prefers where WeasyPrint (and its GTK stack) is installed, and doubles as
the in-app HTML preview.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from analysis.scoring import SNAPSHOT_CATEGORIES
from config import TEMPLATE_DIR
from models.investment_report import InvestmentReport

logger = logging.getLogger(__name__)

TEMPLATE_NAME = "report_template.html"

_PAGE_STYLE: dict[str, Any] = {
    "margin": "0.30in",
    "micro_pt": 5.6,
    "small_pt": 6.6,
    "label_pt": 6.4,
    "body_pt": 7.8,
    "section_pt": 8.4,
    "metric_pt": 10.5,
    "header_pt": 21.0,
}


class WeasyPrintUnavailable(RuntimeError):
    """Raised when the HTML->PDF backend is requested but not installed."""


def _css_class(label: str) -> str:
    key = (label or "").upper()
    if "STRONG" in key or key in {"YES", "ADVANCE TO SCREENING"}:
        return "b-positive"
    if "MODERATE" in key or "CONDITION" in key or key == "UNCLEAR":
        return "b-watch"
    if "WEAK" in key or "PASS" in key or "DECLINE" in key or key == "NO" or "REVISIT" in key:
        return "b-concern"
    return "b-unknown"


def _score_color(score: float) -> str:
    if score <= 0:
        return "#8A9099"
    if score >= 7.0:
        return "#1E6B3C"
    if score >= 5.0:
        return "#B0771B"
    return "#9B2C2C"


def _severity_color(severity: str) -> str:
    return {"HIGH": "#9B2C2C", "MEDIUM": "#B0771B", "LOW": "#1E6B3C"}.get(severity, "#8A9099")


def build_context(report: InvestmentReport) -> dict[str, Any]:
    """Template context shared by the HTML preview and the WeasyPrint path."""
    scores = report.scores.as_dict()
    return {
        "r": report,
        "page": _PAGE_STYLE,
        "cls": _css_class,
        "color": _score_color,
        "severity_color": _severity_color,
        "snapshot": [(key, label, scores[key].score) for key, label in SNAPSHOT_CATEGORIES],
        "header_cells": [
            ("INDUSTRY", report.industry.display),
            ("STAGE", report.stage.display),
            ("RAISE", report.raise_amount.display),
            ("VALUATION", report.valuation.display),
            ("SECURITY", report.security_type.display),
            ("NETWORK", report.investor_network),
        ],
        "metrics": [
            ("Revenue", report.revenue.display),
            ("Revenue growth", report.growth.display),
            ("Customers", report.customers.display),
            ("TAM", report.tam.display),
            ("Gross margin", report.gross_margin.display),
            ("Capital raised", report.capital_raised.display),
            ("Current raise", report.raise_amount.display),
            ("Valuation", report.valuation.display),
            ("Runway (round)", report.runway.display),
        ],
    }


def render_html(report: InvestmentReport, template_dir: Path | None = None) -> str:
    """Render the report to a standalone HTML string."""
    env = Environment(
        loader=FileSystemLoader(str(template_dir or TEMPLATE_DIR)),
        autoescape=select_autoescape(["html"]),
    )
    return env.get_template(TEMPLATE_NAME).render(**build_context(report))


def weasyprint_available() -> bool:
    try:
        import weasyprint  # noqa: F401
    except Exception:  # pragma: no cover - depends on system libraries
        return False
    return True


def generate_pdf_html(report: InvestmentReport, output_path: str | Path) -> Path:
    """Render via HTML + CSS using WeasyPrint.

    Raises:
        WeasyPrintUnavailable: WeasyPrint (or its native stack) is missing.
    """
    try:
        from weasyprint import HTML
    except Exception as exc:  # pragma: no cover - optional dependency
        raise WeasyPrintUnavailable(
            "WeasyPrint is not installed. Use the default ReportLab renderer, or install "
            "WeasyPrint along with its GTK dependencies."
        ) from exc

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    HTML(string=render_html(report), base_url=str(TEMPLATE_DIR)).write_pdf(str(target))
    logger.info("Rendered %s via WeasyPrint", target)
    return target
