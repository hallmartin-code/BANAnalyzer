"""One-page PDF tests: page count, sections, bounds, and stress cases."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from models.investment_report import (
    EvidenceField,
    InvestmentReport,
    Risk,
    Score,
    ScoreCard,
)
from pdf.layout import DEFAULT_LAYOUT, wrap_text, truncate_to_width, FONT_REGULAR
from pdf.pdf_generator import (
    REQUIRED_SECTIONS,
    choose_layout,
    generate_pdf,
    validate_pdf,
)
from pdf.html_renderer import render_html


def page_text(path: Path) -> str:
    with pymupdf.open(str(path)) as doc:
        return "\n".join(page.get_text("text") for page in doc)


@pytest.fixture
def rendered(sample_report, tmp_path: Path):
    return generate_pdf(sample_report, tmp_path / "report.pdf")


class TestSinglePage:
    def test_exactly_one_page(self, rendered) -> None:
        assert rendered.page_count == 1
        assert rendered.is_single_page

    def test_page_is_us_letter_landscape(self, rendered) -> None:
        with pymupdf.open(str(rendered.path)) as doc:
            rect = doc[0].rect
        assert round(rect.width) == 792 and round(rect.height) == 612

    def test_no_text_outside_the_media_box(self, rendered) -> None:
        validation = validate_pdf(rendered.path)
        assert validation.out_of_bounds == 0
        assert validation.ok

    def test_all_required_sections_present(self, rendered) -> None:
        text = page_text(rendered.path).upper()
        for section in REQUIRED_SECTIONS:
            assert section in text

    def test_content_fits_without_condensing_for_a_normal_deck(self, sample_report) -> None:
        _, fit, _ = choose_layout(sample_report)
        assert fit.overflow <= 0


class TestMissingData:
    def test_empty_report_still_renders_one_page(self, tmp_path: Path) -> None:
        report = InvestmentReport(company_name="Nothing Known Ltd")
        result = generate_pdf(report, tmp_path / "empty.pdf")
        assert result.page_count == 1
        text = page_text(result.path)
        assert text.count("Not stated") >= 8

    def test_no_deal_killers_shows_the_neutral_line(self, sample_report, tmp_path: Path) -> None:
        assert sample_report.deal_killers == []
        result = generate_pdf(sample_report, tmp_path / "nokillers.pdf")
        assert "No immediate deal killer identified" in page_text(result.path)

    def test_deal_killers_are_printed_when_present(self, sample_report, tmp_path: Path) -> None:
        report = sample_report.model_copy(deep=True)
        report.deal_killers = ["Core IP is licensed from a university on unclear terms."]
        result = generate_pdf(report, tmp_path / "killers.pdf")
        text = page_text(result.path)
        assert "licensed from a university" in text
        assert "No immediate deal killer" not in text


class TestStressCases:
    def test_very_long_company_name(self, sample_report, tmp_path: Path) -> None:
        report = sample_report.model_copy(deep=True)
        report.company_name = (
            "Helio Grid Systems International Holdings and Distributed Energy Resources "
            "Corporation of North America"
        )
        result = generate_pdf(report, tmp_path / "longname.pdf")
        assert result.page_count == 1
        assert validate_pdf(result.path).out_of_bounds == 0

    def test_long_risk_descriptions_are_condensed(self, sample_report, tmp_path: Path) -> None:
        report = sample_report.model_copy(deep=True)
        long_text = (
            "The company depends on a single utility procurement channel whose approval "
            "cycles are governed by public utility commissions in multiple states, each "
            "with distinct filing calendars, intervenor processes, and rate case timing "
            "that can delay deployment revenue well beyond the runway implied by this round"
        )
        report.risks = [
            Risk(risk=long_text, severity="HIGH", probability="HIGH", evidence=long_text)
            for _ in range(5)
        ]
        report.concerns = [long_text] * 5
        report.investor_questions = [long_text] * 5
        report.strengths = [long_text] * 5
        result = generate_pdf(report, tmp_path / "long.pdf")
        assert result.page_count == 1
        assert validate_pdf(result.path).out_of_bounds == 0

    def test_overlong_content_triggers_the_fit_loop(self, sample_report) -> None:
        report = sample_report.model_copy(deep=True)
        filler = "A very long sentence about deployment risk that keeps going and going. " * 4
        report.strengths = [filler] * 5
        report.concerns = [filler] * 5
        report.investor_questions = [filler] * 5
        report.next_milestone = filler
        cfg, fit, attempts = choose_layout(report)
        assert attempts > 1
        assert fit.overflow <= 0 or cfg.condense == 3

    def test_unicode_and_symbols_render(self, sample_report, tmp_path: Path) -> None:
        report = sample_report.model_copy(deep=True)
        report.tagline = "Grid-edge orchestration — 24/7 dispatch • €12M pipeline"
        result = generate_pdf(report, tmp_path / "unicode.pdf")
        assert result.page_count == 1


class TestScoreRendering:
    def test_snapshot_scores_are_drawn(self, sample_report, tmp_path: Path) -> None:
        result = generate_pdf(sample_report, tmp_path / "scores.pdf")
        text = page_text(result.path).upper()
        for label in ("TEAM", "TRACTION", "MARKET", "SCALABILITY", "DEFENSIBILITY", "GTM", "EXIT"):
            assert label in text

    def test_zero_scores_render_as_zero(self, tmp_path: Path) -> None:
        report = InvestmentReport(
            company_name="Zero Co",
            scores=ScoreCard(**{k: Score(score=0.0, rationale="No evidence.")
                                for k in ScoreCard.model_fields}),
        )
        result = generate_pdf(report, tmp_path / "zero.pdf")
        assert "0.0" in page_text(result.path)

    def test_override_note_is_shown(self, sample_report, tmp_path: Path) -> None:
        report = sample_report.model_copy(deep=True)
        report.score_overridden = True
        report.override_reasons = ["Deal killer identified: IP ownership is unclear."]
        result = generate_pdf(report, tmp_path / "override.pdf")
        text = page_text(result.path)
        assert report.override_heading.split(" score")[0] in text
        assert "IP ownership is unclear" in text


class TestLayoutPrimitives:
    def test_wrap_respects_width(self) -> None:
        lines = wrap_text("word " * 40, FONT_REGULAR, 8.0, 100.0)
        assert len(lines) > 1
        assert all(len(line) < 60 for line in lines)

    def test_wrap_hard_splits_unbreakable_tokens(self) -> None:
        lines = wrap_text("A" * 200, FONT_REGULAR, 8.0, 60.0)
        assert len(lines) > 1

    def test_truncate_adds_ellipsis(self) -> None:
        clipped = truncate_to_width("x" * 200, FONT_REGULAR, 8.0, 50.0)
        assert clipped.endswith("…") and len(clipped) < 200

    def test_scaled_layout_shrinks_fonts(self) -> None:
        tighter = DEFAULT_LAYOUT.scaled(0.8, condense=2)
        assert tighter.font_body < DEFAULT_LAYOUT.font_body
        assert tighter.condense == 2


class TestValidationHelper:
    def test_reports_missing_sections(self, tmp_path: Path, sample_report) -> None:
        result = generate_pdf(sample_report, tmp_path / "sections.pdf")
        validation = validate_pdf(result.path, required_sections=("A SECTION THAT IS ABSENT",))
        assert validation.missing_sections == ["A SECTION THAT IS ABSENT"]
        assert not validation.ok

    def test_handles_unreadable_file(self, tmp_path: Path) -> None:
        broken = tmp_path / "broken.pdf"
        broken.write_bytes(b"not a pdf")
        validation = validate_pdf(broken)
        assert validation.page_count == 0
        assert validation.problems


class TestHtmlRenderer:
    def test_html_contains_every_section(self, sample_report) -> None:
        html = render_html(sample_report).upper()
        for section in REQUIRED_SECTIONS:
            assert section in html

    def test_html_marks_missing_values(self) -> None:
        html = render_html(InvestmentReport(company_name="Nothing Known Ltd"))
        assert "Not stated" in html
        assert "not-stated" in html


def test_evidence_display_never_leaks_none() -> None:
    assert EvidenceField.not_stated().display == "Not stated"
    assert EvidenceField.stated("$1.4M", "Slide 4").display == "$1.4M"
