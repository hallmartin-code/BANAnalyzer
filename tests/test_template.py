"""Tests for the document structure template.

Two things matter here: the spec must describe fields that actually exist on the
report model, and the rendered template must contain the document's structure
and *no* company-specific content.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pymupdf
import pytest

from models.investment_report import InvestmentReport, MaturityAssessment, ScoreCard
from pdf.pdf_generator import REQUIRED_SECTIONS, validate_pdf
from pdf.report_structure import (
    DOCUMENT_STRUCTURE,
    EVIDENCE_STATUSES,
    FIELD_KINDS,
    write_json,
    write_markdown,
)
from pdf.template import generate_template_pdf, template_report

STRUCTURE = DOCUMENT_STRUCTURE


def page_text(path: Path) -> str:
    with pymupdf.open(str(path)) as doc:
        return "\n".join(page.get_text("text") for page in doc)


@pytest.fixture(scope="module")
def template_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("template") / "template.pdf"
    return generate_template_pdf(target).path


class TestStructureSpec:
    def test_every_field_key_resolves_on_the_report_model(self) -> None:
        report_fields = set(InvestmentReport.model_fields)
        score_fields = set(ScoreCard.model_fields)
        risk_fields = {"risk", "severity", "probability", "evidence", "mitigation"}
        synthetic = {"disclaimer"}  # fixed chrome, not a model field

        for key in STRUCTURE.field_keys():
            if key in synthetic:
                continue
            if key.startswith("scores."):
                assert key.split(".", 1)[1] in score_fields, key
            elif key.startswith("risks[]."):
                assert key.split(".", 1)[1] in risk_fields, key
            else:
                assert key in report_fields, key

    def test_field_kinds_are_from_the_vocabulary(self) -> None:
        for section in STRUCTURE.sections:
            for spec in section.fields:
                assert spec.kind in FIELD_KINDS, f"{spec.key}: {spec.kind}"

    def test_every_field_has_a_bracketed_placeholder(self) -> None:
        for section in STRUCTURE.sections:
            for spec in section.fields:
                if spec.key == "disclaimer":  # fixed sentence, not a slot
                    continue
                assert spec.placeholder.startswith("["), spec.key

    def test_required_sections_match_the_renderer(self) -> None:
        assert STRUCTURE.required_section_titles() == REQUIRED_SECTIONS

    def test_item_limits_match_the_specification(self) -> None:
        assert STRUCTURE.section("investment_strengths").max_items == 5
        assert STRUCTURE.section("investment_concerns").max_items == 5
        assert STRUCTURE.section("deal_killers").max_items == 3
        assert STRUCTURE.section("deal_killers").min_items == 0
        assert STRUCTURE.section("top_risks").min_items == 5
        assert STRUCTURE.section("top_risks").max_items == 5
        assert STRUCTURE.section("investor_questions").min_items == 5
        assert STRUCTURE.section("key_deal_metrics").max_items == 9
        assert STRUCTURE.section("investment_snapshot").max_items == 8

    def test_enum_vocabularies_match_the_model(self) -> None:
        from models.investment_report import (
            BanFit,
            Probability,
            Recommendation,
            RoundSufficiency,
            Severity,
        )

        def allowed(section_id: str, key: str) -> tuple[str, ...]:
            section = STRUCTURE.section(section_id)
            return next(f.allowed_values for f in section.fields if f.key == key)

        assert set(allowed("final_recommendation", "score_band")) == {m.value for m in BanFit}
        assert set(allowed("identity", "recommendation")) == {m.value for m in Recommendation}
        assert set(allowed("final_recommendation", "recommendation")) == {
            m.value for m in Recommendation
        }
        assert set(allowed("next_milestone", "round_sufficiency")) == {
            m.value for m in RoundSufficiency
        }
        assert set(allowed("top_risks", "risks[].severity")) == {m.value for m in Severity}
        assert set(allowed("top_risks", "risks[].probability")) == {m.value for m in Probability}

    def test_evidence_contract_lists_every_status(self) -> None:
        statuses = STRUCTURE.evidence_contract["status"]
        for status in EVIDENCE_STATUSES:
            assert status in statuses

    def test_page_contract_is_one_landscape_letter_page(self) -> None:
        page = STRUCTURE.page
        assert (page.width_in, page.height_in) == (11.0, 8.5)
        assert page.orientation == "landscape"
        assert page.page_count == 1

    def test_spec_serialises_to_json_and_markdown(self, tmp_path: Path) -> None:
        json_path = write_json(tmp_path / "structure.json")
        payload = json.loads(json_path.read_text(encoding="utf-8"))
        assert payload["name"] == STRUCTURE.name
        assert len(payload["sections"]) == len(STRUCTURE.sections)

        md_path = write_markdown(tmp_path / "structure.md")
        markdown = md_path.read_text(encoding="utf-8")
        for section in STRUCTURE.titled_sections():
            assert section.title in markdown

    def test_published_spec_files_are_current(self) -> None:
        """templates/*.json|md must match the module they are generated from."""
        from config import TEMPLATE_DIR

        published = (TEMPLATE_DIR / "report_structure.json").read_text(encoding="utf-8")
        # Compare through JSON so tuples and lists normalise to the same shape.
        assert json.loads(published) == json.loads(STRUCTURE.to_json())


class TestTemplateReport:
    def test_all_snapshot_scores_are_blank(self) -> None:
        report = template_report()
        assert all(s.score == 0.0 for s in report.scores.as_dict().values())

    def test_every_evidence_slot_is_a_placeholder(self) -> None:
        report = template_report()
        for name, field in report.evidence_fields().items():
            assert field.value and field.value.startswith("["), name
            assert field.source == "[Slide N]"

    def test_list_sections_have_the_specified_counts(self) -> None:
        report = template_report()
        assert len(report.strengths) == 5
        assert len(report.concerns) == 5
        assert len(report.investor_questions) == 5
        assert len(report.risks) == 5
        assert report.deal_killers == []  # renders the empty state, as a real report may

    def test_maturity_block_is_fully_slotted(self) -> None:
        report = template_report()
        for name in MaturityAssessment.model_fields:
            assert getattr(report.maturity, name).value.startswith("[")

    def test_six_ban_criteria_are_present(self) -> None:
        assert len(template_report().ban_criteria) == 6


class TestTemplatePdf:
    def test_single_page_and_in_bounds(self, template_pdf: Path) -> None:
        validation = validate_pdf(template_pdf)
        assert validation.page_count == 1
        assert validation.out_of_bounds == 0
        assert validation.ok

    def test_contains_every_required_section(self, template_pdf: Path) -> None:
        text = page_text(template_pdf).upper()
        for section in REQUIRED_SECTIONS:
            assert section in text

    def test_contains_the_structural_slots(self, template_pdf: Path) -> None:
        text = page_text(template_pdf)
        for slot in (
            "[COMPANY NAME]",
            "[Industry]",
            "[Amount being raised]",
            "[Pre-money valuation]",
            "[Revenue / ARR]",
            "[Runway the round provides]",
            "[VERDICT]",
            "[SCORE BAND]",
            "[YES / NO / UNCLEAR]",
            "[XX]/100",
            "[X.X]/10",
        ):
            assert slot in text, slot

    def test_holds_no_company_specific_content(self, template_pdf: Path) -> None:
        text = page_text(template_pdf)
        # Nothing from the sample company, and no monetary or percentage values.
        for leak in ("Helio", "Grid Systems", "SCADA", "utilit", "patent"):
            assert leak.lower() not in text.lower(), leak
        assert "$" not in text
        assert not re.search(r"\d+\s?%", text)

    def test_contains_no_real_figures(self, template_pdf: Path) -> None:
        """Outside the placeholders, only the scale denominators may carry digits."""
        text = page_text(template_pdf)
        stripped = re.sub(r"\[[^\]]*\]", "", text)  # drop bracketed placeholders
        digits = set(re.findall(r"\d+", stripped))
        assert digits <= {"100", "10"}, digits  # "[XX]/100" and "[X.X]/10"

    def test_empty_state_line_is_shown_for_deal_killers(self, template_pdf: Path) -> None:
        assert STRUCTURE.section("deal_killers").empty_state in page_text(template_pdf)

    def test_template_matches_a_real_report_section_for_section(
        self, template_pdf: Path, sample_report
    ) -> None:
        """The template and a produced report share the same section skeleton."""
        from pdf.pdf_generator import generate_pdf
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            real = generate_pdf(sample_report, Path(tmp) / "real.pdf").path
            real_text = page_text(real).upper()
        template_text = page_text(template_pdf).upper()
        for section in REQUIRED_SECTIONS:
            assert section in real_text and section in template_text
