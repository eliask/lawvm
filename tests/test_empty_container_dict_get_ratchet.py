"""Hard-zero empty-container ``dict.get`` ratchet for core + Finland.

Flags ``.get`` calls whose default is an empty container literal or empty
constructor call (``{}``, ``[]``, ``()``, ``set()``, ``frozenset()``,
``dict()``, ``list()``, ``tuple()``). These are the silent-miss defaults that
mask missing keys (AGENTS.md §1.10). Production code under
``src/lawvm/core`` and ``src/lawvm/finland`` must not use them.

Rare same-line waiver: ``# lawvm-empty-get: <reason>`` — display/telemetry
only; default is no waiver.

Baseline: ``tests/data/empty_container_dict_get_ratchet_baseline.json``.
"""

import ast
import functools
import json
from pathlib import Path

import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_empty_container_dict_get_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/empty_container_dict_get_ratchet_baseline.json"
_SCAN_ROOTS = ("src/lawvm/core", "src/lawvm/finland")
_EMPTY_CTORS = frozenset({"dict", "list", "tuple", "set", "frozenset"})
_WAIVER_MARKER = "# lawvm-empty-get:"


def _is_empty_container_default(node: ast.AST) -> bool:
    if isinstance(node, ast.Dict) and not node.keys:
        return True
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)) and not node.elts:
        return True
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _EMPTY_CTORS
        and not node.args
        and not node.keywords
    ):
        return True
    return False


def scan_empty_container_dict_gets(
    text: str, *, rel_path: str = "<synthetic>"
) -> list[tuple[str, int]]:
    """Return ``(rel_path, lineno)`` hits for empty-container ``.get`` defaults."""
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    lines = text.splitlines()
    hits: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "get"):
            continue
        if len(node.args) < 2:
            continue
        if not _is_empty_container_default(node.args[1]):
            continue
        line = lines[node.lineno - 1] if 0 <= node.lineno - 1 < len(lines) else ""
        if _WAIVER_MARKER in line:
            continue
        hits.append((rel_path, node.lineno))
    return hits


def scan_repo_empty_container_dict_gets(repo_root: Path) -> dict[str, int]:
    per_file: dict[str, int] = {}
    for scan_root in _SCAN_ROOTS:
        root = repo_root / scan_root
        for path in sorted(root.rglob("*.py")):
            rel = str(path.relative_to(repo_root))
            hits = scan_empty_container_dict_gets(
                path.read_text(encoding="utf-8"), rel_path=rel
            )
            if hits:
                per_file[rel] = len(hits)
    return per_file


@functools.cache
def _repo_scan_once() -> tuple[tuple[str, int], ...]:
    return tuple(scan_repo_empty_container_dict_gets(_REPO_ROOT).items())


def _current_repo_scan() -> dict[str, int]:
    return dict(_repo_scan_once())


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing empty-container dict.get baseline at {path}. Generate with "
        "`uv run python tests/test_empty_container_dict_get_ratchet.py "
        "--update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["empty_get_counts"]
    assert isinstance(counts, dict)
    return {str(k): int(v) for k, v in counts.items() if isinstance(v, int)}


class TestEmptyContainerDictGetRatchet:
    def test_core_and_finland_have_zero_empty_container_gets(self) -> None:
        baseline = _load_baseline()
        total = baseline["total_empty_gets"]
        assert isinstance(total, int)
        if total > 0:
            pytest.skip(
                "Residual empty-container .get debt remains in the baseline; "
                "hard-zero activates when total_empty_gets reaches 0."
            )
        current = _current_repo_scan()
        if current:
            lines = [
                f"  {rel}: {count} empty-container .get call(s)"
                for rel, count in sorted(current.items())
            ]
            pytest.fail(
                "\n[EMPTY-CONTAINER DICT.GET] Forbidden empty default in "
                "src/lawvm/core or src/lawvm/finland:\n"
                + "\n".join(lines)
                + "\n\nUse explicit membership / fail-loud, or a same-line "
                f"`{_WAIVER_MARKER} <reason>` waiver for pure display only."
            )

    def test_no_new_empty_container_gets(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _current_repo_scan()
        increases = [
            f"  {rel}: {count} (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[EMPTY-CONTAINER DICT.GET] NEW empty-container .get site(s):\n"
                + "\n".join(increases)
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _current_repo_scan()
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {a})"
            for rel, a in sorted(allowed.items())
            if current.get(rel, 0) < a
        ]
        if decreases:
            pytest.fail(
                "\n[EMPTY-CONTAINER DICT.GET] Count DROPPED — lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_empty_container_dict_get_ratchet.py "
                "--update-baseline"
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _current_repo_scan()
        total = baseline["total_empty_gets"]
        assert isinstance(total, int)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total


class TestEmptyContainerDictGetGuardLiveness:
    def test_empty_dict_default_is_flagged(self) -> None:
        assert scan_empty_container_dict_gets("d.get('k', {})\n") == [
            ("<synthetic>", 1)
        ]

    def test_empty_list_default_is_flagged(self) -> None:
        assert scan_empty_container_dict_gets("d.get('k', [])\n") == [
            ("<synthetic>", 1)
        ]

    def test_empty_tuple_default_is_flagged(self) -> None:
        assert scan_empty_container_dict_gets("d.get('k', ())\n") == [
            ("<synthetic>", 1)
        ]

    def test_empty_set_ctor_default_is_flagged(self) -> None:
        assert scan_empty_container_dict_gets("d.get('k', set())\n") == [
            ("<synthetic>", 1)
        ]

    def test_empty_dict_ctor_default_is_flagged(self) -> None:
        assert scan_empty_container_dict_gets("d.get('k', dict())\n") == [
            ("<synthetic>", 1)
        ]

    def test_frozenset_ctor_default_is_flagged(self) -> None:
        assert scan_empty_container_dict_gets("d.get('k', frozenset())\n") == [
            ("<synthetic>", 1)
        ]

    def test_nested_empty_get_in_default_expr_is_flagged(self) -> None:
        text = "outer.get('k', inner.get('x', {}))\n"
        assert scan_empty_container_dict_gets(text) == [("<synthetic>", 1)]

    def test_single_arg_get_is_clean(self) -> None:
        assert scan_empty_container_dict_gets("d.get('k')\n") == []

    def test_none_default_is_clean(self) -> None:
        assert scan_empty_container_dict_gets("d.get('k', None)\n") == []

    def test_non_empty_literal_default_is_clean(self) -> None:
        assert scan_empty_container_dict_gets("d.get('k', 0)\n") == []
        assert scan_empty_container_dict_gets("d.get('k', '')\n") == []

    def test_keyword_only_default_is_not_flagged_yet(self) -> None:
        """Known FN: scanner inspects positional arg 1 only, not ``default=`` kwarg."""
        assert scan_empty_container_dict_gets("d.get('k', default={})\n") == []

    def test_waiver_is_honored(self) -> None:
        text = "d.get('k', {})  # lawvm-empty-get: display only\n"
        assert scan_empty_container_dict_gets(text) == []


def _update_baseline() -> None:
    per_file = scan_repo_empty_container_dict_gets(_REPO_ROOT)
    payload = {
        "_doc": (
            "Hard-zero empty-container dict.get ratchet for src/lawvm/core and "
            "src/lawvm/finland. Counts unwaived .get defaults that are empty "
            "containers. Per-file counts may only FALL. Regenerate: uv run "
            "python tests/test_empty_container_dict_get_ratchet.py --update-baseline"
        ),
        "empty_get_counts": per_file,
        "total_empty_gets": sum(per_file.values()),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (total {payload['total_empty_gets']})")


if __name__ == "__main__":
    import sys

    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        print(json.dumps(scan_repo_empty_container_dict_gets(_REPO_ROOT), indent=2))
