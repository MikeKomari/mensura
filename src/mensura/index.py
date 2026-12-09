"""SQLite run index for the UI (ADR 0006). Derived from files; safe to delete at any time.

The index is rebuilt in one transaction whenever any source file changed (by path, size and
modification time). At the scale of one team's runs this costs milliseconds and keeps the
code simple: there is no incremental update path to get wrong. The gate never reads it.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

INDEX_SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, suite_name TEXT, suite_hash TEXT, target_name TEXT, target_version TEXT,
  target_fingerprint TEXT, status TEXT, started_at TEXT, finished_at TEXT, repeats INTEGER,
  cost_usd REAL, error_count INTEGER, results_path TEXT);
CREATE TABLE IF NOT EXISTS comparisons (
  comparison_id TEXT PRIMARY KEY, suite_name TEXT, baseline_run_id TEXT, candidate_run_id TEXT,
  verdict TEXT, verdict_reason TEXT, primary_metric TEXT, mean_diff REAL, ci_low REAL, ci_high REAL,
  tolerance REAL, created_at TEXT, report_dir TEXT);
CREATE TABLE IF NOT EXISTS noise_measurements (
  noise_id TEXT PRIMARY KEY, suite_name TEXT, target_name TEXT, run_a_id TEXT, run_b_id TEXT,
  suite_hash TEXT, target_fingerprint TEXT, mean_diff REAL, ci_low REAL, ci_high REAL,
  confidence REAL, created_at TEXT);
CREATE TABLE IF NOT EXISTS calibrations (
  calibration_id TEXT PRIMARY KEY, suite_name TEXT, rubric_id TEXT, suite_hash TEXT,
  judge_model TEXT, rubric_hash TEXT, label_count INTEGER, agreement REAL, kappa REAL,
  passed INTEGER, created_at TEXT);
"""


def _sources(state_dir: Path, records: Path) -> list[Path]:
    files = [
        *(state_dir / "runs").glob("*/manifest.json"),
        *(state_dir / "comparisons").glob("*/report.json"),
        *(records / "noise").glob("*/*.json"),
        *(records / "calibration").glob("*/*.json"),
    ]
    return sorted(files)


def _signature(files: list[Path]) -> str:
    h = hashlib.sha256(str(INDEX_SCHEMA_VERSION).encode())
    for f in files:
        st = f.stat()
        h.update(f"{f}:{st.st_size}:{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def index_path(state_dir: Path) -> Path:
    return state_dir / "index.sqlite"


def connect(state_dir: Path) -> sqlite3.Connection:
    state_dir.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(index_path(state_dir))
    db.row_factory = sqlite3.Row
    db.executescript(_SCHEMA)
    return db


def _load(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return (
            None  # a half-written or corrupt file is skipped, not fatal: the index is a convenience
        )
    return data if isinstance(data, dict) else None


def refresh_index(state_dir: Path, records: Path) -> bool:
    """Rebuild the index if any source file changed. Returns True when it rebuilt."""
    files = _sources(Path(state_dir), Path(records))
    signature = _signature(files)
    db = connect(Path(state_dir))
    try:
        row = db.execute("SELECT value FROM meta WHERE key = 'signature'").fetchone()
        if row is not None and row["value"] == signature:
            return False
        with db:
            for table in ("runs", "comparisons", "noise_measurements", "calibrations"):
                db.execute(f"DELETE FROM {table}")
            for f in files:
                data = _load(f)
                if data is None:
                    continue
                kind = (
                    f.relative_to(Path(state_dir)).parts[0]
                    if f.is_relative_to(Path(state_dir))
                    else f.parent.parent.name
                )
                if kind == "runs":
                    _insert_run(db, data, f)
                elif kind == "comparisons":
                    _insert_comparison(db, data, f)
                elif kind == "noise":
                    _insert_noise(db, data)
                elif kind == "calibration":
                    _insert_calibration(db, data)
            db.execute("INSERT OR REPLACE INTO meta VALUES ('signature', ?)", (signature,))
        return True
    finally:
        db.close()


def _insert_run(db: sqlite3.Connection, m: dict[str, Any], path: Path) -> None:
    totals = m.get("totals") or {}
    cost = totals.get("run_cost_usd") if totals.get("cost_reported_calls") else None
    db.execute(
        "INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            m.get("run_id"),
            m.get("suite_name"),
            m.get("suite_hash"),
            m.get("target_name"),
            m.get("target_version"),
            m.get("target_fingerprint"),
            m.get("status"),
            m.get("started_at"),
            m.get("finished_at"),
            m.get("repeats"),
            cost,
            totals.get("errors", 0),
            str(path.parent / "results.jsonl"),
        ),
    )


def _insert_comparison(db: sqlite3.Connection, r: dict[str, Any], path: Path) -> None:
    d = r.get("difference") or {}
    db.execute(
        "INSERT OR REPLACE INTO comparisons VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            r.get("comparison_id"),
            r.get("suite_name"),
            (r.get("baseline") or {}).get("run_id"),
            (r.get("candidate") or {}).get("run_id"),
            r.get("verdict"),
            r.get("headline"),
            r.get("primary_metric"),
            d.get("mean"),
            d.get("low"),
            d.get("high"),
            r.get("tolerance"),
            r.get("created_at"),
            str(path.parent),
        ),
    )


def _insert_noise(db: sqlite3.Connection, n: dict[str, Any]) -> None:
    d = n.get("difference") or {}
    db.execute(
        "INSERT OR REPLACE INTO noise_measurements VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            n.get("noise_id"),
            n.get("suite_name"),
            n.get("target_name"),
            n.get("run_a"),
            n.get("run_b"),
            n.get("suite_hash"),
            n.get("target_fingerprint"),
            d.get("mean"),
            d.get("low"),
            d.get("high"),
            d.get("confidence"),
            n.get("created_at"),
        ),
    )


def _insert_calibration(db: sqlite3.Connection, c: dict[str, Any]) -> None:
    db.execute(
        "INSERT OR REPLACE INTO calibrations VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            c.get("calibration_id"),
            c.get("suite_name"),
            c.get("rubric_id"),
            c.get("suite_hash"),
            c.get("judge_model"),
            c.get("rubric_hash"),
            c.get("label_count"),
            c.get("agreement"),
            c.get("kappa"),
            int(bool(c.get("passed"))),
            c.get("created_at"),
        ),
    )
