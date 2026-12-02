# Model comparison for the documented decoration methodology

This experiment follows Section 6 and Appendix C of the unchanged
`RiskScribe_Methodology_revised.docx`. It uses the preserved Route A/B
implementation and the same current twenty canonical input packets for both
provider arms. Earlier experiments and their outputs remain separate.

The known-good case 19 is the reference check. Its original painting, SVG,
45-second fitting policy, 0.15 font-floor relaxation and historical pigment
synchronizer reproduce the preferred final image with zero differing pixels.
This is a CPU replay of cached artwork, not a new image-generation success.

## Recorded comparison setup

The document starts Route A with prepared artwork. To compare providers fairly,
this experiment prepares each provider's own artwork rather than giving Claude
an existing OpenAI painting or approval. This preparation budget is explicitly
part of the comparison configuration; it is not attributed retroactively to
the methodology text.

Each provider prepares one grounded topic/palette brief for each input. This
provides the prior grounded theme used by the documented expanded-route batch
director. An initially Route A case receives at most two full-page preparation
candidates, using the original informative SVG blueprint and original relative
reading-capacity prompt compiler. A second candidate is conditional on the
first not fitting. The original image-size rule targets approximately 1.327
million pixels; case 19 requests 1344 by 1008. Initially Route B cases do not
generate unused Route A paintings.

OpenAI uses GPT-5.4 for direction and GPT Image 2 high-quality raster artwork.
Claude uses Claude Sonnet 5.5 for direction and bounded static SVG artwork,
which local Chromium rasterizes. These are two complete provider workflows,
not equivalent standalone raster image-generation APIs. No model is substituted.
No aesthetic model review controls execution.

## Documented decoration order

1. Deterministic routing measures structural occupancy, the largest empty
   rectangular window and chart count. Route assignments are calculated before
   artwork generation, without case-specific overrides.
2. Route A searches prepared artwork for quiet reading surfaces and jointly fits
   native components. Exact words may rewrap and components may scale within the
   documented bounds. The historical policy and pigment settings are shared.
3. A native pass exports its validated composition. One or two unresolved blocks
   may receive one local seam edit. If the joint rescue plan needs three or more
   blocks, the controller escalates to Route B before the seam is dispatched.
   After a seam attempt, recovery is local CPU composition only; no new full-page
   generation and no second seam are permitted.
4. Route B plans the larger canvas before painting and translates intact native
   groups at scale one. Height grows by 32 percent, or side-stage width by 30
   percent. The native-ink halo is 28 pixels with a further 36-pixel scenic
   transition. One shared scene/palette request per provider serves its actual
   expanded cohort. Each expanded case receives one full-spread artwork request.
5. Native SVG composition preserves words, glyphs, records and permitted geometry,
   synchronizes pigments, and applies the documented local contrast safeguards.
   Canonical, Chromium geometry and independent pixel contrast checks remain
   passive diagnostics. The targets are 4.5:1 for text and 3:1 for quantitative
   marks on at least 99 percent of eligible pixels. Diagnostic warnings do not
   withhold exports or trigger additional model requests.

An unavailable artwork response yields a labelled native-paper fallback. A failed
seam retains available original artwork for local composition. Neither is called
a successful generated illustration. Failed or uncertain calls are never silently
dispatched again. Source and configuration files are frozen before model calls.

## Comparing results

The gallery shows the original layout beside each provider's output, with common
initial-route filters and per-provider final routes. Report the number of artwork
responses, fallbacks, native exports, route escalations and separate canonical,
geometry and contrast pass rates. These diagnostics measure technical properties;
they do not establish a human aesthetic ranking or complete accessibility
conformance. Record the preparation calls separately from decoration calls and
show shared direction calls as physical calls, not forty independent requests.

Preparation with zero API calls:

```powershell
& .\Clearvis_pipeline\.venv-local-sdxl\Scripts\python.exe .\Clearvis_pipeline\experiments\methodology_model_comparison\runner.py
```

Execution requires passing offline tests, exact historical replay evidence, frozen
sources, and `--allow-api-calls`. The default isolated output is
`outputs/frozen_multimodel_methodology_20261129_v1`.
