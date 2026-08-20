"""Quoted-annotation / PEP 649 policy ratchet for ``src/lawvm/core``.

Enforces ``notes/QUOTED_ANNOTATION_PEP649_POLICY.md``:

* No ``from __future__ import annotations`` in tracked Python (delegates to the
  existing frozen-slots discipline test).
* Quoted annotations (``ast.Constant`` strings in parameter, return, or
  ``AnnAssign`` annotations) without a same-line ``# pep649-forward-ref:``
  marker are counted; totals may only fall against
  ``tests/data/quoted_annotation_debt_baseline.json``.

Regenerate baseline::

    uv run python tests/test_quoted_annotation_policy_ratchet.py --update-baseline
"""

import ast
import json
from pathlib import Path
from typing import TypedDict

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/quoted_annotation_debt_baseline.json"
_SCAN_ROOT = "src/lawvm/core"
_FORWARD_REF_MARKER = "# pep649-forward-ref:"


class QuotedAnnotationHit(TypedDict):
    file: str
    line: int
    kind: str


def _is_quoted_annotation(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _line_has_forward_ref_marker(source_lines: list[str], lineno: int) -> bool:
    if lineno < 1 or lineno > len(source_lines):
        return False
    return _FORWARD_REF_MARKER in source_lines[lineno - 1]


def scan_quoted_annotations_source(
    text: str,
    *,
    rel_path: str = "<synthetic>",
) -> list[QuotedAnnotationHit]:
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    lines = text.splitlines()
    hits: list[QuotedAnnotationHit] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and _is_quoted_annotation(node.annotation):
            if not _line_has_forward_ref_marker(lines, node.lineno):
                hits.append({"file": rel_path, "line": node.lineno, "kind": "AnnAssign"})
        elif isinstance(node, ast.arg) and _is_quoted_annotation(node.annotation):
            if not _line_has_forward_ref_marker(lines, node.lineno):
                hits.append({"file": rel_path, "line": node.lineno, "kind": "arg"})
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _is_quoted_annotation(node.returns) and not _line_has_forward_ref_marker(
                lines, node.lineno
            ):
                hits.append({"file": rel_path, "line": node.lineno, "kind": "returns"})
    return hits


def scan_core_quoted_annotations(repo_root: Path) -> list[QuotedAnnotationHit]:
    hits: list[QuotedAnnotationHit] = []
    root = repo_root / _SCAN_ROOT
    for path in sorted(root.rglob("*.py")):
        rel = str(path.relative_to(repo_root))
        hits.extend(
            scan_quoted_annotations_source(path.read_text(encoding="utf-8"), rel_path=rel)
        )
    return hits


def _per_file_counts(hits: list[QuotedAnnotationHit]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for hit in hits:
        counts[hit["file"]] = counts.get(hit["file"], 0) + 1
    return counts


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing quoted-annotation baseline at {path}. Generate it with "
        "`uv run python tests/test_quoted_annotation_policy_ratchet.py --update-baseline`."
    )
    data: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _as_int(value: object) -> int:
    assert isinstance(value, int)
    return value


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["quoted_annotation_counts"]
    assert isinstance(counts, dict)
    return {str(k): _as_int(v) for k, v in counts.items()}


def _baseline_total(baseline: dict[str, object]) -> int:
    return _as_int(baseline["total_quoted_annotations"])


def test_core_does_not_use_pep563_future_annotations() -> None:
    """``src/lawvm/core`` uses PEP 649 deferred evaluation, not PEP 563."""

    offenders: list[str] = []
    root = _REPO_ROOT / _SCAN_ROOT
    for path in sorted(root.rglob("*.py")):
        rel = str(path.relative_to(_REPO_ROOT))
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if not isinstance(node, ast.ImportFrom) or node.module != "__future__":
                continue
            if any(alias.name == "annotations" for alias in node.names):
                offenders.append(rel)
    assert offenders == [], (
        "PEP 563 `from __future__ import annotations` is forbidden in core on the "
        f"Python 3.14 floor (see notes/QUOTED_ANNOTATION_PEP649_POLICY.md): {offenders}"
    )


class TestQuotedAnnotationPolicyRatchet:
    def test_no_new_quoted_annotations_without_marker(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _per_file_counts(scan_core_quoted_annotations(_REPO_ROOT))
        increases = [
            f"  {rel}: {count} quoted annotation(s) (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[QUOTED ANNOTATION RATCHET] NEW unmarked quoted annotation(s) in core:\n"
                + "\n".join(increases)
                + "\n\nPrefer runtime import or Protocol; if the quote is intentional, "
                "add `# pep649-forward-ref: <reason>` on the same line. "
                "See notes/QUOTED_ANNOTATION_PEP649_POLICY.md."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _per_file_counts(scan_core_quoted_annotations(_REPO_ROOT))
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {allowed_count})"
            for rel, allowed_count in sorted(allowed.items())
            if current.get(rel, 0) < allowed_count
        ]
        if decreases:
            pytest.fail(
                "\n[QUOTED ANNOTATION RATCHET] A quoted-annotation count DROPPED — "
                "lower the baseline to lock the gain in:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_quoted_annotation_policy_ratchet.py "
                "--update-baseline\n(the baseline is a one-way ratchet)."
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _per_file_counts(scan_core_quoted_annotations(_REPO_ROOT))
        total = _baseline_total(baseline)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total


class TestQuotedAnnotationGuardLiveness:
    _F = "src/lawvm/core/x.py"

    def test_unmarked_quoted_arg_is_flagged(self) -> None:
        hits = scan_quoted_annotations_source(
            "def f(x: \"HeavyCarrier\") -> None:\n    pass\n",
            rel_path=self._F,
        )
        assert hits == [{"file": self._F, "line": 1, "kind": "arg"}]

    def test_marked_quoted_arg_is_allowed(self) -> None:
        hits = scan_quoted_annotations_source(
            'def f(x: "HeavyCarrier") -> None:  # pep649-forward-ref: import cycle\n    pass\n',
            rel_path=self._F,
        )
        assert hits == []

    def test_unmarked_quoted_return_is_flagged(self) -> None:
        hits = scan_quoted_annotations_source(
            'def f() -> "HeavyCarrier":\n    raise NotImplementedError\n',
            rel_path=self._F,
        )
        assert hits == [{"file": self._F, "line": 1, "kind": "returns"}]

    def test_runtime_annotation_is_allowed(self) -> None:
        hits = scan_quoted_annotations_source(
            "def f(x: int) -> str:\n    return str(x)\n",
            rel_path=self._F,
        )
        assert hits == []

    def test_half_quoted_union_is_not_counted_as_whole_quote(self) -> None:
        """Whole-quote ratchet ignores ``\"X\" | T`` — see half-quoted union fixtures."""
        hits = scan_quoted_annotations_source(
            'def f(x: "HeavyCarrier" | None) -> None:\n    pass\n',
            rel_path=self._F,
        )
        assert hits == []


def _update_baseline() -> None:
    per_file = _per_file_counts(scan_core_quoted_annotations(_REPO_ROOT))
    payload = {
        "_doc": (
            "Quoted-annotation debt baseline for src/lawvm/core. Counts unmarked "
            "quoted annotations (no same-line # pep649-forward-ref:); may only fall. "
            "Regenerate: uv run python tests/test_quoted_annotation_policy_ratchet.py "
            "--update-baseline"
        ),
        "quoted_annotation_counts": per_file,
        "total_quoted_annotations": sum(per_file.values()),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (total {payload['total_quoted_annotations']})")


if __name__ == "__main__":
    import sys

    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        hits = scan_core_quoted_annotations(_REPO_ROOT)
        print(
            json.dumps(
                {"total": len(hits), "per_file": _per_file_counts(hits)},
                indent=2,
            )
        )
