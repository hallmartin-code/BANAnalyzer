"""Pydantic data model for the one-page BAN investment screening report.

Two ideas drive this module:

1. **Nothing is a bare string.**  Every decision-relevant fact is an
   :class:`EvidenceField` carrying a value, an epistemic ``status``, the slide it
   came from, the supporting quote, and a confidence level.
2. **Missing means missing.**  A field with no support renders as
   ``"Not stated"`` -- never as an industry average or a plausible guess.
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from config import NOT_STATED

# --------------------------------------------------------------------------
# Enumerations
# --------------------------------------------------------------------------


class EvidenceStatus(str, Enum):
    """Epistemic classification required by the anti-hallucination policy."""

    STATED_FACT = "STATED_FACT"
    ANALYTICAL_CONCLUSION = "ANALYTICAL_CONCLUSION"
    UNVERIFIED_CLAIM = "UNVERIFIED_CLAIM"
    NOT_STATED = "NOT_STATED"


class Confidence(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class FitRating(str, Enum):
    STRONG = "STRONG FIT"
    MODERATE = "MODERATE FIT"
    WEAK = "WEAK FIT"
    INSUFFICIENT = "INSUFFICIENT INFORMATION"


class BanFit(str, Enum):
    """Fit band. Shown as context for the score, never as a second verdict."""

    STRONG = "STRONG FIT"
    MODERATE = "MODERATE FIT"
    WEAK = "WEAK FIT"
    LIKELY_PASS = "LIKELY PASS"


class Recommendation(str, Enum):
    """The single screening verdict shown on the report.

    ``PASS`` is investor shorthand for *decline*; the label says so explicitly so
    it cannot be read as "passed the screen".
    """

    ADVANCE = "ADVANCE TO SCREENING"
    ADVANCE_CONDITIONS = "ADVANCE WITH CONDITIONS"
    REVISIT = "REVISIT AFTER MILESTONES"
    PASS = "DECLINE (PASS)"

    @property
    def meaning(self) -> str:
        """One-line plain-English reading of the verdict."""
        return _RECOMMENDATION_MEANING[self]


_RECOMMENDATION_MEANING: dict[Recommendation, str] = {
    Recommendation.ADVANCE: "Advance the company to full BAN screening.",
    Recommendation.ADVANCE_CONDITIONS: (
        "Advance to screening once the listed questions are answered."
    ),
    Recommendation.REVISIT: "Do not advance now; revisit after the next milestone.",
    Recommendation.PASS: "Decline: do not advance this company to screening.",
}


#: Score bands, highest first: (lowest score in the band, band). Scoring uses these.
SCORE_BANDS: tuple[tuple[float, BanFit], ...] = (
    (72.0, BanFit.STRONG),
    (58.0, BanFit.MODERATE),
    (42.0, BanFit.WEAK),
    (0.0, BanFit.LIKELY_PASS),
)

#: The verdict each score band gives on its own, before critical findings.
BAND_VERDICT: dict[BanFit, Recommendation] = {
    BanFit.STRONG: Recommendation.ADVANCE,
    BanFit.MODERATE: Recommendation.ADVANCE_CONDITIONS,
    BanFit.WEAK: Recommendation.REVISIT,
    BanFit.LIKELY_PASS: Recommendation.PASS,
}


def band_range(fit: BanFit) -> str:
    """Score range of a band, e.g. '58-71'."""
    for i, (low, band) in enumerate(SCORE_BANDS):
        if band is fit:
            high = 100 if i == 0 else int(SCORE_BANDS[i - 1][0]) - 1
            return f"{int(low)}\u2013{high}"
    return ""


class Severity(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class Probability(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNKNOWN = "UNKNOWN"


class RoundSufficiency(str, Enum):
    YES = "YES"
    NO = "NO"
    UNCLEAR = "UNCLEAR"


# --------------------------------------------------------------------------
# Building blocks
# --------------------------------------------------------------------------


class EvidenceField(BaseModel):
    """A single extracted fact plus the provenance that justifies it."""

    value: str | None = None
    status: EvidenceStatus = EvidenceStatus.NOT_STATED
    source: str | None = None  # e.g. "Slide 14"
    evidence: str | None = None  # verbatim supporting text
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence_label: Confidence | None = None
    method: str | None = None  # extraction method (pdf_text, vision, llm, ...)

    @field_validator("value", "source", "evidence", mode="before")
    @classmethod
    def _blank_to_none(cls, v: Any) -> Any:
        if isinstance(v, str):
            v = v.strip()
            if not v or v.lower() in {"not stated", "n/a", "none", "unknown", "-"}:
                return None
        return v

    @field_validator("status", mode="before")
    @classmethod
    def _coerce_status(cls, v: Any) -> Any:
        if isinstance(v, str):
            candidate = v.strip().upper().replace(" ", "_")
            if candidate in EvidenceStatus.__members__:
                return EvidenceStatus[candidate]
            return EvidenceStatus.NOT_STATED
        return v

    @field_validator("confidence", mode="before")
    @classmethod
    def _coerce_confidence(cls, v: Any) -> Any:
        """Accept ``HIGH``/``MEDIUM``/``LOW`` as well as a 0-1 float."""
        if isinstance(v, str):
            mapping = {"HIGH": 0.92, "MEDIUM": 0.7, "LOW": 0.4}
            return mapping.get(v.strip().upper())
        if isinstance(v, (int, float)):
            return max(0.0, min(1.0, float(v)))
        return v

    @model_validator(mode="after")
    def _harmonise(self) -> "EvidenceField":
        # A field without a value is, by definition, not stated.
        if self.value is None:
            object.__setattr__(self, "status", EvidenceStatus.NOT_STATED)
            object.__setattr__(self, "confidence", None)
            object.__setattr__(self, "confidence_label", None)
        elif self.confidence_label is None:
            object.__setattr__(self, "confidence_label", _label_for(self.confidence))
        return self

    # -- presentation helpers ------------------------------------------------
    @property
    def is_known(self) -> bool:
        return self.value is not None and self.status is not EvidenceStatus.NOT_STATED

    @property
    def display(self) -> str:
        """What the PDF shows: the value, or the literal string ``Not stated``."""
        return self.value if self.is_known else NOT_STATED

    @property
    def citation(self) -> str:
        """Value plus slide reference, used by the source inspector."""
        if not self.is_known:
            return NOT_STATED
        return f"{self.value} ({self.source})" if self.source else str(self.value)

    @classmethod
    def not_stated(cls) -> "EvidenceField":
        return cls(value=None, status=EvidenceStatus.NOT_STATED)

    @classmethod
    def stated(
        cls,
        value: str,
        source: str | None = None,
        evidence: str | None = None,
        confidence: float | str | None = 0.9,
        method: str | None = None,
    ) -> "EvidenceField":
        return cls(
            value=value,
            status=EvidenceStatus.STATED_FACT,
            source=source,
            evidence=evidence,
            confidence=confidence,  # type: ignore[arg-type]
            method=method,
        )


def _label_for(confidence: float | None) -> Confidence | None:
    if confidence is None:
        return None
    if confidence >= 0.85:
        return Confidence.HIGH
    if confidence >= 0.6:
        return Confidence.MEDIUM
    return Confidence.LOW


class Score(BaseModel):
    """A 0-10 category score with a one-line justification."""

    score: float = Field(default=0.0, ge=0.0, le=10.0)
    rationale: str = ""
    status: EvidenceStatus = EvidenceStatus.ANALYTICAL_CONCLUSION

    @field_validator("score", mode="before")
    @classmethod
    def _clamp(cls, v: Any) -> Any:
        try:
            return max(0.0, min(10.0, float(v)))
        except (TypeError, ValueError):
            return 0.0

    @field_validator("rationale", mode="before")
    @classmethod
    def _clean_rationale(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else ""


class CriterionFit(BaseModel):
    """Assessment against one of the six core BAN investment criteria."""

    criterion: str
    rating: FitRating = FitRating.INSUFFICIENT
    explanation: str = ""

    @field_validator("rating", mode="before")
    @classmethod
    def _coerce(cls, v: Any) -> Any:
        if isinstance(v, str):
            key = v.strip().upper()
            for member in FitRating:
                if member.value == key:
                    return member
            if "STRONG" in key:
                return FitRating.STRONG
            if "MODERATE" in key:
                return FitRating.MODERATE
            if "WEAK" in key:
                return FitRating.WEAK
            return FitRating.INSUFFICIENT
        return v


class Risk(BaseModel):
    """One of the five risks most likely to cause capital loss."""

    risk: str
    severity: Severity = Severity.MEDIUM
    probability: Probability = Probability.UNKNOWN
    evidence: str = NOT_STATED
    mitigation: str = NOT_STATED

    @field_validator("severity", mode="before")
    @classmethod
    def _sev(cls, v: Any) -> Any:
        if isinstance(v, str):
            key = v.strip().upper()
            return Severity[key] if key in Severity.__members__ else Severity.MEDIUM
        return v

    @field_validator("probability", mode="before")
    @classmethod
    def _prob(cls, v: Any) -> Any:
        if isinstance(v, str):
            key = v.strip().upper()
            if key in Probability.__members__:
                return Probability[key]
            return Probability.UNKNOWN
        return v

    @field_validator("evidence", "mitigation", mode="before")
    @classmethod
    def _default_missing(cls, v: Any) -> Any:
        if not isinstance(v, str) or not v.strip():
            return NOT_STATED
        return v.strip()


class MaturityAssessment(BaseModel):
    """Section 9 -- company maturity and organisational readiness."""

    model_config = ConfigDict(validate_assignment=True)

    company_stage: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    product_status: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    proof_of_concept: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    commercial_readiness: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    paying_customer_status: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    revenue_traction: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    customer_validation: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    founder_commitment: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    organizational_maturity: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    team_completeness: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    founder_dependency: EvidenceField = Field(default_factory=EvidenceField.not_stated)


def _blank_score() -> Score:
    return Score(score=0.0, rationale=NOT_STATED)


class ScoreCard(BaseModel):
    """The fourteen BAN scorecard categories."""

    team: Score = Field(default_factory=_blank_score)
    problem_solution: Score = Field(default_factory=_blank_score)
    market: Score = Field(default_factory=_blank_score)
    traction: Score = Field(default_factory=_blank_score)
    business_model: Score = Field(default_factory=_blank_score)
    scalability: Score = Field(default_factory=_blank_score)
    differentiation: Score = Field(default_factory=_blank_score)
    defensibility: Score = Field(default_factory=_blank_score)
    go_to_market: Score = Field(default_factory=_blank_score)
    financial_credibility: Score = Field(default_factory=_blank_score)
    financing_terms: Score = Field(default_factory=_blank_score)
    exit_potential: Score = Field(default_factory=_blank_score)
    mission_ethics: Score = Field(default_factory=_blank_score)
    pitch_deck_quality: Score = Field(default_factory=_blank_score)

    def as_dict(self) -> dict[str, Score]:
        return {name: getattr(self, name) for name in type(self).model_fields}


# --------------------------------------------------------------------------
# The report
# --------------------------------------------------------------------------


class InvestmentReport(BaseModel):
    """Everything the one-page PDF needs, and everything the UI inspects."""

    # Assignments are validated too: the analysis layer writes fields directly,
    # and enum/plain-string coercion must apply there as well as at construction.
    model_config = ConfigDict(validate_assignment=True)

    # -- identity ------------------------------------------------------------
    company_name: str = "Unnamed Company"
    tagline: str | None = None
    investor_network: str = "Baylor Angel Network"
    industry: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    stage: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    headquarters: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    founded: EvidenceField = Field(default_factory=EvidenceField.not_stated)

    # -- financing -----------------------------------------------------------
    raise_amount: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    valuation: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    security_type: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    amount_committed: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    capital_raised: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    use_of_proceeds: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    #: Runway the round provides (post-round).
    runway: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    #: Runway the company has today, before the round closes.
    current_runway: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    #: Monthly cash burn as the deck states it (used to check the runway in code).
    monthly_burn: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    #: What the deck says about a lead investor, verbatim (e.g. 'being finalized').
    lead_investor: EvidenceField = Field(default_factory=EvidenceField.not_stated)

    # -- traction (kept deliberately separate, never merged) ------------------
    revenue: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    growth: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    customers: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    contracted_revenue: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    pipeline: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    pilots: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    letters_of_intent: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    partnerships: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    retention: EvidenceField = Field(default_factory=EvidenceField.not_stated)

    # -- market / model ------------------------------------------------------
    tam: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    sam: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    som: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    revenue_model: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    gross_margin: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    cac: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    ltv: EvidenceField = Field(default_factory=EvidenceField.not_stated)

    # -- moat / team / exit --------------------------------------------------
    competitors: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    differentiation: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    intellectual_property: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    team_summary: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    leadership_gaps: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    exit_strategy: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    named_acquirers: EvidenceField = Field(default_factory=EvidenceField.not_stated)
    comparable_transactions: EvidenceField = Field(default_factory=EvidenceField.not_stated)

    # -- analysis ------------------------------------------------------------
    scores: ScoreCard = Field(default_factory=ScoreCard)
    ban_criteria: list[CriterionFit] = Field(default_factory=list)
    maturity: MaturityAssessment = Field(default_factory=MaturityAssessment)

    overall_score: float = Field(default=0.0, ge=0.0, le=100.0)
    investor_readiness: float = Field(default=0.0, ge=0.0, le=10.0)

    strengths: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)
    deal_killers: list[str] = Field(default_factory=list)
    investor_questions: list[str] = Field(default_factory=list)
    risks: list[Risk] = Field(default_factory=list)

    next_milestone: str = NOT_STATED
    round_sufficiency: RoundSufficiency = RoundSufficiency.UNCLEAR
    round_sufficiency_rationale: str = NOT_STATED

    #: Fit band implied by the numeric score alone, before critical findings.
    score_band: BanFit = BanFit.WEAK
    #: Fit after critical findings (drives the recommendation).
    ban_fit: BanFit = BanFit.WEAK
    recommendation: Recommendation = Recommendation.REVISIT
    investment_thesis: str = NOT_STATED

    # -- provenance ----------------------------------------------------------
    source_filename: str | None = None
    slide_count: int = 0
    analysis_provider: str = "heuristic"
    #: Model that produced the analysis (e.g. ``claude-opus-5-5``); None for rules only.
    analysis_model: str | None = None
    #: Analytical sections the model did not supply and the rules filled in.
    rule_filled_sections: list[str] = Field(default_factory=list)
    score_overridden: bool = False
    override_reasons: list[str] = Field(default_factory=list)
    extraction_warnings: list[str] = Field(default_factory=list)
    generated_at: str | None = None

    # -- coercion ------------------------------------------------------------
    @field_validator("ban_fit", "score_band", mode="before")
    @classmethod
    def _fit(cls, v: Any) -> Any:
        if isinstance(v, str):
            key = v.strip().upper()
            for m in BanFit:
                if m.value == key:
                    return m
            if "STRONG" in key:
                return BanFit.STRONG
            if "MODERATE" in key:
                return BanFit.MODERATE
            if "PASS" in key:
                return BanFit.LIKELY_PASS
            return BanFit.WEAK
        return v

    @field_validator("recommendation", mode="before")
    @classmethod
    def _rec(cls, v: Any) -> Any:
        if isinstance(v, str):
            key = v.strip().upper()
            for m in Recommendation:
                if m.value == key:
                    return m
            if "CONDITION" in key:
                return Recommendation.ADVANCE_CONDITIONS
            if "ADVANCE" in key:
                return Recommendation.ADVANCE
            if key == "PASS" or "DECLINE" in key:
                return Recommendation.PASS
            return Recommendation.REVISIT
        return v

    @field_validator("round_sufficiency", mode="before")
    @classmethod
    def _suff(cls, v: Any) -> Any:
        if isinstance(v, str):
            key = v.strip().upper()
            if key in RoundSufficiency.__members__:
                return RoundSufficiency[key]
            return RoundSufficiency.UNCLEAR
        return v

    @field_validator("company_name", mode="before")
    @classmethod
    def _name(cls, v: Any) -> Any:
        if not isinstance(v, str) or not v.strip():
            return "Unnamed Company"
        return v.strip()

    # -- helpers -------------------------------------------------------------
    def evidence_fields(self) -> dict[str, EvidenceField]:
        """Every :class:`EvidenceField` on the report, keyed by field name."""
        out: dict[str, EvidenceField] = {}
        for name in type(self).model_fields:
            value = getattr(self, name)
            if isinstance(value, EvidenceField):
                out[name] = value
        for name in type(self.maturity).model_fields:
            out[f"maturity.{name}"] = getattr(self.maturity, name)
        return out

    @property
    def analysis_engine_label(self) -> str:
        """Human-readable engine line, e.g. ``Claude (claude-opus-5-5)``."""
        names = {"anthropic": "Claude", "openai": "OpenAI", "heuristic": "Rule-based"}
        name = names.get(self.analysis_provider, self.analysis_provider)
        label = f"{name} ({self.analysis_model})" if self.analysis_model else name
        if self.rule_filled_sections:
            label += " + rule-based for " + ", ".join(self.rule_filled_sections)
        return label

    @property
    def verdict_lowered(self) -> bool:
        """True when critical findings actually moved the verdict below the score band."""
        return self.score_overridden and self.ban_fit != self.score_band

    @property
    def override_heading(self) -> str:
        """Lead-in for the list of critical findings."""
        if self.verdict_lowered:
            return f"Verdict lowered below the {self.score_band.value} score band by"
        return "Critical findings"

    @property
    def band_verdict(self) -> Recommendation:
        """The verdict the score band alone would give, before critical findings."""
        return BAND_VERDICT[self.score_band]

    @property
    def band_sentence(self) -> str:
        """'Score 59/100 is in the MODERATE FIT band (58-71), which alone gives ...'."""
        return (
            f"Score {self.overall_score:.0f}/100 is in the {self.score_band.value} band "
            f"({band_range(self.score_band)}), which on its own gives "
            f"{self.band_verdict.value}."
        )

    @property
    def verdict_explanation(self) -> str:
        """Why the verdict is what it is, relative to the score band."""
        text = self.band_sentence
        if self.recommendation is not self.band_verdict:
            text += f" Without the findings below, the verdict would be {self.band_verdict.value}."
        if self.score_overridden and self.override_reasons:
            text += (
                f" {self.override_heading}: "
                + "; ".join(r.rstrip(".") for r in self.override_reasons)
                + "."
            )
        return text

    def known_fields(self) -> dict[str, EvidenceField]:
        return {k: v for k, v in self.evidence_fields().items() if v.is_known}

    @property
    def coverage(self) -> float:
        """Share of evidence fields that were actually supported by the deck."""
        fields = self.evidence_fields()
        return (len(self.known_fields()) / len(fields)) if fields else 0.0
