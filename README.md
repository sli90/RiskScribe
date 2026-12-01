# RiskScribe

RiskScribe turns a short requirement and source evidence into a verified, informative SVG. The active `riskscribe-arXiv` runtime implements the deterministic method developed for the RiskScribe research:

**Requirement → validated content manifest → chart selection → content measurement → reference retrieval → constrained fit → informative SVG.**

An LLM proposes the story and its evidence bindings. Local code checks the manifest, calculates numerical assertions from exact tables, locks chart choices, and evaluates every compatible reference layout. The renderer preserves text, data, roles, and the fixed canvas. Missing evidence or an infeasible fit produces an explicit failure report. Grammar fallback and decoration are disabled.

## Run locally

Use Python 3.11 or later. From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ./riskscribe_supplement
cp .env.example .env
```

Set `OPENAI_API_KEY` in the root `.env` for new natural-language requests. `RISKSCRIBE_INTAKE_MODEL` defaults to `gpt-6.2-astra` and can be changed to an API model available to your account. Keys stay on the server. Saved plans and frozen manifests can be replayed without an LLM call.

Start the UI:

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). Enter the requirement, choose an orientation, and optionally provide source tables. The Next.js server invokes the Python runner; no separate Python web server is required. It discovers the root `.venv` automatically. Set `RISKSCRIBE_PYTHON` in the server environment to use another interpreter.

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

Completed runs include `infographic.svg`, optional `infographic.png`, frozen raw/resolved manifests, chart decisions, measurements, retrieval and fit traces, validation reports, stable hashes, and `decoration_handoff.json`. The handoff locks foreground geometry and content for a future stage; it does not run decoration.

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
| `backend/arxiv_runner.py` | CLI bridge used by the web application |
| `backend/pipeline_runner.py` | Compatibility wrapper delegating to the active runner |
| `frontend/` | Requirement entry, run status, informative preview, and artifact downloads |
| `examples/arxiv/` | Replayable request examples |
| [`docs/arxiv_pipeline.md`](docs/arxiv_pipeline.md) | Stage contracts, input formats, outputs, and reproduction details |
| `LayoutBank/` and other supplement research modules | Retained historical research and discovery code |

Historical framework selectors, decorators, and their documentation remain in the repository for research context. They are outside the active application and console entry points. Their original Python 3.12 dependency environment remains in `riskscribe_supplement/requirements.txt`.

## License

See the repository and supplement license files. The bundled DejaVu fonts retain their license in `riskscribe_supplement/src/clearvis/arxiv/resources/fonts/LICENSE_DEJAVU`; source-data notices and provenance accompany the evidence catalog.
