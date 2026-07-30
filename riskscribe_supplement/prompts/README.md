# Prompt Inventory

Run `python prompts/export_prompts.py` to regenerate:

- `prompt_manifest.json`, which identifies every static prompt and dynamic
  prompt builder with its source line;
- `exported/*.txt`, exact copies of literal system prompts used by the runtime.

Dynamic prompts include case-specific facts, immutable registries, layout
geometry, and review findings. Their builders remain in `src/clearvis/` so the
manifest does not duplicate or alter runtime behavior.

Prompt version constants are retained in source and in every run manifest.
