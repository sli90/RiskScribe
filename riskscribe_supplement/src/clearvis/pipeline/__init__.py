"""Modular orchestration for the production ClearVis pipeline."""


def run_modular_pipeline(*args, **kwargs):
    """Load the production orchestrator only when a run is requested."""

    from .orchestrator import run_modular_pipeline as implementation

    return implementation(*args, **kwargs)


__all__ = ["run_modular_pipeline"]
