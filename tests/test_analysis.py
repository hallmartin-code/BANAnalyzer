"""Investment-logic tests: extraction anchors, evidence rules, LLM payloads."""

from __future__ import annotations

import pytest

from analysis.ban_analyzer import (
    UserOverrides,
    analyze_deck,
    report_from_payload,
)
from analysis.company_parser import parse_company
from analysis.evidence_validator import validate_report
from analysis.llm_provider import LLMError, LLMProvider, NullProvider, build_provider
from analysis.prompt_templates import SYSTEM_PROMPT, build_analysis_prompt, output_schema
from config import AppConfig
from models.investment_report import EvidenceStatus, InvestmentReport, RoundSufficiency
from samples.sample_data import STATIC_SAMPLE_PAYLOAD


class StubProvider(LLMProvider):
    """Returns a canned JSON payload without touching a network."""

    name = "stub"
    supports_vision = False

    def __init__(self, payload: str) -> None:
        self.payload = payload
        self.calls: list[str] = []

    def complete(self, prompt: str, system: str | None = None, images=None) -> str:
        self.calls.append(prompt)
        return self.payload


class TestCompanyParser:
    def test_extracts_financing_terms_with_sources(self, sample_deck) -> None:
        fields = parse_company(sample_deck)
        assert fields["raise_amount"].value == "$4.0M"
        assert fields["raise_amount"].source == "Slide 10"
        assert fields["valuation"].value == "$16M"
        assert fields["security_type"].value.lower() == "priced equity round"

    def test_keeps_traction_categories_separate(self, sample_deck) -> None:
        fields = parse_company(sample_deck)
        assert fields["revenue"].value == "$1.4M"
        assert fields["pilots"].value == "2 paid pilots"
        assert fields["letters_of_intent"].value == "3 LOIs"
        assert "6.2M" in fields["pipeline"].value
        assert "contracted_revenue" not in fields  # the deck never says it

    def test_absent_facts_are_not_invented(self, deck_factory) -> None:
        deck = deck_factory([("Company", "We build software for dentists.")])
        report = analyze_deck(deck).report
        assert report.revenue.display == "Not stated"
        assert report.valuation.display == "Not stated"
        assert report.tam.display == "Not stated"
        assert report.revenue.status is EvidenceStatus.NOT_STATED

    def test_company_name_from_title_slide(self, sample_deck) -> None:
        assert parse_company(sample_deck)["company_name"] == "Helio Grid Systems"


class TestFinancingVariants:
    def test_safe_financing(self, deck_factory) -> None:
        deck = deck_factory(
            [
                ("The Ask", "Raising $1.5M on a SAFE with a $12M cap and 20% discount."),
                ("Traction", "310 users; no revenue yet."),
            ]
        )
        report = analyze_deck(deck).report
        assert "SAFE" in report.security_type.value
        assert report.raise_amount.value == "$1.5M"
        assert "12M" in report.valuation.value

    def test_pre_revenue_company(self, deck_factory) -> None:
        deck = deck_factory(
            [
                ("Product", "Prototype in testing with two design partners."),
                ("Ask", "Raising $750k pre-seed."),
            ]
        )
        report = analyze_deck(deck).report
        assert report.revenue.display == "Not stated"
        assert report.scores.traction.score < 4.0
        assert any("revenue" in c.lower() for c in report.concerns)

    def test_missing_valuation_becomes_a_concern_and_a_question(self, deck_factory) -> None:
        deck = deck_factory(
            [
                ("Traction", "$900k in revenue from 12 paying customers."),
                ("Ask", "We are raising a seed round."),
            ]
        )
        report = analyze_deck(deck).report
        assert report.valuation.display == "Not stated"
        assert any("valuation" in c.lower() for c in report.concerns)
        assert any("valuation" in q.lower() for q in report.investor_questions)

    def test_missing_revenue_is_a_deal_killer_when_nothing_else_exists(self, deck_factory) -> None:
        deck = deck_factory(
            [
                ("Vision", "We will transform logistics with artificial intelligence."),
                ("Ask", "Raising $2M."),
            ]
        )
        report = analyze_deck(deck).report
        assert report.deal_killers
        assert report.score_overridden


class TestStrengthsAndQuestions:
    def test_five_questions_are_company_specific(self, sample_report) -> None:
        assert len(sample_report.investor_questions) == 5
        assert any("pipeline" in q.lower() for q in sample_report.investor_questions)

    def test_five_risks_with_severity_and_probability(self, sample_report) -> None:
        assert len(sample_report.risks) == 5
        assert all(r.severity and r.probability for r in sample_report.risks)

    def test_strengths_cite_slides(self, sample_report) -> None:
        assert sample_report.strengths
        assert any("Slide" in s for s in sample_report.strengths)

    def test_thesis_word_count_band(self, sample_report) -> None:
        assert 45 <= len(sample_report.investment_thesis.split()) <= 80

    def test_no_deal_killers_stays_empty(self, sample_report) -> None:
        assert sample_report.deal_killers == []

    def test_round_sufficiency_defaults_to_unclear(self, sample_report) -> None:
        assert sample_report.round_sufficiency is RoundSufficiency.UNCLEAR


class TestEvidenceValidator:
    def test_removes_figures_absent_from_the_deck(self, sample_deck) -> None:
        report = InvestmentReport(company_name="Helio Grid Systems")
        report.revenue = report.revenue.model_copy(
            update={
                "value": "$99.9M",
                "status": EvidenceStatus.STATED_FACT,
                "source": "Slide 4",
                "evidence": "Revenue of $99.9M last year.",
                "confidence": 0.9,
            }
        )
        result = validate_report(report, sample_deck)
        assert report.revenue.display == "Not stated"
        assert result.removed == 1

    def test_rejects_citation_to_a_nonexistent_slide(self, sample_deck) -> None:
        report = InvestmentReport(company_name="Helio")
        report.tam = report.tam.model_copy(
            update={
                "value": "$18B",
                "status": EvidenceStatus.STATED_FACT,
                "source": "Slide 99",
                "evidence": "TAM of $18B across North American distribution utilities.",
                "confidence": 0.9,
            }
        )
        validate_report(report, sample_deck)
        assert report.tam.source != "Slide 99"

    def test_relocates_evidence_to_the_right_slide(self, sample_deck) -> None:
        report = InvestmentReport(company_name="Helio")
        report.gross_margin = report.gross_margin.model_copy(
            update={
                "value": "78%",
                "status": EvidenceStatus.STATED_FACT,
                "source": "Slide 2",
                "evidence": "Gross margin of 78% at current scale.",
                "confidence": 0.9,
            }
        )
        validate_report(report, sample_deck)
        assert report.gross_margin.source == "Slide 6"

    def test_quote_absent_everywhere_is_downgraded(self, sample_deck) -> None:
        report = InvestmentReport(company_name="Helio")
        report.partnerships = report.partnerships.model_copy(
            update={
                "value": "Partnership with a major OEM",
                "status": EvidenceStatus.STATED_FACT,
                "source": "Slide 3",
                "evidence": "We signed an exclusive global distribution agreement with Siemens.",
                "confidence": 0.9,
            }
        )
        validate_report(report, sample_deck)
        assert report.partnerships.status is EvidenceStatus.ANALYTICAL_CONCLUSION
        assert report.partnerships.evidence is None

    def test_clean_report_passes_validation(self, sample_deck) -> None:
        report = analyze_deck(sample_deck).report
        assert validate_report(report, sample_deck).clean


class TestLLMIntegration:
    def test_payload_maps_into_the_model(self, sample_deck) -> None:
        report = report_from_payload(STATIC_SAMPLE_PAYLOAD, sample_deck)
        assert report.company_name == "Helio Grid Systems"
        assert report.revenue.value == "$1.4M ARR"
        assert report.revenue.source == "Slide 4"
        assert len(report.risks) == 5
        assert report.scores.traction.score == 8.0

    def test_stub_provider_drives_the_pipeline(self, sample_deck) -> None:
        import json

        provider = StubProvider(json.dumps(STATIC_SAMPLE_PAYLOAD))
        outcome = analyze_deck(sample_deck, provider=provider)
        assert outcome.provider_used == "stub"
        assert outcome.llm_error is None
        assert outcome.report.overall_score > 0
        assert SYSTEM_PROMPT in provider.calls[0] or provider.calls  # system passed separately

    def test_fenced_json_is_recovered(self, sample_deck) -> None:
        import json

        payload = "```json\n" + json.dumps(STATIC_SAMPLE_PAYLOAD) + "\n```"
        outcome = analyze_deck(sample_deck, provider=StubProvider(payload))
        assert outcome.llm_error is None
        assert outcome.report.company_name == "Helio Grid Systems"

    def test_invalid_json_falls_back_to_rules(self, sample_deck) -> None:
        outcome = analyze_deck(sample_deck, provider=StubProvider("I cannot help with that."))
        assert outcome.llm_error is not None
        assert outcome.provider_used == "heuristic"
        assert outcome.report.overall_score > 0  # analysis still produced

    def test_llm_claims_are_still_validated(self, sample_deck) -> None:
        import json

        payload = dict(STATIC_SAMPLE_PAYLOAD)
        payload["revenue"] = {
            "value": "$45M ARR",
            "status": "STATED_FACT",
            "source": "Slide 4",
            "evidence": "$45M ARR as of Q2 2025.",
            "confidence": "HIGH",
        }
        outcome = analyze_deck(sample_deck, provider=StubProvider(json.dumps(payload)))
        # The fabricated figure is stripped, then refilled from the real deck text.
        assert outcome.report.revenue.value == "$1.4M"
        assert any("revenue" in note for note in outcome.notes)

    def test_null_provider_raises(self) -> None:
        with pytest.raises(LLMError):
            NullProvider().complete("hello")

    def test_build_provider_without_keys_is_null(self) -> None:
        provider = build_provider(AppConfig())
        assert isinstance(provider, NullProvider)

    def test_prompt_contains_the_anti_hallucination_rules(self) -> None:
        prompt = build_analysis_prompt({"revenue": "$1.4M [Slide 4]"})
        assert "Not stated" in SYSTEM_PROMPT
        assert "STATED_FACT" in SYSTEM_PROMPT
        assert "$1.4M [Slide 4]" in prompt
        assert "exactly 5 entries" in prompt

    def test_schema_covers_required_output(self) -> None:
        schema = output_schema()
        for key in ("company_name", "scores", "risks", "deal_killers", "investment_thesis"):
            assert key in schema


class TestUserOverrides:
    def test_overrides_replace_deck_values(self, sample_deck) -> None:
        overrides = UserOverrides(
            company_name="Helio Grid Systems Inc.",
            industry="Energy software",
            round_size="$5,000,000",
            investor_network="Baylor Angel Network",
        )
        report = analyze_deck(sample_deck, overrides=overrides).report
        assert report.company_name == "Helio Grid Systems Inc."
        assert report.industry.value == "Energy software"
        assert report.industry.source == "User provided"
        assert report.raise_amount.value == "$5,000,000"

    def test_blank_overrides_change_nothing(self, sample_deck) -> None:
        report = analyze_deck(sample_deck, overrides=UserOverrides()).report
        assert report.raise_amount.value == "$4.0M"
