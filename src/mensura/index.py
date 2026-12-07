"""SQLite run index for the UI (ADR 0006). Built in Phase 5."""

from __future__ import annotations

from pathlib import Path


def refresh_index(state_dir: Path, records: Path) -> None:
    """Rebuild or update the index from run files and records. No-op until Phase 5."""
