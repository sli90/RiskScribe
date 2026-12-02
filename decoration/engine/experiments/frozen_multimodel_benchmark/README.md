# Frozen GPT / Claude / Gemini full-pipeline comparison

This experiment processes the 20 SVGs in `20_cases_without_labels.zip` through three complete decoration workflows. Code, prompts, configuration, input ZIP and runtime package versions are frozen before preparation and paid dispatch. Earlier experiments and results remain unchanged.

| Arm | Artwork | Art direction and final review |
| --- | --- | --- |
| GPT | `gpt-image-2`, official image CLI, high-quality raster | `gpt-5.4-2026-03-05` |
| Claude | `claude-sonnet-5-5` SVG code, rendered by Python/Chromium | `claude-sonnet-5-5` |
| Gemini | `gemini-3-pro-image`, 2K raster | `gemini-3.1-pro-preview` |

This compares full workflows using different artwork methods and provider-specific reviewers. Approval rates and roundtrip timings are reported as observations; model review scores are not a cross-model aesthetic ranking.

## Run

From the workspace root in PowerShell, choose a new output directory. `v1` is a CPU-only intake rehearsal. `v2` records a stopped source-snapshot setup. `v3` records a terminal preparation serialization failure with unchanged frozen code. Both have zero model dispatches and preserved source snapshots. The measured comparison uses `v4`.

```powershell
& .\Clearvis_pipeline\.venv-local-sdxl\Scripts\python.exe .\Clearvis_pipeline\experiments\frozen_multimodel_benchmark\benchmark.py --archive .\20_cases_without_labels.zip --output .\Clearvis_pipeline\outputs\frozen_multimodel_20261128_v4 --allow-api-calls
```

The paid entry point refuses a nonempty output directory. `--prepare-only` prepares inputs without models or freezing a paid run; use a separate preflight directory. `benchmark.py` is the supported entry point. Copied development recovery helpers are retained for provenance and are not invoked by the benchmark.

## Fixed protocol

- Twenty current-upload cases, three profiles, 60 recorded outcomes.
- Four complete-workflow workers, two CPU/browser slots, fixed throughout the run.
- Per case: one art-direction request, one initial artwork request, one conditional repair, and at most two final reviews. SVG code correction uses the same conditional repair slot as seam rescue.
- Maximum 300 stage dispatches; transport retries are disabled. No full-page quality regenerations or development recovery flags.
- Native fitting retains the 15% font-floor relaxation limit, source-coordinate wrapping, original chart geometry and paint guards, 8px observation grid, 12 retained surface candidates and 128-candidate pool. Configured fitting solver limit is 30s; the unchanged joint repair planner uses 45s. CPU fit, repair preparation and repair validation have a separate 600s wall budget.
- An unexpected case error becomes a terminal recorded failure. The frozen run does not patch code or restart failed model calls. A code/configuration/environment mismatch prevents further dispatch.

## Automatic stages

1. **Fresh intake and canonical locking.** Validate archive paths and assets, preserve each uploaded SVG byte for byte, verify its embedded canonical metadata, and prepare native geometry. The upload contains 41 charts and 479 records: 20 line, 16 bar, one scatter and four donut charts. Its removed visible subtitle/source presentation is preserved; hidden canonical metadata remains intact. Supplied 900px previews are reference assets. Full-resolution originals are rendered from the actual uploaded SVGs.
2. **Measured route and text-free blueprint.** The unchanged density router chooses an existing-canvas layout or an expanded spread from current geometry. The new cohort routes 11 cases to the existing canvas and nine to expanded spreads. These decisions are calculated from the new upload, without per-case position overrides. Model guides contain geometric reading/scenic reservations and no native text, glyphs or chart marks.
3. **Provider-specific direction.** Each arm generates its own structured topic-grounded scene and palette. Source quotes must match canonical content; the model never becomes the native wording or chart-data authority.
4. **Artwork generation.** GPT and Gemini create raster artwork from the guide and written direction. Claude returns bounded static SVG artwork, validated and rendered locally. Requested and returned model identities and image dimensions are recorded separately. The known provider-canvas mapping is inverted before native composition.
5. **CPU observation, reflow and validation.** Detect usable surfaces in the actual artwork, fit bounded native groups and compose real SVG content. Canonical identity, Chromium geometry/collisions, independent pixel WCAG contrast and painted-surface containment remain approval requirements. The unchanged frozen-chart assertion rejects geometry or paint changes. A shared adapter prevents the previous chart-baseline recoloring bug.
6. **Conditional surgical rescue.** Prepare paper interiors and a seam ring only when the fixed policy permits it. GPT receives a native edit mask. Claude supplies a transparent SVG overlay. Gemini receives seeded artwork and a visible binary guide; its API has no enforced native inpainting-mask field here. The exact original mask is enforced by CPU compositing afterward for every arm. Protected cores, passing regions and pixels outside edit ownership remain unchanged, then native validation runs again.
7. **Final-composite review.** The same provider arm reviews its finished native infographic. Major defects can request the sole conditional rescue when its repair/review budget remains available. A review of an unapproved diagnostic cannot approve failed CPU checks.
8. **Independent audit, reports and packages.** Independently verify approved artifacts, native metadata, saved geometry/contrast proof bindings, source/review/model hashes and seam pixel ownership. Publish approved, unapproved and failed outcomes honestly. Native PNG/SVG files remain linked from the gallery. Each provider image ZIP contains available final PNGs, initial backgrounds and all 20 diagnostic records; missing images receive failure metadata.

## Timing and reproducibility

Append-only event files distinguish workflow queue wait, CPU queue wait, CPU execution by command, model client/CLI roundtrip, SVG rendering, artwork stage wall time, audit and packaging. The outer batch wall includes fresh intake through final artifact packages. Nested/concurrent spans are not summed into elapsed wall time. API timings are client-observed; they do not reveal server-only inference time. Cache reuse and incomplete/error spans stay explicit.

The run writes `freeze_manifest.json`, per-case requests/responses and call ledgers, `TIMING_SUMMARY.json`, `TIMING_EVENTS.csv`, `BENCHMARK_STATUS.json`, `independent_audit.json`, `final_audit.json`, `DELIVERY_VALIDATION.json`, `GALLERY.html`, `CONTACT_SHEET.png`, `batch_summary.json`, `failure_breakdown.json` and three image ZIPs. Frozen native CPU code and earlier run artifacts are never edited. Credentials stay outside the frozen configuration and reports.
