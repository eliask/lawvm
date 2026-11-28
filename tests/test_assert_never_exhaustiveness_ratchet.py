"""Declining baseline for non-exhaustive closed-enum control flow in core/Finland.

Flags:
1. ``match`` on a ``Name``/``Attribute`` subject when case arms look
   enum-member-ish (``MatchValue`` / ``MatchClass`` / ``MatchSingleton``) but
   the statement lacks both an irrefutable wildcard arm (``case _``) and any
   ``assert_never(...)`` call in a case body.
2. ``if``/``elif`` chains that compare the same ``Name`` to two or more
   ``EnumRoot.MEMBER`` attributes (via ``is`` / ``==``) without a final
   ``else`` arm that calls ``assert_never(...)`` or fails closed by raising.

Scans all of ``src/lawvm/core`` and ``src/lawvm/finland``. Baseline debt may
only fall.

Baseline: ``tests/data/assert_never_exhaustiveness_ratchet_baseline.json``.
"""
import ast
import functools
import json
from pathlib import Path

import pytest

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_assert_never_exhaustiveness_ratchet")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/assert_never_exhaustiveness_ratchet_baseline.json"
_SCAN_ROOTS = ("src/lawvm/core", "src/lawvm/finland")


def _collect_scan_paths(repo_root: Path) -> list[Path]:
    paths: list[Path] = []
    for scan_root in _SCAN_ROOTS:
        root = repo_root / scan_root
        if root.is_dir():
            paths.extend(sorted(root.rglob("*.py")))
    return paths


def _is_enum_memberish_pattern(node: ast.pattern | None) -> bool:
    if node is None:
        return False
    if isinstance(node, ast.MatchValue):
        return True
    if isinstance(node, ast.MatchClass):
        return True
    if isinstance(node, ast.MatchSingleton):
        return True
    if isinstance(node, ast.MatchAs):
        return _is_enum_memberish_pattern(node.pattern)
    if isinstance(node, ast.MatchOr):
        return any(_is_enum_memberish_pattern(p) for p in node.patterns)
    if isinstance(node, ast.MatchSequence):
        return any(_is_enum_memberish_pattern(p) for p in node.patterns)
    if isinstance(node, ast.MatchMapping):
        return bool(node.keys)
    if isinstance(node, ast.MatchStar):
        return False
    return False


def _is_wildcard_pattern(node: ast.pattern | None) -> bool:
    if node is None:
        return True
    if isinstance(node, ast.MatchAs) and node.pattern is None:
        return True
    if isinstance(node, ast.MatchStar):
        return True
    if isinstance(node, ast.MatchOr):
        return all(_is_wildcard_pattern(p) for p in node.patterns)
    return False


def _body_has_assert_never(body: list[ast.stmt]) -> bool:
    for stmt in body:
        for node in ast.walk(stmt):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "assert_never":
                return True
            if isinstance(func, ast.Attribute) and func.attr == "assert_never":
                return True
    return False


def _body_has_raise(body: list[ast.stmt]) -> bool:
    """Whether an ``else`` arm explicitly fails closed with ``raise``."""
    return any(isinstance(node, ast.Raise) for stmt in body for node in ast.walk(stmt))


def _match_subject_is_name_or_attribute(subject: ast.expr) -> bool:
    return isinstance(subject, (ast.Name, ast.Attribute))


def scan_non_exhaustive_match_hits(
    text: str, *, rel_path: str = "<synthetic>"
) -> list[tuple[str, int]]:
    """Return ``(rel_path, lineno)`` for non-exhaustive enum-ish ``match`` statements."""
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    hits: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Match):
            continue
        if not _match_subject_is_name_or_attribute(node.subject):
            continue
        if not node.cases:
            continue
        if not any(_is_enum_memberish_pattern(case.pattern) for case in node.cases):
            continue
        has_wildcard = any(_is_wildcard_pattern(case.pattern) for case in node.cases)
        has_assert_never = any(
            _body_has_assert_never(case.body) for case in node.cases
        )
        if has_wildcard or has_assert_never:
            continue
        hits.append((rel_path, node.lineno))
    return hits


def _enum_member_compare(
    test: ast.expr,
) -> tuple[str, str, str] | None:
    """Return ``(subject, enum_root, member)`` for ``x is Enum.MEM`` / ``==``."""
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return None
    if not isinstance(test.ops[0], (ast.Is, ast.Eq)):
        return None
    left, right = test.left, test.comparators[0]
    if isinstance(left, ast.Name) and isinstance(right, ast.Attribute):
        return left.id, ast.unparse(right.value), right.attr
    if isinstance(right, ast.Name) and isinstance(left, ast.Attribute):
        return right.id, ast.unparse(left.value), left.attr
    return None


def scan_non_exhaustive_ifelif_hits(
    text: str, *, rel_path: str = "<synthetic>"
) -> list[tuple[str, int]]:
    """Return hits for enum-ish if/elif chains without ``else: assert_never``."""
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []

    hits: list[tuple[str, int]] = []
    seen_lines: set[int] = set()

    def consider_if_chain(stmt: ast.If) -> None:
        if stmt.lineno in seen_lines:
            return
        chain = [stmt]
        cur = stmt
        while (
            cur.orelse
            and len(cur.orelse) == 1
            and isinstance(cur.orelse[0], ast.If)
        ):
            cur = cur.orelse[0]
            chain.append(cur)
        else_body = cur.orelse
        if else_body and len(else_body) == 1 and isinstance(else_body[0], ast.If):
            else_body = []
        parsed: list[tuple[str, str, str]] = []
        for ifn in chain:
            got = _enum_member_compare(ifn.test)
            if got is None:
                return
            parsed.append(got)
        if len(parsed) < 2:
            return
        subject0, root0, _ = parsed[0]
        if not all(s == subject0 and r == root0 for s, r, _ in parsed):
            return
        if _body_has_assert_never(else_body) or _body_has_raise(else_body):
            return
        # ``elif`` arms are represented as nested ``ast.If`` nodes.  The
        # outer walk visits those nodes too; mark every node in this chain so
        # one source chain produces one finding rather than one per arm.
        seen_lines.update(ifn.lineno for ifn in chain)
        hits.append((rel_path, stmt.lineno))

    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            consider_if_chain(node)
    return hits


def scan_non_exhaustive_hits(
    text: str, *, rel_path: str = "<synthetic>"
) -> list[tuple[str, int]]:
    hits = scan_non_exhaustive_match_hits(text, rel_path=rel_path)
    hits.extend(scan_non_exhaustive_ifelif_hits(text, rel_path=rel_path))
    return sorted(set(hits), key=lambda item: (item[0], item[1]))


def scan_repo_non_exhaustive_matches(repo_root: Path) -> dict[str, int]:
    per_file: dict[str, int] = {}
    for path in _collect_scan_paths(repo_root):
        rel = str(path.relative_to(repo_root))
        hits = scan_non_exhaustive_hits(
            path.read_text(encoding="utf-8"), rel_path=rel
        )
        if hits:
            per_file[rel] = len(hits)
    return per_file


@functools.cache
def _live_counts() -> dict[str, int]:
    """Live-tree counts, computed once per module and only read by tests."""
    return scan_repo_non_exhaustive_matches(_REPO_ROOT)


def _load_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _BASELINE_PATH
    assert path.exists(), (
        f"Missing assert_never exhaustiveness baseline at {path}. Generate with "
        "`uv run python tests/test_assert_never_exhaustiveness_ratchet.py "
        "--update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _baseline_counts(baseline: dict[str, object]) -> dict[str, int]:
    counts = baseline["non_exhaustive_match_counts"]
    assert isinstance(counts, dict)
    return {str(k): int(v) for k, v in counts.items() if isinstance(v, int)}


class TestAssertNeverExhaustivenessRatchet:
    def test_no_new_non_exhaustive_matches(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _live_counts()
        increases = [
            f"  {rel}: {count} non-exhaustive hit(s) (baseline {allowed.get(rel, 0)})"
            for rel, count in sorted(current.items())
            if count > allowed.get(rel, 0)
        ]
        if increases:
            pytest.fail(
                "\n[ASSERT_NEVER EXHAUSTIVENESS] NEW non-exhaustive enum-ish "
                "match/if-elif control flow in core/Finland:\n"
                + "\n".join(increases)
                + "\n\nAdd `case _:` / `else:` with fail-closed handling or "
                "`assert_never(...)` on the unreachable arm."
            )

    def test_ratchet_only_tightens(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _live_counts()
        decreases = [
            f"  {rel}: now {current.get(rel, 0)} (baseline {a})"
            for rel, a in sorted(allowed.items())
            if current.get(rel, 0) < a
        ]
        if decreases:
            pytest.fail(
                "\n[ASSERT_NEVER EXHAUSTIVENESS] Count DROPPED — lower the baseline:\n"
                + "\n".join(decreases)
                + "\n\n  uv run python tests/test_assert_never_exhaustiveness_ratchet.py "
                "--update-baseline"
            )

    def test_total_is_consistent_upper_bound(self) -> None:
        baseline = _load_baseline()
        allowed = _baseline_counts(baseline)
        current = _live_counts()
        total = baseline["total_non_exhaustive_matches"]
        assert isinstance(total, int)
        assert total == sum(allowed.values())
        assert sum(current.values()) <= total


class TestAssertNeverExhaustivenessGuardLiveness:
    def test_enum_match_without_wildcard_or_assert_never_is_flagged(self) -> None:
        text = """
from enum import Enum

class Color(Enum):
    RED = 1
    BLUE = 2

def pick(c: Color) -> str:
    match c:
        case Color.RED:
            return "red"
        case Color.BLUE:
            return "blue"
"""
        assert scan_non_exhaustive_match_hits(text) == [("<synthetic>", 9)]

    def test_wildcard_arm_is_clean(self) -> None:
        text = """
def pick(c):
    match c:
        case Color.RED:
            return "red"
        case _:
            return "other"
"""
        assert scan_non_exhaustive_match_hits(text) == []

    def test_assert_never_arm_is_clean(self) -> None:
        text = """
from typing import assert_never

def pick(c):
    match c:
        case Color.RED:
            return "red"
        case unreachable:
            assert_never(unreachable)
"""
        assert scan_non_exhaustive_match_hits(text) == []

    def test_non_name_subject_is_ignored(self) -> None:
        text = """
def pick(c):
    match type(c):
        case int:
            return "int"
"""
        assert scan_non_exhaustive_match_hits(text) == []

    def test_ifelif_without_assert_never_else_is_flagged(self) -> None:
        text = """
def pick(k):
    if k is IRNodeKind.SECTION:
        return "s"
    elif k is IRNodeKind.CHAPTER:
        return "c"
"""
        assert scan_non_exhaustive_ifelif_hits(text) == [("<synthetic>", 3)]

    def test_ifelif_with_assert_never_else_is_clean(self) -> None:
        text = """
from typing import assert_never

def pick(k):
    if k is IRNodeKind.SECTION:
        return "s"
    elif k is IRNodeKind.CHAPTER:
        return "c"
    else:
        assert_never(k)
"""
        assert scan_non_exhaustive_ifelif_hits(text) == []

    def test_ifelif_with_fail_closed_raise_else_is_clean(self) -> None:
        text = """
def pick(k):
    if k is IRNodeKind.SECTION:
        return "s"
    elif k is IRNodeKind.CHAPTER:
        return "c"
    else:
        raise ValueError("unsupported kind")
"""
        assert scan_non_exhaustive_ifelif_hits(text) == []

    def test_ifelif_chain_is_reported_once(self) -> None:
        text = """
def pick(k):
    if k is IRNodeKind.SECTION:
        return "s"
    elif k is IRNodeKind.CHAPTER:
        return "c"
    elif k is IRNodeKind.ITEM:
        return "i"
"""
        assert scan_non_exhaustive_ifelif_hits(text) == [("<synthetic>", 3)]


def _update_baseline() -> None:
    per_file = scan_repo_non_exhaustive_matches(_REPO_ROOT)
    payload = {
        "_doc": (
            "Declining baseline for non-exhaustive enum-ish match/if-elif control "
            "flow in src/lawvm/core and src/lawvm/finland. Per-file counts may "
            "only FALL. Regenerate: uv run python "
            "tests/test_assert_never_exhaustiveness_ratchet.py --update-baseline"
        ),
        "non_exhaustive_match_counts": per_file,
        "total_non_exhaustive_matches": sum(per_file.values()),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (total {payload['total_non_exhaustive_matches']})")


if __name__ == "__main__":
    import sys

    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        print(json.dumps(scan_repo_non_exhaustive_matches(_REPO_ROOT), indent=2))
