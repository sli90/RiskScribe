# Stage 00: Job Input And Preflight

## Purpose

Create an auditable run boundary before data retrieval or model calls.

## Input

One JSON object containing:

- `request_id`: stable run identifier;
- `requirement`: natural-language user request;
- optional production controls in `options`;
- optional explicit model identifiers in `models`.

## Processing

The job runner rejects unknown fields, expands defaults, writes the normalized
input, hashes it, and verifies dependencies, API-key presence, Docker seed
checksum, database tables, and expected row counts.

## Output

- `job_input.json`
- `runtime_preflight.json`
- `job_manifest.json`

## Gate

Production execution stops when preflight is not ready. `--skip-preflight` is
reserved for unit tests and controlled diagnostics.

## Mutability

No user content is rewritten. Secret values are never written to artifacts.
