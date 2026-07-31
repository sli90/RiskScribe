# RiskScribe Reviewer Quick Start

This guide provides the shortest reproducible commands for reviewers. Run all
commands from the `riskscribe_supplement` directory.

## Which Run Should I Use?

| Goal | Docker required? | API keys |
|---|---:|---|
| Replay the exact bundled reference | No | None |
| Run RiskScribe from a raw user requirement | Yes | OpenAI, Gemini, Claude |

## Included Input/Output Example

The
[`Mobile County land-cover reference`](examples/mobile_land_cover_reference/)
can be inspected without Docker or API calls. It includes the user requirement,
retrieved records, structured output data, exact PNG/SVG, mutable background,
immutable registry, and render manifest.

Section 2 shows how to replay and verify this exact paired output.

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

Do not commit `.env`. The included `.gitignore` excludes it.

## 2. Exact Reference Replay

This command requires neither Docker nor API keys:

```powershell
python runtime/replay_reference.py `
  examples/mobile_land_cover_reference/input.json
```

Expected files:

```text
outputs/references/mobile_land_cover_reference/infographic.png
outputs/references/mobile_land_cover_reference/infographic.svg
outputs/references/mobile_land_cover_reference/replay_manifest.json
```

The replay verifies the hashes of the frozen input/output package and copies
the exact paired PNG and SVG. It does not generate a new design or call an
image model. To choose another destination:

```powershell
python runtime/replay_reference.py `
  examples/mobile_land_cover_reference/input.json `
  --output-dir outputs/references/reviewer_run_01
```

On Linux or macOS, replace the PowerShell continuation character with `\`.

## 3. Full RiskScribe Run

Use this path to start from the raw user requirement and execute retrieval,
selection, rendering, and the two-round multi-agent review.

First, add the required model keys to `.env`:

```text
OPENAI_API_KEY=your_key_here
GEMINI_API_KEY=your_key_here
CLAUDE_API_KEY=your_key_here
```

Then start the bundled PostGIS data service:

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

The `factual_content` object in the example remains available as a frozen
inspection fixture. During the full run, RiskScribe uses the raw `requirement`,
applies the `options`, and retrieves the corresponding records from the
bundled database.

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
