# Stage 02: Retrieval And Chart Eligibility

Paper reference: Phase 2 intake and data-shape routing.

## Purpose

Retrieve the factual rows required by the request and determine which chart
subtypes can encode the available data.

## Input

- raw requirement;
- validated Stage 01 entities;
- Docker/Postgres data catalog;
- optional time scope and eligible chart choice.

## Processing

1. Reduce the request to approved retrieval actions.
2. Route actions to catalog data targets.
3. Retrieve rows from the bundled Docker data or an authoritative source.
4. Apply an explicit time window without rewriting retained rows.
5. Compute the ten-field data-shape signature.
6. Elect a compatible chart category.
7. apply every per-subtype hard rule;
8. rank only eligible chart subtypes.

The rank is a fit preference among eligible subtypes, not model confidence.

## Output

`phase2_intake_retrieval.json`, containing retrieval provenance, exact records,
the ten-field table, elected category, eligible subtype list, and selection.

## Gate

An explicit user chart choice is accepted only when it appears in the eligible
subtype list. Missing source data produces an explicit unavailable/degraded
result.

## Mutability

Retrieved values and chart encodings are immutable downstream.
