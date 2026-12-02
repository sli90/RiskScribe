# RiskScribe

RiskScribe turns a short requirement and source evidence into a verified, informative SVG. The active `riskscribe-arXiv` runtime implements the deterministic method developed for the RiskScribe research:

**Requirement → validated content manifest → chart selection → content measurement → reference retrieval → constrained fit → informative SVG.**

An LLM proposes the story and its evidence bindings. Local code checks the manifest, calculates numerical assertions from exact tables, locks chart choices, and evaluates every compatible reference layout. The renderer preserves text, data, roles, and the fixed canvas. Missing evidence or an infeasible fit produces an explicit failure report. The deterministic workflow ends at the verified SVG. Decoration runs separately after verification.

## Run locally

Use Python 3.11 or later. From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ./riskscribe_supplement
cp .env.example .env
```

Set your `OPENAI_API_KEY` in the root `.env`. The same server-side key is used for story planning, OpenAI art direction, and GPT Image 2 artwork. `RISKSCRIBE_INTAKE_MODEL` defaults to `gpt-6.2-astra` and can be changed to an API model available to your account. Saved plans and frozen manifests can be replayed without an LLM call.

Start the UI:

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). Enter the requirement, choose an orientation, and optionally provide source tables. The Next.js server invokes the Python runner; no separate Python web server is required. It discovers the root `.venv` automatically. Set `RISKSCRIBE_PYTHON` in the server environment to use another interpreter.

With **Include artwork** selected, **Generate infographic** runs the OpenAI decoration profile after SVG verification. The browser shows the decorated PNG and SVG alongside the verified original. Clear the option to generate only the verified SVG. Artwork uses the bundled `decoration/` runtime and can incur API charges. See [decoration setup](#decorate-a-verified-run).

Optional PNG previews use an installed `rsvg-convert` or CairoSVG:

```bash
python -m pip install -e './riskscribe_supplement[preview]'
```

SVG generation works without a rasterizer. `backend/requirements-arxiv.txt` is an alternative pinned environment including the optional CairoSVG dependency. System Cairo libraries may be needed for CairoSVG.

## Command line

From the repository root, with the environment activated:

```bash
python backend/arxiv_runner.py \
  --request "Explain the global atmospheric CO2 trend from 2000 through 2024 with one chart and two text boxes." \
  --output-dir outputs/co2-new
```

The output directory must be new or empty. Every invocation prints one result JSON object. `riskscribe-arxiv` and `riskscribe-run` invoke the same active CLI after installation.

Replay the supplied example request and story plan without an API call:

```bash
python backend/arxiv_runner.py \
  --input-file examples/arxiv/co2_request.json \
  --output-dir outputs/co2-example
```

Replay a frozen content manifest:

```bash
python backend/arxiv_runner.py \
  --manifest outputs/co2-example/manifest.json \
  --output-dir outputs/co2-replay
```

Use `--tables tables.json` for source tables, `--plan plan.json` to replay an intake plan with the same requirement and evidence, and `--no-preview` to produce SVG without PNG.

## Evidence and supported scope

The bundled catalog contains eight dated public-source snapshots: NOAA CO2, methane, nitrous oxide, and contiguous-U.S. precipitation; NASA global and zonal temperature anomalies; and World Bank selected-country population and forest area. Source URLs, retrieval dates, units, coverage, and raw-file hashes are retained. Scope checks reject unsupported geography, missing observations, incompatible temporal resolution, and requests for live data.

Other topics require supplied JSON tables. Supplied data are recorded as user supplied; source authenticity is not independently certified. The active resolver does not automatically connect to a live database or substitute an unrelated example when evidence is missing.

The current method supports:

- Three to eight body blocks: one to three charts and two to six text paragraphs.
- Five semantic roles: hook/situation, evidence, context, action/interpretation, and source. Roles may own multiple blocks; the source role is metadata.
- Line, bar, scatter, and donut charts, subject to data and analytical-intent validation.
- Fixed portrait `1200 × 1600` or landscape `1600 × 1200` canvases.
- A frozen bank of 1,519 templates from 1,510 references across five source organizations.

Completed runs include `infographic.svg`, optional `infographic.png`, frozen raw/resolved manifests, chart decisions, measurements, retrieval and fit traces, validation reports, stable hashes, and `decoration_handoff.json`. The handoff records and protects the verified foreground geometry and content used as the starting point for decoration.

## Decorate a verified run

The decoration pipeline is included in `decoration/`. On Windows, run `.\decoration\setup.cmd` from this checkout. It uses its own Python 3.12 environment with local Chromium, Node.js, and Tesseract. Use `--decoration-package` if you keep the runtime in another directory.

From this repository in PowerShell, validate a completed run and prepare the actual informative blueprint locally. Preparation is the default and makes no provider calls.

```powershell
& .\decoration\.venv\Scripts\python.exe backend/decorate_infographic.py outputs/co2-example --prepare-only
```

Run the evaluated adaptive workflow with the selected provider. This can incur API charges.

```powershell
& .\decoration\.venv\Scripts\python.exe backend/decorate_infographic.py outputs/co2-example --allow-api-calls --model gpt
```

Choose `gpt` (GPT-5.4 direction and GPT Image 2 artwork), `claude` (Sonnet direction and SVG artwork rasterized locally), or `gemini` (Gemini direction and raster artwork). Model IDs are configured in the decoration package. The command reads the repository `.env` or the file named by `--env-file` for model generation.

The artwork generator receives the actual informative blueprint and a topic-specific brief asking for artwork free of text and charts. Route A uses the original canvas and fits native blocks into quiet surfaces detected on the painting. The engine can try a second candidate and, when eligible, perform one localized seam repair. Route B plans an expanded editorial canvas and translates intact native groups to make space for a scenic illustration. Local composition restores the verified native content in each route. [Workflow details](docs/arxiv_pipeline.md#adaptive-decoration)

For an offline, fixed-geometry composite, use `--artwork <path>` with a saved opaque PNG at the verified canvas size. This mode restores the original positions and scale and skips the adaptive routes.

Each attempt that accepts the verified handoff records its `result.json` and any decorated SVG and PNG under `decoration/` in the completed run directory. The original informative SVG and verification artifacts remain the source of truth. The decoration receipt reports the route, outcome, and available diagnostic results. It distinguishes `prepared`, `completed`, `completed_with_warnings`, and `failed`. An exported derivative can carry fallback or diagnostic warnings. During live runs, the terminal prints the progress gallery and worker log paths to standard error.

### One command

From the repository root with the arXiv Python environment active, replay the saved request and prepare the verified blueprint in the same invocation. The saved plan and prepare-only decoration make no provider calls.

```powershell
python backend/arxiv_runner.py --input-file examples/arxiv/co2_request.json --output-dir outputs/co2-decorated --decorate
```

Add `--allow-decoration-api-calls` to run the adaptive workflow. `--decoration-model` selects `gpt` (default), `claude`, or `gemini`. Use `--decoration-python` to point to the decorator's Python interpreter if it differs from the package `.venv`. Optional `--decoration-package` and `--decoration-env-file` set the package and credentials paths.

The command prints one JSON object with the informative result and the `decoration` receipt when requested after verification. If decoration fails, the command exits with status 1 and the original run's on-disk `result.json` still records its independent verification.

## Validation and repository layout

```bash
python -m pip install -e './riskscribe_supplement[test]'
python -m pytest riskscribe_supplement/tests/test_arxiv_*.py
python backend/verify_arxiv_benchmark.py --output-dir outputs/benchmark --repeat 2
cd frontend
npm test
npm run lint
npm run build
```

The packaged core replays all twenty original development cases with the same selected templates. Two runs of each case produce identical SVG/layout hashes, complete reference searches, and zero grammar candidates. All twenty exact reviewed manifests are included in `examples/arxiv/benchmark/`, so the verification command above works from a public clone without an LLM or external research files. It compares input bytes, winning templates, and SVG/layout hashes with `riskscribe_supplement/src/clearvis/arxiv/resources/benchmark_validation.json` and writes `outputs/benchmark/benchmark_report.json`. These are mechanical development checks, not a held-out study or evidence of improved reader comprehension.

| Path | Role |
| --- | --- |
| `riskscribe_supplement/src/clearvis/arxiv/` | Active intake, evidence, deterministic layout, and rendering runtime |
| `backend/arxiv_runner.py` | Informative CLI bridge with optional verified decoration |
| `backend/decorate_infographic.py` | Decoration entry point for a completed, verified run |
| `decoration/` | Evaluated Route A/B decoration runtime and setup |
| `backend/pipeline_runner.py` | Compatibility wrapper delegating to the active runner |
| `frontend/` | Requirement entry, run status, original and decorated previews, and artifact downloads |
| `examples/arxiv/` | Replayable request examples |
| [`docs/arxiv_pipeline.md`](docs/arxiv_pipeline.md) | Stage contracts, input formats, outputs, and reproduction details |
| `LayoutBank/` and other supplement research modules | Retained historical research and discovery code |

Historical framework selectors, decorators, and their documentation remain in the repository for research context. They are outside the active application and console entry points. Their original Python 3.12 dependency environment remains in `riskscribe_supplement/requirements.txt`.

## License

See the repository and supplement license files. The bundled DejaVu fonts retain their license in `riskscribe_supplement/src/clearvis/arxiv/resources/fonts/LICENSE_DEJAVU`; source-data notices and provenance accompany the evidence catalog.
