"""Deterministic, offline extraction of company facts from a deck.

This parser is intentionally conservative: it only reports a value when a
recognisable pattern appears verbatim in the deck, and it always records the
slide number plus the sentence that justified the value.

It serves three purposes:

* it makes the application usable with no API key at all;
* it seeds the LLM analysis with pre-verified anchors;
* it provides an independent cross-check for LLM-claimed evidence.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Callable, Iterable

from models.deck import DeckDocument, Slide
from models.investment_report import EvidenceField, EvidenceStatus
from utils.text_utils import (
    clean_lines,
    find_money,
    find_percentages,
    normalize_whitespace,
    title_case_company,
    truncate,
)

logger = logging.getLogger(__name__)

MONEY = r"(?:US\$|USD|\$|€|£)\s?\d[\d,]*(?:\.\d+)?\s?(?:k|K|m|M|bn|B|billion|million|thousand)?"


@dataclass(frozen=True)
class Pattern:
    """One extraction rule."""

    field: str
    regex: re.Pattern[str]
    #: Which capture group holds the value (0 = whole match).
    group: int = 1
    confidence: float = 0.85
    status: EvidenceStatus = EvidenceStatus.STATED_FACT
    transform: Callable[[str], str] | None = None


def _p(field: str, pattern: str, group: int = 1, confidence: float = 0.85,
       status: EvidenceStatus = EvidenceStatus.STATED_FACT) -> Pattern:
    return Pattern(field, re.compile(pattern, re.I), group, confidence, status)


#: Ordered rules; the first match on the earliest slide wins for each field.
PATTERNS: tuple[Pattern, ...] = (
    # -- financing ---------------------------------------------------------
    _p("raise_amount", rf"(?:raising|seeking|raise of|round size|target raise)\D{{0,20}}({MONEY})"),
    _p("raise_amount", rf"({MONEY})\s+(?:seed|series\s+[a-d]|pre-seed|bridge)\s+round"),
    _p("valuation", rf"(?:pre-?money|post-?money|valuation|cap of)\D{{0,20}}({MONEY})"),
    _p("valuation", rf"({MONEY}\s+(?:pre-?money|post-?money|valuation|cap))"),
    _p("security_type", r"\b(SAFE|convertible note|priced equity round|preferred stock|"
                        r"common stock|convertible preferred|equity round|revenue share)\b"),
    _p("amount_committed", rf"({MONEY})\s+(?:already\s+)?(?:committed|subscribed|soft[- ]circled|closed)"),
    _p("amount_committed", rf"(?:committed|subscribed|soft[- ]circled)\D{{0,20}}({MONEY})"),
    _p("capital_raised", rf"(?:raised to date|previously raised|capital raised|funding to date|"
                         rf"total raised)\D{{0,20}}({MONEY})"),
    _p("runway", r"(\d{1,2}(?:\.\d)?\s*(?:-|to)?\s*\d{0,2}\s*months?\s+(?:of\s+)?runway)"),
    _p("runway", r"runway\s*(?:of|:)?\s*(\d{1,2}(?:\.\d)?\s*(?:\+)?\s*months?)"),
    _p("use_of_proceeds", r"(use of (?:proceeds|funds)[:\s].{0,180})", confidence=0.8),

    # -- traction (kept strictly separate from one another) ----------------
    _p("revenue", rf"\b(?:ARR|annual recurring revenue)\b\D{{0,20}}({MONEY})"),
    _p("revenue", rf"({MONEY})\s+(?:in\s+)?(?:ARR|annual recurring revenue)"),
    _p("revenue", rf"(?:revenue|bookings|sales)\D{{0,20}}({MONEY})"),
    _p("growth", r"(\d{1,4}(?:\.\d+)?\s?%\s*(?:yo?y|year[- ]over[- ]year|growth|cagr|mom|"
                 r"month[- ]over[- ]month))"),
    _p("growth", r"((?:growing|grew|up)\s+\d{1,4}(?:\.\d+)?\s?%[^.]{0,40})", confidence=0.75),
    _p("customers", r"(\d[\d,]*\+?)\s+(?:paying\s+customers|paid\s+customers|customers\s+paying)"),
    _p("customers", r"(\d[\d,]*\+?)\s+(?:customers|clients|accounts|subscribers)"),
    _p("pilots", r"(\d[\d,]*\+?\s+(?:paid\s+)?pilots?)"),
    _p("pilots", r"((?:pilot|proof[- ]of[- ]concept)\s+(?:with|underway|program)[^.]{0,80})",
       confidence=0.7),
    _p("letters_of_intent", r"(\d[\d,]*\+?\s+(?:LOIs?|letters? of intent))"),
    _p("letters_of_intent", r"((?:LOI|letter of intent)[^.]{0,80})", confidence=0.7),
    _p("contracted_revenue", rf"((?:contracted|signed contracts?|booked)\D{{0,20}}{MONEY})",
       group=1, confidence=0.8),
    _p("pipeline", rf"((?:pipeline|qualified pipeline)\D{{0,20}}{MONEY})", confidence=0.8),
    _p("partnerships", r"((?:partnership|partnered|strategic partner|distribution agreement)"
                       r"[^.]{0,90})", confidence=0.7),
    _p("retention", r"((?:net revenue retention|NRR|retention rate|churn)\s*(?:of|:)?\s*"
                    r"\d{1,3}(?:\.\d+)?\s?%)"),

    # -- market ------------------------------------------------------------
    _p("tam", rf"\bTAM\b\D{{0,20}}({MONEY})"),
    _p("tam", rf"({MONEY})\s+(?:TAM|total addressable market)"),
    _p("tam", rf"total addressable market\D{{0,20}}({MONEY})"),
    _p("sam", rf"\bSAM\b\D{{0,20}}({MONEY})"),
    _p("sam", rf"serviceable (?:available|addressable) market\D{{0,20}}({MONEY})"),
    _p("som", rf"\bSOM\b\D{{0,20}}({MONEY})"),

    # -- business model ----------------------------------------------------
    _p("revenue_model", r"\b(SaaS subscription|subscription model|per[- ]seat pricing|usage[- ]based "
                        r"pricing|licensing model|transaction fee|marketplace take rate|"
                        r"razor[- ]and[- ]blade)\b", confidence=0.8),
    _p("gross_margin", r"gross margins?\D{0,15}(\d{1,3}(?:\.\d+)?\s?%)"),
    _p("gross_margin", r"(\d{1,3}(?:\.\d+)?\s?%)\s+gross margins?"),
    _p("cac", rf"\bCAC\b\D{{0,15}}({MONEY})"),
    _p("ltv", rf"\b(?:LTV|lifetime value)\b\D{{0,15}}({MONEY})"),
    _p("ltv", r"(LTV\s*[:/]\s*CAC\s*(?:ratio)?\s*(?:of)?\s*\d+(?:\.\d+)?\s*:?\s*\d*)"),

    # -- moat --------------------------------------------------------------
    _p("intellectual_property", r"((?:\d+\s+)?(?:issued|granted|pending|provisional)\s+"
                                r"(?:US\s+)?patents?[^.]{0,70})"),
    _p("intellectual_property", r"(patent[- ]pending[^.]{0,70})", confidence=0.75),
    _p("intellectual_property", r"((?:trade secret|proprietary (?:algorithm|data|process))"
                                r"[^.]{0,70})", confidence=0.7,
       status=EvidenceStatus.UNVERIFIED_CLAIM),

    # -- exit --------------------------------------------------------------
    _p("exit_strategy", r"((?:strategic acquisition|acquisition by|IPO|exit strategy|"
                        r"exit via|M&A exit)[^.]{0,90})", confidence=0.75),
    _p("comparable_transactions", rf"((?:acquired by|acquisition of)[^.]{{0,50}}{MONEY})",
       confidence=0.75),

    # -- company -----------------------------------------------------------
    _p("founded", r"\b(?:founded|incorporated|established)\s+(?:in\s+)?(\d{4})\b"),
    _p("headquarters", r"(?:headquartered|based)\s+in\s+([A-Z][A-Za-z .'-]+(?:,\s?[A-Z]{2})?)",
       confidence=0.8),
    _p("stage", r"\b(pre-?seed|seed(?:\s+round)?|series\s+[a-d]|pre-?revenue|"
                r"early[- ]revenue|growth stage)\b", confidence=0.8),
)

_TEAM_KEYWORDS = ("founder", "co-founder", "ceo", "cto", "coo", "chief ", "phd", "ex-", "formerly at")
_COMPETITOR_KEYWORDS = ("competitor", "competitive landscape", "vs.", "alternatives", "incumbent")
_DIFFERENTIATION_KEYWORDS = ("unlike", "differentiat", "only solution", "first to", "10x", "advantage over")
_GAP_KEYWORDS = ("hiring", "we are recruiting", "open role", "seeking a ", "gap in", "fractional", "part-time")


def _iter_slide_lines(deck: DeckDocument) -> Iterable[tuple[Slide, str]]:
    for slide in deck.slides:
        for line in clean_lines(slide.text):
            yield slide, line


def _match_patterns(deck: DeckDocument) -> dict[str, EvidenceField]:
    found: dict[str, EvidenceField] = {}
    for slide, line in _iter_slide_lines(deck):
        for pattern in PATTERNS:
            if pattern.field in found:
                continue
            match = pattern.regex.search(line)
            if not match:
                continue
            try:
                value = match.group(pattern.group)
            except IndexError:  # pragma: no cover - defensive
                value = match.group(0)
            value = normalize_whitespace(value)
            if not value:
                continue
            # Vision-derived text is inherently less certain.
            confidence = pattern.confidence
            if any(b.kind == "vision" for b in slide.blocks):
                confidence = min(confidence, 0.55)
            found[pattern.field] = EvidenceField(
                value=truncate(value, 90),
                status=pattern.status,
                source=slide.label,
                evidence=truncate(line, 220),
                confidence=confidence,
                method="regex",
            )
    return found


def _keyword_field(
    deck: DeckDocument,
    keywords: Iterable[str],
    status: EvidenceStatus = EvidenceStatus.STATED_FACT,
    confidence: float = 0.6,
    max_len: int = 120,
    title_hints: Iterable[str] = (),
) -> EvidenceField:
    """Summarise the first line that mentions any keyword, with its slide.

    Slides whose *title* matches ``title_hints`` are searched first, so a
    "Competition" slide beats an incidental mention on the solution slide.
    """
    lowered = [k.lower() for k in keywords]
    hints = [h.lower() for h in title_hints]

    def scan(slides: list[Slide]) -> EvidenceField | None:
        for slide in slides:
            for line in clean_lines(slide.text):
                low = line.lower()
                if any(k in low for k in lowered) and len(line) > 12:
                    return EvidenceField(
                        value=truncate(line, max_len),
                        status=status,
                        source=slide.label,
                        evidence=truncate(line, 220),
                        confidence=confidence,
                        method="keyword",
                    )
        return None

    if hints:
        preferred = [
            s for s in deck.slides if s.title and any(h in s.title.lower() for h in hints)
        ]
        hit = scan(preferred)
        if hit is not None:
            return hit
    return scan(list(deck.slides)) or EvidenceField.not_stated()


def guess_company_name(deck: DeckDocument) -> str | None:
    """Best-effort company name from metadata or the title slide."""
    meta_title = deck.metadata.get("title")
    if isinstance(meta_title, str) and 2 <= len(meta_title.strip()) <= 60:
        cleaned = title_case_company(meta_title)
        if cleaned and not cleaned.lower().startswith(("microsoft", "powerpoint", "untitled")):
            return cleaned

    if deck.slides:
        first = deck.slides[0]
        if first.title:
            cleaned = title_case_company(first.title)
            if 2 <= len(cleaned) <= 60:
                return cleaned
        for line in clean_lines(first.text)[:4]:
            cleaned = title_case_company(line)
            if 2 <= len(cleaned) <= 40 and not cleaned.lower().startswith(
                ("confidential", "investor", "pitch", "presentation")
            ):
                return cleaned
    return None


def guess_tagline(deck: DeckDocument) -> str | None:
    """A short descriptive line from the title slide, if one exists."""
    if not deck.slides:
        return None
    name = (guess_company_name(deck) or "").lower()
    for line in clean_lines(deck.slides[0].text)[:6]:
        low = line.lower()
        if low == name or len(line) < 15 or len(line) > 140:
            continue
        if low.startswith(("confidential", "www.", "http", "©", "copyright")):
            continue
        return truncate(line, 130)
    return None


def parse_company(deck: DeckDocument) -> dict[str, object]:
    """Extract everything the offline parser can support from ``deck``.

    Returns:
        Mapping of report field names to :class:`EvidenceField` values, plus the
        keys ``company_name`` and ``tagline`` (plain strings or ``None``).
    """
    fields: dict[str, object] = dict(_match_patterns(deck))

    for field_name, keywords, status, confidence, hints in (
        ("team_summary", _TEAM_KEYWORDS, EvidenceStatus.STATED_FACT, 0.65, ("team", "founders", "leadership")),
        ("competitors", _COMPETITOR_KEYWORDS, EvidenceStatus.STATED_FACT, 0.6, ("competit", "landscape")),
        ("differentiation", _DIFFERENTIATION_KEYWORDS, EvidenceStatus.UNVERIFIED_CLAIM, 0.55,
         ("differentiat", "why us", "advantage", "solution")),
        ("leadership_gaps", _GAP_KEYWORDS, EvidenceStatus.ANALYTICAL_CONCLUSION, 0.5, ("team", "hiring")),
    ):
        if field_name not in fields:
            value = _keyword_field(deck, keywords, status, confidence, title_hints=hints)
            if value.is_known:
                fields[field_name] = value

    fields["company_name"] = guess_company_name(deck)
    fields["tagline"] = guess_tagline(deck)
    logger.info(
        "Offline parser resolved %s field(s) from %s slides",
        sum(1 for v in fields.values() if isinstance(v, EvidenceField) and v.is_known),
        deck.slide_count,
    )
    return fields


def deck_numeric_inventory(deck: DeckDocument) -> dict[str, list[str]]:
    """All money/percentage tokens per slide -- used by the evidence validator."""
    inventory: dict[str, list[str]] = {}
    for slide in deck.slides:
        tokens = find_money(slide.text) + find_percentages(slide.text)
        if tokens:
            inventory[slide.label] = tokens
    return inventory
