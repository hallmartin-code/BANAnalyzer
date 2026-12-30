"""Streamlit interface for the BAN pitch deck analyzer.

Run the UI:      streamlit run app.py
Run the demo:    python app.py            (offline sample -> one-page PDF)

This module contains presentation logic only; extraction, analysis, scoring and
rendering all live in their own packages and are reached through ``pipeline``.
"""

from __future__ import annotations

import hmac
import logging
import sys
from pathlib import Path

from analysis.ban_analyzer import AnalysisOutcome, UserOverrides
from config import (
    DEFAULT_INVESTOR_NETWORK,
    MAX_UPLOAD_MB,
    SUPPORTED_EXTENSIONS,
    configure_logging,
    load_config,
)
from models.investment_report import EvidenceStatus, InvestmentReport
from ui import branding
from pipeline import (
    PipelineError,
    RunOptions,
    analyze_upload,
    email_report,
    render_report,
    should_send_email,
)
from utils.file_utils import output_path_for
from utils.text_utils import md_escape

logger = logging.getLogger(__name__)

STATUS_BADGES = {
    EvidenceStatus.STATED_FACT: "🟢 Stated fact",
    EvidenceStatus.ANALYTICAL_CONCLUSION: "🔵 Analytical conclusion",
    EvidenceStatus.UNVERIFIED_CLAIM: "🟠 Unverified claim",
    EvidenceStatus.NOT_STATED: "⚪ Not stated",
}


# --------------------------------------------------------------------------
# Demo mode (no Streamlit, no API key)
# --------------------------------------------------------------------------


def run_demo() -> int:
    """Generate the sample one-page PDF and report on it."""
    configure_logging()
    from samples.sample_data import sample_outcome

    outcome = sample_outcome()
    report = outcome.report
    result = render_report(report, output_path_for(report.company_name))

    print(f"Company:      {report.company_name}")
    print(f"Provider:     {outcome.provider_used}")
    print(f"Score:        {report.overall_score}/100  ({report.investor_readiness}/10)")
    print(f"Verdict:      {report.recommendation.value} ({report.recommendation.meaning})")
    print(f"Score band:   {report.score_band.value}")
    print(f"Engine:       {report.analysis_engine_label}")
    print(f"Validation:   {outcome.validation.summary()}")
    print(f"PDF:          {result.path}  ({result.page_count} page)")
    if result.warnings:
        print("Warnings:     " + "; ".join(result.warnings))
    return 0 if result.is_single_page else 1


# --------------------------------------------------------------------------
# Streamlit UI
# --------------------------------------------------------------------------


def _sidebar(st) -> tuple[UserOverrides, RunOptions]:
    config = load_config()
    st.sidebar.header("Deal details (optional)")
    st.sidebar.caption(
        "Anything you enter here overrides the deck and is labelled 'User provided'."
    )
    overrides = UserOverrides(
        company_name=st.sidebar.text_input("Company name") or None,
        industry=st.sidebar.text_input("Industry") or None,
        round_size=st.sidebar.text_input("Round size", placeholder="$3,000,000") or None,
        security_type=st.sidebar.text_input("Security type", placeholder="SAFE / priced equity")
        or None,
        pre_money_valuation=st.sidebar.text_input("Pre-money valuation") or None,
        amount_raised=st.sidebar.text_input("Amount already raised") or None,
        investor_network=st.sidebar.text_input("Investor network", value=DEFAULT_INVESTOR_NETWORK),
    )

    st.sidebar.header("Analysis engine")
    provider_label = {
        "anthropic": f"Claude ({config.anthropic_model})",
        "openai": f"OpenAI ({config.openai_model})",
        "heuristic": "No API key found",
    }[config.preferred_provider]
    st.sidebar.caption(f"Analysis model: **{provider_label}**")
    use_llm = st.sidebar.toggle(
        "Use AI analysis", value=config.has_llm, disabled=not config.has_llm
    )
    use_vision = st.sidebar.toggle(
        "Transcribe image-heavy slides", value=config.has_llm, disabled=not config.has_llm
    )
    if not config.has_llm:
        st.sidebar.info(
            "Set ANTHROPIC_API_KEY or OPENAI_API_KEY to enable AI analysis. "
            "Rule-based analysis runs without a key."
        )

    send_email = _sidebar_email(st, config)
    _sidebar_template(st)
    return overrides, RunOptions(
        use_llm=use_llm, use_vision=use_vision, send_email=send_email
    )


def _sidebar_email(st, config) -> bool | None:
    """Email-notification status and the per-run send toggle."""
    st.sidebar.header("Email notifications")
    if not config.email_enabled:
        st.sidebar.caption(
            "Not configured. Set RESEND_API_KEY and BAN_EMAIL_TO to email every "
            "completed report."
        )
        return False

    recipients = ", ".join(config.email_to)
    st.sidebar.caption(f"Sending to **{recipients}**")
    return st.sidebar.toggle(
        "Email the report when generated",
        value=config.email_autosend,
        help="Sends the summary and attaches the one-page PDF.",
    )


def _sidebar_template(st) -> None:
    """Offer the blank structure template that every report is built to."""
    from pdf.template import TEMPLATE_FILENAME, generate_template_pdf

    st.sidebar.header("Document template")
    st.sidebar.caption(
        "The blank structure every generated report follows: same sections, same "
        "field slots, no company data."
    )
    if st.sidebar.button("Build blank template"):
        try:
            st.session_state["template_pdf"] = generate_template_pdf().path
        except Exception:
            logger.exception("Template rendering failed")
            st.sidebar.error("The template could not be generated. See logs/ban_analyzer.log.")

    template_path = st.session_state.get("template_pdf")
    if template_path and Path(template_path).is_file():
        st.sidebar.download_button(
            "Download blank template",
            data=Path(template_path).read_bytes(),
            file_name=TEMPLATE_FILENAME,
            mime="application/pdf",
        )


def _send_email(st, outcome: AnalysisOutcome, pdf_path) -> None:
    """Send the report and remember the outcome for this session."""
    with st.spinner("Emailing the report…"):
        try:
            st.session_state["email"] = email_report(outcome, pdf_path)
        except Exception:
            logger.exception("Unhandled email failure")
            st.session_state["email"] = None
            st.warning(
                "The report could not be emailed. The PDF above is unaffected; "
                "details are in the application log."
            )


def _render_email_status(st) -> None:
    """Show what happened to the notification, without hiding a failure."""
    result = st.session_state.get("email")
    if result is None:
        return
    if result.ok:
        detail = f" (attached {result.attachment})" if result.attachment else ""
        st.success(f"📧 {result.message}{detail}")
    else:
        st.warning(
            f"📧 The report was not emailed: {result.message} "
            "The analysis and the PDF are unaffected."
        )


def verdict_logic_markdown(report: InvestmentReport) -> str:
    """The score bands, where this score falls, and what the findings changed."""
    from models.investment_report import BAND_VERDICT, SCORE_BANDS, band_range

    rows = ["| Score | Band | Verdict from the score alone |", "|---|---|---|"]
    for _, band in SCORE_BANDS:
        cells = [band_range(band), band.value, BAND_VERDICT[band].value]
        if band is report.score_band:
            cells = [f"**{c}** ◀" if i == 2 else f"**{c}**" for i, c in enumerate(cells)]
        rows.append("| " + " | ".join(cells) + " |")
    lines = [md_escape(report.band_sentence)]
    if report.recommendation is not report.band_verdict:
        lines.append(
            f"**Without the findings below the verdict would be {report.band_verdict.value}.** "
            f"With them it is **{report.recommendation.value}**."
        )
    else:
        lines.append(f"The verdict is **{report.recommendation.value}**.")
    text = "\n\n".join(lines) + "\n\n" + "\n".join(rows)
    if report.score_overridden and report.override_reasons:
        text += f"\n\n**{md_escape(report.override_heading)}:**\n" + "\n".join(
            f"- {md_escape(reason)}" for reason in report.override_reasons
        )
    return text


def _render_header(st, report: InvestmentReport) -> None:
    branding.verdict_strip(st, report)
    lowered = report.recommendation is not report.band_verdict
    with st.expander("How this verdict was reached", expanded=lowered or report.score_overridden):
        st.markdown(verdict_logic_markdown(report))


def _render_analysis(st, outcome: AnalysisOutcome) -> None:
    report = outcome.report
    left, right = st.columns(2)
    with left:
        st.markdown("**Investment strengths**")
        for item in report.strengths:
            st.markdown(f"- {md_escape(item)}")
        st.markdown("**Top risks**")
        for risk in report.risks:
            st.markdown(
                f"- **{risk.severity.value}/{risk.probability.value}** — {md_escape(risk.risk)}  \n"
                f"  <span style='color:#6B7280'>{md_escape(risk.evidence, html=True)}</span>",
                unsafe_allow_html=True,
            )
    with right:
        st.markdown("**Investment concerns**")
        for item in report.concerns:
            st.markdown(f"- {md_escape(item)}")
        st.markdown("**Deal killers**")
        if report.deal_killers:
            for item in report.deal_killers:
                st.markdown(f"- :red[{md_escape(item)}]")
        else:
            st.markdown("- :gray[No immediate deal killer identified from presentation.]")
        st.markdown("**Investor questions**")
        for item in report.investor_questions:
            st.markdown(f"- {md_escape(item)}")

    st.markdown("**Next milestone**")
    st.markdown(md_escape(report.next_milestone))
    st.markdown(
        f"**Round sufficient to reach it?** `{report.round_sufficiency.value}` — "
        f"{md_escape(report.round_sufficiency_rationale)}"
    )
    st.markdown("**Investment thesis**")
    st.markdown(md_escape(report.investment_thesis))

    st.markdown("**BAN criteria**")
    st.dataframe(
        [
            {
                "Criterion": c.criterion,
                "Rating": c.rating.value,
                "Explanation": c.explanation,
            }
            for c in report.ban_criteria
        ],
        width="stretch",
        hide_index=True,
    )

    st.markdown("**Scorecard**")
    st.dataframe(
        [
            {"Category": key.replace("_", " ").title(), "Score": s.score, "Rationale": s.rationale}
            for key, s in report.scores.as_dict().items()
        ],
        width="stretch",
        hide_index=True,
    )


def _render_extracted(st, outcome: AnalysisOutcome) -> None:
    report = outcome.report
    rows = [
        {
            "Field": name.replace("_", " ").title(),
            "Value": field.display,
            "Status": STATUS_BADGES[field.status],
            "Source": field.source or "—",
            "Confidence": field.confidence_label.value if field.confidence_label else "—",
            "Method": field.method or "—",
        }
        for name, field in report.evidence_fields().items()
    ]
    known = sum(1 for r in rows if r["Value"] != "Not stated")
    st.caption(f"{known} of {len(rows)} fields were supported by the deck.")
    only_found = st.checkbox("Show only fields found in the deck", value=True)
    st.dataframe(
        [r for r in rows if not only_found or r["Value"] != "Not stated"],
        width="stretch",
        hide_index=True,
    )


def _render_evidence(st, outcome: AnalysisOutcome) -> None:
    report, deck = outcome.report, outcome.deck
    st.caption(outcome.validation.summary())
    if outcome.notes:
        with st.expander("Validation adjustments"):
            for note in outcome.notes:
                st.markdown(f"- {md_escape(note)}")

    known = report.known_fields()
    if not known:
        st.info("No decision-critical facts were located in this deck.")
        return

    choice = st.selectbox(
        "Inspect a fact",
        options=list(known),
        format_func=lambda k: f"{k.replace('_', ' ').title()} — {known[k].value}",
    )
    field = known[choice]
    st.markdown(
        f"**Value:** {md_escape(str(field.value))}  \n"
        f"**Source:** {field.source or 'not cited'}  \n"
        f"**Status:** {STATUS_BADGES[field.status]}  \n"
        f"**Confidence:** {field.confidence_label.value if field.confidence_label else '—'}"
    )
    if field.evidence:
        st.markdown("**Evidence quoted from the deck**")
        st.code(field.evidence, language=None)

    slide_number = None
    if field.source and field.source.lower().startswith("slide"):
        digits = "".join(ch for ch in field.source if ch.isdigit())
        slide_number = int(digits) if digits else None
    if slide_number:
        slide = deck.slide(slide_number)
        if slide:
            with st.expander(f"Full text of {slide.label}", expanded=True):
                st.text(slide.text or "(no machine-readable text on this slide)")


def _render_deck(st, outcome: AnalysisOutcome) -> None:
    deck = outcome.deck
    st.caption(
        f"{deck.slide_count} slides, {deck.total_chars:,} characters extracted from "
        f"{deck.source_filename}"
    )
    for warning in deck.warnings:
        st.warning(md_escape(warning))
    for slide in deck.slides:
        flag = " · flagged for visual review" if slide.needs_visual_review else ""
        with st.expander(f"{slide.label}: {md_escape(slide.title or '(untitled)')}{flag}"):
            st.text(slide.text or "(no machine-readable text on this slide)")


def _export(st, kind: str, outcome: AnalysisOutcome) -> bytes:
    """Word/JSON bytes, built once per analysis and cached in the session."""
    from exports import report_docx_bytes, report_json_bytes

    key = f"export_{kind}"
    cached = st.session_state.get(key)
    if cached is not None and cached[0] is outcome:
        return cached[1]
    data = report_docx_bytes(outcome) if kind == "docx" else report_json_bytes(outcome)
    st.session_state[key] = (outcome, data)
    return data


def _password_gate(st) -> bool:
    """Shared-password gate for hosted deployments.

    Inactive unless ``BAN_APP_PASSWORD`` is set. A deployed instance spends the
    owner's API credit on every analysis, so a public URL should not be open.
    Returns True when the session may proceed.
    """
    expected = load_config().app_password
    if not expected:
        return True
    if st.session_state.get("authenticated"):
        return True

    branding.brand_lockup(st)
    st.info("This instance is password protected.")
    entered = st.text_input("Access password", type="password")
    if not entered:
        return False
    if hmac.compare_digest(entered, expected):
        st.session_state["authenticated"] = True
        st.rerun()
    st.error("Incorrect password.")
    return False


def _run_pipeline(st, upload, overrides: UserOverrides, options: RunOptions) -> None:
    """Deck in, one-pager out: analyse, render, and notify in a single action."""
    st.session_state.pop("pdf", None)
    st.session_state.pop("email", None)

    with st.spinner("Reading the deck and analysing the opportunity…"):
        try:
            outcome = analyze_upload(
                upload.getvalue(), upload.name, overrides=overrides, options=options
            )
        except PipelineError as exc:
            st.error(str(exc))
            return
        except Exception:
            logger.exception("Unhandled analysis error")
            st.error("Something went wrong during analysis. See logs/ban_analyzer.log.")
            return
    st.session_state["outcome"] = outcome

    with st.spinner("Building the one-page investor brief…"):
        try:
            st.session_state["pdf"] = render_report(outcome.report)
        except PipelineError as exc:
            st.error(str(exc))
            return

    if should_send_email(options):
        _send_email(st, outcome, st.session_state["pdf"].path)


def _landing(st, overrides: UserOverrides, options: RunOptions) -> None:
    """The upload card: the whole screen before a deck has been analysed."""
    config = load_config()
    branding.brand_lockup(st)

    with st.container(border=True):
        branding.hero(st)

        upload = st.file_uploader(
            "Choose a company deck",
            type=[e.lstrip(".") for e in SUPPORTED_EXTENSIONS],
            label_visibility="collapsed",
        )
        branding.formats_note(st)
        if config.has_llm and options.use_llm:
            model = (
                config.anthropic_model if config.preferred_provider == "anthropic"
                else config.openai_model
            )
            st.caption(f"Analysis model: {model}")
        else:
            st.caption("Analysis: rule-based (no AI model)")

        if st.button(
            "Generate investor one-pager", type="primary", width="stretch",
            disabled=upload is None,
        ):
            _run_pipeline(st, upload, overrides, options)
            st.rerun()

        if st.button("Preview with a sample deck", width="stretch"):
            from samples.sample_data import sample_outcome

            with st.spinner("Running the offline sample…"):
                st.session_state["outcome"] = sample_outcome()
                st.session_state.pop("pdf", None)
                st.session_state.pop("email", None)
            st.rerun()

        branding.disclosure(
            st,
            ai_enabled=config.has_llm and options.use_llm,
            # Follows the sidebar switch: no "is emailed to" when it is off.
            email_recipients=config.email_to if should_send_email(options) else (),
        )


def _results(st, outcome: AnalysisOutcome, options: RunOptions) -> None:
    """Everything after a deck has been analysed."""
    config = load_config()
    branding.brand_lockup(st)

    if outcome.llm_error:
        st.error(
            md_escape(
                f"Claude's analysis failed: {outcome.llm_error}. This entire report was produced "
                "by the rule-based engine, which reads the deck less completely. Re-run the "
                "analysis before relying on it."
            )
        )
    elif outcome.report.rule_filled_sections:
        st.warning(
            "Claude did not supply every section. Filled by the rule-based engine: "
            + ", ".join(outcome.report.rule_filled_sections)
            + "."
        )
    for warning in outcome.report.extraction_warnings:
        st.info(md_escape(warning))

    _render_header(st, outcome.report)

    branding.section(st, "Investor one-pager")
    result = st.session_state.get("pdf")
    if result is None:
        if st.button("Build the one-page PDF", type="primary"):
            try:
                st.session_state["pdf"] = render_report(outcome.report)
                if should_send_email(options):
                    _send_email(st, outcome, st.session_state["pdf"].path)
                st.rerun()
            except PipelineError as exc:
                st.error(str(exc))
    else:
        status = "one page" if result.is_single_page else f"⚠️ {result.page_count} pages"
        st.success(f"One-pager ready ({status}).")
        for warning in result.warnings:
            st.warning(warning)
        stem = Path(result.path).stem
        # Two short rows rather than five narrow columns: with the sidebar open,
        # five columns cut the labels to "Downl..." and "Screen an...".
        actions = st.columns(3)
        with actions[0]:
            st.download_button(
                "Download PDF",
                data=Path(result.path).read_bytes(),
                file_name=Path(result.path).name,
                mime="application/pdf",
                type="primary",
                width="stretch",
            )
        with actions[1]:
            st.download_button(
                "Word (editable)",
                data=_export(st, "docx", outcome),
                file_name=f"{stem}.docx",
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                width="stretch",
            )
        with actions[2]:
            st.download_button(
                "JSON",
                data=_export(st, "json", outcome),
                file_name=f"{stem}.json",
                mime="application/json",
                width="stretch",
            )
        more = st.columns(3)
        with more[0]:
            if config.email_enabled and st.button("Email report", width="stretch"):
                _send_email(st, outcome, result.path)
        with more[1]:
            if st.button("Screen another deck", width="stretch"):
                for key in ("outcome", "pdf", "email"):
                    st.session_state.pop(key, None)
                st.rerun()
        _render_email_status(st)

    branding.section(st, "Screening detail")
    tabs = st.tabs(["Analysis", "Extracted data", "Evidence / source slides", "Deck text"])
    with tabs[0]:
        _render_analysis(st, outcome)
    with tabs[1]:
        _render_extracted(st, outcome)
    with tabs[2]:
        _render_evidence(st, outcome)
    with tabs[3]:
        _render_deck(st, outcome)


def main() -> None:  # pragma: no cover - UI wiring
    import streamlit as st

    configure_logging()
    has_result = "outcome" in st.session_state
    st.set_page_config(
        page_title="Baylor Angel Network — Investor Review Tool",
        page_icon="🟢",
        layout="wide" if has_result else "centered",
        initial_sidebar_state="expanded" if has_result else "collapsed",
    )
    branding.apply_theme(st, landing=not has_result)

    if not _password_gate(st):
        return

    overrides, options = _sidebar(st)

    outcome: AnalysisOutcome | None = st.session_state.get("outcome")
    if outcome is None:
        _landing(st, overrides, options)
    else:
        _results(st, outcome, options)
    branding.footer(st)


def _running_under_streamlit() -> bool:
    """True only when this module is executing inside ``streamlit run``."""
    if "streamlit" not in sys.modules:  # CLI demo: never import streamlit
        return False
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        return get_script_run_ctx() is not None
    except Exception:
        return False


if _running_under_streamlit():  # pragma: no cover - UI wiring
    main()
elif __name__ == "__main__":
    sys.exit(run_demo())
