"""Judge calls during a run (built in Phase 3)."""

from __future__ import annotations

from pathlib import Path

from mensura.runner import JudgeFn
from mensura.suite import Suite


def make_judge(suite: Suite, state_dir: Path, *, use_cache: bool) -> tuple[JudgeFn, str, str]:
    raise NotImplementedError("the LLM judge is not built yet")
