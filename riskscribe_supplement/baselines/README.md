# End-to-End Baselines

These runners provide the two paper baseline interfaces:

- `run_image_gen.py`: one direct image-generation call;
- `run_code_interpreter.py`: one Responses API call with the code-interpreter
  tool.

Both runners:

- run without Docker or the RiskScribe database;
- require only `OPENAI_API_KEY`;
- consume the same JSON `requirement` and frozen `factual_content`;
- exclude pipeline controls from the model prompt;
- save a PNG and provenance manifest.

From the `riskscribe_supplement` directory, run:

```powershell
python baselines/run_image_gen.py data/cases/example_land_cover.json
```

The result is written to:

```text
outputs/baselines/image_gen/infographic.png
outputs/baselines/image_gen/manifest.json
```

The corresponding code-interpreter baseline is:

```powershell
python baselines/run_code_interpreter.py data/cases/example_land_cover.json
```

Baseline inputs must already contain factual content. These scripts do not
retrieve data. Model names and output settings are frozen in
`configs/baselines.json`; API-generated baseline results are not bundled.

See [`../REVIEWER_QUICK_START.md`](../REVIEWER_QUICK_START.md) for setup,
expected outputs, the full Docker-backed run, and troubleshooting.
