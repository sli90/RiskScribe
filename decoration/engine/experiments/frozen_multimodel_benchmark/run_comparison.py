"""Windows entry point: prepare, supervise CPU deadlines, then run both arms.

No work is performed on import. A live controller lock is rejected before
directory creation, logs, marker archival, or process launch. Stop markers are
owned by a unique wrapper invocation; the wrapper never stops another run.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]
WORKSPACE = PIPELINE.parent
OUTPUTS = PIPELINE / "outputs"
RUNNER = HERE / "run.py"
WATCHDOG = HERE / "cpu_watchdog.ps1"
STOP_MARKER = "comparison_supervision_done.json"
WRAPPER_LOCK = ".comparison_wrapper.lock"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class PreflightError(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def _read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return default


def _write(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".writing")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _reject_live_controller(root):
    if (root / ".run.lock").exists():
        raise PreflightError("The output has an existing .run.lock; leave the live or unresolved controller untouched.")


def validate_request(args):
    """Pure preflight: filesystem reads only; safe to test during a live run."""
    root = Path(args.output).resolve()
    if not root.is_relative_to(OUTPUTS.resolve()) or not root.name.startswith("full_pipeline_gpt_claude_"):
        raise PreflightError("--output must be an isolated full_pipeline_gpt_claude_* directory below Clearvis_pipeline/outputs.")
    _reject_live_controller(root)
    if (root / WRAPPER_LOCK).exists():
        raise PreflightError("Another wrapper owns this output; its lock will not be replaced.")
    if not args.prepare_only and not args.allow_api_calls:
        raise PreflightError("A paid run requires --allow-api-calls. Use --prepare-only for CPU preparation without model calls.")
    if args.cpu_workers not in (1, 2):
        raise PreflightError("--cpu-workers must be 1 or 2.")
    return root


def _command_plan(root):
    prepare = [sys.executable, str(RUNNER), "--output", str(root), "--prepare-only"]
    run = [sys.executable, str(RUNNER), "--output", str(root), "--allow-api-calls", "--workers", "4",
           "--retry-cpu-failures", "--recheck-cpu-revision", "--resume-generated-svg"]
    powershell = shutil.which("powershell.exe") or str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe")
    watch = [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
             "-File", str(WATCHDOG), "-Output", str(root), "-DeadlineSeconds", "600", "-PollSeconds", "10", "-MaxWatchMinutes", "180"]
    return {"prepare": prepare, "controller": run, "watchdog": watch}


def _owns_wrapper(root, identity):
    return _read(root / WRAPPER_LOCK, {}).get("invocation_id") == identity


def _foreign_controller(root, controller):
    path = root / ".run.lock"
    if not path.exists():
        return False
    try:
        return controller is None or int(path.read_text(encoding="utf-8").strip()) != controller.pid
    except (OSError, ValueError):
        return True


def _start_watchdog(command, log, environment, state):
    with log.open("a", encoding="utf-8") as stream:
        stream.write("\nWrapper watchdog epoch " + str(len(state["watchdog_processes"]) + 1) + " at " + now() + "\n")
        stream.flush()
        process = subprocess.Popen(command, cwd=str(WORKSPACE), env=environment,
                                   stdout=stream, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
    state["watchdog_processes"].append({"pid": process.pid, "started_at": now(), "creationflags": NO_WINDOW})
    return process


def execute(args):
    root = validate_request(args)
    if os.name != "nt":
        raise PreflightError("This supervisor uses the Windows PowerShell watchdog.")
    plan = _command_plan(root)
    root.mkdir(parents=True, exist_ok=True)
    identity = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ") + "_" + uuid.uuid4().hex[:10]
    lock_path = root / WRAPPER_LOCK
    try:
        descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as error:
        raise PreflightError("Another wrapper acquired the output before preparation; no process was started.") from error
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump({"invocation_id": identity, "wrapper_pid": os.getpid(), "started_at": now()}, stream)
    invocation = None
    controller = None
    watches = []
    state = {"schema": "riskscribe.full_pipeline.supervised_invocation.v1", "invocation_id": identity,
             "wrapper_pid": os.getpid(), "output": str(root), "started_at": now(), "status": "starting",
             "prepare_only": args.prepare_only, "paid_run_authorized": args.allow_api_calls and not args.prepare_only,
             "cpu_workers": args.cpu_workers, "provider_workers": 4, "cpu_prepare_repair_wall_deadline_seconds": 600,
             "watchdog_processes": [], "watchdog_early_exits": [], "controller_pid": None,
             "supervision_done_written": False}
    exit_code = 1
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", RISKSCRIBE_COMPARISON_CPU_WORKERS=str(args.cpu_workers))
    try:
        # A direct controller could have started between the first preflight
        # and acquisition of our separate wrapper lock. Never proceed then.
        _reject_live_controller(root)
        invocation = root / "supervision_invocations" / identity
        invocation.mkdir(parents=True, exist_ok=False)
        state["commands"] = plan
        state["code_sha256"] = {str(path): _sha(path) for path in (Path(__file__), RUNNER, WATCHDOG)}
        _write(invocation / "manifest.json", state)
        with (invocation / "prepare.log").open("w", encoding="utf-8") as stream:
            result = subprocess.run(plan["prepare"], cwd=str(WORKSPACE), env=environment,
                                    stdout=stream, stderr=subprocess.STDOUT, creationflags=NO_WINDOW, check=False)
        state["prepare_returncode"] = result.returncode
        if result.returncode:
            raise RuntimeError("Preparation failed; see the invocation's prepare.log. No watchdog or paid controller was started.")
        if args.prepare_only:
            state["status"] = "prepared_no_model_calls"
            exit_code = 0
        else:
            _reject_live_controller(root)
            marker = root / STOP_MARKER
            if marker.exists():
                if marker.is_symlink():
                    raise PreflightError("Refusing to archive a linked supervision marker.")
                archive = invocation / "previous_comparison_supervision_done.json"
                state["archived_previous_stop_marker_sha256"] = _sha(marker)
                marker.replace(archive)
                state["archived_previous_stop_marker"] = str(archive)
            watch = _start_watchdog(plan["watchdog"], invocation / "watchdog.log", environment, state)
            watches.append(watch)
            # Catch an immediately rejected script before any paid job starts.
            try:
                watch.wait(timeout=.25)
                raise RuntimeError("The watchdog exited before controller startup; inspect watchdog.log.")
            except subprocess.TimeoutExpired:
                pass
            _reject_live_controller(root)
            with (invocation / "controller.log").open("w", encoding="utf-8") as stream:
                controller = subprocess.Popen(plan["controller"], cwd=str(WORKSPACE), env=environment,
                                              stdout=stream, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
                state.update(status="controller_running", controller_pid=controller.pid)
                _write(lock_path, {"invocation_id": identity, "wrapper_pid": os.getpid(), "controller_pid": controller.pid, "started_at": state["started_at"]})
                _write(invocation / "manifest.json", state)
                while True:
                    try:
                        exit_code = controller.wait(timeout=10)
                        break
                    except subprocess.TimeoutExpired:
                        if watch.poll() is not None and not marker.exists():
                            # The watchdog has a bounded lifetime. Renew only
                            # our exited watcher while our controller remains
                            # active; this never launches another controller.
                            state["watchdog_early_exits"].append({"pid": watch.pid, "returncode": watch.returncode, "observed_at": now()})
                            watch = _start_watchdog(plan["watchdog"], invocation / "watchdog.log", environment, state)
                            watches.append(watch)
                            _write(invocation / "manifest.json", state)
                state.update(status="controller_finished", controller_returncode=exit_code)
                audit = _read(root / "final_audit.json", {})
                audit_time = audit.get("completed_at")
                fresh_audit = isinstance(audit_time, str) and audit_time >= state["started_at"]
                state["pipeline_audit_timestamp"] = audit_time
                state["pipeline_audit_from_this_invocation"] = fresh_audit
                state["pipeline_completion_recorded"] = audit.get("complete_all_40") if fresh_audit else None
                state["pipeline_all_approved_recorded"] = audit.get("all_40_approved") if fresh_audit else None
    except KeyboardInterrupt:
        state.update(status="wrapper_interrupted", error="Interrupted; an active owned controller is not marked finished or terminated.")
        exit_code = 130
    except Exception as error:
        state.update(status="wrapper_failed", error=type(error).__name__ + ": " + str(error))
        exit_code = 1
    finally:
        controller_active = controller is not None and controller.poll() is None
        owned = _owns_wrapper(root, identity)
        state["finished_at"] = now()
        state["controller_still_active"] = controller_active
        if invocation is not None and watches and not controller_active and owned and not _foreign_controller(root, controller):
            done = {"schema": "riskscribe.full_pipeline.supervision_done.v1", "invocation_id": identity,
                    "wrapper_pid": os.getpid(), "controller_pid": controller.pid if controller else None,
                    "watchdog_pids": [process.pid for process in watches], "output": str(root),
                    "finished_at": state["finished_at"], "status": state["status"], "controller_returncode": state.get("controller_returncode"),
                    "scope": "Only the watcher/controller owned by this wrapper invocation."}
            _write(invocation / "supervision_done.json", done)
            marker = root / STOP_MARKER
            prior = _read(marker, {}) if marker.exists() else {}
            if not marker.exists() or prior.get("invocation_id") == identity:
                _write(marker, done)
                state["supervision_done_written"] = True
            else:
                state["supervision_stop_not_written"] = "Another owner supplied the shared stop marker; it was preserved."
            for process in watches:
                if process.poll() is None:
                    try:
                        process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        # Only our own PowerShell helper is terminated here.
                        process.terminate()
                        process.wait(timeout=5)
        elif controller_active:
            state["supervision_stop_not_written"] = "Owned controller is still active; its watcher and wrapper lock are left in place."
        if invocation is not None:
            _write(invocation / "result.json", state)
        if _owns_wrapper(root, identity) and not controller_active:
            lock_path.unlink()
    print(json.dumps({"status": state["status"], "output": str(root), "invocation_id": identity,
                      "invocation_directory": str(invocation) if invocation else None,
                      "controller_returncode": state.get("controller_returncode"), "supervision_done_written": state["supervision_done_written"],
                      "pipeline_completion_recorded": state.get("pipeline_completion_recorded"),
                      "error": state.get("error")}), flush=True)
    return exit_code


def parser():
    value = argparse.ArgumentParser(description=__doc__)
    value.add_argument("--output", required=True, help="Choose a new output once; reuse exactly that path when resuming.")
    value.add_argument("--allow-api-calls", action="store_true", help="Explicitly authorize the existing controller's paid stages.")
    value.add_argument("--prepare-only", action="store_true", help="Prepare shared CPU inputs; start no watchdog and make no model calls.")
    value.add_argument("--cpu-workers", type=int, choices=[1, 2], default=2, help="Capacity for a newly started controller; default 2.")
    return value


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return execute(args)
    except PreflightError as error:
        print(json.dumps({"status": "refused_before_side_effects", "error": str(error), "processes_started": 0}), file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
