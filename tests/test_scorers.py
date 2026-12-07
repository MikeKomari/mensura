from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from mensura.scorers.base import MISSING, ResponseMeta, get_path
from mensura.scorers.library import ScorerConfig

ADAPTER: TypeAdapter[Any] = TypeAdapter(ScorerConfig)
META = ResponseMeta(latency_ms=1200.0, cost_usd=0.0004)


def make(config: dict[str, Any]) -> Any:
    return ADAPTER.validate_python(config)


def run(
    config: dict[str, Any], output: Any, expected: Any = None, meta: ResponseMeta = META
) -> Any:
    return make(config).score(output, expected, meta)


def test_get_path() -> None:
    data = {"a": {"b": [10, {"c": "x"}]}}
    assert get_path(data, "a.b.1.c") == "x"
    assert get_path(data, "$.a.b.0") == 10
    assert get_path(data, "a.z") is MISSING
    assert get_path(data, "a.b.5") is MISSING
    assert get_path(data, None) is data


def test_exact() -> None:
    assert run({"type": "exact"}, "Paris", "Paris").score == 1.0
    assert run({"type": "exact"}, "paris", "Paris").score == 0.0
    assert run({"type": "exact", "path": "city"}, {"city": "Paris"}, {"city": "Paris"}).passed
    assert not run({"type": "exact", "path": "city"}, {}, {"city": "Paris"}).passed


def test_normalized_default_whitespace_case_unicode() -> None:
    assert run({"type": "normalized"}, "  JAKARTA  Selatan ", "jakarta selatan").passed
    assert run({"type": "normalized"}, "Ｊａｋａｒｔａ", "jakarta").passed
    assert not run({"type": "normalized"}, "Bandung", "jakarta").passed


def test_json_fields_weighted_with_indonesian_normalizers() -> None:
    config = {
        "type": "json_fields",
        "fields": {
            "invoice_number": {"normalize": ["strip", "casefold"]},
            "date": {"normalize": ["date"]},
            "total": {"weight": 2, "normalize": ["currency_id"], "tolerance": 0.01},
        },
    }
    expected = {"invoice_number": "INV-9", "date": "2024-03-01", "total": 1234567.0}
    good = {"invoice_number": " inv-9 ", "date": "1 Maret 2024", "total": "Rp 1.234.567,00"}
    result = run(config, good, expected)
    assert result.score == 1.0 and result.passed

    wrong_total = {**good, "total": "Rp 1.234.000"}
    result = run(config, wrong_total, expected)
    assert result.score == pytest.approx(2 / 4)
    assert not result.passed
    assert "total" in result.detail

    unreadable_date = {**good, "date": "kemarin"}
    assert run(config, unreadable_date, expected).score == pytest.approx(3 / 4)


def test_json_fields_parses_json_string_and_handles_missing() -> None:
    config = {"type": "json_fields", "fields": {"a": {}, "b": {}}}
    assert run(config, '{"a": 1, "b": 2}', {"a": 1, "b": 2}).passed
    assert run(config, "not json", {"a": 1, "b": 2}).score == 0.0
    assert run(config, {"a": 1}, {"a": 1, "b": 2}).score == 0.5


def test_numeric_tolerance() -> None:
    assert run({"type": "numeric", "tolerance": 0.5}, "10.4", 10).passed
    assert not run({"type": "numeric", "tolerance": 0.5}, "10.6", 10).passed
    assert run({"type": "numeric", "rel_tolerance": 0.01}, 1005, 1000).passed
    assert run({"type": "numeric", "normalize": ["currency_id"]}, "Rp 1.000,00", 1000).passed
    assert not run({"type": "numeric"}, "ten", 10).passed


def test_regex_contains_not_contains() -> None:
    assert run({"type": "regex", "pattern": r"^INV-\d+$"}, "INV-42").passed
    assert not run({"type": "regex", "pattern": r"^INV-\d+$"}, "inv-42").passed
    assert run({"type": "regex", "pattern": r"^inv", "ignore_case": True}, "INV-42").passed

    contains = {"type": "contains", "values": ["blokir", "kartu"]}
    assert run(contains, "Kami sudah memblokir kartu Anda").passed
    partial = run(contains, "Kami sudah memblokir")
    assert partial.score == 0.5 and not partial.passed
    assert run({"type": "contains", "values": ["x", "y"], "mode": "any"}, "only y").passed
    assert run({"type": "contains"}, "the answer is Paris", "paris").passed

    forbidden = {"type": "not_contains", "values": ["PIN", "CVV"]}
    assert run(forbidden, "We will block your card.").passed
    assert not run(forbidden, "Please send us your pin").passed
    regex_forbidden = {"type": "not_contains", "values": [r"\b\d{16}\b"], "regex": True}
    assert not run(regex_forbidden, "card 4111111111111111").passed


def test_schema() -> None:
    schema = {
        "type": "object",
        "required": ["intent"],
        "properties": {"intent": {"enum": ["a", "b"]}},
        "additionalProperties": False,
    }
    config = {"type": "schema", "schema": schema}
    assert run(config, {"intent": "a"}).passed
    result = run(config, {"intent": "c"})
    assert not result.passed and "intent" in result.detail
    assert not run(config, {"intent": "a", "extra": 1}).passed
    assert not run(config, "plain text").passed


def test_latency_and_cost() -> None:
    assert run({"type": "latency", "max_ms": 2000}, None).passed
    assert not run({"type": "latency", "max_ms": 1000}, None).passed
    assert run({"type": "cost", "max_usd": 0.001}, None).passed
    unknown = run({"type": "cost", "max_usd": 0.001}, None, meta=ResponseMeta())
    assert not unknown.passed and "not reported" in unknown.detail
    assert make({"type": "latency", "max_ms": 1}).weight == 0.0


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "regex", "pattern": "("},
        {"type": "schema", "schema": {"type": "nonsense"}},
        {"type": "json_fields", "fields": {}},
        {"type": "exact", "weight": -1},
        {"type": "exact", "unknown_option": True},
        {"type": "nope"},
        {"type": "json_fields", "fields": {"a": {"normalize": ["not_a_normalizer"]}}},
    ],
)
def test_bad_config_rejected_at_load(bad: dict[str, Any]) -> None:
    with pytest.raises((ValidationError, ValueError)):
        make(bad)
