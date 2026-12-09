"""Export a blind labelling sheet (CSV) from one or more runs, for `mensura calibrate`.

Rows are shuffled with a fixed seed and do not say which version produced them, so the
labeller cannot favour one side. Fill in `labeller` and either `verdict` (pass/fail) or
`score` (1-5) on every row, then:

    uv run mensura calibrate --suite suites/<suite> --labels <sheet>.csv

Usage:
    uv run python scripts/export_label_sheet.py --suite suites/banking77-intents \
        --rubric reply-quality --run <run_id>:30 --run <run_id>:30 --out labels/<suite>/sheet.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from pathlib import Path

from mensura.calibrate import CSV_COLUMNS
from mensura.runs import RunStore
from mensura.suite import load_suite

HELP_COLUMNS = ["customer_message", "correct_intent"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", required=True, type=Path)
    parser.add_argument("--rubric", required=True)
    parser.add_argument("--run", action="append", required=True, help="RUN_ID:COUNT")
    parser.add_argument("--state-dir", type=Path, default=Path(".mensura"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()

    suite = load_suite(args.suite)
    cases = {c.id: c for c in suite.cases}
    store = RunStore(args.state_dir)
    rng = random.Random(args.seed)
    rows = []
    for spec in args.run:
        run_id, count = spec.rsplit(":", 1)
        records = [r for r in store.read_results(run_id) if r.repeat == 0 and r.error is None]
        critical = [r for r in records if cases[r.case_id].critical]
        others = [r for r in records if not cases[r.case_id].critical]
        rng.shuffle(others)
        chosen = (critical + others)[: int(count)]  # critical cases first: they matter most
        for r in chosen:
            case = cases[r.case_id]
            rows.append(
                {
                    "customer_message": case.input.get("message", json.dumps(case.input)),
                    "correct_intent": (case.expected or {}).get("intent", ""),
                    "label_id": f"{run_id}:{r.case_id}:{r.repeat}",
                    "suite": suite.name,
                    "rubric": args.rubric,
                    "case_id": r.case_id,
                    "run_id": run_id,
                    "repeat": r.repeat,
                    "output": json.dumps(r.output, ensure_ascii=False),
                    "labeller": "",
                    "verdict": "",
                    "score": "",
                    "note": "",
                }
            )
    rng.shuffle(rows)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=HELP_COLUMNS + CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} rows to {args.out}")


if __name__ == "__main__":
    main()
