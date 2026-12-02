# Nonblocking CPU component backing

This separate experiment exports every canonical case and records all checks as passive diagnostics. It reads the original two cached paintings and prepared SVG packets from run03. It never invokes an image model, an LLM, a visual reviewer, or a masked-edit backend. run03, run06, and their frozen dependencies are read-only.

The native adapter tries bounded outline reflow at a maximum 15% font-floor relaxation. Quiet surfaces guide placement but cannot veto an export. Complete original native geometry is the fallback. Words, glyph paths, full-precision records, chart encodings, and informative images are preserved; audited native pigment darkening is styling only.

Each painting is measured using its actual Chromium composite pixels at native text and quantitative mask samples. The raw classification does not substitute a theoretical blend calculation for those pixels. Selection minimizes failing-component count, then prefers clean artwork OCR, then less clutter, then the original attempt number. OCR is a tie-breaker and a diagnostic; it never withholds an export.

Readable components receive no backing. Failed components get individual +18px paper supports and short bridges for gaps below 45px. The renderer samples the same painting's warm paper and fine grain, displaces the contour with deterministic multi-octave noise, uses a tight 3px transition and a subtle 3.5px pooling rim, and searches opacity from 0.82 through 0.96. Readable components and dark hero brushstrokes remain protected. A contrast miss at the opacity cap is recorded and the image is still exported.

Opacity search uses an empirical multiply response calibrated from the actual raw native composite. This remains an estimate because an 8-bit raster cannot reconstruct an exact foreground on near-black source pixels. The final independent Chromium/pixel diagnostics report the observed result, including any remaining miss, without vetoing export.

The final native SVG embeds the adapted artwork. Dark native ink uses multiply blending and light hero ink uses normal alpha. The unchanged independent validator and isolated Chromium renderer run after composition as diagnostics. Diagnostic failure never deletes or suppresses the PNG, SVG, or report. Successful export is not a claim of aesthetic approval or of passing every check.

## Run

From `Clearvis_pipeline`, using the existing project Python environment:

```powershell
& .venv-local-sdxl/Scripts/python.exe experiments/nonblocking_component_backing/run.py --workers 3
```

Defaults:

- Input: `outputs/automatic_20_cases_20261125_run03`
- Output: `outputs/nonblocking_20_cases_cpu_v1`
- Additional preservation snapshot: `outputs/automatic_20_cases_20261126_run06`

Python external sockets and DNS are disabled; loopback remains available for browser diagnostics. API credentials are removed from worker environments. The local Chromium renderer disables background networking and uses isolated profiles.

## Outputs

Every case directory contains `final_infographic.png`, `final_infographic.svg`, `report.json`, the original layout preview, both painting evaluations, and procedural backing evidence. The batch creates `GALLERY.html`, `CONTACT_SHEET.png`, `batch_summary.json`, and `experiment_audit.json`. Gallery badges show passive measurements and backing coverage. No case is hidden because a diagnostic failed.

`prior_runs_snapshot.json` and the final preservation audit check every original run artifact and frozen dependency for byte identity. Resuming a completed case verifies its manifest instead of silently overwriting it.

A development checkpoint preserves the initial theoretical-classifier result. Its original raw native geometries can be reused read-only after verifying canonical content, embedded painting bytes, SVG/PNG/plan/browser evidence and path relocation. Backing is always recomputed from the original cached painting. The default command detects this local geometry cache; `--geometry-cache` can identify it explicitly. No repaired or backed background is adopted from that checkpoint.

## Tests

```powershell
& .venv-local-sdxl/Scripts/python.exe -m unittest discover -s experiments/nonblocking_component_backing -p 'test*.py' -v
```
