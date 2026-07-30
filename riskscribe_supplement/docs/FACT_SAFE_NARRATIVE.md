# Fact-Safe Narrative And Relevant Infographic Design

## Why The Narrative Layer Is Needed

A value such as `river stage = 3.35 ft` is factual, but it is not automatically
meaningful to a public audience. Its meaning depends on a timestamp, gauge,
official comparison threshold, trend, or flood category. ClearVis may use an
LLM to improve the wording and reading order, but it may not let the LLM invent
that missing context.

## Pipeline

1. Phase 2 converts the request into action words, a retrieval plan, the
   10-field data-shape signature, and chart/KPI/map routing.
2. Current gauge requests first resolve the county through U.S. Census
   TIGERweb and retrieve a timestamped observation from NOAA/NWS NWPS. The
   local annual gauge table is only a clearly labeled historical fallback.
3. Step 2 converts validated entities and retrieved records into an immutable
   `FactPacket`. Each narratable fact has an ID, display value, provenance,
   allowed claim tags, and freshness status.
4. OpenAI receives only the narratable FactPacket, never the raw rows, and
   returns a bounded `NarrativePlan`: one headline, one KPI label, and at most
   two context blocks. Every block must cite FactPacket IDs.
5. Deterministic verification rejects changed or uncited numbers, unknown fact
   IDs, unsupported threshold/trend claims, stale current-language, procedural
   KPI wording, and context that only repeats the request. If the packet has no
   independent context evidence, `context_blocks` must be empty.
6. Approved Class C guidance is selected separately. Active protective advice
   is used only when an official current hazard category supports it; otherwise
   the action role explains how to interpret and monitor the reading.
7. Phase 3 deterministically ranks a LayoutBank framework and variant, assigns
   roles, and binds immutable content to a real template.
8. Phase 4 lets OpenAI choose mutable visual treatment and optional artwork.
   Deterministic code performs layout fitting, renders facts and charts, and
   rejects overlap, truncation, incompatible layouts, or changed inputs.

## KPI Text And Number Boundary

The LLM does not author the displayed KPI number. It writes only a short
fact-cited label such as `Infrastructure assets mapped`. The renderer inserts
the numeric value directly from `hero.value` and records it in the SVG as
immutable data. Generic storage units such as `records` remain in the audit but
are omitted from the public-facing number; measurement units such as `ft`,
`in`, or `%` remain visible.

Narrative copy is mutable only while Step 2 is generating and validating it.
Once accepted, its hash is frozen for Steps 3-5 and Phase 4. The decoration LLM
has no text fields and cannot alter either the verified wording or locked facts.

After deterministic rendering, the active Phase 5 system uses independent
semantic and visual reviewers. Their authority is limited to reporting issues
and authorizing bounded presentation repairs; neither reviewer may rewrite the
FactPacket or immutable registry.

## Current Gauge Decision Rules

| Retrieved evidence | Allowed presentation |
| --- | --- |
| Fresh timestamped observation | "Current" value with the exact observation time |
| Official thresholds | Deterministic threshold scale and fact-cited relation |
| Official active flood category | Protective river guidance may be selected |
| No official threshold/category | Omit threshold content entirely; do not infer severity |
| Annual local fallback | Label it historical; do not call it current |
| Gauge coordinates only | Use them to select the gauge; do not add a map unless a spatial story remains |

## What Changes Across Other Data

The design is not fixed to the gauge example. Different data shapes can produce
charts, maps, threshold scales, or KPI-only stories. Framework/variant matching
and candidate preflight choose among LayoutBank structures; the LLM composition
contract changes headline scale, KPI/context/action treatment, chart framing,
and visual rhythm inside the selected structure. A large unused LayoutBank
image slot may receive generated artwork, but only as a dedicated, text-free,
non-factual panel.

## Verification Evidence

Compact records for the 30 chart-diverse cases are under
`data/run_records/chart30/`. Each case retains the FactPacket/story handoff,
scaffold binding, immutable registry, render checks, and Phase 5 decision.
Cases without an official threshold contain no visible threshold statement or
threshold visual.
