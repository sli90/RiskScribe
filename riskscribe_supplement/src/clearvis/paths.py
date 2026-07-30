"""Stable repository paths used by the ClearVis pipeline."""

from pathlib import Path


PACKAGE_DIR = Path(__file__).resolve().parent
# The release uses a standard src/ layout: <root>/src/clearvis.
REPOSITORY_ROOT = PACKAGE_DIR.parents[1]
RESOURCES_DIR = PACKAGE_DIR / "resources"

DATA_CATALOG_PATH = RESOURCES_DIR / "data_catalog.json"
LAYOUTBANK_DATA_DIR = RESOURCES_DIR / "layoutbank"
EXAMPLES_DIR = REPOSITORY_ROOT / "examples"
OUTPUTS_DIR = REPOSITORY_ROOT / "outputs"


def portable_path(path: str | Path) -> str:
    """Return a repository-relative path without leaking a local workspace."""

    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(REPOSITORY_ROOT.resolve()).as_posix()
    except ValueError:
        return resolved.name
