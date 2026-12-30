"""Baylor Angel Network visual identity for the Streamlit interface.

The design is a port of the supplied HTML mockup: cream page wash with soft
radial highlights, a brand lockup, and a single white card carrying a
green/gold top rule, a serif headline, the context strip, the upload dropzone,
and the call to action.

Streamlit will not let arbitrary widgets nest inside raw HTML, so the card is
built the other way round: ``st.container(border=True)`` provides the element and
CSS turns it into the card, while the native widgets (uploader, buttons) are
restyled in place. Selectors target ``data-testid`` attributes -- the most stable
hooks Streamlit exposes -- and the card is matched with ``:has(.ban-eyebrow)`` so
only the landing card is affected.
"""

from __future__ import annotations

from config import MAX_UPLOAD_MB, SUPPORTED_EXTENSIONS

# --------------------------------------------------------------------------
# Brand tokens (from the mockup)
# --------------------------------------------------------------------------
BAYLOR_GREEN = "#154734"
BAYLOR_GREEN_DARK = "#0D3426"
BAYLOR_GREEN_DEEP = "#08271D"
BAYLOR_GOLD = "#FFB81C"
BAYLOR_GOLD_SOFT = "#FFD166"
CREAM = "#FBFAF5"
WHITE = "#FFFFFF"
INK = "#17312A"
MUTED = "#6E7D77"
LINE = "#D9E1DD"

SERIF = "Georgia, 'Times New Roman', serif"
SANS = "Helvetica, Arial, sans-serif"

CONTEXT_ITEMS: tuple[tuple[str, str], ...] = (
    ("Early-Stage Capital", "Investment Network"),
    ("Collaborative Review", "Investor Experience"),
    ("Hands-On Learning", "Student Analysts"),
)


def supported_formats_line() -> str:
    """Format list driven by configuration, so the copy cannot drift."""
    formats = " · ".join(f"<b>{ext}</b>" for ext in SUPPORTED_EXTENSIONS)
    return f"{formats} &nbsp;·&nbsp; up to {MAX_UPLOAD_MB} MB"


# --------------------------------------------------------------------------
# CSS
# --------------------------------------------------------------------------


def _base_css() -> str:
    return f"""
    <style>
      /* ---------- page wash ---------- */
      [data-testid="stAppViewContainer"] {{
        background:
          radial-gradient(700px 420px at 8% 4%, rgba(255,184,28,.12), transparent 58%),
          radial-gradient(760px 500px at 92% 94%, rgba(21,71,52,.10), transparent 62%),
          {CREAM};
      }}
      [data-testid="stHeader"] {{ background: transparent; }}
      [data-testid="stMainBlockContainer"] {{ padding-top: 2.4rem; }}

      html, body, [data-testid="stAppViewContainer"] {{
        color: {INK};
        font-family: {SANS};
      }}

      /* ---------- brand lockup ---------- */
      .ban-brand {{
        display: flex; align-items: center; gap: 14px; margin: 0 0 22px 2px;
      }}
      .ban-mark {{
        width: 42px; height: 42px; border-radius: 50%;
        background: {BAYLOR_GREEN}; color: {BAYLOR_GOLD};
        display: flex; align-items: center; justify-content: center;
        font-family: {SERIF}; font-size: 19px; font-weight: 700; letter-spacing: -.05em;
        box-shadow: 0 8px 18px rgba(21,71,52,.18);
      }}
      .ban-brand-word {{
        color: {BAYLOR_GREEN}; font-family: {SERIF};
        font-size: 17px; font-weight: 700; line-height: 1.08;
      }}
      .ban-brand-word span {{
        display: block; margin-top: 4px; font-family: {SANS};
        font-size: 10px; font-weight: 700; color: #6D776F;
        letter-spacing: .16em; text-transform: uppercase;
      }}

      /* ---------- typography ---------- */
      .ban-eyebrow {{
        display: flex; align-items: center; gap: 9px; margin-bottom: 14px;
        color: {BAYLOR_GREEN}; font-size: 11px; line-height: 1; font-weight: 700;
        letter-spacing: .16em; text-transform: uppercase;
      }}
      .ban-eyebrow::before {{
        content: ""; width: 8px; height: 8px; border-radius: 50%;
        background: {BAYLOR_GOLD}; box-shadow: 0 0 0 4px rgba(255,184,28,.18);
      }}
      .ban-h1 {{
        margin: 0 0 14px; color: {BAYLOR_GREEN_DARK}; font-family: {SERIF};
        font-size: 31px; font-weight: 700; line-height: 1.18; letter-spacing: -.025em;
      }}
      .ban-h1 .arrow {{ color: #9AA7A1; font-weight: 400; margin: 0 5px; }}
      .ban-h1 .to {{ color: {BAYLOR_GREEN}; }}
      .ban-lede {{
        margin: 0 0 26px; max-width: 50ch; color: #53675F;
        font-size: 15px; line-height: 1.65;
      }}

      /* ---------- context strip ---------- */
      .ban-context {{
        display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 0 0 22px;
      }}
      .ban-context-item {{
        border: 1px solid #E5EAE7; border-radius: 10px; padding: 10px 12px;
        background: #FCFDFB; text-align: center; color: {BAYLOR_GREEN_DARK};
        font-size: 11px; line-height: 1.25; font-weight: 700; letter-spacing: .02em;
      }}
      .ban-context-item span {{
        display: block; margin-top: 3px; color: #85918C; font-size: 9px;
        font-weight: 700; letter-spacing: .10em; text-transform: uppercase;
      }}

      /* ---------- upload dropzone ---------- */
      [data-testid="stFileUploaderDropzone"] {{
        border: 1.5px dashed #B9C8C1; border-radius: 14px;
        background: linear-gradient(180deg, #FCFDFB, #F8FAF8);
        padding: 26px 22px;
        transition: border-color .18s ease, background .18s ease;
      }}
      [data-testid="stFileUploaderDropzone"]:hover {{
        border-color: {BAYLOR_GREEN}; background: #F7FAF8;
      }}
      [data-testid="stFileUploaderDropzoneInstructions"] {{ color: #7D8A84; }}
      [data-testid="stFileUploaderDropzoneInstructions"] span {{
        color: {BAYLOR_GREEN_DARK}; font-size: 15px; font-weight: 700;
      }}
      [data-testid="stFileUploaderDropzoneInstructions"] small {{
        color: #7D8A84; font-size: 11.5px;
      }}
      [data-testid="stFileUploaderDropzone"] svg {{ fill: {BAYLOR_GREEN}; }}
      [data-testid="stFileUploader"] label {{ display: none; }}

      /* ---------- buttons ---------- */
      .stButton > button, .stDownloadButton > button,
      [data-testid="stFileUploaderDropzone"] button {{
        border-radius: 10px; font-weight: 700; letter-spacing: .01em;
        border: 1px solid {BAYLOR_GREEN}; color: {BAYLOR_GREEN};
        background: {WHITE}; transition: background .15s ease, transform .15s ease;
      }}
      .stButton > button:hover, .stDownloadButton > button:hover,
      [data-testid="stFileUploaderDropzone"] button:hover {{
        background: #F1F6F3; color: {BAYLOR_GREEN_DARK}; border-color: {BAYLOR_GREEN_DARK};
      }}
      .stButton > button[kind="primary"], .stDownloadButton > button[kind="primary"] {{
        background: {BAYLOR_GREEN}; color: {WHITE}; border: none;
        padding: 14px 20px; font-size: 15px;
        box-shadow: 0 12px 24px -14px rgba(21,71,52,.7);
      }}
      .stButton > button[kind="primary"]:hover {{
        background: #1B5A42; color: {WHITE}; transform: translateY(-1px);
      }}
      .stButton > button[kind="primary"]:active {{ transform: translateY(0); }}
      .stButton > button:focus-visible, .stDownloadButton > button:focus-visible {{
        outline: 3px solid rgba(255,184,28,.55); outline-offset: 2px;
      }}

      /* ---------- disclosure + footer ---------- */
      .ban-disclosure {{
        margin-top: 20px; padding-top: 16px; border-top: 1px solid #E4E9E6;
        color: #7A8781; font-size: 11.5px; line-height: 1.6;
      }}
      .ban-disclosure strong {{ color: #51645C; }}
      .ban-footer {{
        margin-top: 20px; text-align: center; color: #77857F; font-size: 10.5px;
        font-weight: 700; letter-spacing: .11em; text-transform: uppercase;
      }}
      .ban-footer span {{ color: {BAYLOR_GREEN}; }}

      /* ---------- verdict strip ---------- */
      .ban-verdict {{ margin: 6px 0 4px; }}
      .ban-company {{
        font-family: {SERIF}; font-size: 28px; font-weight: 700;
        color: {BAYLOR_GREEN_DARK}; letter-spacing: -.02em; line-height: 1.15;
      }}
      .ban-company-tagline {{
        color: #53675F; font-size: 14px; font-style: italic; margin-top: 2px;
      }}
      .ban-verdict-row {{
        display: flex; align-items: center; flex-wrap: wrap; gap: 10px 18px;
        margin-top: 14px; padding-bottom: 14px; border-bottom: 1px solid {LINE};
      }}
      .ban-score {{
        font-family: {SERIF}; font-size: 34px; font-weight: 700; line-height: 1;
      }}
      .ban-score span {{ font-size: 15px; color: {MUTED}; font-family: {SANS}; }}
      .ban-pill {{
        color: {WHITE}; font-size: 11px; font-weight: 700; letter-spacing: .06em;
        padding: 5px 10px; border-radius: 3px; white-space: nowrap;
      }}
      .ban-fact {{ line-height: 1.25; }}
      .ban-fact span {{
        display: block; color: {MUTED}; font-size: 9px; font-weight: 700;
        letter-spacing: .12em; text-transform: uppercase;
      }}
      .ban-fact b {{ color: {BAYLOR_GREEN_DARK}; font-size: 14px; }}
      .ban-fact b.ban-unset {{ color: #8A9099; font-weight: 400; }}
      .ban-verdict-note {{ color: #53675F; font-size: 12.5px; margin-top: 8px; }}

      /* ---------- results chrome ---------- */
      .ban-section {{
        display: flex; align-items: center; gap: 9px; margin: 26px 0 10px;
        color: {BAYLOR_GREEN}; font-size: 11px; font-weight: 700;
        letter-spacing: .16em; text-transform: uppercase;
      }}
      .ban-section::after {{
        content: ""; flex: 1; height: 1px; background: {LINE};
      }}
      [data-testid="stSidebar"] {{
        background: {WHITE}; border-right: 1px solid {LINE};
      }}
      [data-testid="stSidebar"] h2 {{
        color: {BAYLOR_GREEN}; font-family: {SANS}; font-size: 12px;
        font-weight: 700; letter-spacing: .12em; text-transform: uppercase;
      }}
      [data-testid="stMetricValue"] {{ color: {BAYLOR_GREEN_DARK}; }}
      /* Button labels wrap instead of being cut to "Downl..." in narrow columns. */
      [data-testid="stBaseButton-primary"] p, [data-testid="stBaseButton-secondary"] p,
      .stButton button p, .stDownloadButton button p {{
        white-space: normal; overflow: visible; text-overflow: clip; line-height: 1.25;
      }}
      /* Long report text (risks, questions) wraps inside its column. */
      [data-testid="stMarkdownContainer"] {{ overflow-wrap: anywhere; }}
      [data-testid="stTabs"] button[aria-selected="true"] {{ color: {BAYLOR_GREEN}; }}
      [data-testid="stTabs"] [data-baseweb="tab-highlight"] {{ background: {BAYLOR_GOLD}; }}
    </style>
    """


def _landing_css() -> str:
    """The mockup's card: a bordered container, with the brand lockup outside it."""
    icon = _DOC_ICON_DATA_URI
    return f"""
    <style>
      [data-testid="stMainBlockContainer"] {{ max-width: 690px; padding-top: 3rem; }}

      /* ---------- the card ---------- */
      [data-testid="stLayoutWrapper"]:has(.ban-eyebrow) {{
        position: relative; overflow: hidden;
        background: rgba(255,255,255,.96);
        border: 1px solid {LINE};
        border-radius: 20px;
        padding: 40px 46px 34px;
        box-shadow: 0 28px 70px -34px rgba(8,39,29,.35);
      }}
      [data-testid="stLayoutWrapper"]:has(.ban-eyebrow)::before {{
        content: ""; position: absolute; top: 0; left: 0; right: 0; height: 7px;
        background: linear-gradient(90deg, {BAYLOR_GREEN} 0 73%, {BAYLOR_GOLD} 73% 100%);
      }}
      /* the container's own border would draw a second card inside the first */
      [data-testid="stLayoutWrapper"]:has(.ban-eyebrow) [data-testid="stVerticalBlock"],
      [data-testid="stLayoutWrapper"]:has(.ban-eyebrow) [data-testid="stLayoutWrapper"] {{
        border: none; box-shadow: none; background: transparent;
        padding: 0; border-radius: 0;
      }}

      /* ---------- dropzone: replace Streamlit's copy with the mockup's ---------- */
      [data-testid="stFileUploaderDropzone"] {{
        flex-direction: column; align-items: center; justify-content: center;
        gap: 10px; padding: 30px 24px; text-align: center;
      }}
      [data-testid="stFileUploaderDropzoneInstructions"] {{ display: none; }}
      [data-testid="stFileUploaderDropzone"]::before {{
        content: "";
        width: 42px; height: 42px; border-radius: 50%;
        background: rgba(255,184,28,.14) url("{icon}") no-repeat center / 19px 19px;
        border: 1px solid rgba(255,184,28,.45);
      }}
      [data-testid="stFileUploaderDropzone"] > span {{ order: 3; }}
      [data-testid="stFileUploaderDropzone"]::after {{
        order: 2;
        content: "Choose a company deck";
        color: {BAYLOR_GREEN_DARK}; font-size: 15px; font-weight: 700;
      }}
      [data-testid="stFileUploaderFile"] {{ font-size: 12px; }}
      .ban-formats {{
        margin: 8px 0 2px; text-align: center; color: #7D8A84; font-size: 11.5px;
      }}
      .ban-formats b {{ color: #4E625A; font-weight: 700; }}
    </style>
    """


#: Inline document glyph, matching the mockup's dropzone icon.
_DOC_ICON_DATA_URI = (
    "data:image/svg+xml;utf8,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' "
    "stroke='%23154734' stroke-width='1.7' stroke-linecap='round' stroke-linejoin='round'%3E"
    "%3Cpath d='M14 3v4a1 1 0 0 0 1 1h4'/%3E"
    "%3Cpath d='M17 21H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h7l5 5v11a2 2 0 0 1-2 2Z'/%3E%3C/svg%3E"
)


def formats_note(st) -> None:
    """The accepted formats and size cap, driven by configuration."""
    st.markdown(
        f'<div class="ban-formats">{supported_formats_line()}</div>',
        unsafe_allow_html=True,
    )


# --------------------------------------------------------------------------
# Fragments
# --------------------------------------------------------------------------


def apply_theme(st, landing: bool) -> None:
    """Inject the stylesheet. ``landing`` switches on the card treatment."""
    st.markdown(_base_css(), unsafe_allow_html=True)
    if landing:
        st.markdown(_landing_css(), unsafe_allow_html=True)


def brand_lockup(st) -> None:
    st.markdown(
        '<div class="ban-brand">'
        '<div class="ban-mark" aria-hidden="true">BAN</div>'
        '<div class="ban-brand-word">Baylor Angel Network<span>Invest Better</span></div>'
        "</div>",
        unsafe_allow_html=True,
    )


def hero(st) -> None:
    """Eyebrow, headline, lede and the three context tiles."""
    context = "".join(
        f'<div class="ban-context-item">{title}<span>{sub}</span></div>'
        for title, sub in CONTEXT_ITEMS
    )
    st.markdown(
        '<div class="ban-eyebrow">Investor Review Tool</div>'
        '<div class="ban-h1">Pitch Deck<span class="arrow">→</span>'
        '<span class="to">Investor One-Pager</span></div>'
        '<p class="ban-lede">Turn a company pitch deck into a concise, structured investor '
        "brief designed to support screening, discussion, and diligence.</p>"
        f'<div class="ban-context" aria-label="Baylor Angel Network focus">{context}</div>',
        unsafe_allow_html=True,
    )


#: Semantic colours for verdict pills, matching the PDF's palette.
VERDICT_COLORS: dict[str, str] = {
    "STRONG": BAYLOR_GREEN,
    "ADVANCE TO SCREENING": BAYLOR_GREEN,
    "MODERATE": "#B0771B",
    "ADVANCE WITH CONDITIONS": "#B0771B",
    "UNCLEAR": "#B0771B",
    "WEAK": "#9B2C2C",
    "LIKELY PASS": "#9B2C2C",
    "DECLINE": "#9B2C2C",
    "REVISIT AFTER MILESTONES": "#9B2C2C",
    "PASS": "#9B2C2C",
}


def verdict_color(label: str) -> str:
    key = (label or "").upper()
    for needle, colour in VERDICT_COLORS.items():
        if needle in key:
            return colour
    return "#8A9099"


def verdict_strip(st, report) -> None:
    """Company identity plus the headline verdict, as pills rather than metrics.

    ``st.metric`` truncates long values ("ADVANCE WITH CONDITIONS" became
    "ADV..."), so the verdict is rendered directly.
    """
    from utils.text_utils import md_escape

    rec = report.recommendation.value
    facts = [
        ("Raise", report.raise_amount.display),
        ("Valuation", report.valuation.display),
        ("Stage", report.stage.display),
    ]
    fact_html = "".join(
        f'<div class="ban-fact"><span>{label}</span>'
        f'<b class="{"ban-unset" if value == "Not stated" else ""}">'
        f"{md_escape(value, html=True)}</b></div>"
        for label, value in facts
    )
    tagline = (
        f'<div class="ban-company-tagline">{md_escape(report.tagline, html=True)}</div>'
        if report.tagline else ""
    )
    # One verdict. The score band is context for the number, not a second verdict.
    st.markdown(
        f'<div class="ban-verdict">'
        f'<div class="ban-company">{md_escape(report.company_name, html=True)}</div>{tagline}'
        f'<div class="ban-verdict-row">'
        f'<div class="ban-score" style="color:{verdict_color(rec)}">'
        f'{report.overall_score:.0f}<span>/100</span></div>'
        f'<span class="ban-pill" style="background:{verdict_color(rec)}">Verdict: {rec}</span>'
        f"{fact_html}</div>"
        f'<div class="ban-verdict-note">{md_escape(report.recommendation.meaning, html=True)} '
        f"Score band: {report.score_band.value}. "
        f"Analysis: {md_escape(report.analysis_engine_label, html=True)}.</div>"
        f"</div>",
        unsafe_allow_html=True,
    )


def section(st, title: str) -> None:
    """A branded rule-and-label heading for the results view."""
    st.markdown(f'<div class="ban-section">{title}</div>', unsafe_allow_html=True)


def disclosure(st, *, ai_enabled: bool, email_recipients: tuple[str, ...]) -> None:
    """Data-handling statement describing what the app actually does."""
    parts = [
        "Uploaded decks are written to a temporary directory, read once, and deleted "
        "when processing finishes; they are not retained on the server."
    ]
    if ai_enabled:
        parts.append(
            "Deck text and, where a slide carries no readable text, a rendered image of "
            "that slide, are sent to the Anthropic API for analysis."
        )
    if email_recipients:
        parts.append(
            "The finished one-pager is emailed to " + ", ".join(email_recipients) + "."
        )
    parts.append(
        "Treat every deck as confidential and follow the network's confidentiality and "
        "document-retention practices."
    )
    st.markdown(
        f'<div class="ban-disclosure"><strong>Data handling:</strong> {" ".join(parts)}</div>',
        unsafe_allow_html=True,
    )


def footer(st) -> None:
    st.markdown(
        '<div class="ban-footer"><span>Baylor Angel Network</span> · Investor Network · '
        "Experience · Collaboration</div>",
        unsafe_allow_html=True,
    )
