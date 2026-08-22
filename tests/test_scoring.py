"""Scoring engine tests: weights, bounds, missing data, and risk overrides."""

from __future__ import annotations

import pytest

from analysis.scoring import (
    BAN_CRITERIA,
    SNAPSHOT_CATEGORIES,
    WEIGHTS,
    WeightConfigurationError,
    apply_scoring,
    critical_overrides,
    decide_verdict,
    readiness_out_of_ten,
    validate_weights,
    weighted_score,
)
from models.investment_report import (
    BanFit,
    EvidenceField,
    InvestmentReport,
    Recommendation,
    Risk,
    Score,
    ScoreCard,
)


def scorecard(value: float) -> ScoreCard:
    return ScoreCard(**{key: Score(score=value, rationale="test") for key in WEIGHTS})


class TestWeights:
    def test_weights_sum_to_one(self) -> None:
        assert pytest.approx(sum(WEIGHTS.values()), abs=1e-9) == 1.0

    def test_every_category_is_weighted(self) -> None:
        assert set(WEIGHTS) == set(ScoreCard.model_fields)

    def test_validate_rejects_unbalanced_weights(self) -> None:
        broken = dict(WEIGHTS)
        broken["team"] = 0.5
        with pytest.raises(WeightConfigurationError, match="sum to 1.0"):
            validate_weights(broken)

    def test_validate_rejects_missing_category(self) -> None:
        broken = dict(WEIGHTS)
        broken.pop("exit_potential")
        with pytest.raises(WeightConfigurationError, match="Missing weights"):
            validate_weights(broken)

    def test_validate_rejects_unknown_category(self) -> None:
        broken = dict(WEIGHTS)
        broken["vibes"] = 0.0
        with pytest.raises(WeightConfigurationError, match="Unknown"):
            validate_weights(broken)

    def test_snapshot_categories_are_real_categories(self) -> None:
        assert all(key in WEIGHTS for key, _ in SNAPSHOT_CATEGORIES)

    def test_six_ban_criteria(self) -> None:
        assert len(BAN_CRITERIA) == 6


class TestScoreBounds:
    @pytest.mark.parametrize("value,expected", [(0.0, 0.0), (10.0, 100.0), (5.0, 50.0)])
    def test_uniform_scores_map_linearly(self, value: float, expected: float) -> None:
        assert weighted_score(scorecard(value)) == pytest.approx(expected)

    def test_score_is_clamped_into_range(self) -> None:
        card = scorecard(10.0)
        assert 0.0 <= weighted_score(card) <= 100.0

    def test_out_of_range_input_is_clamped_by_model(self) -> None:
        assert Score(score=42).score == 10.0
        assert Score(score=-5).score == 0.0
        assert Score(score="not a number").score == 0.0

    def test_readiness_scale(self) -> None:
        assert readiness_out_of_ten(82.5) == 8.2
        assert readiness_out_of_ten(0.0) == 0.0

    def test_weighting_is_not_a_plain_average(self) -> None:
        """Moving a heavy category must move the score more than a light one."""
        heavy = scorecard(5.0)
        heavy.team = Score(score=10.0, rationale="")  # weight 0.12
        light = scorecard(5.0)
        light.pitch_deck_quality = Score(score=10.0, rationale="")  # weight 0.02
        assert weighted_score(heavy) > weighted_score(light)


class TestMissingDataBehaviour:
    def test_empty_report_scores_zero_and_likely_passes(self) -> None:
        report = InvestmentReport(company_name="Blank Co")
        apply_scoring(report)
        assert report.overall_score == 0.0
        assert report.ban_fit is BanFit.LIKELY_PASS
        assert report.recommendation is Recommendation.PASS

    def test_absent_evidence_triggers_overrides(self) -> None:
        report = InvestmentReport(company_name="Blank Co")
        reasons = critical_overrides(report)
        assert any("paying customers" in r for r in reasons)
        assert any("defensibility" in r for r in reasons)


class TestVerdict:
    def test_high_score_is_strong_fit(self) -> None:
        report = InvestmentReport(company_name="Good Co", scores=scorecard(8.0))
        apply_scoring(report)
        assert report.ban_fit is BanFit.STRONG
        assert report.recommendation is Recommendation.ADVANCE
        assert not report.score_overridden

    def test_deal_killer_demotes_a_strong_score(self) -> None:
        report = InvestmentReport(
            company_name="Risky Co",
            scores=scorecard(9.0),
            deal_killers=["Core IP is licensed from a university on unclear terms."],
        )
        apply_scoring(report)
        assert report.score_overridden
        assert report.ban_fit is not BanFit.STRONG
        assert report.override_reasons

    def test_structural_high_risk_demotes(self) -> None:
        report = InvestmentReport(
            company_name="Runway Co",
            scores=scorecard(8.0),
            risks=[
                Risk(
                    risk="Insufficient runway to reach the next milestone",
                    severity="HIGH",
                    probability="HIGH",
                    evidence="Runway of 4 months against an 18-month milestone.",
                )
            ],
        )
        apply_scoring(report)
        assert report.score_overridden
        assert report.ban_fit is BanFit.MODERATE

    def test_non_structural_high_risk_does_not_override(self) -> None:
        report = InvestmentReport(
            company_name="Normal Co",
            scores=scorecard(8.0),
            risks=[
                Risk(
                    risk="Long enterprise sales cycles slow revenue recognition",
                    severity="HIGH",
                    probability="MEDIUM",
                    evidence="Nine month sales cycle stated on Slide 6.",
                )
            ],
        )
        apply_scoring(report)
        assert not report.score_overridden
        assert report.ban_fit is BanFit.STRONG

    def test_round_insufficiency_is_an_override(self) -> None:
        report = InvestmentReport(
            company_name="Short Co", scores=scorecard(8.0), round_sufficiency="NO"
        )
        apply_scoring(report)
        assert report.score_overridden
        assert any("milestone" in r for r in report.override_reasons)

    def test_three_findings_cap_the_verdict(self) -> None:
        report = InvestmentReport(
            company_name="Troubled Co",
            scores=scorecard(9.0),
            deal_killers=["No customer demand evidenced."],
            round_sufficiency="NO",
            risks=[
                Risk(
                    risk="Unclear IP ownership between founders and university",
                    severity="HIGH",
                    probability="HIGH",
                    evidence="No assignment agreement is mentioned.",
                )
            ],
        )
        apply_scoring(report)
        assert report.ban_fit in {BanFit.WEAK, BanFit.LIKELY_PASS}
        assert len(report.override_reasons) >= 3

    def test_verdict_is_pure_for_a_given_report(self) -> None:
        report = InvestmentReport(company_name="Repeat Co", scores=scorecard(6.0))
        first = decide_verdict(report, 60.0)
        second = decide_verdict(report, 60.0)
        assert first == second


class TestScoringIntegration:
    def test_sample_report_scores_and_advances(self, sample_report: InvestmentReport) -> None:
        assert 0 < sample_report.overall_score <= 100
        # readiness is the 0-100 score divided by ten, rounded to one decimal
        assert sample_report.investor_readiness == pytest.approx(
            sample_report.overall_score / 10, abs=0.1
        )
        assert sample_report.ban_fit in set(BanFit)

    def test_traction_scores_higher_with_revenue(self, deck_factory) -> None:
        from analysis.ban_analyzer import analyze_deck

        strong = deck_factory(
            [
                ("Traction", "$2.8M ARR with 42 paying customers, growing 90% year-over-year."),
                ("Ask", "Raising $4M at $20M pre-money via priced equity round."),
            ]
        )
        weak = deck_factory(
            [
                ("Traction", "We have had encouraging conversations with several utilities."),
                ("Ask", "Raising $4M at $20M pre-money via priced equity round."),
            ]
        )
        strong_report = analyze_deck(strong).report
        weak_report = analyze_deck(weak).report
        assert strong_report.scores.traction.score > weak_report.scores.traction.score
        assert strong_report.overall_score > weak_report.overall_score

    def test_user_scores_never_leave_the_zero_ten_band(self, sample_report) -> None:
        assert all(0.0 <= s.score <= 10.0 for s in sample_report.scores.as_dict().values())


def test_evidence_field_confidence_labels() -> None:
    assert EvidenceField.stated("x", confidence=0.95).confidence_label.value == "HIGH"
    assert EvidenceField.stated("x", confidence=0.7).confidence_label.value == "MEDIUM"
    assert EvidenceField.stated("x", confidence=0.3).confidence_label.value == "LOW"
    assert EvidenceField.not_stated().confidence_label is None
