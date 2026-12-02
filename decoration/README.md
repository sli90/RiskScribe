# RiskScribe decoration pipeline

This package contains the evaluated artwork and native composition workflow. The browser integration passes the informative SVG here after its content and layout verification passes. The original verified SVG remains separate from the decorated export.

## Setup

Use Python 3.12 on Windows. Install Node.js, Chrome or Edge, and Tesseract. The measured native renderer uses local Windows fonts. Run these commands from `decoration`:

```powershell
.\setup.cmd
.\run.cmd --verify-offline
```

The setup script creates a local `.venv` and installs the pinned dependencies. The offline check verifies the runtime file hashes, imports, and local tools. It runs with zero model calls. The package requires no GPU or Docker.

## Run on verified content

Provide an informative SVG with its embedded verified manifest or a one-case packet ZIP. To prepare the structural blueprint locally, run:

```powershell
.\run.cmd --input ..\outputs\example\infographic.svg --output outputs\example --prepare-only
```

For standalone model generation, copy `.env.example` to `.env` or configure the corresponding server process environment variables. Use a new output directory for a live run:

```powershell
.\run.cmd --input ..\outputs\example\infographic.svg --output outputs\example-decorated --models gpt --allow-api-calls
```

Choose `gpt`, `claude`, or `gemini`. The provider and model IDs are recorded in `config/models.json` and in each run. `--env-file` can point to a different credential file. Outputs stay in `decoration/outputs`, and `GALLERY.html` shows the progress and retained exports.

## Evaluated workflow

1. Measure the actual informative blueprint and choose a route from the geometry.
2. Send the blueprint and grounded written brief to the selected provider. The brief requests artwork free of text, chart marks, and numbers.
3. Route A fits the native components to quiet surfaces on the original canvas. It can evaluate a second artwork candidate and, for eligible layouts, perform one local seam repair.
4. Route B plans an expanded canvas before artwork generation and translates intact native groups into the reading surfaces.
5. Compose the original content with the artwork and record canonical preservation, Chromium geometry, and pixel contrast. The browser publishes a decorated export only after canonical preservation passes and displays fallback or diagnostic warnings separately.

The package records the reference manuscript SHA-256 and verifies the exact evaluated policy bytes. Run receipts report document verification only when an exact local manuscript is available. The branch ships the runtime and policy without the manuscript, benchmark packets, saved paintings, or past run outputs. The source inventory in `provenance` records the preserved files and packaging adjustments.
