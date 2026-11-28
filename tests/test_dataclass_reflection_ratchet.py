"""Hard-zero reflective dataclass API ratchet for core + Finland.

Forbids production use of ``dataclasses.asdict`` / ``astuple`` / ``fields`` and
attribute reads of ``__dataclass_fields__`` / ``__match_args__`` under
``src/lawvm/core`` and ``src/lawvm/finland``. Prefer explicit field frozensets,
typed ``to_wire()`` / codecs, or hand-built mappings.

Tests may keep these APIs; this gate covers production modules only.

Baseline: ``tests/data/dataclass_reflection_ratchet_baseline.json``.
"""

import ast
import functools
import json
from pathlib import Path
from typing import TypedDict

import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_dataclass_reflection_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/dataclass_reflection_ratchet_baseline.json"
_SCAN_ROOTS = ("src/lawvm/core", "src/lawvm/finland")
_DATACLASS_APIS = frozenset({"asdict", "astuple", "fields"})
_FORBIDDEN_ATTRS = frozenset({"__dataclass_fields__", "__match_args__"})


class DataclassReflectionHit(TypedDict):
    file: str
    line: int
    kind: str


def scan_dataclass_reflection_source(
    text: str, *, rel_path: str = "<synthetic>"
) -> list[DataclassReflectionHit]:
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    hits: list[DataclassReflectionHit] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "dataclasses":
            for alias in node.names:
                if alias.name in _DATACLASS_APIS:
                    hits.append(
                        {
                            "file": rel_path,
                            "line": node.lineno,
                            "kind": f"import_{alias.name}",
                        }
                    )
        elif isinstance(node, ast.Attribute) and node.attr in _DATACLASS_APIS:
            if isinstance(node.value, ast.Name) and node.value.id == "dataclasses":
                hits.append(
                    {
                        "file": rel_path,
                        "line": node.lineno,
                        "kind": f"dataclasses_{node.attr}",
                    }
                )
        elif isinstance(node, ast.Attribute) and node.attr in _FORBIDDEN_ATTRS:
            hits.append(
                {
                    "file": rel_path,
                    "line": node.lineno,
                    "kind": f"{node.attr}_read",
                }
            )
    return hits


def scan_repo_dataclass_reflection(repo_root: Path) -> list[DataclassReflectionHit]:
    hits: list[DataclassReflectionHit] = []
    for scan_root in _SCAN_ROOTS:
        root = repo_root / scan_root
        for path in sorted(root.rglob("*.py")):
            rel = str(path.relative_to(repo_root))
            hits.extend(
                scan_dataclass_reflection_source(
                    path.read_text(encoding="utf-8"), rel_path=rel
                )
            )
    return hits


@functools.cache
def _live_hits() -> list[DataclassReflectionHit]:
    """Live-tree scan, computed once per module and only read by tests."""
    return scan_repo_dataclass_reflection(_REPO_ROOT)


def _per_file_counts(hits: list[DataclassReflectionHit]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for hit in hits:
        counts[hit["file"]] = counts.get(hit["file"], 0) + 1
    return counts


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing dataclass-reflection baseline at {path}. Generate with "
        "`uv run python tests/test_dataclass_reflection_ratchet.py "
        "--update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["reflection_counts"]
    assert isinstance(counts, dict)
    return {str(k): int(v) for k, v in counts.items() if isinstance(v, int)}


class TestDataclassReflectionRatchet:
    def test_core_and_finland_have_zero_dataclass_reflection(self) -> None:
        baseline = _load_baseline()
        total = baseline["total_reflection_hits"]
        assert isinstance(total, int)
        if total > 0:
            pytest.skip(
                "Residual dataclass-reflection debt remains in the baseline; "
                "hard-zero activates when total_reflection_hits reaches 0."
            )
        hits = _live_hits()
        if hits:
            lines = [
                f"  {hit['file']}:{hit['line']}  {hit['kind']}"
                for hit in sorted(
                    hits, key=lambda h: (h["file"], h["line"], h["kind"])
                )
            ]
            pytest.fail(
                "\n[DATACLASS REFLECTION] Forbidden reflective dataclass API "
                f"in core/Finland ({len(hits)} hit(s)):\n"
                + "\n".join(lines)
                + "\n\nUse explicit field lists / to_wire codecs instead of "
                "asdict/astuple/fields/__dataclass_fields__/__match_args__."
            )

    def test_no_new_dataclass_reflection(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _per_file_counts(_live_hits())
        increases = [
            f"  {rel}: {count} (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[DATACLASS REFLECTION] NEW reflective site(s):\n"
                + "\n".join(increases)
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _per_file_counts(_live_hits())
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {a})"
            for rel, a in sorted(allowed.items())
            if current.get(rel, 0) < a
        ]
        if decreases:
            pytest.fail(
                "\n[DATACLASS REFLECTION] Count DROPPED — lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_dataclass_reflection_ratchet.py "
                "--update-baseline"
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _per_file_counts(_live_hits())
        total = baseline["total_reflection_hits"]
        assert isinstance(total, int)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total


class TestDataclassReflectionGuardLiveness:
    def test_asdict_import_is_flagged(self) -> None:
        hits = scan_dataclass_reflection_source(
            "from dataclasses import asdict\n",
            rel_path="src/lawvm/core/x.py",
        )
        assert any(h["kind"] == "import_asdict" for h in hits)

    def test_dataclasses_fields_attr_is_flagged(self) -> None:
        hits = scan_dataclass_reflection_source(
            "import dataclasses\n"
            "def f(cls):\n    return dataclasses.fields(cls)\n",
            rel_path="src/lawvm/core/x.py",
        )
        assert any(h["kind"] == "dataclasses_fields" for h in hits)

    def test_dataclass_fields_read_is_flagged(self) -> None:
        hits = scan_dataclass_reflection_source(
            "def f(rec):\n    return rec.__dataclass_fields__\n",
            rel_path="src/lawvm/finland/x.py",
        )
        assert any(h["kind"] == "__dataclass_fields___read" for h in hits)

    def test_local_name_fields_is_clean(self) -> None:
        hits = scan_dataclass_reflection_source(
            "fields = ('a', 'b')\n",
            rel_path="src/lawvm/core/x.py",
        )
        assert hits == []

    def test_dataclass_replace_import_is_clean(self) -> None:
        hits = scan_dataclass_reflection_source(
            "from dataclasses import replace\n",
            rel_path="src/lawvm/core/x.py",
        )
        assert hits == []


def _update_baseline() -> None:
    per_file = _per_file_counts(scan_repo_dataclass_reflection(_REPO_ROOT))
    payload = {
        "_doc": (
            "Hard-zero reflective dataclass API ratchet for src/lawvm/core and "
            "src/lawvm/finland. Counts asdict/astuple/fields imports and "
            "__dataclass_fields__/__match_args__ reads. Per-file counts may "
            "only FALL. Regenerate: uv run python "
            "tests/test_dataclass_reflection_ratchet.py --update-baseline"
        ),
        "reflection_counts": per_file,
        "total_reflection_hits": sum(per_file.values()),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (total {payload['total_reflection_hits']})")


if __name__ == "__main__":
    import sys

    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        hits = scan_repo_dataclass_reflection(_REPO_ROOT)
        print(
            json.dumps(
                {"total": len(hits), "per_file": _per_file_counts(hits)}, indent=2
            )
        )
