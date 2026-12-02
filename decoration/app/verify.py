"""Check release integrity without loading credentials or contacting providers."""
from pathlib import Path, PurePosixPath

from . import intake
from .doctor import check


def verify(root):
    root = Path(root).resolve()
    inventory = intake.read(root / 'provenance/engine_copy_manifest.json')
    changed = []
    for row in inventory['files']:
        relative = PurePosixPath(row['packaged'])
        target = root.joinpath(*relative.parts)
        if relative.is_absolute() or '..' in relative.parts or target.resolve() != target:
            changed.append(row['packaged'])
        elif not target.is_file() or intake.sha(target) != row['packaged_sha256']:
            changed.append(row['packaged'])
    source_parity = dict(passed=bool(inventory['files']) and not changed,
                         file_count=len(inventory['files']), missing_or_changed=changed)
    doctor = check(root)
    return dict(passed=doctor['passed'] and source_parity['passed'], model_calls=0, credentials_read=False,
                source_parity=source_parity, doctor=doctor)
