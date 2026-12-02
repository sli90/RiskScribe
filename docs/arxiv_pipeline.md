# Active RiskScribe arXiv pipeline

The `riskscribe-arXiv` branch uses the reference-only method to produce a verified informative SVG with exact content and traceable layout decisions. New requests use an LLM for story planning. Data binding, arithmetic, chart eligibility, measurement, layout search, and SVG rendering run locally. The optional decoration step begins after verification.

## Installation and entry points

Python 3.11 or later is supported by the active path:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ./riskscribe_supplement
```

The default install pins `fonttools==4.69.1`, `jsonschema==4.26.0`, and `openai==3.61.0`. The `[preview]` extra adds `CairoSVG==2.9.1`; an existing `rsvg-convert` is used first. The `[test]` extra adds pytest. SVG export requires no rasterizer. The original `riskscribe_supplement/requirements.txt` describes the archived research environment and is not needed for this path.

Both installed commands, `riskscribe-run` and `riskscribe-arxiv`, invoke `clearvis.arxiv.cli:main`. From a source checkout, `python backend/arxiv_runner.py` exposes the same informative stages and adds the optional `--decorate` step. The old `backend/pipeline_runner.py` path delegates to this runtime for compatibility.

For new natural-language requests, set `OPENAI_API_KEY` and optionally `RISKSCRIBE_INTAKE_MODEL` in the repository root `.env`. The default model identifier is `gpt-6.2-astra`; choose an identifier your account can access. The server reads those settings without exposing them to browser code or generated artifacts. Replaying a saved plan or manifest does not call the provider.

The UI runs with `cd frontend && npm install && npm run dev`. Its server chooses the root `.venv/bin/python`, then the supplement's virtual environment, then `python3`. `RISKSCRIBE_PYTHON` overrides that choice. There is no separate Python HTTP server to launch.

## Inputs and evidence

The request JSON accepts these fields:

| Field | Meaning |
| --- | --- |
| `request` | Requirement of at most 20,000 characters |
| `orientation` | `portrait` or `landscape`; explicit supported dimensions in the requirement take precedence |
| `tables` | Optional array of source tables |
| `plan` | Optional saved story plan to bind without an LLM call |
| `manifest` | Optional frozen raw content manifest for deterministic replay |
| `model` | Optional intake-model override |
| `make_preview` | Whether to attempt a PNG preview; SVG remains the primary artifact |

A manifest replay cannot also replace source tables or introduce a new story plan. A supplied request must match the frozen manifest's requirement. Each run uses a fresh output directory so a failed request cannot present another run's SVG.

The evidence resolver ships eight public snapshots, downloaded on 2026-11-25: NOAA atmospheric CO2, CH4 and N2O; NOAA contiguous-U.S. precipitation; NASA global and zonal temperature anomalies; and World Bank selected-country population and forest area. The catalog preserves the original publisher URLs, retrieval dates, coverage, units, limitations, and SHA256 receipts. Raw-file hashes are checked before parsing.

Scope matching is explicit. Annual data do not satisfy a daily request, a global series does not satisfy an unsupported county request, and a dated snapshot does not satisfy a live-data request. Missing observations are not imputed. An unsupported scope returns `needs_data`, with no unrelated example substituted. The active resolver does not discover database credentials or activate the legacy database router. A future application can inject an explicitly configured retrieval connector through the evidence API.

For other evidence, provide JSON tables with exact rows, column types and units, and source details. For example:

```json
{
  "id": "observations",
  "title": "Measured rainfall by site",
  "columns": [
    {"name": "site", "type": "string", "unit": ""},
    {"name": "rainfall", "type": "number", "unit": "mm"}
  ],
  "rows": [
    {"site": "Site A", "rainfall": 12.5},
    {"site": "Site B", "rainfall": 18.0}
  ],
  "source": {
    "id": "supplied_measurements",
    "title": "User-provided field measurements",
    "publisher": "User supplied",
    "url": "urn:riskscribe:user-supplied:supplied_measurements",
    "retrieved_at": "2026-11-30"
  }
}
```

These values illustrate the input structure; they are not a bundled observation dataset. Use an actual supplied or retrieval date for your evidence. Provided rows remain labeled `user_supplied`; attaching an HTTPS URL does not independently authenticate them. Use a source URL when available, otherwise the explicit user-supplied URN. Source identities must remain unambiguous across tables.

## Story and immutable-content contract

The intake model proposes a JSON story plan containing topic-specific text, chart-to-table bindings, analytical intent, reading sequence, and numerical fact expressions. It cannot supply chart data rows, layout coordinates, template IDs, or final chart types. The runtime validates the proposal and permits at most one correction attempt.

Facts are small arithmetic expressions over the supplied tables: lookup, sum, mean, min, max, difference, or percentage change. Numerical placeholders in prose are calculated locally and recorded with table hashes and source IDs. Unsupported expressions, unbound quantities, invalid roles, and mismatched requested counts are rejected. These checks establish arithmetic traceability; they do not independently establish the truth of every semantic interpretation or causal statement.

The frozen manifest contains:

- The exact requirement and title, canvas and typography constraints.
- Three to eight body items, with one to three charts and two to six paragraphs.
- Exact text, full chart tables, units, source links, transformations, and content hashes.
- Five role bindings: `hook_situation`, `evidence`, `context`, `action`, and `source`.
- A complete reading sequence, required adjacency groups, numerical assertions, and layout-selection policy.

A role may own multiple blocks. The title belongs to the hook role, while sources remain metadata. The active presentation shows the main title and required body content; geographic/time scope and source attribution are retained in JSON/SVG metadata. A fixed `1200 × 1600` or `1600 × 1200` canvas is required. Text cannot be shortened, content omitted, chart families changed, or the canvas enlarged to rescue an infeasible fit.

## Stage mapping

| Published stage | Active behavior | Principal artifact |
| --- | --- | --- |
| 1 — content manifest | Validate schema, roles, counts, source links, arithmetic assertions, and input hash | `manifest.json`, `manifest_validation.json` |
| 2 — chart selection | Select and lock line, bar, scatter, or donut from intent and exact data shape | `chart_selection.json`, `resolved_manifest.json` |
| 3 — offline reference compilation | Load and verify the frozen geometry-only bank and compiler audit | `reference_bank.json` |
| 4 — content measurement | Measure exact glyph outlines and chart scenes at probe widths, readable fonts, and scales | `measurement.json` |
| 5 — reference retrieval | Rank every assignment-compatible reference in allowed organizations | `retrieval.json` |
| 6 — finite feasibility search | Remeasure actual widths; enforce order, grouping, geometry, and readability; compare verified candidates | `layout.json`, `candidate_trace.json`, `category_comparison.json` |
| 7 — retired | No grammar branch exists in the active engine | No generated output |
| 8 — informative rendering | Render and reverify SVG content, glyphs, chart primitives, metadata, and geometry | `infographic.svg`, `verification.json` |

The bank contains 1,519 templates from 1,510 references in five organizations: `regular_columns`, `mixed_sections`, `text_visual_composition`, `repeated_panels_grid`, and `illustration_centered_composition`. The gzip resource decompresses to the exact published Step 3 bytes. Its raw-file SHA256 is `d5a9c9b978c578dd21036340f8c75682a1a4d224c1977884b9b4de10d6507d29`. The package includes schemas, DejaVu fonts and license, original source hashes, source snapshots, and compiler provenance; no external research directory or source artwork is required at runtime.

Retrieval determines evaluation order, not the winner. All compatible references are searched. The unchanged objective is lexicographic: minimize font degradation, then absolute occupancy error from 0.78, then source-geometry deformation, then stable tie keys. A smaller font can be pruned only after a feasible larger-font candidate from the same template dominates it. A reference's category is source provenance; generated artwork is not independently certified as belonging to that category.

## Results and decoration handoff

`result.json` contains the status and an artifact map of paths relative to the output directory. Relevant statuses include `completed`, `needs_data`, `validation_failed`, `unsupported_chart`, `no_feasible_layout`, and `configuration_error`. Failures return their stage and reason and do not emit a verified SVG or decoration handoff.

Successful runs also preserve `fitted_measurements.json`, `selected_reference.json`, `source_snapshot.json`, and `reproduction.json`. The reproduction report records content, layout, SVG, bank, and artifact hashes. Reproduce SVG hashes with the same pinned runtime dependencies, particularly `fonttools==4.69.1`, and the bundled font files. Different fontTools versions can serialize equivalent glyph outlines differently; matching reference selections or visual appearance alone does not imply byte-identical SVGs. `progress.json` is the stage ledger. Both `infographic.svg` and optional `infographic.png` retain the declared `1200 × 1600` or `1600 × 1200` canvas; the UI scales their display without changing exported dimensions. The result map includes `svg`, `manifest`, `handoff`, `ledger`, and `selection` aliases for application integration.

`decoration_handoff.json` contains the verified SVG hash, resolved content hash, layout hash, selected reference, fixed canvas, and foreground boxes. The verified run remains the authoritative layout and content record. Decoration requires `result.json` to be `completed` and checks that the SVG, layout, resolved manifest, verification, and handoff agree. Each derivative attempt stores its own files and result receipt under `decoration/` in the run directory.

### Adaptive decoration

The decorator uses the evaluated automatic workflow bundled in `decoration/`. The CLI prepares the actual informative blueprint locally by default. Artwork generation runs when requested through the CLI or the browser’s **Include artwork** option. [Commands and environment setup](../README.md#decorate-a-verified-run)

1. **Plan artwork.** The engine uses measured occupancy, open space, and chart counts to decide the initial route. The selected provider writes a topic-specific art brief. OpenAI and Gemini generate raster artwork. Claude produces SVG artwork that is rasterized locally. The brief and blueprint guide the artwork, and the prompt instructs the model to leave the painting free of text, numbers, and charts.
2. **Route A on the original canvas.** The artwork model sees the actual informative blueprint at its original canvas size. CPU fitting detects quiet surfaces using luminance and variation in the artwork, then jointly searches for positions and permitted line breaks, font sizes, and scales for the native groups. A second full-page candidate is conditional, and the engine can relax its minimum font size by up to 15%. If one or two components remain unresolved in both the raw and joint checks, one localized seam edit can repair their reading surfaces. A denser unresolved fit escalates to Route B before any seam edit.
3. **Route B on an expanded canvas.** The engine plans one spread with a scenic illustration area. The policy expands the height by 32% or the width by 30% for a side scenic stage. Native groups move as intact units at their original scale. The artwork model receives the expanded informative blueprint and a brief for that spread.
4. **Restore and check the native foreground.** Local composition preserves wording, glyph content, chart data, and reading order. Adaptive reflow can change the positions and wrapping of native content in the derivative. The informative SVG and underlying verification records remain intact. Canonical preservation is required. The receipt records Chromium geometry, pixel contrast, and artwork diagnostics as available. Geometry, contrast, and artwork findings can accompany a diagnostic export with warnings.

The derivative receipt gives the initial and final route when selected, the execution outcome, model dispatch counts, and paths to available blueprint, artwork, PNG, and SVG files. It also references the worker log, gallery, protocol, and final audit where available. The adaptive outcome distinguishes `native_fit_pass`, `seam_rescue_pass`, `planned_route_b`, `placement_fallback`, and `execution_fallback`. The separate status field records `prepared` for local preparation, `completed` or `completed_with_warnings` for exports, and `failed` for errors. These are execution statuses and diagnostics. Editorial quality is assessed separately.

The explicit `--artwork` replay accepts a saved opaque PNG at the verified canvas size. It restores the foreground at the original scale and positions without provider calls. That replay uses the fixed input layout and does not execute the adaptive routes.

## Replay and checks

```bash
# New requirement: calls the configured intake model.
python backend/arxiv_runner.py --request "Explain global CO2 from 2000 to 2024 with one chart and two paragraphs." --output-dir outputs/new-run

# Saved request and plan: no provider call.
python backend/arxiv_runner.py --input-file examples/arxiv/co2_request.json --output-dir outputs/example-run

# Frozen raw manifest: bypasses intake and preserves all content.
python backend/arxiv_runner.py --manifest outputs/example-run/manifest.json --output-dir outputs/replay-run

# Replay a plan against the same requirement and resolved evidence.
python backend/arxiv_runner.py --request "Explain global CO2 from 2000 to 2024 with one chart and two paragraphs." --plan outputs/new-run/intake/plan.json --output-dir outputs/plan-replay

# Targeted Python checks, without archived runtime dependencies.
python -m pip install -e './riskscribe_supplement[test]'
python -m pytest riskscribe_supplement/tests/test_arxiv_*.py

# All twenty reviewed manifests, twice; no API call or external research paths.
python backend/verify_arxiv_benchmark.py --output-dir outputs/benchmark --repeat 2
```

The exact twenty raw manifests are shipped in `examples/arxiv/benchmark/`. The verification script first checks their byte hashes, then compares every run's winning template and SVG/layout hashes with the pinned expected report. It checks repeated-run equality and complete reference-only search, writes `benchmark_report.json` plus the per-run artifacts, prints a compact result, and exits with status 1 for any mismatch. Use a fresh directory; `--repeat` defaults to 2 and requires at least two runs. It uses no API, credentials, source downloads, or external research directories.

The benchmark report in `clearvis/arxiv/resources/benchmark_validation.json` records forty successful executions: two runs of each of twenty original development cases. All selected the published winning template, completed the reference search, evaluated zero grammar candidates, and reproduced SVG/layout hashes. Dedicated tests cover invalid content hashes, source and role bindings, unsupported requests, no-fit cleanup, and SVG attribute escaping. Archived tests require their original research environment and are outside this minimal runtime's validation scope.
