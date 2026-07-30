# Stage 04: Framework Matching

Paper reference: Phase 3 Step 3.

## Purpose

Rank Level 1 LayoutBank frameworks by structural fit.

## Input

- target profile from `step2_story_spec.json`;
- Level 1 LayoutBank framework profiles.

## Processing

The stage compares three continuous features (`visual_to_text`, `count_chart`,
and `count_text`) and three presence features (`has_map`, `has_kpi`, and
`has_footer`).

```text
D3(T, Pc) = (1 / 6) * sum over f of d_f(T, Pc)
c_selected = arg min over c of D3(T, Pc)
```

## Output

`step3_framework_match.json`, including all ranked compatible frameworks and
the default rank-1 selection.

## Gate

Lower distance means closer structural fit. Distance is not LLM confidence.

## Mutability

The calculation is deterministic. A future UI may select another framework
only from the ranked compatible list.
