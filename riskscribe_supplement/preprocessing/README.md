# Preprocessing

This directory implements the offline layout-corpus preparation stages.

1. `run_detection.py` runs MinerU and produces typed layout detections.
2. `internal/combine_mineru_layout_json.py` combines per-document detections.
3. `internal/compute_mineru_layout_features.py` produces the document/block
   tables used by the feature builder.
4. `extract_features.py` rebuilds the full 279-feature and reduced 36-feature
   matrices, including the 23 layout and 13 composition subsets.
5. `build_ltsim_matrix.py` builds layout-only and type-aware LTSim matrices.

The original infographic assets are intentionally not redistributed. Place
authorized source files under `data/raw/` before rerunning detection. The frozen
feature tables and LTSim matrices used by the paper are included under `data/`.

MinerU has a separate requirements file because its platform and accelerator
dependencies are substantially larger than the runtime pipeline.
