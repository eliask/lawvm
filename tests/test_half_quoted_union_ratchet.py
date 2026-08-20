"""Half-quoted PEP 649 union poison curtain (Packet1 #5 / PY-001).

Pro profile §6.1 forbids ``"X" | T`` (exactly one union side a quoted string).
Whole-string quoted annotations remain allowlist-managed by
``tests/test_quoted_annotation_policy_ratchet.py``.

Hard-zero in ``src/lawvm/core`` (and substrate when present): zero half-quoted
union hits. Guard-liveness fixtures below pin the scanner; the core scan is a
gate, not observation-only.
"""

import ast
from pathlib import Path
from typing import TypedDict

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCAN_ROOTS = ("src/lawvm/core", "src/lawvm/substrate")


class HalfQuotedUnionHit(TypedDict):
    file: str
    line: int
    kind: str


def _is_quoted_string(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _annotation_has_half_quoted_union(node: ast.expr | None) -> bool:
    """True when a ``|`` union mixes a quoted string operand with a non-string."""
    if node is None:
        return False
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        left_q = _is_quoted_string(node.left)
        right_q = _is_quoted_string(node.right)
        if left_q != right_q:
            return True
        return _annotation_has_half_quoted_union(node.left) or _annotation_has_half_quoted_union(
            node.right
        )
    return False


def scan_half_quoted_unions_source(
    text: str,
    *,
    rel_path: str = "<synthetic>",
) -> list[HalfQuotedUnionHit]:
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    hits: list[HalfQuotedUnionHit] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and _annotation_has_half_quoted_union(
            node.annotation
        ):
            hits.append({"file": rel_path, "line": node.lineno, "kind": "AnnAssign"})
        elif isinstance(node, ast.arg) and _annotation_has_half_quoted_union(node.annotation):
            hits.append({"file": rel_path, "line": node.lineno, "kind": "arg"})
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _annotation_has_half_quoted_union(node.returns):
                hits.append({"file": rel_path, "line": node.lineno, "kind": "returns"})
    return hits


def scan_core_half_quoted_unions(repo_root: Path) -> list[HalfQuotedUnionHit]:
    hits: list[HalfQuotedUnionHit] = []
    for scan_root in _SCAN_ROOTS:
        root = repo_root / scan_root
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            rel = str(path.relative_to(repo_root))
            hits.extend(
                scan_half_quoted_unions_source(
                    path.read_text(encoding="utf-8"), rel_path=rel
                )
            )
    return hits


class TestHalfQuotedUnionGuardLiveness:
    _F = "src/lawvm/core/x.py"

    def test_half_quoted_union_arg_is_flagged(self) -> None:
        hits = scan_half_quoted_unions_source(
            'def f(x: "HeavyCarrier" | None) -> None:\n    pass\n',
            rel_path=self._F,
        )
        assert hits == [{"file": self._F, "line": 1, "kind": "arg"}]

    def test_half_quoted_union_reversed_is_flagged(self) -> None:
        hits = scan_half_quoted_unions_source(
            "def f(x: int | \"HeavyCarrier\") -> None:\n    pass\n",
            rel_path=self._F,
        )
        assert hits == [{"file": self._F, "line": 1, "kind": "arg"}]

    def test_chained_half_quoted_union_is_flagged(self) -> None:
        hits = scan_half_quoted_unions_source(
            'def f(x: "A" | B | C) -> None:\n    pass\n',
            rel_path=self._F,
        )
        assert hits == [{"file": self._F, "line": 1, "kind": "arg"}]

    def test_whole_quoted_annotation_is_clean(self) -> None:
        hits = scan_half_quoted_unions_source(
            'def f(x: "HeavyCarrier") -> None:\n    pass\n',
            rel_path=self._F,
        )
        assert hits == []

    def test_runtime_union_is_clean(self) -> None:
        hits = scan_half_quoted_unions_source(
            "def f(x: int | str | None) -> None:\n    pass\n",
            rel_path=self._F,
        )
        assert hits == []

    def test_optional_subscript_whole_quote_is_clean(self) -> None:
        hits = scan_half_quoted_unions_source(
            'from typing import Optional\n\ndef f(x: Optional["HeavyCarrier"]) -> None:\n    pass\n',
            rel_path=self._F,
        )
        assert hits == []

    def test_docstring_pipe_phrase_is_clean(self) -> None:
        hits = scan_half_quoted_unions_source(
            'def f() -> None:\n    """layer: "extraction | substrate" | other"""\n    pass\n',
            rel_path=self._F,
        )
        assert hits == []


class TestHalfQuotedUnionHardZero:
    def test_core_scan_is_hard_zero(self) -> None:
        hits = scan_core_half_quoted_unions(_REPO_ROOT)
        assert hits == [], (
            "Half-quoted unions are hard-zero in core (Packet1 #5):\n  "
            + "\n  ".join(f"{h['file']}:{h['line']} {h['kind']}" for h in hits)
        )
