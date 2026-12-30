# BAN One-Page Investment Screening Report

_Structure template v1.0. Generated from `pdf/report_structure.py` — edit that module, not this file._

Structure template for the single-page investment screening report produced from any uploaded pitch deck. Defines regions, sections, field slots, allowed values, and limits. Contains no company-specific content.

## Page contract

- **Size / orientation:** US Letter, landscape (11.0 × 8.5 in)
- **Pages:** exactly 1
- **Margins (pt):** {'x': 24.0, 'top': 22.0, 'bottom': 20.0}
- **Columns:** 52% left / 48% right beneath the full-width thesis
- **Type:** Helvetica (regular / bold / oblique); sizes (pt) {'micro': 5.6, 'small': 6.6, 'label': 6.4, 'body': 7.6, 'section': 8.2, 'metric': 10.5, 'header': 21.0}
- **Fit policy:** Font sizes and spacing are scaled between 0.78x and 1.18x, and low-priority text is condensed in up to three stages, until all sections fit one page. A two-page result is an error, never a silent outcome.

## Colour semantics

- **strong_positive** — dark green  #1E6B3C - score >= 7.0, STRONG FIT, YES, ADVANCE
- **moderate_watch** — amber       #B0771B - score 5.0-6.9, MODERATE FIT, UNCLEAR, conditions
- **weak_concern** — muted red   #9B2C2C - score < 5.0, WEAK FIT, LIKELY PASS, DECLINE, NO, deal killers
- **unknown** — grey        #8A9099 - Not stated / no evidence / zero score
- **rule** — Colour is semantic only. No decorative colour is used anywhere.

## Evidence contract

Every field of kind `evidence` carries this envelope:

| Property | Meaning |
|---|---|
| `value` | The extracted value, or omitted entirely when absent from the deck. |
| `status` | STATED_FACT \| ANALYTICAL_CONCLUSION \| UNVERIFIED_CLAIM \| NOT_STATED |
| `source` | Citation of the originating slide, formatted 'Slide N'. |
| `evidence` | Verbatim supporting text quoted from that slide. |
| `confidence` | HIGH \| MEDIUM \| LOW |
| `method` | How the value was obtained: regex \| keyword \| llm \| vision \| user. |
| `fallback` | When the deck does not state the fact, the document prints "Not stated" in grey. No benchmark, average, or inferred value is ever substituted. |

## Sections

### (identity — untitled chrome)

- **id:** `identity`
- **region:** header
- **layout:** identity_block
- **notes:** Company identity on the left, headline verdict on the right.

| Field | Label | Kind | Required | Placeholder | Allowed values |
|---|---|---|---|---|---|
| `company_name` | Company | text | yes | [COMPANY NAME] | — |
| `tagline` | Tagline | text | no | [One-line positioning statement taken from the deck] | — |
| `recommendation` | Verdict | enum | yes | [VERDICT] | ADVANCE TO SCREENING, ADVANCE WITH CONDITIONS, REVISIT AFTER MILESTONES, DECLINE (PASS) |
| `overall_score` | Investor readiness | number | yes | [XX]/100 | — |

### (deal_strip — untitled chrome)

- **id:** `deal_strip`
- **region:** header
- **layout:** metric_strip
- **notes:** Six equal cells directly beneath the company name.

| Field | Label | Kind | Required | Placeholder | Allowed values |
|---|---|---|---|---|---|
| `industry` | Industry | evidence | yes | [Industry] | — |
| `stage` | Stage | evidence | yes | [Stage] | — |
| `raise_amount` | Raise | evidence | yes | [Amount being raised] | — |
| `valuation` | Valuation | evidence | yes | [Pre-money valuation] | — |
| `security_type` | Security | evidence | yes | [Security / instrument] | — |
| `investor_network` | Network | constant | yes | [Investor network] | — |

### Investment Thesis

- **id:** `investment_thesis`
- **region:** full_width
- **layout:** paragraph
- **items:** min None, max 3
- **notes:** 50-75 words, analytical rather than promotional. Max three lines.

| Field | Label | Kind | Required | Placeholder | Allowed values |
|---|---|---|---|---|---|
| `investment_thesis` | Investment thesis | text | yes | [50-75 word analytical thesis: what the company does, what the deck evidences, what defensibility rests on, what the market is sized at, and what screening turns on.] | — |

### Investment Snapshot

- **id:** `investment_snapshot`
- **region:** left_column
- **layout:** score_grid
- **items:** min 8, max 8
- **notes:** Eight tiles in two rows of four: label, 0-10 value, proportional bar. These eight are drawn from the fourteen-category scorecard; the other six (problem & solution, business model, differentiation, financing terms, mission & ethics, pitch deck quality) feed the weighted score and are inspectable in the application but not printed here.

| Field | Label | Kind | Required | Placeholder | Allowed values |
|---|---|---|---|---|---|
| `scores.team` | Team | score | yes | [0-10] | — |
| `scores.traction` | Traction | score | yes | [0-10] | — |
| `scores.market` | Market | score | yes | [0-10] | — |
| `scores.scalability` | Scalability | score | yes | [0-10] | — |
| `scores.defensibility` | Defensibility | score | yes | [0-10] | — |
| `scores.go_to_market` | GTM | score | yes | [0-10] | — |
| `scores.financial_credibility` | Financials | score | yes | [0-10] | — |
| `scores.exit_potential` | Exit | score | yes | [0-10] | — |

### Key Deal Metrics

- **id:** `key_deal_metrics`
- **region:** right_column
- **layout:** kv_table
- **items:** min 9, max 9
- **notes:** Fixed nine rows in this order. Traction categories are never merged: contracted revenue, pipeline, pilots, and letters of intent are held as separate fields and are not folded into Revenue or Customers.

| Field | Label | Kind | Required | Placeholder | Allowed values |
|---|---|---|---|---|---|
| `revenue` | Revenue | evidence | yes | [Revenue / ARR] | — |
| `growth` | Revenue growth | evidence | yes | [Growth rate] | — |
| `customers` | Customers | evidence | yes | [Paying customer count] | — |
| `tam` | TAM | evidence | yes | [Total addressable market] | — |
| `gross_margin` | Gross margin | evidence | yes | [Gross margin] | — |
| `capital_raised` | Capital raised | evidence | yes | [Capital raised to date] | — |
| `raise_amount` | Current raise | evidence | yes | [Amount being raised] | — |
| `valuation` | Valuation | evidence | yes | [Pre-money valuation] | — |
| `runway` | Runway (round) | evidence | yes | [Runway the round provides] | — |

### Investment Strengths

- **id:** `investment_strengths`
- **region:** left_column
- **layout:** bullets
- **items:** min 1, max 5
- **notes:** Up to five reasons an investor could become interested, strongest first. One sentence each, each citing the slide it rests on.

| Field | Label | Kind | Required | Placeholder | Allowed values |
|---|---|---|---|---|---|
| `strengths` | Strength | list | yes | [Strength N - one sentence, evidence-backed, citing (Slide N)] | — |

### Investment Concerns

- **id:** `investment_concerns`
- **region:** right_column
- **layout:** bullets
- **items:** min 1, max 5
- **notes:** Up to five issues most likely to prevent investment, most material first.

| Field | Label | Kind | Required | Placeholder | Allowed values |
|---|---|---|---|---|---|
| `concerns` | Concern | list | yes | [Concern N - one sentence naming the gap or the risk it creates] | — |

### Deal Killers

- **id:** `deal_killers`
- **region:** right_column
- **layout:** bullets
- **items:** min 0, max 3
- **empty state:** No immediate deal killer identified from presentation.
- **notes:** Zero to three. The section may legitimately be empty; a deal killer is never manufactured to fill it. Any entry here also caps the verdict.

| Field | Label | Kind | Required | Placeholder | Allowed values |
|---|---|---|---|---|---|
| `deal_killers` | Deal killer | list | no | [Deal killer N - only where the deck genuinely supports one] | — |

### Top Risks

- **id:** `top_risks`
- **region:** left_column
- **layout:** risk_list
- **items:** min 5, max 5
- **notes:** Exactly five risks, ordered by likelihood of causing capital loss. Each line is prefixed with a severity/probability tag using the initials of each value (for example H/M). Mitigation is captured per risk and shown in the application.

| Field | Label | Kind | Required | Placeholder | Allowed values |
|---|---|---|---|---|---|
| `risks[].risk` | Risk | record | yes | [Risk N - the risk most likely to result in capital loss] | — |
| `risks[].severity` | Severity | enum | yes | [SEVERITY] | HIGH, MEDIUM, LOW |
| `risks[].probability` | Probability | enum | yes | [PROBABILITY] | HIGH, MEDIUM, LOW, UNKNOWN |
| `risks[].evidence` | Evidence | text | yes | [What in, or absent from, the deck supports this risk] | — |
| `risks[].mitigation` | Mitigation | text | no | [Mitigation stated in the deck, or Not stated] | — |

### Investor Questions

- **id:** `investor_questions`
- **region:** right_column
- **layout:** bullets
- **items:** min 5, max 5
- **notes:** Exactly five unresolved, company-specific questions whose answers could change the investment decision. Generic diligence questions are excluded wherever a company-specific gap exists.

| Field | Label | Kind | Required | Placeholder | Allowed values |
|---|---|---|---|---|---|
| `investor_questions` | Question | list | yes | [Question N - specific, unresolved, decision-changing] | — |

### Next Milestone

- **id:** `next_milestone`
- **region:** left_column
- **layout:** milestone_block
- **notes:** The next value-creation milestone, whether this round reaches it, and a one-line reason. Sufficiency is UNCLEAR unless the deck reconciles the milestone against the runway.

| Field | Label | Kind | Required | Placeholder | Allowed values |
|---|---|---|---|---|---|
| `next_milestone` | Next value-creation milestone | text | yes | [Next value-creation milestone, or Not stated] | — |
| `round_sufficiency` | Round sufficient to reach it? | enum | yes | [YES / NO / UNCLEAR] | YES, NO, UNCLEAR |
| `round_sufficiency_rationale` | Reasoning | text | yes | [One line reconciling round size and runway against the milestone] | — |

### Final Recommendation

- **id:** `final_recommendation`
- **region:** right_column
- **layout:** verdict_block
- **notes:** One verdict badge plus the readiness score and the score band it falls in. The verdict is not purely the arithmetic: critical structural findings can lower it below the score band, and when they do the reasons are printed beneath in red.

| Field | Label | Kind | Required | Placeholder | Allowed values |
|---|---|---|---|---|---|
| `recommendation` | Verdict | enum | yes | [VERDICT] | ADVANCE TO SCREENING, ADVANCE WITH CONDITIONS, REVISIT AFTER MILESTONES, DECLINE (PASS) |
| `score_band` | Score band | enum | yes | [SCORE BAND] | STRONG FIT, MODERATE FIT, WEAK FIT, LIKELY PASS |
| `investor_readiness` | Investor readiness | number | yes | [X.X]/10 | — |
| `override_reasons` | Verdict lowered by | list | no | [Critical finding that lowered the verdict below the score band] | — |

### (footer — untitled chrome)

- **id:** `footer`
- **region:** footer
- **layout:** footer
- **notes:** Provenance on the left, the standing evidence disclaimer on the right.

| Field | Label | Kind | Required | Placeholder | Allowed values |
|---|---|---|---|---|---|
| `source_filename` | Source file | text | yes | [source-deck-filename] | — |
| `slide_count` | Slide count | number | yes | [N] | — |
| `analysis_provider` | Analysis engine | text | yes | [Claude (model id) \| Rule-based] | — |
| `generated_at` | Generated | text | yes | [YYYY-MM-DD HH:MM UTC] | — |
| `investor_network` | Network | constant | yes | [Investor network] | — |
| `disclaimer` | Disclaimer | constant | yes | "Not stated" means the fact is absent from the deck; nothing is inferred. | — |
