#!/usr/bin/env python3
"""Census structural pattern matching for TASK-102 Packet1 #3.

Scans semantic-profile roots (core + substrate) for ``match`` / ``case`` /
``match_args`` usage and flags departures from the selected PY-142 profile.
Evidence only — does not amend the standard or authorize replay.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)

SCHEMA_ID = "lawvm.structural_pattern_matching_inventory"
SCHEMA_VERSION = 1

_SIDE_EFFECT_HINTS = (
    "open(",
    "os.environ",
    "getenv",
    "time.",
    "datetime.",
    "random.",
    "uuid.",
    "global ",
    "self._cache",
    "self._mut",
)


@dataclass(frozen=True, slots=True)
class MatchCaseRecord:
    path: str
    line: int
    subject: str
    case_index: int
    pattern_kind: str
    pattern_detail: str
    has_guard: bool
    has_assert_never: bool
    is_wildcard: bool


@dataclass(frozen=True, slots=True)
class MatchStatementRecord:
    path: str
    line: int
    subject: str
    case_count: int
    pattern_kinds: tuple[str, ...]
    has_wildcard: bool
    has_assert_never_arm: bool
    positional_class_pattern: bool
    mapping_pattern: bool
    sequence_pattern: bool
    guarded_case: bool


@dataclass(frozen=True, slots=True)
class MatchArgsRecord:
    path: str
    line: int
    class_name: str
    explicit_match_args: bool
    match_args_value: bool | None


@dataclass(frozen=True, slots=True)
class ViolationRecord:
    code: str
    path: str
    line: int
    detail: str


def _decorator_name(deco: ast.expr) -> str:
    if isinstance(deco, ast.Call):
        func = deco.func
    else:
        func = deco
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        parts: list[str] = []
        cur: ast.AST = func
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        return ".".join(reversed(parts))
    return ""


def _unparse(node: ast.AST) -> str:
    if hasattr(ast, "unparse"):
        return ast.unparse(node)
    return type(node).__name__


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


def _is_wildcard_pattern(node: ast.pattern | None) -> bool:
    if node is None:
        return True
    if isinstance(node, ast.MatchAs) and node.pattern is None:
        return True
    if isinstance(node, ast.MatchStar):
        return True
    if isinstance(node, ast.MatchOr):
        return all(_is_wildcard_pattern(pattern) for pattern in node.patterns)
    return False


def _pattern_kind(node: ast.pattern) -> tuple[str, str]:
    if isinstance(node, ast.MatchClass):
        detail = _unparse(node.cls)
        if node.patterns:
            detail = f"{detail} positional={len(node.patterns)}"
        if node.kwd_patterns:
            keys = ",".join(key.arg or "?" for key in node.kwd_patterns)
            detail = f"{detail} keywords={keys}"
        return "class", detail
    if isinstance(node, ast.MatchMapping):
        return "mapping", f"keys={len(node.keys)}"
    if isinstance(node, ast.MatchSequence):
        return "sequence", f"len={len(node.patterns)}"
    if isinstance(node, ast.MatchValue):
        return "value", _unparse(node.value)
    if isinstance(node, ast.MatchAs):
        if node.pattern is None:
            return "wildcard", node.name or "_"
        return "as", node.name or "?"
    if isinstance(node, ast.MatchOr):
        return "or", f"arms={len(node.patterns)}"
    if isinstance(node, ast.MatchStar):
        return "star", node.name or "*"
    if isinstance(node, ast.MatchSingleton):
        return "singleton", repr(node.value)
    return type(node).__name__, ""


def _guard_side_effect_hints(guard: ast.expr | None) -> tuple[str, ...]:
    if guard is None:
        return ()
    text = _unparse(guard)
    return tuple(h for h in _SIDE_EFFECT_HINTS if h in text)


def _dataclass_match_args(class_node: ast.ClassDef) -> tuple[bool, bool, bool | None]:
    for deco in class_node.decorator_list:
        name = _decorator_name(deco)
        if name not in {"dataclass", "dataclasses.dataclass"}:
            continue
        if not isinstance(deco, ast.Call):
            return True, False, None
        for keyword in deco.keywords:
            if keyword.arg == "match_args":
                if isinstance(keyword.value, ast.Constant) and isinstance(
                    keyword.value.value, bool
                ):
                    return True, True, keyword.value.value
                return True, True, None
        return True, False, None
    return False, False, None


class _MatchVisitor(ast.NodeVisitor):
    def __init__(self, *, path: str) -> None:
        self.path = path
        self.match_statements: list[MatchStatementRecord] = []
        self.match_cases: list[MatchCaseRecord] = []
        self.match_args_rows: list[MatchArgsRecord] = []
        self.violations: list[ViolationRecord] = []

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        is_dataclass, explicit, value = _dataclass_match_args(node)
        if is_dataclass:
            self.match_args_rows.append(
                MatchArgsRecord(
                    path=self.path,
                    line=node.lineno,
                    class_name=node.name,
                    explicit_match_args=explicit,
                    match_args_value=value,
                )
            )
            if explicit and value is True:
                self.violations.append(
                    ViolationRecord(
                        code="MATCH_ARGS_TRUE",
                        path=self.path,
                        line=node.lineno,
                        detail=f"{node.name} sets match_args=True",
                    )
                )
            if not explicit:
                self.violations.append(
                    ViolationRecord(
                        code="MATCH_ARGS_MISSING",
                        path=self.path,
                        line=node.lineno,
                        detail=f"{node.name} omits match_args=False",
                    )
                )
        self.generic_visit(node)

    def visit_Match(self, node: ast.Match) -> None:
        subject = _unparse(node.subject)
        kinds: list[str] = []
        has_wildcard = False
        has_assert_never_arm = False
        positional_class = False
        mapping_pattern = False
        sequence_pattern = False
        guarded_case = False

        for index, case in enumerate(node.cases, start=1):
            kind, detail = _pattern_kind(case.pattern)
            kinds.append(kind)
            wildcard = _is_wildcard_pattern(case.pattern)
            assert_never = _body_has_assert_never(case.body)
            if wildcard:
                has_wildcard = True
            if assert_never:
                has_assert_never_arm = True
            if case.guard is not None:
                guarded_case = True
                hints = _guard_side_effect_hints(case.guard)
                if hints:
                    self.violations.append(
                        ViolationRecord(
                            code="GUARD_SIDE_EFFECT_HINT",
                            path=self.path,
                            line=case.pattern.lineno,
                            detail=f"case {index}: {','.join(hints)}",
                        )
                    )
            if isinstance(case.pattern, ast.MatchClass) and case.pattern.patterns:
                positional_class = True
                self.violations.append(
                    ViolationRecord(
                        code="POSITIONAL_CLASS_PATTERN",
                        path=self.path,
                        line=case.pattern.lineno,
                        detail=detail,
                    )
                )
            if isinstance(case.pattern, ast.MatchMapping):
                mapping_pattern = True
                self.violations.append(
                    ViolationRecord(
                        code="MAPPING_PATTERN",
                        path=self.path,
                        line=case.pattern.lineno,
                        detail=detail,
                    )
                )
            if isinstance(case.pattern, ast.MatchSequence):
                sequence_pattern = True
                self.violations.append(
                    ViolationRecord(
                        code="SEQUENCE_PATTERN",
                        path=self.path,
                        line=case.pattern.lineno,
                        detail=detail,
                    )
                )
            self.match_cases.append(
                MatchCaseRecord(
                    path=self.path,
                    line=case.pattern.lineno,
                    subject=subject,
                    case_index=index,
                    pattern_kind=kind,
                    pattern_detail=detail,
                    has_guard=case.guard is not None,
                    has_assert_never=assert_never,
                    is_wildcard=wildcard,
                )
            )

        self.match_statements.append(
            MatchStatementRecord(
                path=self.path,
                line=node.lineno,
                subject=subject,
                case_count=len(node.cases),
                pattern_kinds=tuple(kinds),
                has_wildcard=has_wildcard,
                has_assert_never_arm=has_assert_never_arm,
                positional_class_pattern=positional_class,
                mapping_pattern=mapping_pattern,
                sequence_pattern=sequence_pattern,
                guarded_case=guarded_case,
            )
        )
        self.generic_visit(node)


def _scan_file(path: Path, repo_root: Path) -> tuple[_MatchVisitor, str | None]:
    rel = path.relative_to(repo_root).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        return _MatchVisitor(path=rel), f"syntax_error:{rel}:{exc.lineno}"
    visitor = _MatchVisitor(path=rel)
    visitor.visit(tree)
    return visitor, None


def _scan_roots(roots: tuple[Path, ...], repo_root: Path) -> dict[str, object]:
    statements: list[MatchStatementRecord] = []
    cases: list[MatchCaseRecord] = []
    match_args_rows: list[MatchArgsRecord] = []
    violations: list[ViolationRecord] = []
    residuals: list[str] = []

    for root in roots:
        if not root.exists():
            residuals.append(f"missing_root:{root}")
            continue
        for path in sorted(root.rglob("*.py")):
            visitor, residual = _scan_file(path, repo_root)
            if residual:
                residuals.append(residual)
            statements.extend(visitor.match_statements)
            cases.extend(visitor.match_cases)
            match_args_rows.extend(visitor.match_args_rows)
            violations.extend(visitor.violations)

    pattern_kind_counts = Counter(kind for row in cases for kind in [row.pattern_kind])
    violation_counts = Counter(v.code for v in violations)
    explicit_false = sum(
        1 for row in match_args_rows if row.explicit_match_args and row.match_args_value is False
    )
    explicit_true = sum(
        1 for row in match_args_rows if row.explicit_match_args and row.match_args_value is True
    )
    missing_match_args = sum(1 for row in match_args_rows if not row.explicit_match_args)

    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "match_statement_count": len(statements),
        "match_statement_files": len({row.path for row in statements}),
        "match_case_count": len(cases),
        "pattern_kind_counts": dict(sorted(pattern_kind_counts.items())),
        "match_args_dataclass_count": len(match_args_rows),
        "match_args_explicit_false": explicit_false,
        "match_args_explicit_true": explicit_true,
        "match_args_missing": missing_match_args,
        "violation_counts": dict(sorted(violation_counts.items())),
        "violations_sample": [asdict(v) for v in violations[:25]],
        "match_statements": [asdict(row) for row in statements],
        "match_cases_sample": [asdict(row) for row in cases[:20]],
        "residuals": residuals,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit full JSON report to stdout",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=_REPO_ROOT,
        help="Repository root (default: parent of scripts/)",
    )
    args = parser.parse_args()
    report = _scan_roots(_DEFAULT_ROOTS, args.repo_root)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(
            "match statements:",
            report["match_statement_count"],
            "in",
            report["match_statement_files"],
            "files",
        )
        print("pattern kinds:", report["pattern_kind_counts"])
        print(
            "dataclass match_args:",
            f"explicit_false={report['match_args_explicit_false']}",
            f"explicit_true={report['match_args_explicit_true']}",
            f"missing={report['match_args_missing']}",
        )
        print("violations:", report["violation_counts"])
        if report["residuals"]:
            print("residuals:", report["residuals"])
    return 1 if report["residuals"] else 0


if __name__ == "__main__":
    sys.exit(main())
