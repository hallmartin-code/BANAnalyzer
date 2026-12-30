"""Weighted BAN scoring, verdict logic, and critical-risk overrides.

The numeric score is a *summary*, not the decision.  Section 11 of the spec is
explicit that certain structural findings (unclear IP ownership, no evidence of
customer demand, insufficient runway, misleading traction) must be able to pull
the verdict down regardless of how the arithmetic lands.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Final

from models.investment_report import (
    BAND_VERDICT,
    SCORE_BANDS,
    BanFit,
    InvestmentReport,
    Recommendation,
    Risk,
    Score,
    ScoreCard,
    Severity,
)
from utils.validation import weights_sum_to_one

logger = logging.getLogger(__name__)

#: Category weights for the overall investor readiness score.  Must sum to 1.0.
WEIGHTS: Final[dict[str, float]] = {
    "team": 0.12,
    "problem_solution": 0.06,
    "market": 0.08,
    "traction": 0.12,
    "business_model": 0.07,
    "scalability": 0.10,
    "differentiation": 0.06,
    "defensibility": 0.10,
    "go_to_market": 0.07,
    "financial_credibility": 0.05,
    "financing_terms": 0.04,
    "exit_potential": 0.08,
    "mission_ethics": 0.03,
    "pitch_deck_quality": 0.02,
}

#: Categories shown in the PDF's investment snapshot grid.
SNAPSHOT_CATEGORIES: Final[tuple[tuple[str, str], ...]] = (
    ("team", "TEAM"),
    ("traction", "TRACTION"),
    ("market", "MARKET"),
    ("scalability", "SCALABILITY"),
    ("defensibility", "DEFENSIBILITY"),
    ("go_to_market", "GTM"),
    ("financial_credibility", "FINANCIALS"),
    ("exit_potential", "EXIT"),
)

BAN_CRITERIA: Final[tuple[str, ...]] = (
    "Proven entrepreneurial team",
    "Defensible and differentiated opportunity",
    "Paying customers or meaningful traction",
    "Fundable and scalable business",
    "Credible exit strategy",
    "Mission and ethics compatibility",
)

# Verdict thresholds on the 0-100 weighted score.
# Band thresholds live with the model so the report can explain them.
STRONG_THRESHOLD: Final[float] = SCORE_BANDS[0][0]
MODERATE_THRESHOLD: Final[float] = SCORE_BANDS[1][0]
WEAK_THRESHOLD: Final[float] = SCORE_BANDS[2][0]


class WeightConfigurationError(ValueError):
    """Raised when the configured weights do not form a valid distribution."""


def validate_weights(weights: dict[str, float] | None = None) -> dict[str, float]:
    """Validate that weights are positive, complete, and sum to 1.0."""
    weights = weights or WEIGHTS
    missing = set(ScoreCard.model_fields) - set(weights)
    unknown = set(weights) - set(ScoreCard.model_fields)
    if missing:
        raise WeightConfigurationError(f"Missing weights for: {sorted(missing)}")
    if unknown:
        raise WeightConfigurationError(f"Unknown scoring categories: {sorted(unknown)}")
    if any(w < 0 for w in weights.values()):
        raise WeightConfigurationError("Weights must be non-negative.")
    if not weights_sum_to_one(weights):
        raise WeightConfigurationError(
            f"Weights must sum to 1.0 (got {sum(weights.values()):.6f})."
        )
    return weights


# Fail fast at import time: a broken weight table would silently distort scores.
validate_weights(WEIGHTS)


def weighted_score(scores: ScoreCard, weights: dict[str, float] | None = None) -> float:
    """Weighted 0-100 investor readiness score."""
    weights = validate_weights(weights)
    total = sum(getattr(scores, key).score * weight for key, weight in weights.items())
    return round(max(0.0, min(100.0, total * 10.0)), 1)


def readiness_out_of_ten(overall_score: float) -> float:
    return round(max(0.0, min(10.0, overall_score / 10.0)), 1)


@dataclass(frozen=True)
class Verdict:
    """Outcome of the verdict engine."""

    ban_fit: BanFit
    recommendation: Recommendation
    overridden: bool
    reasons: tuple[str, ...]


def _fit_from_score(score: float) -> BanFit:
    if score >= STRONG_THRESHOLD:
        return BanFit.STRONG
    if score >= MODERATE_THRESHOLD:
        return BanFit.MODERATE
    if score >= WEAK_THRESHOLD:
        return BanFit.WEAK
    return BanFit.LIKELY_PASS


def _recommendation_from_fit(fit: BanFit) -> Recommendation:
    return BAND_VERDICT[fit]


def _demote(fit: BanFit, steps: int = 1) -> BanFit:
    ladder = [BanFit.STRONG, BanFit.MODERATE, BanFit.WEAK, BanFit.LIKELY_PASS]
    index = min(len(ladder) - 1, ladder.index(fit) + steps)
    return ladder[index]


def critical_overrides(report: InvestmentReport) -> list[str]:
    """Collect structural findings that must cap the verdict.

    Each returned string is a human-readable reason shown on the report.
    """
    reasons: list[str] = []

    for killer in report.deal_killers:
        if killer and "no immediate deal killer" not in killer.lower():
            reasons.append(f"Deal killer identified: {killer}")

    for risk in report.risks:
        if risk.severity is Severity.HIGH and _is_structural(risk):
            reasons.append(f"High-severity structural risk: {risk.risk}")

    scores = report.scores
    if scores.traction.score <= 2.0 and not report.customers.is_known and not report.revenue.is_known:
        reasons.append("No evidence of paying customers or revenue in the deck.")
    # Missing patents alone is common (and often fine) for software and services
    # businesses. It caps the verdict only when the deck also offers no
    # differentiation or competitive positioning at all.
    if (
        scores.defensibility.score <= 2.0
        and not report.intellectual_property.is_known
        and not report.differentiation.is_known
        and not report.competitors.is_known
    ):
        reasons.append(
            "No defensibility disclosed: no IP, differentiation, or competitive "
            "positioning in the deck."
        )
    if scores.team.score <= 2.0:
        reasons.append("Team evidence is insufficient to underwrite execution risk.")
    if report.round_sufficiency.value == "NO":
        reasons.append("Round as described does not fund the next value-creation milestone.")

    # De-duplicate while preserving order.
    seen: set[str] = set()
    unique: list[str] = []
    for reason in reasons:
        if reason not in seen:
            seen.add(reason)
            unique.append(reason)
    return unique


_STRUCTURAL_KEYWORDS: Final[tuple[str, ...]] = (
    "ip ownership",
    "own the ip",
    "intellectual property ownership",
    "cap table",
    "capitalization",
    "insolven",
    "runway",
    "founder dependency",
    "key person",
    "regulatory barrier",
    "not approved",
    "misleading",
    "overstat",
    "valuation",
    "litigation",
)


def _is_structural(risk: Risk) -> bool:
    text = f"{risk.risk} {risk.evidence}".lower()
    return any(keyword in text for keyword in _STRUCTURAL_KEYWORDS)


def decide_verdict(report: InvestmentReport, overall_score: float) -> Verdict:
    """Combine the numeric score with critical-risk overrides."""
    base_fit = _fit_from_score(overall_score)
    reasons = critical_overrides(report)

    if not reasons:
        return Verdict(base_fit, _recommendation_from_fit(base_fit), False, ())

    # Any structural finding demotes one step; two or more caps at WEAK FIT.
    fit = _demote(base_fit, steps=1)
    if len(reasons) >= 2 and fit is BanFit.STRONG:
        fit = BanFit.WEAK
    if len(reasons) >= 3:
        fit = _demote(fit, steps=1)

    recommendation = _recommendation_from_fit(fit)
    hard_killers = [r for r in reasons if r.startswith("Deal killer identified")]
    if hard_killers and recommendation is Recommendation.ADVANCE:
        recommendation = Recommendation.ADVANCE_CONDITIONS

    logger.info("Verdict overridden by %s structural finding(s)", len(reasons))
    return Verdict(fit, recommendation, True, tuple(reasons))


def apply_scoring(report: InvestmentReport, weights: dict[str, float] | None = None) -> InvestmentReport:
    """Recompute the overall score, readiness, and verdict on ``report``.

    This always runs -- including for LLM-produced analyses -- so the published
    numbers are computed by our engine rather than asserted by the model.
    """
    # The band is decided on the whole number the reader sees: 71.5 is shown as
    # "72/100", so it must fall in the 72-100 band, not 58-71.
    overall = float(int(weighted_score(report.scores, weights) + 0.5))
    report.overall_score = overall
    report.investor_readiness = readiness_out_of_ten(overall)

    verdict = decide_verdict(report, overall)
    report.score_band = _fit_from_score(overall)
    report.ban_fit = verdict.ban_fit
    report.recommendation = verdict.recommendation
    report.score_overridden = verdict.overridden
    report.override_reasons = list(verdict.reasons)
    return report


def score_or_zero(value: float | None, rationale: str) -> Score:
    """Build a :class:`Score`, treating ``None`` as 'no evidence' (0.0)."""
    return Score(score=0.0 if value is None else value, rationale=rationale)
