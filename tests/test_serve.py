"""The serve API against docs/api/openapi.yaml: reads, the label write, and its guards."""

import base64
import json
import uuid
from pathlib import Path

import pytest
import yaml
from conftest import BASIC_CONFIG, basic_cases, write_suite
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from mensura.cli import app as cli
from mensura.serve.app import Settings, create_app

RUBRIC = "5 = right. 1 = wrong.\nLength is not quality.\n"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    config = {
        **BASIC_CONFIG,
        "name": "basic",
        "judge": {"model": "openai/gpt-x", "path": "label", "rubric_id": "r1"},
    }
    write_suite(tmp_path / "suites" / "basic", config, basic_cases(6, critical=(3,)), rubric=RUBRIC)
    (tmp_path / "gate.yaml").write_text(
        yaml.safe_dump({"tolerance": 0.1, "bootstrap_resamples": 2000, "judge": {"min_labels": 2}})
    )
    (tmp_path / "targets").mkdir()
    base = {
        "name": "fake",
        "version": "1",
        "kind": "python",
        "python": {"callable": "fake_targets:classify"},
    }
    (tmp_path / "targets" / "a.yaml").write_text(yaml.safe_dump(base))
    worse = {**base, "version": "2", "params": {"flip": ["c3"]}}
    (tmp_path / "targets" / "b.yaml").write_text(yaml.safe_dump(worse))
    # The judge is uncalibrated, so the fake provider is never called during compare scoring
    # unless runs need it; give it a deterministic stand-in anyway.
    from fake_provider import FakeProvider

    monkeypatch.setattr(
        "mensura.judge.runtime.NousProvider",
        lambda: FakeProvider(lambda s, u: json.dumps({"score": 5, "reason": "ok"})),
    )
    result = CliRunner().invoke(
        cli,
        [
            "compare",
            "--suite",
            "suites/basic",
            "--baseline",
            "targets/a.yaml",
            "--candidate",
            "targets/b.yaml",
        ],
    )
    assert result.exit_code == 1, result.output  # critical c3 flipped
    return tmp_path


def client(project: Path, **kw: object) -> TestClient:
    settings = Settings(
        state_dir=project / ".mensura",
        records=project / "records",
        suites_dir=project / "suites",
        labels_dir=project / "labels",
        gate_file=project / "gate.yaml",
        **kw,
    )  # type: ignore[arg-type]
    return TestClient(create_app(settings), base_url="http://127.0.0.1:8765")


def test_health_and_listings(project: Path) -> None:
    c = client(project)
    assert c.get("/api/health").json()["status"] == "ok"
    runs = c.get("/api/runs").json()["items"]
    assert len(runs) == 2 and {r["target_version"] for r in runs} == {"1", "2"}
    assert next(r for r in runs if r["target_version"] == "2")["verdict"] == "BLOCKED"
    comps = c.get("/api/comparisons?verdict=BLOCKED").json()["items"]
    assert len(comps) == 1
    detail = c.get(f"/api/comparisons/{comps[0]['comparison_id']}").json()
    assert detail["critical_failures"] == ["c3"] and detail["judge_status"] == "uncalibrated"


def test_cases_filters_and_detail(project: Path) -> None:
    c = client(project)
    cid = c.get("/api/comparisons").json()["items"][0]["comparison_id"]
    worse = c.get(f"/api/comparisons/{cid}/cases?change=worse").json()["items"]
    assert [x["case_id"] for x in worse] == ["c3"]
    assert len(c.get(f"/api/comparisons/{cid}/cases?critical=true").json()["items"]) == 1
    page = c.get(f"/api/comparisons/{cid}/cases?limit=4").json()
    assert len(page["items"]) == 4 and page["next_cursor"] == "4"
    assert len(c.get(f"/api/comparisons/{cid}/cases?limit=4&cursor=4").json()["items"]) == 2
    case = c.get(f"/api/comparisons/{cid}/cases/c3").json()
    assert len(case["baseline"]) == 3 and case["candidate"][0]["scores"]["json_fields"] == 0.0
    assert c.get(f"/api/comparisons/{cid}/cases/nope").status_code == 404
    assert c.get("/api/comparisons/../../etc").status_code == 404


def test_suites_and_noise(project: Path) -> None:
    c = client(project)
    suites = c.get("/api/suites").json()
    assert (
        suites == [suites[0]] and suites[0]["case_count"] == 6 and suites[0]["critical_count"] == 1
    )
    assert len(c.get("/api/suites/basic").json()["cases"]) == 6
    assert c.get("/api/suites/missing").json()["code"] == "not_found"
    assert c.get("/api/noise").json() == []


def _label(c: TestClient, item: dict, verdict: str = "pass", label_id: str | None = None) -> object:
    body = {
        "suite": "basic",
        "rubric": "r1",
        "case_id": item["case_id"],
        "run_id": item["run_id"],
        "repeat": item["repeat"],
        "labeller": "ana",
        "verdict": verdict,
    }
    return c.put(f"/api/labels/{label_id or uuid.uuid4()}", json=body)


def test_labelling_flow_is_idempotent(project: Path) -> None:
    c = client(project)
    queue = c.get("/api/labelling/queue?suite=basic&rubric=r1").json()
    assert queue and not any(i["already_labelled"] for i in queue)
    assert "Length is not quality" in queue[0]["rubric_text"]
    label_id = str(uuid.uuid4())
    assert _label(c, queue[0], label_id=label_id).status_code == 201
    assert _label(c, queue[0], label_id=label_id).status_code == 200  # retried save
    assert _label(c, queue[0], "fail", label_id=label_id).status_code == 409
    after = c.get("/api/labelling/queue?suite=basic&rubric=r1").json()
    assert after[-1]["already_labelled"] and not after[0]["already_labelled"]
    stored = (project / "labels" / "basic" / "r1.jsonl").read_text().splitlines()
    assert len(stored) == 1 and json.loads(stored[0])["output"] == queue[0]["output"]  # snapshot

    cal = c.get("/api/calibration?suite=basic&rubric=r1").json()
    assert cal["status"] == "not_enough_labels" and cal["label_count"] == 1
    _label(c, queue[1])
    assert c.get("/api/calibration?suite=basic&rubric=r1").json()["status"] == "stale"


def test_label_validation(project: Path) -> None:
    c = client(project)
    item = c.get("/api/labelling/queue?suite=basic&rubric=r1").json()[0]
    assert c.put("/api/labels/not-a-uuid", json={}).status_code == 400
    body = {
        "suite": "basic",
        "rubric": "r1",
        "case_id": item["case_id"],
        "run_id": item["run_id"],
        "repeat": item["repeat"],
        "labeller": "ana",
        "verdict": "pass",
        "score": 4,
    }
    assert c.put(f"/api/labels/{uuid.uuid4()}", json=body).status_code == 400  # both set
    body |= {"score": None, "run_id": "missing"}
    assert c.put(f"/api/labels/{uuid.uuid4()}", json=body).status_code == 400
    r = c.put(
        f"/api/labels/{uuid.uuid4()}", content="suite=basic", headers={"content-type": "text/plain"}
    )
    assert r.status_code == 400 and r.json()["code"] == "bad_content_type"


def test_guards_host_origin_and_password(project: Path) -> None:
    c = client(project)
    assert (
        c.get("/api/health", headers={"host": "evil.example"}).status_code == 400
    )  # DNS rebinding
    item = c.get("/api/labelling/queue?suite=basic&rubric=r1").json()[0]
    body = {
        "suite": "basic",
        "rubric": "r1",
        "case_id": item["case_id"],
        "run_id": item["run_id"],
        "repeat": item["repeat"],
        "labeller": "ana",
        "verdict": "pass",
    }
    r = c.put(f"/api/labels/{uuid.uuid4()}", json=body, headers={"origin": "http://evil.example"})
    assert r.status_code == 403
    assert c.get("/api/health").headers["x-frame-options"] == "DENY"

    locked = client(project, password="s3cret")
    assert locked.get("/api/health").status_code == 401
    good = base64.b64encode(b"any:s3cret").decode()
    bad = base64.b64encode(b"any:nope").decode()
    assert locked.get("/api/health", headers={"authorization": f"Basic {good}"}).status_code == 200
    assert locked.get("/api/health", headers={"authorization": f"Basic {bad}"}).status_code == 401
    assert locked.get("/", headers={"authorization": f"Basic {bad}"}).status_code == 401  # UI too


def test_serve_refuses_public_bind_without_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MENSURA_SERVE_PASSWORD", raising=False)
    result = CliRunner().invoke(cli, ["serve", "--host", "0.0.0.0"])
    assert result.exit_code == 2 and "MENSURA_SERVE_PASSWORD" in result.output
