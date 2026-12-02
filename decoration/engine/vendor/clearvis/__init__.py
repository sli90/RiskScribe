"""Lazy public entry points for the ClearVis research pipeline."""


__version__ = "1.0.0"


def build_step_one(*args, **kwargs):
    from .step1_pipeline import build_step_one as implementation

    return implementation(*args, **kwargs)


def build_phase3_step1(*args, **kwargs):
    from .phase3_step1_entities import build_phase3_step1 as implementation

    return implementation(*args, **kwargs)


def build_phase3_step2(*args, **kwargs):
    from .phase3_step2_story_spec import build_phase3_step2 as implementation

    return implementation(*args, **kwargs)


def build_phase3_step3(*args, **kwargs):
    from .phase3_step3_framework_match import (
        build_phase3_step3 as implementation,
    )

    return implementation(*args, **kwargs)


def build_phase3_step4(*args, **kwargs):
    from .phase3_step4_variant_match import (
        build_phase3_step4 as implementation,
    )

    return implementation(*args, **kwargs)


def build_phase3_step45(*args, **kwargs):
    from .phase3_step45_visual_role_tagger import (
        build_phase3_step45 as implementation,
    )

    return implementation(*args, **kwargs)


def build_phase3_step5(*args, **kwargs):
    from .phase3_step5_scaffold_binding import (
        build_phase3_step5 as implementation,
    )

    return implementation(*args, **kwargs)


def build_fact_packet(*args, **kwargs):
    from .phase3_fact_packet import build_fact_packet as implementation

    return implementation(*args, **kwargs)


def render_phase4(*args, **kwargs):
    from .phase4_renderer import render_phase4 as implementation

    return implementation(*args, **kwargs)


def render_phase4_from_files(*args, **kwargs):
    from .phase4_renderer import render_phase4_from_files as implementation

    return implementation(*args, **kwargs)


def select_compatible_layout(*args, **kwargs):
    from .phase4_layout_preflight import select_compatible_layout as implementation

    return implementation(*args, **kwargs)


def run_phase5_revision(*args, **kwargs):
    from .phase5_multi_agent_revision import run_phase5_revision as implementation

    return implementation(*args, **kwargs)


def run_final_pipeline(*args, **kwargs):
    from .final_runner import run_final_pipeline as implementation

    return implementation(*args, **kwargs)

__all__ = [
    "build_step_one",
    "build_phase3_step1",
    "build_phase3_step2",
    "build_phase3_step3",
    "build_phase3_step4",
    "build_phase3_step45",
    "build_phase3_step5",
    "build_fact_packet",
    "select_compatible_layout",
    "render_phase4",
    "render_phase4_from_files",
    "run_phase5_revision",
    "run_final_pipeline",
]
