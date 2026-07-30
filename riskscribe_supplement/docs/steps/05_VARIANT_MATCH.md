# Stage 05: Variant Matching

Paper reference: Phase 3 Step 4.

## Purpose

Rank Level 2 variants inside the framework selected in Stage 04.

## Input

- selected framework and target composition profile;
- variants that belong to that framework.

## Processing

The stage compares `visual_to_text`, `count_chart`, and `has_visual_block`.

```text
D4(Tcomp, Pv) = (1 / 3) * sum over f of d_f(Tcomp, Pv)
v_selected = arg min over v in selected framework of D4(Tcomp, Pv)
```

## Output

`step4_variant_match.json`, including ranked variants and the default rank-1
selection.

## Gate

Only variants inside the selected framework are candidates.

## Mutability

The calculation is deterministic. Selecting another compatible variant
invalidates Stages 06 and 07.
