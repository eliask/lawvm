#!/usr/bin/env python3
"""Build a deterministic, read-only static complexity ledger.

This is the first measurement seam for the accidental-complexity review in
.  It
deliberately does not claim that a large function is wrong or that a test is
redundant.  It records comparable facts so semantic refactors can start at the
highest-leverage seams and preserve the evidence that matters.

The ledger covers ``src/lawvm`` and (optionally) ``tests``.  Per file it records
physical/non-comment LOC, AST statements, functions, classes, imports, branch
constructs, and maximum control-flow nesting.  With ``--with-roles`` it joins
the existing module-role inventory's live/dead/test-only and Finland replay
axes; it does not reimplement that ownership analysis.

The branch and nesting counts are triage metrics, not legal authority and not a
quality score.  A generated report is therefore a projection: it is useful for
choosing a seam, but it must never be used to authorize replay or delete code by
itself.  Parse failures are returned as explicit records and make the CLI fail
loudly rather than silently dropping a file.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
import tomllib
import tokenize
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

_DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]
_SOURCE_ROOT = Path("src/lawvm")
_TEST_ROOT = Path("tests")
_SCHEMA_ID = "lawvm.complexity_ledger"
_SCHEMA_VERSION = 1

Scope = Literal["source", "test"]


@dataclass(frozen=True, slots=True)
class FunctionComplexity:
    """Function-level complexity facts used for extraction triage."""

    qualified_name: str
    start_line: int
    executable_statements: int
    branch_count: int
    max_control_depth: int


@dataclass(frozen=True, slots=True)
class PublicExportEvidence:
    """Static evidence from a module's literal ``__all__`` declaration."""

    status: Literal["measured", "not_declared", "not_measured"]
    names: tuple[str, ...] = ()
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class EntrypointEvidence:
    """Evidence from the canonical ``pyproject.toml`` script registry."""

    status: Literal["measured", "not_registered", "not_measured"]
    names: tuple[str, ...] = ()
    targets: tuple[str, ...] = ()
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class ModuleImportEvidence:
    """Resolved local import edges plus explicit unresolved dynamic targets."""

    status: Literal["measured", "not_measured"]
    fan_in: tuple[str, ...] = ()
    fan_out: tuple[str, ...] = ()
    unresolved_dynamic_imports: tuple[str, ...] = ()
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class ArtifactReceipt:
    """Content identity for a joined diagnostic artifact."""

    artifact_id: str
    source_path: str
    artifact_version: str


@dataclass(frozen=True, slots=True)
class RoleInventoryJoin:
    """Validated adapter result from the canonical module-role inventory."""

    modules: dict[str, dict[str, object]]
    receipts: tuple[ArtifactReceipt, ...]
    replay_provenance: dict[str, object]


@dataclass(frozen=True, slots=True)
class FileComplexity:
    """Static metrics for one Python file.

    ``statement_count`` and ``branch_count`` are AST facts.  ``code_loc`` is a
    lexical approximation that excludes blank/comment-only lines; multiline
    strings remain code because they are executable data in Python's grammar.
    """

    path: str
    scope: Scope
    byte_count: int
    physical_loc: int
    code_loc: int
    statement_count: int
    function_count: int
    class_count: int
    import_count: int
    branch_count: int
    max_control_depth: int
    functions: tuple[FunctionComplexity, ...]
    public_exports: PublicExportEvidence
    entrypoints: EntrypointEvidence
    import_evidence: ModuleImportEvidence

    @property
    def triage_score(self) -> int:
        """Stable prioritisation aid; not a semantic or correctness score."""

        return (
            self.statement_count
            + 3 * self.branch_count
            + 5 * self.max_control_depth
        )


@dataclass(frozen=True, slots=True)
class ParseFailure:
    """A source file that could not be parsed for the ledger."""

    path: str
    error_type: str
    message: str


def _code_loc(text: str) -> int:
    """Count physical lines containing at least one non-comment token."""

    code_lines: set[int] = set()
    try:
        tokens = tokenize.generate_tokens(iter(text.splitlines(keepends=True)).__next__)
        for token in tokens:
            if token.type in {
                tokenize.ENCODING,
                tokenize.ENDMARKER,
                tokenize.NL,
                tokenize.NEWLINE,
                tokenize.INDENT,
                tokenize.DEDENT,
            }:
                continue
            if token.type == tokenize.COMMENT:
                continue
            code_lines.add(token.start[0])
    except (IndentationError, tokenize.TokenError) as exc:
        # Parsing will report the authoritative failure.  Keep this helper
        # total for callers that want to inspect malformed text independently.
        del exc
        return sum(1 for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#"))
    return len(code_lines)


_BRANCH_NODES: tuple[type[ast.AST], ...] = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.Match,
    ast.IfExp,
    ast.BoolOp,
    ast.comprehension,
)
_CONTROL_NODES: tuple[type[ast.AST], ...] = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.With,
    ast.AsyncWith,
    ast.Match,
    ast.comprehension,
)


class _MetricVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.statement_count = 0
        self.function_count = 0
        self.class_count = 0
        self.import_count = 0
        self.branch_count = 0
        self.max_control_depth = 0
        self._control_depth = 0

    def generic_visit(self, node: ast.AST) -> None:
        if isinstance(node, ast.stmt):
            self.statement_count += 1
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.function_count += 1
        elif isinstance(node, ast.ClassDef):
            self.class_count += 1
        if isinstance(node, ast.Import):
            self.import_count += len(node.names)
        elif isinstance(node, ast.ImportFrom):
            self.import_count += len(node.names)
        if isinstance(node, _BRANCH_NODES):
            self.branch_count += (
                max(0, len(node.values) - 1)
                if isinstance(node, ast.BoolOp)
                else 1
            )
        is_control = isinstance(node, _CONTROL_NODES)
        if is_control:
            self._control_depth += 1
            self.max_control_depth = max(self.max_control_depth, self._control_depth)
        super().generic_visit(node)
        if is_control:
            self._control_depth -= 1


class _ScopedFunctionVisitor(ast.NodeVisitor):
    """Count only the body owned by one function, excluding nested scopes."""

    def __init__(self, root: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._root = root
        self.statement_count = 0
        self.branch_count = 0
        self.max_control_depth = 0
        self._control_depth = 0

    def measure(self) -> FunctionComplexity:
        for statement in self._root.body:
            self.visit(statement)
        return FunctionComplexity(
            qualified_name="",
            start_line=self._root.lineno,
            executable_statements=self.statement_count,
            branch_count=self.branch_count,
            max_control_depth=self.max_control_depth,
        )

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        if node is self._root:
            for statement in node.body:
                self.visit(statement)
            return
        self.statement_count += 1

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        if node is self._root:
            for statement in node.body:
                self.visit(statement)
            return
        self.statement_count += 1

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        # A nested class declaration is an executable statement, but its body
        # belongs to a different scope and must not inflate this function.
        self.statement_count += 1

    def generic_visit(self, node: ast.AST) -> None:
        if isinstance(node, ast.stmt):
            self.statement_count += 1
        if isinstance(node, _BRANCH_NODES):
            self.branch_count += (
                max(0, len(node.values) - 1)
                if isinstance(node, ast.BoolOp)
                else 1
            )
        is_control = isinstance(node, _CONTROL_NODES)
        if is_control:
            self._control_depth += 1
            self.max_control_depth = max(self.max_control_depth, self._control_depth)
        super().generic_visit(node)
        if is_control:
            self._control_depth -= 1


def _iter_function_nodes(
    tree: ast.AST,
    module_name: str,
) -> tuple[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef], ...]:
    """Return deterministic qualified function names, including nested scopes."""

    found: list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]] = []

    def walk(node: ast.AST, scope: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualified = ".".join((*scope, child.name))
                found.append((qualified, child))
                walk(child, (*scope, child.name))
            elif isinstance(child, ast.ClassDef):
                walk(child, (*scope, child.name))
            else:
                walk(child, scope)

    walk(tree, (module_name,))
    return tuple(sorted(found, key=lambda item: (item[1].lineno, item[0])))


def _function_metrics(tree: ast.AST, module_name: str) -> tuple[FunctionComplexity, ...]:
    metrics: list[FunctionComplexity] = []
    for qualified_name, node in _iter_function_nodes(tree, module_name):
        measured = _ScopedFunctionVisitor(node).measure()
        metrics.append(
            FunctionComplexity(
                qualified_name=qualified_name,
                start_line=measured.start_line,
                executable_statements=measured.executable_statements,
                branch_count=measured.branch_count,
                max_control_depth=measured.max_control_depth,
            )
        )
    return tuple(metrics)


def _scope_for_path(path: Path, repo_root: Path) -> Scope | None:
    rel = path.resolve().relative_to(repo_root.resolve())
    if rel.parts[:2] == ("src", "lawvm"):
        return "source"
    if rel.parts and rel.parts[0] == "tests":
        return "test"
    return None


def _iter_python_files(repo_root: Path, scope: Scope | None) -> list[tuple[Path, Scope]]:
    roots: tuple[tuple[Path, Scope], ...] = (
        (repo_root / _SOURCE_ROOT, "source"),
        (repo_root / _TEST_ROOT, "test"),
    )
    files: list[tuple[Path, Scope]] = []
    for root, root_scope in roots:
        if scope is not None and root_scope != scope:
            continue
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            if any(part in {"__pycache__", ".git"} for part in path.parts):
                continue
            files.append((path, root_scope))
    return files


def _module_name(path: str) -> str:
    """Convert ``src/lawvm/foo.py`` to its import-graph module name."""

    rel = Path(path)
    if rel.parts[:2] != ("src", "lawvm"):
        return ""
    parts = list(rel.with_suffix("").parts[2:])
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(("lawvm", *parts))


def _artifact_receipt(
    repo_root: Path,
    relative_path: Path,
    artifact_id: str,
) -> ArtifactReceipt:
    path = repo_root / relative_path
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise OSError(
            f"cannot read {artifact_id} artifact {relative_path}: {exc}"
        ) from exc
    return ArtifactReceipt(
        artifact_id=artifact_id,
        source_path=relative_path.as_posix(),
        artifact_version=f"sha256:{digest}",
    )


def _literal_string_sequence(node: ast.AST) -> tuple[str, ...] | None:
    if not isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return None
    values: list[str] = []
    for element in node.elts:
        if not isinstance(element, ast.Constant) or not isinstance(element.value, str):
            return None
        values.append(element.value)
    return tuple(sorted(values)) if isinstance(node, ast.Set) else tuple(values)


def _public_export_evidence(tree: ast.AST) -> PublicExportEvidence:
    declarations: list[tuple[str, ...]] = []
    dynamic = False
    body = getattr(tree, "body", ())
    if not isinstance(body, list):
        return PublicExportEvidence(
            status="not_measured",
            reason="module AST has no inspectable top-level body",
        )
    for node in body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__all__"
            for target in node.targets
        ):
            values = _literal_string_sequence(node.value)
            if values is None:
                dynamic = True
            else:
                declarations.append(values)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id != "__all__":
                continue
            values = _literal_string_sequence(node.value) if node.value is not None else None
            if values is None:
                dynamic = True
            else:
                declarations.append(values)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            if node.target.id == "__all__":
                values = _literal_string_sequence(node.value)
                if values is None:
                    dynamic = True
                else:
                    declarations.append(values)
    if declarations and not dynamic:
        names = tuple(dict.fromkeys(name for declaration in declarations for name in declaration))
        return PublicExportEvidence(status="measured", names=names)
    if dynamic:
        return PublicExportEvidence(
            status="not_measured",
            reason="__all__ exists but is not a literal string sequence",
        )
    return PublicExportEvidence(status="not_declared", reason="module has no __all__ declaration")


def _entrypoint_evidence(
    repo_root: Path,
    module_name: str,
) -> EntrypointEvidence:
    path = repo_root / "pyproject.toml"
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return EntrypointEvidence(
            status="not_measured",
            reason="pyproject.toml is unavailable",
        )
    project = data.get("project")
    if not isinstance(project, dict):
        raise TypeError("pyproject.toml project table is not a mapping")
    raw_scripts = project.get("scripts", {})
    if not isinstance(raw_scripts, dict):
        raise TypeError("pyproject.toml project.scripts is not a mapping")
    names: list[str] = []
    targets: list[str] = []
    for raw_name, raw_target in sorted(raw_scripts.items(), key=lambda item: str(item[0])):
        if not isinstance(raw_name, str) or not isinstance(raw_target, str):
            raise TypeError("pyproject.toml project.scripts entries must be strings")
        target_module = raw_target.split(":", 1)[0]
        if target_module == module_name:
            names.append(raw_name)
            targets.append(raw_target)
    if not names:
        return EntrypointEvidence(status="not_registered")
    return EntrypointEvidence(
        status="measured",
        names=tuple(names),
        targets=tuple(targets),
    )


def _import_evidence(repo_root: Path) -> dict[str, ModuleImportEvidence]:
    """Join the canonical static import graph and expose unresolved dynamics."""

    src_root = repo_root / _SOURCE_ROOT
    if not (src_root.exists() and (repo_root / "scripts/inventory_module_roles.py").is_file()):
        return {}

    root_text = str(repo_root)
    added = root_text not in sys.path
    if added:
        sys.path.insert(0, root_text)
    from scripts import inventory_module_roles

    try:
        graph = inventory_module_roles.build_import_graph(src_root)
    finally:
        if added and sys.path and sys.path[0] == root_text:
            sys.path.pop(0)
    raw_modules = graph.get("modules")
    raw_edges = graph.get("edges")
    raw_dynamic = graph.get("dynamic_targets")
    if not isinstance(raw_modules, list) or not all(isinstance(module, str) for module in raw_modules):
        raise TypeError("module-role import graph returned invalid modules")
    if not isinstance(raw_edges, dict) or not isinstance(raw_dynamic, dict):
        raise TypeError("module-role import graph returned invalid edge maps")
    modules: set[str] = {module for module in raw_modules if isinstance(module, str)}
    if len(modules) != len(raw_modules):
        raise TypeError("module-role import graph modules contain a non-string value")
    edges: dict[str, tuple[str, ...]] = {}
    dynamic: dict[str, tuple[str, ...]] = {}
    for module in sorted(modules):
        raw_out = raw_edges.get(module, [])
        raw_targets = raw_dynamic.get(module, [])
        if not isinstance(raw_out, list) or not all(isinstance(target, str) for target in raw_out):
            raise TypeError(f"import graph edge list for {module!r} is invalid")
        if not isinstance(raw_targets, list) or not all(isinstance(target, str) for target in raw_targets):
            raise TypeError(f"dynamic import list for {module!r} is invalid")
        edges[module] = tuple(sorted(target for target in raw_out if target in modules))
        dynamic[module] = tuple(sorted(set(raw_targets)))
    reverse: dict[str, set[str]] = {module: set() for module in modules}
    for importer, targets in edges.items():
        for target in targets:
            reverse[target].add(importer)
    return {
        module: ModuleImportEvidence(
            status="measured",
            fan_in=tuple(sorted(reverse[module])),
            fan_out=edges[module],
            unresolved_dynamic_imports=tuple(
                target for target in dynamic[module] if target not in modules
            ),
        )
        for module in sorted(modules)
    }


def _role_map(repo_root: Path) -> RoleInventoryJoin:
    """Join the existing module-role/replay inventories without reclassification."""

    root_text = str(repo_root)
    added = root_text not in sys.path
    if added:
        sys.path.insert(0, root_text)
    from scripts import inventory_module_roles

    try:
        state = inventory_module_roles.scan_module_roles(repo_root)
    finally:
        if added and sys.path and sys.path[0] == root_text:
            sys.path.pop(0)
    raw_modules = state.get("modules")
    replay_provenance = state.get("replay_provenance")
    if not isinstance(raw_modules, dict):
        raise TypeError("module-role inventory returned a non-mapping modules field")
    if not isinstance(replay_provenance, dict):
        raise TypeError("module-role inventory returned invalid replay provenance")
    modules = {
        module: value
        for module, value in raw_modules.items()
        if isinstance(module, str) and isinstance(value, dict)
    }
    receipts = (
        _artifact_receipt(
            repo_root,
            inventory_module_roles.BASELINE_PATH,
            "module_roles_baseline",
        ),
        _artifact_receipt(
            repo_root,
            inventory_module_roles.REPLAY_COVERAGE_PATH,
            "replay_coverage_snapshot",
        ),
    )
    return RoleInventoryJoin(
        modules=modules,
        receipts=receipts,
        replay_provenance=replay_provenance,
    )


def _qualified_module_name(path: str, scope: Scope) -> str:
    if scope == "source":
        return _module_name(path)
    rel = Path(path).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _row_int(row: dict[str, object], key: str) -> int:
    value = row.get(key)
    if not isinstance(value, int):
        raise TypeError(f"complexity row field {key!r} is not an integer")
    return value


def _row_str(row: dict[str, object], key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str):
        raise TypeError(f"complexity row field {key!r} is not a string")
    return value


def _report_rows(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        raise TypeError("complexity report files must be a list of mappings")
    rows: list[dict[str, object]] = []
    for row in value:
        if not isinstance(row, dict):
            raise TypeError("complexity report files must be a list of mappings")
        normalized: dict[str, object] = {}
        for key, item in row.items():
            if not isinstance(key, str):
                raise TypeError("complexity report row keys must be strings")
            normalized[key] = item
        rows.append(normalized)
    return rows


def _failure_rows(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        raise TypeError("complexity report parse_failures must be a list")
    rows: list[dict[str, object]] = []
    for row in value:
        if not isinstance(row, dict):
            raise TypeError("complexity report parse_failures must contain mappings")
        normalized: dict[str, object] = {}
        for key, item in row.items():
            if not isinstance(key, str):
                raise TypeError("complexity failure keys must be strings")
            normalized[key] = item
        rows.append(normalized)
    return rows


def collect_complexity(
    repo_root: Path | None = None,
    *,
    scope: Scope | None = None,
    with_roles: bool = False,
) -> tuple[tuple[FileComplexity, ...], tuple[ParseFailure, ...]]:
    """Collect sorted file metrics and explicit parse failures."""

    root = (repo_root or _DEFAULT_REPO_ROOT).resolve()
    metrics: list[FileComplexity] = []
    failures: list[ParseFailure] = []
    import_index = _import_evidence(root)
    for path, file_scope in _iter_python_files(root, scope):
        rel = path.relative_to(root).as_posix()
        try:
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text, filename=rel)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            failures.append(
                ParseFailure(
                    path=rel,
                    error_type=type(exc).__name__,
                    message=str(exc),
                )
            )
            continue
        visitor = _MetricVisitor()
        visitor.visit(tree)
        module_name = _qualified_module_name(rel, file_scope)
        import_record = import_index.get(
            module_name,
            ModuleImportEvidence(
                status="not_measured",
                reason="static import graph unavailable for this repository root or scope",
            ),
        )
        metrics.append(
            FileComplexity(
                path=rel,
                scope=file_scope,
                byte_count=len(text.encode("utf-8")),
                physical_loc=len(text.splitlines()),
                code_loc=_code_loc(text),
                statement_count=visitor.statement_count,
                function_count=visitor.function_count,
                class_count=visitor.class_count,
                import_count=visitor.import_count,
                branch_count=visitor.branch_count,
                max_control_depth=visitor.max_control_depth,
                functions=_function_metrics(tree, module_name),
                public_exports=_public_export_evidence(tree),
                entrypoints=(
                    _entrypoint_evidence(root, module_name)
                    if file_scope == "source"
                    else EntrypointEvidence(
                        status="not_measured",
                        reason="entrypoint registry applies to production modules only",
                    )
                ),
                import_evidence=import_record,
            )
        )
    metrics.sort(key=lambda item: item.path)
    failures.sort(key=lambda item: item.path)
    return tuple(metrics), tuple(failures)


def build_report(
    repo_root: Path | None = None,
    *,
    scope: Scope | None = None,
    with_roles: bool = False,
) -> dict[str, object]:
    """Return the JSON-safe ledger projection."""

    root = (repo_root or _DEFAULT_REPO_ROOT).resolve()
    metrics, failures = collect_complexity(root, scope=scope, with_roles=with_roles)
    rows: list[dict[str, object]] = []
    roles = _role_map(root) if with_roles else None
    for metric in metrics:
        row = asdict(metric)
        row["triage_score"] = metric.triage_score
        if metric.scope == "source" and roles is not None:
            role = roles.modules.get(_module_name(metric.path))
            if role is None:
                row["role_residual"] = "module_missing_from_role_inventory"
            else:
                row["classification"] = role["classification"]
                row["importer_kind"] = role["importer_kind"]
                row["replay_exercised"] = role["replay_exercised"]
        rows.append(row)

    function_rows = [
        function
        for metric in metrics
        for function in metric.functions
    ]
    ranked_functions = sorted(
        function_rows,
        key=lambda function: (
            -function.executable_statements,
            -function.branch_count,
            function.qualified_name,
        ),
    )
    associations: dict[str, object]
    if roles is None:
        associations = {
            "status": "not_measured",
            "reason": "--with-roles was not requested",
        }
    else:
        associations = {
            "status": "measured",
            "artifacts": [asdict(receipt) for receipt in roles.receipts],
            "replay_provenance": roles.replay_provenance,
        }

    def ranked(key: str) -> list[str]:
        return [
            _row_str(row, "path")
            for row in sorted(
                rows,
                key=lambda row: (-_row_int(row, key), _row_str(row, "path")),
            )
        ]

    return {
        "schema": f"{_SCHEMA_ID}.v{_SCHEMA_VERSION}",
        "schema_id": _SCHEMA_ID,
        "schema_version": _SCHEMA_VERSION,
        "scope": scope or "all",
        "with_roles": with_roles,
        "files": rows,
        "parse_failures": [asdict(failure) for failure in failures],
        "summary": {
            "file_count": len(rows),
            "source_file_count": sum(row["scope"] == "source" for row in rows),
            "test_file_count": sum(row["scope"] == "test" for row in rows),
            "physical_loc": sum(_row_int(row, "physical_loc") for row in rows),
            "code_loc": sum(_row_int(row, "code_loc") for row in rows),
            "statement_count": sum(_row_int(row, "statement_count") for row in rows),
            "function_count": len(function_rows),
            "unresolved_dynamic_import_count": sum(
                len(metric.import_evidence.unresolved_dynamic_imports)
                for metric in metrics
            ),
            "parse_failure_count": len(failures),
        },
        "associations": associations,
        "rankings": {
            "by_statement_count": ranked("statement_count"),
            "by_branch_count": ranked("branch_count"),
            "by_max_control_depth": ranked("max_control_depth"),
            "by_triage_score": ranked("triage_score"),
            "by_function_statement_count": [
                function.qualified_name for function in ranked_functions
            ],
        },
    }


def _print_table(report: dict[str, object], top: int) -> None:
    rows = _report_rows(report.get("files"))
    ranked_rows = sorted(
        rows,
        key=lambda row: (-_row_int(row, "triage_score"), _row_str(row, "path")),
    )[:top]
    print("scope  triage  stmts  branches  depth  code_loc  path")
    for row in ranked_rows:
        scope = _row_str(row, "scope")
        triage_score = _row_int(row, "triage_score")
        statement_count = _row_int(row, "statement_count")
        branch_count = _row_int(row, "branch_count")
        max_control_depth = _row_int(row, "max_control_depth")
        code_loc = _row_int(row, "code_loc")
        path = _row_str(row, "path")
        print(
            f"{scope:<6} {triage_score:>6} {statement_count:>6} "
            f"{branch_count:>8} {max_control_depth:>6} "
            f"{code_loc:>8}  {path}"
        )
    failures = _failure_rows(report.get("parse_failures"))
    if failures:
        print(f"parse failures: {len(failures)}", flush=True)
        for failure in failures:
            print(
                f"  {_row_str(failure, 'path')}: "
                f"{_row_str(failure, 'error_type')}: "
                f"{_row_str(failure, 'message')}"
            )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("source", "test", "all"), default="all")
    parser.add_argument("--with-roles", action="store_true")
    parser.add_argument("--top", type=int, default=25)
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--out", type=Path, default=None, metavar="PATH")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.top < 1:
        raise SystemExit("--top must be positive")
    selected_scope: Scope | None = None if args.scope == "all" else args.scope
    report = build_report(scope=selected_scope, with_roles=args.with_roles)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    if args.as_json:
        print(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        _print_table(report, args.top)
    return 1 if report["parse_failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
