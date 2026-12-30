"""Smoke tests for the Streamlit interface, driven headlessly by AppTest."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("streamlit.testing.v1")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def _click(at: AppTest, label: str) -> AppTest:
    for button in at.button:
        if button.label == label:
            return button.click().run()
    raise AssertionError(f"Button {label!r} not found")


@pytest.fixture(scope="module")
def app() -> AppTest:
    return AppTest.from_file(APP, default_timeout=180).run()


def test_app_renders_without_exceptions(app: AppTest) -> None:
    assert not app.exception
    # The heading is the branded lockup, not st.title.
    assert any("Baylor Angel Network" in m.value for m in app.markdown)


def test_core_controls_exist(app: AppTest) -> None:
    labels = {b.label for b in app.button}
    assert {"Generate investor one-pager", "Preview with a sample deck"} <= labels
    assert len(app.get("file_uploader")) == 1


def test_landing_carries_the_brand_and_the_hero(app: AppTest) -> None:
    markup = " ".join(m.value for m in app.markdown)
    assert "Baylor Angel Network" in markup
    assert "Investor Review Tool" in markup
    assert "Investor One-Pager" in markup
    assert "Data handling:" in markup


def test_supported_formats_copy_matches_configuration(app: AppTest) -> None:
    """The mockup advertised .docx; the copy must state what is actually accepted."""
    from config import MAX_UPLOAD_MB, SUPPORTED_EXTENSIONS

    markup = " ".join(m.value for m in app.markdown)
    for extension in SUPPORTED_EXTENSIONS:
        assert extension in markup
    assert f"up to {MAX_UPLOAD_MB} MB" in markup
    assert ".docx" not in markup


def test_sample_deck_flow_produces_a_one_page_pdf() -> None:
    at = AppTest.from_file(APP, default_timeout=300).run()
    at = _click(at, "Preview with a sample deck")
    assert not at.exception

    outcome = at.session_state["outcome"]
    assert outcome.report.overall_score > 0
    assert outcome.report.company_name == "Helio Grid Systems"

    at = _click(at, "Build the one-page PDF")
    assert not at.exception
    result = at.session_state["pdf"]
    assert result.page_count == 1
    assert Path(result.path).is_file()
    assert any("One-pager ready" in element.value for element in at.success)
    downloads = [d.label for d in at.get("download_button")]
    assert {"Download PDF", "Word (editable)", "JSON"} <= set(downloads)


def test_results_view_shows_the_verdict_without_truncation() -> None:
    at = AppTest.from_file(APP, default_timeout=300).run()
    at = _click(at, "Preview with a sample deck")
    report = at.session_state["outcome"].report
    markup = " ".join(m.value for m in at.markdown)
    # st.metric truncated these to "STR..." / "ADV..."; the pill must not.
    assert f"Verdict: {report.recommendation.value}" in markup
    # The score band is context for the number, shown once, not as a second verdict pill.
    assert f"Score band: {report.score_band.value}" in markup
    assert f">{report.ban_fit.value}</span>" not in markup
    assert report.company_name in markup


def test_offline_run_shows_the_evidence_tabs() -> None:
    at = AppTest.from_file(APP, default_timeout=300).run()
    at = _click(at, "Preview with a sample deck")
    rendered = at.markdown
    assert any("Investment strengths" in m.value for m in rendered)
    assert any("Investor questions" in m.value for m in rendered)


def test_blank_template_can_be_built_from_the_sidebar() -> None:
    at = AppTest.from_file(APP, default_timeout=300).run()
    at = _click(at, "Build blank template")
    assert not at.exception

    template_path = Path(at.session_state["template_pdf"])
    assert template_path.is_file()
    assert "Download blank template" in [d.label for d in at.get("download_button")]
