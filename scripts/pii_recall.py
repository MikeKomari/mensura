"""Print anonymizer recall on a labelled PII set (default: the synthetic test set)."""

import sys

from mensura.anonymize.recall import measure_recall

path = sys.argv[1] if len(sys.argv) > 1 else "tests/data/pii_synthetic.jsonl"
report = measure_recall(path)
print(f"{report.records} records from {path}")
print("| Type | Found | Recall |\n|---|---|---|")
for t in report.by_type:
    print(f"| {t.kind} | {t.masked}/{t.total} | {t.recall:.0%} |")
print(f"Non-personal strings kept unchanged: {report.kept}/{report.keep_total}")
