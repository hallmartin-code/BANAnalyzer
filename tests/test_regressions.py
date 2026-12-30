"""Regressions from a real screening run (December 2026).

The deck below reconstructs the facts of the deck that exposed the bugs: a
per-acre agricultural subscription business whose Competition (slide 8) and
Exit (slide 12) slides were ignored, whose pre-round runway was reported as the
round's runway, and whose report carried lower-cased quotes and dropped dollar
signs. Company and people names are invented.
"""

from __future__ import annotations

import pytest

from analysis.ban_analyzer import analyze_deck
from analysis.company_parser import parse_company
from analysis.llm_provider import LLMProvider, LLMTruncatedError
from models.investment_report import Recommendation

SLIDES: list[tuple[str, str]] = [
    ("Furrowline", "Soil-moisture analytics for dryland row-crop farms"),
    ("Problem", "Dryland farmers lose 18% of yield to mistimed planting decisions."),
    ("Solution", "Furrowline combines in-field sensors and satellite data into daily "
                 "planting recommendations."),
    ("Product", "Mobile app, field alerts and a season planner for each farm."),
    ("Traction", "ARR $640,000 at Nov 30, up from $210,000 a year earlier\n"
                 "42 farms under contract across Texas, Oklahoma and Kansas\n"
                 "151,000 acres enrolled"),
    ("Business Model", "Annual subscription priced at $4.25 per acre per year\n"
                       "Average farm: 3,600 acres, about $15,300 per year"),
    ("Market", "310M acres of US row crops x $4.25 per acre = $1.3B TAM\n"
               "SAM: 62M dryland acres in the Southern Plains"),
    ("Competition", "Climate FieldView - broad agronomy platform, no in-field moisture sensing\n"
                    "CropX - sensor hardware sold per probe, irrigated acres focus\n"
                    "Our edge: the only dryland-specific model, priced per acre with no "
                    "hardware cost to the farmer"),
    ("Team", "Maria Alvarez, CEO - 11 years in agronomy at a crop-inputs major\n"
             "Daniel Okafor, CTO - former remote-sensing lead at a satellite operator\n"
             "Jess Whitaker, Head of Sales - built a 30-person ag sales team\n"
             "Dr. Tom Reyes, Advisor - Professor of Soil Science"),
    ("Financials", "74% gross margin\nCurrent runway: 9 months\n2027 revenue: $1.4M projected"),
    ("The Ask", "Raising $3.0M seed round on a SAFE\n"
                "Use of funds: 50% sales, 30% product, 20% operations\n"
                "Provides 24 months of runway post-round\n"
                "Milestone: $2.5M ARR and 120 farms by end of 2028"),
    ("Exit", "Likely acquirers: Deere & Company, Corteva, Trimble, Bayer Crop Science\n"
             "Comparable: Granular acquired by DuPont for $300M in 2017"),
]


@pytest.fixture
def ag_deck(deck_factory):
    return deck_factory(SLIDES, name="furrowline.pdf")


@pytest.fixture
def ag_report(ag_deck):
    return analyze_deck(ag_deck).report


def _all_text(report) -> str:
    parts = [
        *report.strengths, *report.concerns, *report.deal_killers, *report.investor_questions,
        report.next_milestone, report.round_sufficiency_rationale, report.investment_thesis,
        *(f"{r.risk} {r.evidence} {r.mitigation}" for r in report.risks),
        *(s.rationale for s in report.scores.as_dict().values()),
        *(c.explanation for c in report.ban_criteria),
    ]
    return "\n".join(parts)


class TestTopicSlidesAreRead:
    def test_competition_slide_is_the_competitive_landscape(self, ag_deck) -> None:
        fields = parse_company(ag_deck)
        assert fields["competitors"].source == "Slide 8"
        assert "Climate FieldView" in fields["competitors"].value
        assert "CropX" in fields["competitors"].value
        assert "dryland" in fields["differentiation"].value

    def test_exit_slide_names_the_acquirers(self, ag_deck) -> None:
        fields = parse_company(ag_deck)
        assert fields["named_acquirers"].source == "Slide 12"
        assert "Deere" in fields["named_acquirers"].value
        assert fields["exit_strategy"].source == "Slide 12"

    def test_per_acre_pricing_is_the_revenue_model(self, ag_deck) -> None:
        fields = parse_company(ag_deck)
        assert "$4.25 per acre" in fields["revenue_model"].value
        assert fields["revenue_model"].source == "Slide 6"

    def test_every_team_member_is_captured(self, ag_deck) -> None:
        team = parse_company(ag_deck)["team_summary"].value
        for person in ("Maria Alvarez, CEO", "Daniel Okafor, CTO", "Head of Sales", "Advisor"):
            assert person in team


class TestRunway:
    def test_pre_and_post_round_runway_are_separated(self, ag_deck) -> None:
        fields = parse_company(ag_deck)
        assert fields["runway"].value == "24 months"
        assert fields["runway"].source == "Slide 11"
        assert fields["current_runway"].value == "9 months"
        assert fields["current_runway"].source == "Slide 10"

    def test_round_sufficiency_uses_the_post_round_runway(self, ag_report) -> None:
        text = ag_report.round_sufficiency_rationale
        assert "24 months" in text
        assert "provide 9 months" not in text
        assert "before the round is 9 months" in text


class TestNoFalseAbsences:
    @pytest.mark.parametrize("phrase", [
        "does not identify competitors",
        "Competition is not addressed",
        "no exit or M&A discussion",
        "No exit path",
        "No revenue model",
        "without a stated methodology",
        "LOI",
        "few named accounts",
    ])
    def test_phrase_absent(self, ag_report, phrase: str) -> None:
        assert phrase.lower() not in _all_text(ag_report).lower()

    def test_no_not_stated_inside_sentences(self, ag_report) -> None:
        # "Mitigation: Not stated" is a legitimate field value; "model Not stated"
        # spliced into a sentence is not.
        sentences = [s.rationale for s in ag_report.scores.as_dict().values()]
        sentences += [*ag_report.concerns, *ag_report.investor_questions,
                      ag_report.round_sufficiency_rationale]
        sentences += [r.evidence for r in ag_report.risks]
        assert not [t for t in sentences if "Not stated" in t]

    def test_customer_count_is_read(self, ag_report) -> None:
        assert ag_report.customers.value == "42 farms"

    def test_tam_methodology_is_recognised(self, ag_report) -> None:
        assert "310M acres" in ag_report.scores.market.rationale

    def test_scores_reflect_the_evidence(self, ag_report) -> None:
        s = ag_report.scores
        assert s.differentiation.score >= 7.0
        assert s.exit_potential.score >= 7.0
        assert s.business_model.score >= 7.0
        assert s.scalability.score >= 5.0

    def test_missing_patents_alone_do_not_cap_the_verdict(self, ag_report) -> None:
        assert not any("defensibility" in r.lower() for r in ag_report.override_reasons)
        assert ag_report.recommendation is not Recommendation.PASS


class TestTextQuality:
    def test_deck_quotes_keep_their_case(self, ag_deck, ag_report) -> None:
        from analysis import heuristics
        from models.investment_report import EvidenceField

        # Model-style values are full deck quotes; they must not be lower-cased.
        report = ag_report.model_copy(deep=True)
        report.revenue = EvidenceField.stated("ARR $640,000 at Nov 30", "Slide 5", "x")
        report.customers = EvidenceField.stated(
            "42 farms across Texas, Oklahoma and Kansas", "Slide 5", "x"
        )
        rationale = heuristics.build_scores(report, ag_deck).traction.rationale
        assert "ARR $640,000 at Nov 30" in rationale
        assert "Texas, Oklahoma and Kansas" in rationale
        assert "texas" not in _all_text(ag_report)

    def test_no_doubled_labels(self, ag_report) -> None:
        text = _all_text(ag_report)
        assert "gross margin gross margin" not in text
        assert "farms customers" not in text

    def test_team_rationale_names_the_whole_team(self, ag_report) -> None:
        rationale = ag_report.scores.team.rationale
        for role in ("CEO", "CTO", "Head of Sales", "Advisor"):
            assert role in rationale


class _TruncatingProvider(LLMProvider):
    name = "anthropic"

    def complete(self, prompt, system=None, images=None):
        raise LLMTruncatedError("cut off at the output limit")


class _OmittingProvider(LLMProvider):
    """Returns a report without its analytical sections, every time."""

    name = "anthropic"
    model = "claude-opus-5-5"

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, prompt, system=None, images=None):
        self.calls += 1
        return '{"company_name": "Furrowline", "investment_thesis": "x", "strengths": ["a"]}'


class TestIncompleteModelAnswers:
    def test_truncation_fails_visibly(self, ag_deck) -> None:
        outcome = analyze_deck(ag_deck, provider=_TruncatingProvider())
        assert outcome.llm_error and "cut off" in outcome.llm_error
        assert outcome.provider_used == "heuristic"
        assert outcome.report.analysis_engine_label == "Rule-based"

    def test_missing_sections_are_retried_then_fail_visibly(self, ag_deck) -> None:
        provider = _OmittingProvider()
        outcome = analyze_deck(ag_deck, provider=provider)
        assert provider.calls == 2  # the full request plus one targeted retry
        assert "incomplete" in outcome.llm_error
        assert "scores" in outcome.llm_error
        assert outcome.provider_used == "heuristic"
        # Nothing claims the model wrote what the rules wrote.
        assert outcome.report.analysis_model is None


class _FakeStream:
    def __init__(self, response):
        self._response = response

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self._response


class _FakeMessages:
    def __init__(self, response):
        self.response = response
        self.kwargs: dict | None = None

    def stream(self, **kwargs):
        self.kwargs = kwargs
        return _FakeStream(self.response)


class _FakeClient:
    def __init__(self, response):
        from types import SimpleNamespace

        self.messages = _FakeMessages(response)
        self.beta = SimpleNamespace(messages=self.messages)


def _anthropic_provider(stop_reason: str, text: str = "{}"):
    from types import SimpleNamespace

    from analysis.llm_provider import AnthropicProvider

    response = SimpleNamespace(
        stop_reason=stop_reason,
        model="claude-opus-5-5",
        usage=SimpleNamespace(output_tokens=123),
        content=[SimpleNamespace(type="thinking", thinking=""),
                 SimpleNamespace(type="text", text=text)],
    )
    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider._client = _FakeClient(response)
    provider.model = "claude-opus-5-5"
    provider.served_model = None
    return provider


class TestAnthropicRequest:
    def test_default_model_is_current(self) -> None:
        from config import DEFAULT_ANTHROPIC_MODEL

        assert DEFAULT_ANTHROPIC_MODEL == "claude-opus-5-5"

    def test_request_leaves_room_for_thinking_and_the_report(self) -> None:
        provider = _anthropic_provider("end_turn", '{"ok": true}')
        assert provider.complete("hi") == '{"ok": true}'
        sent = provider._client.messages.kwargs
        assert sent["max_tokens"] >= 64000
        assert sent["thinking"] == {"type": "adaptive"}
        assert sent["output_config"]["effort"] == "high"
        assert "temperature" not in sent
        assert provider.served_model == "claude-opus-5-5"

    def test_max_tokens_stop_raises_instead_of_returning_half_a_report(self) -> None:
        provider = _anthropic_provider("max_tokens", '{"scores": {')
        with pytest.raises(LLMTruncatedError):
            provider.complete("hi")

    def test_refusal_is_an_error(self) -> None:
        from analysis.llm_provider import LLMError

        with pytest.raises(LLMError):
            _anthropic_provider("refusal").complete("hi")

    def test_json_correction_gets_the_whole_previous_answer(self) -> None:
        class Once(LLMProvider):
            name = "stub"

            def __init__(self) -> None:
                self.prompts: list[str] = []

            def complete(self, prompt, system=None, images=None):
                self.prompts.append(prompt)
                if len(self.prompts) == 1:
                    return "not json " + "x" * 20000 + " END-MARKER"
                return '{"ok": 1}'

        provider = Once()
        assert provider.analyze("p", "ctx") == {"ok": 1}
        assert "END-MARKER" in provider.prompts[1]


class TestPresentation:
    def test_dollar_signs_survive_streamlit_markdown(self) -> None:
        from utils.text_utils import md_escape

        text = "Priced at $4.25-per-acre; ARR grew from $210,000 to $640,000"
        assert md_escape(text).count(r"\$") == 3
        assert "&#36;4.25" in md_escape(text, html=True)
        assert md_escape("<b>", html=True) == "&lt;b&gt;"

    def test_one_verdict_with_a_plain_meaning(self, ag_report) -> None:
        assert Recommendation.PASS.value == "DECLINE (PASS)"
        assert "do not advance" in Recommendation.PASS.meaning.lower()
        assert ag_report.score_band.value in ag_report.verdict_explanation

    def test_engine_label_names_the_model(self, ag_report) -> None:
        report = ag_report.model_copy(update={
            "analysis_provider": "anthropic", "analysis_model": "claude-opus-5-5",
        })
        assert report.analysis_engine_label == "Claude (claude-opus-5-5)"


class TestExports:
    def test_json_export_round_trips(self, ag_deck) -> None:
        import json

        from exports import report_json_bytes

        outcome = analyze_deck(ag_deck)
        data = json.loads(report_json_bytes(outcome))
        assert data["verdict"]["recommendation"] == outcome.report.recommendation.value
        assert data["report"]["runway"]["value"] == "24 months"
        assert data["analysis_engine"] == "Rule-based"

    def test_word_export_is_a_real_document(self, ag_deck) -> None:
        import io
        import zipfile

        from exports import report_docx_bytes

        blob = report_docx_bytes(analyze_deck(ag_deck))
        xml = zipfile.ZipFile(io.BytesIO(blob)).read("word/document.xml").decode("utf-8")
        assert "Furrowline" in xml
        assert "$4.25 per acre" in xml
        assert "Verdict:" in xml


class TestOverrideWording:
    def test_lowest_band_is_not_described_as_lowered(self, deck_factory) -> None:
        report = analyze_deck(deck_factory([("Vision", "We will transform logistics.")])).report
        assert report.score_overridden
        assert report.score_band == report.ban_fit
        assert report.override_heading == "Critical findings"

    def test_real_demotion_says_lowered(self, ag_report) -> None:
        from models.investment_report import BanFit

        report = ag_report.model_copy(update={
            "score_overridden": True, "override_reasons": ["x"],
            "score_band": BanFit.MODERATE, "ban_fit": BanFit.WEAK,
        })
        assert report.override_heading.startswith("Verdict lowered below the MODERATE FIT")


# --------------------------------------------------------------------------
# Second review (December 2026): runway arithmetic, lead wording, growth source,
# verdict explanation, upload types, button layout, email copy.
# --------------------------------------------------------------------------

SLIDES_V2: list[tuple[str, str]] = [
    (title, body) for title, body in SLIDES
]
SLIDES_V2[3] = ("Why Now", "Fertilizer prices up 40% since 2021, squeezing dryland margins")
SLIDES_V2[9] = ("Financials", SLIDES[9][1] + "\nMonthly burn: $95K")
SLIDES_V2[10] = ("The Ask", SLIDES[10][1] + "\nLead investor being finalized")


@pytest.fixture
def v2_deck(deck_factory):
    return deck_factory(SLIDES_V2, name="furrowline_v2.pdf")


def _ev(value, source, evidence):
    return {"value": value, "status": "STATED_FACT", "source": source,
            "evidence": evidence, "confidence": 0.9}


class _V2Provider(LLMProvider):
    """A complete Claude-style answer carrying the three faults seen in review."""

    name = "anthropic"
    model = "claude-opus-5-5"

    def complete(self, prompt, system=None, images=None):
        import json

        from samples.sample_data import STATIC_SAMPLE_PAYLOAD

        payload = json.loads(json.dumps(STATIC_SAMPLE_PAYLOAD))
        payload.update({
            "company_name": "Furrowline",
            "raise_amount": _ev("$3.0M", "Slide 11", "Raising $3.0M seed round on a SAFE"),
            "monthly_burn": _ev("$95K", "Slide 10", "Monthly burn: $95K"),
            "runway": _ev("24 months", "Slide 11", "Provides 24 months of runway post-round"),
            "lead_investor": _ev("Lead investor being finalized", "Slide 11",
                                 "Lead investor being finalized"),
            "deal_killers": ["No lead investor has committed to the round."],
            "round_sufficiency": "YES",
            "round_sufficiency_rationale": (
                "$3.0M at $95K monthly burn funds roughly 26 months. That reaches the "
                "$2.5M ARR milestone targeted for end of 2028."
            ),
        })
        payload["risks"][3] = {
            "risk": "Plan inconsistency: $3.0M at $95K burn vs a stated 24 months",
            "severity": "MEDIUM", "probability": "MEDIUM",
            "evidence": "$95K monthly burn (Slide 10) and $3.0M raise (Slide 11)",
            "mitigation": "Ask for the post-round hiring plan",
        }
        return json.dumps(payload)


class TestSecondReview:
    def test_price_trend_is_not_company_growth(self, v2_deck) -> None:
        fields = parse_company(v2_deck)
        growth = fields.get("growth")
        assert growth is None or "40%" not in str(growth.value)

    def test_burn_and_lead_wording_are_extracted(self, v2_deck) -> None:
        fields = parse_company(v2_deck)
        assert fields["monthly_burn"].value == "$95K"
        assert fields["lead_investor"].value.startswith("Lead investor being finalized")
        assert fields["lead_investor"].source == "Slide 11"

    def test_runway_is_computed_in_code(self, v2_deck) -> None:
        text = analyze_deck(v2_deck).report.round_sufficiency_rationale
        assert "31.6 months" in text
        assert "24 months" in text
        assert "$125K" in text  # what the deck's 24 months implies per month
        assert "before the round is 9 months" in text

    def test_models_runway_arithmetic_is_replaced(self, v2_deck) -> None:
        outcome = analyze_deck(v2_deck, provider=_V2Provider())
        assert outcome.llm_error is None
        text = outcome.report.round_sufficiency_rationale
        assert "26 months" not in text
        assert "31.6 months" in text
        assert "milestone targeted for end of 2028" in text  # the model's judgment is kept

    def test_no_lead_claim_uses_the_decks_words(self, v2_deck) -> None:
        report = analyze_deck(v2_deck, provider=_V2Provider()).report
        text = " ".join([*report.deal_killers, *report.concerns, *report.override_reasons])
        assert "no lead" not in text.lower()
        assert "Lead investor being finalized" in " ".join(report.concerns)
        assert not any("lead" in r.lower() for r in report.override_reasons)

    def test_verdict_shows_bands_and_unlowered_verdict(self, ag_report) -> None:
        from app import verdict_logic_markdown
        from models.investment_report import BanFit

        report = ag_report.model_copy(update={
            "overall_score": 59.0, "score_band": BanFit.MODERATE, "ban_fit": BanFit.WEAK,
            "recommendation": Recommendation.REVISIT, "score_overridden": True,
            "override_reasons": ["Round as described does not fund the next milestone."],
        })
        text = verdict_logic_markdown(report)
        for band in ("72\u2013100", "58\u201371", "42\u201357", "0\u201341"):
            assert band in text
        assert "without the findings below the verdict would be advance with conditions" \
            in text.lower()
        assert "MODERATE FIT" in report.verdict_explanation
        assert "would be ADVANCE WITH CONDITIONS" in report.verdict_explanation

    def test_markdown_escape_covers_every_control_character(self) -> None:
        from utils.text_utils import md_escape

        risk = "Plan inconsistency: $3.0M at $95K burn vs `24 months` *stated*"
        out = md_escape(risk)
        assert out.count(r"\$") == 2 and r"\`" in out and r"\*" in out
        assert md_escape(r"already \$5") == r"already \$5"  # not doubled

    def test_ppt_is_not_offered_in_the_upload_box(self) -> None:
        from config import SUPPORTED_EXTENSIONS

        assert ".ppt" not in SUPPORTED_EXTENSIONS
        assert ".pptx" in SUPPORTED_EXTENSIONS
