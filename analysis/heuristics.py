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

    team = _bounded(
        1.0,
        [
            (_known(report.team_summary), 3.0),
            (contains_any(team_text, ("exit", "acquired", "ipo")), 2.0),
            (contains_any(team_text, ("phd", "professor", "national lab", "years at")), 1.5),
            (contains_any(team_text, ("ceo", "founder", "co-founder")), 1.0),
            ("team" in sections, 0.5),
            (not _known(report.leadership_gaps), 1.0),
        ],
    )
    team_rationale = (
        f"Team evidence: {truncate(_val(report.team_summary), 90)}{_cite(report.team_summary)}."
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
    market_rationale = (
        f"TAM {_val(report.tam)}{_cite(report.tam)}; SAM {_val(report.sam)}."
        if _known(report.tam)
        else "No addressable market figure is stated in the deck."
    )
    if _known(report.tam) and report.tam.status is EvidenceStatus.UNVERIFIED_CLAIM:
        market_rationale += " TAM is asserted without a stated methodology."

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
        f"revenue {_val(report.revenue)}" if _known(report.revenue) else "no revenue stated",
        f"{_val(report.customers)} customers" if _known(report.customers) else "no customer count stated",
    ]
    if _known(report.pilots) or _known(report.letters_of_intent):
        traction_bits.append("pilots/LOIs counted separately from revenue")
    traction_rationale = "; ".join(traction_bits).capitalize() + "."

    business_model = _bounded(
        1.0,
        [
            (_known(report.revenue_model), 3.0),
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
            (contains_any(_val(report.revenue_model), ("saas", "subscription", "licens", "platform")), 2.0),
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
            ("competition" in sections, 1.5),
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
        ],
    )
    defensibility_rationale = (
        f"IP position: {truncate(_val(report.intellectual_property), 90)}"
        f"{_cite(report.intellectual_property)}."
        if _known(report.intellectual_property)
        else "No patents, trade secrets, or other defensibility evidence is stated."
    )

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
            ("exit" in sections, 1.0),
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
            f"Revenue model: {truncate(_val(report.revenue_model), 60)}; "
            f"gross margin: {_val(report.gross_margin)}.",
        ),
        scalability=_score(
            scalability,
            f"Margin profile {_val(report.gross_margin)} and model "
            f"{truncate(_val(report.revenue_model), 50)} determine operating leverage.",
        ),
        differentiation=_score(
            differentiation,
            f"Stated differentiation: {truncate(_val(report.differentiation), 90)}.",
        ),
        defensibility=_score(defensibility, defensibility_rationale),
        go_to_market=_score(
            go_to_market,
            f"Acquisition evidence: CAC {_val(report.cac)}, pipeline {_val(report.pipeline)}, "
            f"partnerships {truncate(_val(report.partnerships), 40)}.",
        ),
        financial_credibility=_score(
            financial_credibility,
            f"Runway {_val(report.runway)}; use of proceeds "
            + ("disclosed." if _known(report.use_of_proceeds) else "not disclosed."),
        ),
        financing_terms=_score(
            financing_terms,
            f"Raise {_val(report.raise_amount)} at {_val(report.valuation)} "
            f"via {_val(report.security_type)}.",
        ),
        exit_potential=_score(
            exit_potential,
            f"Exit path: {truncate(_val(report.exit_strategy), 90)}.",
        ),
        mission_ethics=mission_ethics,
        pitch_deck_quality=_score(
            pitch_quality,
            f"{deck.slide_count} slides covering {len(sections & expected_sections)} of "
            f"{len(expected_sections)} standard sections; {image_heavy} slide(s) are image-heavy.",
        ),
    )


def _percent(field: EvidenceField) -> float | None:
    if not _known(field):
        return None
    try:
        return float(str(field.value).replace("%", "").strip())
    except ValueError:
        return None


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
            scores.defensibility.rationale,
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
            (8.0, f"{report.customers.value} customers are claimed{_cite(report.customers)}.")
        )
    if _known(report.intellectual_property):
        candidates.append(
            (7.5, f"{truncate(report.intellectual_property.value, 110)}{_cite(report.intellectual_property)}.")
        )
    if _known(report.gross_margin):
        candidates.append(
            (7.0, f"Gross margin of {report.gross_margin.value} supports operating leverage"
                  f"{_cite(report.gross_margin)}.")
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


def build_concerns(report: InvestmentReport) -> list[str]:
    """Up to five issues most likely to prevent an investment."""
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
        (6.5, not _known(report.exit_strategy), "No exit path or acquirer logic is presented."),
        (6.2, not _known(report.competitors),
         "Competition is not addressed, so relative positioning is unknown."),
        (6.0, _known(report.pipeline) and not _known(report.contracted_revenue),
         "Pipeline is presented without stating how much of it is contracted."),
        (5.8, not _known(report.use_of_proceeds), "Use of proceeds is not broken out."),
        (5.5, _known(report.tam) and report.tam.status is EvidenceStatus.UNVERIFIED_CLAIM,
         "The TAM figure is asserted without a stated methodology or source."),
        (5.4, not _known(report.named_acquirers),
         "No specific acquirers are named, so the exit case rests on a category argument."),
        (5.2, not _known(report.comparable_transactions),
         "No comparable transactions are cited to support exit value."),
        (5.0, not _known(report.retention),
         "Retention or repeat-purchase evidence is absent, so revenue durability is unknown."),
        (4.8, not _known(report.sam),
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
    if not _known(report.intellectual_property) and report.scores.defensibility.score <= 2.0:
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


def build_questions(report: InvestmentReport) -> list[str]:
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
    if not _known(report.revenue):
        questions.append((9.3, "Is there any revenue today, and from how many paying customers?"))
    if _known(report.customers) and not _known(report.retention):
        questions.append(
            (8.8, f"What is retention and repeat purchase behaviour across the "
                  f"{report.customers.value} customers?")
        )
    if _known(report.raise_amount):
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
    else:
        questions.append(
            (8.3, "What prevents a well-funded competitor from replicating the product?")
        )
    if _known(report.gross_margin):
        questions.append(
            (7.6, f"What is included in the {report.gross_margin.value} gross margin, and how "
                  "does it change at scale?")
        )
    else:
        questions.append((7.8, "What are gross margins today and what drives them?"))
    if _known(report.pilots) or _known(report.letters_of_intent):
        questions.append(
            (7.5, "What conversion has been observed from pilots and LOIs into paid contracts?")
        )
    if _known(report.leadership_gaps):
        questions.append(
            (7.4, "How will the open leadership role be filled, and by when?")
        )
    if not _known(report.exit_strategy):
        questions.append((7.0, "Which acquirers would buy this company, and on what evidence?"))

    questions.sort(key=lambda pair: pair[0], reverse=True)
    seen: set[str] = set()
    ordered: list[str] = []
    for _, text in questions:
        if text not in seen:
            seen.add(text)
            ordered.append(text)
    return ordered[:5]


def build_risks(report: InvestmentReport) -> list[Risk]:
    """The five risks most likely to result in capital loss."""
    catalogue: list[tuple[float, Risk]] = []

    if not _known(report.revenue):
        catalogue.append((9.5, Risk(
            risk="Adoption risk: no revenue evidence in the deck",
            severity=Severity.HIGH,
            probability=Probability.UNKNOWN,
            evidence="No revenue, ARR, or booking figure appears anywhere in the deck.",
            mitigation="Not stated",
        )))
    if not _known(report.intellectual_property):
        catalogue.append((9.0, Risk(
            risk="IP risk: no disclosed patents, filings, or trade secret position",
            severity=Severity.HIGH,
            probability=Probability.MEDIUM,
            evidence="The deck contains no IP or defensibility slide.",
            mitigation="Not stated",
        )))
    if not _known(report.runway):
        catalogue.append((8.5, Risk(
            risk="Financing risk: runway from this round is not disclosed",
            severity=Severity.HIGH,
            probability=Probability.MEDIUM,
            evidence="No runway or burn figure is stated alongside the raise.",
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
    if not _known(report.competitors):
        catalogue.append((7.5, Risk(
            risk="Competitive risk: the deck does not identify competitors or alternatives",
            severity=Severity.MEDIUM,
            probability=Probability.MEDIUM,
            evidence="No competitive landscape is presented.",
            mitigation="Not stated",
        )))
    if not _known(report.exit_strategy):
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

    if not _known(report.comparable_transactions) and not _known(report.named_acquirers):
        catalogue.append((6.5, Risk(
            risk="Exit valuation risk: no comparable transactions support the return case",
            severity=Severity.MEDIUM,
            probability=Probability.UNKNOWN,
            evidence="The deck cites no comparable exits or named acquirers.",
            mitigation="Not stated",
        )))
    if _known(report.customers):
        catalogue.append((6.0, Risk(
            risk="Customer concentration risk: revenue is spread across few named accounts",
            severity=Severity.MEDIUM,
            probability=Probability.UNKNOWN,
            evidence=f"The deck states {report.customers.value} customers without disclosing "
                     "revenue concentration.",
            mitigation="Not stated",
        )))

    # Baseline risks that apply to any early-stage angel investment, so five
    # entries can always be produced without inventing company-specific facts.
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
        evidence="No statement in the deck indicates this round reaches profitability.",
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
    if not _known(report.runway) or not _known(report.raise_amount):
        return (
            milestone,
            RoundSufficiency.UNCLEAR,
            "Runway and round size are not both stated, so milestone coverage cannot be verified.",
        )
    return (
        milestone,
        RoundSufficiency.UNCLEAR,
        f"{report.raise_amount.value} is stated to provide {report.runway.value}, but the deck "
        "does not reconcile that runway against the milestone.",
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
            traction += f" across {short(report.customers, 30)} customers"
        if _known(report.growth):
            traction += f", growing {short(report.growth, 30)}"
        traction += "."
    elif _known(report.customers):
        traction = f"The deck evidences {short(report.customers, 30)} customers but no revenue."
    else:
        traction = "The deck evidences no revenue and no paying-customer count."

    moat = (
        f"Defensibility rests on {short(report.intellectual_property, 70)}."
        if _known(report.intellectual_property)
        else "No defensibility position is disclosed."
    )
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
        + (f" with a {short(report.sam, 20)} serviceable slice" if _known(report.sam) else "")
        + "."
        if _known(report.tam)
        else "The deck states no addressable market figure."
    )
    return _fit_word_range(" ".join([opening, traction, moat, market, gaps]))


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
    report.concerns = build_concerns(report)
    report.deal_killers = build_deal_killers(report)
    report.investor_questions = build_questions(report)
    report.risks = build_risks(report)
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
