# Stage 08: Bounded Creative Rendering

Paper reference: Phase 4.

## Purpose

Create an aesthetic draft while preserving every locked fact and chart value.

## Input

- `step2_story_spec.json`;
- `step45_visual_roles.json`;
- `step5_scaffold_binding.json`;
- decoration and image model identifiers;
- optional Google Static Maps credential.

## Processing

OpenAI proposes a background-only design plate and mutable style plan.
Deterministic code renders text, KPI values, chart or map marks, labels,
sources, and optional focal media. The compiler enforces native layout size,
fit, overlap, media ownership, and immutable hashes.

The source layout remains the composition guide. Bounded adjustments may
resize regions or compact excess canvas while preserving semantic order.

## Output

- `phase4/infographic.svg`
- `phase4/infographic.png`
- `phase4/immutable_registry.json`
- `phase4/render_manifest.json`
- mutable design and image contracts

## Gate

The render fails closed when immutable content changes, required content does
not fit, or layer ownership is invalid.

## Mutability

Only presentation is mutable. Retrieved data, verified text, chart encoding,
sources, and layout identity remain locked.
