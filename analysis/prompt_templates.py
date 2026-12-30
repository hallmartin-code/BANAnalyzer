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
    "use_of_proceeds", "runway", "current_runway", "monthly_burn", "lead_investor",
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


def analysis_schema() -> dict[str, Any]:
    """The analytical sections of the contract (everything except evidence fields)."""
    return {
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


def output_schema() -> dict[str, Any]:
    """The JSON contract handed to the model (also used in tests).

    The analytical sections come *before* the long run of evidence objects. If an
    answer is ever cut short, what is lost is evidence the deterministic parser
    can backfill -- not the scores, risks and questions only the model writes.
    """
    return {
        "company_name": "string",
        "tagline": "string or null",
        "investment_thesis": "50-75 words, analytical not promotional (MANDATORY)",
        **analysis_schema(),
        **{name: _evidence_shape() for name in EVIDENCE_FIELDS},
        "maturity": {name: _evidence_shape() for name in MATURITY_FIELDS},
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

FIELD RULES
- "runway" is the runway the round being raised provides (post-round). "current_runway"
  is the runway the company has today, before the round. Never report one as the other.
- "monthly_burn" is the monthly cash burn the deck states. Do not compute runway from it;
  the application does that arithmetic itself. Quote the deck's runway figure only.
- "growth" is growth of THIS company's revenue, customers or usage. A market, price or
  cost trend ("fertilizer prices up 40% since 2021") is never "growth".
- "lead_investor" quotes what the deck says about a lead (e.g. "Lead investor being
  finalized"). Never write "no lead" when the deck says a lead is being finalized, in
  negotiation, or committed; use the deck's wording in concerns, risks and deal killers.
- "team_summary" names every person the deck presents - founders, executives, other
  key hires and advisors - each with their role, e.g. "Jane Doe (CEO); John Roe (CTO);
  Dr. Ann Poe (Advisor)". Do not stop at the CEO.
- "competitors", "differentiation", "exit_strategy" and "named_acquirers": if the deck
  has a slide on the topic, report what it says. "Not stated" means the deck is silent.
- "revenue_model" includes pricing when the deck states it (e.g. "$X per unit per year
  subscription").
- A TAM shown as a calculation (units x price) has a stated methodology; say so.
- Write money with its currency symbol exactly as the deck does ("$640,000", "$4.25").
- Ask questions and name risks that fit THIS deck. Do not ask about LOIs, pilots or
  any other item the deck does not mention.

OUTPUT
- Return JSON only. No prose, no markdown fence.
- Every field in the schema must be present, in schema order: the analytical sections
  ("investment_thesis", "scores", "ban_criteria", "strengths", "concerns",
  "deal_killers", "investor_questions", "risks", "next_milestone",
  "round_sufficiency") come first, then the evidence objects.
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


REPAIR_INSTRUCTIONS = """An earlier analysis of the pitch deck below came back without these required sections: {missing}.

Return a SINGLE JSON object containing exactly those keys, filled in according to the schema and the evidence rules. Use only the deck. Return JSON only.

For context, the analysis already established:
{established}

SCHEMA (only the keys listed above are wanted)
{schema}
"""


def build_repair_prompt(missing: list[str], established: dict[str, str]) -> str:
    """Ask only for the sections a previous answer left out."""
    full = output_schema()
    wanted = {key: full[key] for key in missing if key in full}
    if "round_sufficiency" in missing and "round_sufficiency_rationale" in full:
        wanted["round_sufficiency_rationale"] = full["round_sufficiency_rationale"]
    facts = "\n".join(f"- {k}: {v}" for k, v in established.items()) or "- (nothing)"
    return REPAIR_INSTRUCTIONS.format(
        missing=", ".join(missing),
        established=facts,
        schema=json.dumps(wanted, indent=2),
    )


CORRECTION_PROMPT = """Your previous analysis failed schema validation with these errors:

{errors}

Return the corrected analysis as a single valid JSON object matching the schema. Change only \
what the errors require; do not add facts that were not in the deck.
"""
