"""Sample investment record for demos and tests -- no API call required.

``sample_report()`` runs the real offline pipeline (synthetic deck -> extraction
-> rule-based analysis -> scoring), so the demo exercises the same code path a
user gets.  ``STATIC_SAMPLE_PAYLOAD`` is a frozen analysis payload in the exact
shape the LLM must return, used to test payload parsing without a provider.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from analysis.ban_analyzer import AnalysisOutcome, analyze_deck
from extractors import extract_deck
from models.investment_report import InvestmentReport
from samples.make_sample_decks import build_sample_pdf

#: Frozen LLM-shaped payload (fictional company; matches the synthetic deck).
STATIC_SAMPLE_PAYLOAD: dict[str, Any] = {
    "company_name": "Helio Grid Systems",
    "tagline": "Grid-edge battery orchestration for mid-size utilities",
    "industry": {
        "value": "Grid software / energy storage",
        "status": "ANALYTICAL_CONCLUSION",
        "source": "Slide 1",
        "evidence": "Grid-edge battery orchestration for mid-size utilities",
        "confidence": "MEDIUM",
    },
    "stage": {
        "value": "Seed",
        "status": "STATED_FACT",
        "source": "Slide 1",
        "evidence": "Seed round investor presentation - Confidential",
        "confidence": "HIGH",
    },
    "raise_amount": {
        "value": "$4.0M",
        "status": "STATED_FACT",
        "source": "Slide 10",
        "evidence": "Raising $4.0M seed round.",
        "confidence": "HIGH",
    },
    "valuation": {
        "value": "$16M pre-money",
        "status": "STATED_FACT",
        "source": "Slide 10",
        "evidence": "Pre-money valuation of $16M.",
        "confidence": "HIGH",
    },
    "security_type": {
        "value": "Series Seed preferred stock",
        "status": "STATED_FACT",
        "source": "Slide 10",
        "evidence": "Instrument: priced equity round, Series Seed preferred stock.",
        "confidence": "HIGH",
    },
    "revenue": {
        "value": "$1.4M ARR",
        "status": "STATED_FACT",
        "source": "Slide 4",
        "evidence": "$1.4M ARR as of Q2 2025, growing 140% year-over-year.",
        "confidence": "HIGH",
    },
    "growth": {
        "value": "140% year-over-year",
        "status": "STATED_FACT",
        "source": "Slide 4",
        "evidence": "$1.4M ARR as of Q2 2025, growing 140% year-over-year.",
        "confidence": "HIGH",
    },
    "customers": {
        "value": "9 paying customers",
        "status": "STATED_FACT",
        "source": "Slide 4",
        "evidence": "9 paying customers across 4 states.",
        "confidence": "HIGH",
    },
    "pipeline": {
        "value": "$6.2M qualified pipeline",
        "status": "UNVERIFIED_CLAIM",
        "source": "Slide 4",
        "evidence": "Qualified pipeline of $6.2M.",
        "confidence": "MEDIUM",
    },
    "tam": {
        "value": "$18B",
        "status": "UNVERIFIED_CLAIM",
        "source": "Slide 5",
        "evidence": "TAM of $18B across North American distribution utilities.",
        "confidence": "MEDIUM",
    },
    "gross_margin": {
        "value": "78%",
        "status": "STATED_FACT",
        "source": "Slide 6",
        "evidence": "Gross margin of 78% at current scale.",
        "confidence": "HIGH",
    },
    "intellectual_property": {
        "value": "2 issued US patents; 1 pending",
        "status": "STATED_FACT",
        "source": "Slide 8",
        "evidence": "2 issued US patents covering feeder-level state estimation.",
        "confidence": "HIGH",
    },
    "runway": {
        "value": "22 months",
        "status": "STATED_FACT",
        "source": "Slide 10",
        "evidence": "Projected 22 months runway from close.",
        "confidence": "HIGH",
    },
    "scores": {
        "team": {"score": 7.0, "rationale": "Named CEO and CTO with domain depth (Slide 9)."},
        "problem_solution": {"score": 8.0, "rationale": "Quantified curtailment problem (Slide 2)."},
        "market": {"score": 7.0, "rationale": "TAM and SAM given; methodology not shown."},
        "traction": {"score": 8.0, "rationale": "$1.4M ARR across 9 paying customers."},
        "business_model": {"score": 7.5, "rationale": "Per-megawatt SaaS at 78% margin."},
        "scalability": {"score": 8.0, "rationale": "Software-only deployment on existing hardware."},
        "differentiation": {"score": 6.5, "rationale": "Feeder-level modeling claimed vs SCADA."},
        "defensibility": {"score": 7.0, "rationale": "Two issued patents plus proprietary telemetry."},
        "go_to_market": {"score": 6.0, "rationale": "Nine-month utility sales cycle disclosed."},
        "financial_credibility": {"score": 7.0, "rationale": "Use of proceeds and runway stated."},
        "financing_terms": {"score": 7.0, "rationale": "Priced round with $1.6M committed."},
        "exit_potential": {"score": 6.5, "rationale": "One comparable OEM acquisition cited."},
        "mission_ethics": {"score": 6.0, "rationale": "No conflict evident; alignment not addressed."},
        "pitch_deck_quality": {"score": 7.5, "rationale": "Standard sections covered in 11 slides."},
    },
    "ban_criteria": [
        {
            "criterion": "Proven entrepreneurial team",
            "rating": "MODERATE FIT",
            "explanation": "CEO and CTO have grid domain depth; VP of Sales is unfilled (Slide 9).",
        },
        {
            "criterion": "Defensible and differentiated opportunity",
            "rating": "STRONG FIT",
            "explanation": "Two issued US patents on feeder-level state estimation (Slide 8).",
        },
        {
            "criterion": "Paying customers or meaningful traction",
            "rating": "STRONG FIT",
            "explanation": "$1.4M ARR across 9 paying customers, growing 140% (Slide 4).",
        },
        {
            "criterion": "Fundable and scalable business",
            "rating": "MODERATE FIT",
            "explanation": "78% gross margin SaaS, slowed by a nine-month sales cycle (Slide 6).",
        },
        {
            "criterion": "Credible exit strategy",
            "rating": "WEAK FIT",
            "explanation": "One comparable OEM acquisition; no named acquirers (Slide 11).",
        },
        {
            "criterion": "Mission and ethics compatibility",
            "rating": "MODERATE FIT",
            "explanation": "No conflict evident; the deck does not address alignment.",
        },
    ],
    "strengths": [
        "$1.4M ARR growing 140% year-over-year across 9 paying customers (Slide 4).",
        "78% gross margin on a software-only deployment (Slide 6).",
        "Two issued US patents on feeder-level state estimation (Slide 8).",
        "$1.6M of the $4.0M round is already committed (Slide 10).",
        "118% net revenue retention indicates expansion inside accounts (Slide 4).",
    ],
    "concerns": [
        "VP of Sales is unfilled while the plan depends on utility channel expansion (Slide 9).",
        "$6.2M pipeline is not split between contracted and non-binding (Slide 4).",
        "TAM of $18B carries no stated methodology (Slide 5).",
        "Nine-month sales cycle lengthens the path from pipeline to revenue (Slide 6).",
        "No named strategic acquirers beyond a generic OEM category (Slide 11).",
    ],
    "deal_killers": [],
    "investor_questions": [
        "What portion of the $6.2M pipeline is contracted versus non-binding?",
        "How concentrated is the $1.4M ARR across the 9 customers?",
        "Which milestone does the $4.0M fund, and what does 22 months of runway assume?",
        "Are the two issued patents owned outright or licensed from the national laboratory?",
        "What conversion rate have the two paid pilots shown into full deployments?",
    ],
    "risks": [
        {
            "risk": "Customer concentration risk across nine accounts",
            "severity": "HIGH",
            "probability": "MEDIUM",
            "evidence": "9 paying customers stated without revenue concentration (Slide 4).",
            "mitigation": "Not stated",
        },
        {
            "risk": "Sales cycle risk: nine-month utility procurement",
            "severity": "MEDIUM",
            "probability": "HIGH",
            "evidence": "Average sales cycle of 9 months through utility procurement (Slide 6).",
            "mitigation": "Not stated",
        },
        {
            "risk": "Team execution risk: VP of Sales unfilled",
            "severity": "MEDIUM",
            "probability": "MEDIUM",
            "evidence": "We are recruiting a VP of Sales (Slide 9).",
            "mitigation": "Not stated",
        },
        {
            "risk": "Pipeline conversion risk: LOIs and pilots are not contracts",
            "severity": "MEDIUM",
            "probability": "MEDIUM",
            "evidence": "3 LOIs and 2 paid pilots reported (Slide 4).",
            "mitigation": "Not stated",
        },
        {
            "risk": "Follow-on financing risk after 22 months",
            "severity": "MEDIUM",
            "probability": "MEDIUM",
            "evidence": "No statement that this round reaches profitability (Slide 10).",
            "mitigation": "Not stated",
        },
    ],
    "next_milestone": "Deployment across 2026 LOI accounts funded by the seed round (Slide 10).",
    "round_sufficiency": "UNCLEAR",
    "round_sufficiency_rationale": (
        "22 months of runway is stated but is not reconciled against a named milestone."
    ),
    "investment_thesis": (
        "Helio Grid Systems sells grid-edge battery orchestration software to mid-size utilities "
        "and evidences $1.4M ARR across nine paying customers at 78% gross margin. Two issued "
        "patents support defensibility. The $4.0M seed at $16M pre-money is partly committed. "
        "Conviction depends on pipeline quality, revenue concentration, and whether 22 months of "
        "runway reaches a milestone that re-rates the company."
    ),
}


def sample_report() -> InvestmentReport:
    """Build a complete report offline from the synthetic deck."""
    return sample_outcome().report


def sample_outcome() -> AnalysisOutcome:
    """Full analysis outcome (report + deck + validation) with no API call."""
    with tempfile.TemporaryDirectory(prefix="ban_sample_") as tmp:
        deck_path = build_sample_pdf(Path(tmp) / "sample_deck.pdf")
        deck = extract_deck(deck_path, use_vision=False)
        return analyze_deck(deck)


if __name__ == "__main__":  # pragma: no cover - manual helper
    report = sample_report()
    print(f"{report.company_name}: {report.overall_score}/100 -> {report.ban_fit.value}")
