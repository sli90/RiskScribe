# End-to-End Baselines

These runners provide the two paper baseline interfaces:

- `run_image_gen.py`: one direct image-generation call;
- `run_code_interpreter.py`: one Responses API call with the code-interpreter
  tool.

Both consume the same JSON requirement/factual-content entry and save a PNG
plus a provenance manifest. Baseline results are not bundled because they are
API-generated evaluation outputs. Model names and output settings are frozen in
`configs/baselines.json`.
