# Filename-Matched LayoutBank 82 Evaluation

This directory contains the exact 82 OCR-derived JSON requirements used by the
filename-matched evaluation. Each JSON `source_file` maps to one held-out human
infographic through the bundled LayoutBank catalog.

The 82 human-original binary assets are not committed here. Their required
subset is 97,181,246 bytes, and redistribution must follow the source dataset's
terms. Store the full LayoutBank separately and set `CLEARVIS_LAYOUTBANK_ROOT`
to its root.

Validate the bundled requirements only:

```powershell
python .\scripts\evaluation\check_layoutbank82_assets.py `
  --requirements-only
```

Validate the requirements, catalog, and all 82 originals:

```powershell
python .\scripts\evaluation\check_layoutbank82_assets.py `
  --layoutbank-root "<path>\LayoutBank"
```

The validator compares counts, byte totals, catalog SHA-256, and deterministic
tree SHA-256 values against `asset_manifest.json`.
