"""Local upload-and-run interface for the automatic decoration controller.

No model client lives in this module. A single background worker invokes run.py;
HTTP requests remain responsive while the controller owns retries and receipts.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import errno
import hashlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import threading
import time
from urllib.parse import quote, unquote, urlsplit
import uuid
import webbrowser

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
MAX_UPLOAD_BYTES = 64 * 1024 * 1024
JOB_ID = re.compile(r"^[a-f0-9]{32}$")
ACTIVE = {"queued", "preparing", "art_direction", "generating_artwork", "fitting", "contrast", "validating", "exporting"}
TERMINAL = {"completed", "failed", "unsupported"}
DOWNLOAD_EXTENSIONS = {".png", ".svg", ".zip", ".json", ".txt", ".md", ".html", ".log"}
_JSON_LOCK = threading.RLock()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _write_json(path, value):
    with _JSON_LOCK:
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
        for attempt in range(10):
            try:
                temporary.replace(path)
                return
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(.01)


def _read_json(path):
    try:
        with _JSON_LOCK:
            if path.stat().st_size > 8 * 1024 * 1024:
                return {}
            value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def redact(value):
    value = str(value)
    for key in ("OPENAI_API_KEY", "OPENAI_ADMIN_KEY", "HF_TOKEN"):
        secret = os.getenv(key)
        if secret:
            value = value.replace(secret, "[REDACTED]")
    value = re.sub(r"\b(?:sk-|hf_)[A-Za-z0-9_-]{8,}", "[REDACTED]", value)
    return re.sub(r"(?i)(authorization\s*[:=]\s*bearer\s+)\S+", r"\1[REDACTED]", value)


def api_key_configured():
    if os.getenv("OPENAI_API_KEY", "").strip():
        return True
    try:
        # Read only presence; neither the value nor the .env file is served.
        for line in (WORKSPACE / ".env").read_text(encoding="utf-8-sig").splitlines():
            match = re.match(r"\s*(?:export\s+)?OPENAI_API_KEY\s*=\s*(.*?)\s*$", line)
            if match and match[1].strip().strip("\"'"):
                return True
    except OSError:
        pass
    return False


def _filename(value):
    value = unquote(value)
    if not value or len(value) > 240 or any(char in value for char in ("/", "\\", ":", "\0")):
        raise ValueError("Use a ZIP or SVG filename without a directory path.")
    if Path(value).suffix.lower() not in {".zip", ".svg"}:
        raise ValueError("Upload a LayoutBank ZIP or SVG file.")
    name = re.sub(r"[^A-Za-z0-9._-]", "_", value)
    if name in {".", ".."} or name.startswith("."):
        name = "upload" + Path(value).suffix.lower()
    return name


def _relative_file(root, relative):
    if not isinstance(relative, str) or "\\" in relative or ":" in relative:
        return None
    name = PurePosixPath(relative)
    if name.is_absolute() or ".." in name.parts or not name.parts:
        return None
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        return None
    if path.suffix.lower() not in DOWNLOAD_EXTENSIONS:
        return None
    return path


def run_process(command, cwd, log_path):
    with log_path.open("w", encoding="utf-8") as log:
        log.write("Starting automatic decoration.\n")
        log.flush()
        process = subprocess.Popen(command, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            for line in process.stdout:
                log.write(redact(line))
                log.flush()
            return process.wait()
        finally:
            if process.stdout:
                process.stdout.close()


class AppState:
    def __init__(self, jobs_root, *, runner=run_process, workspace=WORKSPACE, controller=None):
        self.workspace = Path(workspace).resolve()
        self.jobs_root = Path(jobs_root).resolve()
        if not self.jobs_root.is_relative_to(self.workspace):
            raise ValueError("The job folder must remain inside the workspace.")
        self.jobs_root.mkdir(parents=True, exist_ok=True)
        self.controller = Path(controller or HERE / "run.py").resolve()
        self.runner = runner
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="decoration")
        self.lock = threading.Lock()

    def close(self):
        self.executor.shutdown(wait=True)

    def _job(self, identity):
        if not JOB_ID.fullmatch(identity):
            return None
        folder = self.jobs_root / identity
        if not (folder / "job.json").is_file() or not folder.resolve().is_relative_to(self.jobs_root):
            return None
        return folder

    def create_job(self, filename, source):
        identity = uuid.uuid4().hex
        folder = self.jobs_root / identity
        folder.mkdir()
        upload = folder / filename
        upload.write_bytes(source)
        metadata = dict(job_id=identity, filename=filename, state="queued", submitted_at=_now(),
            input_sha256=hashlib.sha256(source).hexdigest())
        _write_json(folder / "job.json", metadata)
        self.executor.submit(self._work, identity)
        return identity

    def _work(self, identity):
        folder = self._job(identity)
        if folder is None:
            return
        metadata = _read_json(folder / "job.json")
        metadata.update(state="running", started_at=_now())
        _write_json(folder / "job.json", metadata)
        command = [sys.executable, str(self.controller), "--input", str(folder / metadata["filename"]),
                   "--output", str(folder / "result"), "--allow-paid"]
        try:
            code = self.runner(command, self.workspace, folder / "execution.log")
            status = _read_json(folder / "result/status.json")
            state = status.get("status")
            if code == 0 and state == "completed" and status.get("final_exported") is True:
                metadata.update(state="completed", returncode=code)
            else:
                metadata.update(state="unsupported" if state == "unsupported" else "failed", returncode=code,
                    error=redact(status.get("message") or "The runner ended without a validated completion report."))
        except Exception as error:
            metadata.update(state="failed", error=redact(f"{type(error).__name__}: {error}"))
            with (folder / "execution.log").open("a", encoding="utf-8") as log:
                log.write("\n" + metadata["error"] + "\n")
        metadata["finished_at"] = _now()
        _write_json(folder / "job.json", metadata)

    def downloadable(self, folder, metadata, controller):
        result = folder / "result"
        allowed = {}
        if metadata.get("state") == "completed" and controller.get("status") == "completed" and controller.get("final_exported") is True:
            manifest = _read_json(result / "manifest.json")
            entries = manifest.get("files", {})
            for relative, details in (entries.items() if isinstance(entries, dict) else ()):
                path = _relative_file(result, relative)
                if path is None:
                    continue
                details = details if isinstance(details, dict) else {}
                expected = details.get("sha256")
                if expected and hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                    continue
                allowed[relative] = (path, redact(details.get("label") or path.name))
        for relative, label in (("report.json", "Validation report"), ("error_report.json", "Failure report"),
                                ("status.json", "Run status"), ("run.log", "Run log")):
            path = _relative_file(result, relative)
            if path is not None:
                allowed.setdefault(relative, (path, label))
        execution = folder / "execution.log"
        if execution.is_file():
            allowed["execution.log"] = (execution, "Process log")
        return allowed

    def job_status(self, identity):
        folder = self._job(identity)
        if folder is None:
            return None
        metadata = _read_json(folder / "job.json")
        controller = _read_json(folder / "result/status.json")
        # A verified controller result survives a UI-server restart. Do not
        # rerun an unknown model job merely to refresh the browser's metadata.
        terminal = controller.get("status")
        if metadata.get("state") in {"queued", "running"} and terminal in TERMINAL and (
                terminal != "completed" or controller.get("final_exported") is True):
            metadata.update(state=terminal, finished_at=controller.get("updated_at") or _now())
            if terminal != "completed":
                metadata["error"] = redact(controller.get("message") or "The workflow did not complete.")
            _write_json(folder / "job.json", metadata)
        state = metadata.get("state", "queued")
        if state == "running":
            state = controller.get("status") if controller.get("status") in ACTIVE else "preparing"
        downloads = self.downloadable(folder, metadata, controller)
        tail = ""
        try:
            with (folder / "execution.log").open("rb") as stream:
                stream.seek(0, 2)
                stream.seek(max(0, stream.tell() - 12_000))
                tail = redact(stream.read().decode("utf-8", errors="replace"))
        except OSError:
            pass
        return dict(job_id=identity, filename=metadata.get("filename"), state=state,
            stage=redact(controller.get("stage") or state),
            message=redact(metadata.get("error") or controller.get("message") or ""),
            updated_at=controller.get("updated_at") or metadata.get("finished_at") or metadata.get("submitted_at"),
            attempt=controller.get("attempt"), log_tail=tail,
            downloads=[dict(label=label, path=relative,
                href=f"/api/jobs/{identity}/download/{quote(relative, safe='/')}") for relative, (_, label) in downloads.items()])


class UploadServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, address, state):
        self.state = state
        super().__init__(address, UploadHandler)


def create_server(state, port):
    try:
        return UploadServer(("127.0.0.1", port), state)
    except OSError as error:
        if port and (error.errno == errno.EADDRINUSE or getattr(error, "winerror", None) == 10048):
            return UploadServer(("127.0.0.1", 0), state)
        raise


def open_browser_for(server):
    return webbrowser.open(f"http://127.0.0.1:{server.server_port}", new=2)


class UploadHandler(BaseHTTPRequestHandler):
    server_version = "RiskScribeLocal/1.0"

    def log_message(self, format, *args):
        # URLs contain only generated IDs and allowlisted artifact names.
        sys.stderr.write(redact(format % args) + "\n")

    def _send(self, status, data, content_type="application/json; charset=utf-8", *, filename=None):
        if not isinstance(data, bytes):
            data = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'")
        if filename:
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(filename)}")
        self.end_headers()
        self.wfile.write(data)

    def _local_request(self):
        host = urlsplit("//" + self.headers.get("Host", "")).hostname
        if host not in {"127.0.0.1", "localhost", "::1"}:
            self._send(HTTPStatus.FORBIDDEN, dict(error="This service accepts local requests only."))
            return False
        origin = self.headers.get("Origin")
        if origin:
            source = urlsplit(origin)
            if source.hostname not in {"127.0.0.1", "localhost", "::1"} or source.port != self.server.server_port:
                self._send(HTTPStatus.FORBIDDEN, dict(error="Cross-origin uploads are not allowed."))
                return False
        return True

    def do_GET(self):
        if not self._local_request():
            return
        path = urlsplit(self.path).path
        if path in {"/", "/index.html"}:
            return self._send(200, (HERE / "web/index.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/api/health":
            return self._send(200, dict(status="ready", api_key_configured=api_key_configured(),
                runner_available=self.server.state.controller.is_file(), max_upload_bytes=MAX_UPLOAD_BYTES))
        match = re.fullmatch(r"/api/jobs/([a-f0-9]{32})", path)
        if match:
            status = self.server.state.job_status(match[1])
            return self._send(200 if status else 404, status or dict(error="Job not found."))
        match = re.fullmatch(r"/api/jobs/([a-f0-9]{32})/download/(.+)", path)
        if match:
            folder = self.server.state._job(match[1])
            if folder is not None:
                metadata = _read_json(folder / "job.json")
                controller = _read_json(folder / "result/status.json")
                allowed = self.server.state.downloadable(folder, metadata, controller)
                relative = unquote(match[2])
                entry = allowed.get(relative)
                if entry:
                    file = entry[0]
                    data = file.read_bytes()
                    if file.suffix.lower() == ".log":
                        data = redact(data.decode("utf-8", errors="replace")).encode("utf-8")
                    return self._send(200, data, mimetypes.guess_type(file.name)[0] or "application/octet-stream", filename=file.name)
            return self._send(404, dict(error="Artifact not found or not available for this job."))
        self._send(404, dict(error="Not found."))

    def do_POST(self):
        if not self._local_request():
            return
        if urlsplit(self.path).path != "/api/jobs":
            return self._send(404, dict(error="Not found."))
        if self.headers.get("Content-Type", "").split(";", 1)[0] != "application/octet-stream":
            return self._send(415, dict(error="Send the selected file as application/octet-stream."))
        try:
            size = int(self.headers.get("Content-Length", "-1"))
            if size <= 0:
                return self._send(400, dict(error="The uploaded file is empty or has no length."))
            if size > MAX_UPLOAD_BYTES:
                return self._send(413, dict(error="The upload exceeds the 64 MiB limit."))
            filename = _filename(self.headers.get("X-Filename", ""))
            source = self.rfile.read(size)
            if len(source) != size:
                return self._send(400, dict(error="The upload was incomplete."))
            identity = self.server.state.create_job(filename, source)
            self._send(202, dict(job_id=identity, status_url=f"/api/jobs/{identity}"))
        except ValueError as error:
            self._send(400, dict(error=redact(error)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--jobs", type=Path, default=WORKSPACE / "engine/outputs/automatic_decoration_jobs")
    parser.add_argument("--open-browser", action="store_true", help="Open the upload page after the local server starts.")
    args = parser.parse_args()
    state = AppState(args.jobs)
    server = create_server(state, args.port)
    print(f"RiskScribe upload page: http://127.0.0.1:{server.server_port}", flush=True)
    browser_timer = None
    if args.open_browser:
        browser_timer = threading.Timer(.2, open_browser_for, args=(server,))
        browser_timer.daemon = True
        browser_timer.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if browser_timer is not None:
            browser_timer.cancel()
        server.server_close()
        state.close()


if __name__ == "__main__":
    main()
