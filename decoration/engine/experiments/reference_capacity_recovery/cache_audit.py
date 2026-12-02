"""Read-only audit of saved dispatches before resuming a stopped experiment.

This module uses only the standard library. It never imports provider clients,
reads credentials, changes files, or treats an uncertain request as reusable.
The original and supplemental source freezes are checked by the supervisor.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path


def _sha(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def inspect(root):
    """Return cache evidence and immutable file hashes without writing anything.

    Chromium's disposable ``svg_browser_*`` directories are deliberately not
    traversed. All application dispatch ledgers and their persisted payloads
    must be complete and hash-consistent. The controller lock is separate from
    stage dispatch locks and must be handled by the recovery supervisor.
    """
    root = Path(root).resolve()
    result = {
        "schema": "riskscribe.reference_capacity.cache_audit.v1",
        "root": str(root),
        "standard_ledgers": 0,
        "masked_ledgers": 0,
        "completed_requests": 0,
        "terminal_jobs": 0,
        "uncertain_paths": [],
        "hash_failures": [],
        "dispatch_locks": [],
        "scan_errors": [],
        "immutable_files": {},
        "model_calls": 0,
        "verification_writes": 0,
    }
    snapshot = result["immutable_files"]
    checked = set()

    def fail(path, reason):
        result["hash_failures"].append({"path": str(path), "reason": reason})

    def remember(path, expected=None):
        path = Path(path)
        if not path.is_absolute():
            path = root / path
        path = path.resolve()
        identity = str(path)
        try:
            actual = snapshot.get(identity)
            if actual is None:
                actual = _sha(path)
                snapshot[identity] = actual
        except OSError as error:
            fail(path, type(error).__name__)
            return
        if expected is not None and actual != expected:
            key = (identity, str(expected))
            if key not in checked:
                fail(path, "sha256_mismatch")
            checked.add(key)

    def load(path):
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, TypeError) as error:
            fail(path, type(error).__name__)
            return None

    def bound_paths(value):
        """Verify conventional persisted path/hash pairs recursively."""
        if isinstance(value, dict):
            for key, path in value.items():
                if key.endswith("_path") and isinstance(path, str) and path:
                    expected = value.get(key[:-5] + "_sha256")
                    if isinstance(expected, str) and len(expected) == 64:
                        remember(path, expected)
                bound_paths(path)
        elif isinstance(value, list):
            for item in value:
                bound_paths(item)

    def standard(path, row):
        result["standard_ledgers"] += 1
        if not isinstance(row, dict) or row.get("status") != "completed":
            result["uncertain_paths"].append(str(path))
            return
        payloads = 0
        for digest_key, path_key, filename in (
            ("response_sha256", "response_path", "response_text.txt"),
            ("raw_sha256", "raw_path", "raw_background.png"),
        ):
            if row.get(digest_key):
                payloads += 1
                remember(row.get(path_key) or path.parent / filename, row[digest_key])
        if not payloads:
            fail(path, "completed_ledger_missing_payload_hash")
        result["completed_requests"] += 1
        bound_paths(row)

    def masked(path, rows):
        if not isinstance(rows, list) or len(rows) != 1:
            result["uncertain_paths"].append(str(path))
            return
        for row in rows:
            result["masked_ledgers"] += 1
            if not isinstance(row, dict) or row.get("status") != "completed":
                result["uncertain_paths"].append(str(path))
                continue
            for stem in ("raw_artwork", "artwork"):
                if not row.get(stem + "_path") or not row.get(stem + "_sha256"):
                    fail(path, "completed_masked_ledger_missing_" + stem)
                else:
                    remember(row[stem + "_path"], row[stem + "_sha256"])
            bound_paths(row)
            result["completed_requests"] += 1

    if not root.is_dir():
        result["scan_errors"].append({"path": str(root), "reason": "not_a_directory"})
    for directory, dirs, filenames in os.walk(
        root,
        onerror=lambda error: result["scan_errors"].append(
            {"path": str(error.filename), "reason": type(error).__name__}
        ),
        followlinks=False,
    ):
        dirs[:] = sorted(name for name in dirs if not name.startswith("svg_browser_"))
        for name in sorted(filenames):
            path = Path(directory) / name
            if name in {".dispatch.lock", ".masked_image_job.lock"}:
                result["dispatch_locks"].append(str(path))
            metadata = (
                name == "ledger.json"
                or name == "masked_image_calls.json"
                or name == "request.json"
                or name.endswith("_request.json")
                or name in {"prompt.txt", "seam_prompt.txt", "system.txt", "response_text.txt"}
            )
            if metadata:
                remember(path)
            if name == "ledger.json":
                standard(path, load(path))
            elif name == "masked_image_calls.json":
                masked(path, load(path))
            elif name == "request.json" or name.endswith("_request.json"):
                bound_paths(load(path))
            elif name == "job.json":
                job = load(path)
                if isinstance(job, dict) and job.get("terminal"):
                    result["terminal_jobs"] += 1
                    remember(path)
                    for kind, final in job.get("final", {}).items():
                        if final:
                            remember(final, job.get("final_hashes", {}).get(kind))
    result["immutable_files"] = dict(sorted(snapshot.items()))
    result["passed"] = not any(
        result[key] for key in ("uncertain_paths", "hash_failures", "dispatch_locks", "scan_errors")
    )
    return result
