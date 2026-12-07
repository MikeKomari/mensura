"""Build suites/banking77-intents/cases.jsonl from the Banking77 test split.

Reproducible: the source file is checked against a pinned SHA-256, and cases are picked
with a fixed seed. Run:  uv run python scripts/build_banking77_suite.py [path/to/test.csv]
Without a path it downloads the file from the dataset's GitHub repository.

Dataset: Banking77, Casanueva et al. (2020), PolyAI. Licence: CC BY 4.0.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sys
import urllib.request
from pathlib import Path

import numpy as np

SOURCE_URL = (
    "https://raw.githubusercontent.com/PolyAI-LDN/task-specific-datasets/master/banking_data/test.csv"
)
SOURCE_SHA256 = "d12d6e3bc4c3103966ae786dc435913c0c563dfa328f5a3646d0e62cfeeb474d"
SEED = 77
PER_INTENT = 5

# Ten intents chosen to include near neighbours (so the task is not trivial) and two
# security intents, which are the critical cases: misrouting them delays blocking a card.
INTENTS: dict[str, str] = {
    "card_arrival": "card-delivery",
    "card_delivery_estimate": "card-delivery",
    "lost_or_stolen_card": "security",
    "compromised_card": "security",
    "card_not_working": "card-problems",
    "declined_card_payment": "card-problems",
    "pending_card_payment": "payments",
    "card_payment_fee_charged": "payments",
    "exchange_rate": "money-movement",
    "top_up_failed": "money-movement",
}
CRITICAL = {"lost_or_stolen_card", "compromised_card"}
OUT = Path(__file__).resolve().parents[1] / "suites" / "banking77-intents" / "cases.jsonl"


def read_source(path: str | None) -> bytes:
    if path:
        return Path(path).read_bytes()
    with urllib.request.urlopen(SOURCE_URL, timeout=60) as response:  # noqa: S310 - fixed https URL
        data: bytes = response.read()
        return data


def main() -> int:
    data = read_source(sys.argv[1] if len(sys.argv) > 1 else None)
    digest = hashlib.sha256(data).hexdigest()
    if digest != SOURCE_SHA256:
        print(f"source checksum mismatch: {digest} != {SOURCE_SHA256}", file=sys.stderr)
        return 2
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8"))))
    rng = np.random.default_rng(SEED)
    lines: list[str] = []
    for intent, group in INTENTS.items():
        texts = sorted({r["text"].strip() for r in rows if r["category"] == intent})
        picked = sorted(rng.choice(len(texts), size=PER_INTENT, replace=False).tolist())
        for n, index in enumerate(picked, start=1):
            case = {
                "id": f"{intent.replace('_', '-')}-{n}",
                "input": {"message": texts[index]},
                "expected": {"intent": intent},
                "tags": [group, intent],
                "critical": intent in CRITICAL,
            }
            lines.append(json.dumps(case, ensure_ascii=False))
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {len(lines)} cases to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
