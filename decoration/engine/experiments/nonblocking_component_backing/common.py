"""Local-only experiment bookkeeping; frozen sources are always read-only."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import socket

HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.writing')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')
    os.replace(temporary, path)


def freeze_inputs(root, runs):
    """Capture complete existing run trees and all their frozen dependencies."""
    root = Path(root).resolve()
    target = root / 'prior_runs_snapshot.json'
    if target.exists():
        return read(target)
    snapshots = []
    for raw in runs:
        source = Path(raw).resolve()
        if root.is_relative_to(source):
            raise ValueError('Experiment output must not be inside a prior run.')
        files = {p.relative_to(source).as_posix(): sha(p) for p in sorted(source.rglob('*')) if p.is_file()}
        frozen = {}
        # run06's own sources are frozen at the paths listed by its runtime.
        for name in ('runtime_freeze.json', 'orchestration_freeze.json', 'adaptive_runtime_freeze.json'):
            if (source / name).is_file():
                frozen.update(read(source / name).get('files', {}))
        changed = [name for name, value in frozen.items() if not Path(name).is_file() or sha(name) != value]
        if changed:
            raise ValueError('A prior frozen dependency already differs: ' + ', '.join(changed))
        snapshots.append(dict(path=str(source), files=files, frozen_dependencies=frozen))
    receipt = dict(schema='riskscribe.nonblocking_frozen_inputs.v1', captured_at=now(), runs=snapshots)
    write(target, receipt)
    return receipt


def verify_inputs(snapshot):
    results = []
    for source in snapshot['runs']:
        root = Path(source['path'])
        current = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
        expected = source['files']
        modified = [name for name, value in expected.items() if not (root / name).is_file() or sha(root / name) != value]
        dependencies = [name for name, value in source['frozen_dependencies'].items() if not Path(name).is_file() or sha(name) != value]
        additions = sorted(current.symmetric_difference(expected))
        results.append(dict(path=str(root), artifact_count=len(expected), modified_artifacts=modified,
                            added_or_removed_artifacts=additions, modified_frozen_dependencies=dependencies,
                            passed=not (modified or additions or dependencies)))
    return dict(passed=all(row['passed'] for row in results), runs=results)


def select_attempt(evaluations):
    """Readability is primary; OCR and actual clutter union area break ties."""
    if not evaluations:
        raise ValueError('Two cached paintings must be evaluated.')
    rows = []
    for evaluation in evaluations:
        failing = evaluation.get('failing_component_count')
        if failing is None:
            failing = sum(bool(row.get('needs_backing')) for row in evaluation['components'])
        ocr = evaluation.get('ocr', {})
        clean = ocr.get('status') == 'passed' and not ocr.get('detections', [])
        score = (int(failing), int(not clean), int(evaluation.get('clutter_area_pixels', 0)), int(evaluation['attempt']))
        rows.append(dict(attempt=int(evaluation['attempt']), failing_component_count=int(failing),
                         ocr_clean=clean, clutter_area_pixels=score[2], score=list(score),
                         artwork_sha256=evaluation.get('artwork_sha256')))
    ordered = sorted(rows, key=lambda row: row['score'])
    selected = next(row for row in evaluations if int(row['attempt']) == ordered[0]['attempt'])
    return selected, dict(schema='riskscribe.nonblocking_attempt_selection.v1',
        order=['failing_native_component_count', 'ocr_clean', 'clutter_pixel_union_area', 'attempt'],
        selected_attempt=ordered[0]['attempt'], evaluations=rows,
        ocr_is_tiebreaker_only=True, source_artwork_modified=False, api_calls=0)


@contextmanager
def offline_only():
    """Permit only loopback browser diagnostics, never an external API socket."""
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_resolve = socket.getaddrinfo
    denied = []

    def allowed(host):
        if host in {'localhost', 'localhost.localdomain', None}:
            return True
        try:
            return ipaddress.ip_address(str(host).strip('[]')).is_loopback
        except ValueError:
            return False

    def check(address):
        if isinstance(address, tuple) and not allowed(address[0]):
            denied.append(str(address[0]))
            raise RuntimeError('External network access is disabled in this CPU-only experiment.')

    def connect(instance, address):
        check(address)
        return original_connect(instance, address)

    def connect_ex(instance, address):
        check(address)
        return original_connect_ex(instance, address)

    def resolve(host, *args, **kwargs):
        if not allowed(host):
            denied.append(str(host))
            raise RuntimeError('External DNS is disabled in this CPU-only experiment.')
        return original_resolve(host, *args, **kwargs)

    secrets = {key: os.environ.pop(key) for key in ('OPENAI_API_KEY', 'OPENAI_ADMIN_KEY', 'HF_TOKEN') if key in os.environ}
    socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = connect, connect_ex, resolve
    receipt = dict(external_network_disabled=True, allowed_network_scope='loopback Chromium diagnostics only',
                   denied_external_attempts=denied, image_generations=0, masked_edits=0, vlm_reviews=0, api_calls=0)
    try:
        yield receipt
    finally:
        socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = original_connect, original_connect_ex, original_resolve
        os.environ.update(secrets)
