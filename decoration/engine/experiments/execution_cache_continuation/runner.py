"""Queue a frozen, cache-safe continuation after the current controller exits.

No live controller is interrupted. A completed CPU result is reused only for
the same action and payload. Different requests get a new sibling directory.
The preserved model adapters, preparation budgets, routing and fitter remain
the implementation. This file never implements or retries a model request.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]
BASE = HERE.parent / 'art_brief_recovery'
DEFAULT = PIPELINE / 'outputs/frozen_multimodel_methodology_actual_blueprint_openai_claude_20261129_v1'
CONTROL = PIPELINE / 'outputs/actual_blueprint_execution_recovery_20261129_v2'
PREVIOUS = PIPELINE / 'outputs/actual_blueprint_execution_recovery_20261129_v1'
ACTIVE = {'started', 'running', 'pending', 'in_progress', 'dispatched'}
TERMINAL = {'completed', 'failed_or_uncertain', 'failed', 'completed_invalid_svg'}


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.writing')
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    os.replace(temp, path)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def matches(folder, action, payload):
    try:
        value = read(Path(folder) / 'request.json')
        return value.get('action') == action and value.get('payload') == payload
    except (OSError, ValueError, TypeError):
        return False


def choose_stage(folder, action, payload):
    """Do not reuse complete caches belonging to a different CPU request."""
    folder = Path(folder).resolve()
    if not folder.exists() or not any(folder.iterdir()):
        return folder
    complete = (folder / 'result.json').is_file()
    if complete and matches(folder, action, payload):
        return folder
    suffix = '_payload_recovery_' if complete else '_recovery_'
    number = 1
    while True:
        candidate = folder.with_name(folder.name + suffix + f'{number:02d}')
        if not candidate.exists() or not any(candidate.iterdir()):
            return candidate
        if (candidate / 'result.json').is_file() and matches(candidate, action, payload):
            return candidate
        number += 1


def api_state(root):
    active, errors, uncertain, locks = [], [], [], []
    for path in Path(root).rglob('ledger.json'):
        try:
            status = read(path).get('status')
            entry = {'path': str(path.relative_to(root)), 'status': status}
            if status in ACTIVE:
                active.append(entry)
            elif status not in TERMINAL:
                errors.append(entry)
            elif status == 'failed_or_uncertain':
                uncertain.append(entry)
        except (OSError, ValueError, AttributeError) as error:
            errors.append({'path': str(path), 'error': type(error).__name__})
    for path in Path(root).rglob('masked_image_calls.json'):
        try:
            for value in read(path):
                status = value.get('status')
                if status in ACTIVE:
                    active.append({'path': str(path.relative_to(root)), 'status': status})
                elif status not in TERMINAL:
                    errors.append({'path': str(path.relative_to(root)), 'status': status})
        except (OSError, ValueError, TypeError, AttributeError) as error:
            errors.append({'path': str(path), 'error': type(error).__name__})
    for pattern in ['.dispatch.lock', '.masked_image_job.lock', 'ledger.json.writing', 'masked_image_calls.json.writing']:
        locks += [str(path.relative_to(root)) for path in Path(root).rglob(pattern)]
    return {'active': active, 'uncertain_terminal': uncertain, 'errors': errors, 'dispatch_locks': locks,
            'settled': not active and not errors and not locks}


def _scoped_command(command, root):
    command = [str(part) for part in command]
    normalized = [part.replace('\\', '/').lower() for part in command]
    # The independent, report-only updater must not block scientific execution.
    if any('/experiments/gallery_completed_filter/' in part for part in normalized):
        return False
    controllers = [BASE / 'runner.py', HERE.parent / 'methodology_actual_blueprint_comparison/runner.py']
    if any(str(script.resolve()).replace('\\', '/').lower() in normalized for script in controllers):
        if '--output' in command:
            return Path(command[command.index('--output') + 1]).resolve() == root
        return root == DEFAULT.resolve()
    needle = str(root).replace('\\', '/').lower()
    return any(needle in part for part in normalized)


def scoped_processes(root, psutil_module, tracked):
    alive, errors = [], []
    seen = set()
    for process in psutil_module.process_iter():
        if process.pid == os.getpid():
            continue
        try:
            command = process.cmdline()
            if not _scoped_command(command, root):
                continue
            family = [process] + process.children(recursive=True)
            for member in family:
                try:
                    tracked[member.pid] = member.create_time()
                except psutil_module.NoSuchProcess:
                    pass
        except psutil_module.NoSuchProcess:
            continue
        except psutil_module.AccessDenied:
            # Unrelated Windows processes are commonly inaccessible. Tracked
            # scoped descendants are independently checked below.
            continue
        except (ValueError, IndexError) as error:
            errors.append({'pid': process.pid, 'error': str(error)})
    for pid, created in list(tracked.items()):
        try:
            process = psutil_module.Process(pid)
            if process.create_time() != created:
                del tracked[pid]
                continue
            if process.is_running():
                alive.append({'pid': pid, 'created': created, 'name': process.name()})
                seen.add(pid)
        except psutil_module.NoSuchProcess:
            del tracked[pid]
        except psutil_module.AccessDenied:
            errors.append({'pid': pid, 'error': 'tracked_process_access_denied'})
    return {'alive': alive, 'errors': errors}


def queue_state(root, psutil_module, tracked):
    root = Path(root).resolve()
    api = api_state(root)
    processes = scoped_processes(root, psutil_module, tracked)
    lock = (root / '.controller.lock').exists()
    return dict(updated_at_utc=now(), waiting_for_controller_lock=lock, api=api,
        scoped_processes=processes,
        ready=not lock and api['settled'] and not processes['alive'] and not processes['errors'],
        process_control_actions=0, model_calls=0)


def bind_queue(control):
    paths = sorted(path for path in HERE.iterdir() if path.is_file() and path.suffix in {'.py', '.md'})
    value = {'schema': 'riskscribe.execution_cache_continuation.queue_source.v1',
        'files': {str(path.resolve()): sha(path) for path in paths}, 'model_calls': 0}
    path = control / 'QUEUE_BINDING.json'
    if path.is_file():
        if read(path) != value:
            raise ValueError('The queued continuation source changed; do not dispatch.')
    else:
        write(path, value)
    return value


def verify_queue_binding(binding):
    if any(not Path(path).is_file() or sha(path) != digest for path, digest in binding['files'].items()):
        raise ValueError('The queued continuation source changed; do not dispatch.')


def wait_for_idle(root, control, psutil_module, *, poll_seconds=2., sleep=time.sleep, clock=time.monotonic):
    tracked, stable, last_log = {}, 0, -1000.
    binding = bind_queue(control)
    while True:
        verify_queue_binding(binding)
        state = queue_state(root, psutil_module, tracked)
        stable = stable + 1 if state['ready'] else 0
        state.update(status='ready' if stable >= 2 else 'waiting_for_existing_controller', stable_idle_checks=stable)
        write(control / 'QUEUE_STATUS.json', state)
        if clock() - last_log >= 20. or stable >= 2:
            print(json.dumps(state), flush=True)
            last_log = clock()
        if stable >= 2:
            return state
        sleep(poll_seconds)


def install_continuation(supervisor, control):
    original_load = supervisor.load
    patched_freeze = set()
    policy = {'schema': 'riskscribe.execution_cache_continuation.policy.v1',
        'preserved_supervisor': str(BASE / 'runner.py'),
        'completed_CPU_cache_reuse_requires_same_action_and_payload': True,
        'changed_complete_cache_action': 'fresh sibling _payload_recovery_NN',
        'unchanged_fitting_routing_models_or_model_budgets': True,
        'model_adapters_reused_without_modification': True,
        'uncertain_model_requests_redispatched': False,
        'existing_controller_interrupted': False, 'model_calls_from_queue': 0}
    policy_path = control / 'CONTINUATION_POLICY.json'
    if policy_path.is_file() and read(policy_path) != policy:
        raise ValueError('The continuation policy cannot change.')
    write(policy_path, policy)

    def wrapped_load(name, path):
        module = original_load(name, path)
        if Path(path).resolve() == (BASE / 'recovery_cpu.py').resolve():
            module.choose_stage = choose_stage
        if name == '_preserved_actual_controller_recovery':
            freeze = module.modules()['freeze']
            freeze.assert_frozen(PREVIOUS)
            if id(freeze) not in patched_freeze:
                original_create = freeze.create_manifest
                def create(root, specs, configuration, environment=None):
                    additions = []
                    if Path(root).resolve() == control:
                        additions = [dict(path=HERE, patterns=['*.py', '*.md'], recursive=False),
                            policy_path, control / 'QUEUE_BINDING.json', PREVIOUS / 'freeze_manifest.json',
                            PIPELINE / 'outputs/adaptive_run04_calibration_20261126/CALIBRATION_INPUTS.json']
                    return original_create(root, list(specs) + additions, configuration, environment)
                freeze.create_manifest = create
                patched_freeze.add(id(freeze))
        return module
    supervisor.load = wrapped_load


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default=str(DEFAULT))
    parser.add_argument('--control', default=str(CONTROL))
    parser.add_argument('--queue', action='store_true')
    parser.add_argument('--allow-api-calls', action='store_true')
    parser.add_argument('--poll-seconds', type=float, default=2.)
    args = parser.parse_args()
    root, control = Path(args.output).resolve(), Path(args.control).resolve()
    if root != DEFAULT.resolve() or control != CONTROL.resolve():
        raise ValueError('This continuation is bound to the recorded comparison and separate v2 control.')
    if args.poll_seconds < .25:
        raise ValueError('The idle polling interval must be at least 0.25 seconds.')
    control.mkdir(parents=True, exist_ok=True)
    import psutil
    if args.queue:
        wait_for_idle(root, control, psutil, poll_seconds=args.poll_seconds)
    else:
        bind_queue(control)
        state = queue_state(root, psutil, {})
        if not state['ready']:
            raise ValueError('Existing controller, workers or model requests are still active. Use --queue.')
    sys.path.insert(0, str(BASE))
    supervisor = load('_preserved_art_brief_recovery_supervisor', BASE / 'runner.py')
    install_continuation(supervisor, control)
    return supervisor.execute(argparse.Namespace(output=str(root), control=str(control), allow_api_calls=args.allow_api_calls))


if __name__ == '__main__':
    raise SystemExit(main())
