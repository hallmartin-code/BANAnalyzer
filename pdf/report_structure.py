"""Canonical structure of the one-page BAN screening report.

This module is the single source of truth for *what the document contains* --
its regions, sections, ordered fields, placeholders, allowed enum values, and
item limits.  It holds no company data of any kind.

Three consumers read it:

* :mod:`pdf.pdf_generator` derives the section titles it validates against.
* :mod:`pdf.template` renders the blank template PDF from the placeholders here.
* ``templates/report_structure.json`` / ``REPORT_STRUCTURE.md`` are generated
  from it, so the published spec can never drift from the code.

Every field named here must exist on
:class:`~models.investment_report.InvestmentReport` (enforced by the tests).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from config import NOT_STATED, TEMPLATE_DIR

# --------------------------------------------------------------------------
# Vocabulary
# --------------------------------------------------------------------------

#: How a field is populated and how much trust it carries.
FIELD_KINDS: tuple[str, ...] = (
    "evidence",  # EvidenceField: value + status + source slide + quote + confidence
    "text",      # free text produced by the analysis
    "score",     # 0-10 category score
    "enum",      # one of a fixed set of values
    "number",    # computed number
    "list",      # ordered list of one-sentence strings
    "record",    # list of structured records (e.g. risks)
    "constant",  # fixed chrome that never varies between reports
)

#: The epistemic status every ``evidence`` field must carry.
EVIDENCE_STATUSES: tuple[str, ...] = (
    "STATED_FACT",
    "ANALYTICAL_CONCLUSION",
    "UNVERIFIED_CLAIM",
    "NOT_STATED",
)

CONFIDENCE_LEVELS: tuple[str, ...] = ("HIGH", "MEDIUM", "LOW")

#: Applies to every ``evidence`` field in the document.
EVIDENCE_CONTRACT: dict[str, str] = {
    "value": "The extracted value, or omitted entirely when absent from the deck.",
    "status": " | ".join(EVIDENCE_STATUSES),
    "source": "Citation of the originating slide, formatted 'Slide N'.",
    "evidence": "Verbatim supporting text quoted from that slide.",
    "confidence": " | ".join(CONFIDENCE_LEVELS),
    "method": "How the value was obtained: regex | keyword | llm | vision | user.",
    "fallback": (
        f'When the deck does not state the fact, the document prints "{NOT_STATED}" '
        "in grey. No benchmark, average, or inferred value is ever substituted."
    ),
}


@dataclass(frozen=True)
class FieldSpec:
    """One field slot in the document."""

    key: str  # attribute on InvestmentReport
    label: str  # printed label
    placeholder: str  # what the blank template prints
    kind: str = "evidence"
    required: bool = True
    allowed_values: tuple[str, ...] = ()
    max_chars: int | None = None
    notes: str = ""


@dataclass(frozen=True)
class SectionSpec:
    """One titled block of the document."""

    id: str
    title: str  # printed heading ("" for untitled chrome such as the header)
    region: str  # header | full_width | left_column | right_column | footer
    layout: str  # identity_block | metric_strip | paragraph | score_grid | ...
    fields: tuple[FieldSpec, ...] = ()
    min_items: int | None = None
    max_items: int | None = None
    empty_state: str = ""
    notes: str = ""


@dataclass(frozen=True)
class PageSpec:
    """Physical page and typographic contract."""

    page_size: str = "US Letter"
    orientation: str = "landscape"
    width_in: float = 11.0
    height_in: float = 8.5
    page_count: int = 1
    margins_pt: dict[str, float] = field(
        default_factory=lambda: {"x": 24.0, "top": 22.0, "bottom": 20.0}
    )
    column_split: str = "52% left / 48% right beneath the full-width thesis"
    font_family: str = "Helvetica (regular / bold / oblique)"
    font_sizes_pt: dict[str, float] = field(
        default_factory=lambda: {
            "micro": 5.6,
            "small": 6.6,
            "label": 6.4,
            "body": 7.6,
            "section": 8.2,
            "metric": 10.5,
            "header": 21.0,
        }
    )
    fit_policy: str = (
        "Font sizes and spacing are scaled between 0.78x and 1.18x, and low-priority "
        "text is condensed in up to three stages, until all sections fit one page. "
        "A two-page result is an error, never a silent outcome."
    )


@dataclass(frozen=True)
class DocumentStructure:
    """The whole document: page contract plus ordered sections."""

    name: str
    version: str
    description: str
    page: PageSpec
    sections: tuple[SectionSpec, ...]
    color_semantics: dict[str, str]
    evidence_contract: dict[str, str]

    # -- helpers ---------------------------------------------------------
    def section(self, section_id: str) -> SectionSpec | None:
        return next((s for s in self.sections if s.id == section_id), None)

    def titled_sections(self) -> tuple[SectionSpec, ...]:
        return tuple(s for s in self.sections if s.title)

    def required_section_titles(self) -> tuple[str, ...]:
        """Uppercase headings that must be present in a rendered report."""
        return tuple(s.title.upper() for s in self.titled_sections())

    def field_keys(self) -> tuple[str, ...]:
        return tuple(f.key for s in self.sections for f in s.fields)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)


# --------------------------------------------------------------------------
# The structure
# --------------------------------------------------------------------------

COLOR_SEMANTICS: dict[str, str] = {
    "strong_positive": "dark green  #1E6B3C - score >= 7.0, STRONG FIT, YES, ADVANCE",
    "moderate_watch": "amber       #B0771B - score 5.0-6.9, MODERATE FIT, UNCLEAR, conditions",
    "weak_concern": "muted red   #9B2C2C - score < 5.0, WEAK FIT, LIKELY PASS, DECLINE, NO, deal killers",
    "unknown": "grey        #8A9099 - Not stated / no evidence / zero score",
    "rule": "Colour is semantic only. No decorative colour is used anywhere.",
}

DOCUMENT_STRUCTURE = DocumentStructure(
    name="BAN One-Page Investment Screening Report",
    version="1.0",
    description=(
        "Structure template for the single-page investment screening report produced "
        "from any uploaded pitch deck. Defines regions, sections, field slots, allowed "
        "values, and limits. Contains no company-specific content."
    ),
    page=PageSpec(),
    color_semantics=COLOR_SEMANTICS,
    evidence_contract=EVIDENCE_CONTRACT,
    sections=(
        # ---------------------------------------------------------------- header
        SectionSpec(
            id="identity",
            title="",
            region="header",
            layout="identity_block",
            notes="Company identity on the left, headline verdict on the right.",
            fields=(
                FieldSpec(
                    key="company_name",
                    label="Company",
                    placeholder="[COMPANY NAME]",
                    kind="text",
                    max_chars=120,
                    notes="Falls back to the source filename if the deck states no name.",
                ),
                FieldSpec(
                    key="tagline",
                    label="Tagline",
                    placeholder="[One-line positioning statement taken from the deck]",
                    kind="text",
                    required=False,
                    max_chars=130,
                    notes="If the deck has no tagline, the investment thesis is shown here.",
                ),
                FieldSpec(
                    key="recommendation",
                    label="Verdict",
                    placeholder="[VERDICT]",
                    kind="enum",
                    allowed_values=(
                        "ADVANCE TO SCREENING",
                        "ADVANCE WITH CONDITIONS",
                        "REVISIT AFTER MILESTONES",
                        "DECLINE (PASS)",
                    ),
                    notes="The one screening verdict. DECLINE (PASS) means do not advance.",
                ),
                FieldSpec(
                    key="overall_score",
                    label="Investor readiness",
                    placeholder="[XX]/100",
                    kind="number",
                    notes="Weighted 0-100 score across the fourteen scoring categories.",
                ),
            ),
        ),
        # ------------------------------------------------------------ deal strip
        SectionSpec(
            id="deal_strip",
            title="",
            region="header",
            layout="metric_strip",
            notes="Six equal cells directly beneath the company name.",
            fields=(
                FieldSpec("industry", "Industry", "[Industry]"),
                FieldSpec("stage", "Stage", "[Stage]"),
                FieldSpec("raise_amount", "Raise", "[Amount being raised]"),
                FieldSpec("valuation", "Valuation", "[Pre-money valuation]"),
                FieldSpec("security_type", "Security", "[Security / instrument]"),
                FieldSpec(
                    key="investor_network",
                    label="Network",
                    placeholder="[Investor network]",
                    kind="constant",
                    notes="Defaults to Baylor Angel Network; overridable per run.",
                ),
            ),
        ),
        # ---------------------------------------------------------------- thesis
        SectionSpec(
            id="investment_thesis",
            title="Investment Thesis",
            region="full_width",
            layout="paragraph",
            max_items=3,
            notes="50-75 words, analytical rather than promotional. Max three lines.",
            fields=(
                FieldSpec(
                    key="investment_thesis",
                    label="Investment thesis",
                    placeholder=(
                        "[50-75 word analytical thesis: what the company does, what the deck "
                        "evidences, what defensibility rests on, what the market is sized at, "
                        "and what screening turns on.]"
                    ),
                    kind="text",
                ),
            ),
        ),
        # -------------------------------------------------------------- snapshot
        SectionSpec(
            id="investment_snapshot",
            title="Investment Snapshot",
            region="left_column",
            layout="score_grid",
            min_items=8,
            max_items=8,
            notes=(
                "Eight tiles in two rows of four: label, 0-10 value, proportional bar. "
                "These eight are drawn from the fourteen-category scorecard; the other six "
                "(problem & solution, business model, differentiation, financing terms, "
                "mission & ethics, pitch deck quality) feed the weighted score and are "
                "inspectable in the application but not printed here."
            ),
            fields=(
                FieldSpec("scores.team", "Team", "[0-10]", kind="score"),
                FieldSpec("scores.traction", "Traction", "[0-10]", kind="score"),
                FieldSpec("scores.market", "Market", "[0-10]", kind="score"),
                FieldSpec("scores.scalability", "Scalability", "[0-10]", kind="score"),
                FieldSpec("scores.defensibility", "Defensibility", "[0-10]", kind="score"),
                FieldSpec("scores.go_to_market", "GTM", "[0-10]", kind="score"),
                FieldSpec("scores.financial_credibility", "Financials", "[0-10]", kind="score"),
                FieldSpec("scores.exit_potential", "Exit", "[0-10]", kind="score"),
            ),
        ),
        # --------------------------------------------------------- key metrics
        SectionSpec(
            id="key_deal_metrics",
            title="Key Deal Metrics",
            region="right_column",
            layout="kv_table",
            min_items=9,
            max_items=9,
            notes=(
                "Fixed nine rows in this order. Traction categories are never merged: "
                "contracted revenue, pipeline, pilots, and letters of intent are held as "
                "separate fields and are not folded into Revenue or Customers."
            ),
            fields=(
                FieldSpec("revenue", "Revenue", "[Revenue / ARR]"),
                FieldSpec("growth", "Revenue growth", "[Growth rate]"),
                FieldSpec("customers", "Customers", "[Paying customer count]"),
                FieldSpec("tam", "TAM", "[Total addressable market]"),
                FieldSpec("gross_margin", "Gross margin", "[Gross margin]"),
                FieldSpec("capital_raised", "Capital raised", "[Capital raised to date]"),
                FieldSpec("raise_amount", "Current raise", "[Amount being raised]"),
                FieldSpec("valuation", "Valuation", "[Pre-money valuation]"),
                FieldSpec("runway", "Runway (round)", "[Runway the round provides]"),
            ),
        ),
        # -------------------------------------------------------------- strengths
        SectionSpec(
            id="investment_strengths",
            title="Investment Strengths",
            region="left_column",
            layout="bullets",
            min_items=1,
            max_items=5,
            notes=(
                "Up to five reasons an investor could become interested, strongest first. "
                "One sentence each, each citing the slide it rests on."
            ),
            fields=(
                FieldSpec(
                    key="strengths",
                    label="Strength",
                    placeholder="[Strength N - one sentence, evidence-backed, citing (Slide N)]",
                    kind="list",
                ),
            ),
        ),
        # --------------------------------------------------------------- concerns
        SectionSpec(
            id="investment_concerns",
            title="Investment Concerns",
            region="right_column",
            layout="bullets",
            min_items=1,
            max_items=5,
            notes="Up to five issues most likely to prevent investment, most material first.",
            fields=(
                FieldSpec(
                    key="concerns",
                    label="Concern",
                    placeholder="[Concern N - one sentence naming the gap or the risk it creates]",
                    kind="list",
                ),
            ),
        ),
        # ----------------------------------------------------------- deal killers
        SectionSpec(
            id="deal_killers",
            title="Deal Killers",
            region="right_column",
            layout="bullets",
            min_items=0,
            max_items=3,
            empty_state="No immediate deal killer identified from presentation.",
            notes=(
                "Zero to three. The section may legitimately be empty; a deal killer is "
                "never manufactured to fill it. Any entry here also caps the verdict."
            ),
            fields=(
                FieldSpec(
                    key="deal_killers",
                    label="Deal killer",
                    placeholder="[Deal killer N - only where the deck genuinely supports one]",
                    kind="list",
                    required=False,
                ),
            ),
        ),
        # ------------------------------------------------------------- top risks
        SectionSpec(
            id="top_risks",
            title="Top Risks",
            region="left_column",
            layout="risk_list",
            min_items=5,
            max_items=5,
            notes=(
                "Exactly five risks, ordered by likelihood of causing capital loss. Each "
                "line is prefixed with a severity/probability tag using the initials of "
                "each value (for example H/M). Mitigation is captured per risk and shown "
                "in the application."
            ),
            fields=(
                FieldSpec(
                    key="risks[].risk",
                    label="Risk",
                    placeholder="[Risk N - the risk most likely to result in capital loss]",
                    kind="record",
                ),
                FieldSpec(
                    key="risks[].severity",
                    label="Severity",
                    placeholder="[SEVERITY]",
                    kind="enum",
                    allowed_values=("HIGH", "MEDIUM", "LOW"),
                ),
                FieldSpec(
                    key="risks[].probability",
                    label="Probability",
                    placeholder="[PROBABILITY]",
                    kind="enum",
                    allowed_values=("HIGH", "MEDIUM", "LOW", "UNKNOWN"),
                ),
                FieldSpec(
                    key="risks[].evidence",
                    label="Evidence",
                    placeholder="[What in, or absent from, the deck supports this risk]",
                    kind="text",
                ),
                FieldSpec(
                    key="risks[].mitigation",
                    label="Mitigation",
                    placeholder="[Mitigation stated in the deck, or Not stated]",
                    kind="text",
                    required=False,
                    notes="Retained in the data model; not printed on the page.",
                ),
            ),
        ),
        # ------------------------------------------------------------- questions
        SectionSpec(
            id="investor_questions",
            title="Investor Questions",
            region="right_column",
            layout="bullets",
            min_items=5,
            max_items=5,
            notes=(
                "Exactly five unresolved, company-specific questions whose answers could "
                "change the investment decision. Generic diligence questions are excluded "
                "wherever a company-specific gap exists."
            ),
            fields=(
                FieldSpec(
                    key="investor_questions",
                    label="Question",
                    placeholder="[Question N - specific, unresolved, decision-changing]",
                    kind="list",
                ),
            ),
        ),
        # ------------------------------------------------------------- milestone
        SectionSpec(
            id="next_milestone",
            title="Next Milestone",
            region="left_column",
            layout="milestone_block",
            notes=(
                "The next value-creation milestone, whether this round reaches it, and a "
                "one-line reason. Sufficiency is UNCLEAR unless the deck reconciles the "
                "milestone against the runway."
            ),
            fields=(
                FieldSpec(
                    key="next_milestone",
                    label="Next value-creation milestone",
                    placeholder="[Next value-creation milestone, or Not stated]",
                    kind="text",
                ),
                FieldSpec(
                    key="round_sufficiency",
                    label="Round sufficient to reach it?",
                    placeholder="[YES / NO / UNCLEAR]",
                    kind="enum",
                    allowed_values=("YES", "NO", "UNCLEAR"),
                ),
                FieldSpec(
                    key="round_sufficiency_rationale",
                    label="Reasoning",
                    placeholder="[One line reconciling round size and runway against the milestone]",
                    kind="text",
                ),
            ),
        ),
        # -------------------------------------------------------- recommendation
        SectionSpec(
            id="final_recommendation",
            title="Final Recommendation",
            region="right_column",
            layout="verdict_block",
            notes=(
                "One verdict badge plus the readiness score and the score band it falls in. "
                "The verdict is not purely the arithmetic: critical structural findings can "
                "lower it below the score band, and when they do the reasons are printed "
                "beneath in red."
            ),
            fields=(
                FieldSpec(
                    key="recommendation",
                    label="Verdict",
                    placeholder="[VERDICT]",
                    kind="enum",
                    allowed_values=(
                        "ADVANCE TO SCREENING",
                        "ADVANCE WITH CONDITIONS",
                        "REVISIT AFTER MILESTONES",
                        "DECLINE (PASS)",
                    ),
                ),
                FieldSpec(
                    key="score_band",
                    label="Score band",
                    placeholder="[SCORE BAND]",
                    kind="enum",
                    allowed_values=("STRONG FIT", "MODERATE FIT", "WEAK FIT", "LIKELY PASS"),
                    notes="Band implied by the score alone, shown as context, not as a verdict.",
                ),
                FieldSpec(
                    key="investor_readiness",
                    label="Investor readiness",
                    placeholder="[X.X]/10",
                    kind="number",
                ),
                FieldSpec(
                    key="override_reasons",
                    label="Verdict lowered by",
                    placeholder="[Critical finding that lowered the verdict below the score band]",
                    kind="list",
                    required=False,
                    notes="Printed only when a critical finding overrode the score.",
                ),
            ),
        ),
        # ---------------------------------------------------------------- footer
        SectionSpec(
            id="footer",
            title="",
            region="footer",
            layout="footer",
            notes="Provenance on the left, the standing evidence disclaimer on the right.",
            fields=(
                FieldSpec("source_filename", "Source file", "[source-deck-filename]", kind="text"),
                FieldSpec("slide_count", "Slide count", "[N]", kind="number"),
                FieldSpec(
                    key="analysis_provider",
                    label="Analysis engine",
                    placeholder="[Claude (model id) | Rule-based]",
                    kind="text",
                ),
                FieldSpec("generated_at", "Generated", "[YYYY-MM-DD HH:MM UTC]", kind="text"),
                FieldSpec(
                    key="investor_network",
                    label="Network",
                    placeholder="[Investor network]",
                    kind="constant",
                ),
                FieldSpec(
                    key="disclaimer",
                    label="Disclaimer",
                    placeholder=(
                        '"Not stated" means the fact is absent from the deck; nothing is inferred.'
                    ),
                    kind="constant",
                    notes="Fixed text, identical on every report.",
                ),
            ),
        ),
    ),
)


def write_json(path: Path | str | None = None) -> Path:
    """Write the structure spec to ``templates/report_structure.json``."""
    target = Path(path) if path else TEMPLATE_DIR / "report_structure.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(DOCUMENT_STRUCTURE.to_json() + "\n", encoding="utf-8")
    return target


def _cell(text: str) -> str:
    """Escape a value so it cannot break out of a Markdown table cell."""
    return str(text).replace("|", r"\|")


def write_markdown(path: Path | str | None = None) -> Path:
    """Write a human-readable field reference generated from the same spec."""
    target = Path(path) if path else TEMPLATE_DIR / "REPORT_STRUCTURE.md"
    structure = DOCUMENT_STRUCTURE
    lines: list[str] = [
        f"# {structure.name}",
        "",
        f"_Structure template v{structure.version}. Generated from "
        "`pdf/report_structure.py` — edit that module, not this file._",
        "",
        structure.description,
        "",
        "## Page contract",
        "",
        f"- **Size / orientation:** {structure.page.page_size}, {structure.page.orientation} "
        f"({structure.page.width_in} × {structure.page.height_in} in)",
        f"- **Pages:** exactly {structure.page.page_count}",
        f"- **Margins (pt):** {structure.page.margins_pt}",
        f"- **Columns:** {structure.page.column_split}",
        f"- **Type:** {structure.page.font_family}; sizes (pt) {structure.page.font_sizes_pt}",
        f"- **Fit policy:** {structure.page.fit_policy}",
        "",
        "## Colour semantics",
        "",
    ]
    lines += [f"- **{key}** — {value}" for key, value in structure.color_semantics.items()]
    lines += [
        "",
        "## Evidence contract",
        "",
        "Every field of kind `evidence` carries this envelope:",
        "",
        "| Property | Meaning |",
        "|---|---|",
    ]
    lines += [
        f"| `{key}` | {_cell(value)} |" for key, value in structure.evidence_contract.items()
    ]
    lines += ["", "## Sections", ""]

    for section in structure.sections:
        heading = section.title or f"({section.id} — untitled chrome)"
        lines += [
            f"### {heading}",
            "",
            f"- **id:** `{section.id}`",
            f"- **region:** {section.region}",
            f"- **layout:** {section.layout}",
        ]
        if section.min_items is not None or section.max_items is not None:
            lines.append(f"- **items:** min {section.min_items}, max {section.max_items}")
        if section.empty_state:
            lines.append(f"- **empty state:** {section.empty_state}")
        if section.notes:
            lines.append(f"- **notes:** {section.notes}")
        lines += ["", "| Field | Label | Kind | Required | Placeholder | Allowed values |", "|---|---|---|---|---|---|"]
        for spec in section.fields:
            allowed = ", ".join(spec.allowed_values) if spec.allowed_values else "—"
            lines.append(
                f"| `{spec.key}` | {_cell(spec.label)} | {spec.kind} | "
                f"{'yes' if spec.required else 'no'} | {_cell(spec.placeholder)} | "
                f"{_cell(allowed)} |"
            )
        lines.append("")

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines), encoding="utf-8")
    return target
