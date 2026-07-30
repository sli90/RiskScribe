# Script Index

Only stable production, discovery, baseline, and evaluation entry points are
listed here. Internal helpers under `src/` are imported by these commands.

| Area | Entry point | Primary input | Primary output | External API |
| --- | --- | --- | --- | --- |
| Preprocess | `preprocessing/run_detection.py` | authorized images/PDFs | MinerU typed blocks | no |
| Preprocess | `preprocessing/extract_features.py` | combined MinerU JSON | document/block feature tables | no |
| Preprocess | `preprocessing/build_ltsim_matrix.py` | feature tables | LTSim matrices | no |
| Discovery | `discovery/consensus_clustering.py` | type-aware LTSim | K sweep, assignments, medoids | no |
| Discovery | `discovery/stability.py` | LTSim, split, assignments | ARI/Jaccard report | no |
| Discovery | `discovery/coverage.py` | LTSim, split, medoids | held-out coverage | no |
| Discovery | `discovery/level2_variants.py` | features, Level-1 catalog | variant assignments/profiles | no |
| Discovery | `discovery/build_layoutbank_catalog.py` | medoids, variants, manifest | final LayoutBank catalog | no |
| Runtime | `runtime/run_pipeline.py` | requirement JSON or text | final reviewed infographic | yes |
| Runtime | `runtime/intent_parse.py` | requirement | intent, shape, eligible charts | optional |
| Runtime | `runtime/story_spec.py` | requirement and retrieval | fact packet and story spec | yes |
| Runtime | `runtime/selection.py` | story spec | framework and variant | no |
| Render | `runtime/render/compile_svg.py` | Step-5 binding | SVG/PNG and immutable registry | yes |
| Review | `runtime/render/review.py` | Phase-4 render | review, bounded repair, selection | yes |
| Validation | `runtime/render/validate_output.py` | one run directory | deterministic pass/fail | no |
| Baseline | `baselines/run_image_gen.py` | requirement/facts JSON | direct image-model PNG | OpenAI |
| Baseline | `baselines/run_code_interpreter.py` | requirement/facts JSON | code-generated PNG | OpenAI |
| Evaluation | `evaluation/run_chart30.py` | 30 frozen chart cases | reviewed batch | yes |
| Evaluation | `evaluation/run_layoutbank82.py` | 82 filename-matched cases | reviewed batch | yes |
| Evaluation | `evaluation/fidelity_check.py` | run records | fidelity table | no |
| Evaluation | `evaluation/layout_validity.py` | render manifests | layout validity table | no |
| Evaluation | `evaluation/story_completeness.py` | story specs | completeness table | no |
| Evaluation | `evaluation/element_coverage.py` | scaffold bindings | coverage table | no |
| Evaluation | `evaluation/referenced_judge.py` | blinded judgments CSV | normalized wins/ties/losses | no |
| Evaluation | `evaluation/sign_test.py` | win/loss counts | exact p-value | no |
| Evaluation | `evaluation/make_tables.py` | compact run records | Tables 1-2 | no |
| Prompts | `prompts/export_prompts.py` | production source | prompt files and manifest | no |
