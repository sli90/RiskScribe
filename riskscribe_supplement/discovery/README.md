# Offline Framework Discovery

The scripts in this directory reproduce the LayoutBank hierarchy described in
the paper.

- `consensus_clustering.py`: three member methods, co-association consensus,
  finalization, and the K sweep.
- `stability.py`: 100 repeated 80% subsamples, ARI, and per-framework Jaccard.
- `coverage.py`: nearest-medoid held-out assignment and threshold coverage.
- `level2_variants.py`: within-framework composition clustering for
  `k in {2, 3}`, selected by silhouette.
- `build_layoutbank_catalog.py`: joins the selected framework medoids and
  composition variants into the final 410-document catalog.

All seeds, candidate values, thresholds, and feature counts are frozen in
`configs/layoutbank.json`. Generated artifacts go under `outputs/discovery/`;
paper artifacts are included under `data/layoutbank/`.
