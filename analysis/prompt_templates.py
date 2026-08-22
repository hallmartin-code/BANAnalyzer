"""Prompt templates for the BAN investment analysis.

The system prompt encodes the analytical posture the framework demands: a
skeptical angel investor writing for an investment committee, not a consultant
writing marketing copy.  The user prompt pins the exact JSON contract.
"""

from __future__ import annotations

import json
from typing import Any

from analysis.scoring import BAN_CRITERIA, WEIGHTS

SYSTEM_PROMPT = """You are a senior angel investor performing an initial screening for the \
Baylor Angel Network (BAN). You analyse pitch decks for an investment committee.

NON-NEGOTIABLE EVIDENCE RULES
1. Use ONLY facts supported by the pitch deck content supplied to you. You have no other \
knowledge of this company.
2. If a decision-relevant fact is absent, output the exact string "Not stated" and status \
"NOT_STATED". Never substitute an industry average, a typical benchmark, or a plausible guess.
3. Never invent: revenue, customers, partnerships, contracts, market data, funding terms, \
valuation, patents, clinical results, regulatory approvals, management experience, or exits.
4. Classify every extracted field with one of:
   - STATED_FACT: printed in the deck; quote the supporting text.
   - ANALYTICAL_CONCLUSION: your inference from stated facts; say so in the evidence.
   - UNVERIFIED_CLAIM: the company asserts it but offers no source or proof.
   - NOT_STATED: absent from the deck.
5. Every non-empty value must carry the slide it came from, formatted exactly "Slide N".
6. Quote evidence verbatim from the deck. Do not paraphrase a quote into something the deck \
does not say.

ANALYTICAL POSTURE
- Treat management projections as projections, never as results.
- Treat an LOI as an LOI, a pilot as a pilot, pipeline as pipeline. Never merge any of these \
into revenue or into a single "traction" number.
- Flag TAM claims that carry no methodology or source as UNVERIFIED_CLAIM.
- Identify the risks most likely to cause a total loss of invested capital.
- Assess whether an angel-scale return (roughly 10x over 5-8 years) is plausible on the terms \
disclosed.
- Assess whether this round actually funds a milestone that materially re-rates the company, \
and whether further financing will probably be required.
- Analyse. Do not promote. Where the deck is thin, say the deck is thin.
"""

#: Field names the model must populate as evidence objects.
EVIDENCE_FIELDS: tuple[str, ...] = (
    "industry", "stage", "headquarters", "founded",
    "raise_amount", "valuation", "security_type", "amount_committed", "capital_raised",
    "use_of_proceeds", "runway",
    "revenue", "growth", "customers", "contracted_revenue", "pipeline", "pilots",
    "letters_of_intent", "partnerships", "retention",
    "tam", "sam", "som", "revenue_model", "gross_margin", "cac", "ltv",
    "competitors", "differentiation", "intellectual_property",
    "team_summary", "leadership_gaps",
    "exit_strategy", "named_acquirers", "comparable_transactions",
)

MATURITY_FIELDS: tuple[str, ...] = (
    "company_stage", "product_status", "proof_of_concept", "commercial_readiness",
    "paying_customer_status", "revenue_traction", "customer_validation",
    "founder_commitment", "organizational_maturity", "team_completeness",
    "founder_dependency",
)


def _evidence_shape() -> dict[str, Any]:
    return {
        "value": "string or null",
        "status": "STATED_FACT | ANALYTICAL_CONCLUSION | UNVERIFIED_CLAIM | NOT_STATED",
        "source": "Slide N or null",
        "evidence": "verbatim supporting text or null",
        "confidence": "HIGH | MEDIUM | LOW",
    }


def output_schema() -> dict[str, Any]:
    """The JSON contract handed to the model (also used in tests)."""
    return {
        "company_name": "string",
        "tagline": "string or null",
        "investment_thesis": "50-75 words, analytical not promotional (MANDATORY)",
        **{name: _evidence_shape() for name in EVIDENCE_FIELDS},
        "maturity": {name: _evidence_shape() for name in MATURITY_FIELDS},
        "scores": {
            name: {"score": "number 0-10", "rationale": "one sentence"}
            for name in WEIGHTS
        },
        "ban_criteria": [
            {
                "criterion": "one of the six BAN criteria, verbatim",
                "rating": "STRONG FIT | MODERATE FIT | WEAK FIT | INSUFFICIENT INFORMATION",
                "explanation": "one sentence",
            }
        ],
        "strengths": ["up to 5 one-sentence reasons an investor could get interested"],
        "concerns": ["up to 5 one-sentence issues most likely to prevent investment"],
        "deal_killers": [
            "up to 3 deal killers supported by the deck; empty list if none are supported"
        ],
        "investor_questions": [
            "exactly 5 company-specific unresolved questions whose answers could change the decision"
        ],
        "risks": [
            {
                "risk": "one of the five risks most likely to cause capital loss",
                "severity": "HIGH | MEDIUM | LOW",
                "probability": "HIGH | MEDIUM | LOW | UNKNOWN",
                "evidence": "what in (or missing from) the deck supports this risk",
                "mitigation": "mitigation stated in the deck, or 'Not stated'",
            }
        ],
        "next_milestone": "the next value-creation milestone, or 'Not stated'",
        "round_sufficiency": "YES | NO | UNCLEAR",
        "round_sufficiency_rationale": "one sentence",
    }


ANALYSIS_INSTRUCTIONS = """Analyse the pitch deck below against the Baylor Angel Network \
investment criteria and return a SINGLE JSON object matching the schema exactly.

BAN CORE CRITERIA (assess all six, in this order):
{criteria}

SCORING (0-10 each, integers or one decimal). Score what the deck EVIDENCES, not what it \
asserts. A category with no supporting evidence scores low and its rationale must say the \
evidence is absent - do not award a middling score to be polite:
{categories}

ANCHORS ALREADY VERIFIED BY DETERMINISTIC EXTRACTION
These were located in the deck text by regular expression and are reliable. Reuse them where \
they are correct, correct them where the surrounding context shows they are wrong, and extend \
them with anything they missed:
{anchors}

OUTPUT
- Return JSON only. No prose, no markdown fence.
- Every field in the schema must be present. "investment_thesis" is mandatory and is
  easy to forget because the object is long - write it before the evidence fields.
- "risks" must contain exactly 5 entries; "investor_questions" exactly 5.
- "deal_killers" may be an empty list. Do not manufacture one to fill the section.

SCHEMA
{schema}
"""


def build_analysis_prompt(anchors: dict[str, str] | None = None) -> str:
    """Render the analysis instruction block."""
    criteria = "\n".join(f"- {c}" for c in BAN_CRITERIA)
    categories = "\n".join(f"- {name} (weight {weight:.2f})" for name, weight in WEIGHTS.items())
    anchor_text = (
        "\n".join(f"- {k}: {v}" for k, v in sorted(anchors.items()))
        if anchors
        else "- (deterministic extraction found no anchors; rely on the deck text)"
    )
    return ANALYSIS_INSTRUCTIONS.format(
        criteria=criteria,
        categories=categories,
        anchors=anchor_text,
        schema=json.dumps(output_schema(), indent=2),
    )


CORRECTION_PROMPT = """Your previous analysis failed schema validation with these errors:

{errors}

Return the corrected analysis as a single valid JSON object matching the schema. Change only \
what the errors require; do not add facts that were not in the deck.
"""
