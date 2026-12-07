"""Personal-data detectors for Indonesian and English text. Local only: no network, no models.

Each detector returns spans. Overlaps are resolved by priority (keyword-anchored detectors
first, because the keyword makes them more certain), then by length.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

PII_TYPES = ("EMAIL", "NPWP", "ACCOUNT", "NIK", "CARD", "PHONE", "PERSON")


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    kind: str
    value: str

    @property
    def canonical(self) -> str:
        """The form used to give the same value the same placeholder everywhere."""
        if self.kind == "EMAIL":
            return self.value.casefold()
        if self.kind == "PERSON":
            return " ".join(self.value.casefold().split())
        digits = re.sub(r"\D", "", self.value)
        if self.kind == "PHONE":
            if digits.startswith("0"):
                digits = "62" + digits[1:]
            return digits
        return digits


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


# --- email ----------------------------------------------------------------------------------

_EMAIL = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"
)


def find_emails(text: str) -> Iterable[Span]:
    for m in _EMAIL.finditer(text):
        yield Span(m.start(), m.end(), "EMAIL", m.group())


# --- phone ----------------------------------------------------------------------------------
# Mobile: 08xx / +628xx / 628xx, 10-13 digits in total in the 0-prefixed form.
# Landline: (021) 5551234, 021-5551234, +62 21 5551234.
_SEP = r"[\s.\-]?"
_PHONE = re.compile(
    r"(?<![\w+])(?:"
    r"(?:\+62|62|0)" + _SEP + r"8\d{1,2}" + _SEP + r"\d{3,4}" + _SEP + r"\d{2,5}"
    r"|(?:\+62" + _SEP + r"|\(0|0)[2-7]\d{1,2}\)?" + _SEP + r"\d{3,4}" + _SEP + r"?\d{3,4}"
    r")(?![\w])"
)


def find_phones(text: str) -> Iterable[Span]:
    for m in _PHONE.finditer(text):
        digits = _digits(m.group())
        local = "0" + digits[2:] if digits.startswith("62") else digits
        if 9 <= len(local) <= 13:
            yield Span(m.start(), m.end(), "PHONE", m.group())


# --- NIK ------------------------------------------------------------------------------------
# 16 digits: province (2), regency (2), district (2), birth day (+40 for women), month, year (2),
# serial (4). Province codes per Kemendagri.
_PROVINCES = {
    *range(11, 20),
    21,
    *range(31, 37),
    *range(51, 54),
    *range(61, 66),
    *range(71, 77),
    81,
    82,
    *range(91, 97),
}
_NIK = re.compile(
    r"(?<![\d\w])(?:\d{16}|\d{4}([\s.\-])\d{4}\1\d{4}\1\d{4}|\d{6}([\s.\-])\d{6}\2\d{4})(?![\d\w])"
)


def plausible_nik(digits: str) -> bool:
    if len(digits) != 16 or int(digits[:2]) not in _PROVINCES:
        return False
    day, month = int(digits[6:8]), int(digits[8:10])
    return (1 <= day <= 31 or 41 <= day <= 71) and 1 <= month <= 12 and digits[12:] != "0000"


def find_niks(text: str) -> Iterable[Span]:
    for m in _NIK.finditer(text):
        if plausible_nik(_digits(m.group())):
            yield Span(m.start(), m.end(), "NIK", m.group())


# --- NPWP -----------------------------------------------------------------------------------
_NPWP_FORMATTED = re.compile(r"(?<!\d)\d{2}\.\d{3}\.\d{3}\.\d-\d{3}\.\d{3}(?!\d)")
_NPWP_KEYWORD = re.compile(r"\bnpwp\b[^\d\n]{0,25}(\d[\d.\-\s]{13,22}\d)", re.IGNORECASE)


def find_npwps(text: str) -> Iterable[Span]:
    for m in _NPWP_FORMATTED.finditer(text):
        yield Span(m.start(), m.end(), "NPWP", m.group())
    for m in _NPWP_KEYWORD.finditer(text):
        if len(_digits(m.group(1))) in (15, 16):
            yield Span(m.start(1), m.end(1), "NPWP", m.group(1))


# --- bank account ---------------------------------------------------------------------------
_ACCOUNT = re.compile(
    r"(?:\bno\.?\s*rek(?:ening)?\b|\bnorek\b|\brekening\b|\brek\.?|\baccount(?:\s+(?:no\.?|number))?\b"
    r"|\bacc(?:t)?\.?\b|\ba/c\b|\bvirtual account\b|\bVA\b)"
    r"[^\d\n]{0,25}?(\d[\d\-\s]{8,20}\d)(?!\d)",
    re.IGNORECASE,
)


def find_accounts(text: str) -> Iterable[Span]:
    for m in _ACCOUNT.finditer(text):
        n = len(_digits(m.group(1)))
        if 10 <= n <= 16:
            yield Span(m.start(1), m.end(1), "ACCOUNT", m.group(1))


# --- payment card ---------------------------------------------------------------------------
_CARD = re.compile(r"(?<![\d\w+])(?:\d[\s\-]?){12,18}\d(?![\d\w])")


def luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def find_cards(text: str) -> Iterable[Span]:
    for m in _CARD.finditer(text):
        digits = _digits(m.group())
        looks_like_phone = digits.startswith("628") and len(digits) <= 14
        if (
            13 <= len(digits) <= 19
            and digits[0] in "3456"
            and not looks_like_phone
            and luhn(digits)
        ):
            yield Span(m.start(), m.end(), "CARD", m.group())


# --- names (heuristic) ----------------------------------------------------------------------
# Only names introduced by a title, "atas nama" or a sign-off ("Thanks, ...") are found. Real NER is an optional hook:
# accepting missed bare names because no Indonesian NER model was evaluated for v1 (TSD Q2);
# the review report lists capitalised words after greetings for a person to check.
_TITLE = (
    r"(?:Bapak|Bpk\.?|Pak|Ibu|Bu|Sdr\.?|Sdri\.?|Saudara|Saudari|Mas|Mbak|Kak|Tn\.?|Ny\.?|Nn\.?"
    r"|Mr\.?|Mrs\.?|Ms\.?|Miss|Dr\.?|a\.?/?n\.?|atas nama|nama saya|my name is|nama"
    r"|(?:Thanks|Thank you|Regards|Best regards|Cheers|Salam|Terima kasih|Hormat saya|Wassalam),)"
)
_NAME_WORD = r"[A-Z][a-z'\u2019]+(?:-[A-Z][a-z'\u2019]+)?"
_PERSON = re.compile(
    r"(?:(?<=\s)|^|(?<=[(\"'\u201c]))"
    + _TITLE
    + r"[:\s]+("
    + _NAME_WORD
    + r"(?:\s+"
    + _NAME_WORD
    + r"){0,3})",
)
_NOT_NAMES = {
    "Saya",
    "Kami",
    "Terima",
    "Kasih",
    "Mohon",
    "Tolong",
    "Bank",
    "Kartu",
    "Rekening",
    "Yang",
    "The",
    "Please",
    "Thank",
    "Thanks",
    "Card",
    "Account",
    "Hari",
    "Ini",
    "Sudah",
    "Belum",
    "Bisa",
}


def find_persons(text: str) -> Iterable[Span]:
    for m in _PERSON.finditer(text):
        words = m.group(1).split()
        while words and words[-1] in _NOT_NAMES:
            words.pop()
        if not words or words[0] in _NOT_NAMES:
            continue
        name = " ".join(words)
        start = m.start(1)
        yield Span(start, start + len(name), "PERSON", name)


Detector = Callable[[str], Iterable[Span]]

DETECTORS: tuple[tuple[str, Detector], ...] = (
    ("EMAIL", find_emails),
    ("NPWP", find_npwps),
    ("ACCOUNT", find_accounts),
    ("NIK", find_niks),
    ("CARD", find_cards),
    ("PHONE", find_phones),
    ("PERSON", find_persons),
)


def detect(text: str, extra: Iterable[Detector] = ()) -> list[Span]:
    """All non-overlapping spans, earlier detectors winning ties (see module docstring)."""
    found: list[tuple[int, Span]] = []
    for priority, (_, fn) in enumerate(DETECTORS):
        found += [(priority, s) for s in fn(text)]
    found += [(len(DETECTORS), s) for fn in extra for s in fn(text)]
    found.sort(key=lambda ps: (ps[0], -(ps[1].end - ps[1].start), ps[1].start))
    chosen: list[Span] = []
    for _, span in found:
        if all(span.end <= c.start or span.start >= c.end for c in chosen):
            chosen.append(span)
    return sorted(chosen, key=lambda s: s.start)


_LEFTOVER = re.compile(r"(?<![\w\[])\d(?:[\d\s.\-]{6,}\d)(?![\w\]])|@")


def leftovers(text: str) -> list[str]:
    """Things a person should look at: long digit runs (8+ digits) or a stray '@'."""
    out = []
    for m in _LEFTOVER.finditer(text):
        if m.group() == "@" or len(_digits(m.group())) >= 8:
            out.append(m.group())
    return out
