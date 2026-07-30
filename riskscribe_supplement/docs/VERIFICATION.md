# Release Verification

Verification date: 2026-07-30.

## Package Checks

- 136 Python files parsed successfully.
- 10 release-regression tests passed.
- 428 tests in the working production source suite passed before packaging.
- No `experimental_multiagent`, virtual environment, raw corpus binary, or
  cache directory is included.
- No local machine path or API credential is present.
- The prompt inventory exports 19 literal prompts and indexes 13 dynamic
  builders.

## LayoutBank Checks

- Corpus manifest: 419 identities.
- Usable documents: 410.
- Train/test split: 328/82.
- LTSim NPY and CSV shapes: `410 x 410`.
- Maximum NPY/CSV difference: `0.0`.
- Selected Level-1 configuration: K-Medoids consensus, `K=4`, seed `24`.
- Held-out coverage at the 25th-percentile threshold: `85.3659%`.
- Regenerated Level-2 assignments: 410.
- Level-2 mismatches against the frozen assignments: 0.

## Compact 30-Case Checks

| Check | Result |
| --- | ---: |
| Pipeline-completed cases | 30/30 |
| Immutable registry/hash checks | 30/30 |
| Deterministic layout validity | 30/30 |
| Story completeness | 30/30 |
| Required block and atom coverage | 30/30 |
| Final review approved | 26/30 |
| Correctly withheld | 4/30 |

The four withheld cases comprise three unresolved semantic findings and one
unresolved aesthetic-integration finding. The zero-issue threshold therefore
behaves as configured rather than converting every run into a pass.

SVG and PNG files are intentionally absent from the compact records. Registry
hash fidelity is verified for all cases; artifact-level SVG metadata checking
is available with `evaluation/fidelity_check.py --require-svg` when full
outputs are supplied.
