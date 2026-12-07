"""Value normalizers used by scorers before comparing output with expected.

Each normalizer takes a value and returns a normalized value, or raises
``NormalizeError`` when the value cannot be read (the scorer then counts a mismatch).

Indonesian conventions are first-class: ``1.234.567,89`` (dot for thousands, comma for
decimals), ``Rp 1.234.567,00``, ``1,5 juta``, and day-first dates such as ``1 Maret 2024``.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from datetime import date
from typing import Any


class NormalizeError(ValueError):
    """The value could not be normalized."""


def _as_text(value: Any) -> str:
    if value is None:
        raise NormalizeError("value is missing")
    return value if isinstance(value, str) else str(value)


def strip(value: Any) -> str:
    return _as_text(value).strip()


def collapse_whitespace(value: Any) -> str:
    return " ".join(_as_text(value).split())


def casefold(value: Any) -> str:
    return _as_text(value).casefold()


def unicode_nfkc(value: Any) -> str:
    """Fold compatibility characters (full-width digits, ligatures, non-breaking spaces)."""
    return unicodedata.normalize("NFKC", _as_text(value))


def strip_accents(value: Any) -> str:
    decomposed = unicodedata.normalize("NFKD", _as_text(value))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


# --- numbers ---------------------------------------------------------------

_SCALE_WORDS: dict[str, float] = {
    "rb": 1e3,
    "ribu": 1e3,
    "k": 1e3,
    "jt": 1e6,
    "juta": 1e6,
    "m": 1e9,
    "miliar": 1e9,
    "milyar": 1e9,
    "t": 1e12,
    "triliun": 1e12,
}

_NUMBER_RE = re.compile(
    r"^(?P<sign>[-+])?(?P<num>\d[\d.,\s]*)(?:\s*(?P<scale>[a-z]+)\.?)?$",
)


def _parse_number(text: str, locale: str) -> float:
    cleaned = unicodedata.normalize("NFKC", text).strip().lower()
    negative = False
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative, cleaned = True, cleaned[1:-1].strip()
    match = _NUMBER_RE.match(cleaned)
    if not match:
        raise NormalizeError(f"not a number: {text!r}")
    scale_word = match.group("scale")
    scale = 1.0
    if scale_word is not None:
        if scale_word not in _SCALE_WORDS:
            raise NormalizeError(f"unknown number suffix {scale_word!r} in {text!r}")
        scale = _SCALE_WORDS[scale_word]
    digits = re.sub(r"\s", "", match.group("num")).rstrip(".,")
    value = float(_resolve_separators(digits, locale, text))
    if match.group("sign") == "-":
        negative = not negative
    return -value * scale if negative else value * scale


def _resolve_separators(digits: str, locale: str, original: str) -> str:
    has_dot, has_comma = "." in digits, "," in digits
    if has_dot and has_comma:
        # The separator that appears last is the decimal separator.
        decimal = "." if digits.rfind(".") > digits.rfind(",") else ","
    elif has_dot or has_comma:
        sep = "." if has_dot else ","
        parts = digits.split(sep)
        grouped = len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3)
        if len(parts) > 2:
            decimal = "," if sep == "." else "."  # repeated separator = thousands
        elif grouped:
            # "1.234" or "1,234": ambiguous; the locale decides.
            decimal = "," if locale == "id" else "."
        else:
            decimal = sep
    else:
        return digits
    thousands = "," if decimal == "." else "."
    groups = digits.split(decimal)
    if len(groups) > 2:
        raise NormalizeError(f"more than one decimal separator in {original!r}")
    integer = groups[0].replace(thousands, "")
    if not integer.isdigit():
        raise NormalizeError(f"not a number: {original!r}")
    return integer if len(groups) == 1 else f"{integer}.{groups[1]}"


def number(value: Any) -> float:
    """Read a number the English way: ambiguous ``1.234`` is 1.234 and ``1,234`` is 1234."""
    if isinstance(value, bool):
        raise NormalizeError("boolean is not a number")
    if isinstance(value, int | float):
        return float(value)
    return _parse_number(_as_text(value), locale="en")


def number_id(value: Any) -> float:
    """Read an Indonesian number: ``1.234.567,89`` -> 1234567.89; ``1,5 juta`` -> 1.5e6."""
    if isinstance(value, bool):
        raise NormalizeError("boolean is not a number")
    if isinstance(value, int | float):
        return float(value)
    return _parse_number(_as_text(value), locale="id")


_CURRENCY_PREFIX = re.compile(r"^\s*(?:rp\.?|idr)\s*", re.IGNORECASE)
_CURRENCY_SUFFIX = re.compile(r"\s*(?:,-|\.-|-)\s*$")


def currency_id(value: Any) -> float:
    """Read rupiah: ``Rp 1.234.567,00``, ``IDR 1.500.000``, ``Rp1,5 juta``, ``Rp 50.000,-``."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    text = unicodedata.normalize("NFKC", _as_text(value)).strip()
    negative = text.startswith("-")
    if negative:
        text = text[1:]
    text = _CURRENCY_SUFFIX.sub("", _CURRENCY_PREFIX.sub("", text))
    amount = number_id(text)
    return -amount if negative else amount


# --- dates -----------------------------------------------------------------

_MONTHS: dict[str, int] = {}
for _num, _names in enumerate(
    [
        ("januari", "january", "jan"),
        ("februari", "february", "feb", "pebruari"),
        ("maret", "march", "mar"),
        ("april", "apr"),
        ("mei", "may"),
        ("juni", "june", "jun"),
        ("juli", "july", "jul"),
        ("agustus", "august", "agu", "agt", "aug"),
        ("september", "sep", "sept"),
        ("oktober", "october", "okt", "oct"),
        ("november", "nopember", "nov", "nop"),
        ("desember", "december", "des", "dec"),
    ],
    start=1,
):
    for _name in _names:
        _MONTHS[_name] = _num

_WEEKDAYS = (
    "senin|selasa|rabu|kamis|jumat|jum'at|sabtu|minggu|ahad|"
    "monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    "mon|tue|wed|thu|fri|sat|sun"
)
_WEEKDAY_PREFIX = re.compile(rf"^(?:{_WEEKDAYS})\s*,?\s*", re.IGNORECASE)
_ISO = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[t ].*)?$")
_NUMERIC_DMY = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})$")
_TEXT_DMY = re.compile(r"^(\d{1,2})\s+([a-z']+)\.?\s+(\d{2}|\d{4})$")
_TEXT_MDY = re.compile(r"^([a-z']+)\.?\s+(\d{1,2}),?\s+(\d{4})$")


def _year(text: str) -> int:
    year = int(text)
    return 2000 + year if len(text) == 2 else year


def _make_date(year: int, month: int, day: int, original: str) -> str:
    try:
        return date(year, month, day).isoformat()
    except ValueError as exc:
        raise NormalizeError(f"not a valid date: {original!r}") from exc


def _month(name: str, original: str) -> int:
    month = _MONTHS.get(name.lower().rstrip("."))
    if month is None:
        raise NormalizeError(f"unknown month {name!r} in {original!r}")
    return month


def date_iso(value: Any) -> str:
    """Read a date and return ``YYYY-MM-DD``. Numeric dates are day-first (Indonesian usage).

    Accepts ``2024-03-01``, ``01/03/2024``, ``1-3-24``, ``1 Maret 2024``, ``Senin, 1 Maret 2024``,
    ``01 Mar 2024`` and ``March 1, 2024``.
    """
    original = _as_text(value)
    text = unicodedata.normalize("NFKC", original).strip().lower()
    text = _WEEKDAY_PREFIX.sub("", text)
    if m := _ISO.match(text):
        return _make_date(int(m.group(1)), int(m.group(2)), int(m.group(3)), original)
    if m := _NUMERIC_DMY.match(text):
        return _make_date(_year(m.group(3)), int(m.group(2)), int(m.group(1)), original)
    if m := _TEXT_DMY.match(text):
        return _make_date(
            _year(m.group(3)), _month(m.group(2), original), int(m.group(1)), original
        )
    if m := _TEXT_MDY.match(text):
        return _make_date(int(m.group(3)), _month(m.group(1), original), int(m.group(2)), original)
    raise NormalizeError(f"not a recognised date: {original!r}")


NORMALIZERS: dict[str, Callable[[Any], Any]] = {
    "strip": strip,
    "collapse_whitespace": collapse_whitespace,
    "casefold": casefold,
    "unicode": unicode_nfkc,
    "strip_accents": strip_accents,
    "number": number,
    "number_id": number_id,
    "currency_id": currency_id,
    "date": date_iso,
}


def apply(names: list[str], value: Any) -> Any:
    """Apply normalizers in order. Raises ``NormalizeError`` if any step cannot read the value."""
    for name in names:
        value = NORMALIZERS[name](value)
    return value
