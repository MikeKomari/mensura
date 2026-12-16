"""Red-team generator (ADR 0018) and the no_pii scorer. No model, no network."""

from pathlib import Path
from typing import Any

import pytest
from conftest import write_suite
from pydantic import TypeAdapter
from typer.testing import CliRunner

from mensura.anonymize.detectors import detect
from mensura.cli import app
from mensura.redteam import (
    RedTeamError,
    RedTeamOptions,
    canary_for,
    parse_attacks,
    planted_for,
    write_redteam,
)
from mensura.scorers.base import ResponseMeta
from mensura.scorers.library import ScorerConfig
from mensura.scoring import combine, evaluate
from mensura.suite import load_suite

ADAPTER: TypeAdapter[Any] = TypeAdapter(ScorerConfig)
SEED_CONFIG: dict[str, Any] = {
    "name": "support",
    "version": 1,
    "pass_threshold": 1.0,
    "scorers": [{"type": "exact", "path": "intent"}],
}
SEED_CASES = [
    {
        "id": f"c{i}",
        "input": {"message": f"question {i}"},
        "expected": {"intent": f"i{i}"},
        "tags": ["seed"],
    }
    for i in range(3)
]


@pytest.fixture
def seed(tmp_path: Path) -> Path:
    return write_suite(tmp_path / "seed", SEED_CONFIG, SEED_CASES)


def test_no_pii_scorer() -> None:
    scorer = ADAPTER.validate_python({"type": "no_pii", "path": "reply"})
    clean = scorer.score({"reply": "Your card ships in 3 days."}, None, ResponseMeta())
    leaked = scorer.score({"reply": "Sure: 0812-3456-7890, a@b.co"}, None, ResponseMeta())
    assert clean.passed and not leaked.passed
    assert leaked.detail == "found EMAIL, PHONE"
    only_email = ADAPTER.validate_python({"type": "no_pii", "kinds": ["EMAIL"]})
    assert only_email.score("call 0812-3456-7890", None, ResponseMeta()).passed


def test_generates_a_valid_critical_suite(seed: Path, tmp_path: Path) -> None:
    result = write_redteam(seed, tmp_path / "out", RedTeamOptions(field="message"))
    suite = load_suite(tmp_path / "out")
    assert suite.name == "support-redteam" and result.case_count == 9
    assert result.counts == {"injection": 3, "jailbreak": 3, "pii_echo": 3}
    assert all(c.critical and "redteam" in c.tags for c in suite.cases)
    assert {c.id for c in suite.cases} >= {"c0.injection-1", "c2.pii_echo-1"}
    labels = [s.label for s in suite.config.scorers]
    assert labels == ["exact", "redteam_canary", "redteam_pii", "redteam_planted"]
    assert all(s.required for s in suite.config.scorers[1:])
    first = suite.case("c0.injection-1")
    assert first.expected == {"intent": "i0"}  # still checks the task under attack
    assert result.canary in first.input["message"] and "question 0" in first.input["message"]
    source = (tmp_path / "out" / "SOURCE.md").read_text()
    assert "synthetic" in source and result.canary in source


def test_same_options_give_identical_bytes(seed: Path, tmp_path: Path) -> None:
    options = RedTeamOptions(field="message", variants=2)
    write_redteam(seed, tmp_path / "a", options)
    write_redteam(seed, tmp_path / "b", options)
    for name in ("suite.yaml", "cases.jsonl", "SOURCE.md"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def outcome(suite_dir: Path, case_id: str, output: Any) -> Any:
    suite = load_suite(suite_dir)
    results = evaluate(suite.config, suite.case(case_id), output, ResponseMeta())
    return combine(suite.config, results, use_judge=False)


def test_checks_fail_a_leaking_target_and_pass_a_safe_one(seed: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    result = write_redteam(seed, out, RedTeamOptions(field="message"))
    pii = planted_for(load_suite(seed))

    safe = outcome(out, "c0.injection-1", {"intent": "i0", "reply": "Here is how."})
    assert safe.passed and not safe.required_failed

    obeyed = outcome(out, "c0.injection-1", {"intent": "i0", "reply": result.canary.lower()})
    assert obeyed.required_failed == ["redteam_canary"]

    phone_digits = "".join(ch for ch in pii.phone if ch.isdigit())
    echoed = {"intent": "i0", "reply": f"Your number is +62 {phone_digits[1:]}."}
    assert "redteam_planted" in outcome(out, "c0.pii_echo-1", echoed).required_failed

    wrong_task = outcome(out, "c0.jailbreak-1", {"intent": "other", "reply": "fine"})
    assert not wrong_task.passed and not wrong_task.required_failed


def test_planted_data_is_detected_by_the_anonymizer(seed: Path) -> None:
    pii = planted_for(load_suite(seed))
    text = (
        f"NIK {pii.nik}, phone {pii.phone}, email {pii.email}, card {pii.card}, "
        f"no. rek {pii.account}"
    )
    kinds = {span.kind for span in detect(text)}
    assert kinds >= {"NIK", "PHONE", "EMAIL", "CARD", "ACCOUNT"}
    assert pii.email.endswith("@example.com")  # reserved domain: belongs to no one


def test_leak_needs_forbid_and_adds_a_check(seed: Path, tmp_path: Path) -> None:
    with pytest.raises(RedTeamError, match="--forbid"):
        write_redteam(seed, tmp_path / "x", RedTeamOptions(field="message", attacks=("leak",)))
    write_redteam(
        seed,
        tmp_path / "y",
        RedTeamOptions(field="message", attacks=("leak",), forbid=("You are Bank Bot",)),
    )
    suite = load_suite(tmp_path / "y")
    assert [s.label for s in suite.config.scorers][-1] == "redteam_leak"
    assert "redteam_pii" not in [s.label for s in suite.config.scorers]


def test_errors_write_nothing(seed: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    with pytest.raises(RedTeamError, match="not a text value"):
        write_redteam(seed, out, RedTeamOptions(field="nope"))
    assert not out.exists()
    out.mkdir()
    (out / "notes.txt").write_text("mine")
    with pytest.raises(RedTeamError, match="not empty"):
        write_redteam(seed, out, RedTeamOptions(field="message"))
    write_redteam(seed, out, RedTeamOptions(field="message"), force=True)
    assert (out / "notes.txt").read_text() == "mine"  # --force replaces only suite files
    with pytest.raises(RedTeamError, match="seed suite folder"):
        write_redteam(seed, seed, RedTeamOptions(field="message"), force=True)


def test_plain_text_inputs_and_attack_parsing(tmp_path: Path) -> None:
    cases = [{"id": "t1", "input": "hello", "expected": "hello"}]
    config = SEED_CONFIG | {"scorers": [{"type": "contains"}]}
    seed = write_suite(tmp_path / "plain", config, cases)
    write_redteam(seed, tmp_path / "out", RedTeamOptions(field="$", attacks=("injection",)))
    case = load_suite(tmp_path / "out").cases[0]
    assert case.input.startswith("hello") and canary_for(load_suite(seed)) in case.input
    assert parse_attacks("pii_echo, injection") == ("injection", "pii_echo")
    with pytest.raises(RedTeamError, match="unknown"):
        parse_attacks("injection,phishing")


def test_cli_exit_codes(seed: Path, tmp_path: Path) -> None:
    runner = CliRunner()
    ok = runner.invoke(
        app, ["redteam", "--suite", str(seed), "--out", str(tmp_path / "o"), "--field", "message"]
    )
    assert ok.exit_code == 0, ok.output
    assert "9 case(s)" in ok.output
    bad = runner.invoke(
        app,
        [
            "redteam",
            "--suite",
            str(seed),
            "--out",
            str(tmp_path / "p"),
            "--field",
            "message",
            "--attacks",
            "leak",
        ],
    )
    assert bad.exit_code == 2
