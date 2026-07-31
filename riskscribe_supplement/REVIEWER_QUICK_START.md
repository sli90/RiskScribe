# RiskScribe Reviewer Quick Start

This guide provides the shortest reproducible commands for reviewers. Run all
commands from the `riskscribe_supplement` directory.

## Which Run Should I Use?

| Goal | Docker required? | API keys |
|---|---:|---|
| Run the bundled Mobile County case | No | OpenAI, Gemini, Claude |
| Run RiskScribe from a raw user requirement | Yes | OpenAI, Gemini, Claude |

## Included Input/Output Example

The
[`Mobile County land-cover reference`](examples/mobile_land_cover_reference/)
can be inspected without Docker or API calls. It includes the user requirement,
retrieved records, structured output data, exact PNG/SVG, mutable background,
immutable registry, and render manifest.

Its input also contains the frozen retrieval payload needed to run all
RiskScribe stages without a database connection.

## 1. One-Time Setup

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install -e .
Copy-Item .env.example .env
```

### Linux or macOS

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install -e .
cp .env.example .env
```

Add the required model keys to `.env`:

```text
OPENAI_API_KEY=your_key_here
GEMINI_API_KEY=your_key_here
CLAUDE_API_KEY=your_key_here
```

Do not commit `.env`. The included `.gitignore` excludes it.

## 2. Run the Bundled Case Without Docker

The input supplies a frozen retrieval override and disables live gazetteer and
database access. Run the complete RiskScribe pipeline:

```powershell
python runtime/run_pipeline.py `
  --input examples/mobile_land_cover_reference/input.json `
  --output-dir outputs/mobile_land_cover_offline
```

The final files are written to:

```text
outputs/mobile_land_cover_offline/result/infographic.png
outputs/mobile_land_cover_offline/result/infographic.svg
outputs/mobile_land_cover_offline/result/result_manifest.json
outputs/mobile_land_cover_offline/result/REVIEW_SUMMARY.md
```

This executes intent parsing, frozen-data intake, chart and layout selection,
narrative generation, fact-locked rendering, and up to two agentic review
rounds. The Treemap and reference LayoutBank document are pinned by the input.
The immutable data remain fixed, while LLM-generated styling can vary between
runs.

## 3. Run a New Requirement With Docker

Use this path to start from the raw user requirement and execute retrieval,
selection, rendering, and the two-round multi-agent review.

Start the bundled PostGIS data service:

```powershell
docker compose up -d
docker compose ps
```

Run the complete pipeline:

```powershell
python runtime/run_pipeline.py --input data/cases/example_land_cover.json
```

The command prints the generated output directory. That directory contains the
stage records, immutable fact registry, SVG, PNG, render manifest, multi-agent
review report, and selected final result.

Stop the data service when finished:

```powershell
docker compose down
```

During this run, RiskScribe uses the raw `requirement`, applies the `options`,
and retrieves the corresponding records from the bundled database.

## 4. No-API Verification

This verifies the package structure and frozen artifacts without Docker or API
calls:

```powershell
python -m unittest discover -s tests -v
```

## Common Errors

### `OPENAI_API_KEY is required`

Confirm that `.env` is in the `riskscribe_supplement` directory and contains a
non-empty `OPENAI_API_KEY`.

### `No module named openai`

Activate the virtual environment and rerun:

```powershell
python -m pip install -r requirements.txt
python -m pip install -e .
```

### Full pipeline cannot connect to PostgreSQL

Confirm Docker Desktop is running and check:

```powershell
docker compose ps
```
