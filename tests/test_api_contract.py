"""The served API matches docs/api/openapi.yaml: every documented operation is routed, and
nothing undocumented is exposed under /api (TSD test plan, "API")."""

import re
from pathlib import Path

import yaml
from fastapi.routing import APIRoute

from mensura.serve.app import Settings, create_app

SPEC = Path(__file__).parents[1] / "docs" / "api" / "openapi.yaml"


def _norm(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{}", path)


def test_routes_match_contract(tmp_path: Path) -> None:
    spec = yaml.safe_load(SPEC.read_text())
    documented = {
        (method.upper(), _norm(path))
        for path, ops in spec["paths"].items()
        for method in ops
        if method in ("get", "put", "post", "delete", "patch")
    }
    app = create_app(
        Settings(state_dir=tmp_path, records=tmp_path, suites_dir=tmp_path, labels_dir=tmp_path)
    )
    served = {
        (method, _norm(route.path))
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path.startswith("/api/")
        and "{rest:path}" not in route.path
        for method in route.methods
    }
    assert served == documented
