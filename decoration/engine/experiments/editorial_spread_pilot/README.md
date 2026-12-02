# Expanded Editorial Spread pilot

This isolated experiment uses exactly `case_01`, `case_12`, and `case_16` from the verified run03 packets. Original width stays fixed and height increases by 32%. A measured, structure-based layout reserves 28–34% of the final page for a continuous scenic stage while translating complete native components. Chart geometry and glyphs are never scaled or regenerated.

A broad multiline heading receives a top scenic stage with the title on quiet warm sky. Compact headings and wide column spreads retain their data above a bottom scenic panorama. Unused native vertical gaps are compacted by a CPU constraint solver. No case ID controls placement.

The existing grounded record theme supplies the palette and subject matter. No additional LLM brief or VLM review is called. The full-spread prompt requests continuous archival watercolor paper, rich panoramic scenery, organic transitions, low-contrast perimeter echoes, and calm native reading footprints. It forbids white dashboard cards, hard dividers, fake text, numbers, graphs, and axes.

Each case has one GPT Image 2 artwork call using the expanded blueprint as a structural reference. The unchanged installed imagegen CLI is invoked directly. A child-only SDK configuration sets its constructor's transport retry default to zero without modifying the CLI or SDK source files; this prevents hidden retries from exceeding the three-call pilot budget. Failed or uncertain jobs are never automatically submitted again. The raw model image is retained.

The local compositor removes certified decorative card surfaces, harmonizes native ink/rules, and embeds the generated artwork underneath the original vector content. Only a component that fails actual contrast may receive a local paper wash. Original-source preservation is audited directly. An explicitly labeled expanded/style-normalized reference enables the unchanged fixed-canvas pixel validator; its hash is recorded separately from the original source hash. Chromium, contrast, and artwork measurements are passive diagnostics and cannot withhold an export.

The material pass lifts calm low-variance paper toward the original warm theme endpoint near relative luminance 0.90. Its mask is inferred smoothly from the whole image, never drawn as reading-area rectangles; dark scenic pigment and fine paper grain are retained. The local safeguard searches estimated opacity from 0.40 through 0.86 using actual initial native-print samples, then blends a whole-component organic contour with a 10px outward feather. Passing regions are protected, and overlapping washes use a max/union alpha rather than stacking opaque seams. Final actual-pixel contrast remains authoritative and passive.

## Run

From `Clearvis_pipeline`, prepare and inspect all concrete inputs without API calls:

```powershell
& .venv-local-sdxl/Scripts/python.exe experiments/editorial_spread_pilot/run.py --prepare-only
```

Run the three authorized image jobs and compose every case:

```powershell
& .venv-local-sdxl/Scripts/python.exe experiments/editorial_spread_pilot/run.py --allow-image-calls
```

Recompose completed artwork without another image call:

```powershell
& .venv-local-sdxl/Scripts/python.exe experiments/editorial_spread_pilot/run.py --compose-only
```

CPU compositions are completed in staging before publication. Previous native exports are versioned in each case's `composition_history`; generated raw artwork, blueprints and prompts remain unchanged. A completed unchanged result resumes without a new image or render call. A per-case exclusive generation lock prevents concurrent first invocations from dispatching duplicate jobs.

Each case exports `layout_blueprint.png`, `layout_plan.json`, `art_direction.json`, `image_prompt.txt`, `final_infographic.png`, `final_infographic.svg`, and `report.json`. `PILOT_GALLERY.html` and `PILOT_COMPARISON.png` show original layouts alongside expanded spreads. Only case_16 has the requested third column containing its byte-verified approved run06 result.

The prior runs and their frozen dependencies are checked for byte identity. The pilot never writes into run03, run06, or the earlier CPU experiment. All artwork and prompt files remain inside the new pilot output directory.

The pilot is a visual comparison, not a blanket aesthetic approval. The image model can still intrude on a planned reading footprint; reports distinguish the calm-paper target from scene-overlap areas and record local safeguard use. No VLM veto or extra image attempt is used to conceal those outcomes.
