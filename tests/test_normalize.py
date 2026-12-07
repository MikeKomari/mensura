import pytest

from mensura.scorers import normalize as n
from mensura.scorers.normalize import NormalizeError


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.234.567,89", 1234567.89),
        ("1.234.567", 1234567.0),
        ("1.234", 1234.0),  # ambiguous: Indonesian reading is thousands
        ("12,5", 12.5),
        ("0,75", 0.75),
        ("1,5 juta", 1_500_000.0),
        ("2 jt", 2_000_000.0),
        ("750 rb", 750_000.0),
        ("3,2 miliar", 3_200_000_000.0),
        ("-1.000,50", -1000.5),
        ("(1.000)", -1000.0),
        ("１.０００", 1000.0),  # full-width digits
        (42, 42.0),
    ],
)
def test_number_id(text: object, expected: float) -> None:
    assert n.number_id(text) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1,234,567.89", 1234567.89),
        ("1,234", 1234.0),
        ("1.5", 1.5),
        ("1.234", 1.234),  # ambiguous: English reading is a decimal point
        ("12", 12.0),
    ],
)
def test_number_english(text: str, expected: float) -> None:
    assert n.number(text) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Rp 1.234.567,00", 1234567.0),
        ("Rp1.234.567,00", 1234567.0),
        ("Rp. 50.000,-", 50000.0),
        ("IDR 1.500.000", 1500000.0),
        ("rp 1,5 juta", 1500000.0),
        ("Rp 2.000", 2000.0),
        ("-Rp 10.000", -10000.0),
        (1234567, 1234567.0),
    ],
)
def test_currency_id(text: object, expected: float) -> None:
    assert n.currency_id(text) == pytest.approx(expected)


@pytest.mark.parametrize("bad", ["abc", "Rp", "1.2.3,4,5", "", None, True, "12 zorks"])
def test_numbers_reject_garbage(bad: object) -> None:
    with pytest.raises(NormalizeError):
        n.currency_id(bad)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2024-03-01", "2024-03-01"),
        ("2024-03-01T10:00:00Z", "2024-03-01"),
        ("01/03/2024", "2024-03-01"),  # day first
        ("1-3-24", "2024-03-01"),
        ("01.03.2024", "2024-03-01"),
        ("1 Maret 2024", "2024-03-01"),
        ("Senin, 1 Maret 2024", "2024-03-01"),
        ("17 Agustus 1945", "1945-08-17"),
        ("01 Mar 2024", "2024-03-01"),
        ("5 Mei 2023", "2023-05-05"),
        ("25 Des 2024", "2024-12-25"),
        ("March 1, 2024", "2024-03-01"),
        ("1 Nopember 2020", "2020-11-01"),
    ],
)
def test_date(text: str, expected: str) -> None:
    assert n.date_iso(text) == expected


@pytest.mark.parametrize("bad", ["31/02/2024", "1 Foo 2024", "yesterday", "2024/13/01"])
def test_date_rejects_invalid(bad: str) -> None:
    with pytest.raises(NormalizeError):
        n.date_iso(bad)


def test_text_normalizers() -> None:
    assert n.collapse_whitespace("  a \n\t b  ") == "a b"
    assert n.casefold("STRASSE") == "strasse"
    assert n.unicode_nfkc("ﬁle") == "file"
    assert n.strip_accents("café") == "cafe"
    assert n.apply(["unicode", "collapse_whitespace", "casefold"], " Ａ  B ") == "a b"
