# RiskScribe Reviewer Quick Start

This guide provides the shortest reproducible commands for reviewers. Run all
commands from the `riskscribe_supplement` directory.

## Which Run Should I Use?

| Goal | Docker required? | API keys |
|---|---:|---|
| Verify the package and frozen artifacts | No | None |
| Run the direct image-generation baseline | No | OpenAI |
| Run the code-interpreter baseline | No | OpenAI |
| Run RiskScribe from a raw user requirement | Yes | OpenAI, Gemini, Claude |

## Included Input/Output Example

The
[`Mobile County land-cover reference`](examples/mobile_land_cover_reference/)
can be inspected without Docker or API calls. It includes the user requirement,
retrieved records, structured output data, exact PNG/SVG, mutable background,
immutable registry, and render manifest.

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

For a baseline run, add only this value to `.env`:

```text
OPENAI_API_KEY=your_key_here
```

Do not commit `.env`. The included `.gitignore` excludes it.

## 2. Fastest Reviewer Run: Image Baseline

Docker is not used by this command:

```powershell
python baselines/run_image_gen.py data/cases/example_land_cover.json
```

Expected files:

```text
outputs/baselines/image_gen/infographic.png
outputs/baselines/image_gen/manifest.json
```

The example JSON contains both the user requirement and a frozen set of eight
Mobile County land-cover percentages. The baseline sends only `requirement` and
`factual_content` to the model. Pipeline controls such as retrieval limits and
review rounds are not sent as infographic facts.

To preserve multiple runs, choose a different output directory:

```powershell
python baselines/run_image_gen.py data/cases/example_land_cover.json `
  --output-dir outputs/baselines/image_gen/reviewer_run_01
```

On Linux or macOS, replace the PowerShell continuation character with `\`.

## 3. Optional Code-Interpreter Baseline

This command also runs without Docker:

```powershell
python baselines/run_code_interpreter.py data/cases/example_land_cover.json
```

Expected files:

```text
outputs/baselines/code_interpreter/infographic.png
outputs/baselines/code_interpreter/manifest.json
outputs/baselines/code_interpreter/response.json
```

## 4. Full RiskScribe Run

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

The `factual_content` object in the example is used by the standalone
baselines. During the full run, RiskScribe uses the raw `requirement`, applies
the `options`, and retrieves the corresponding records from the bundled
database.

## 5. No-API Verification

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

### Baseline input has no `factual_content`

Baseline runners do not query Docker. Use a frozen input containing both
`requirement` and `factual_content`, such as
`data/cases/example_land_cover.json`.

### Full pipeline cannot connect to PostgreSQL

Confirm Docker Desktop is running and check:

```powershell
docker compose ps
```
