"""Measure detector recall on a labelled set (one JSON object per line: text, pii, keep)."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from pydantic import BaseModel

from mensura.anonymize.engine import Mapping, anonymize_text


class TypeRecall(BaseModel):
    kind: str
    total: int
    masked: int
    """The value no longer appears in the output."""
    typed: int
    """Masked, and a placeholder of the right type appears."""

    @property
    def recall(self) -> float:
        return self.masked / self.total if self.total else 1.0


class RecallReport(BaseModel):
    records: int
    by_type: list[TypeRecall]
    kept: int
    keep_total: int
    """Non-personal strings (amounts, dates, codes) that must survive unchanged."""
    misses: list[dict[str, str]]


def measure_recall(path: str | Path) -> RecallReport:
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    kept = keep_total = 0
    misses: list[dict[str, str]] = []
    rows = [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    for row in rows:
        out = anonymize_text(row["text"], Mapping())
        for item in row["pii"]:
            key = item["type"] + (f" ({item['note']})" if item.get("note") else "")
            c = counts[key]
            c[0] += 1
            if item["value"] not in out:
                c[1] += 1
                c[2] += f"[{item['type']}_" in out
            else:
                misses.append({"id": row["id"], "type": key, "value": item["value"], "output": out})
        for s in row.get("keep", []):
            if s in row["text"]:
                keep_total += 1
                kept += s in out
    by_type = [
        TypeRecall(kind=k, total=v[0], masked=v[1], typed=v[2]) for k, v in sorted(counts.items())
    ]
    return RecallReport(
        records=len(rows), by_type=by_type, kept=kept, keep_total=keep_total, misses=misses
    )
