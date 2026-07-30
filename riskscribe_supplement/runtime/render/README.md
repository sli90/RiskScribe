# Rendering Implementation Map

The renderer is intentionally split rather than implemented as one script:

- Registry and SHA-256 ownership: `src/clearvis/phase4_contract.py`
- Layout and bounded geometry: `phase4_layout.py`,
  `phase4_layout_compatibility.py`, and `phase4_layout_preflight.py`
- Decoration calls and validation: `phase4_decoration_llm.py`
- Mutable background/design plate: `phase4_design_plate.py`
- Optional generated media and maps: `phase4_image_generation.py` and
  `phase4_google_maps.py`
- Chart compiler: `phase4_charts.py`
- SVG/PNG compiler and embedded hashes: `phase4_renderer.py`
- OCR and design-plate text gate: `phase4_design_plate.py`
- Multi-agent review gates: `phase5_background_media_review.py`

Only presentation-owned fields may be changed after the immutable registry is
created. The selected registry must hash-identically to the Phase 4 registry.
