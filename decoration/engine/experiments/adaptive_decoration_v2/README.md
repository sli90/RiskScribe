# Adaptive automatic decoration: connected paper and final-composite review

This runner reuses the two cached paintings and immutable native SVG content from an earlier batch. It never requests a new full-page painting or rewrites factual content.

Stage 1 runs measured native outline reflow against both paintings at the original font floor, followed by a bounded 15% floor relaxation. Surface texture is measured after light luminance smoothing; real glyph and quantitative-mark contrast is still verified against the original pixels. Title words can wrap while their attached subtitle remains a separate line group.

Stage 2 ranks the cached OCR-clean paintings at exactly 15% font-floor relaxation by raw unresolved-component count, then target pixel-union area, then attempt number. Joint planning cannot silently switch to a denser source. A recorded, user-authorized exception selects case_15 attempt 1 and repairs its detected "Wre" in the same masked edit as chart2; this source is explicitly recorded as OCR-dirty until repaired. Generic Stage-2 placement enrichment adds measured positions within already observed quiet surfaces, retaining the original native variants and contrast checks. Compact repair targets use actual minimum native chart dimensions. Additional repairs required by joint geometry are reported explicitly.

The rescue samples paper and grain from the selected painting, seeds individual unresolved surfaces with 20px padding, and protects each original target plus 8px. An OpenCV seam ring spans approximately 18px inside the seeded edge and 65px outside it. The configured GPT Image 2 edit sees only that ring as editable. A deterministic compositor restores protected cores, passing regions, and all pixels outside the repair union. OCR detections are additional individually recorded repair targets.

Gaps smaller than 45px between target seeds and neighboring observed light-paper cards are bridged along their overlap span. These individual corridors form a pixel union with the paper supports; no rectangular envelope is used. Passing native pixels stay unchanged. Internal joins are excluded from inpainting, and editable outer seams remain inside the original target's 65px repair footprint. The API mask itself feathers outward from protected cores; new compositions use that exact mask without another opacity ramp. Legacy cached compositions retain their original behavior and hashes.

Native fitting, Chromium geometry and independent WCAG validation finish before visual review. GPT-5.4 reviews the final native PNG with original/rescued backgrounds as context. Native words and numbers are legitimate, and natural watercolor pooling is acceptable. The gate rejects genuine defects visible in the finished page: digital box borders, whitening halos, amputated objects, text/art collisions and distracting joins. Background-only approval cannot authorize a new export.

Bounded pigment design targets of 6:1, 9:1 and 15:1 provide headroom for unchanged 4.5:1 text and 3:1 chart-mark exported-pixel acceptance checks.

An earlier masked edit can be reused with `--seam-cache` only when its complete geometry, source, mask, request and output hashes match. `--rebuild-seams` records that prior edit as history and permits one new connected-paper edit. `--reuse-rescued-run` plus `--native-diagnostics` instead imports an unchanged rescued painting and its independently validated native PNG/SVG for final-composite review, without an image call or a new native fit. Previous calls remain visible in lineage totals. The current run permits at most one new masked edit and one final review per case; historical bounds are explicit in policy.json.

Only completed exports have one of these routes:

- `stage1_native_pass`
- `stage2_seam_rescue_pass`

Both require the unchanged native-content, Chromium geometry, and independent WCAG checks. Stage 2 additionally requires recomputed pixel ownership, clean background OCR, and an automated integration review. Failed or pending cases have no final infographic export. Sampled paper is part of Stage-2 artwork preparation; no opaque vector cover-up is inserted into the final SVG.

## Run

Use the project Python environment from `Clearvis_pipeline`. The image edit uses the existing project API configuration through the installed, unchanged imagegen CLI. The full-page generation budget is zero; the maximum is one new masked image edit and one visual review per rescued case. Transport retries used by the official CLI are disclosed separately from semantic jobs.

The `full20` phase preserves the seven approved run05 exports byte-for-byte, with their historical evidence and zero new model calls. It rebuilds all thirteen nonapproved cases from original cached paintings, never from failed rescued backgrounds. Failed old masks with inward composition feathering cannot be reused as current rescues. case_20 receives one fresh masked edit with an explicit constraint against duplicated objects. Source-planning preflights are CPU-only and adopted only after all source, dependency and artifact hashes match.

```powershell
$py = '.venv-local-sdxl/Scripts/python.exe'
& $py experiments/adaptive_decoration_v2/batch.py --source-run outputs/automatic_20_cases_20261125_run03 --output outputs/automatic_20_cases_20261126_run06 --calibration outputs/adaptive_run04_calibration_20261126/verified_pilot --calibration outputs/adaptive_run04_calibration_20261126/remaining_cpu --approved-run outputs/automatic_20_cases_20261126_run05 --approved-source-snapshot outputs/adaptive_run06_source_snapshot_20261126 --source-preflight outputs/run06_source_planning_preflight_20261126 --phase full20 --allow-seam-edits --workers 3
```

The summary distinguishes preserved approvals from newly approved rescues and counts failed model jobs. Every failed quality gate remains visible and withholds the final export. A completed batch means every case was evaluated; it does not imply every case received aesthetic approval.

The earlier fast-verification command remains available:

```powershell
$py = '.venv-local-sdxl/Scripts/python.exe'
$source = 'outputs/automatic_20_cases_20261125_run03'
$result = 'outputs/automatic_20_cases_20261126_run05'
$calibration = 'outputs/adaptive_run04_calibration_20261126/verified_pilot'
$remaining = 'outputs/adaptive_run04_calibration_20261126/remaining_cpu'
$seamCache = 'outputs/automatic_20_cases_20261126_run04_refined'
$diagnostics = 'outputs/adaptive_stage2_diagnostics_20261126'

# Fast verification: case06 gap-bridged edit first; five cached final reviews;
# then cases07/15/20 only if the six-case approval rate becomes positive.
& $py experiments/adaptive_decoration_v2/batch.py --source-run $source --output $result --calibration $calibration --calibration $remaining --seam-cache $seamCache --reuse-rescued-run $seamCache --native-diagnostics $diagnostics --phase fast --allow-seam-edits
```

The fast phase adopts the existing all-20 CPU calibrations. Positive means at least one of the six initially rejected rescues receives final-composite approval and the integrity audit passes; this threshold is recorded in fast_verification_gate.json. Unapproved cases remain withheld. The default all phase still requires its full pilot gate before broader expansion.

Calibration fingerprints and the current run's policy/runtime must match on resume. Completed jobs are reused by hash; uncertain paid jobs are never automatically submitted twice. The previous V2 source is preserved in outputs/adaptive_run05_source_snapshot_20261126. run03, its original validators and all frozen artifacts remain unchanged.

`GALLERY.html`, `CONTACT_SHEET.png`, `failure_breakdown.json`, `final_audit.json`, and `adaptive_results.zip` are generated under the new result directory. The parent run, its cached paintings, native SVGs, and audited dependencies are checked for byte identity. The parent directory must never be used as the output directory.

## Verification

```powershell
& $py -m unittest discover -s experiments/adaptive_decoration_v2 -p 'test*.py' -q
```

These offline checks do not count as GPU inference, paid image edits, or aesthetic approval. Pilot outputs must pass the actual runtime gates before expansion.
