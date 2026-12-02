# Upload and run decoration

Double-click `Start_Decoration.cmd`, choose a LayoutBank ZIP or SVG on the local browser page, and click **Generate**. Keep the local service running while jobs process. PNG, native SVG, report and a complete result archive appear when validation passes. The local service reads the already-configured project API key; it never sends the key to the browser.

No assistant edits, coordinate choices, prompt writing or per-case approvals are part of a run. The controller automatically selects the input adapter, checks the original content and geometry, requests topic-specific GPT-5.4 art direction, generates a GPT Image 2 artwork-only page, detects painted reading surfaces, reflows native text/charts, selects all placements together, synchronizes ink, validates actual Chromium pixels and exports.

There is one automatic full-page regeneration after a failed candidate. After the second candidate, one fitting attempt may reduce minimum font floors by at most 10%. Ink can move automatically toward a contrast endpoint without changing the artwork. These reductions do not compound. All failed attempts remain in the job report, and no fallback model or fabricated/omitted fact is substituted.

## Inputs

- New LayoutBank exports: ZIP containing the infographic SVG, or the SVG alone when its `riskscribe-manifest` embeds the canonical content, records, layout and checksums. Block names, topics, counts and canvas sizes are read from the upload. Local outlined glyph references are normalized safely, without OCR or retyping.
- Original verified native packets: ZIP containing one renderer-owned SVG and its `immutable_registry.json`, plus any required local chart contracts/scaffold. These route to the existing verified-SVG workflow automatically.

A flattened screenshot or an arbitrary SVG lacking verified content/geometry is not a complete input packet. It receives an automatic unsupported-input report before any model call. Malformed, ambiguous, unsafe, infeasible or unverifiable inputs receive a report instead of an incorrectly labeled final composite. The upload workflow does not ask an assistant to repair them. Successful export means technical validation passed; it is not a guarantee of editorial quality for every possible design.

Native LayoutBank horizontal-bar geometry can adapt while retaining full-precision proportions and display strings. Other supplied native chart encodings remain intact unless an explicit supported canonical renderer owns their redraw. Text-only and embedded informative-image packets are supported when their native content contract is complete. The artwork backend accepts aspect ratios from 1:3 to 3:1; unavailable dependencies, models or external services are reported.

## One command

```powershell
Clearvis_pipeline/.venv-local-sdxl/Scripts/python.exe Clearvis_pipeline/experiments/automatic_decoration/run.py --input case_11.zip --allow-paid
```

The output folder is created automatically under `Clearvis_pipeline/outputs/automatic_decoration_runs/`. To choose a location, add `--output PATH`. Repeating an unchanged completed run reuses its verified exports and makes no model calls. Changed or corrupted completed artifacts are preserved and reported rather than silently replaced.

Use `--capacity-only` to check input/geometry without paying for model calls. `--artwork PATH` is an explicitly labelled CPU replay mode for tests; it is never selected as an automatic model fallback. The browser always runs the full generation workflow after Generate is clicked.

For a ZIP containing multiple case directories, use the batch wrapper:

```powershell
Clearvis_pipeline/.venv-local-sdxl/Scripts/python.exe Clearvis_pipeline/experiments/automatic_decoration/batch.py --input 20_cases.zip --output Clearvis_pipeline/outputs/my_decoration_batch --workers 3 --allow-paid
```

It preserves each case's SVG/JSON bytes in a separate packet, runs CPU preflight before generation, and invokes the same single-case controller. It adds no manual art direction or case-specific fitting. The original archive, each case's model ledger, failures and validated exports remain available. Finished cases are not resubmitted on resume. `GALLERY.html`, `CONTACT_SHEET.png` and `decorated_batch.zip` collect the results. Omit `--allow-paid` for CPU preflight only.

After a shared renderer update, `--reuse-generated-from PREVIOUS_BATCH` can refit previously generated paintings without paying for duplicate images. Reuse requires the same archive, packet and source hashes and intact model receipts. All saved attempts are tried in their original order, with no manual image selection. These cases are explicitly labelled artwork replay, with the original generation provenance retained; cases without saved artwork run fresh generation normally.

## Environment and service

This workspace's `.venv-local-sdxl` environment is already configured. Required local dependencies are Python 3.11+, Pillow, NumPy, SciPy/HiGHS, CairoSVG, defusedxml, OpenAI, Pydantic, python-dotenv, Node, Chromium and Tesseract. Existing verified-SVG inputs may additionally require their recorded fonts; native outlined LayoutBank text uses its embedded glyph shapes.

Run the service directly with:

```powershell
Clearvis_pipeline/.venv-local-sdxl/Scripts/python.exe Clearvis_pipeline/experiments/automatic_decoration/upload_app.py --port 8765 --open-browser
```

The service binds to localhost, queues jobs one at a time and keeps uploads/results inside the project. The page shows stage progress and sanitized logs. Downloads are restricted to the job's validated manifest and known diagnostic reports. No Docker, Colab or local diffusion GPU is needed; the language/image model stages use the existing OpenAI API integration.

## Validation

```powershell
Clearvis_pipeline/.venv-local-sdxl/Scripts/python.exe -m unittest discover -s Clearvis_pipeline/experiments/automatic_decoration -p "test_*.py" -q
```

Tests cover input/archive safety, contrasting layouts and IDs, column topology, wrapping, chart proportions, native media, complete workflow retries and budgets, final-pixel validation/cache integrity, and real localhost upload/status/download requests. Execution evidence is saved separately in the automatic validation output folder. CPU replay, mocked-model tests and fresh paid runs are labelled distinctly.
