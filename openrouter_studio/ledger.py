from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import data_directory


_LOCK = threading.RLock()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def database_path() -> Path:
    return data_directory() / "jobs.sqlite3"


def canonical_hash(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def _connect() -> sqlite3.Connection:
    path = database_path()
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            local_job_id TEXT PRIMARY KEY,
            media_type TEXT NOT NULL,
            provider_job_id TEXT,
            model_id TEXT NOT NULL,
            request_hash TEXT NOT NULL,
            prompt_hash TEXT NOT NULL,
            request_summary TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            output_path TEXT,
            estimated_cost REAL,
            actual_cost REAL,
            error TEXT
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS jobs_provider_job_id ON jobs(provider_job_id)"
    )
    connection.commit()
    if path.exists():
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return connection


def create_job(
    *,
    media_type: str,
    model_id: str,
    prompt: str,
    request_summary: dict[str, Any],
    request_fingerprint: dict[str, Any],
    estimated_cost: float | None = None,
) -> str:
    local_job_id = str(uuid.uuid4())
    now = utc_now()
    with _LOCK, closing(_connect()) as connection:
        connection.execute(
            """
            INSERT INTO jobs (
                local_job_id, media_type, model_id, request_hash, prompt_hash,
                request_summary, status, created_at, updated_at, estimated_cost
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                local_job_id,
                media_type,
                model_id,
                canonical_hash(request_fingerprint),
                prompt_hash(prompt),
                json.dumps(request_summary, sort_keys=True),
                "prepared",
                now,
                now,
                estimated_cost,
            ),
        )
        connection.commit()
    return local_job_id


def update_job(local_job_id: str, **fields: Any) -> None:
    allowed = {
        "provider_job_id",
        "status",
        "output_path",
        "estimated_cost",
        "actual_cost",
        "error",
    }
    values = {key: value for key, value in fields.items() if key in allowed}
    if not values:
        return
    values["updated_at"] = utc_now()
    assignments = ", ".join(f"{key} = ?" for key in values)
    parameters = list(values.values()) + [local_job_id]
    with _LOCK, closing(_connect()) as connection:
        connection.execute(f"UPDATE jobs SET {assignments} WHERE local_job_id = ?", parameters)
        connection.commit()


def get_job(identifier: str) -> dict[str, Any] | None:
    with _LOCK, closing(_connect()) as connection:
        row = connection.execute(
            "SELECT * FROM jobs WHERE local_job_id = ? OR provider_job_id = ? "
            "ORDER BY updated_at DESC LIMIT 1",
            (identifier, identifier),
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    try:
        result["request_summary"] = json.loads(result["request_summary"])
    except (TypeError, json.JSONDecodeError):
        pass
    return result


def recent_jobs(limit: int = 20) -> list[dict[str, Any]]:
    bounded = max(1, min(int(limit), 100))
    with _LOCK, closing(_connect()) as connection:
        rows = connection.execute(
            "SELECT * FROM jobs ORDER BY updated_at DESC LIMIT ?", (bounded,)
        ).fetchall()
    results: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        try:
            item["request_summary"] = json.loads(item["request_summary"])
        except (TypeError, json.JSONDecodeError):
            pass
        results.append(item)
    return results
