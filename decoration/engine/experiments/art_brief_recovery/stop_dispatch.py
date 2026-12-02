"""Wait for API-idle, verify atomically, and stop one scoped controller.

Default inspection is read-only. Execution briefly suspends the identified
controller only after all durable API ledgers are idle, then checks again.
Any raced-in call causes an immediate resume, never termination. No model
clients, request retries, source edits, or child termination are permitted.
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import time

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]
RUNNER = HERE.parent / 'methodology_actual_blueprint_comparison/runner.py'
CPU = HERE.parent / 'methodology_actual_blueprint_comparison/cpu_actions.py'
ACTIVE = {'started', 'running', 'pending', 'in_progress', 'dispatched'}
TERMINAL = {'completed', 'failed_or_uncertain', 'failed', 'completed_invalid_svg'}


def now():
    return datetime.now(timezone.utc).isoformat()


def sha_bytes(value):
    return hashlib.sha256(value).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def same(a, b):
    return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))


def argument(command, flag):
    indices = [i for i, part in enumerate(command) if part.lower() == flag.lower()]
    if len(indices) != 1 or indices[0] + 1 >= len(command):
        raise ValueError('Expected a single explicit ' + flag + ' argument.')
    return command[indices[0] + 1]


def default_output(script):
    """Evaluate only the static Path division expression; never import runner."""
    tree = ast.parse(Path(script).read_text(encoding='utf-8-sig'))
    expression = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                      and any(isinstance(t, ast.Name) and t.id == 'DEFAULT' for t in node.targets))
    def evaluate(node):
        if isinstance(node, ast.Name) and node.id == 'PIPELINE':
            return PIPELINE
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return Path(evaluate(node.left)) / evaluate(node.right)
        raise ValueError('The recorded runner DEFAULT is not a static workspace path.')
    return Path(evaluate(expression)).resolve()


def identity(process):
    return {'pid': process.pid, 'create_time': process.create_time(), 'command': process.cmdline()}


def same_process(psutil, expected):
    process = psutil.Process(expected['pid'])
    if process.create_time() != expected['create_time'] or process.cmdline() != expected['command']:
        raise ValueError('Controller identity changed; refusing process control.')
    return process


def api_state(root):
    root = Path(root)
    active, uncertain, locks, errors, hashes = [], [], [], [], {}
    for directory, dirs, files in os.walk(root, followlinks=False,
        onerror=lambda error: errors.append({'path': str(error.filename), 'error': type(error).__name__})):
        dirs[:] = [name for name in dirs if not name.startswith('svg_browser_')]
        for name in files:
            path = Path(directory) / name
            if name in {'.dispatch.lock', '.masked_image_job.lock', 'ledger.json.writing', 'masked_image_calls.json.writing'}:
                locks.append(str(path.relative_to(root)))
            if name not in {'ledger.json', 'masked_image_calls.json'}:
                continue
            try:
                payload = path.read_bytes()
                value = json.loads(payload.decode('utf-8-sig'))
                rows = value if isinstance(value, list) else [value]
                hashes[str(path.relative_to(root))] = sha_bytes(payload)
                for row in rows:
                    if not isinstance(row, dict):
                        raise ValueError('Unknown API journal record.')
                    entry = {'path': str(path.relative_to(root)), 'status': row.get('status'),
                             'purpose': row.get('purpose') or row.get('stage')}
                    if row.get('status') in ACTIVE:
                        active.append(entry)
                    elif row.get('status') not in TERMINAL:
                        errors.append(dict(entry, error='unknown_status'))
                    elif row.get('status') != 'completed':
                        uncertain.append(entry)
            except (OSError, ValueError, TypeError) as exc:
                errors.append({'path': str(path.relative_to(root)), 'error': type(exc).__name__})
    return {'active': active, 'uncertain_or_failed_terminal': uncertain, 'dispatch_locks': locks,
            'errors': errors, 'journal_hashes': hashes,
            'idle': not active and not locks and not errors}


def descendants(process, root):
    """Classify children without stopping any; only scoped CPU work may detach."""
    rows, blockers = [], []
    for child in process.children(recursive=True):
        try:
            command = child.cmdline()
            row = identity(child)
            row['parent_pid'] = child.ppid()
            if any(Path(str(part)).name == 'image_gen.py' for part in command):
                row['kind'] = 'image_api_cli'
                blockers.append(row)
            elif any(same(part, CPU) for part in command if part and not part.startswith('-')):
                if not Path(argument(command, '--outdir')).resolve().is_relative_to(root):
                    raise ValueError('CPU output is outside this run.')
                row['kind'] = 'scoped_cpu'
            elif any(str(root).lower() in str(part).lower() for part in command):
                row['kind'] = 'scoped_native_descendant'
            else:
                row['kind'] = 'unknown_descendant'
                blockers.append(row)
            rows.append(row)
        except Exception as exc:
            if type(exc).__name__ == 'NoSuchProcess':
                continue
            blockers.append({'pid': child.pid, 'kind': 'unreadable_or_unscoped', 'error': str(exc)})
    return rows, blockers


def inspect(root, recovery, psutil, *, pid=None, allow_detached_cpu=False):
    root, recovery = Path(root).resolve(), Path(recovery).resolve()
    if not root.is_relative_to((PIPELINE / 'outputs').resolve()) or not root.name.startswith('frozen_multimodel_methodology_actual_blueprint_'):
        raise ValueError('Expected the isolated actual-blueprint comparison output.')
    if not recovery.is_relative_to((PIPELINE / 'outputs').resolve()) or recovery == root or recovery.is_relative_to(root):
        raise ValueError('Save recovery evidence in a separate workspace output.')
    lock = root / '.controller.lock'
    lock_bytes = lock.read_bytes()
    lock_pid = int(lock_bytes.decode().strip())
    if pid is not None and pid != lock_pid:
        raise ValueError('Requested PID differs from the controller lock.')
    process = psutil.Process(lock_pid)
    controller = identity(process)
    command = controller['command']
    if not any(same(part, RUNNER) for part in command if part and not part.startswith('-')):
        raise ValueError('Controller command does not match the intended runner.')
    destination = Path(argument(command, '--output')).resolve() if '--output' in command else default_output(RUNNER)
    if not same(destination, root):
        raise ValueError('Controller output argument/default differs from this run.')
    status = read(root / 'BATCH_STATUS.json')
    if status.get('status') != 'running':
        raise ValueError('The comparison is not in running status.')
    api = api_state(root)
    children, blockers = descendants(process, root)
    if children and not allow_detached_cpu:
        blockers.append({'kind': 'wait_for_cpu_children', 'count': len(children)})
    return {'schema': 'riskscribe.art_brief_recovery.idle_stop.v1', 'created_at_utc': now(),
            'status': 'ready_for_atomic_idle_check' if api['idle'] and not blockers else 'waiting_for_idle',
            'root': str(root), 'recovery': str(recovery), 'controller': controller,
            'lock_sha256': sha_bytes(lock_bytes), 'batch_status_sha256': sha_bytes((root/'BATCH_STATUS.json').read_bytes()),
            'api': api, 'children': children, 'blockers': blockers,
            'allow_detached_cpu': allow_detached_cpu, 'safe_to_suspend_and_recheck': api['idle'] and not blockers,
            'model_calls': 0, 'prior_code_or_result_modified': False,
            'uncertain_requests_are_not_authorized_for_retry': True}


def write_exclusive(path, value):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False)
        stream.write('\n')


def try_stop(root, recovery, psutil, *, pid=None, allow_detached_cpu=False, drain_cpu_seconds=0):
    child_permission = allow_detached_cpu or drain_cpu_seconds > 0
    before = inspect(root, recovery, psutil, pid=pid, allow_detached_cpu=child_permission)
    if not before['safe_to_suspend_and_recheck']:
        return before
    process = same_process(psutil, before['controller'])
    suspended, terminated = False, False
    try:
        process.suspend()
        suspended = True
        # This is the atomic boundary: no controller thread can dispatch while
        # durable API status and child processes are checked for raced-in work.
        after = inspect(root, recovery, psutil, pid=pid, allow_detached_cpu=child_permission)
        if not after['safe_to_suspend_and_recheck']:
            after['status'] = 'resumed_because_work_raced_into_idle_check'
            return after
        if after['controller'] != before['controller'] or after['lock_sha256'] != before['lock_sha256']:
            raise ValueError('Controller or lock changed during the atomic idle check.')
        drain_started = time.monotonic()
        while after['children'] and not allow_detached_cpu and drain_cpu_seconds > 0:
            if time.monotonic() - drain_started >= drain_cpu_seconds:
                after['status'] = 'resumed_because_cpu_drain_timed_out'
                return after
            time.sleep(.25)
            after = inspect(root, recovery, psutil, pid=pid, allow_detached_cpu=True)
            if not after['safe_to_suspend_and_recheck']:
                after['status'] = 'resumed_because_drain_became_unsafe'
                return after
        after['cpu_drain_seconds'] = round(time.monotonic()-drain_started, 3)
        after['cpu_children_drained_before_stop'] = not after['children']
        recovery = Path(recovery).resolve()
        recovery.mkdir(parents=True, exist_ok=True)
        receipt = recovery / 'STOP_RECEIPT.json'
        for source, target in [(Path(root)/'.controller.lock', recovery/'original_controller.lock'),
                               (Path(root)/'BATCH_STATUS.json', recovery/'original_BATCH_STATUS.json')]:
            with target.open('xb') as stream:
                stream.write(source.read_bytes())
        after.update(status='suspended_and_verified_api_idle_before_stop', suspended_controller_only=True,
                     no_api_children_stopped=True, cpu_children_left_to_finish=bool(after['children']))
        write_exclusive(receipt, after)
        # The verified controller stays suspended, so the recheck remains valid.
        same_process(psutil, before['controller']).terminate()
        process.wait(timeout=10)
        terminated = True
        lock = Path(root) / '.controller.lock'
        if sha_bytes(lock.read_bytes()) != before['lock_sha256']:
            raise ValueError('The controller lock changed; it was preserved.')
        lock.unlink()
        after.update(status='stopped_after_api_idle_verified', stopped_pid=process.pid,
                     finished_at_utc=now(), original_lock_removed=True,
                     original_batch_status_left_unchanged=True)
        temporary = receipt.with_name(receipt.name + '.writing')
        temporary.write_text(json.dumps(after, indent=2) + '\n', encoding='utf-8')
        os.replace(temporary, receipt)
        return after
    finally:
        if suspended and not terminated:
            try:
                process.resume()
            except Exception as exc:
                if type(exc).__name__ != 'NoSuchProcess':
                    raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--recovery-dir', type=Path, required=True)
    parser.add_argument('--pid', type=int)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--wait-seconds', type=int, default=0)
    parser.add_argument('--poll-seconds', type=float, default=1)
    parser.add_argument('--allow-detached-cpu', action='store_true')
    parser.add_argument('--drain-cpu-seconds', type=int, default=0)
    args = parser.parse_args(argv)
    if args.wait_seconds < 0 or args.drain_cpu_seconds < 0 or not .1 <= args.poll_seconds <= 10:
        raise ValueError('Invalid bounded wait/poll setting.')
    import psutil
    deadline = time.monotonic() + args.wait_seconds
    function = try_stop if args.execute else inspect
    while True:
        keywords = dict(pid=args.pid, allow_detached_cpu=args.allow_detached_cpu)
        if args.execute:
            keywords['drain_cpu_seconds'] = args.drain_cpu_seconds
        result = function(args.output, args.recovery_dir, psutil, **keywords)
        summary = {key: result[key] for key in ['status', 'safe_to_suspend_and_recheck', 'model_calls']}
        summary.update(active_api=len(result['api']['active']), children=len(result['children']),
                       completed_or_failed_journals=len(result['api']['journal_hashes']),
                       checked_at_utc=now())
        print(json.dumps(summary), flush=True)
        if result.get('stopped_pid') or not args.execute or time.monotonic() >= deadline:
            return 0 if result.get('stopped_pid') or not args.execute else 2
        time.sleep(min(args.poll_seconds, max(0, deadline-time.monotonic())))


if __name__ == '__main__':
    raise SystemExit(main())
