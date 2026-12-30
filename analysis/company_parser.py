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
    #: The line must also match this (e.g. growth must be about the company).
    requires: re.Pattern[str] | None = None
    #: The line must not match this (e.g. a market price trend is not growth).
    excludes: re.Pattern[str] | None = None


def _p(field: str, pattern: str, group: int = 1, confidence: float = 0.85,
       status: EvidenceStatus = EvidenceStatus.STATED_FACT, *,
       requires: str | None = None, excludes: str | None = None) -> Pattern:
    return Pattern(
        field, re.compile(pattern, re.I), group, confidence, status, None,
        re.compile(requires, re.I) if requires else None,
        re.compile(excludes, re.I) if excludes else None,
    )


#: Growth must describe the company's own business ...
_GROWTH_SUBJECT = (r"\b(?:ARR|MRR|revenue|sales|bookings|GMV|customers?|clients?|users?|"
                   r"subscribers?|accounts?|farms?|acres?|orders?|volume|usage|we|our)\b")
#: ... not a market price or cost trend ("fertilizer prices up 40% since 2021").
_GROWTH_NOT = (r"\b(?:prices?|costs?|inflation|fertili[sz]ers?|rates?|premiums?|wages?|"
               r"interest|tariffs?|commodity|market (?:is|has))\b")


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
    # runway / current_runway: see _extract_runways (pre- vs post-round).
    _p("use_of_proceeds", r"(use of (?:proceeds|funds)[:\s].{0,180})", confidence=0.8),

    # -- traction (kept strictly separate from one another) ----------------
    _p("revenue", rf"\b(?:ARR|annual recurring revenue)\b\D{{0,20}}({MONEY})"),
    _p("revenue", rf"({MONEY})\s+(?:in\s+)?(?:ARR|annual recurring revenue)"),
    _p("revenue", rf"(?:revenue|bookings|sales)\D{{0,20}}({MONEY})"),
    _p("growth", r"(\d{1,4}(?:\.\d+)?\s?%\s*(?:yo?y|year[- ]over[- ]year|growth|cagr|mom|"
                 r"month[- ]over[- ]month))", requires=_GROWTH_SUBJECT, excludes=_GROWTH_NOT),
    _p("growth", r"((?:growing|grew|up)\s+\d{1,4}(?:\.\d+)?\s?%[^.]{0,40})", confidence=0.75,
       requires=_GROWTH_SUBJECT, excludes=_GROWTH_NOT),
    # -- burn (monthly), used to check the stated runway in code -----------
    _p("monthly_burn", rf"(?:monthly\s+)?(?:net\s+)?burn(?:\s+rate)?\s*(?:of|:|is|at|-)?\s*"
                       rf"(?:~|about|approx\.?|approximately)?\s*({MONEY})(?!\s*(?:/|per)\s*"
                       rf"(?:yr|year|annum))", excludes=r"\b(?:annual|yearly)\s+burn\b"),
    _p("monthly_burn", rf"({MONEY})\s*(?:/|per|a)\s*(?:mo|month)\b[^.]{{0,20}}\bburn"),
    # -- lead investor status, quoted verbatim -----------------------------
    _p("lead_investor", r"(\blead\s+(?:investor|VC|fund)\b[^.;]{0,80})", confidence=0.8,
       excludes=r"\blead\s+(?:investor|VC|fund)\s+(?:at|of|for)\s+(?!this|the round)"),
    _p("lead_investor", r"(\b[^.;]{0,60}\bto lead (?:the|this) round\b[^.;]{0,40})",
       confidence=0.8),
    _p("customers", r"(\d[\d,]*\+?)\s+(?:paying\s+customers|paid\s+customers|customers\s+paying)"),
    _p("customers", r"(\d[\d,]*\+?)\s+(?:customers|clients|accounts|subscribers)"),
    # "42 farms under contract", "180 clinics paying", "35 schools subscribed".
    _p("customers", r"(\d[\d,]*\+?\s+[A-Za-z]+(?:\s[A-Za-z]+)?)\s+(?:under contract|under "
                    r"subscription|paying|subscribed|signed up|signed on|live on)\b",
       confidence=0.75),
    _p("pilots", r"(\d[\d,]*\+?\s+(?:paid\s+)?pilots?)\b"),
    _p("pilots", r"\b((?:pilot|proof[- ]of[- ]concept)\s+(?:with|underway|program)[^.]{0,80})",
       confidence=0.7),
    _p("letters_of_intent", r"(\d[\d,]*\+?\s+(?:LOIs?|letters? of intent))\b"),
    _p("letters_of_intent", r"\b((?:LOIs?|letters? of intent)\b[^.]{0,80})", confidence=0.7),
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
    # A SAM sized in units ("SAM: 62M dryland acres") is still a stated SAM.
    _p("sam", r"\bSAM\b\s*[:\-–]\s*(\d[^.;]{2,80})", confidence=0.7),
    _p("som", rf"\bSOM\b\D{{0,20}}({MONEY})"),

    # -- business model ----------------------------------------------------
    _p("revenue_model", r"\b(SaaS subscription|subscription model|per[- ]seat pricing|usage[- ]based "
                        r"pricing|licensing model|transaction fee|marketplace take rate|"
                        r"razor[- ]and[- ]blade|(?:annual|monthly|yearly) subscription)\b",
       confidence=0.8),
    # Generic wording is a last resort; _extract_revenue_model prefers a priced line.
    _p("revenue_model", r"\b(subscription|SaaS|recurring license fees?)\b", confidence=0.6),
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
    _p("named_acquirers", r"(?:likely|potential|possible|strategic|natural)?\s*"
                          r"(?:acquirers?|buyers?)\s*(?:include|are|:|-|–|—)\s*(.{3,160})",
       confidence=0.8),
    _p("comparable_transactions",
       rf"((?:[\w&.'-]+\s+(?:was\s+)?)?(?:acquired by|acquisition of)[^.]{{0,50}}{MONEY})",
       confidence=0.75),

    # -- company -----------------------------------------------------------
    _p("founded", r"\b(?:founded|incorporated|established)\s+(?:in\s+)?(\d{4})\b"),
    _p("headquarters", r"(?:headquartered|based)\s+in\s+([A-Z][A-Za-z .'-]+(?:,\s?[A-Z]{2})?)",
       confidence=0.8),
    _p("stage", r"\b(pre-?seed|seed(?:\s+round)?|series\s+[a-d]|pre-?revenue|"
                r"early[- ]revenue|growth stage)\b", confidence=0.8),
)

_COMPETITOR_KEYWORDS = ("competitor", "competitive landscape", "vs.", "alternatives", "incumbent")
_DIFFERENTIATION_KEYWORDS = (
    "unlike", "differentiat", "only solution", "the only", "first to", "10x", "advantage",
    "our edge", "why we win", "moat", "no hardware", "lower cost", "cheaper than",
)
_GAP_KEYWORDS = ("hiring", "we are recruiting", "open role", "seeking a ", "gap in", "fractional", "part-time")

#: Title fragments that mark a slide as being *about* a topic.
_TEAM_TITLES = ("team", "founders", "leadership", "management", "advisor", "adviser", "board")
_COMPETITION_TITLES = ("competit", "landscape", "alternatives")
_DIFFERENTIATION_TITLES = ("competit", "differentiat", "why us", "why we win", "advantage", "landscape")
_EXIT_TITLES = ("exit", "acquir", "m&a", "liquidity", "strategic buyers")
_MODEL_TITLES = ("business model", "revenue model", "pricing", "how we make money", "unit economics")
_ASK_TITLES = ("ask", "raise", "financing", "investment", "use of funds", "use of proceeds", "terms")

_ROLE_RE = re.compile(
    r"\b(co-?founder|founder|ceo|cto|coo|cfo|cmo|cso|cro|cpo|chief [a-z]+ officer|"
    r"head of [a-z&/ ]+|vp(?: of)? [a-z&/ ]+|vice president|director of [a-z&/ ]+|president|"
    r"advisor|adviser|board member|chair(?:man|woman|person)?)\b",
    re.I,
)

_MONTHS_RE = re.compile(r"(\d{1,2}(?:\.\d)?(?:\s*(?:-|–|to)\s*\d{1,2})?\+?\s*months?)", re.I)
_POST_ROUND_HINTS = (
    "this round", "the round", "post-round", "post round", "after the round", "after close",
    "from close", "post-close", "post close", "provides", "extends", "proceeds", "this raise",
    "the raise", "new capital", "funded runway",
)
_PRE_ROUND_HINTS = (
    "current", "today", "remaining", "existing", "pre-round", "pre round", "before the round",
    "cash on hand", "left", "as of",
)
_PRICE_RE = re.compile(
    rf"{MONEY}\s*(?:per|/|a)\s*(?:acre|seat|user|unit|device|site|location|month|year|"
    rf"transaction|licen[cs]e|account|vehicle|bed|patient|store|farm|hectare|employee)\b",
    re.I,
)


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
            if pattern.requires is not None and not pattern.requires.search(line):
                continue
            if pattern.excludes is not None and pattern.excludes.search(line):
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


def _titled(deck: DeckDocument, hints: Iterable[str]) -> list[Slide]:
    """Slides whose title contains any of ``hints``."""
    hints = [h.lower() for h in hints]
    return [s for s in deck.slides if s.title and any(h in s.title.lower() for h in hints)]


def _body_lines(slide: Slide) -> list[str]:
    """Slide lines without the title line."""
    lines = clean_lines(slide.text)
    if slide.title and lines and lines[0].strip() == slide.title.strip():
        lines = lines[1:]
    return lines


def _field(value: str, slide: Slide, evidence: str, status: EvidenceStatus,
           confidence: float, method: str = "keyword") -> EvidenceField:
    if any(b.kind == "vision" for b in slide.blocks):
        confidence = min(confidence, 0.55)
    return EvidenceField(
        value=value,
        status=status,
        source=slide.label,
        evidence=truncate(evidence, 400),
        confidence=confidence,
        method=method,
    )


def _head(line: str) -> str:
    """The leading clause of a line: 'Maria Lopez, CEO - 11 years...' -> 'Maria Lopez, CEO'."""
    return re.split(r"\s+[-–—|]\s+|:\s+|\s*\(", line, maxsplit=1)[0].strip(" ,;")


def _extract_team(deck: DeckDocument) -> EvidenceField | None:
    """Every named person with a role, not just the first (usually the CEO)."""
    slides = _titled(deck, _TEAM_TITLES) or list(deck.slides)
    for slide in slides:
        lines = [l for l in _body_lines(slide) if _ROLE_RE.search(l) and len(l) <= 220]
        if not lines:
            continue
        people: list[str] = []
        for line in lines:
            head = _head(line)
            if not _ROLE_RE.search(head):
                # "CEO: Maria Lopez" or "Maria Lopez - CEO": keep both halves.
                head = truncate(line, 70)
            people.append(truncate(head, 70))
        # More people may sit on a separate advisors/board slide.
        for extra in slides:
            if extra is slide or not extra.title:
                continue
            if any(h in extra.title.lower() for h in ("advisor", "adviser", "board")):
                for line in _body_lines(extra):
                    if _ROLE_RE.search(line) or len(line.split()) <= 6:
                        people.append(truncate(_head(line), 70))
        return _field(
            truncate("; ".join(dict.fromkeys(people)), 320),
            slide,
            " | ".join(lines),
            EvidenceStatus.STATED_FACT,
            0.75,
        )
    return None


def _extract_competitors(deck: DeckDocument) -> EvidenceField | None:
    for slide in _titled(deck, _COMPETITION_TITLES):
        lines = _body_lines(slide)
        named = [
            _head(l)
            for l in lines
            if not l.lower().startswith(("our ", "we ", "only ", "why ", "unlike"))
            and len(_head(l)) <= 60
        ]
        named = [n for n in named if n]
        if named:
            return _field(
                truncate("; ".join(named), 200), slide, " | ".join(lines),
                EvidenceStatus.STATED_FACT, 0.75,
            )
    return None


def _extract_differentiation(deck: DeckDocument) -> EvidenceField | None:
    keywords = [k.lower() for k in _DIFFERENTIATION_KEYWORDS]
    for slide in _titled(deck, _DIFFERENTIATION_TITLES):
        for line in _body_lines(slide):
            if any(k in line.lower() for k in keywords) and len(line) > 12:
                return _field(truncate(line, 160), slide, line, EvidenceStatus.UNVERIFIED_CLAIM, 0.6)
    return None


def _extract_exit(deck: DeckDocument) -> EvidenceField | None:
    for slide in _titled(deck, _EXIT_TITLES):
        lines = [l for l in _body_lines(slide) if len(l) > 12]
        if lines:
            return _field(
                truncate(lines[0], 160), slide, " | ".join(lines),
                EvidenceStatus.STATED_FACT, 0.75,
            )
    return None


def _extract_revenue_model(deck: DeckDocument) -> EvidenceField | None:
    """Prefer a priced line ('$4.25 per acre per year') over generic wording."""
    priced: list[tuple[Slide, str]] = []
    model_slides = _titled(deck, _MODEL_TITLES)
    for slide in model_slides + [s for s in deck.slides if s not in model_slides]:
        for line in _body_lines(slide):
            if _PRICE_RE.search(line):
                priced.append((slide, line))
    if priced:
        slide, line = priced[0]
        return _field(truncate(line, 140), slide, line, EvidenceStatus.STATED_FACT, 0.85, "regex")
    for slide in model_slides:
        lines = _body_lines(slide)
        if lines:
            return _field(truncate(lines[0], 140), slide, lines[0], EvidenceStatus.STATED_FACT, 0.7)
    return None


def _classify_runway(clause: str, line: str, slide: Slide) -> str:
    """'post', 'pre' or 'unknown' for one runway mention."""
    for text in (clause.lower(), line.lower()):
        post = any(h in text for h in _POST_ROUND_HINTS)
        pre = any(h in text for h in _PRE_ROUND_HINTS)
        if post and not pre:
            return "post"
        if pre and not post:
            return "pre"
    title = (slide.title or "").lower()
    if any(h in title for h in _ASK_TITLES):
        return "post"
    return "unknown"


def _extract_runways(deck: DeckDocument) -> dict[str, EvidenceField]:
    """Separate the runway the round buys from the runway the company has today.

    Decks routinely state both ("Current runway: 9 months" on the financials,
    "provides 24 months of runway" on the ask). Treating the first one found as
    the round's runway produced statements like "$3.0M is stated to provide 9
    months".
    """
    found: dict[str, tuple[str, Slide, str]] = {}
    unknown: tuple[str, Slide, str] | None = None
    for slide in deck.slides:
        for line in clean_lines(slide.text):
            low = line.lower()
            if "runway" not in low and not (
                "month" in low and any(h in low for h in ("provides", "extends", "lasts"))
            ):
                continue
            for clause in re.split(r"[;,]|\s[-–—]\s|\.\s", line):
                match = _MONTHS_RE.search(clause)
                if not match:
                    continue
                kind = _classify_runway(clause, line, slide)
                months = normalize_whitespace(match.group(1))
                if kind == "unknown":
                    unknown = unknown or (months, slide, line)
                    continue
                key = "runway" if kind == "post" else "current_runway"
                found.setdefault(key, (months, slide, line))
    if "runway" not in found and unknown is not None:
        found["runway"] = unknown
    out: dict[str, EvidenceField] = {}
    for key, (months, slide, line) in found.items():
        out[key] = _field(months, slide, line, EvidenceStatus.STATED_FACT, 0.85, "regex")
    return out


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
    fields.update(_extract_runways(deck))

    # Topic slides beat incidental keyword hits: a "Competition" slide *is* the
    # competitive landscape even if no line on it says "competitor".
    for field_name, extractor in (
        ("team_summary", _extract_team),
        ("competitors", _extract_competitors),
        ("differentiation", _extract_differentiation),
        ("exit_strategy", _extract_exit),
    ):
        value = extractor(deck)
        if value is not None and (field_name not in fields or field_name == "team_summary"):
            fields[field_name] = value

    priced_model = _extract_revenue_model(deck)
    current_model = fields.get("revenue_model")
    if priced_model is not None and (
        not isinstance(current_model, EvidenceField)
        or not _PRICE_RE.search(str(current_model.value))
    ):
        fields["revenue_model"] = priced_model

    for field_name, keywords, status, confidence, hints in (
        ("competitors", _COMPETITOR_KEYWORDS, EvidenceStatus.STATED_FACT, 0.6, _COMPETITION_TITLES),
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
