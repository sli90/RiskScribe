"""Stop only the proven, API-idle nested-render deadlock; dry-run by default.

This helper never dispatches models, rewrites source code, or updates saved
batch results. Execution saves evidence outside the old output, then terminates
only its identity-verified controller and optional identity-verified watchdog.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1]
EXPECTED_RUNNER = HERE.parent / "reference_capacity_benchmark" / "runner.py"
EXPECTED_WATCHDOG = HERE.parent / "frozen_multimodel_benchmark" / "cpu_watchdog.ps1"
EXPECTED_CONHOST = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "conhost.exe"
API_KINDS = {"api_roundtrip", "cli_roundtrip"}
ACTIVE_STATUSES = {"started", "running", "in_progress", "pending", "dispatched"}


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def same_path(a, b):
    return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))


def argument(command, flag):
    matches = [i for i, value in enumerate(command) if value.lower() == flag.lower()]
    if len(matches) != 1 or matches[0] + 1 >= len(command):
        raise ValueError("Expected one explicit " + flag + " process argument")
    return command[matches[0] + 1]


def process_identity(process, script, output, output_flag):
    with process.oneshot():
        command = process.cmdline()
        if not any(same_path(part, script) for part in command[1:] if part and not part.startswith("-")):
            raise ValueError("Process command does not match the required script")
        if not same_path(argument(command, output_flag), output):
            raise ValueError("Process output argument does not match this batch")
        return {"pid": process.pid, "create_time": process.create_time(), "command": command,
                "required_script": str(script.resolve()), "output": str(output)}


def verify_identity(psutil, identity):
    process = psutil.Process(identity["pid"])
    if process.create_time() != identity["create_time"]:
        raise ValueError("PID identity changed; refusing process control")
    command = process.cmdline()
    if command != identity["command"]:
        raise ValueError("Process command changed; refusing process control")
    return process


def console_host_identity(process, watchdog_pid):
    """Allow only Windows' console host owned directly by the exact watchdog."""
    with process.oneshot():
        if process.ppid() != watchdog_pid or not same_path(process.exe(), EXPECTED_CONHOST):
            raise ValueError("Unexpected watchdog descendant; only its system32 conhost.exe is allowed")
        if process.children(recursive=True):
            raise ValueError("The watchdog console host has unexpected descendants")
        return {"pid": process.pid, "create_time": process.create_time(),
                "command": process.cmdline(), "exe": process.exe(),
                "parent_pid": watchdog_pid, "direct_termination_authorized": False}


def timing_evidence(root, *, current_time=None):
    current_time = time.time() if current_time is None else current_time
    paths = sorted((root / "timing" / "events").glob("*.json"))
    if not paths:
        raise ValueError("No timing evidence; refusing to infer a deadlock")
    events = [read_json(path) for path in paths]
    latest_utc = max(datetime.fromisoformat(row["utc"]).timestamp() for row in events)
    latest_mtime = max(path.stat().st_mtime for path in paths)
    idle_seconds = current_time - max(latest_utc, latest_mtime)
    if idle_seconds <= 300:
        raise ValueError("Batch timing has advanced within five minutes")
    ended = {row.get("span_id") for row in events if row.get("kind") == "span_end"}
    open_spans = [row for row in events
                  if row.get("kind") == "span_start" and row.get("span_id") not in ended]
    active_api = [row for row in open_spans if row.get("category") in API_KINDS]
    if active_api:
        raise ValueError("Unmatched provider/API spans exist; refusing to stop an uncertain request")
    outer = [row for row in open_spans if row.get("stage") == "claude_svg_render"
             and row.get("category") == "cpu_execution"]
    inner = [row for row in open_spans if row.get("stage") == "svg_render"
             and row.get("category") == "cpu_queue"]
    pairs = []
    for row in outer:
        matches = [other for other in inner
                   if row.get("thread_id") == other.get("thread_id")
                   and row.get("pid") == other.get("pid")
                   and row.get("metadata", {}).get("profile") == "claude"
                   and row.get("metadata", {}).get("case") == other.get("metadata", {}).get("case")]
        if matches:
            pairs.append({"outer": row, "inner": matches[0]})
    if len({row["outer"].get("thread_id") for row in pairs}) < 2:
        raise ValueError("Two distinct nested Claude-render deadlock owners were not proven")
    return {"latest_event_utc": datetime.fromtimestamp(latest_utc, timezone.utc).isoformat(),
            "idle_seconds": idle_seconds, "event_count": len(events),
            "event_inventory_sha256": digest(json.dumps([
                [path.name, digest(path.read_bytes())] for path in paths],
                separators=(",", ":")).encode()),
            "unmatched_api_spans": [], "nested_owner_pairs": pairs}


def provider_evidence(root):
    """Check both ordinary ledgers and the separate masked-image call journal."""
    rows = []
    for path in sorted((root / "jobs").glob("**/ledger.json")):
        row = read_json(path)
        if row.get("status") in ACTIVE_STATUSES:
            raise ValueError("A provider ledger is still active: " + str(path.relative_to(root)))
        rows.append({"path": str(path.relative_to(root)), "status": row.get("status"),
                     "sha256": digest(path.read_bytes())})
    for path in sorted((root / "jobs").glob("**/masked_image_calls.json")):
        calls = read_json(path)
        if not isinstance(calls, list):
            raise ValueError("Unknown masked-image journal format")
        if any(row.get("status") in ACTIVE_STATUSES for row in calls):
            raise ValueError("A masked image request is still active")
        rows.append({"path": str(path.relative_to(root)), "statuses": [r.get("status") for r in calls],
                     "sha256": digest(path.read_bytes())})
    if not rows:
        raise ValueError("No completed provider journals were found")
    return {"active_provider_journals": [], "journal_count": len(rows), "journals": rows}


def inspect(root, recovery_dir, psutil):
    root, recovery_dir = Path(root).resolve(), Path(recovery_dir).resolve()
    if not root.is_relative_to((PIPELINE / "outputs").resolve()):
        raise ValueError("The batch must be inside this pipeline's outputs directory")
    if not recovery_dir.is_relative_to((PIPELINE / "outputs").resolve()):
        raise ValueError("Recovery evidence must stay inside this pipeline's outputs directory")
    if recovery_dir == root or recovery_dir.is_relative_to(root):
        raise ValueError("Recovery evidence must be saved outside the original output")
    lock = root / ".controller.lock"
    raw_lock = lock.read_bytes()
    pid = int(raw_lock.decode().strip())
    status = read_json(root / "BATCH_STATUS.json")
    if status.get("status") != "running":
        raise ValueError("Original batch status is not running")
    process = psutil.Process(pid)
    controller = process_identity(process, EXPECTED_RUNNER, root, "--output")
    evidence = timing_evidence(root)
    for pair in evidence["nested_owner_pairs"]:
        if pair["outer"].get("pid") != pid:
            raise ValueError("Deadlock spans belong to a different controller")
    providers = provider_evidence(root)
    direct_children = process.children(recursive=False)
    watchdogs, console_hosts = [], []
    for child in direct_children:
        # There must be no renderer, image CLI, CPU adapter, or other child.
        watchdog = process_identity(child, EXPECTED_WATCHDOG, root, "-Output")
        if child.ppid() != pid:
            raise ValueError("The scoped watchdog is not a direct controller child")
        for grandchild in child.children(recursive=False):
            console_hosts.append(console_host_identity(grandchild, child.pid))
        watchdogs.append(watchdog)
    if len(watchdogs) > 1:
        raise ValueError("More than one watchdog process is unexpected")
    observed_pids = {child.pid for child in process.children(recursive=True)}
    expected_pids = {row["pid"] for row in watchdogs + console_hosts}
    if observed_pids != expected_pids:
        raise ValueError("Unexpected or changing descendants; refusing stop")
    return {"schema": "riskscribe.reference_capacity.controlled_stop.v1",
            "status": "dry_run_verified", "created_at_utc": utc_now(),
            "output": str(root), "recovery_dir": str(recovery_dir),
            "controller": controller, "watchdogs": watchdogs, "console_hosts": console_hosts,
            "original_lock_sha256": digest(raw_lock),
            "original_batch_status_sha256": digest((root / "BATCH_STATUS.json").read_bytes()),
            "timing": evidence, "providers": providers,
            "api_calls": 0, "source_code_modified": False,
            "saved_batch_artifacts_modified": False}


def atomic_json(path, value):
    temporary = path.with_name(path.name + ".writing")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def execute_stop(root, recovery_dir, psutil):
    evidence = inspect(root, recovery_dir, psutil)
    root, recovery_dir = Path(evidence["output"]), Path(evidence["recovery_dir"])
    receipt = recovery_dir / "stop_receipt.json"
    if receipt.exists():
        raise ValueError("A stop receipt already exists; it must not be overwritten")
    recovery_dir.mkdir(parents=True, exist_ok=True)
    for source, target in [(root / ".controller.lock", recovery_dir / "original_controller.lock"),
                           (root / "BATCH_STATUS.json", recovery_dir / "original_BATCH_STATUS.json")]:
        # Exclusive copies preserve exact evidence without touching originals.
        with target.open("xb") as stream:
            stream.write(source.read_bytes())
    evidence["status"] = "verified_before_termination"
    atomic_json(receipt, evidence)
    try:
        rechecked = inspect(root, recovery_dir, psutil)
        if (rechecked["controller"] != evidence["controller"]
                or rechecked["watchdogs"] != evidence["watchdogs"]
                or rechecked["console_hosts"] != evidence["console_hosts"]
                or rechecked["original_lock_sha256"] != evidence["original_lock_sha256"]
                or rechecked["original_batch_status_sha256"] != evidence["original_batch_status_sha256"]
                or rechecked["timing"]["event_inventory_sha256"] != evidence["timing"]["event_inventory_sha256"]
                or rechecked["providers"] != evidence["providers"]):
            raise ValueError("Batch activity or process identities changed during stop preparation")
        stopped = []
        for identity in evidence["watchdogs"] + [evidence["controller"]]:
            process = verify_identity(psutil, identity)
            process.terminate()
            process.wait(timeout=10)
            stopped.append(identity["pid"])
            evidence["terminated_pids"] = stopped
            atomic_json(receipt, evidence)
        lock = root / ".controller.lock"
        if digest(lock.read_bytes()) != evidence["original_lock_sha256"]:
            raise ValueError("Controller lock changed; refusing to remove it")
        try:
            current = psutil.Process(evidence["controller"]["pid"])
            if current.create_time() == evidence["controller"]["create_time"]:
                raise ValueError("The old controller still exists; preserving its lock")
        except psutil.NoSuchProcess:
            pass
        lock.unlink()
        evidence.update(status="stopped_for_verified_resume", finished_at_utc=utc_now(),
                        original_controller_lock_removed=True,
                        original_batch_status_left_unchanged=True)
        atomic_json(receipt, evidence)
        return evidence
    except BaseException as error:
        evidence.update(status="stop_incomplete", error_type=type(error).__name__, error=str(error),
                        finished_at_utc=utc_now())
        atomic_json(receipt, evidence)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--recovery-dir", required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args(argv)
    import psutil
    result = (execute_stop(args.output, args.recovery_dir, psutil) if args.execute
              else inspect(args.output, args.recovery_dir, psutil))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
