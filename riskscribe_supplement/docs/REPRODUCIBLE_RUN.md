# Reproducible Run

This is the operational contract for running one requirement through retrieval,
selection, rendering, and review in the public supplement.

## Environment

Use Python 3.12, install `requirements.txt`, install the package in editable
mode, copy `.env.example` to `.env`, and start the bundled database:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -e .
Copy-Item .env.example .env
docker compose up -d
```

A full run needs `OPENAI_API_KEY`, `GEMINI_API_KEY`, and `CLAUDE_API_KEY`.
`GOOGLE_API` is optional and only used for attributed map basemaps.

## Input

The only required user field is `requirement`:

```json
{
  "schema_version": "1.0",
  "request_id": "madison_montgomery_rain",
  "requirement": "Compare recent monthly precipitation in Madison and Montgomery Counties, Alabama.",
  "options": {
    "retrieve_data": true,
    "review_mode": "review-and-revise",
    "max_review_rounds": 2
  },
  "models": {}
}
```

The optional UI selections are:

- `chart_subtype_choice`, selected from deterministically eligible subtypes;
- `layout_document_choice`, selected from compatible LayoutBank candidates;
- `tonal_mode`: `auto`, `light`, `dark`, or `mixed`;
- `review_mode` and `max_review_rounds`;
- explicit model overrides under `models`.

## Command

```powershell
python runtime/run_pipeline.py --input data/cases/example_precipitation_comparison.json
```

The output directory is printed at completion. Use `--output-dir` to pin it.

## Ordered Evidence

| Stage | Persisted evidence |
| --- | --- |
| Requirement and preflight | normalized request, environment and data status |
| Intent and retrieval | entities, action words, targets, records, 10-field shape, eligible charts |
| Fact lock and story | FactPacket, verified narrative, completeness audit |
| Framework selection | Level-1 distance ranking |
| Variant selection | Level-2 distance ranking |
| Visual roles | required semantic roles |
| Scaffold binding | immutable atoms bound to selected regions |
| Rendering | SVG/PNG, immutable registry, render manifest |
| Multi-agent review | five metrics, independent reviews, bounded repairs |
| Publication | selected final artifact and result manifest |

The immutable registry is hashed before decoration. Any Phase 5 revision is
rejected if that registry, chart semantics, layout identity, or input files
change. A semantic reviewer cannot authorize factual rewriting.

## External Nondeterminism

Classification, frozen retrieval, distance matching, immutable hashes, and
deterministic gates are reproducible. Hosted-model narrative wording,
decoration, and review prose are method-reproducible but not guaranteed to be
byte-identical. Current NOAA and Google Maps responses are time-dependent.
