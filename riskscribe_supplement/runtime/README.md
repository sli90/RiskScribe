# Runtime

Public entry points:

- `run_pipeline.py`: requirement or UI input JSON to final reviewed result.
- `intent_parse.py`: requirement parsing, retrieval triggers, ten-field shape,
  category, and eligible subtype options.
- `story_spec.py`: retrieval, immutable fact packet, and narrative/story spec.
- `selection.py`: deterministic framework and variant selection.
- `render/compile_svg.py`: fact-locked Phase 4 SVG/PNG compilation.
- `render/review.py`: Phase 5 deterministic, Gemini, Claude, and bounded
  OpenAI revision workflow.
- `render/validate_output.py`: local immutable and render-gate validation.

The implementation is under `src/clearvis`. The public wrappers keep paper
commands stable while allowing internal modules to remain separated by stage.
