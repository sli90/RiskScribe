# Text-Aesthetics Evaluation Results

## Run Status

The frozen 20-case evaluation completed with the filename-matched LayoutBank
document for every case.

| Result | Cases |
| --- | ---: |
| Directly approved | 3 |
| Revised and approved | 9 |
| Revised, with an upstream semantic issue remaining | 2 |
| Revision incomplete after the two-round limit | 6 |
| Execution failures after recovery | 0 |
| Immutable and statistical retention passed | 20 |

## Text-Aesthetic Outcomes

- Claude reported a text-aesthetic issue in 16 of 20 initial drafts.
- The coordinator authorized a bounded text repair in all 16.
- Ten cases cleared the issue in the artifact ultimately selected by policy.
- Thirteen cleared it in the last attempted round.
- Three of those improved attempts were not selected because a separate
  whitespace, layout-efficiency, or compaction gate still failed.
- Six selected artifacts retain an unresolved text-aesthetic issue.
- Four initial drafts required no text-aesthetic repair.

Across review rounds, the authorized text operations were:

| Operation | Authorizations |
| --- | ---: |
| Reading-surface patch | 16 |
| Typography-token patch | 13 |
| Palette-token patch | 2 |

These are operation counts, not case counts. A case can receive more than one
operation or receive the same operation in a second review round.

## Interpretation

The extension is effective but not universally sufficient. It resolved the
selected text presentation in 10 of the 16 cases where Claude initially found
a problem. Successful examples include font-hierarchy changes, replacement of
opaque white boxes with integrated translucent or tinted surfaces, and
coordinated text/surface colors. The immutable-content checks passed in every
case.

The negative cases are also useful. GPT can make an authorized style change
without satisfying Claude after rerendering, and a text improvement can be
discarded when another acceptance gate remains unresolved. The system therefore
does not equate an API call with improvement.

## Recovery Note

The initial run of
`DR-4663-KY-infographic-flooding-by-the-numbers` failed because one Claude
repair instruction exceeded the original 700-character schema limit. The
instruction field was widened to 1200 characters and the prompt now asks for
instructions under 1000 characters; no metric, threshold, or mutability rule
changed. The case was rerun successfully through review, and its original
failure artifacts remain under `_failed_attempts` in the output package.

## Review Files

- [Text-aesthetic comparison gallery](../../outputs/layoutbank20_text_aesthetics_v1/TEXT_AESTHETIC_GALLERY.html)
- [Compact results](../../outputs/layoutbank20_text_aesthetics_v1/TEXT_AESTHETIC_RESULTS.md)
- [Machine-readable results](../../outputs/layoutbank20_text_aesthetics_v1/TEXT_AESTHETIC_RESULTS.json)
- [Human-original comparison gallery](../../outputs/layoutbank20_text_aesthetics_v1/GALLERY.html)
