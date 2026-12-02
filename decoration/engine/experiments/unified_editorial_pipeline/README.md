# Unified editorial pipeline

This controller uses frozen canonical SVG packets and one deterministic geometry router. It keeps native wording, glyphs, numbers and intrinsic chart geometry in Python/SVG throughout. Generative models supply artwork and art direction only.

From `Clearvis_pipeline`, prepare the entire cohort without API calls:

```powershell
.\.venv-local-sdxl\Scripts\python.exe experiments/unified_editorial_pipeline/run.py --prepare-only
```

Run the authorized batch:

```powershell
.\.venv-local-sdxl\Scripts\python.exe experiments/unified_editorial_pipeline/run.py --allow-api-calls
```

Defaults read `outputs/automatic_20_cases_20261125_run03`, reuse audited approvals from `outputs/automatic_20_cases_20261126_run06`, and write only `outputs/unified_20_cases_final_v1`. `--source-run`, `--approved-run` and `--output` accept other compatible prepared packets. An input SVG must already have a canonical manifest and measured layout packet; this controller does not invent missing canonical chart records.

The full routing table is saved before inference. Route A reuses an exact audited approval whenever available; otherwise it evaluates both cached paintings at font-floor relaxation 0.15. A clean native fit needs no model. One or two unresolved components permit one gap-bridged seam edit. Three or more escalate before image dispatch. Route B uses translation-only expanded geometry, individual 28 px protection and an additional 36 px scenic transition. Height expands by 32%, or width by 30% for a side stage; the side stage is consequently about 23% of the final width.

One shared strict JSON request to `gpt-5.4-2026-03-05` directs all Route-B cases and coordinates four editorial print families. Each expanded case receives exactly one `gpt-image-2` job through the installed, unchanged imagegen CLI. Both clients disable transport retries. A durable ledger prevents resubmitting completed, failed or uncertain jobs. The CLI uses `images.edit` with the blank structural blueprint as its reference, without an existing painting or mask; this is artwork-only full-spread generation. A different model is never substituted.

Native composition removes certified non-data card surfaces, synchronizes pigments, and uses multiply for dark ink and normal alpha for light accent ink. Actual pixel contrast may trigger a local paper wash and at most three CPU pigment-strengthening passes. The original canonical SVG independently remains the geometry/fact authority. A style/canvas-normalized reference is explicitly used for fixed-canvas pixel validation.

Brief validation is independent for each case: an invalid source quotation falls back only that brief to the already-grounded cached theme. Valid briefs survive. Saved model responses can be recovered on CPU without another request; already-dispatched prompt/direction bytes remain locked. `--resume-cpu-recovery` archives a previous unified runtime record when adopting a local parser fix, and requires unchanged source runs, image dispatchers and model-budget policy. Recovery evidence retains the original response and failed grounding receipt.

Every case exports PNG, SVG and a report. Chromium geometry, direct canonical preservation and independent pixel contrast remain passive diagnostics. Text requires 4.5:1 and quantitative ink 3:1 on at least 99% of eligible component pixels; reports expose passing fractions. No aesthetic VLM calls or export vetoes are used. Export completion and full diagnostic validation are reported separately. An API failure produces a clearly labelled native paper fallback rather than another paid attempt. An unexpected compositor failure retains native content and reports unmeasured diagnostics.

`GALLERY.html`, `CONTACT_SHEET.png`, `batch_summary.json`, `final_audit.json` and per-case ledgers distinguish new calls from historical usage, exact reuse from new artwork, and measured passes from warnings. `--finish-only` regenerates those reports without inference. Full preservation snapshots verify that prior runs and their frozen dependencies are unchanged. Runtime fingerprints bind resumptions to the same implementation.

Run focused offline checks with:

```powershell
.\.venv-local-sdxl\Scripts\python.exe -m unittest discover -s experiments/unified_editorial_pipeline -p 'test_*.py'
```

This release standardizes an auditable runner; diagnostic validation does not claim that every generated illustration has received aesthetic approval. Prompts are saved under each case's `image_prompt.txt` and the shared theme request/response is retained under `theme/`.

The blueprint guarantees its own geometry, not image-model compliance. A generated painting can still contain a card-like edge or scenery inside a reading zone even when native geometry and pixel contrast pass. Such observations remain explicit audit caveats and do not hide exports or trigger extra image calls.
