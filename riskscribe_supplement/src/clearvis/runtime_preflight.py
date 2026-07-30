"""Runtime and Docker-data preflight for reproducible ClearVis jobs."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
from pathlib import Path
from typing import Any

from .paths import REPOSITORY_ROOT


DATA_MANIFEST_PATH = REPOSITORY_ROOT / "docker" / "data_manifest.json"


def load_nearest_env(start_dir: Path = REPOSITORY_ROOT) -> Path | None:
    """Load the nearest `.env` without overriding explicit process values."""

    candidates = [start_dir / ".env"]
    candidates.extend(parent / ".env" for parent in start_dir.parents)
    for env_path in candidates:
        if not env_path.exists():
            continue
        for line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            os.environ.setdefault(
                key.strip(),
                value.strip().strip('"').strip("'"),
            )
        return env_path
    return None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_data_manifest() -> dict[str, Any]:
    if not DATA_MANIFEST_PATH.exists():
        return {}
    return json.loads(DATA_MANIFEST_PATH.read_text(encoding="utf-8"))


def database_report(
    *,
    host: str | None = None,
    port: str | int | None = None,
    database: str | None = None,
    user: str | None = None,
    password: str | None = None,
    allow_fallback: bool = True,
) -> dict[str, Any]:
    """Connect to the configured Postgres service and verify its FLAI data."""

    load_nearest_env()
    settings = {
        "host": str(host or os.getenv("POSTGRES_HOST", "localhost")),
        "port": str(port or os.getenv("POSTGRES_PORT", "5432")),
        "database": str(database or os.getenv("POSTGRES_DB", "ciroh")),
        "user": str(user or os.getenv("POSTGRES_USER", "postgres")),
        "password": str(
            password
            if password is not None
            else os.getenv("POSTGRES_PASSWORD", "postgres")
        ),
    }
    requested_settings = {
        key: value for key, value in settings.items() if key != "password"
    }
    manifest = load_data_manifest()
    expected_counts = {
        str(name).lower(): int(count)
        for name, count in (manifest.get("tables") or {}).items()
    }

    try:
        import psycopg2
        from psycopg2 import sql
    except ImportError as exc:
        return {
            "status": "package_missing",
            "ready": False,
            "requested_connection": requested_settings,
            "error": f"{type(exc).__name__}: {exc}",
        }

    connection_candidates = [
        (
            settings["host"],
            settings["port"],
            settings["database"],
        )
    ]
    if allow_fallback:
        host_candidates = [
            (settings["host"], settings["port"]),
            ("localhost", settings["port"]),
            ("127.0.0.1", settings["port"]),
            ("localhost", "5432"),
            ("127.0.0.1", "5432"),
            ("localhost", "5433"),
            ("127.0.0.1", "5433"),
        ]
        database_candidates = [
            settings["database"],
            "ciroh",
            "flood_data",
        ]
        connection_candidates = [
            (candidate_host, candidate_port, candidate_database)
            for candidate_database in dict.fromkeys(database_candidates)
            for candidate_host, candidate_port in dict.fromkeys(
                host_candidates
            )
        ]

    conn = None
    selected_connection: dict[str, str] | None = None
    last_error: Exception | None = None
    for candidate_host, candidate_port, candidate_database in (
        connection_candidates
    ):
        try:
            conn = psycopg2.connect(
                host=candidate_host,
                port=candidate_port,
                dbname=candidate_database,
                user=settings["user"],
                password=settings["password"],
                connect_timeout=5,
            )
            selected_connection = {
                "host": candidate_host,
                "port": candidate_port,
                "database": candidate_database,
                "user": settings["user"],
            }
            break
        except Exception as exc:
            last_error = exc
    if conn is None:
        return {
            "status": "connection_error",
            "ready": False,
            "requested_connection": requested_settings,
            "error": (
                f"{type(last_error).__name__}: {last_error}"
                if last_error
                else "No Postgres connection candidate was available."
            ),
        }

    try:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT lower(table_name)
                FROM information_schema.tables
                WHERE table_schema = 'flai'
                  AND table_type = 'BASE TABLE'
                ORDER BY lower(table_name);
                """
            )
            available_tables = [str(row[0]) for row in cursor.fetchall()]
            counts: dict[str, int] = {}
            for table_name in sorted(
                set(available_tables).intersection(expected_counts)
            ):
                cursor.execute(
                    sql.SQL("SELECT count(*) FROM flai.{}").format(
                        sql.Identifier(table_name)
                    )
                )
                counts[table_name] = int(cursor.fetchone()[0])
    except Exception as exc:
        return {
            "status": "query_error",
            "ready": False,
            "connection": selected_connection,
            "requested_connection": requested_settings,
            "error": f"{type(exc).__name__}: {exc}",
        }
    finally:
        conn.close()

    missing_tables = sorted(set(expected_counts) - set(available_tables))
    empty_tables = sorted(
        name for name, count in counts.items() if count <= 0
    )
    mismatched_counts = {
        name: {
            "expected": expected_counts[name],
            "actual": counts.get(name),
        }
        for name in sorted(expected_counts)
        if counts.get(name) != expected_counts[name]
    }
    ready = not missing_tables and not empty_tables
    return {
        "status": "ready" if ready else "incomplete",
        "ready": ready,
        "snapshot_id": manifest.get("snapshot_id"),
        "snapshot_match": ready and not mismatched_counts,
        "connection": selected_connection,
        "requested_connection": requested_settings,
        "table_counts": counts,
        "missing_tables": missing_tables,
        "empty_tables": empty_tables,
        "count_differences": mismatched_counts,
    }


def model_credentials_report(review_mode: str) -> dict[str, Any]:
    load_nearest_env()
    required = ["OPENAI_API_KEY"]
    if review_mode in {"review-only", "review-and-revise"}:
        required.extend(["GEMINI_API_KEY", "CLAUDE_API_KEY"])
    present = {
        name: bool(os.getenv(name))
        for name in (
            "OPENAI_API_KEY",
            "GEMINI_API_KEY",
            "CLAUDE_API_KEY",
            "GOOGLE_API",
        )
    }
    missing = [name for name in required if not present[name]]
    return {
        "ready": not missing,
        "required": required,
        "present": present,
        "missing": missing,
    }


def seed_report() -> dict[str, Any]:
    manifest = load_data_manifest()
    seed_file = REPOSITORY_ROOT / "docker" / str(
        manifest.get("seed_file") or "init/10_flai_seed.sql"
    )
    expected_hash = str(manifest.get("seed_sha256") or "").lower()
    actual_hash = sha256_file(seed_file) if seed_file.exists() else None
    return {
        "ready": bool(
            seed_file.exists()
            and expected_hash
            and actual_hash == expected_hash
        ),
        "snapshot_id": manifest.get("snapshot_id"),
        "seed_file": seed_file.relative_to(REPOSITORY_ROOT).as_posix(),
        "expected_sha256": expected_hash or None,
        "actual_sha256": actual_hash,
    }


def build_runtime_preflight(
    *,
    review_mode: str,
    retrieve_data: bool = True,
    check_seed: bool = True,
    database_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    credentials = model_credentials_report(review_mode)
    database = (
        database_report(**(database_overrides or {}))
        if retrieve_data
        else {
            "status": "skipped",
            "ready": True,
            "reason": "retrieve_data is false",
        }
    )
    seed = (
        seed_report()
        if check_seed
        else {"ready": True, "status": "not_checked"}
    )
    ready = bool(credentials["ready"] and database["ready"] and seed["ready"])
    return {
        "status": "ready" if ready else "not_ready",
        "ready": ready,
        "python": {
            "version": sys.version.split()[0],
            "executable": sys.executable,
            "platform": platform.platform(),
        },
        "review_mode": review_mode,
        "credentials": credentials,
        "database": database,
        "bundled_seed": seed,
    }


def require_runtime(report: dict[str, Any]) -> None:
    if report.get("ready"):
        return
    problems: list[str] = []
    missing_keys = (report.get("credentials") or {}).get("missing") or []
    if missing_keys:
        problems.append("missing credentials: " + ", ".join(missing_keys))
    database = report.get("database") or {}
    if not database.get("ready"):
        problems.append(
            "Docker data unavailable: "
            + str(database.get("error") or database.get("status"))
        )
    seed = report.get("bundled_seed") or {}
    if not seed.get("ready"):
        problems.append("bundled Docker seed checksum failed")
    raise RuntimeError("; ".join(problems) or "runtime preflight failed")
