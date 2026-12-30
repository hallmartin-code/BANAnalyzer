"""Rule-based BAN analysis used when no LLM is configured (and as a backstop).

Every judgement here is a function of what the deterministic parser found in the
deck.  The rules score *evidence*, so an absent fact lowers a score and produces
a concern or a question -- it never produces an invented value.
"""

from __future__ import annotations

import logging
import re
from typing import Callable

from models.deck import DeckDocument
from models.investment_report import (
    CriterionFit,
    EvidenceField,
    EvidenceStatus,
    FitRating,
    InvestmentReport,
    MaturityAssessment,
    Probability,
    Risk,
    RoundSufficiency,
    Score,
    ScoreCard,
    Severity,
)
from analysis.scoring import BAN_CRITERIA
from config import NOT_STATED
from utils.text_utils import contains_any, parse_money, truncate

logger = logging.getLogger(__name__)

_SECTION_HINTS: dict[str, tuple[str, ...]] = {
    "problem": ("problem", "pain", "why now", "challenge"),
    "solution": ("solution", "product", "how it works", "platform", "technology"),
    "market": ("market", "tam", "opportunity"),
    "traction": ("traction", "customers", "revenue", "results", "milestones"),
    "team": ("team", "founders", "leadership", "who we are"),
    "competition": ("competition", "competitive", "landscape"),
    "financials": ("financial", "projections", "model", "unit economics"),
    "ask": ("ask", "raise", "financing", "investment", "use of funds", "use of proceeds"),
    "exit": ("exit", "acquirers", "m&a", "liquidity"),
}


def _known(field: EvidenceField | None) -> bool:
    return bool(field and field.is_known)


def _val(field: EvidenceField | None) -> str:
    return field.value if _known(field) else NOT_STATED


def _cite(field: EvidenceField | None) -> str:
    if not _known(field):
        return ""
    return f" ({field.source})" if field.source else ""


def _sentence(text: str) -> str:
    """Upper-case the first character only.

    ``str.capitalize()`` also lower-cases everything after it, which turned deck
    quotes such as "ARR $640,000 at Nov 30" into "arr $640,000 at nov 30".
    """
    text = text.strip()
    return text[:1].upper() + text[1:] if text else text


def _bare(field: EvidenceField | None, *labels: str) -> str:
    """The value without a repeated label: '74% gross margin' -> '74%'."""
    text = _val(field)
    for label in labels:
        text = re.sub(rf"\s*\b{re.escape(label)}\b\s*$", "", text, flags=re.I)
        text = re.sub(rf"^\s*{re.escape(label)}\b\s*[:\-]?\s*", "", text, flags=re.I)
    return text.strip() or _val(field)


def _customer_phrase(field: EvidenceField | None) -> str:
    """'42' -> '42 customers'; '42 farms' stays '42 farms'."""
    text = _val(field)
    return text if re.search(r"[A-Za-z]", text) else f"{text} customers"


def _customer_count(field: EvidenceField | None) -> int | None:
    match = re.search(r"\d[\d,]*", _val(field)) if _known(field) else None
    return int(match.group(0).replace(",", "")) if match else None


#: A TAM line that shows its arithmetic ("310M acres x $4.25") has a methodology.
_TAM_METHOD_RE = re.compile(
    r"\d[\d,.]*\s*[A-Za-z]*\b[^\n]{0,40}?(?:\s[x×*]\s|\btimes\b|×)[^\n]{0,20}?\d"
    r"|bottom[- ]up|methodology|source:",
    re.I,
)


def tam_methodology(report: InvestmentReport, deck: DeckDocument | None = None) -> str | None:
    """The deck line showing how the TAM was built, if it shows one."""
    if not _known(report.tam):
        return None
    candidates = [report.tam.evidence or "", str(report.tam.value)]
    if deck is not None and report.tam.source:
        number = re.sub(r"\D", "", report.tam.source)
        slide = deck.slide(int(number)) if number else None
        if slide is not None:
            candidates.extend(slide.text.split("\n"))
    for text in candidates:
        if text and _TAM_METHOD_RE.search(text):
            return truncate(text.strip(), 120)
    return None


def _has_section(deck: DeckDocument | None, name: str) -> bool:
    return deck is not None and name in deck_sections(deck)


def deck_sections(deck: DeckDocument) -> set[str]:
    """Which standard pitch-deck sections appear as slide titles."""
    present: set[str] = set()
    for slide in deck.slides:
        haystack = f"{slide.title or ''} {slide.text[:160]}".lower()
        for section, hints in _SECTION_HINTS.items():
            if any(hint in haystack for hint in hints):
                present.add(section)
    return present


def _bounded(base: float, additions: list[tuple[bool, float]]) -> float:
    total = base + sum(points for condition, points in additions if condition)
    return max(0.0, min(10.0, round(total, 1)))


def _score(value: float, rationale: str) -> Score:
    return Score(score=value, rationale=truncate(rationale, 200))


def build_scores(report: InvestmentReport, deck: DeckDocument) -> ScoreCard:
    """Derive all fourteen category scores from extracted evidence."""
    sections = deck_sections(deck)
    team_text = (report.team_summary.value or "").lower()
    ip_text = (report.intellectual_property.value or "").lower()
    margin = _percent(report.gross_margin)

    team_evidence = f"{team_text} {(report.team_summary.evidence or '').lower()}"
    people = [p.strip() for p in _val(report.team_summary).split(";") if p.strip()]
    team = _bounded(
        1.0,
        [
            (_known(report.team_summary), 2.5),
            (contains_any(team_evidence, ("exit", "acquired", "ipo")), 1.5),
            (contains_any(team_evidence, ("phd", "dr.", "professor", "national lab", "years at",
                                          "years in", "former", "built")), 1.0),
            (contains_any(team_text, ("ceo", "founder", "co-founder")), 1.0),
            (contains_any(team_text, ("cto", "chief technology", "head of engineering")), 0.5),
            (contains_any(team_text, ("head of sales", "vp sales", "cro", "chief revenue",
                                      "coo", "cfo")), 0.5),
            (contains_any(team_text, ("advisor", "adviser", "board")), 0.5),
            (len(people) >= 3, 0.5),
            ("team" in sections, 0.5),
            (not _known(report.leadership_gaps), 0.5),
        ],
    )
    team_rationale = (
        f"{len(people)} people named{_cite(report.team_summary)}: "
        f"{truncate('; '.join(people), 160)}."
        if _known(report.team_summary)
        else "No founder or leadership detail is stated in the deck."
    )
    if _known(report.leadership_gaps):
        team_rationale += f" Open leadership gap noted{_cite(report.leadership_gaps)}."

    problem_solution = _bounded(
        2.0,
        [
            ("problem" in sections, 2.5),
            ("solution" in sections, 2.5),
            (_known(report.differentiation), 1.5),
            (deck.total_chars > 1200, 1.0),
        ],
    )

    market = _bounded(
        1.0,
        [
            (_known(report.tam), 3.0),
            (_known(report.sam), 2.0),
            (_known(report.som), 1.0),
            ("market" in sections, 1.0),
            (_known(report.growth), 0.5),
        ],
    )
    tam_method = tam_methodology(report, deck)
    market = _bounded(market, [(tam_method is not None, 1.0)])
    if _known(report.tam):
        market_rationale = f"TAM {_val(report.tam)}{_cite(report.tam)}"
        market_rationale += f"; SAM {_val(report.sam)}." if _known(report.sam) else "; no SAM stated."
        if tam_method:
            market_rationale += f" Built bottom-up: {tam_method}."
        elif report.tam.status is EvidenceStatus.UNVERIFIED_CLAIM:
            market_rationale += " TAM is asserted without a stated methodology."
    else:
        market_rationale = "No addressable market figure is stated in the deck."

    traction = _bounded(
        0.5,
        [
            (_known(report.revenue), 3.5),
            (_known(report.customers), 2.0),
            (_known(report.growth), 1.5),
            (_known(report.retention), 1.0),
            (_known(report.contracted_revenue), 0.5),
            (_known(report.pilots) or _known(report.letters_of_intent), 0.5),
        ],
    )
    traction_bits = [
        f"revenue {_val(report.revenue)}{_cite(report.revenue)}" if _known(report.revenue)
        else "no revenue stated",
        _customer_phrase(report.customers) if _known(report.customers)
        else "no customer count stated",
    ]
    if _known(report.growth):
        traction_bits.append(f"growth {_val(report.growth)}")
    if _known(report.pilots) or _known(report.letters_of_intent):
        traction_bits.append("pilots/LOIs counted separately from revenue")
    traction_rationale = _sentence("; ".join(traction_bits)) + "."

    business_model = _bounded(
        1.0,
        [
            (_known(report.revenue_model), 3.0),
            (contains_any(_val(report.revenue_model), ("$", "€", "£", " per ")), 1.0),
            (_known(report.gross_margin), 2.5),
            (_known(report.cac) and _known(report.ltv), 2.0),
            ("financials" in sections, 1.0),
        ],
    )

    scalability = _bounded(
        1.5,
        [
            (margin is not None and margin >= 70, 3.0),
            (margin is not None and 40 <= margin < 70, 1.5),
            (contains_any(_val(report.revenue_model), ("saas", "subscription", "licens", "platform",
                                                       "per year", "per month", "annual")), 2.0),
            (_known(report.pipeline), 1.0),
            (_known(report.growth), 1.5),
            (_known(report.partnerships), 0.5),
        ],
    )

    differentiation = _bounded(
        1.0,
        [
            (_known(report.differentiation), 3.0),
            (_known(report.competitors), 2.0),
            (_known(report.intellectual_property), 1.5),
            ("competition" in sections or _known(report.competitors), 1.5),
        ],
    )

    defensibility = _bounded(
        0.5,
        [
            ("issued" in ip_text or "granted" in ip_text, 4.0),
            ("pending" in ip_text or "provisional" in ip_text, 2.0),
            ("proprietary" in ip_text or "trade secret" in ip_text, 1.5),
            (_known(report.retention), 1.0),
            (_known(report.partnerships), 0.5),
            (_known(report.differentiation), 1.0),
        ],
    )
    if _known(report.intellectual_property):
        defensibility_rationale = (
            f"IP position: {truncate(_val(report.intellectual_property), 90)}"
            f"{_cite(report.intellectual_property)}."
        )
    elif _known(report.differentiation):
        defensibility_rationale = (
            "No patents or trade secrets are disclosed; defensibility rests on the claimed "
            f"edge{_cite(report.differentiation)}."
        )
    else:
        defensibility_rationale = "No patents, trade secrets, or other defensibility evidence is stated."

    go_to_market = _bounded(
        1.0,
        [
            (_known(report.customers), 2.0),
            (_known(report.cac), 2.0),
            (_known(report.partnerships), 1.5),
            (_known(report.pipeline), 1.5),
            (_known(report.revenue_model), 1.0),
            ("traction" in sections, 1.0),
        ],
    )

    financial_credibility = _bounded(
        1.0,
        [
            (_known(report.revenue), 2.5),
            (_known(report.use_of_proceeds), 2.0),
            (_known(report.runway), 2.0),
            (_known(report.gross_margin), 1.5),
            (_known(report.capital_raised), 1.0),
        ],
    )

    financing_terms = _bounded(
        0.5,
        [
            (_known(report.raise_amount), 3.0),
            (_known(report.valuation), 2.5),
            (_known(report.security_type), 2.0),
            (_known(report.amount_committed), 1.5),
            (_known(report.use_of_proceeds), 1.0),
        ],
    )

    exit_potential = _bounded(
        1.0,
        [
            (_known(report.exit_strategy), 3.0),
            (_known(report.named_acquirers), 2.5),
            (_known(report.comparable_transactions), 2.5),
            ("exit" in sections or _known(report.exit_strategy), 1.0),
        ],
    )

    # Mission/ethics is neutral unless the deck itself raises a conflict.
    mission_ethics = _score(
        5.0,
        "No mission or ethics conflict is evident in the deck; alignment with the network's "
        "values is not explicitly addressed.",
    )

    expected_sections = set(_SECTION_HINTS)
    coverage = len(sections & expected_sections) / len(expected_sections)
    image_heavy = sum(1 for s in deck.slides if s.needs_visual_review)
    pitch_quality = _bounded(
        2.0,
        [
            (coverage >= 0.7, 3.0),
            (0.4 <= coverage < 0.7, 1.5),
            (8 <= deck.slide_count <= 25, 2.0),
            (image_heavy <= max(1, deck.slide_count // 5), 2.0),
            (deck.total_chars > 1500, 1.0),
        ],
    )

    return ScoreCard(
        team=_score(team, team_rationale),
        problem_solution=_score(
            problem_solution,
            "Problem and solution sections "
            + ("are both present in the deck." if {"problem", "solution"} <= sections
               else "are incompletely covered by the deck."),
        ),
        market=_score(market, market_rationale),
        traction=_score(traction, traction_rationale),
        business_model=_score(
            business_model,
            (f"Revenue model: {truncate(_val(report.revenue_model), 80)}{_cite(report.revenue_model)}"
             if _known(report.revenue_model) else "No revenue model or pricing is stated")
            + (f"; gross margin {_bare(report.gross_margin, 'gross margins', 'gross margin')}."
               if _known(report.gross_margin) else "; gross margin not stated."),
        ),
        scalability=_score(scalability, _scalability_rationale(report, margin)),
        differentiation=_score(
            differentiation,
            (f"Competitors named{_cite(report.competitors)}: "
             f"{truncate(_val(report.competitors), 60)}"
             if _known(report.competitors) else "No competitors named")
            + (f"; claimed edge: {truncate(_bare(report.differentiation, 'our edge'), 70)}."
               if _known(report.differentiation) else "; no differentiation stated."),
        ),
        defensibility=_score(defensibility, defensibility_rationale),
        go_to_market=_score(
            go_to_market,
            "Acquisition evidence: " + _facts(
                ("CAC", report.cac), ("pipeline", report.pipeline),
                ("partnerships", report.partnerships), ("customers", report.customers),
            ),
        ),
        financial_credibility=_score(
            financial_credibility,
            _sentence(_facts(
                ("runway from the round", report.runway), ("revenue", report.revenue),
                ("gross margin", report.gross_margin),
            )).rstrip(".") + "; use of proceeds "
            + ("disclosed." if _known(report.use_of_proceeds) else "not disclosed."),
        ),
        financing_terms=_score(
            financing_terms,
            _sentence(_facts(
                ("raise", report.raise_amount), ("instrument", report.security_type),
                ("valuation", report.valuation), ("amount committed", report.amount_committed),
            )),
        ),
        exit_potential=_score(
            exit_potential,
            (f"Exit path{_cite(report.exit_strategy)}: {truncate(_val(report.exit_strategy), 90)}"
             if _known(report.exit_strategy) else "No exit path is stated")
            + (f"; comparable: {truncate(_val(report.comparable_transactions), 60)}."
               if _known(report.comparable_transactions) else "."),
        ),
        mission_ethics=mission_ethics,
        pitch_deck_quality=_score(
            pitch_quality,
            f"{deck.slide_count} slides covering {len(sections & expected_sections)} of "
            f"{len(expected_sections)} standard sections; {image_heavy} slide(s) are image-heavy.",
        ),
    )


def _facts(*pairs: tuple[str, EvidenceField]) -> str:
    """'CAC $84k, pipeline $6.2M; partnerships and customers not stated.'

    Builds a sentence from labelled fields without ever splicing the literal
    "Not stated" into the middle of prose ("model Not stated").
    """
    stated = [f"{label} {truncate(_val(field), 50)}" for label, field in pairs if _known(field)]
    missing = [label for label, field in pairs if not _known(field)]
    parts: list[str] = []
    if stated:
        parts.append(", ".join(stated))
    if missing:
        joined = missing[0] if len(missing) == 1 else ", ".join(missing[:-1]) + " and " + missing[-1]
        parts.append(f"{joined} not stated")
    return "; ".join(parts) + "."


def _scalability_rationale(report: InvestmentReport, margin: float | None) -> str:
    bits: list[str] = []
    if margin is not None:
        bits.append(f"{margin:g}% gross margin{_cite(report.gross_margin)}")
    if _known(report.revenue_model):
        bits.append(f"the stated model ({truncate(_val(report.revenue_model), 70)})")
    if _known(report.growth):
        bits.append(f"growth of {_val(report.growth)}")
    if not bits:
        return "Neither gross margin nor a revenue model is stated, so operating leverage is unknown."
    return "Operating leverage rests on " + ", ".join(bits) + "."


def _percent(field: EvidenceField) -> float | None:
    if not _known(field):
        return None
    match = re.search(r"\d{1,3}(?:\.\d+)?", str(field.value))
    return float(match.group(0)) if match else None


def build_criteria(report: InvestmentReport) -> list[CriterionFit]:
    """Rate the six core BAN criteria from the evidence gathered."""
    scores = report.scores

    def rate(value: float, evidence_present: bool) -> FitRating:
        if not evidence_present:
            return FitRating.INSUFFICIENT
        if value >= 7.0:
            return FitRating.STRONG
        if value >= 5.0:
            return FitRating.MODERATE
        return FitRating.WEAK

    pairs: list[tuple[str, FitRating, str]] = [
        (
            BAN_CRITERIA[0],
            rate(scores.team.score, _known(report.team_summary)),
            scores.team.rationale,
        ),
        (
            BAN_CRITERIA[1],
            rate(
                (scores.differentiation.score + scores.defensibility.score) / 2,
                _known(report.differentiation) or _known(report.intellectual_property),
            ),
            _moat_explanation(report, scores),
        ),
        (
            BAN_CRITERIA[2],
            rate(scores.traction.score, _known(report.revenue) or _known(report.customers)),
            scores.traction.rationale,
        ),
        (
            BAN_CRITERIA[3],
            rate(
                (scores.scalability.score + scores.business_model.score) / 2,
                _known(report.revenue_model),
            ),
            scores.scalability.rationale,
        ),
        (
            BAN_CRITERIA[4],
            rate(scores.exit_potential.score, _known(report.exit_strategy)),
            scores.exit_potential.rationale,
        ),
        (
            BAN_CRITERIA[5],
            FitRating.MODERATE,
            "No mission or ethics conflict is evident; the deck does not address alignment "
            "explicitly.",
        ),
    ]
    return [
        CriterionFit(criterion=name, rating=rating, explanation=truncate(explanation, 180))
        for name, rating, explanation in pairs
    ]


def _moat_explanation(report: InvestmentReport, scores: ScoreCard) -> str:
    """Criterion 2 covers differentiation *and* defensibility; explain both."""
    if not (_known(report.differentiation) or _known(report.competitors)):
        return scores.defensibility.rationale
    edge = (
        f"claimed edge{_cite(report.differentiation)}" if _known(report.differentiation)
        else "no stated edge"
    )
    rivals = (
        f"competitors named{_cite(report.competitors)}" if _known(report.competitors)
        else "no competitors named"
    )
    ip = (
        f"IP: {truncate(_val(report.intellectual_property), 60)}"
        if _known(report.intellectual_property)
        else "no patents or trade secrets disclosed"
    )
    return _sentence(f"{rivals} with a {edge}; {ip}.")


def build_maturity(report: InvestmentReport, deck: DeckDocument) -> MaturityAssessment:
    """Company-maturity read-out, derived only from what the deck evidences."""
    maturity = MaturityAssessment()
    maturity.company_stage = report.stage
    maturity.revenue_traction = report.revenue
    maturity.paying_customer_status = report.customers
    maturity.team_completeness = (
        report.leadership_gaps
        if _known(report.leadership_gaps)
        else EvidenceField.not_stated()
    )

    if _known(report.revenue):
        maturity.commercial_readiness = EvidenceField(
            value="Selling to paying customers",
            status=EvidenceStatus.ANALYTICAL_CONCLUSION,
            source=report.revenue.source,
            evidence=report.revenue.evidence,
            confidence=0.7,
            method="rules",
        )
        maturity.product_status = EvidenceField(
            value="Commercially deployed (revenue is being recognised)",
            status=EvidenceStatus.ANALYTICAL_CONCLUSION,
            source=report.revenue.source,
            confidence=0.65,
            method="rules",
        )
    elif _known(report.pilots):
        maturity.commercial_readiness = EvidenceField(
            value="Pilot stage; no revenue stated",
            status=EvidenceStatus.ANALYTICAL_CONCLUSION,
            source=report.pilots.source,
            evidence=report.pilots.evidence,
            confidence=0.6,
            method="rules",
        )

    if _known(report.customers) or _known(report.retention):
        maturity.customer_validation = (
            report.retention if _known(report.retention) else report.customers
        )

    for slide in deck.slides:
        low = slide.text.lower()
        if any(k in low for k in ("full-time", "full time", "founder salary", "personally invested")):
            maturity.founder_commitment = EvidenceField(
                value=truncate(slide.text.strip().split("\n")[0], 90),
                status=EvidenceStatus.STATED_FACT,
                source=slide.label,
                evidence=truncate(slide.text, 200),
                confidence=0.6,
                method="rules",
            )
            break

    return maturity


def build_strengths(report: InvestmentReport) -> list[str]:
    """Up to five evidence-backed reasons an investor could get interested."""
    candidates: list[tuple[float, str]] = []

    if _known(report.revenue):
        text = f"Revenue of {report.revenue.value} is stated{_cite(report.revenue)}"
        if _known(report.growth):
            text += f", growing {report.growth.value}"
        candidates.append((9.0, text + "."))
    if _known(report.customers):
        candidates.append(
            (8.0, f"{_sentence(_customer_phrase(report.customers))} are stated as customers"
                  f"{_cite(report.customers)}.")
        )
    if _known(report.intellectual_property):
        candidates.append(
            (7.5, f"{truncate(report.intellectual_property.value, 110)}{_cite(report.intellectual_property)}.")
        )
    if _known(report.gross_margin):
        candidates.append(
            (7.0, f"Gross margin of {_bare(report.gross_margin, 'gross margins', 'gross margin')} "
                  f"supports operating leverage{_cite(report.gross_margin)}.")
        )
    if _known(report.retention):
        candidates.append((6.8, f"{report.retention.value}{_cite(report.retention)}."))
    if _known(report.amount_committed):
        candidates.append(
            (6.5, f"{report.amount_committed.value} of the round is already committed"
                  f"{_cite(report.amount_committed)}.")
        )
    if _known(report.team_summary):
        candidates.append(
            (6.4, f"Named operating team: {truncate(report.team_summary.value, 100)}"
                  f"{_cite(report.team_summary)}.")
        )
    if _known(report.pipeline):
        candidates.append(
            (6.0, f"{report.pipeline.value} of pipeline is reported (not yet contracted)"
                  f"{_cite(report.pipeline)}.")
        )
    if _known(report.comparable_transactions):
        candidates.append(
            (5.5, f"Comparable transaction cited: {truncate(report.comparable_transactions.value, 100)}"
                  f"{_cite(report.comparable_transactions)}.")
        )
    if _known(report.tam):
        candidates.append(
            (5.0, f"Addressable market stated at {report.tam.value}{_cite(report.tam)}.")
        )

    candidates.sort(key=lambda pair: pair[0], reverse=True)
    strengths = [text for _, text in candidates[:5]]
    if not strengths:
        strengths.append(
            "No investment strength could be evidenced from the deck as submitted."
        )
    return strengths


def build_concerns(report: InvestmentReport, deck: DeckDocument | None = None) -> list[str]:
    """Up to five issues most likely to prevent an investment."""
    has_competition = _known(report.competitors) or _has_section(deck, "competition")
    has_exit = (
        _known(report.exit_strategy) or _known(report.named_acquirers) or _has_section(deck, "exit")
    )
    tam_unsupported = (
        _known(report.tam)
        and report.tam.status is EvidenceStatus.UNVERIFIED_CLAIM
        and tam_methodology(report, deck) is None
    )
    checks: list[tuple[float, bool, str]] = [
        (9.5, not _known(report.revenue), "No revenue figure is stated anywhere in the deck."),
        (9.0, not _known(report.customers), "No paying-customer count is stated."),
        (8.5, not _known(report.intellectual_property),
         "No IP, trade secret, or other defensibility position is disclosed."),
        (8.0, not _known(report.valuation),
         "No valuation or price is disclosed, so returns cannot be modelled."),
        (7.8, not _known(report.raise_amount), "The size of the round being raised is not stated."),
        (7.5, not _known(report.runway),
         "Runway from the proceeds is not stated, so milestone coverage cannot be checked."),
        (7.2, not _known(report.gross_margin),
         "Gross margin is not disclosed, leaving unit economics unverifiable."),
        (7.0, not _known(report.team_summary),
         "The founding team and its relevant experience are not described."),
        (6.8, _known(report.leadership_gaps),
         f"An open leadership gap is acknowledged{_cite(report.leadership_gaps)}."),
        (6.5, not has_exit, "No exit path or acquirer logic is presented."),
        (6.2, not has_competition,
         "Competition is not addressed, so relative positioning is unknown."),
        (6.0, _known(report.pipeline) and not _known(report.contracted_revenue),
         "Pipeline is presented without stating how much of it is contracted."),
        (5.8, not _known(report.use_of_proceeds), "Use of proceeds is not broken out."),
        (5.5, tam_unsupported,
         "The TAM figure is asserted without a stated methodology or source."),
        (5.4, not _known(report.named_acquirers) and not has_exit,
         "No specific acquirers are named, so the exit case rests on a category argument."),
        (5.2, not _known(report.comparable_transactions),
         "No comparable transactions are cited to support exit value."),
        (5.0, not _known(report.retention),
         "Retention or repeat-purchase evidence is absent, so revenue durability is unknown."),
        (4.8, not _known(report.sam) and tam_methodology(report, deck) is None,
         "Only a top-down market figure is given; no bottoms-up serviceable market is shown."),
        (4.6, not _known(report.cac) or not _known(report.ltv),
         "Customer acquisition cost and lifetime value are not both disclosed."),
        (4.4, not _known(report.amount_committed),
         "No commitments to date are disclosed, so round momentum is unknown."),
    ]
    concerns = [text for _, active, text in sorted(checks, key=lambda c: c[0], reverse=True) if active]
    if not concerns:
        concerns.append(
            "No material gap was identified in the deck; concerns must be tested in diligence."
        )
    return concerns[:5]


def build_deal_killers(report: InvestmentReport) -> list[str]:
    """At most three deal killers -- only where the deck genuinely supports one."""
    killers: list[str] = []
    if not _known(report.revenue) and not _known(report.customers) and not _known(report.pilots):
        killers.append(
            "No evidence of customer demand: no revenue, customers, or pilots are stated."
        )
    if (
        not _known(report.intellectual_property)
        and not _known(report.differentiation)
        and not _known(report.competitors)
        and report.scores.defensibility.score <= 2.0
    ):
        killers.append(
            "No defensibility disclosed: nothing in the deck prevents a funded competitor "
            "from copying the offering."
        )
    if _known(report.valuation) and _known(report.revenue):
        valuation = parse_money(str(report.valuation.value))
        revenue = parse_money(str(report.revenue.value))
        if valuation and revenue and revenue > 0 and valuation / revenue > 60:
            killers.append(
                f"Valuation of {report.valuation.value} is more than 60x stated revenue of "
                f"{report.revenue.value}."
            )
    if not _known(report.raise_amount) and not _known(report.valuation):
        killers.append("No financing terms are disclosed, so the deal cannot be evaluated.")
    return killers[:3]


def build_questions(report: InvestmentReport, deck: DeckDocument | None = None) -> list[str]:
    """Five company-specific unresolved questions, most decision-relevant first."""
    questions: list[tuple[float, str]] = []

    if _known(report.pipeline):
        questions.append(
            (9.5, f"What portion of the stated pipeline ({truncate(report.pipeline.value, 40)}) "
                  "is contracted versus non-binding?")
        )
    if _known(report.revenue) and not _known(report.customers):
        questions.append(
            (9.4, f"How many customers produce the {report.revenue.value} of revenue, and how "
                  "concentrated is it?")
        )
    if _known(report.revenue) and _known(report.customers):
        questions.append(
            (8.9, f"How is the {_val(report.revenue)} split across the "
                  f"{_customer_phrase(report.customers)}, and what share comes from the "
                  "largest accounts?")
        )
    if not _known(report.revenue):
        questions.append((9.3, "Is there any revenue today, and from how many paying customers?"))
    if _known(report.customers) and not _known(report.retention):
        questions.append(
            (8.8, f"What renewal and churn rates are seen across the "
                  f"{_customer_phrase(report.customers)}?")
        )
    if _known(report.raise_amount) and _known(report.runway):
        questions.append(
            (8.0, f"What burn rate does the {_val(report.runway)} of runway from the "
                  f"{report.raise_amount.value} assume, and what happens if the milestone slips?")
        )
    elif _known(report.raise_amount):
        questions.append(
            (8.6, f"What runway does the {report.raise_amount.value} provide, and which milestone "
                  "does it fund?")
        )
    else:
        questions.append((8.6, "How much is being raised, and what milestone does it fund?"))
    if not _known(report.valuation):
        questions.append((8.4, "What is the pre-money valuation and how was it derived?"))
    if _known(report.intellectual_property):
        questions.append(
            (8.2, "Who owns the underlying IP, and is any of it licensed from a third party?")
        )
    elif _known(report.competitors):
        rival = truncate(_val(report.competitors).split(";")[0], 40)
        questions.append(
            (8.3, f"What stops {rival} or another competitor from matching the offering, given "
                  "no patents are disclosed?")
        )
    else:
        questions.append(
            (8.3, "What prevents a well-funded competitor from replicating the product?")
        )
    if _known(report.gross_margin):
        questions.append(
            (7.6, f"What costs sit inside the "
                  f"{_bare(report.gross_margin, 'gross margins', 'gross margin')} gross margin, "
                  "and how does it change at scale?")
        )
    else:
        questions.append((7.8, "What are gross margins today and what drives them?"))
    # Only ask about the pre-revenue signals the deck actually reports.
    signals = [
        f"the {_val(report.pilots)}" if _known(report.pilots) else "",
        f"the {_val(report.letters_of_intent)}" if _known(report.letters_of_intent) else "",
    ]
    signals = [s for s in signals if s]
    if signals:
        questions.append(
            (7.5, f"What conversion has been observed from {' and '.join(signals)} into paid "
                  "contracts?")
        )
    if _known(report.leadership_gaps):
        questions.append(
            (7.4, "How will the open leadership role be filled, and by when?")
        )
    if not _known(report.exit_strategy) and not _known(report.named_acquirers):
        questions.append((7.0, "Which acquirers would buy this company, and on what evidence?"))
    elif _known(report.named_acquirers) and not _known(report.comparable_transactions):
        questions.append(
            (6.9, "Have any of the named acquirers bought companies like this, and at what "
                  "multiples?")
        )

    questions.sort(key=lambda pair: pair[0], reverse=True)
    seen: set[str] = set()
    ordered: list[str] = []
    for _, text in questions:
        if text not in seen:
            seen.add(text)
            ordered.append(text)
    return ordered[:5]


def build_risks(report: InvestmentReport, deck: DeckDocument | None = None) -> list[Risk]:
    """The five risks most likely to result in capital loss."""
    catalogue: list[tuple[float, Risk]] = []
    has_competition = _known(report.competitors) or _has_section(deck, "competition")
    has_exit = (
        _known(report.exit_strategy) or _known(report.named_acquirers) or _has_section(deck, "exit")
    )

    if not _known(report.revenue):
        catalogue.append((9.5, Risk(
            risk="Adoption risk: no revenue evidence in the deck",
            severity=Severity.HIGH,
            probability=Probability.UNKNOWN,
            evidence="No revenue, ARR, or booking figure appears anywhere in the deck.",
            mitigation="Not stated",
        )))
    if not _known(report.intellectual_property):
        edge = _known(report.differentiation) or has_competition
        catalogue.append((7.8 if edge else 9.0, Risk(
            risk="IP risk: no disclosed patents, filings, or trade secret position",
            severity=Severity.MEDIUM if edge else Severity.HIGH,
            probability=Probability.MEDIUM,
            evidence=(
                "The deck discloses no patents or trade secrets; defensibility rests on the "
                f"claimed edge{_cite(report.differentiation)}."
                if edge else "The deck contains no IP or defensibility slide."
            ),
            mitigation=(
                truncate(_val(report.differentiation), 120)
                if _known(report.differentiation) else "Not stated"
            ),
        )))
    if not _known(report.runway):
        catalogue.append((8.5, Risk(
            risk="Financing risk: runway from this round is not disclosed",
            severity=Severity.HIGH,
            probability=Probability.MEDIUM,
            evidence=(
                f"Only pre-round runway is stated ({_val(report.current_runway)}"
                f"{_cite(report.current_runway)}); the deck does not say how long the round lasts."
                if _known(report.current_runway)
                else "No runway or burn figure is stated alongside the raise."
            ),
            mitigation="Not stated",
        )))
    elif _known(report.current_runway):
        catalogue.append((7.6, Risk(
            risk="Timing risk: the round must close before existing cash runs out",
            severity=Severity.MEDIUM,
            probability=Probability.MEDIUM,
            evidence=f"Pre-round runway is {_val(report.current_runway)}"
                     f"{_cite(report.current_runway)}; the round is stated to provide "
                     f"{_val(report.runway)}{_cite(report.runway)}.",
            mitigation="Not stated",
        )))
    if _known(report.leadership_gaps):
        catalogue.append((8.2, Risk(
            risk="Team execution risk: an unfilled leadership role sits on the critical path",
            severity=Severity.MEDIUM,
            probability=Probability.MEDIUM,
            evidence=truncate(report.leadership_gaps.evidence or report.leadership_gaps.value or "", 160),
            mitigation="Not stated",
        )))
    if _known(report.pipeline) and not _known(report.contracted_revenue):
        catalogue.append((8.0, Risk(
            risk="Concentration and conversion risk: pipeline is not shown as contracted",
            severity=Severity.MEDIUM,
            probability=Probability.MEDIUM,
            evidence=truncate(report.pipeline.evidence or str(report.pipeline.value), 160),
            mitigation="Not stated",
        )))
    if not has_competition:
        catalogue.append((7.5, Risk(
            risk="Competitive risk: the deck does not identify competitors or alternatives",
            severity=Severity.MEDIUM,
            probability=Probability.MEDIUM,
            evidence="No competitive landscape is presented.",
            mitigation="Not stated",
        )))
    if not has_exit:
        catalogue.append((7.2, Risk(
            risk="Exit risk: no acquirer logic or liquidity path is presented",
            severity=Severity.MEDIUM,
            probability=Probability.MEDIUM,
            evidence="The deck contains no exit or M&A discussion.",
            mitigation="Not stated",
        )))
    if not _known(report.gross_margin):
        catalogue.append((7.0, Risk(
            risk="Unit economics risk: gross margin is undisclosed",
            severity=Severity.MEDIUM,
            probability=Probability.UNKNOWN,
            evidence="No margin figure appears in the deck.",
            mitigation="Not stated",
        )))
    if _known(report.security_type) and "note" in str(report.security_type.value).lower():
        catalogue.append((6.8, Risk(
            risk="Deal structure risk: convertible instrument terms may dilute or block the round",
            severity=Severity.MEDIUM,
            probability=Probability.UNKNOWN,
            evidence=truncate(report.security_type.evidence or str(report.security_type.value), 160),
            mitigation="Not stated",
        )))

    if not _known(report.comparable_transactions) and not has_exit:
        catalogue.append((6.5, Risk(
            risk="Exit valuation risk: no comparable transactions support the return case",
            severity=Severity.MEDIUM,
            probability=Probability.UNKNOWN,
            evidence="The deck cites no comparable exits or named acquirers.",
            mitigation="Not stated",
        )))
    count = _customer_count(report.customers)
    if count is not None and count <= 10:
        catalogue.append((6.6, Risk(
            risk=f"Customer concentration risk: revenue depends on "
                 f"{_customer_phrase(report.customers)}",
            severity=Severity.MEDIUM,
            probability=Probability.MEDIUM,
            evidence=f"The deck states {_customer_phrase(report.customers)}"
                     f"{_cite(report.customers)}; losing one account would move revenue materially.",
            mitigation="Not stated",
        )))
    elif _known(report.customers):
        catalogue.append((5.2, Risk(
            risk="Revenue mix risk: concentration across customers is not disclosed",
            severity=Severity.LOW,
            probability=Probability.UNKNOWN,
            evidence=f"The deck states {_customer_phrase(report.customers)}"
                     f"{_cite(report.customers)} but not how revenue is distributed among them.",
            mitigation="Not stated",
        )))
    if _known(report.competitors):
        catalogue.append((6.2, Risk(
            risk="Competitive risk: named competitors could move into the same segment",
            severity=Severity.MEDIUM,
            probability=Probability.MEDIUM,
            evidence=f"The deck names {truncate(_val(report.competitors), 100)}"
                     f"{_cite(report.competitors)}.",
            mitigation=(
                truncate(_val(report.differentiation), 120)
                if _known(report.differentiation) else "Not stated"
            ),
        )))

    # Baseline risks that apply to any early-stage angel investment, so five
    # entries can always be produced without inventing company-specific facts.
    if not _known(report.competitors):
        catalogue.append((5.5, Risk(
            risk="Competitive response risk: incumbents may replicate the offering",
            severity=Severity.MEDIUM,
            probability=Probability.MEDIUM,
            evidence="The deck does not quantify switching costs or lock-in.",
            mitigation="Not stated",
        )))
    catalogue.append((5.0, Risk(
        risk="Execution risk: milestones depend on hiring and delivery not yet demonstrated",
        severity=Severity.MEDIUM,
        probability=Probability.MEDIUM,
        evidence="Assessed from the stage and plan described in the deck.",
        mitigation="Not stated",
    )))
    catalogue.append((4.5, Risk(
        risk="Follow-on financing risk: additional capital will likely be required",
        severity=Severity.MEDIUM,
        probability=Probability.MEDIUM,
        evidence=(
            f"The round is stated to provide {_val(report.runway)}{_cite(report.runway)}; the deck "
            "does not show it reaching profitability."
            if _known(report.runway)
            else "No statement in the deck indicates this round reaches profitability."
        ),
        mitigation="Not stated",
    )))

    catalogue.sort(key=lambda pair: pair[0], reverse=True)
    return [risk for _, risk in catalogue[:5]]


def build_milestone(report: InvestmentReport, deck: DeckDocument) -> tuple[str, RoundSufficiency, str]:
    """Next value-creation milestone and whether the round reaches it."""
    milestone = NOT_STATED
    for slide in deck.slides:
        for line in slide.text.split("\n"):
            low = line.lower()
            if any(k in low for k in ("milestone", "next 12 months", "with this round", "roadmap")):
                if len(line.strip()) > 25:
                    milestone = f"{truncate(line.strip(), 150)} ({slide.label})"
                    break
        if milestone != NOT_STATED:
            break

    if milestone == NOT_STATED and _known(report.use_of_proceeds):
        proceeds = str(report.use_of_proceeds.value)
        proceeds = re.sub(r"^use of (proceeds|funds)\s*[:\-]?\s*", "", proceeds, flags=re.I)
        milestone = (
            f"Not stated directly; implied by use of proceeds: {truncate(proceeds, 120)}"
            f"{_cite(report.use_of_proceeds)}"
        )

    if milestone == NOT_STATED:
        return (
            NOT_STATED,
            RoundSufficiency.UNCLEAR,
            "The deck does not state the milestone this round is meant to reach.",
        )
    current = (
        f" Runway before the round is {_val(report.current_runway)}"
        f"{_cite(report.current_runway)}."
        if _known(report.current_runway) else ""
    )
    if not _known(report.raise_amount):
        return (
            milestone,
            RoundSufficiency.UNCLEAR,
            "The round size is not stated, so milestone coverage cannot be verified." + current,
        )
    if not _known(report.runway):
        return (
            milestone,
            RoundSufficiency.UNCLEAR,
            f"The deck does not say how long the {report.raise_amount.value} round lasts, so "
            "milestone coverage cannot be verified." + current,
        )
    return (
        milestone,
        RoundSufficiency.UNCLEAR,
        f"The deck states the {report.raise_amount.value} round provides {_val(report.runway)} of "
        f"runway{_cite(report.runway)}, but does not show the burn plan that reaches the milestone "
        "within that time." + current,
    )


def build_thesis(report: InvestmentReport) -> str:
    """A 50-75 word analytical thesis built only from evidenced facts."""
    # Field values can be verbose (especially when they came from the model), so
    # each one is reduced to its headline clause before being spliced in.
    def short(field: EvidenceField, limit: int = 42) -> str:
        text = str(field.value)
        text = re.split(r"\s*[\(;—]|\s+-\s+", text, maxsplit=1)[0].strip(" ,;:")
        return truncate(text, limit)

    name = report.company_name
    industry = f" in {short(report.industry, 40)}" if _known(report.industry) else ""
    parts: list[str] = [f"{name}{industry} is raising {short(report.raise_amount, 20)}"]
    if _known(report.valuation):
        parts.append(f"at {short(report.valuation, 24)}")
    if _known(report.security_type):
        parts.append(f"via {short(report.security_type, 30)}")
    opening = " ".join(parts).rstrip(".") + "."

    if _known(report.revenue):
        traction = f"The deck evidences {short(report.revenue, 32)} of revenue"
        if _known(report.customers):
            traction += f" across {_customer_phrase(_short_field(report.customers, short))}"
        if _known(report.growth):
            traction += f", growing {short(report.growth, 30)}"
        traction += "."
    elif _known(report.customers):
        traction = (
            f"The deck evidences {_customer_phrase(_short_field(report.customers, short))} "
            "but no revenue."
        )
    else:
        traction = "The deck evidences no revenue and no paying-customer count."

    if _known(report.intellectual_property):
        moat = f"Defensibility rests on {short(report.intellectual_property, 70)}."
    elif _known(report.differentiation) or _known(report.competitors):
        moat = "No patents are disclosed; the edge over named competitors is a claimed one."
    else:
        moat = "No defensibility position is disclosed."
    gap_names = [
        label
        for label, known in (
            ("valuation", _known(report.valuation)),
            ("runway", _known(report.runway)),
            ("unit economics", _known(report.gross_margin)),
            ("exit path", _known(report.exit_strategy)),
        )
        if not known
    ]
    gaps = (
        f"Screening turns on the undisclosed {', '.join(gap_names[:3])}."
        if gap_names
        else "Screening turns on validating the disclosed figures in diligence."
    )
    market = (
        f"The deck sizes the opportunity at {short(report.tam, 20)}"
        + (f" with a {short(report.sam, 20)} serviceable slice"
           if _known(report.sam) and re.search(r"[$€£]", str(report.sam.value)) else "")
        + "."
        if _known(report.tam)
        else "The deck states no addressable market figure."
    )
    return _fit_word_range(" ".join([opening, traction, moat, market, gaps]))


def _short_field(field: EvidenceField, short: Callable[[EvidenceField, int], str]) -> EvidenceField:
    """A copy of ``field`` whose value is cut to its headline clause."""
    return field.model_copy(update={"value": short(field, 30)})


THESIS_MIN_WORDS = 50
THESIS_MAX_WORDS = 75


def _fit_word_range(text: str) -> str:
    """Keep the thesis inside the 50-75 word band the one-pager expects.

    Trimming happens at a sentence boundary so the thesis never ends mid-clause.
    """
    words = text.split()
    if len(words) > THESIS_MAX_WORDS:
        clipped = " ".join(words[:THESIS_MAX_WORDS])
        # Prefer to end on the last complete sentence within the budget.
        last_stop = max(clipped.rfind(". "), clipped.rfind(".\n"))
        if last_stop > 0 and len(clipped[: last_stop + 1].split()) >= THESIS_MIN_WORDS - 10:
            return clipped[: last_stop + 1].strip()
        clipped = clipped.rstrip(",;: ")
        return clipped if clipped.endswith(".") else clipped + "."
    if len(words) < THESIS_MIN_WORDS:
        filler = (
            " Remaining conviction depends on diligence into the items the deck leaves "
            "unstated."
        )
        text = text + filler
    return text


def analyse(report: InvestmentReport, deck: DeckDocument) -> InvestmentReport:
    """Populate every analytical section of ``report`` using the rule engine."""
    report.scores = build_scores(report, deck)
    report.ban_criteria = build_criteria(report)
    report.maturity = build_maturity(report, deck)
    report.strengths = build_strengths(report)
    report.concerns = build_concerns(report, deck)
    report.deal_killers = build_deal_killers(report)
    report.investor_questions = build_questions(report, deck)
    report.risks = build_risks(report, deck)
    milestone, sufficiency, rationale = build_milestone(report, deck)
    report.next_milestone = milestone
    report.round_sufficiency = sufficiency
    report.round_sufficiency_rationale = rationale
    report.investment_thesis = build_thesis(report)
    return report


#: Exported for tests that want to exercise individual rules.
RULE_BUILDERS: dict[str, Callable[..., object]] = {
    "scores": build_scores,
    "criteria": build_criteria,
    "strengths": build_strengths,
    "concerns": build_concerns,
    "deal_killers": build_deal_killers,
    "questions": build_questions,
    "risks": build_risks,
}
