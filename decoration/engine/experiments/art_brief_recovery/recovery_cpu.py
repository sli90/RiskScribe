"""Add child import visibility and preserve partial CPU-stage evidence.

The original CPU function remains the implementation. Installation happens
before recovery workers start, so its existing child-environment copy inherits
the one missing package path. Completed stages stay at their existing paths;
incomplete stages execute in a fresh sibling instead of being overwritten.
No model clients or artwork generators are imported here.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import threading

HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]
IMPORT_PREFIX = PIPELINE / 'experiments/adaptive_decoration_v2'


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                    ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.writing')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    os.replace(temporary, path)


def _matching_stage(folder, action, payload):
    request = folder / 'request.json'
    if not request.is_file():
        return False
    value = _read(request)
    return value.get('action') == action and value.get('payload') == payload


def choose_stage(folder, action, payload):
    """Keep valid cached results; allocate a new suffix for incomplete work."""
    folder = Path(folder).resolve()
    result = folder / 'result.json'
    if result.is_file() or not folder.exists() or not any(folder.iterdir()):
        return folder
    # Once a CPU stage has any evidence and no complete result, do not retry
    # into that directory. Its renderer/fitter also requires fresh output.
    number = 1
    while True:
        candidate = folder.with_name(folder.name + f'_recovery_{number:02d}')
        if not candidate.exists() or not any(candidate.iterdir()):
            return candidate
        if (candidate / 'result.json').is_file() and _matching_stage(candidate, action, payload):
            return candidate
        number += 1


def install(runner, control_dir):
    """Return a wrapper around ``runner.cpu``; do not replace it implicitly.

    Call once before starting threads, and assign the returned callable in the
    separate recovery supervisor. This module never edits the original source.
    """
    original = runner.cpu
    if getattr(original, '_art_brief_recovery_cpu', False):
        raise ValueError('The CPU recovery wrapper is already installed.')
    control = Path(control_dir).resolve()
    prefix = IMPORT_PREFIX.resolve()
    planner = prefix / 'target_planner.py'
    if not planner.is_file():
        raise FileNotFoundError('The preserved target planner is missing.')
    old_pythonpath = os.environ.get('PYTHONPATH', '')
    suffix = [part for part in old_pythonpath.split(os.pathsep) if part and
              os.path.normcase(str(Path(part).resolve())) != os.path.normcase(str(prefix))]
    child_pythonpath = os.pathsep.join([str(prefix)] + suffix)
    source = Path(runner.HERE) / 'cpu_actions.py'
    runner_source = Path(runner.HERE) / 'runner.py'
    policy = {
        'schema': 'riskscribe.art_brief_recovery.cpu_environment.v1',
        'child_pythonpath_prefix': str(prefix),
        'inherited_pythonpath_suffix_sha256': hashlib.sha256(os.pathsep.join(suffix).encode()).hexdigest(),
        'target_planner_source': str(planner), 'target_planner_sha256': _sha(planner),
        'original_cpu_entrypoint': str(source.resolve()), 'original_cpu_entrypoint_sha256': _sha(source),
        'original_controller_source': str(runner_source.resolve()), 'original_controller_sha256': _sha(runner_source),
        'original_cpu_function_reused': True, 'original_sources_modified': False,
        'partial_stage_policy': 'preserve incomplete directory and use first fresh sibling _recovery_NN',
        'valid_completed_stage_policy': 'let original CPU request validation reuse result without rewriting',
        'model_calls': 0,
    }
    policy_path = control / 'CPU_RECOVERY_POLICY.json'
    if policy_path.is_file() and _read(policy_path) != policy:
        raise ValueError('The recorded recovery CPU environment/source binding changed.')
    if not policy_path.is_file():
        _write(policy_path, policy)
    # The original function copies os.environ immediately before child launch.
    # Set this once before workers exist; no per-call global patch is needed.
    os.environ['PYTHONPATH'] = child_pythonpath
    registry_lock = threading.RLock()
    stage_locks = {}
    bindings_path = control / 'CPU_RECOVERY_BINDINGS.json'
    bindings = _read(bindings_path) if bindings_path.is_file() else []

    def cpu(action, payload, folder):
        original_folder = Path(folder).resolve()
        with registry_lock:
            stage_lock = stage_locks.setdefault(str(original_folder), threading.RLock())
        with stage_lock:
            selected = choose_stage(original_folder, action, payload)
            binding = {'action': action, 'payload_sha256': _digest(payload),
                       'requested_stage': str(original_folder), 'actual_stage': str(selected),
                       'partial_stage_preserved': selected != original_folder,
                       'child_pythonpath_prefix': str(prefix), 'model_calls': 0}
            with registry_lock:
                if binding not in bindings:
                    bindings.append(binding)
                    _write(bindings_path, bindings)
            return original(action, payload, selected)

    cpu._art_brief_recovery_cpu = True
    cpu.original_cpu = original
    cpu.recovery_policy_path = str(policy_path)
    cpu.recovery_bindings_path = str(bindings_path)
    return cpu
