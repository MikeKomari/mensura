"""Replace personal data with stable placeholders and write a review report.

The mapping file and the review report contain the real data. Both live under
``.mensura/anonymize/`` (git-ignored) and must never be committed or shared.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mensura.anonymize.detectors import Detector, detect, leftovers
from mensura.runs import write_json_atomic

MAPPING_VERSION = 1


class Mapping:
    """canonical value -> placeholder, per type. Loading an existing file keeps placeholders stable."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.values: dict[str, dict[str, str]] = {}
        self.counters: Counter[str] = Counter()
        if path is not None and path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("version") != MAPPING_VERSION:
                raise ValueError(f"{path}: unsupported mapping version {data.get('version')!r}")
            self.values = data["values"]
            self.counters = Counter(data["counters"])

    def placeholder(self, kind: str, canonical: str) -> str:
        known = self.values.setdefault(kind, {})
        if canonical not in known:
            self.counters[kind] += 1
            known[canonical] = f"[{kind}_{self.counters[kind]}]"
        return known[canonical]

    def save(self) -> None:
        if self.path is None:
            return
        write_json_atomic(
            self.path,
            {"version": MAPPING_VERSION, "counters": dict(self.counters), "values": self.values},
        )


@dataclass
class Replacement:
    line: int
    path: str
    kind: str
    original: str
    placeholder: str


@dataclass
class Review:
    replacements: list[Replacement] = field(default_factory=list)
    leftovers: list[tuple[int, str, str]] = field(default_factory=list)
    """(line, json path, text) a person should check: long digit runs or a stray '@'."""
    lines: int = 0

    def counts(self) -> dict[str, int]:
        return dict(sorted(Counter(r.kind for r in self.replacements).items()))


def anonymize_text(
    text: str,
    mapping: Mapping,
    review: Review | None = None,
    *,
    line: int = 0,
    path: str = "",
    extra: tuple[Detector, ...] = (),
) -> str:
    out, cursor = [], 0
    for span in detect(text, extra):
        token = mapping.placeholder(span.kind, span.canonical)
        out += [text[cursor : span.start], token]
        cursor = span.end
        if review is not None:
            review.replacements.append(Replacement(line, path, span.kind, span.value, token))
    out.append(text[cursor:])
    result = "".join(out)
    if review is not None:
        review.leftovers += [(line, path, x) for x in leftovers(result)]
    return result


def anonymize_value(
    value: Any,
    mapping: Mapping,
    review: Review,
    line: int,
    path: str = "$",
    extra: tuple[Detector, ...] = (),
) -> Any:
    """Walk JSON: strings are anonymized; keys are kept; long numbers are flagged for review."""
    if isinstance(value, str):
        return anonymize_text(value, mapping, review, line=line, path=path, extra=extra)
    if isinstance(value, dict):
        return {
            k: anonymize_value(v, mapping, review, line, f"{path}.{k}", extra)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [
            anonymize_value(v, mapping, review, line, f"{path}.{i}", extra)
            for i, v in enumerate(value)
        ]
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) >= 10_000_000:
        review.leftovers.append((line, path, str(value)))
    return value


def anonymize_file(
    source: Path, dest: Path, mapping: Mapping, extra: tuple[Detector, ...] = ()
) -> Review:
    """JSONL files are walked value by value; any other file is treated as plain text lines."""
    if source.resolve() == dest.resolve():
        raise ValueError("refusing to overwrite the input file; choose another --out")
    review = Review()
    is_jsonl = source.suffix in (".jsonl", ".ndjson")
    out_lines = []
    for lineno, raw in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
        review.lines += 1
        if not raw.strip():
            out_lines.append(raw)
            continue
        if is_jsonl:
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{source}:{lineno}: not valid JSON ({exc.msg})") from exc
            out_lines.append(
                json.dumps(
                    anonymize_value(data, mapping, review, lineno, extra=extra), ensure_ascii=False
                )
            )
        else:
            out_lines.append(
                anonymize_text(raw, mapping, review, line=lineno, path="text", extra=extra)
            )
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    tmp.replace(dest)
    mapping.save()
    return review


def review_markdown(review: Review, source: Path, dest: Path) -> str:
    """Contains the real values: for the person checking the output, never for sharing."""
    lines = [
        f"# Anonymization review: {source.name} → {dest.name}",
        "",
        "> **Contains real personal data.** Keep this file local; delete it once reviewed.",
        "",
        f"Lines read: {review.lines}. Replacements: {len(review.replacements)}.",
        "",
        "| Type | Count |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in review.counts().items()],
        "",
        "## Check these by hand",
        "",
    ]
    if review.leftovers:
        lines += [
            "Long digit runs or '@' left in the output. Each may be personal data a detector missed.",
            "",
        ]
        lines += [f"- line {ln}, `{p}`: `{text}`" for ln, p, text in review.leftovers]
    else:
        lines.append(
            "Nothing flagged. Names without a title (Bapak, Ibu, Sdr., a/n) are not detected: skim the output for them."
        )
    lines += [
        "",
        "## Every replacement",
        "",
        "| Line | Field | Type | Original | Placeholder |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {r.line} | `{r.path}` | {r.kind} | `{r.original}` | `{r.placeholder}` |"
        for r in review.replacements
    ]
    return "\n".join(lines) + "\n"
