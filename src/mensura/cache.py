"""Response cache (ADR 0004): SQLite, keyed by a hash of everything that shapes a response."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mensura.targets.runtime import TargetResponse, Usage

CACHE_SCHEMA_VERSION = 1


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def cache_key(
    *,
    namespace: str,
    name: str,
    version: str,
    fingerprint: str,
    payload: Any,
    repeat: int,
) -> str:
    """Key = SHA-256 over schema version, namespace (target/judge), identity, payload and repeat."""
    material = canonical(
        {
            "v": CACHE_SCHEMA_VERSION,
            "ns": namespace,
            "name": name,
            "version": version,
            "fingerprint": fingerprint,
            "payload": payload,
            "repeat": repeat,
        }
    )
    return hashlib.sha256(material.encode()).hexdigest()


class ResponseCache:
    """Successful responses only; errors are never cached.

    The first stored response for a key wins: a fresh (``--no-cache``) run never replaces it,
    so re-running an unchanged target keeps returning the same results (ADR 0004).
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS responses ("
            " cache_key TEXT PRIMARY KEY, target_name TEXT NOT NULL, output_json TEXT NOT NULL,"
            " usage_json TEXT NOT NULL, latency_ms REAL NOT NULL, created_at TEXT NOT NULL)"
        )
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    def get(self, key: str) -> TargetResponse | None:
        row = self._db.execute(
            "SELECT output_json, usage_json, latency_ms FROM responses WHERE cache_key = ?", (key,)
        ).fetchone()
        if row is None:
            return None
        return TargetResponse(
            output=json.loads(row[0]), usage=Usage(**json.loads(row[1])), latency_ms=row[2]
        )

    def put(self, key: str, target_name: str, response: TargetResponse) -> None:
        self._db.execute(
            "INSERT OR IGNORE INTO responses VALUES (?, ?, ?, ?, ?, ?)",
            (
                key,
                target_name,
                json.dumps(response.output, ensure_ascii=False),
                json.dumps(asdict(response.usage)),
                response.latency_ms,
                datetime.now(UTC).isoformat(),
            ),
        )
        self._db.commit()
