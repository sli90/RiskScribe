# Stage 03: Fact Lock And Story Specification

Paper reference: Phase 3 Step 2.

## Purpose

Turn the selected factual data into an immutable evidence packet and a
fact-cited narrative plan.

## Input

- `step1_entities.json`;
- `phase2_intake_retrieval.json`;
- selected eligible chart subtype;
- narrative model configuration.

## Processing

The stage builds and hashes the FactPacket, selects a hero fact, proposes
narrative wording, validates every narrative claim against FactPacket IDs,
creates fixed story roles, audits evidence completeness, and compiles the
target profile used for layout matching.

The narrative LLM receives narratable facts, not unrestricted raw rows. It
cannot introduce uncited values, thresholds, trends, or severity.

## Output

- `step2_story_spec.json`
- optional `step2_content_atoms.json` for atom-compatible experiments

## Gate

Missing required evidence produces `degraded_needs_review`. Strict production
mode does not silently substitute an unverified narrative.

## Mutability

FactPacket values and hashes are immutable. Verified wording is frozen before
Phase 4.
