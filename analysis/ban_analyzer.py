"""Orchestration of the BAN investment analysis.

Pipeline
--------
1. Deterministic parsing of the deck (always runs) -> verified anchors.
2. Optional LLM analysis seeded with those anchors.
3. Merge: LLM output wins where it is evidenced, anchors fill the gaps.
4. Evidence validation against the deck (hallucination guard).
5. Weighted scoring plus critical-risk verdict overrides (our engine, not the model's).
6. User overrides applied last, marked as user-supplied rather than deck-sourced.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field as dc_field
from datetime import datetime, timezone
from typing import Any

from analysis import deck_checks, heuristics
from analysis.company_parser import parse_company
from analysis.evidence_validator import ValidationResult, validate_report
from analysis.llm_provider import LLMError, LLMIncompleteError, LLMProvider, NullProvider
from analysis.prompt_templates import (
    EVIDENCE_FIELDS,
    MATURITY_FIELDS,
    SYSTEM_PROMPT,
    build_analysis_prompt,
    build_repair_prompt,
)
from analysis.scoring import apply_scoring
from config import MAX_CONTEXT_CHARS, DEFAULT_INVESTOR_NETWORK
from models.deck import DeckDocument
from models.investment_report import (
    CriterionFit,
    EvidenceField,
    EvidenceStatus,
    InvestmentReport,
    MaturityAssessment,
    Risk,
    Score,
    ScoreCard,
)
from utils.validation import coerce_str_list

logger = logging.getLogger(__name__)


@dataclass
class UserOverrides:
    """Optional values typed by the analyst in the UI."""

    company_name: str | None = None
    industry: str | None = None
    round_size: str | None = None
    security_type: str | None = None
    pre_money_valuation: str | None = None
    amount_raised: str | None = None
    investor_network: str | None = None

    def as_fields(self) -> dict[str, str]:
        return {
            "industry": self.industry or "",
            "raise_amount": self.round_size or "",
            "security_type": self.security_type or "",
            "valuation": self.pre_money_valuation or "",
            "capital_raised": self.amount_raised or "",
        }


@dataclass
class AnalysisOutcome:
    """Everything the UI needs after an analysis run."""

    report: InvestmentReport
    deck: DeckDocument
    validation: ValidationResult
    provider_used: str
    llm_error: str | None = None
    notes: list[str] = dc_field(default_factory=list)


# --------------------------------------------------------------------------
# LLM payload -> report
# --------------------------------------------------------------------------


def _evidence_from_payload(raw: Any) -> EvidenceField:
    """Coerce one LLM evidence object into an :class:`EvidenceField`."""
    if raw is None:
        return EvidenceField.not_stated()
    if isinstance(raw, str):
        return EvidenceField(
            value=raw,
            status=EvidenceStatus.UNVERIFIED_CLAIM,
            confidence=0.5,
            method="llm",
        )
    if not isinstance(raw, dict):
        return EvidenceField.not_stated()
    return EvidenceField(
        value=raw.get("value"),
        status=raw.get("status", EvidenceStatus.UNVERIFIED_CLAIM),
        source=raw.get("source"),
        evidence=raw.get("evidence"),
        confidence=raw.get("confidence"),
        method="llm",
    )


def _scores_from_payload(raw: Any) -> ScoreCard:
    if not isinstance(raw, dict):
        return ScoreCard()
    values: dict[str, Score] = {}
    for name in ScoreCard.model_fields:
        entry = raw.get(name)
        if isinstance(entry, dict):
            values[name] = Score(
                score=entry.get("score", 0), rationale=entry.get("rationale", "")
            )
        elif isinstance(entry, (int, float)):
            values[name] = Score(score=entry, rationale="")
    return ScoreCard(**values)


def _risks_from_payload(raw: Any) -> list[Risk]:
    risks: list[Risk] = []
    if isinstance(raw, list):
        for entry in raw[:5]:
            if isinstance(entry, dict) and entry.get("risk"):
                risks.append(
                    Risk(
                        risk=str(entry["risk"]),
                        severity=entry.get("severity", "MEDIUM"),
                        probability=entry.get("probability", "UNKNOWN"),
                        evidence=entry.get("evidence", ""),
                        mitigation=entry.get("mitigation", ""),
                    )
                )
            elif isinstance(entry, str) and entry.strip():
                risks.append(Risk(risk=entry.strip()))
    return risks


def _criteria_from_payload(raw: Any) -> list[CriterionFit]:
    out: list[CriterionFit] = []
    if isinstance(raw, list):
        for entry in raw[:6]:
            if isinstance(entry, dict) and entry.get("criterion"):
                out.append(
                    CriterionFit(
                        criterion=str(entry["criterion"]),
                        rating=entry.get("rating", "INSUFFICIENT INFORMATION"),
                        explanation=str(entry.get("explanation", "")),
                    )
                )
    return out


def report_from_payload(payload: dict[str, Any], deck: DeckDocument) -> InvestmentReport:
    """Build an :class:`InvestmentReport` from validated LLM JSON."""
    report = InvestmentReport(
        company_name=payload.get("company_name") or "Unnamed Company",
        tagline=payload.get("tagline"),
        source_filename=deck.source_filename,
        slide_count=deck.slide_count,
        analysis_provider="llm",
    )

    for name in EVIDENCE_FIELDS:
        if name in payload:
            setattr(report, name, _evidence_from_payload(payload[name]))

    maturity_payload = payload.get("maturity")
    if isinstance(maturity_payload, dict):
        maturity = MaturityAssessment()
        for name in MATURITY_FIELDS:
            if name in maturity_payload:
                setattr(maturity, name, _evidence_from_payload(maturity_payload[name]))
        report.maturity = maturity

    report.scores = _scores_from_payload(payload.get("scores"))
    report.ban_criteria = _criteria_from_payload(payload.get("ban_criteria"))
    report.risks = _risks_from_payload(payload.get("risks"))
    report.strengths = coerce_str_list(payload.get("strengths"), 5)
    report.concerns = coerce_str_list(payload.get("concerns"), 5)
    report.deal_killers = coerce_str_list(payload.get("deal_killers"), 3)
    report.investor_questions = coerce_str_list(payload.get("investor_questions"), 5)
    report.next_milestone = str(payload.get("next_milestone") or "Not stated").strip()
    report.round_sufficiency = payload.get("round_sufficiency", "UNCLEAR")
    report.round_sufficiency_rationale = str(
        payload.get("round_sufficiency_rationale") or "Not stated"
    ).strip()
    report.investment_thesis = str(payload.get("investment_thesis") or "Not stated").strip()
    return report


# --------------------------------------------------------------------------
# Pipeline
# --------------------------------------------------------------------------


#: Analysis sections the model is contractually required to return.
REQUIRED_PAYLOAD_KEYS: tuple[str, ...] = (
    "scores",
    "ban_criteria",
    "strengths",
    "concerns",
    "investor_questions",
    "risks",
    "next_milestone",
    "round_sufficiency",
    "investment_thesis",
)


def _omitted_keys(payload: dict[str, Any]) -> list[str]:
    """Required sections the model left out or returned empty."""
    missing: list[str] = []
    for key in REQUIRED_PAYLOAD_KEYS:
        value = payload.get(key)
        if value in (None, "", [], {}) or (
            isinstance(value, str) and value.strip().lower() == "not stated"
        ):
            missing.append(key)
    return missing


def _established_facts(payload: dict[str, Any]) -> dict[str, str]:
    """A short digest of what the model already returned, for the repair prompt."""
    facts: dict[str, str] = {}
    for key in ("company_name", "investment_thesis", "raise_amount", "runway", "revenue",
                "customers", "team_summary", "competitors", "exit_strategy"):
        value = payload.get(key)
        if isinstance(value, dict):
            value = value.get("value")
        if isinstance(value, str) and value.strip():
            facts[key] = value.strip()[:240]
    return facts


def _complete_payload(
    payload: dict[str, Any], provider: LLMProvider, context: str
) -> tuple[dict[str, Any], list[str]]:
    """Ensure every required analytical section is present.

    Missing sections are requested once more, on their own (a far shorter answer
    than the full report). If they are still missing the run fails loudly with
    :class:`LLMIncompleteError` rather than quietly substituting rule output.

    Returns the completed payload and the sections that needed the retry.
    """
    omitted = _omitted_keys(payload)
    if not omitted:
        return payload, []
    logger.warning("Model omitted %s; requesting those sections again", ", ".join(omitted))
    repair = provider.analyze(
        prompt=build_repair_prompt(omitted, _established_facts(payload)),
        context=context,
        system=SYSTEM_PROMPT,
    )
    for key in (*omitted, "round_sufficiency_rationale"):
        if key in repair and repair[key] not in (None, "", [], {}):
            payload[key] = repair[key]
    still_missing = _omitted_keys(payload)
    if still_missing:
        raise LLMIncompleteError(
            "Claude's answer was incomplete: it did not return "
            + ", ".join(still_missing)
            + " even after a retry"
        )
    return payload, omitted


def _seed_report(deck: DeckDocument, parsed: dict[str, Any]) -> InvestmentReport:
    """A report populated purely by the deterministic parser."""
    report = InvestmentReport(
        company_name=parsed.get("company_name") or _fallback_name(deck),
        tagline=parsed.get("tagline"),
        source_filename=deck.source_filename,
        slide_count=deck.slide_count,
        analysis_provider="heuristic",
        extraction_warnings=list(deck.warnings),
    )
    for key, value in parsed.items():
        if isinstance(value, EvidenceField) and key in type(report).model_fields:
            setattr(report, key, value)
    return report


def _fallback_name(deck: DeckDocument) -> str:
    stem = deck.source_filename.rsplit(".", 1)[0].replace("_", " ").replace("-", " ")
    return stem.strip().title() or "Unnamed Company"


def _merge_anchors(report: InvestmentReport, parsed: dict[str, Any]) -> list[str]:
    """Fill LLM gaps from deterministic anchors; note any disagreements."""
    notes: list[str] = []
    for key, anchor in parsed.items():
        if not isinstance(anchor, EvidenceField) or not anchor.is_known:
            continue
        if key not in type(report).model_fields:
            continue
        current = getattr(report, key)
        if not isinstance(current, EvidenceField):
            continue
        if not current.is_known:
            setattr(report, key, anchor)
            notes.append(f"{key}: filled from deterministic extraction ({anchor.source}).")
        elif _values_conflict(current.value, anchor.value):
            notes.append(
                f"{key}: model reported '{current.value}' while text extraction found "
                f"'{anchor.value}' ({anchor.source})."
            )
    return notes


def _values_conflict(a: str | None, b: str | None) -> bool:
    """True only when two values disagree on substance, not on wording.

    The model habitually restates an anchor more verbosely ("22 months projected
    from close" vs "22 months runway"). That is not a conflict worth surfacing;
    a different *number* is.
    """
    if not a or not b:
        return False
    norm_a = "".join(ch for ch in a.lower() if ch.isalnum())
    norm_b = "".join(ch for ch in b.lower() if ch.isalnum())
    if norm_a in norm_b or norm_b in norm_a:
        return False

    digits_a = set(re.findall(r"\d+(?:\.\d+)?", a))
    digits_b = set(re.findall(r"\d+(?:\.\d+)?", b))
    if digits_a and digits_b:
        # Same figures, different prose -> not a conflict.
        return not (digits_a & digits_b)

    words_a = {w for w in re.findall(r"[a-z]{4,}", a.lower())}
    words_b = {w for w in re.findall(r"[a-z]{4,}", b.lower())}
    if not words_a or not words_b:
        return True
    overlap = len(words_a & words_b) / min(len(words_a), len(words_b))
    return overlap < 0.5


def _apply_overrides(report: InvestmentReport, overrides: UserOverrides | None) -> None:
    """User-entered values replace deck values and are labelled as such."""
    if overrides is None:
        return
    if overrides.company_name:
        report.company_name = overrides.company_name.strip()
    report.investor_network = (
        overrides.investor_network or report.investor_network or DEFAULT_INVESTOR_NETWORK
    )
    for field_name, value in overrides.as_fields().items():
        if not value.strip():
            continue
        setattr(
            report,
            field_name,
            EvidenceField(
                value=value.strip(),
                status=EvidenceStatus.STATED_FACT,
                source="User provided",
                evidence="Entered by the analyst in the application.",
                confidence=0.95,
                method="user",
            ),
        )


def _fill_analytical_gaps(report: InvestmentReport, deck: DeckDocument) -> list[str]:
    """Backfill any analytical section the model left empty, using the rules.

    Required sections are guaranteed by :func:`_complete_payload`, so this only
    tops up optional detail. Whatever it fills is returned and recorded on the
    report, so the provenance shown to reviewers is never silently mixed.
    """
    filled: list[str] = []
    if not report.scores.as_dict() or all(s.score == 0 for s in report.scores.as_dict().values()):
        report.scores = heuristics.build_scores(report, deck)
        filled.append("scores")
    if not report.ban_criteria:
        report.ban_criteria = heuristics.build_criteria(report)
        filled.append("BAN criteria")
    if not report.strengths:
        report.strengths = heuristics.build_strengths(report)
        filled.append("strengths")
    if not report.concerns:
        report.concerns = heuristics.build_concerns(report, deck)
        filled.append("concerns")
    if not report.investor_questions:
        report.investor_questions = heuristics.build_questions(report, deck)
        filled.append("investor questions")
    if not report.risks:
        report.risks = heuristics.build_risks(report, deck)
        filled.append("risks")
    elif len(report.risks) < 5:
        existing = {r.risk.lower() for r in report.risks}
        for extra in heuristics.build_risks(report, deck):
            if len(report.risks) >= 5:
                break
            if extra.risk.lower() not in existing:
                report.risks.append(extra)
                existing.add(extra.risk.lower())
                if "additional risks" not in filled:
                    filled.append("additional risks")
    if report.investment_thesis in ("", "Not stated"):
        report.investment_thesis = heuristics.build_thesis(report)
        filled.append("investment thesis")
    if report.next_milestone in ("", "Not stated"):
        milestone, sufficiency, rationale = heuristics.build_milestone(report, deck)
        report.next_milestone = milestone
        filled.append("next milestone")
        if report.round_sufficiency_rationale in ("", "Not stated"):
            report.round_sufficiency = sufficiency
            report.round_sufficiency_rationale = rationale
    if not any(
        getattr(report.maturity, name).is_known for name in MaturityAssessment.model_fields
    ):
        report.maturity = heuristics.build_maturity(report, deck)
        filled.append("maturity")
    return filled


def analyze_deck(
    deck: DeckDocument,
    provider: LLMProvider | None = None,
    overrides: UserOverrides | None = None,
) -> AnalysisOutcome:
    """Run the full analysis pipeline over an extracted deck.

    The function never raises for an LLM failure: it degrades to the rule-based
    analysis and reports what happened in :attr:`AnalysisOutcome.llm_error`. A
    truncated or incomplete model answer counts as a failure -- the report is then
    wholly rule-based and says so, rather than silently mixing the two.
    """
    parsed = parse_company(deck)
    report = _seed_report(deck, parsed)
    provider = provider or NullProvider()
    llm_error: str | None = None
    notes: list[str] = []

    if not isinstance(provider, NullProvider):
        anchors = {
            key: f"{value.value} [{value.source}]"
            for key, value in parsed.items()
            if isinstance(value, EvidenceField) and value.is_known
        }
        context = deck.as_context(MAX_CONTEXT_CHARS)
        try:
            payload = provider.analyze(
                prompt=build_analysis_prompt(anchors),
                context=context,
                system=SYSTEM_PROMPT,
            )
            payload, retried = _complete_payload(payload, provider, context)
            if retried:
                notes.append(
                    "Claude's first answer left out " + ", ".join(retried)
                    + "; they were requested again and Claude supplied them."
                )
            llm_report = report_from_payload(payload, deck)
            llm_report.extraction_warnings = list(deck.warnings)
            if not parsed.get("company_name") and llm_report.company_name == "Unnamed Company":
                llm_report.company_name = report.company_name
            notes.extend(_merge_anchors(llm_report, parsed))
            report = llm_report
            report.analysis_provider = provider.name
            report.analysis_model = (
                getattr(provider, "served_model", None) or getattr(provider, "model", "") or None
            )
        except LLMError as exc:
            llm_error = str(exc)
            logger.warning("LLM analysis unavailable, using rule-based analysis: %s", exc)
        except Exception as exc:  # pragma: no cover - unexpected provider bug
            llm_error = f"Unexpected analysis error: {type(exc).__name__}"
            logger.exception("LLM analysis crashed")

    if report.analysis_provider == "heuristic":
        heuristics.analyse(report, deck)
    else:
        report.rule_filled_sections = _fill_analytical_gaps(report, deck)
        if report.rule_filled_sections:
            notes.append(
                "Rule-based analysis filled: " + ", ".join(report.rule_filled_sections) + "."
            )

    _apply_overrides(report, overrides)

    validation = validate_report(report, deck)

    # A field the validator stripped may still be supported by the deterministic
    # extraction; restore those rather than reporting "Not stated" for a fact the
    # deck genuinely contains.
    if validation.removed:
        notes.extend(_merge_anchors(report, parsed))

    # Scores may reference facts the validator removed; recompute rule scores when
    # the rule engine produced them.
    if report.analysis_provider == "heuristic":
        report.scores = heuristics.build_scores(report, deck)
        report.ban_criteria = heuristics.build_criteria(report)
        report.deal_killers = heuristics.build_deal_killers(report)

    # Arithmetic and deck wording that must not be left to the model.
    for note in (deck_checks.apply_runway_math(report), deck_checks.reconcile_lead_claims(report)):
        if note:
            notes.append(note)

    apply_scoring(report)
    report.generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    report.extraction_warnings = list(deck.warnings)

    return AnalysisOutcome(
        report=report,
        deck=deck,
        validation=validation,
        provider_used=report.analysis_provider,
        llm_error=llm_error,
        notes=notes + validation.adjustments,
    )
