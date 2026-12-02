"""Supplemental, frozen scheduling recovery for an interrupted capacity batch.

Keep the existing experiment and provider sources byte-identical. Resume at
the same absolute paths so completed one-dispatch stage ledgers are reused.
Only nested CPU slot ownership changes; model and fitting policy are frozen.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from copy import deepcopy
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ORIGINAL = HERE.parent / 'reference_capacity_benchmark'
DEFAULT_ROOT = HERE.parents[1] / 'outputs/frozen_multimodel_reference_capacity_20261129_v2'

sys.path.insert(0, str(ORIGINAL))
spec = importlib.util.spec_from_file_location('original_capacity_runner', ORIGINAL / 'runner.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
from cpu_slots import ReentrantCapacityLimiter
import cache_audit


def now():
    return datetime.now(timezone.utc).isoformat()


def emit(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def helpers():
    return runner.modules()


def checked_root(value):
    root = Path(value).resolve()
    if not root.is_relative_to((runner.PIPELINE / 'outputs').resolve()):
        raise ValueError('The recovery output must be inside the workspace outputs directory.')
    if not root.name.startswith('frozen_multimodel_reference_capacity_'):
        raise ValueError('This recovery only resumes the reference-capacity experiment.')
    if root.is_symlink() or not (root / 'freeze_manifest.json').is_file():
        raise ValueError('Expected an existing frozen, non-symlink output.')
    return root


def verify_baseline(control):
    p, *_ = helpers()
    baseline = p.read(control / 'baseline_hashes.json')
    changed = [path for path, digest in baseline.items()
               if not Path(path).is_file() or p.sha(path) != digest]
    if changed:
        raise ValueError('A pre-recovery saved response or completed result changed: ' + str(changed[:8]))
    return {'passed': True, 'files_checked': len(baseline), 'changed_paths': []}


def prepare(root, control):
    p, core, freeze, timing, timing_report, cap = helpers()
    freeze.assert_frozen(root)
    freeze.assert_frozen(runner.BASE)
    if p.read(root / 'protocol.json') != runner.protocol():
        raise ValueError('The recorded model/layout/recovery protocol changed.')
    observed = cache_audit.inspect(root)
    if not observed['passed']:
        raise ValueError('Cannot safely reuse saved requests: ' + json.dumps(observed, default=str)[:3000])
    control.mkdir(parents=True, exist_ok=True)
    plan = {'schema': 'riskscribe.capacity.scheduling_recovery.v1',
            'output': str(root), 'original_freeze_sha256': p.sha(root / 'freeze_manifest.json'),
            'change': 'same-thread nested CPU acquisitions consume one slot',
            'global_cpu_capacity': 2, 'workflow_workers': 4,
            'models_prompts_layout_validation_and_recovery_budgets_changed': False,
            'completed_requests_are_read_from_existing_one_dispatch_ledgers': True,
            'uncertain_requests_are_never_redispatched': True,
            'same_absolute_output_paths_preserve_request_bindings': True,
            'original_experiment_code_modified': False,
            'gemini_enabled': False}
    if (control / 'RECOVERY_PROTOCOL.json').is_file():
        if p.read(control / 'RECOVERY_PROTOCOL.json') != plan:
            raise ValueError('The recovery configuration cannot change.')
        verify_baseline(control)
    else:
        p.write(control / 'RECOVERY_PROTOCOL.json', plan)
        p.write(control / 'CACHE_PREFLIGHT.json', observed)
        p.write(control / 'baseline_hashes.json', observed['immutable_files'])
    if not (control / 'OFFLINE_TESTS.json').is_file():
        raise ValueError('Run the offline recovery tests and record OFFLINE_TESTS.json before freezing.')
    tests = p.read(control / 'OFFLINE_TESTS.json')
    if not tests.get('passed') or tests.get('model_calls') != 0:
        raise ValueError('The recovery requires passing zero-API regression tests.')
    manifest = freeze.create_manifest(control, [
        {'path': HERE, 'patterns': ['*.py', '*.md'], 'recursive': False},
        control / 'RECOVERY_PROTOCOL.json', control / 'baseline_hashes.json',
        control / 'CACHE_PREFLIGHT.json', control / 'OFFLINE_TESTS.json',
        root / 'freeze_manifest.json', root / 'protocol.json',
    ], plan)
    emit({'event': 'recovery_prepared', 'original_freeze_passed': True,
          'supplemental_freeze': manifest['manifest_sha256'],
          'completed_requests_verified': observed.get('completed_requests'),
          'completed_jobs_preserved': observed.get('terminal_jobs'), 'model_calls': 0})
    return manifest


def configure_guards(root, control, manifest):
    p, core, freeze, timing, timing_report, cap = helpers()
    source = p.read(root / 'freeze_manifest.json')
    os.environ.update(RISKSCRIBE_FROZEN_ROOT=str(root),
        RISKSCRIBE_EXPECTED_FREEZE_SHA=source['manifest_sha256'],
        RISKSCRIBE_EXPECTED_PREPARED_SHA=p.sha(root / 'prepared_input_hashes.json'),
        PYTHONDONTWRITEBYTECODE='1')
    original_check = p.frozen_check

    def both_frozen():
        original_check()
        freeze.assert_frozen(control, expected_manifest_sha256=manifest['manifest_sha256'])

    p.frozen_check = both_frozen
    # Installation happens once, before starting any worker or paid dispatch.
    p.CPU_LOCK = ReentrantCapacityLimiter(capacity=2)
    core.CPU_PROGRAM = runner.CODE / 'cpu_preserve_frozen_lines.py'
    both_frozen()


def remaining_jobs(root):
    p, *_ = helpers()
    terminal = []
    pending = []
    for case in runner.CASES:
        for profile in runner.PROFILE_IDS:
            path = root / 'jobs' / profile / case / 'job.json'
            saved = p.read(path) if path.is_file() else None
            if saved and saved.get('terminal'):
                for kind, digest in saved.get('final_hashes', {}).items():
                    if p.sha(saved['final'][kind]) != digest:
                        raise ValueError('A completed export failed its saved hash check.')
                terminal.append(saved)
            else:
                pending.append((profile, case))
    return terminal, pending


def resume(root, control, manifest):
    p, core, freeze, timing, timing_report, cap = helpers()
    lock = root / '.controller.lock'
    if lock.exists():
        raise ValueError('The original controller is still registered. Use the scoped stop helper before resuming.')
    configure_guards(root, control, manifest)
    completed, pending = remaining_jobs(root)
    watcher = None
    state = {'status': 'running', 'started_at_utc': p.read(root / 'BATCH_STATUS.json')['started_at_utc'],
             'recovery_started_at_utc': now(), 'recovery_manifest': str(control / 'freeze_manifest.json'),
             'recovery_invocation': str(control), 'planned_jobs': 40,
             'completed_jobs': len(completed), 'approved': sum(bool(j.get('approved')) for j in completed),
             'gemini_enabled': False, 'scheduling_recovery': True, 'updated_at': now()}
    p.write(control / 'INVOCATION.json', dict(state, controller_pid=os.getpid(), pending=pending))
    tconfig = timing.configure(root, redactor=p.safe_error)
    import reporting
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    try:
        if (root / 'comparison_supervision_done.json').exists():
            raise ValueError('A terminal supervision marker already exists; do not silently reopen a completed run.')
        for identity in runner.PROFILE_IDS:
            p.credential(p.PROFILES[identity])
        command = ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                   '-WindowStyle', 'Hidden', '-File', str(runner.CODE / 'cpu_watchdog.ps1'),
                   '-Output', str(root), '-DeadlineSeconds', '600', '-PollSeconds', '10', '-MaxWatchMinutes', '180']
        with (control / 'watchdog.log').open('a', encoding='utf-8') as stream:
            watcher = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        time.sleep(.5)
        if watcher.poll() is not None:
            raise RuntimeError('CPU deadline supervision failed before dispatch.')
        p.write(root / 'BATCH_STATUS.json', state)
        emit({'event': 'recovery_started', 'completed_jobs_reused': len(completed),
              'remaining_jobs': len(pending), 'output': str(root), 'controller_pid': os.getpid()})
        with timing.span('scheduling_recovery_batch', kind='batch_wall'):
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = {pool.submit(runner.run_one, root, deepcopy(p.PROFILES[profile]), case): (profile, case)
                           for profile, case in pending}
                while futures:
                    done, _ = wait(futures, timeout=20, return_when=FIRST_COMPLETED)
                    for future in done:
                        profile, case = futures.pop(future)
                        try:
                            job = future.result()
                        except Exception as exc:
                            if isinstance(exc, freeze.FreezeMismatch):
                                raise
                            folder = root / 'jobs' / profile / case
                            job = {'case_id': case, 'profile_id': profile, 'profile': p.PROFILES[profile],
                                   'status': 'stage_failed', 'terminal': True, 'approved': False, 'final': {},
                                   'error': p.safe_error(exc), 'error_type': type(exc).__name__,
                                   'counts': runner.request_counts(folder)}
                            p.write(folder / 'job.json', job)
                        completed.append(job)
                    state.update(completed_jobs=len(completed),
                                 approved=sum(bool(j.get('approved')) for j in completed), updated_at=now())
                    p.write(root / 'BATCH_STATUS.json', state)
                    emit({'event': 'recovery_heartbeat', 'completed_jobs': len(completed),
                          'approved': state['approved'], 'remaining_jobs': len(futures), 'utc': now()})
                    if done:
                        reporting.build(root, complete=False)
            native_audit = runner.audit(root)
            baseline = verify_baseline(control)
            supplemental = freeze.verify_frozen(control)
            native_audit['scheduling_recovery'] = {
                'supplemental_freeze_check': supplemental, 'saved_results_and_responses': baseline,
                'interruption_receipt': str(control / 'stop_receipt.json'),
                'methodology_changed': False, 'implementation_scheduling_fix': True}
            native_audit['passed'] = bool(native_audit['passed'] and supplemental['passed'] and baseline['passed'])
            p.write(root / 'final_audit.json', native_audit)
            summary = reporting.build(root, complete=True)
            state.update(status='complete' if native_audit['passed'] else 'audit_failed',
                         final_audit_passed=native_audit['passed'], summary=summary)
            timing_report.build(root, run_id=tconfig.run_id)
    except Exception as exc:
        state.update(status='failed', error=p.safe_error(exc), error_type=type(exc).__name__)
        raise
    finally:
        state.update(finished_at_utc=now(), updated_at=now())
        p.write(root / 'BATCH_STATUS.json', state)
        p.write(control / 'FINAL_STATUS.json', state)
        p.write(root / 'comparison_supervision_done.json', {'status': state['status'], 'finished_at_utc': now(),
                                                          'recovery_invocation': str(control)})
        if watcher is not None and watcher.poll() is None:
            try:
                watcher.wait(timeout=15)
            except subprocess.TimeoutExpired:
                watcher.terminate()
                watcher.wait(timeout=5)
        if lock.is_file() and lock.read_text().strip() == str(os.getpid()):
            lock.unlink()
    emit({'event': 'recovery_finished', 'status': state['status'], 'completed_jobs': len(completed)})
    return 0 if state['status'] == 'complete' else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default=str(DEFAULT_ROOT))
    parser.add_argument('--recovery-dir')
    parser.add_argument('--allow-api-calls', action='store_true')
    args = parser.parse_args(argv)
    root = checked_root(args.output)
    control = Path(args.recovery_dir).resolve() if args.recovery_dir else root.with_name(root.name + '_recovery_01')
    if not control.is_relative_to((runner.PIPELINE / 'outputs').resolve()) or control == root or control.is_relative_to(root):
        raise ValueError('The recovery record must be a separate sibling output directory.')
    manifest = prepare(root, control)
    if not args.allow_api_calls:
        return 0
    return resume(root, control, manifest)


if __name__ == '__main__':
    raise SystemExit(main())
