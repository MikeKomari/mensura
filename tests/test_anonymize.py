"""Anonymizer: recall on the synthetic PII set, placeholder consistency, no false positives."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mensura.anonymize import Mapping, anonymize_file, anonymize_text, detect
from mensura.anonymize.detectors import luhn, plausible_nik
from mensura.anonymize.recall import measure_recall
from mensura.cli import app

SYNTHETIC = Path(__file__).parent / "data" / "pii_synthetic.jsonl"


def test_recall_on_synthetic_set() -> None:
    report = measure_recall(SYNTHETIC)
    by = {t.kind: t for t in report.by_type}
    for kind in (
        "EMAIL",
        "PHONE",
        "NIK",
        "NPWP",
        "ACCOUNT",
        "CARD",
        "PERSON (titled)",
        "PERSON (sign-off)",
    ):
        assert by[kind].recall >= 0.95, (kind, by[kind])
        assert by[kind].typed == by[kind].masked, kind  # caught under the right type
    # Known gap, documented: names with no title or sign-off are not detected without NER.
    assert by["PERSON (bare)"].recall == 0.0
    assert report.kept == report.keep_total  # amounts, dates and codes survive


def test_same_value_same_placeholder_across_formats() -> None:
    m = Mapping()
    a = anonymize_text("HP 0812-3456-7890, email Siti@Contoh.example", m)
    b = anonymize_text("WA +62 812 3456 7890 / siti@contoh.example", m)
    assert a == "HP [PHONE_1], email [EMAIL_1]"
    assert b == "WA [PHONE_1] / [EMAIL_1]"
    assert anonymize_text("HP 0813-0000-1111", m) == "HP [PHONE_2]"


def test_names_keep_placeholder_across_titles() -> None:
    m = Mapping()
    out = anonymize_text("Transfer a/n Budi Santoso. Pak Budi Santoso sudah konfirmasi.", m)
    assert out == "Transfer a/n [PERSON_1]. Pak [PERSON_1] sudah konfirmasi."


def test_mapping_file_keeps_placeholders_stable_between_runs(tmp_path: Path) -> None:
    mapping = tmp_path / "map.json"
    src1, src2 = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    src1.write_text(json.dumps({"input": {"message": "email budi@example.com"}}) + "\n")
    src2.write_text(
        json.dumps({"input": {"message": "dari budi@example.com dan ani@example.com"}}) + "\n"
    )
    anonymize_file(src1, tmp_path / "a.out.jsonl", Mapping(mapping))
    anonymize_file(src2, tmp_path / "b.out.jsonl", Mapping(mapping))
    out = json.loads((tmp_path / "b.out.jsonl").read_text())
    assert out == {"input": {"message": "dari [EMAIL_1] dan [EMAIL_2]"}}


@pytest.mark.parametrize(
    "text",
    [
        "Tagihan Rp 1.500.000 tanggal 12-03-2024",
        "order #12345678 pukul 14.30",
        "IDR 2.500,00 dan 3 hari kerja",
        "Kartu tiba dalam 7-10 hari, kode HEMAT41",
    ],
)
def test_no_false_positives(text: str) -> None:
    assert anonymize_text(text, Mapping()) == text


def test_nik_structure_and_luhn() -> None:
    assert plausible_nik("3201234508900001")
    assert not plausible_nik("9901234508900001")  # no province 99
    assert not plausible_nik("3201234513900001")  # month 13
    assert not plausible_nik("3201237208900001")  # day 72
    assert not plausible_nik("3201234508900000")  # serial 0000
    assert luhn("4111111111111111") and not luhn("4111111111111112")
    assert [s.kind for s in detect("NIK 3201 2345 0890 0001")] == ["NIK"]


def test_jsonl_keys_kept_and_long_numbers_flagged(tmp_path: Path) -> None:
    src = tmp_path / "in.jsonl"
    src.write_text(
        json.dumps({"id": "c1", "input": {"msg": "ref 9988776655443", "cif": 12345678901}}) + "\n"
    )
    review = anonymize_file(src, tmp_path / "out.jsonl", Mapping())
    assert {x[2] for x in review.leftovers} == {"9988776655443", "12345678901"}
    assert json.loads((tmp_path / "out.jsonl").read_text())["id"] == "c1"


def test_refuses_to_overwrite_input(tmp_path: Path) -> None:
    src = tmp_path / "in.jsonl"
    src.write_text("{}\n")
    with pytest.raises(ValueError, match="overwrite"):
        anonymize_file(src, src, Mapping())


def test_cli_exit_codes_and_local_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    Path("clean.jsonl").write_text(json.dumps({"m": "Ibu Siti Rahmawati, 0812-3456-7890"}) + "\n")
    result = CliRunner().invoke(app, ["anonymize", "clean.jsonl", "--out", "suite/cases.jsonl"])
    assert result.exit_code == 0, result.output
    assert "PERSON 1" in result.stdout and "PHONE 1" in result.stdout
    assert "Siti" not in Path("suite/cases.jsonl").read_text()
    assert Path(".mensura/anonymize/mapping.json").is_file()
    review = next(Path(".mensura/anonymize").glob("review-*.md")).read_text()
    assert "Contains real personal data" in review

    Path("odd.jsonl").write_text(json.dumps({"m": "kode 99887766554433"}) + "\n")
    assert (
        CliRunner().invoke(app, ["anonymize", "odd.jsonl", "--out", "odd.out.jsonl"]).exit_code == 1
    )
    assert (
        CliRunner().invoke(app, ["anonymize", "missing.jsonl", "--out", "x.jsonl"]).exit_code == 2
    )
