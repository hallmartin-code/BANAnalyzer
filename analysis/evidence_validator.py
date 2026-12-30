"""Post-hoc verification of every fact the analysis claims.

The LLM is treated as an untrusted witness.  Each :class:`EvidenceField` is
checked back against the deck:

* does the cited slide exist?
* does the quoted evidence actually appear on that slide (or anywhere)?
* do the digits in the value appear in the deck at all?

Fields that fail are demoted -- to a lower confidence, to
``ANALYTICAL_CONCLUSION``, or all the way to ``Not stated`` -- and every
adjustment is recorded so the UI can show what was corrected.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field as dc_field

from models.deck import DeckDocument
from models.investment_report import (
    EvidenceField,
    EvidenceStatus,
    InvestmentReport,
    MaturityAssessment,
)

logger = logging.getLogger(__name__)

_SLIDE_RE = re.compile(r"slide\s*(\d+)", re.I)
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_DIGITS = re.compile(r"\d[\d,.]*")

#: Fields whose numeric content must be traceable to the deck.
NUMERIC_CRITICAL_FIELDS: frozenset[str] = frozenset(
    {
        "revenue",
        "growth",
        "customers",
        "contracted_revenue",
        "pipeline",
        "pilots",
        "letters_of_intent",
        "retention",
        "tam",
        "sam",
        "som",
        "gross_margin",
        "cac",
        "ltv",
        "raise_amount",
        "valuation",
        "amount_committed",
        "capital_raised",
        "runway",
        "current_runway",
        "monthly_burn",
    }
)

#: Minimum share of evidence tokens that must appear on the cited slide.
EVIDENCE_OVERLAP_THRESHOLD = 0.55


@dataclass
class ValidationResult:
    """What the validator changed, for display in the app."""

    adjustments: list[str] = dc_field(default_factory=list)
    verified: int = 0
    demoted: int = 0
    removed: int = 0

    @property
    def clean(self) -> bool:
        return not self.adjustments

    def summary(self) -> str:
        if self.clean:
            return f"All {self.verified} extracted fact(s) traced back to the deck."
        return (
            f"{self.verified} fact(s) verified, {self.demoted} demoted, "
            f"{self.removed} removed as unsupported."
        )


def _normalise(text: str) -> str:
    return _NON_ALNUM.sub(" ", (text or "").lower()).strip()


def _tokens(text: str) -> list[str]:
    return [t for t in _normalise(text).split() if len(t) > 2]


def _overlap(quote: str, haystack: str) -> float:
    quote_tokens = _tokens(quote)
    if not quote_tokens:
        return 0.0
    hay = set(_tokens(haystack))
    hits = sum(1 for t in quote_tokens if t in hay)
    return hits / len(quote_tokens)


def _digits_in(text: str) -> set[str]:
    """Digit strings, comma-stripped, with trailing '.0' normalised away."""
    out: set[str] = set()
    for match in _DIGITS.finditer(text or ""):
        raw = match.group(0).replace(",", "").rstrip(".")
        if not raw:
            continue
        out.add(raw)
        if "." in raw:
            whole, _, frac = raw.partition(".")
            if frac.strip("0") == "":
                out.add(whole)
    return out


class EvidenceValidator:
    """Validates report fields against the deck they claim to come from."""

    def __init__(self, deck: DeckDocument) -> None:
        self._deck = deck
        self._slide_text = {s.label.lower(): s.text for s in deck.slides}
        self._all_text = "\n".join(s.text for s in deck.slides)
        self._all_digits = _digits_in(self._all_text)
        self._max_slide = max((s.number for s in deck.slides), default=0)

    # -- single field --------------------------------------------------------
    def check_field(self, name: str, ef: EvidenceField, result: ValidationResult) -> EvidenceField:
        """Return a verified (possibly demoted) copy of ``ef``."""
        if not ef.is_known:
            return ef
        if ef.method == "user":
            # Analyst-entered values are authoritative and carry no slide citation.
            result.verified += 1
            return ef

        data = ef.model_dump()
        slide_number = self._slide_number(ef.source)

        # 1. The cited slide must exist.
        if ef.source and slide_number is None:
            result.adjustments.append(f"{name}: citation '{ef.source}' is not a valid slide.")
            data["source"] = None
            data["confidence"] = min(ef.confidence or 0.5, 0.4)
            result.demoted += 1
        elif slide_number is not None and slide_number > self._max_slide:
            result.adjustments.append(
                f"{name}: cited Slide {slide_number} does not exist (deck has {self._max_slide})."
            )
            data["source"] = None
            data["status"] = EvidenceStatus.ANALYTICAL_CONCLUSION
            data["confidence"] = 0.4
            result.demoted += 1

        # 2. The quote must appear where it says it does.
        if ef.evidence and data.get("source"):
            slide_text = self._slide_text.get(str(data["source"]).lower(), "")
            if _overlap(ef.evidence, slide_text) < EVIDENCE_OVERLAP_THRESHOLD:
                relocated = self._find_slide_for(ef.evidence)
                if relocated:
                    result.adjustments.append(
                        f"{name}: evidence re-sourced from {data['source']} to {relocated}."
                    )
                    data["source"] = relocated
                    result.demoted += 1
                else:
                    result.adjustments.append(
                        f"{name}: quoted evidence was not found on any slide; "
                        "downgraded to an analytical conclusion."
                    )
                    data["status"] = EvidenceStatus.ANALYTICAL_CONCLUSION
                    data["evidence"] = None
                    data["confidence"] = min(ef.confidence or 0.5, 0.4)
                    result.demoted += 1

        # 3. Numbers in decision-critical fields must exist in the deck.
        if name in NUMERIC_CRITICAL_FIELDS:
            claimed = _digits_in(str(ef.value))
            if claimed and not (claimed & self._all_digits):
                result.adjustments.append(
                    f"{name}: value '{ef.value}' contains figures absent from the deck; "
                    "removed as unsupported."
                )
                result.removed += 1
                return EvidenceField.not_stated()

        # 4. A STATED_FACT with no quote at all is only a claim.
        if data["status"] == EvidenceStatus.STATED_FACT and not data.get("evidence"):
            data["status"] = EvidenceStatus.UNVERIFIED_CLAIM
            data["confidence"] = min(data.get("confidence") or 0.6, 0.6)

        result.verified += 1
        data["confidence_label"] = None  # recomputed by the model validator
        return EvidenceField(**data)

    # -- whole report --------------------------------------------------------
    def validate_report(self, report: InvestmentReport) -> ValidationResult:
        """Validate and repair every evidence field on ``report`` in place."""
        result = ValidationResult()

        for name in type(report).model_fields:
            value = getattr(report, name)
            if isinstance(value, EvidenceField):
                setattr(report, name, self.check_field(name, value, result))

        maturity: MaturityAssessment = report.maturity
        for name in type(maturity).model_fields:
            value = getattr(maturity, name)
            if isinstance(value, EvidenceField):
                setattr(maturity, name, self.check_field(f"maturity.{name}", value, result))

        self._strip_manufactured_deal_killers(report, result)
        logger.info("Evidence validation: %s", result.summary())
        return result

    # -- helpers -------------------------------------------------------------
    @staticmethod
    def _slide_number(source: str | None) -> int | None:
        if not source:
            return None
        match = _SLIDE_RE.search(source)
        return int(match.group(1)) if match else None

    def _find_slide_for(self, quote: str) -> str | None:
        best_label, best_score = None, 0.0
        for slide in self._deck.slides:
            score = _overlap(quote, slide.text)
            if score > best_score:
                best_label, best_score = slide.label, score
        return best_label if best_score >= EVIDENCE_OVERLAP_THRESHOLD else None

    @staticmethod
    def _strip_manufactured_deal_killers(
        report: InvestmentReport, result: ValidationResult
    ) -> None:
        """Drop placeholder deal killers so the section can legitimately be empty."""
        cleaned = [
            k
            for k in report.deal_killers
            if k.strip() and k.strip().lower() not in {"none", "n/a", "not stated", "-"}
        ]
        if len(cleaned) != len(report.deal_killers):
            result.adjustments.append("deal_killers: removed placeholder entries.")
        report.deal_killers = cleaned[:3]


def validate_report(report: InvestmentReport, deck: DeckDocument) -> ValidationResult:
    """Convenience wrapper around :class:`EvidenceValidator`."""
    return EvidenceValidator(deck).validate_report(report)
