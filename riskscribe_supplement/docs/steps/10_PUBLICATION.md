# Stage 10: Stable Result Publication

## Purpose

Expose one predictable result contract to a frontend or downstream caller.

## Input

- Phase 4 draft;
- Phase 5 selected artifact when review is enabled;
- final pipeline status.

## Processing

The publisher selects `phase5/selected` when available, otherwise the valid
Phase 4 artifact. It copies the SVG, PNG, immutable registry, render manifest,
and review summary to `result/` and calculates SHA-256 hashes.

## Output

```text
result/
  infographic.png
  infographic.svg
  immutable_registry.json
  render_manifest.json
  REVIEW_SUMMARY.md
  result_manifest.json
```

## Gate

Nothing is published when no valid Phase 4 render exists.

## Mutability

Publication copies and hashes selected artifacts. It does not edit them.
