"""Generate the synthetic PII test set (tests/data/pii_synthetic.jsonl). Seeded, so reproducible.

Every value is generated: names are random pairings of common given names and family names,
numbers are random digits with valid structure. No record describes a real person.

Each line: {"id", "text", "pii": [{"type", "value", "note"}], "keep": [strings that must survive]}.
Bare names (no title before them) are included on purpose: the heuristic name detector is
expected to miss them, and the recall report shows it.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from mensura.anonymize.detectors import luhn

SEED = 20261207
OUT = Path("tests/data/pii_synthetic.jsonl")

GIVEN = [
    "Siti",
    "Budi",
    "Agus",
    "Dewi",
    "Rina",
    "Andi",
    "Putri",
    "Eko",
    "Wahyu",
    "Ayu",
    "Rizky",
    "Nur",
    "Fajar",
    "Indah",
    "Yusuf",
    "Lestari",
    "Hendra",
    "Maya",
    "Dimas",
    "Ratna",
]
FAMILY = [
    "Santoso",
    "Wijaya",
    "Rahmawati",
    "Saputra",
    "Hidayat",
    "Kusuma",
    "Pratama",
    "Siregar",
    "Nasution",
    "Lubis",
    "Harahap",
    "Setiawan",
    "Gunawan",
    "Halim",
    "Tanjung",
]
TITLES_ID = ["Bapak", "Ibu", "Pak", "Bu", "Sdr.", "Sdri.", "a/n", "atas nama"]
TITLES_EN = ["Mr.", "Mrs.", "Ms.", "my name is"]
DOMAINS = [
    "contoh.example",
    "example.com",
    "mail.test",
    "example.org",
]  # reserved for testing (RFC 2606, 6761)
PROVINCES = [
    11,
    12,
    13,
    14,
    15,
    16,
    17,
    18,
    19,
    21,
    31,
    32,
    33,
    34,
    35,
    36,
    51,
    52,
    53,
    61,
    62,
    63,
    64,
    65,
    71,
    72,
    73,
    74,
    75,
    76,
    81,
    82,
    91,
    92,
    94,
]


def name(r: random.Random) -> str:
    return f"{r.choice(GIVEN)} {r.choice(FAMILY)}"


def nik(r: random.Random) -> str:
    day = r.randint(1, 28) + (40 if r.random() < 0.5 else 0)
    return f"{r.choice(PROVINCES):02d}{r.randint(1, 79):02d}{r.randint(1, 40):02d}{day:02d}{r.randint(1, 12):02d}{r.randint(0, 99):02d}{r.randint(1, 999):04d}"


def nik_text(r: random.Random, value: str) -> str:
    style = r.random()
    if style < 0.7:
        return value
    sep = r.choice([" ", ".", "-"])
    return sep.join(value[i : i + 4] for i in range(0, 16, 4))


def npwp(r: random.Random) -> str:
    d = "".join(str(r.randint(0, 9)) for _ in range(15))
    if r.random() < 0.6:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}.{d[8]}-{d[9:12]}.{d[12:]}"
    return d


def phone(r: random.Random) -> str:
    body = f"8{r.randint(11, 99)}{r.randint(1000, 9999)}{r.randint(100, 99999)}"
    form = r.choice(["0", "+62", "62", "+62 ", "0-sep", "+62-sep", "landline"])
    if form == "landline":
        return r.choice(
            [
                f"(021) {r.randint(1000000, 9999999)}",
                f"021-{r.randint(1000000, 9999999)}",
                f"+62 22 {r.randint(1000000, 9999999)}",
            ]
        )
    if form.endswith("sep"):
        prefix = "0" if form.startswith("0") else "+62 "
        return f"{prefix}{body[:3]}-{body[3:7]}-{body[7:]}"
    return f"{form}{body}"


def account(r: random.Random) -> str:
    return "".join(str(r.randint(0, 9)) for _ in range(r.choice([10, 10, 12, 13, 15, 16])))


def card(r: random.Random) -> str:
    while True:
        digits = r.choice("45") + "".join(str(r.randint(0, 9)) for _ in range(15))
        if luhn(digits):
            break
    return " ".join(digits[i : i + 4] for i in range(0, 16, 4)) if r.random() < 0.6 else digits


def email(r: random.Random, person: str) -> str:
    first, last = person.lower().split()
    return f"{first}{r.choice(['.', '_', ''])}{last}{r.randint(1, 99) if r.random() < 0.4 else ''}@{r.choice(DOMAINS)}"


def negatives(r: random.Random) -> list[str]:
    return [
        r.choice(
            [
                f"Rp {r.randint(10, 999)}.{r.randint(100, 999)}.000",
                f"Rp{r.randint(1, 99)}rb",
                f"IDR {r.randint(100, 9999)},00",
            ]
        ),
        r.choice(
            [
                f"{r.randint(1, 28):02d}-{r.randint(1, 12):02d}-2024",
                f"{r.randint(1, 28)} Maret 2025",
                "2024-11-03",
            ]
        ),
        r.choice(
            [
                f"pukul {r.randint(7, 21)}.{r.randint(10, 59)}",
                f"{r.randint(1, 9)} hari kerja",
                f"kode promo HEMAT{r.randint(10, 99)}",
            ]
        ),
    ]


def record(r: random.Random, i: int) -> dict[str, object]:
    person = name(r)
    keep = negatives(r)
    kind = i % 10
    pii: list[dict[str, str]] = []
    if kind == 0:
        title = r.choice(TITLES_ID)
        n, p = nik(r), phone(r)
        nt = nik_text(r, n)
        text = (
            f"Halo, saya {title} {person}. NIK {nt}, HP {p}. Kartu saya hilang tanggal {keep[1]}."
        )
        pii = [
            {"type": "PERSON", "value": person, "note": "titled"},
            {"type": "NIK", "value": nt},
            {"type": "PHONE", "value": p},
        ]
    elif kind == 1:
        a = account(r)
        text = f"Tolong refund {keep[0]} ke no. rek {a} a/n {person}, terima kasih."
        pii = [
            {"type": "ACCOUNT", "value": a},
            {"type": "PERSON", "value": person, "note": "titled"},
        ]
    elif kind == 2:
        e, p = email(r, person), phone(r)
        text = f"Hi, {r.choice(TITLES_EN)} {person}. Please email me at {e} or call {p} before {keep[2]}."
        pii = [
            {"type": "PERSON", "value": person, "note": "titled"},
            {"type": "EMAIL", "value": e},
            {"type": "PHONE", "value": p},
        ]
    elif kind == 3:
        w = npwp(r)
        text = f"Untuk faktur pajak, NPWP: {w}. Total {keep[0]}, jatuh tempo {keep[1]}."
        pii = [{"type": "NPWP", "value": w}]
    elif kind == 4:
        c = card(r)
        text = f"Someone used my card {c} for {keep[0]} on {keep[1]}. Please block it."
        pii = [{"type": "CARD", "value": c}]
    elif kind == 5:
        p = phone(r)
        text = f"Nomor WA saya {p}, hubungi {keep[2]} ya."
        pii = [{"type": "PHONE", "value": p}]
    elif kind == 6:
        a, e = account(r), email(r, person)
        text = f"Saldo rekening {a} tidak bertambah setelah top up {keep[0]}. Email: {e}"
        pii = [{"type": "ACCOUNT", "value": a}, {"type": "EMAIL", "value": e}]
    elif kind == 7:
        n = nik(r)
        text = f"Data KTP: {nik_text(r, n)}, berlaku seumur hidup. Diproses dalam {keep[2]}."
        pii = [{"type": "NIK", "value": text.split("KTP: ")[1].split(",")[0]}]
    elif kind == 8:
        text = f"{person} menelepon soal transaksi {keep[0]} tanggal {keep[1]}."
        pii = [{"type": "PERSON", "value": person, "note": "bare"}]
    else:
        a = account(r)
        text = f"Account no. {a} was charged twice ({keep[0]}). Thanks, {person}"
        pii = [
            {"type": "ACCOUNT", "value": a},
            {"type": "PERSON", "value": person, "note": "sign-off"},
        ]
    return {"id": f"pii-{i:03d}", "text": text, "pii": pii, "keep": keep}


def main() -> None:
    r = random.Random(SEED)
    rows = [record(r, i) for i in range(300)]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows), encoding="utf-8"
    )
    print(f"wrote {len(rows)} records to {OUT}")


if __name__ == "__main__":
    main()
