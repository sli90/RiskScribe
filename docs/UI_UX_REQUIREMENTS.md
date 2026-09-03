# ClearVis — UI/UX Requirements Brief

A design brief for polishing/decorating the ClearVis interface (RiskScribe task 5).
Audience: a designer (or Claude Design) producing high-fidelity screens. The app is
already functional; this brief describes what exists, what must not change, and where
polish is wanted.

---

## 1. What the product is

ClearVis turns a plain-English hazard/planning question (e.g. *"What is the land cover
distribution in Mobile County, Alabama?"*) into a designed infographic. A deterministic
research pipeline (RiskScribe, AAAI-27 submission) parses the request, retrieves county
data from PostGIS, ranks chart types, matches the story to a layout **framework** and
**variant**, binds content into a layout scaffold, and finally renders an SVG infographic.

The UI is a **6-step horizontal wizard**: **Request → Data → Chart → Story → Layout → Preview**.

Primary audience: researchers and mentors demoing the system; secondary: emergency-planning
analysts. Desktop-first, 1440 px design width. Single-page Next.js app.

## 2. Design source of truth

- Figma: https://www.figma.com/design/1Gm8gEocou1WEigwpyCE5X/ClearVis (file key `1Gm8gEocou1WEigwpyCE5X`)
- Rendered PNGs of the 4 existing frames are in `docs/figma/`:
  `request.png` (1:2), `data-and-chart.png` (1:105), `story-and-layout.png` (56:212), `preview.png` (1:443).
- Current implementation screenshots (real pipeline): `docs/screenshots/`.
- The polish work should **refine and elevate** this design language, not replace it.

## 3. Design tokens (existing — keep as the base palette)

| Token | Value |
|---|---|
| Font | Inter (all weights via next/font) |
| Primary teal | `#0d9488`, hover `#0f766e` |
| Teal tints | `#f0fdfa`, `#ccfbf1`, `#ecfdf5` |
| Success | `#059669` |
| Warning | `#d97706` on bg `#fef3c7` |
| Grays | `#111827 #4b5563 #6b7280 #9ca3af #d1d5db #e5e7eb #f3f4f6 #f9fafb` |
| Radii | 6 / 8 / 12 px; step-badge pills radius 999 |

Light theme only. Stack: Tailwind 4 utility classes; no component library.

## 4. Global chrome

- **Header**: product name "ClearVis", 6 step pills in a horizontal row. Each pill =
  number + label. States: completed (teal, clickable to revisit), current (filled teal),
  future (gray, disabled). Clicking a completed step navigates back without losing state.
- **Debug toggle**: an unobtrusive control that reveals the raw pipeline JSON in a
  developer drawer/panel. Raw JSON must NEVER appear in the normal flow.
- **Error banner**: inline red text near the triggering control (not toasts). Two special
  errors that need clear presentation:
  - Parser rejection: *"Request not understood by the offline parser… Try phrasing like
    'What is the land cover distribution in \<County\> County, Alabama?'"* — should read as
    friendly guidance, ideally with clickable example phrasings.
  - Degraded block: *"Layout matching is blocked until data issues are resolved
    (degraded_needs_review)."*
- **Loading**: pipeline calls take ~1–3 s (spinner/skeleton on the acting button is enough).
  Infographic rendering takes **3–4 minutes** — needs a dedicated, reassuring progress
  treatment (see §5.6).

## 5. Screens

### 5.1 Request (step 1)
- Large free-text prompt area with placeholder showing an example question.
- **Sample question chips** (clickable, fill the textarea). Supported topics — the parser is
  keyword-based, so surfacing templates matters:
  - "What is the land cover distribution in \<County\> County, Alabama?"
  - "What is the flood history of \<County\> County, Alabama?"
  - "How much rainfall did \<County\> County, Alabama receive recently?"
  - "Show critical infrastructure in \<County\> County, Alabama"
  - "Show social vulnerability indicators for \<County\> County, Alabama"
  - Coverage: all 67 Alabama counties.
- After submit (~1–3 s), show **Detected fields** as read-only labeled values: Topic,
  Location, Request type (Planning brief / Public warning / Comparison / Status),
  Time scope, Audience. (Editing these does not currently feed back into the pipeline —
  design them as confirmation display, not as editable form fields.)
- Primary CTA advances to Data.

### 5.2 Data (step 2)
- Table/cards of **data layers** retrieved for the request: name, status badge
  (● verified / partial / missing), record count, time coverage, source tables.
- Status colors: verified = success green, partial = warning amber, missing = gray/red.
- **Degraded state** (`degraded_needs_review`): warnings listed prominently
  ("Missing required element: …"); the user can still inspect Data/Chart/Story, but
  Layout and Preview are blocked — the design should make the blockage legible (locked
  step pills + explanatory banner), not feel like a bug.

### 5.3 Chart (step 3)
- **Exactly the ranked candidates the pipeline returned** (typically 3), as selectable
  cards: chart subtype name, score (0–100), rank, one-line reason.
  Reference example: Treemap (92), Voronoi Treemap (82), Proportional Area (76).
- Rank 1 preselected. Selecting a different card re-runs the pipeline (~1–3 s) — card shows
  a busy state; downstream selections (framework/variant) are preserved where still valid.
- A small preview/glyph per chart subtype is welcome decoration (treemap, voronoi,
  proportional-area circles…).
- **No free-form chart choice** — only these ranked candidates. This is a product rule.

### 5.4 Story (step 4)
Two-panel layout (matches Figma frame `story-and-layout`):
- **Left panel — intermediate results**: the 5-role story binding. For each role
  (hook_situation, evidence, context, action, source): its communicative job, the block
  types bound to it (headline, kpi, chart, map, checklist, footer, text), a one-line
  content summary, provenance class, and a status chip (ok / degraded). Read-only.
  (The old editable "Story Blocks" design — `docs/figma/story-blocks-old.png` — is
  superseded; a collaborator may later redesign this panel, so keep it modular.)
- **Right panel — "Select Framework"**: the pipeline's top **3** frameworks (best Gower
  distance = default, next two = alternatives), as selectable cards showing:
  - Name: **plain numeric identifier — "Framework 1", "Framework 0", "Framework 3"** etc.
    (mentor's instruction; ids come from the pipeline, do not invent descriptive names).
  - Gower distance (4 decimals), member count, stability tag (confident/provisional),
    a small layout **silhouette thumbnail**, and for non-default options a one-line
    "decisive difference" (e.g. "has_footer 0.397").
  - Reference example: Framework 1 (0.2189) default; Framework 0 (0.2838) and
    Framework 3 (0.2861) alternatives.
- **Never show the underlying calculation steps** (Gower math, per-feature tables) in the
  main UI; the 6-feature numeric target profile is debug-only. Key intermediate results
  (left panel) + final recommendation (right panel) is the mandated split.
- Changing framework re-runs variant/roles/binding (busy state, ~1–3 s).

### 5.5 Layout (step 5)
- Ranked **variant** cards within the chosen framework: variant label
  (figure-dominant / text-dominant), distance, member count, silhouette thumbnail.
  Reference example: "figure-dominant" (0.0589) default.
- Same constrained-choice rule: only ranked candidates, rank 1 preselected.
- Changing variant re-runs roles/binding.

### 5.6 Preview (step 6)
- **Left**: the layout scaffold — a wireframe grid of bound regions (headline, KPI strip,
  chart area, context, action checklist, source/footer), each with its size hint and a
  truncated content summary. Dashed borders + role colors currently; polish welcome.
- **Right — Preview Inspector**: chosen chart / framework / variant, data status
  ("N/M sources verified"), unresolved warnings list.
- Flow: **Approve preview** → button becomes "Approved ✓" and reveals
  **Generate infographic**.
- **Rendering state**: takes 3–4 minutes (LLM decoration). Needs a designed waiting
  experience — progress indication, "takes a few minutes" copy, disabled controls.
  On completion, the rendered **SVG infographic** is displayed in a card above the
  scaffold with an "Open full size" link; button relabels "Re-render infographic".
- "Regenerate binding" secondary action re-runs the binding step.

## 6. Product rules the design must respect (non-negotiable)

1. **Facts are immutable; decoration is generative.** Users never edit retrieved data,
   scores, or distances.
2. **Choice is constrained**: every selection (chart, framework, variant) is picked from
   the pipeline's ranked candidates only — no free-form inputs, no full-catalog browsing.
3. **Rerun cascade**: chart change → chart refresh; framework change → variant/roles/
   binding rerun; variant change → roles/binding rerun. Selections show busy states.
4. **`degraded_needs_review` blocks Layout & Preview.** Earlier steps stay inspectable.
5. **Raw JSON lives only in the debug view.**
6. **Frameworks are named numerically** ("Framework 0"–"Framework 3"), never with
   invented descriptive names.
7. Calculation internals (Gower steps, 6-feature scores) stay out of the main UI.

## 7. Polish wishlist (the actual task-5 ask)

In priority order:
1. **Visual hierarchy & density**: the screens are functional but flat — refine spacing,
   card elevation/borders, and typography scale so each step has one obvious focal point.
2. **Selection cards** (chart/framework/variant): stronger selected state, hover
   affordances, rank badges, richer silhouette thumbnails.
3. **The 3–4 min render wait**: design a real progress experience (staged messages,
   subtle animation) instead of a disabled button with text.
4. **Degraded & error states**: make blocked steps and parser rejections feel guided,
   not broken (illustrations/empty-states welcome).
5. **Step pills / progress bar**: more polished transitions between completed, current, locked.
6. **Scaffold preview**: make the wireframe grid feel like a document preview rather than
   colored boxes (paper shadow, page proportions, subtle region labels).
7. **Request screen first impression**: hero treatment for the prompt + sample chips; this
   is the demo's opening screen.
8. Micro-interactions: loading skeletons for tables/cards, smooth step transitions.

Out of scope for design: dark mode, mobile/responsive below ~1280 px, auth, multi-user.

## 8. Reference data for realistic mockups

Use the Mobile County walkthrough so mockups match the live system:
- Request: "What is the land cover distribution in Mobile County, Alabama?"
- Detected: Topic "Land cover distribution", Location "Mobile County, Alabama",
  Request type "Planning brief", Time scope "Current", Audience "Public planning".
- Charts: Treemap 92 / Voronoi Treemap 82 / Proportional Area 76.
- Frameworks: Framework 1 (0.2189, 72 members, provisional) default;
  Framework 0 (0.2838, 131, confident); Framework 3 (0.2861, 77, provisional).
- Variant: figure-dominant (0.0589).
- Scaffold roles: headline, KPI, chart (~60 % width), context, action checklist, source.
