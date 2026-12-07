from pathlib import Path

import pytest

from mensura.targets.config import HttpTarget, PythonTarget, ShellTarget, TargetError, load_target


def write(tmp_path: Path, text: str) -> Path:
    file = tmp_path / "target.yaml"
    file.write_text(text)
    return file


def test_python_target_and_fingerprint_follows_files(tmp_path: Path) -> None:
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("v1")
    file = write(
        tmp_path,
        "name: demo\nversion: v1\nkind: python\nfingerprint_files: [prompt.txt]\n"
        "python: {callable: 'examples.demo:run'}\nparams: {model: m}\n",
    )
    target, fp1 = load_target(file, root=tmp_path)
    assert isinstance(target, PythonTarget)
    assert target.params == {"model": "m"}
    prompt.write_text("v2")
    _, fp2 = load_target(file, root=tmp_path)
    assert fp1 != fp2


def test_http_target(tmp_path: Path) -> None:
    file = write(
        tmp_path,
        "name: scriba\nversion: '3'\nkind: http\n"
        "http:\n  url: http://127.0.0.1:8000/extract\n"
        "  headers_from_env: {Authorization: SCRIBA_TOKEN}\n"
        "  body: {document: $.input.text}\n"
        "  response: {output: $.result, input_tokens: $.usage.in}\n",
    )
    target, _ = load_target(file)
    assert isinstance(target, HttpTarget)
    assert target.http.method == "POST"


def test_shell_target(tmp_path: Path) -> None:
    file = write(tmp_path, "name: s\nversion: '1'\nkind: shell\nshell: {argv: [python, x.py]}\n")
    target, _ = load_target(file)
    assert isinstance(target, ShellTarget)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            "name: a\nversion: '1'\nkind: http\nhttp: {url: 'http://x', headers: {Authorization: k}}\n",
            "headers_from_env",
        ),
        ("name: a\nversion: '1'\nkind: http\nhttp: {url: 'ftp://x'}\n", "http://"),
        ("name: a\nversion: '1'\nkind: python\npython: {callable: 'no_colon'}\n", "callable"),
        ("name: a\nversion: '1'\nkind: shell\nshell: {argv: []}\n", "argv"),
        ("name: a\nkind: python\npython: {callable: 'a:b'}\n", "version"),
        (
            "name: a\nversion: '1'\nkind: python\npython: {callable: 'a:b'}\nfingerprint_files: [missing.txt]\n",
            "not found",
        ),
    ],
)
def test_invalid_targets(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(TargetError, match=message):
        load_target(write(tmp_path, text), root=tmp_path)
