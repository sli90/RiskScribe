# Stage 01: Requirement Entity Validation

Paper reference: Phase 3 Step 1.

## Purpose

Convert the raw requirement into validated request entities.

## Input

- normalized natural-language requirement;
- optional deterministic gazetteer access;
- optional Step 1 model identifier.

## Processing

Extract and validate:

- topic;
- location;
- request type;
- county GEOID and centroid when available.

LLM-proposed fields are accepted only after vocabulary and location checks.

## Output

`step1_entities.json`

## Gate

Missing or invalid topic, location, or request type produces a degraded record.
Downstream stages preserve that status rather than inventing a replacement.

## Mutability

This stage validates user intent. It does not create infographic wording.
