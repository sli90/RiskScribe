# Reviewed development manifests

The twenty `case_XX.json` files are exact byte copies of the reviewed v7 Step 1 manifests from the RiskScribe arXiv method. They are authored development cases, not a held-out evaluation or arbitrary natural-language intake results.

Each file's original byte hash, expected reference/template, and pinned-runtime SVG/layout hashes are recorded in `riskscribe_supplement/src/clearvis/arxiv/resources/benchmark_validation.json`. All source tables needed for deterministic rendering are already embedded in the manifests. Source URLs and download receipts remain provenance metadata; replay does not fetch them or access the original research directory.

From the repository root, run:

```bash
python backend/verify_arxiv_benchmark.py --output-dir outputs/benchmark --repeat 2
```

Use the pinned runtime dependencies and a fresh output directory. The command checks all input hashes, renders every case twice, compares winners and SVG/layout hashes with the recorded results, checks repeated-run equality, and verifies complete reference-only search. It writes detailed artifacts under `run_1/`, `run_2/`, and `benchmark_report.json`; a compact report is printed to stdout. A mismatch exits with status 1.
