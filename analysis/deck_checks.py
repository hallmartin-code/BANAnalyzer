"""Checks done in code because the model gets them wrong.

* Runway arithmetic. A model asked to judge round sufficiency did the division
  itself and wrote "$3.0M at $95K monthly burn funds roughly 26 months" (the
  arithmetic gives 31.6; the deck states 24). The figure is now computed here
  and the model's own month counts are dropped from the rationale.
* Lead-investor wording. A deck saying "Lead investor being finalized" was
  summarised as "no lead", and that line capped the verdict. Claims of "no lead"
  are rewritten to the deck's own words, and a deal killer that rests on them is
  moved to the concerns.
"""

from __future__ import annotations

import re

from models.investment_report import InvestmentReport
from utils.text_utils import parse_money

_MONTHS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:-|to|–)?\s*(?:\d+(?:\.\d+)?)?\s*months?", re.I)
#: A sentence that states its own runway or month count is replaced by the computed one.
_MONTH_CLAIM_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:-|to|–)?\s*\d*\s*months?\b|\brunway\b", re.I)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")

#: How far the stated runway may differ from raise / burn before it is flagged.
RUNWAY_TOLERANCE = 0.15


def _fmt_money(amount: float) -> str:
    if amount >= 1_000_000:
        return f"${amount / 1_000_000:.1f}M"
    if amount >= 1_000:
        return f"${amount / 1_000:.0f}K"
    return f"${amount:,.0f}"


def _cite(field) -> str:
    return f" ({field.source})" if field.source else ""


def runway_math(report: InvestmentReport) -> tuple[float, float, float] | None:
    """(raise, monthly burn, months the raise covers), or None if not computable."""
    if not (report.raise_amount.is_known and report.monthly_burn.is_known):
        return None
    raise_amt = parse_money(str(report.raise_amount.value))
    burn = parse_money(str(report.monthly_burn.value))
    if not raise_amt or not burn or burn <= 0:
        return None
    return raise_amt, burn, raise_amt / burn


def stated_runway_months(report: InvestmentReport) -> float | None:
    if not report.runway.is_known:
        return None
    match = _MONTHS_RE.search(str(report.runway.value))
    return float(match.group(1)) if match else None


def apply_runway_math(report: InvestmentReport) -> str | None:
    """Rewrite the round-sufficiency rationale around the computed runway.

    Returns a note for the validation log, or None when nothing was computed.
    """
    math = runway_math(report)
    if math is None:
        return None
    raise_amt, burn, months = math
    raise_txt = str(report.raise_amount.value).strip()
    burn_txt = str(report.monthly_burn.value).strip()
    computed = (
        f"Calculated: the {raise_txt} round at the stated {burn_txt} monthly burn"
        f"{_cite(report.monthly_burn)} lasts about {months:.1f} months."
    )
    stated = stated_runway_months(report)
    if stated:
        computed += f" The deck states {report.runway.value} of runway{_cite(report.runway)}."
        if abs(months - stated) / stated > RUNWAY_TOLERANCE:
            implied_burn = raise_amt / stated
            if months > stated:
                computed += (
                    f" The deck's figure implies burn rising to about {_fmt_money(implied_burn)} "
                    "a month after the round; ask for the post-round burn plan."
                )
            else:
                computed += (
                    f" The deck's figure would need burn of about {_fmt_money(implied_burn)} "
                    "a month, below today's; ask how the runway was calculated."
                )

    kept = [
        s for s in _SENTENCE_SPLIT.split(report.round_sufficiency_rationale or "")
        if s.strip() and s.strip() != "Not stated" and not _MONTH_CLAIM_RE.search(s)
    ]
    current = (
        f" Runway before the round is {report.current_runway.value}{_cite(report.current_runway)}."
        if report.current_runway.is_known else ""
    )
    report.round_sufficiency_rationale = " ".join([computed, *kept]).strip() + current
    return (
        f"round_sufficiency: runway computed in code as {raise_txt} / {burn_txt} = "
        f"{months:.1f} months; the model's month counts were replaced."
    )


# -- lead investor -----------------------------------------------------------

_NO_LEAD_RE = re.compile(
    r"\b(?:no|without(?:\s+a)?|lacks?(?:\s+a)?|lacking(?:\s+a)?|missing(?:\s+a)?|"
    r"absence\s+of(?:\s+a)?|has\s+not\s+(?:yet\s+)?(?:secured|named|identified)(?:\s+a)?)\s+"
    r"(?:committed\s+|named\s+|identified\s+|confirmed\s+|institutional\s+)?lead"
    r"(?:\s+investor)?\b",
    re.I,
)
#: Deck wording that itself says there is no lead.
_DECK_SAYS_NONE_RE = re.compile(r"\b(?:no|seeking|looking\s+for|need(?:s|ed)?|without)\b", re.I)


def _lead_sentence(report: InvestmentReport) -> str:
    quote = str(report.lead_investor.value).strip().rstrip(".")
    where = f" ({report.lead_investor.source})" if report.lead_investor.source else ""
    return f"Lead investor not yet confirmed: the deck says \u201c{quote}\u201d{where}."


def reconcile_lead_claims(report: InvestmentReport) -> str | None:
    """Replace "no lead" with what the deck says. Returns a note, or None.

    The whole sentence carrying the claim is replaced, so the result reads as
    one statement in the deck's words rather than a spliced phrase.
    """
    field = report.lead_investor
    if not field.is_known or _DECK_SAYS_NONE_RE.search(str(field.value)):
        return None
    sentence = _lead_sentence(report)
    title = sentence.split(":", 1)[0]
    changed = 0

    def fix(text: str, replacement: str = sentence) -> str:
        nonlocal changed
        if not text or not _NO_LEAD_RE.search(text):
            return text
        parts = _SENTENCE_SPLIT.split(text)
        out: list[str] = []
        for part in parts:
            if _NO_LEAD_RE.search(part):
                changed += 1
                if replacement not in out:
                    out.append(replacement)
            else:
                out.append(part)
        return " ".join(out)

    kept_killers: list[str] = []
    moved: list[str] = []
    for killer in report.deal_killers:
        fixed = fix(killer)
        (moved if fixed != killer else kept_killers).append(fixed)
    report.deal_killers = kept_killers
    concerns = [fix(c) for c in report.concerns]
    report.concerns = concerns + [m for m in moved if m not in concerns]
    for risk in report.risks:
        risk.risk = fix(risk.risk, title)
        risk.evidence = fix(risk.evidence)
        risk.mitigation = fix(risk.mitigation)
    report.strengths = [fix(s) for s in report.strengths]
    report.investor_questions = [
        fix(q, "Who is the lead investor being finalized, and when will terms be agreed?")
        for q in report.investor_questions
    ]
    report.round_sufficiency_rationale = fix(report.round_sufficiency_rationale)
    if not changed:
        return None
    note = (
        f"lead investor: {changed} \u201cno lead\u201d statement(s) replaced with the deck's "
        f"wording (\u201c{field.value}\u201d{_cite(field)})"
    )
    if moved:
        note += "; the deal killer resting on it was moved to concerns"
    return note + "."
