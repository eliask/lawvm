"""Whole quoted-annotation inventory and exact-site debt ratchet (PY-001).

Inline markers identify registered exceptions; they cannot grant one. Existing
unreviewed sites, marked or not, remain shrink-only debt. This scanner does not
cover nested string references or half-quoted unions (their own curtain does).

Inspect/check: uv run python tests/test_quoted_annotation_policy_ratchet.py --check
Regenerate after reviewing the exact delta: append --update-baseline instead.
"""

import ast
import hashlib
import io
import json
import tokenize
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from lawvm.core.ir import IRNode as _AnnotationOnly

_REPO_ROOT = Path(__file__).resolve().parents[1]
_BASELINE_PATH = "tests/data/quoted_annotation_debt_baseline.json"
_REGISTER_PATH = "tests/data/lawvm_python_exception_register.json"
_SCAN_ROOT = "src/lawvm/core"
_FORWARD_REF_MARKER = "# pep649-forward-ref:"


class QuotedAnnotationScanError(RuntimeError):
    """The declared input population could not be scanned or qualified."""


@dataclass(frozen=True)
class QuotedAnnotationHit:
    file: str
    line: int
    kind: str
    symbol: str
    annotation: str
    marker: str

    @property
    def site_key(self) -> str:
        # Lines are diagnostic only; exact annotation and marker are not fungible.
        shape = json.dumps([self.annotation, self.marker], ensure_ascii=True)
        fingerprint = hashlib.sha256(shape.encode("utf-8")).hexdigest()[:16]
        return f"{self.file}:{self.symbol}:{self.kind}:ast={fingerprint}"


def scan_quoted_annotations_source(
    text: str, *, rel_path: str = "<synthetic>"
) -> list[QuotedAnnotationHit]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        raise QuotedAnnotationScanError(f"PY-001 parse failure {rel_path}: {exc}") from exc
    comments = {
        token.start[0]: token.string.removeprefix(_FORWARD_REF_MARKER).strip()
        for token in tokenize.generate_tokens(io.StringIO(text).readline)
        if token.type == tokenize.COMMENT and token.string.startswith(_FORWARD_REF_MARKER)
    }
    hits: list[QuotedAnnotationHit] = []

    class Visitor(ast.NodeVisitor):
        def __init__(self) -> None:
            self.scope: list[str] = []

        def record(self, annotation: ast.expr | None, name: str, kind: str) -> None:
            if isinstance(annotation, ast.Constant) and type(annotation.value) is str:
                hits.append(QuotedAnnotationHit(
                    file=rel_path, line=annotation.lineno, kind=kind,
                    symbol=".".join([*self.scope, name]), annotation=annotation.value,
                    marker=comments.get(annotation.lineno, ""),
                ))

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            self.scope.append(node.name)
            self.generic_visit(node)
            self.scope.pop()

        def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
            self.scope.append(node.name)
            self.record(node.returns, "return", "returns")
            self.generic_visit(node)
            self.scope.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_arg(self, node: ast.arg) -> None:
            self.record(node.annotation, node.arg, "arg")

        def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
            self.record(node.annotation, ast.unparse(node.target), "AnnAssign")
            self.generic_visit(node)

    Visitor().visit(tree)
    return hits


def scan_core_quoted_annotations(repo_root: Path) -> list[QuotedAnnotationHit]:
    root = repo_root / _SCAN_ROOT
    if not root.is_dir():
        raise QuotedAnnotationScanError(f"PY-001 missing scan root: {root}")

    def walk_error(exc: OSError) -> None:
        raise QuotedAnnotationScanError(f"PY-001 inventory failure: {exc}") from exc

    hits: list[QuotedAnnotationHit] = []
    files = sorted(
        directory / name
        for directory, _dirs, names in root.walk(on_error=walk_error)
        for name in names if name.endswith(".py")
    )
    if not files:
        raise QuotedAnnotationScanError(f"PY-001 empty scan root: {root}")
    for path in files:
        rel = str(path.relative_to(repo_root))
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise QuotedAnnotationScanError(f"PY-001 read failure {rel}: {exc}") from exc
        hits.extend(scan_quoted_annotations_source(text, rel_path=rel))
    return hits


def _registered_exception(hit: QuotedAnnotationHit, entry: dict[str, object]) -> bool:
    return (
        hit.marker.startswith("PY-X-") and entry.get("id") == hit.marker
        and entry.get("rule_id") == "PY-001" and entry.get("profile") == "semantic"
        and entry.get("path") == hit.file and entry.get("symbol") == hit.symbol
        and entry.get("mechanism") == "quoted_annotation"
        and entry.get("annotation") == hit.annotation
        and isinstance(entry.get("annotation_consumer"), str)
        and bool(entry["annotation_consumer"])
        and isinstance(entry.get("unresolved_behavior"), str)
        and bool(entry["unresolved_behavior"])
        and isinstance(entry.get("tests"), list) and bool(entry["tests"])
    )


def _debt(hits: list[QuotedAnnotationHit], entries: list[dict[str, object]]) -> list[QuotedAnnotationHit]:
    return [hit for hit in hits if not any(_registered_exception(hit, e) for e in entries)]


def _per_file_counts(hits: list[QuotedAnnotationHit]) -> dict[str, int]:
    return dict(sorted(Counter(hit.file for hit in hits).items()))


def _site_counts(hits: list[QuotedAnnotationHit]) -> dict[str, int]:
    return dict(sorted(Counter(hit.site_key for hit in hits).items()))


def _load_debt(repo_root: Path) -> list[QuotedAnnotationHit]:
    entries = json.loads((repo_root / _REGISTER_PATH).read_text(encoding="utf-8"))["exceptions"]
    return _debt(scan_core_quoted_annotations(repo_root), entries)


def check_quoted_annotation_debt(repo_root: Path) -> list[QuotedAnnotationHit]:
    hits = _load_debt(repo_root)
    baseline = json.loads((repo_root / _BASELINE_PATH).read_text(encoding="utf-8"))
    current = _site_counts(hits)
    expected = baseline["site_multiplicities"]
    if current != expected:
        new = {key: count for key, count in current.items() if count > expected.get(key, 0)}
        removed = {key: count for key, count in expected.items() if count > current.get(key, 0)}
        raise QuotedAnnotationScanError(
            "PY-001 quoted-annotation debt changed; new sites are forbidden and removed "
            f"sites must be retired from the baseline. New: {new}; removed: {removed}"
        )
    return hits


def test_core_does_not_use_pep563_future_annotations() -> None:
    for path in sorted((_REPO_ROOT / _SCAN_ROOT).rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        assert not any(
            isinstance(node, ast.ImportFrom) and node.module == "__future__"
            and any(alias.name == "annotations" for alias in node.names)
            for node in tree.body
        ), f"PY-001 PEP 563 forbidden: {path}"


def test_quoted_annotation_debt_matches_exact_sites() -> None:
    check_quoted_annotation_debt(_REPO_ROOT)


@pytest.mark.parametrize("source,kind,symbol", [
    ('def f(x: "T"): pass', "arg", "f.x"),
    ('def f() -> "T": pass', "returns", "f.return"),
    ('class C:\n    value: "T"', "AnnAssign", "C.value"),
    ('async def f(x: "T"): pass', "arg", "f.x"),
])
def test_whole_quotes_are_found(source: str, kind: str, symbol: str) -> None:
    hit, = scan_quoted_annotations_source(source)
    assert (hit.kind, hit.symbol, hit.annotation) == (kind, symbol, "T")


@pytest.mark.parametrize("source", ['def f(x: int) -> str: pass', 'def f(x: "T" | None): pass'])
def test_nearby_non_whole_quotes(source: str) -> None:
    assert scan_quoted_annotations_source(source) == []


def _example_entry() -> dict[str, object]:
    return dict(id="PY-X-TEST-1", rule_id="PY-001", profile="semantic", path="x.py",
                symbol="f.x", mechanism="quoted_annotation", annotation="T",
                annotation_consumer="test consumer", unresolved_behavior="reject unresolved VALUE",
                tests=["tests/test_quoted_annotation_policy_ratchet.py"])


def test_marker_requires_exact_registered_relation() -> None:
    hit, = scan_quoted_annotations_source(
        'def f(x: "T"): # pep649-forward-ref: PY-X-TEST-1\n    pass', rel_path="x.py")
    entry = _example_entry()
    assert _debt([hit], [entry]) == []
    assert _debt([hit], []) == [hit]
    for field in ("id", "rule_id", "profile", "path", "symbol", "mechanism", "annotation",
                  "annotation_consumer", "unresolved_behavior", "tests"):
        assert _debt([hit], [{**entry, field: ""}]) == [hit], field


def test_marker_text_inside_string_cannot_authorize_exception() -> None:
    hit, = scan_quoted_annotations_source(
        'def f(x: "T", y=" # pep649-forward-ref: PY-X-TEST-1"): pass', rel_path="x.py")
    assert _debt([hit], [_example_entry()]) == [hit]


def test_type_only_name_has_explicit_runtime_consumer_behavior() -> None:
    import annotationlib

    def consumer(value: _AnnotationOnly) -> None:
        pass

    with pytest.raises(NameError, match="_AnnotationOnly"):
        annotationlib.get_annotations(consumer, format=annotationlib.Format.VALUE)
    refs = annotationlib.get_annotations(consumer, format=annotationlib.Format.FORWARDREF)
    assert isinstance(refs["value"], annotationlib.ForwardRef)
    strings = annotationlib.get_annotations(consumer, format=annotationlib.Format.STRING)
    assert strings == {"value": "_AnnotationOnly", "return": "None"}


def _scan_repo(tmp_path: Path, source: str) -> Path:
    root = tmp_path / _SCAN_ROOT
    root.mkdir(parents=True)
    (root / "x.py").write_text(source, encoding="utf-8")
    register = tmp_path / _REGISTER_PATH
    register.parent.mkdir(parents=True)
    register.write_text('{"exceptions": []}', encoding="utf-8")
    (tmp_path / _BASELINE_PATH).write_text('{"site_multiplicities": {}}', encoding="utf-8")
    return root / "x.py"


def test_invalid_source_cannot_be_a_clean_aggregate(tmp_path: Path) -> None:
    path = _scan_repo(tmp_path, "def broken(")
    with pytest.raises(QuotedAnnotationScanError, match=r"parse failure src/lawvm/core/x.py"):
        check_quoted_annotation_debt(tmp_path)
    path.write_text("def valid(x: int): pass", encoding="utf-8")
    assert check_quoted_annotation_debt(tmp_path) == []


@pytest.mark.parametrize("failure", ["missing_root", "empty_root", "read", "encoding"])
def test_inventory_failures_stay_visible(tmp_path: Path, monkeypatch, failure: str) -> None:
    path = _scan_repo(tmp_path, "x = 1")
    if failure in {"missing_root", "empty_root"}:
        path.unlink()
        if failure == "missing_root":
            path.parent.rmdir()
    elif failure == "encoding":
        path.write_bytes(b"\xff")
    else:
        original = Path.read_text
        def refuse(candidate: Path, *args, **kwargs):
            if candidate == path:
                raise PermissionError("denied input")
            return original(candidate, *args, **kwargs)
        monkeypatch.setattr(Path, "read_text", refuse)
    with pytest.raises(QuotedAnnotationScanError, match="PY-001"):
        check_quoted_annotation_debt(tmp_path)


def test_unregistered_marker_fails_through_gate(tmp_path: Path) -> None:
    _scan_repo(tmp_path, 'def f(x: "T"): # pep649-forward-ref: PY-X-NOT-REGISTERED\n    pass')
    with pytest.raises(QuotedAnnotationScanError, match="New:.*f.x"):
        check_quoted_annotation_debt(tmp_path)


def test_debt_sites_are_stable_but_not_fungible() -> None:
    source = 'class C:\n    def f(self, x: "T"): pass\n'
    first = scan_quoted_annotations_source(source)
    assert _site_counts(first) == _site_counts(scan_quoted_annotations_source("\n\n" + source))
    assert _site_counts(first) != _site_counts(scan_quoted_annotations_source(source.replace('"T"', '"U"')))
    assert _site_counts(first) != _site_counts(scan_quoted_annotations_source(source.replace('def f', 'def g')))
    assert list(_site_counts(scan_quoted_annotations_source(source + source)).values()) == [2]


def _update_baseline() -> None:
    hits = _load_debt(_REPO_ROOT)
    payload = {
        "_doc": "Exact-site shrink-only PY-001 debt, including legacy markers; not registered exceptions. Review the delta before updating.",
        "site_multiplicities": _site_counts(hits),
    }
    out = _REPO_ROOT / _BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out} (unreviewed debt={len(hits)})")


if __name__ == "__main__":
    import sys

    if "--update-baseline" in sys.argv:
        _update_baseline()
    else:
        hits = check_quoted_annotation_debt(_REPO_ROOT) if "--check" in sys.argv else _load_debt(_REPO_ROOT)
        print(json.dumps({"unreviewed_debt": len(hits), "per_file": _per_file_counts(hits)}, indent=2))
