# BAN Pitch Deck Analyzer

Upload a pitch deck (`.pdf` or `.pptx`) and get back a **score out of 100**, a **BAN fit
verdict** (advance, advance with conditions, revisit, or decline), the five main risks,
five investor questions and a **one-page PDF** screening report (also as Word and JSON),
written for the Baylor Angel Network (BAN) screening process.

The report is decision intelligence, not a deck summary: scores, strengths, concerns,
deal killers, the five risks most likely to lose capital, the five questions that would
change the decision, and a screening recommendation — with every fact traceable to the
slide it came from.

**Nothing is invented.** Any decision-relevant fact absent from the deck is printed as
`Not stated`, never replaced by an industry average or a plausible guess.

---

## Table of contents

- [What it produces](#what-it-produces)
- [Architecture](#architecture)
- [Requirements](#requirements)
- [Installation](#installation)
- [Environment configuration](#environment-configuration)
- [Running locally](#running-locally)
- [Interface](#interface)
- [Email notifications](#email-notifications)
- [Deploying to Railway](#deploying-to-railway)
- [Supported file types](#supported-file-types)
- [Document structure template](#document-structure-template)
- [Analysis methodology](#analysis-methodology)
- [Anti-hallucination design](#anti-hallucination-design)
- [PDF generation methodology](#pdf-generation-methodology)
- [Testing](#testing)
- [Troubleshooting](#troubleshooting)

---

## What it produces

A single US-Letter landscape page (11 × 8.5 in) containing:

| Region | Contents |
|---|---|
| Header | Company, tagline, industry, stage, raise, valuation, security, BAN fit, readiness score |
| Investment thesis | 50–75 word analytical thesis |
| Investment snapshot | Team, Traction, Market, Scalability, Defensibility, GTM, Financials, Exit — scored 0–10 with bars |
| Key deal metrics | Revenue, growth, customers, TAM, gross margin, capital raised, current raise, valuation, runway |
| Strengths / Concerns | Top five of each, one sentence apiece |
| Deal killers | Up to three — or an explicit "no immediate deal killer identified" |
| Top risks | Five risks with severity/probability tags and supporting evidence |
| Investor questions | Five unresolved, company-specific diligence questions |
| Next milestone | The next value-creation milestone and whether this round reaches it (YES / NO / UNCLEAR) |
| Final recommendation | BAN fit, screening recommendation, readiness out of 10 |

Run `python app.py` to generate a sample report immediately (no API key needed).

---

## Architecture

```text
BANAnalyzer/
├── app.py                     # Streamlit UI + `python app.py` demo mode
├── pipeline.py                # Service layer: bytes in -> analysed report + PDF out
├── config.py                  # Environment-driven configuration and logging
│
├── extractors/                # Deck -> normalized DeckDocument
│   ├── pdf_extractor.py       #   PyMuPDF: page text, tables, rasterisation
│   ├── pptx_extractor.py      #   python-pptx: titles, shapes, tables, charts, notes
│   └── image_extractor.py     #   Vision fallback for image-heavy slides
│
├── analysis/                  # DeckDocument -> InvestmentReport
│   ├── company_parser.py      #   Deterministic regex extraction with slide citations
│   ├── llm_provider.py        #   Provider abstraction (Anthropic / OpenAI / none)
│   ├── prompt_templates.py    #   System + analysis prompts and the JSON contract
│   ├── ban_analyzer.py        #   Orchestration: parse -> LLM -> merge -> validate -> score
│   ├── heuristics.py          #   Rule-based analysis (works with no API key)
│   ├── evidence_validator.py  #   Verifies every claim back against the deck
│   └── scoring.py             #   Weighted scoring, verdict logic, risk overrides
│
├── models/
│   ├── deck.py                # DeckDocument / Slide / SlideBlock
│   └── investment_report.py   # EvidenceField, Score, Risk, InvestmentReport
│
├── notifications/
│   └── email_notifier.py      # Resend delivery of the finished report
│
├── ui/
│   └── branding.py            # Baylor Angel Network design system for Streamlit
│
├── pdf/
│   ├── layout.py              # Layout config, palette, drawing primitives
│   ├── report_structure.py    # Canonical document structure (sections, fields, limits)
│   ├── template.py            # Renders the blank structure template + spec files
│   ├── pdf_generator.py       # One-page ReportLab renderer + page-fit validation
│   └── html_renderer.py       # Jinja2 HTML preview / optional WeasyPrint backend
│
├── templates/
│   ├── report_template.html   # Jinja2 template (HTML preview / WeasyPrint backend)
│   ├── email_report.html      # Jinja2 template for the notification email
│   ├── report_structure.json  # Generated: machine-readable structure spec
│   ├── REPORT_STRUCTURE.md    # Generated: human-readable field reference
│   └── BAN_One_Page_Report_TEMPLATE.pdf   # Generated: blank one-page template
├── samples/                   # Synthetic decks + sample investment record
├── tests/                     # pytest suite
└── output/                    # Generated PDFs (git-ignored)
```

Data flows in one direction:

```text
upload -> extract (slide-numbered) -> parse anchors -> LLM analysis (optional)
       -> merge -> evidence validation -> weighted scoring + verdict overrides
       -> one-page PDF -> page-fit validation -> download
```

---

## Requirements

- Python **3.11+**
- No system libraries required for the default PDF renderer (ReportLab)
- Optional: an Anthropic or OpenAI API key for AI analysis and slide transcription
- Optional: LibreOffice on `PATH` to rasterise `.pptx` slides for vision extraction

---

## Installation

```bash
python -m venv .venv
```

```bash
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

---

## Environment configuration

Copy `.env.example` to `.env` and fill in what you need:

```bash
ANTHROPIC_API_KEY=sk-ant-...
# or
OPENAI_API_KEY=sk-...
BAN_ANTHROPIC_MODEL=claude-opus-5-5
```

Claude settings worth knowing:

| Variable | Default | Meaning |
|---|---|---|
| `BAN_LLM_MAX_TOKENS` | `64000` | Output cap. Opus 5.5 thinks before answering and the thinking counts against this cap, so a low value cuts the JSON short |
| `BAN_LLM_EFFORT` | `high` | Reasoning effort (`low` / `medium` / `high` / `xhigh` / `max`) |
| `BAN_LLM_REFUSAL_FALLBACK` | `1` | Server-side fallback model if Claude declines a request; `0` turns it off |
| `BAN_LLM_TIMEOUT` | `600` | Seconds allowed for one streamed analysis |

If Claude's answer is cut off, refused, or leaves out required sections even after one
targeted retry, the run **fails visibly**. The page shows a red error and the
report is labelled rule-based. Nothing is filled in silently. The model that produced the
analysis is shown in the sidebar, on the page, and in the PDF footer.

`.env` is git-ignored. Keys are read from the environment only — they are never written
to source, never printed, and never logged.

**With no key at all the application still works**: extraction, the rule-based BAN
analysis, scoring, and the one-page PDF all run locally. Only the AI analysis layer and
the vision transcription of image-only slides are disabled.

Every other setting (upload limits, slide caps, model, timeouts, network name) is an
environment variable — see `.env.example` and `config.py`.

---

## Running locally

```bash
streamlit run app.py
```

Then: drop in a deck → **Analyze pitch deck** → review the tabs → **Generate one-page
PDF** → **Download PDF**. The same report is also offered as **Word (editable)**
(`.docx`) and **JSON** (the full structured report, for other tools).

The sidebar lets you override company name, industry, round size, security type,
pre-money valuation, amount already raised, and investor network (default: Baylor Angel
Network). Overrides are labelled `User provided` rather than attributed to the deck.

Four tabs give you the audit trail:

- **Analysis** — scores, strengths, concerns, deal killers, risks, questions, BAN criteria
- **Extracted data** — every field with status, source slide, confidence, and method
- **Evidence / source slides** — click a fact to see its quote and the full slide text
- **Deck text** — the raw extraction, slide by slide

Headless demo (no UI, no API key):

```bash
python app.py
# -> output/<Company>_BAN_Screen.pdf
```

---

## Email notifications

Every completed report is emailed automatically, with the one-page PDF attached.
Delivery runs through [Resend](https://resend.com).

| Setting | Default | Meaning |
|---|---|---|
| `RESEND_API_KEY` | — | Enables notifications. Unset = feature off, nothing else changes |
| `BAN_EMAIL_FROM` | `BAN Analyzer <reports@tencapital.group>` | Sender; the domain must be verified in Resend |
| `BAN_EMAIL_TO` | `Info@tencapital.group` | Recipients, comma or semicolon separated |
| `BAN_EMAIL_AUTOSEND` | `1` | `0` sends only when the analyst clicks **Email report** |
| `BAN_EMAIL_ATTACH_PDF` | `1` | `0` sends the summary without the attachment |
| `BAN_EMAIL_SUBJECT_PREFIX` | `BAN Screening` | Subject line prefix |

Subject line: `BAN Screening — {Company} — {VERDICT} ({score}/100)`.

The email body carries the whole screening — thesis, the eight snapshot scores, key deal
metrics, strengths, concerns, deal killers, the five risks with severity/probability, the
five investor questions, next milestone and round sufficiency, any score override, plus
the provenance footer and the evidence-check summary. `Not stated` is preserved exactly as
in the PDF. A plain-text alternative is sent alongside the HTML.

### Design

- **Transport is injectable.** `ResendNotifier` takes a `transport` callable, so the whole
  payload-building path is tested without a network call or an API key.
- **A failed send never costs you the work.** Delivery problems come back as an
  `EmailResult(ok=False, ...)` and surface as a warning under the PDF; the analysis and
  the PDF are already complete and stay available for download.
- **Explicit User-Agent.** Resend sits behind Cloudflare, which rejects the default
  `Python-urllib` agent with a 403 (error 1010). `BAN_HTTP_USER_AGENT` sets it.
- **No new dependency** — the client is `urllib` from the standard library.

### Turning it off

Delete `RESEND_API_KEY` (or clear `BAN_EMAIL_TO`) and the app runs exactly as before, with
the sidebar showing notifications as unconfigured.

---

## Deploying to Railway

The app is live at **https://bananalyzer-production-e50a.up.railway.app** (Railway
project `vivacious-comfort`, service `BANAnalyzer`), which builds from the GitHub `main`
branch: push to `main` to deploy.

A second copy, **https://bananalyzer-production.up.railway.app** (Railway project
`BANAnalyzer`), was deployed separately with `railway up` and is not the published
address. Retire it so reviewers see only one version (Railway → project `BANAnalyzer` →
service → Settings → Delete service).

### Files that drive the deploy

| File | Purpose |
|---|---|
| `railway.json` | Nixpacks builder, start command, `/_stcore/health` healthcheck, restart policy |
| `Procfile` | Same start command for any Procfile-based platform |
| `runtime.txt` | Pins Python 3.12 for the build |
| `.streamlit/config.toml` | Headless server, 40 MB upload cap, theme, no source watcher, no error details in the UI |
| `.railwayignore` | Keeps `.venv`, `.git`, `logs/`, `output/` and sample decks out of the upload |
| `requirements.txt` | Runtime deps with major-version upper bounds; test deps live in `requirements-dev.txt` |

The start command is `python -m streamlit run app.py --server.port $PORT --server.address
0.0.0.0` — invoked through `python -m` so it does not depend on the `streamlit` console
script being on `PATH` in the build image.

### First deploy

```bash
railway init --name BANAnalyzer
railway add --service BANAnalyzer --variables "ANTHROPIC_API_KEY=sk-ant-..."
railway up --service BANAnalyzer
railway domain --service BANAnalyzer
```

### Subsequent deploys

```bash
railway up --service BANAnalyzer          # uploads the working directory and rebuilds
railway logs --service BANAnalyzer        # runtime logs
railway variables --service BANAnalyzer   # inspect configuration
```

### Environment variables in production

| Variable | Value | Why |
|---|---|---|
| `ANTHROPIC_API_KEY` | your key | Enables Claude analysis and image-slide transcription |
| `RESEND_API_KEY` | your key | Enables the report email to `BAN_EMAIL_TO` |
| `BAN_EMAIL_TO` | `Info@tencapital.group` | Where completed reports are sent |
| `BAN_EMAIL_FROM` | `BAN Analyzer <reports@tencapital.group>` | Verified Resend sender |
| `BAN_ANTHROPIC_MODEL` | `claude-opus-5-5` | Analysis model |
| `BAN_CONSOLE_LOG_LEVEL` | `INFO` | Console is the platform log stream on a host |
| `BAN_MAX_UPLOAD_MB` | `40` | Matches `.streamlit/config.toml` |
| `BAN_PERSIST_UPLOADS` | `0` | Uploaded decks live only in a temp dir, deleted after processing |

Set the key in Railway's variables, never in a committed file. `.env` (local only) is
git-ignored.

### Protecting the URL

A deployed instance spends your API credit on every analysis. Setting `BAN_APP_PASSWORD`
turns on a shared-password gate in front of the whole UI:

```bash
railway variables --service BANAnalyzer --set "BAN_APP_PASSWORD=<something long>"
```

With the variable unset the app is open to anyone who has the URL.

### Deployment notes

- **Storage is ephemeral.** Generated PDFs are written into the container and streamed to
  the browser by the download button; nothing needs to persist between deploys.
- **LibreOffice is not installed in the image**, so image-only `.pptx` slides are flagged
  for visual review rather than rasterised. PDF decks rasterise natively via PyMuPDF and
  are unaffected.
- **Long analyses.** A Claude analysis of a large deck can take one to two minutes;
  `BAN_LLM_TIMEOUT` (default 600s) bounds it.

---

## Supported file types

| Type | Extractor | Notes |
|---|---|---|
| `.pdf` | PyMuPDF | Page text, detected tables, per-page rasterisation |
| `.pptx` | python-pptx | Titles, text frames, grouped shapes, tables, chart labels, speaker notes |
| `.ppt` | — | Not accepted by the upload box. Legacy binary format: save as `.pptx` or export to PDF first |

Slides with almost no machine-readable text are flagged for visual review. If a
vision-capable model is configured they are rasterised and transcribed, and anything
derived from them is marked lower confidence and tagged with its slide number. Charts
whose data cannot be read reliably are flagged rather than guessed at.

---

## Interface

The UI implements the Baylor Angel Network design: cream page wash with soft radial
highlights, the BAN lockup, and a single white card carrying the green/gold top rule, a
serif headline, the context strip, the dropzone, and the call to action.

| Screen | What it does |
|---|---|
| **Landing** | Centred card, sidebar collapsed. Drop a deck → **Generate investor one-pager** runs extraction, analysis, PDF rendering and the email in one action. **Preview with a sample deck** demonstrates the flow with no upload |
| **Results** | Wide layout, sidebar expanded. Verdict strip, the one-pager with download/email actions, then the four screening-detail tabs |

Implementation notes:

- Brand tokens and every CSS rule live in [`ui/branding.py`](ui/branding.py); the Streamlit
  theme in `.streamlit/config.toml` carries the same palette so native widgets match.
- Streamlit cannot nest widgets inside raw HTML, so the card is a
  `st.container(border=True)` restyled by CSS, matched with `:has(.ban-eyebrow)` so only
  the landing card is affected. Selectors target `data-testid` attributes.
- The dropzone's default copy is hidden and replaced with the mockup's icon, title and
  format line. **The accepted formats and size cap are read from configuration**, so the
  copy can never advertise something the app will reject — a test enforces this.
- The verdict uses pills rather than `st.metric`, which truncated
  "ADVANCE WITH CONDITIONS" to "ADV…".
- The data-handling notice is generated from what the app actually does: temporary storage
  and deletion, what is sent to the Anthropic API, and the email recipients.

Two deviations from the original mockup, both deliberate:

1. **`.docx` is not offered.** The app extracts `.pdf` and `.pptx`; advertising a
   format that would be rejected is worse than a shorter list.
2. **The size cap reads 40 MB, not 25 MB**, because that is the configured
   `BAN_MAX_UPLOAD_MB`. Change the variable and the copy follows.

---

## Document structure template

The shape of every generated report is defined once, in
[`pdf/report_structure.py`](pdf/report_structure.py) — regions, sections, ordered field
slots, allowed enum values, item limits, placeholders, the page contract, and the colour
semantics. It contains no company data.

Three artefacts are generated from it:

| Artefact | What it is |
|---|---|
| `templates/BAN_One_Page_Report_TEMPLATE.pdf` | The blank one-page template: every section and field slot shown as a bracketed placeholder |
| `templates/report_structure.json` | Machine-readable spec, for tooling or downstream integrations |
| `templates/REPORT_STRUCTURE.md` | Human-readable field reference (sections, kinds, placeholders, allowed values) |

```bash
python -m pdf.template     # rebuilds all three
```

In the UI, **Document template → Build blank template** in the sidebar renders and offers
the same PDF.

Two properties keep the template honest, both enforced by tests:

- **It is rendered by the production renderer.** `pdf/template.py` builds a
  placeholder-only `InvestmentReport` and passes it through `generate_pdf()` in
  `template_mode`, so the template cannot drift from the document the app actually
  produces.
- **The renderer validates against the spec.** `REQUIRED_SECTIONS` in
  `pdf/pdf_generator.py` is derived from the structure module, so adding or renaming a
  section updates the spec, the template, the Markdown reference, and the post-render
  validation together.

Tests also assert the template carries no company-specific content: no sample-company
strings, no currency amounts, no percentages, and no digits outside the `[XX]/100` and
`[X.X]/10` scale denominators.

To change what future reports contain, edit the section list in `pdf/report_structure.py`,
add the corresponding field to `models/investment_report.py`, render it in
`pdf/pdf_generator.py`, then re-run `python -m pdf.template`.

## Analysis methodology

### BAN criteria

Every deck is rated against the six core BAN criteria — proven entrepreneurial team;
defensible and differentiated opportunity; paying customers or meaningful traction;
fundable and scalable business; credible exit strategy; mission and ethics compatibility
— as `STRONG FIT`, `MODERATE FIT`, `WEAK FIT`, or `INSUFFICIENT INFORMATION`.

### Weighted scoring

Fourteen categories are scored 0–10 and combined with fixed weights (validated at import
time to sum to 1.0):

| Category | Weight | Category | Weight |
|---|---|---|---|
| Team | 0.12 | Differentiation | 0.06 |
| Traction | 0.12 | Problem & solution | 0.06 |
| Scalability | 0.10 | Financial credibility | 0.05 |
| Defensibility | 0.10 | Financing terms | 0.04 |
| Market | 0.08 | Mission & ethics | 0.03 |
| Exit potential | 0.08 | Pitch deck quality | 0.02 |
| Business model | 0.07 | | |
| Go-to-market | 0.07 | | |

The result is reported as `OVERALL INVESTOR READINESS SCORE: XX / 100` and
`INVESTOR READINESS: X.X / 10`.

### Verdict is not the arithmetic

The score proposes a verdict; **critical findings can override it**. Deal killers,
high-severity *structural* risks (IP ownership, cap table, runway/insolvency, founder
dependency, regulatory barriers, misleading traction, valuation), no evidence of customer
demand, no defensibility, or a round that does not fund the next milestone each demote
the verdict; three or more cap it near the bottom. Overrides are printed on the report so
the reader can see exactly why the verdict differs from the score.

Outputs: **one verdict**: `ADVANCE TO SCREENING`, `ADVANCE WITH CONDITIONS`,
`REVISIT AFTER MILESTONES`, or `DECLINE (PASS)`. *Pass* is used in the investor sense:
the network declines the deal. A plain-language meaning is printed next to the
verdict. The score band (`STRONG / MODERATE / WEAK FIT`, `LIKELY PASS`) appears beside it
as context only. When findings push the verdict below its score band, the report says
"Verdict lowered below the … score band by:" and lists the reasons.

| Score | Band | Verdict from the score alone |
|---|---|---|
| 72–100 | STRONG FIT | ADVANCE TO SCREENING |
| 58–71 | MODERATE FIT | ADVANCE WITH CONDITIONS |
| 42–57 | WEAK FIT | REVISIT AFTER MILESTONES |
| 0–41 | LIKELY PASS | DECLINE (PASS) |

The results page shows this table under **How this verdict was reached**, with the band
for this score marked. It also shows the verdict the score alone would give and the
findings that changed it.

### Checked in code, not left to the model

- **Runway.** When the deck gives a round size and a monthly burn, the app divides one
  by the other ($3.0M / $95K = 31.6 months). It shows that figure next to the runway the
  deck states, and flags a gap of more than 15%. Month counts the model wrote are dropped.
- **Lead investor.** The deck's own wording ("Lead investor being finalized") replaces
  any "no lead" claim. A deal killer that rested on such a claim is moved to the concerns,
  so it no longer caps the verdict.
- **Growth.** Growth figures are taken only from lines about the company's own
  revenue, customers or usage. Price or cost trends ("fertilizer prices up 40% since 2021")
  are ignored.

### Traction is never merged

Revenue, contracted revenue, pipeline, pilots, letters of intent, partnerships and
retention are separate fields end to end. A pilot is never counted as a customer, an LOI
is never counted as a contract, and pipeline is never counted as revenue.

---

## Anti-hallucination design

Four independent mechanisms:

1. **Typed epistemic status.** Every fact carries `STATED_FACT`,
   `ANALYTICAL_CONCLUSION`, `UNVERIFIED_CLAIM`, or `NOT_STATED`, plus its source slide,
   the supporting quote, a confidence level, and the extraction method.
2. **A prompt that forbids invention.** The model is told it has no knowledge of the
   company beyond the deck, must quote evidence verbatim, must cite `Slide N`, and must
   emit `Not stated` rather than a benchmark.
3. **Post-hoc verification** (`analysis/evidence_validator.py`). Each claim is checked
   back against the deck: does the cited slide exist, does the quote actually appear
   there (or anywhere), and do the figures in the value appear in the deck at all?
   Failures are re-sourced, demoted to an analytical conclusion, or removed outright, and
   every adjustment is shown in the app.
4. **Deterministic cross-check.** A regex parser extracts anchors independently. It seeds
   the model, fills gaps in its output, restores facts the validator had to strip, and
   flags disagreements between what the model claimed and what the text says.

Scoring and the verdict are always computed by the scoring engine — never taken from the
model's own assertion.

---

## PDF generation methodology

- **Default renderer: ReportLab** — pure Python, no GTK/Pango, works out of the box on
  Windows, macOS and Linux.
- **Optional renderer: Jinja2 + WeasyPrint** (`pdf/html_renderer.py`) for teams who want
  the HTML/CSS route; `templates/report_template.html` also powers an HTML preview.
- **Centralised layout** (`pdf/layout.py`): page size, margins, every font size, padding
  and gap live in one `LayoutConfig`. No geometry is hard-coded in the renderer.
- **Two-pass rendering.** The same code measures the layout (`canvas=None`) and draws it,
  so the measurement is exact rather than an estimate.
- **Page-fit loop.** Layout variants are tried from largest to tightest — a sparse report
  grows into the page, a dense one is scaled down and its low-priority text condensed —
  until everything fits on one page.
- **Post-render validation.** The finished file is reopened and checked: exactly one page,
  no text block outside the media box, and every required section present. A two-page
  document is an error, never a silent outcome.

Colour is restrained and semantic: dark green (strong), amber (watch), muted red
(concern), grey (not stated).

---

## Testing

```bash
python -m pytest tests/ -q
```

Coverage:

| File | Covers |
|---|---|
| `tests/test_extractors.py` | PDF and PPTX extraction, blank decks, image-only decks, corrupt files, password-protected PDFs, legacy `.ppt` rejection, temp-file cleanup, cross-format agreement |
| `tests/test_analysis.py` | Anchor extraction, traction separation, SAFE / pre-revenue / missing-valuation cases, evidence validation (fabricated figures, bad citations, relocated quotes), LLM payload mapping, JSON recovery, fallback behaviour, user overrides |
| `tests/test_scoring.py` | Weight validation, score bounds, weighting vs. averaging, missing-data behaviour, every override path |
| `tests/test_pdf_generator.py` | Single page, page size, in-bounds text, required sections, empty reports, long names, long risks, unicode, the fit loop, HTML renderer |
| `tests/test_template.py` | Structure spec vs. the report model, enum vocabularies, item limits, spec serialisation, and that the blank template is one page with no company data |
| `tests/test_app.py` | Streamlit app renders, sample-deck flow produces a one-page PDF, blank template builds from the sidebar |
| `tests/test_notifications.py` | Email payload, recipients, base64 attachment, HTML/text bodies, every failure path, and the send-decision matrix — all with an injected transport |

All tests run offline — LLM behaviour is exercised through a stub provider.

---

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| "This PDF is password protected" | Supply an unlocked copy; the app will not attempt to break encryption. |
| "Legacy .ppt files must be saved as .pptx" | python-pptx cannot read the binary format. Re-save from PowerPoint or LibreOffice. |
| "This deck appears to be image-only and could not be transcribed" | The deck has no machine-readable text. Configure an API key for vision transcription, or supply a text-based PDF. |
| Many fields show `Not stated` | Expected behaviour when the deck omits them. Check the **Extracted data** tab to confirm what was found, and use the sidebar to supply values you know. |
| "AI analysis was unavailable" banner | No key, an expired key, or an API error. The rule-based analysis ran instead; details are in `logs/ban_analyzer.log`. |
| Report says content was clipped | The content overflowed even at the tightest layout. Shorten the longest strengths/concerns/questions, or reduce `FIT_STEPS`' floor in `pdf/pdf_generator.py`. |
| PPTX slides are not transcribed | LibreOffice was not found on `PATH`; it is what rasterises `.pptx` slides. Install it, or convert the deck to PDF first. |
| `WeasyPrint is not installed` | Only relevant if you explicitly call the HTML backend. The default ReportLab renderer needs nothing extra. |

Detailed diagnostics — including full stack traces — go to `logs/ban_analyzer.log`. The
UI shows plain-language messages only.
