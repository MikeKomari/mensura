"""FastAPI app implementing docs/api/openapi.yaml.

Security (TSD "Security"):
- bound to 127.0.0.1 by default; any other address requires MENSURA_SERVE_PASSWORD and HTTP
  Basic auth on every request (constant-time comparison);
- the Host header must be one we serve (blocks DNS-rebinding attacks on the label write);
- a request with an Origin header from another site is refused; label writes must be JSON,
  which forces a CORS preflight that this server never approves.
"""

from __future__ import annotations

import base64
import hmac
import json
import threading
import uuid
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from mensura import __version__
from mensura.calibrate import Label, append_label, labels_path, list_calibrations, read_labels
from mensura.gate import GateConfig, load_gate
from mensura.index import connect, refresh_index
from mensura.judge.core import judge_hash
from mensura.runs import RunStore
from mensura.suite import Suite, SuiteError, load_suite


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _error(
    status: int, code: str, message: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status, headers=headers)


class LabelInput(BaseModel):
    suite: str
    rubric: str
    case_id: str
    run_id: str
    repeat: int = Field(ge=0)
    labeller: str = Field(min_length=1, max_length=100)
    verdict: Literal["pass", "fail"] | None = None
    score: int | None = Field(default=None, ge=1, le=5)
    note: str = Field(default="", max_length=1000)


class Settings(BaseModel):
    state_dir: Path = Path(".mensura")
    records: Path = Path("records")
    suites_dir: Path = Path("suites")
    labels_dir: Path = Path("labels")
    gate_file: Path = Path("gate.yaml")
    static_dir: Path | None = None
    password: str | None = None
    allowed_hosts: list[str] = Field(default_factory=lambda: ["127.0.0.1", "localhost"])


def _where(base: str, **filters: str | None) -> tuple[str, tuple[str, ...]]:
    """Append ``AND column = ?`` for each filter that is set. Column names come from code only."""
    sql, params = base + " WHERE 1=1", []
    for column, value in filters.items():
        if value:
            sql += f" AND {column} = ?"
            params.append(value)
    return sql, tuple(params)


def _page(items: list[Any], limit: int, cursor: str | None) -> dict[str, Any]:
    start = int(cursor) if cursor and cursor.isdigit() else 0
    chunk = items[start : start + limit]
    nxt = str(start + limit) if start + limit < len(items) else None
    return {"items": chunk, "next_cursor": nxt}


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(
        title="Mensura serve API",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    store = RunStore(settings.state_dir)
    label_lock = threading.Lock()

    class Guard(BaseHTTPMiddleware):
        async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
            host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]").lower()
            if "*" not in settings.allowed_hosts and host not in settings.allowed_hosts:
                return _error(400, "bad_host", "Host header not served here.")
            origin = request.headers.get("origin")
            if (
                origin
                and urlsplit(origin).netloc.lower() != (request.headers.get("host") or "").lower()
            ):
                return _error(403, "cross_origin", "Requests from other sites are not accepted.")
            if settings.password is not None and not _authorized(request, settings.password):
                return _error(
                    401,
                    "unauthorized",
                    "Password required.",
                    {"WWW-Authenticate": 'Basic realm="mensura"'},
                )
            response = await call_next(request)
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
            if request.url.path.startswith("/api/"):
                response.headers["Cache-Control"] = "no-store"
            return response

    app.add_middleware(Guard)

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return _error(exc.status, exc.code, exc.message)

    # --- helpers --------------------------------------------------------------------------

    def db_rows(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        refresh_index(settings.state_dir, settings.records)
        db = connect(settings.state_dir)
        try:
            return [dict(r) for r in db.execute(sql, params).fetchall()]
        finally:
            db.close()

    def load_report(comparison_id: str) -> dict[str, Any]:
        if "/" in comparison_id or ".." in comparison_id:
            raise ApiError(404, "not_found", "No such comparison.")
        path = settings.state_dir / "comparisons" / comparison_id / "report.json"
        if not path.is_file():
            raise ApiError(404, "not_found", f"No comparison {comparison_id!r}.")
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data

    def suites() -> dict[str, Suite]:
        found: dict[str, Suite] = {}
        for f in sorted(settings.suites_dir.glob("*/suite.yaml")):
            try:
                s = load_suite(f.parent)
            except SuiteError:
                continue  # an invalid suite is shown by the CLI, not hidden behind a 500 here
            found[s.name] = s
        return found

    def suite_or_404(name: str) -> Suite:
        s = suites().get(name)
        if s is None:
            raise ApiError(404, "not_found", f"No suite {name!r}.")
        return s

    def gate() -> GateConfig:
        return (
            load_gate(settings.gate_file)
            if settings.gate_file.is_file()
            else GateConfig(tolerance=0.05)
        )

    def run_summary(row: dict[str, Any]) -> dict[str, Any]:
        verdicts = db_rows(
            "SELECT verdict FROM comparisons WHERE candidate_run_id = ? ORDER BY created_at DESC, comparison_id DESC LIMIT 1",
            (row["run_id"],),
        )
        out = {
            k: row[k]
            for k in (
                "run_id",
                "suite_name",
                "suite_hash",
                "target_name",
                "target_version",
                "status",
                "started_at",
                "finished_at",
                "repeats",
                "cost_usd",
            )
        }
        out["error_count"] = row["error_count"]
        out["verdict"] = verdicts[0]["verdict"] if verdicts else None
        return out

    # --- endpoints ------------------------------------------------------------------------

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/runs")
    def list_runs(
        suite: str | None = None,
        target: str | None = None,
        limit: int = Query(50, ge=1, le=500),
        cursor: str | None = None,
    ) -> dict[str, Any]:
        sql, params = _where("SELECT * FROM runs", suite_name=suite, target_name=target)
        rows = db_rows(sql + " ORDER BY started_at DESC, run_id DESC", params)
        return _page([run_summary(r) for r in rows], limit, cursor)

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        rows = db_rows("SELECT * FROM runs WHERE run_id = ?", (run_id,))
        if not rows:
            raise ApiError(404, "not_found", f"No run {run_id!r}.")
        return run_summary(rows[0])

    @app.get("/api/comparisons")
    def list_comparisons(
        suite: str | None = None,
        verdict: Literal["PASS", "BLOCKED", "ERROR"] | None = None,
        limit: int = Query(50, ge=1, le=500),
        cursor: str | None = None,
    ) -> dict[str, Any]:
        sql, params = _where("SELECT * FROM comparisons", suite_name=suite, verdict=verdict)
        rows = db_rows(sql + " ORDER BY created_at DESC, comparison_id DESC", params)
        items = [
            {
                k: r[k]
                for k in (
                    "comparison_id",
                    "suite_name",
                    "baseline_run_id",
                    "candidate_run_id",
                    "verdict",
                    "created_at",
                )
            }
            | {"verdict_reason": r["verdict_reason"]}
            for r in rows
        ]
        return _page(items, limit, cursor)

    @app.get("/api/comparisons/{comparison_id}")
    def get_comparison(comparison_id: str) -> dict[str, Any]:
        r = load_report(comparison_id)
        noise = r.get("noise_floor")
        return {
            "comparison_id": r["comparison_id"],
            "suite_name": r["suite_name"],
            "baseline_run_id": r["baseline"]["run_id"],
            "candidate_run_id": r["candidate"]["run_id"],
            "verdict": r["verdict"],
            "verdict_reason": r["headline"],
            "created_at": r["created_at"],
            "primary_metric": r["primary_metric"],
            "difference": r.get("difference"),
            "tolerance": r["tolerance"],
            "minimum_detectable_change": r.get("minimum_detectable_change"),
            "noise_floor": noise["difference"] if noise else None,
            "critical_failures": r["critical_failures"],
            "cost_change_pct": r.get("cost_change_pct"),
            "latency_p95_change_pct": r.get("latency_p95_change_pct"),
            "judge_status": r["judge"]["state"],
            "judge_line": r.get("judge_line") or "",
            "warnings": r["warnings"],
            "reasons": [x for x in r["reasons"] if x["severity"] in ("error", "block")],
            "baseline": _side(r["baseline"]),
            "candidate": _side(r["candidate"]),
        }

    @app.get("/api/comparisons/{comparison_id}/cases")
    def list_cases(
        comparison_id: str,
        tag: str | None = None,
        change: Literal["worse", "better", "unchanged"] | None = None,
        critical: bool | None = None,
        limit: int = Query(50, ge=1, le=500),
        cursor: str | None = None,
    ) -> dict[str, Any]:
        rows = [_case_diff(c) for c in load_report(comparison_id)["cases"]]
        if tag:
            rows = [c for c in rows if tag in c["tags"]]
        if change:
            rows = [c for c in rows if c["change"] == change]
        if critical is not None:
            rows = [c for c in rows if c["critical"] == critical]
        return _page(rows, limit, cursor)

    @app.get("/api/comparisons/{comparison_id}/cases/{case_id}")
    def get_case(comparison_id: str, case_id: str) -> dict[str, Any]:
        for c in load_report(comparison_id)["cases"]:
            if c["case_id"] == case_id:
                return _case_diff(c) | {
                    "input": c["input"],
                    "expected": c["expected"],
                    "baseline": [_repeat(v) for v in c["baseline"]],
                    "candidate": [_repeat(v) for v in c["candidate"]],
                }
        raise ApiError(404, "not_found", f"No case {case_id!r} in this comparison.")

    @app.get("/api/suites")
    def list_suites() -> list[dict[str, Any]]:
        return [_suite_summary(s) for s in suites().values()]

    @app.get("/api/suites/{suite_name}")
    def get_suite(suite_name: str) -> dict[str, Any]:
        s = suite_or_404(suite_name)
        return _suite_summary(s) | {
            "description": s.config.description,
            "rubric_id": s.config.judge.rubric_id if s.config.judge else None,
            "cases": [
                {
                    "id": c.id,
                    "input": c.input,
                    "expected": c.expected,
                    "tags": list(c.tags),
                    "critical": c.critical,
                }
                for c in s.cases
            ],
        }

    @app.get("/api/labelling/queue")
    def labelling_queue(
        suite: str, rubric: str, limit: int = Query(50, ge=1, le=500)
    ) -> list[dict[str, Any]]:
        s = suite_or_404(suite)
        if s.config.judge is None or s.config.judge.rubric_id != rubric or s.rubric is None:
            raise ApiError(404, "not_found", f"Suite {suite!r} has no judge rubric {rubric!r}.")
        done = {
            (x.run_id, x.case_id, x.repeat)
            for x in read_labels(labels_path(settings.labels_dir, suite, rubric))
        }
        cases = {c.id: c for c in s.cases}
        runs = db_rows(
            "SELECT run_id FROM runs WHERE suite_name = ? AND suite_hash = ? AND status = 'completed' ORDER BY started_at DESC, run_id DESC",
            (suite, s.suite_hash),
        )
        seen: set[tuple[str, str]] = set()
        todo: list[dict[str, Any]] = []
        labelled: list[dict[str, Any]] = []
        for run in runs:
            for rec in store.read_results(run["run_id"]):
                if rec.error is not None or rec.case_id not in cases:
                    continue
                key = (rec.case_id, json.dumps(rec.output, sort_keys=True))
                if key in seen:
                    continue  # the same output twice teaches the calibration nothing new
                seen.add(key)
                is_done = (run["run_id"], rec.case_id, rec.repeat) in done
                item = {
                    "case_id": rec.case_id,
                    "run_id": run["run_id"],
                    "repeat": rec.repeat,
                    "input": cases[rec.case_id].input,
                    "expected": cases[rec.case_id].expected,
                    "output": rec.output,
                    "rubric_text": s.rubric,
                    "already_labelled": is_done,
                }
                (labelled if is_done else todo).append(item)
        return (todo + labelled)[:limit]

    @app.put("/api/labels/{label_id}")
    async def put_label(label_id: str, request: Request) -> Response:
        try:
            uuid.UUID(label_id)
        except ValueError:
            raise ApiError(400, "bad_label_id", "label_id must be a UUID.") from None
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise ApiError(400, "bad_content_type", "Send the label as application/json.")
        try:
            body = LabelInput.model_validate_json(await request.body())
        except ValidationError as exc:
            raise ApiError(400, "invalid", _first_error(exc)) from None
        s = suite_or_404(body.suite)
        if s.config.judge is None or s.config.judge.rubric_id != body.rubric:
            raise ApiError(
                400, "invalid", f"Suite {body.suite!r} has no judge rubric {body.rubric!r}."
            )
        record = next(
            (
                r
                for r in _safe_results(store, body.run_id)
                if r.case_id == body.case_id and r.repeat == body.repeat
            ),
            None,
        )
        if record is None or record.error is not None:
            raise ApiError(400, "invalid", "No successful output for that run, case and repeat.")
        try:
            label = Label(
                label_id=label_id,
                suite=body.suite,
                rubric=body.rubric,
                case_id=body.case_id,
                run_id=body.run_id,
                repeat=body.repeat,
                output=record.output,
                labeller=body.labeller,
                verdict=body.verdict,
                score=body.score,
                note=body.note,
            )
        except ValidationError as exc:
            raise ApiError(400, "invalid", _first_error(exc)) from None
        with label_lock:
            try:
                stored = append_label(
                    labels_path(settings.labels_dir, body.suite, body.rubric), label
                )
            except ValueError as exc:
                return _error(409, "conflict", str(exc))
        return JSONResponse(
            {"label_id": label_id, "stored": stored}, status_code=201 if stored else 200
        )

    @app.get("/api/calibration")
    def calibration(suite: str, rubric: str) -> dict[str, Any]:
        s = suite_or_404(suite)
        if s.config.judge is None or s.config.judge.rubric_id != rubric or s.rubric is None:
            raise ApiError(404, "not_found", f"Suite {suite!r} has no judge rubric {rubric!r}.")
        t = gate().judge
        count = len(read_labels(labels_path(settings.labels_dir, suite, rubric)))
        out: dict[str, Any] = {
            "label_count": count,
            "minimum_labels": t.min_labels,
            "agreement": None,
            "kappa": None,
            "confusion": None,
            "thresholds": {"agreement": t.min_agreement, "kappa": t.min_kappa},
            "judge_model": s.config.judge.model,
        }
        if count < t.min_labels:
            return out | {"status": "not_enough_labels"}
        current = judge_hash(s.config.judge, s.rubric)
        matching = [
            c
            for c in list_calibrations(settings.records, suite)
            if c.rubric_id == rubric
            and c.suite_hash == s.suite_hash
            and c.rubric_hash == current
            and c.judge_model == s.config.judge.model
            and c.label_count == count
        ]
        if not matching:
            # Labels changed since the last `mensura calibrate`, or it never ran. The server never
            # calls the judge itself; the CLI does, so CI and the UI agree on the same record.
            return out | {"status": "stale"}
        c = matching[-1]
        ok = c.agreement >= t.min_agreement and c.kappa is not None and c.kappa >= t.min_kappa
        return out | {
            "agreement": c.agreement,
            "kappa": c.kappa,
            "confusion": c.confusion,
            "status": "calibrated" if ok else "below_threshold",
        }

    @app.get("/api/noise")
    def noise(suite: str | None = None, target: str | None = None) -> list[dict[str, Any]]:
        sql, params = _where(
            "SELECT * FROM noise_measurements", suite_name=suite, target_name=target
        )
        rows = db_rows(sql + " ORDER BY created_at, noise_id", params)
        return [
            {
                "noise_id": r["noise_id"],
                "suite_name": r["suite_name"],
                "target_name": r["target_name"],
                "created_at": r["created_at"],
                "suite_hash": r["suite_hash"],
                "difference": {
                    "mean": r["mean_diff"],
                    "low": r["ci_low"],
                    "high": r["ci_high"],
                    "confidence": r["confidence"],
                },
            }
            for r in rows
        ]

    @app.api_route("/api/{rest:path}", methods=["GET", "PUT", "POST", "DELETE", "PATCH"])
    def api_not_found(rest: str) -> Response:
        return _error(404, "not_found", "No such endpoint.")

    if settings.static_dir is not None and (settings.static_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="ui")
    else:

        @app.get("/", response_class=HTMLResponse)
        def no_ui() -> str:
            return (
                "<!doctype html><title>Mensura</title><p>The web UI is not built. "
                "Run <code>npm ci &amp;&amp; npm run export</code> in <code>ui/</code>, "
                "then restart <code>mensura serve</code>. The API is at <code>/api/health</code>.</p>"
            )

    return app


def _authorized(request: Request, password: str) -> bool:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("basic "):
        return False
    try:
        decoded = base64.b64decode(header[6:], validate=True).decode()
    except (ValueError, UnicodeDecodeError):
        return False
    _, _, given = decoded.partition(":")
    return hmac.compare_digest(given.encode(), password.encode())


def _first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    where = ".".join(str(x) for x in err.get("loc", ()))
    return f"{where}: {err['msg']}" if where else str(err["msg"])


def _safe_results(store: RunStore, run_id: str) -> list[Any]:
    if "/" in run_id or ".." in run_id:
        return []
    return store.read_results(run_id)


def _side(s: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "run_id",
        "target_name",
        "target_version",
        "mean_score",
        "pass_rate",
        "errors",
        "mean_cost_per_call_usd",
        "latency_p95_ms",
        "models",
    )
    return {k: s.get(k) for k in keys}


def _case_diff(c: dict[str, Any]) -> dict[str, Any]:
    d = c.get("difference")
    change = "unchanged" if d is None or abs(d) < 1e-12 else ("worse" if d < 0 else "better")
    return {
        "case_id": c["case_id"],
        "tags": c["tags"],
        "critical": c["critical"],
        "baseline_score": c["baseline_score"],
        "candidate_score": c["candidate_score"],
        "difference": d,
        "candidate_repeats_failed": c["candidate_failed_repeats"],
        "critical_failed": c.get("critical_failed", False),
        "errored": c["errored"],
        "change": change,
    }


def _repeat(v: dict[str, Any]) -> dict[str, Any]:
    scores = v.get("scores") or {}
    judge = scores.get("judge")
    return {
        "repeat": v["repeat"],
        "output": v.get("output"),
        "error": v.get("error"),
        "passed": v.get("passed"),
        "metric": v.get("metric"),
        "scores": {k: s["score"] for k, s in scores.items()},
        "failed_checks": {
            k: s.get("detail", "") for k, s in scores.items() if not s.get("passed", True)
        },
        "judge_reason": judge.get("detail") if judge else None,
        "latency_ms": v.get("latency_ms"),
        "cost_usd": v.get("cost_usd"),
    }


def _suite_summary(s: Suite) -> dict[str, Any]:
    return {
        "name": s.name,
        "version": str(s.config.version),
        "suite_hash": s.suite_hash,
        "case_count": len(s.cases),
        "critical_count": sum(c.critical for c in s.cases),
    }
