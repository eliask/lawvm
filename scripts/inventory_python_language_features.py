#!/usr/bin/env python3
"""Inventory Python-language mechanisms and join them to LawVM module roles.

This is a read-only AST census for the Python audit (L1).  It records feature
occurrences with a path, line, role, and bounded detail; it does not interpret a
feature as a defect and it never changes replay, authority, or a baseline.

The role join is deliberately separate from the feature detector.  The existing
module-role inventory supplies the replay/projection cone and production role;
this scanner supplies the language mechanism.  A feature that is acceptable in
``tooling`` or ``tests`` therefore does not get confused with the same syntax in
the deterministic semantic cone.
"""

import argparse
import ast
import io
import json
import sys
import tokenize
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, cast

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.python_language_features"
SCHEMA_VERSION = 1

ROLE_NAMES: tuple[str, ...] = (
    "semantic_cone",
    "projection_storage",
    "frontend_parser",
    "tooling",
    "tests",
    "generated",
    "core_support",
    "other_source",
)

CORE_BUDGET_SCAN_ROOT = "src/lawvm/core"
CORE_BUDGET_FEATURES: tuple[str, ...] = ("typing_any_or_object", "cast")

_FEATURES: tuple[str, ...] = (
    "assert",
    "async_task_or_group",
    "built_in_hash",
    "cached_property",
    "cache_decorator",
    "cast",
    "comprehension",
    "comprehension_with_filter",
    "contextlib_suppress",
    "copy_deepcopy",
    "custom_eq_hash_order",
    "dataclass",
    "dataclass_inheritance",
    "dataclass_kw_only",
    "dataclass_match_args",
    "dataclass_order",
    "dataclass_slots",
    "dataclass_unsafe_hash",
    "dataclass_frozen",
    "dataclasses_asdict_astuple",
    "dataclasses_replace",
    "dynamic_import",
    "environment_or_locale_read",
    "eval_exec_compile",
    "exception_control_flow_in_finally",
    "future_annotations",
    "generator_public_function",
    "json_decoder_without_strict_hooks",
    "legacy_typing_alias",
    "mapping_any",
    "match_statement",
    "module_mutable_global",
    "module_registry_global",
    "open_without_explicit_encoding",
    "order_next_iter_or_pop",
    "pickle_family",
    "positional_class_pattern",
    "protocol_or_typed_dict",
    "reflection",
    "runtime_checkable_protocol",
    "set_or_dict_order_selection",
    "subprocess_shell_true",
    "time_or_random_read",
    "type_ignore",
    "typing_any_or_object",
    "typing_extensions",
    "wide_exception_handler",
)

_LEGACY_TYPING = frozenset(
    {"Dict", "FrozenSet", "Iterable", "List", "Mapping", "Optional", "Sequence", "Set", "Tuple"}
)
_REFLECTION_NAMES = frozenset({"getattr", "hasattr", "setattr", "delattr", "vars"})
_PICKLE_MODULES = frozenset({"cloudpickle", "dill", "marshal", "pickle", "shelve"})
_TIME_RANDOM_MODULES = frozenset({"locale", "random", "time"})
_PROJECTION_TOKENS = frozenset(
    {"contract", "export", "parquet", "projection", "schema", "serialization", "sqlite", "storage", "wire"}
)

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FeatureOccurrence:
    """One located syntax occurrence; this is evidence, not a finding."""

    path: str
    module: str
    role: str
    feature: str
    line: int
    column: int
    detail: str


def _call_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        base = _call_name(func.value)
        return f"{base}.{func.attr}" if base else func.attr
    return ""


def _name_text(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _name_text(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return ""


def _constant_bool(node: ast.expr) -> bool | None:
    if isinstance(node, ast.Constant) and type(node.value) is bool:
        return node.value
    return None


def _module_name(path: Path, root: Path) -> str:
    rel = path.relative_to(root)
    if rel.parts and rel.parts[0] == "src":
        parts = list(rel.with_suffix("").parts)
        if len(parts) >= 2 and parts[:2] == ["src", "lawvm"]:
            parts = parts[2:]
        elif parts and parts[0] == "src":
            parts = parts[1:]
        if parts and parts[-1] == "__init__":
            parts.pop()
        return ".".join(("lawvm", *parts))
    return ".".join(rel.with_suffix("").parts)


def _role_for_path(path: Path, root: Path, module: str, cone: frozenset[str]) -> str:
    rel = path.relative_to(root)
    parts = rel.parts
    if "generated" in parts or path.stem.endswith("_generated"):
        return "generated"
    if parts and parts[0] == "tests":
        return "tests"
    if parts and parts[0] in {"scripts", "tools"}:
        return "tooling"
    if module in cone:
        return "semantic_cone"
    if parts and parts[0] == "src":
        if any(token in set(parts) for token in _PROJECTION_TOKENS):
            return "projection_storage"
        if len(parts) > 2 and parts[1:3] == ("lawvm", "core"):
            return "core_support"
        if len(parts) > 2 and parts[2] not in {"api", "integrations", "semantic", "substrate"}:
            return "frontend_parser"
        return "other_source"
    return "other_source"


class _FeatureVisitor(ast.NodeVisitor):
    def __init__(self, path: str, module: str, role: str) -> None:
        self.path = path
        self.module = module
        self.role = role
        self.occurrences: list[FeatureOccurrence] = []
        self._class_depth = 0
        self._function_depth = 0
        self._try_depth = 0

    def _record(self, feature: str, node: ast.AST, detail: str = "") -> None:
        if feature not in _FEATURES:
            raise ValueError(f"unknown Python feature census key: {feature}")
        self.occurrences.append(
            FeatureOccurrence(
                path=self.path,
                module=self.module,
                role=self.role,
                feature=feature,
                line=getattr(node, "lineno", 1),
                column=getattr(node, "col_offset", 0),
                detail=detail[:240],
            )
        )

    def _record_annotation(self, node: ast.expr | None) -> None:
        if node is None:
            return
        names = {item.id for item in ast.walk(node) if isinstance(item, ast.Name)}
        if "Any" in names or "object" in names:
            self._record("typing_any_or_object", node, ",".join(sorted(names & {"Any", "object"})))
        if isinstance(node, ast.Subscript) and _name_text(node.value) in {"Mapping", "dict"}:
            args = node.slice.elts if isinstance(node.slice, ast.Tuple) else (node.slice,)
            if any(isinstance(item, ast.Name) and item.id == "Any" for item in args):
                self._record("mapping_any", node, _name_text(node.value))

    def _dataclass_decorator(self, node: ast.ClassDef) -> bool:
        for decorator in node.decorator_list:
            name = _name_text(decorator.func if isinstance(decorator, ast.Call) else decorator)
            if name not in {"dataclass", "dataclasses.dataclass"}:
                continue
            self._record("dataclass", decorator, node.name)
            if node.bases:
                self._record("dataclass_inheritance", node, node.name)
            if not isinstance(decorator, ast.Call):
                return True
            for keyword in decorator.keywords:
                if keyword.arg not in {
                    "frozen",
                    "slots",
                    "kw_only",
                    "match_args",
                    "order",
                    "unsafe_hash",
                }:
                    continue
                value = _constant_bool(keyword.value)
                detail = f"{keyword.arg}={value!r}" if value is not None else keyword.arg
                feature = {
                    "frozen": "dataclass_frozen",
                    "slots": "dataclass_slots",
                    "kw_only": "dataclass_kw_only",
                    "match_args": "dataclass_match_args",
                    "order": "dataclass_order",
                    "unsafe_hash": "dataclass_unsafe_hash",
                }[keyword.arg]
                self._record(feature, keyword, detail)
            return True
        return False

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._dataclass_decorator(node)
        for decorator in node.decorator_list:
            name = _name_text(decorator.func if isinstance(decorator, ast.Call) else decorator)
            if name == "runtime_checkable":
                self._record("runtime_checkable_protocol", decorator, node.name)
        base_names = {_name_text(base) for base in node.bases}
        if base_names & {"Protocol", "typing.Protocol"}:
            self._record("protocol_or_typed_dict", node, "Protocol")
        if base_names & {"TypedDict", "typing.TypedDict"}:
            self._record("protocol_or_typed_dict", node, "TypedDict")
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name in {
                "__eq__",
                "__hash__",
                "__lt__",
                "__le__",
                "__gt__",
                "__ge__",
            }:
                self._record("custom_eq_hash_order", item, item.name)
        self._class_depth += 1
        self.generic_visit(node)
        self._class_depth -= 1

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._record_function_annotations(node)
        if not node.name.startswith("_") and any(isinstance(item, (ast.Yield, ast.YieldFrom)) for item in ast.walk(node)):
            self._record("generator_public_function", node, node.name)
        self._function_depth += 1
        self.generic_visit(node)
        self._function_depth -= 1

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._record_function_annotations(node)
        self._function_depth += 1
        self.generic_visit(node)
        self._function_depth -= 1

    def _record_function_annotations(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
            self._record_annotation(arg.annotation)
        self._record_annotation(node.args.vararg.annotation if node.args.vararg else None)
        self._record_annotation(node.args.kwarg.annotation if node.args.kwarg else None)
        self._record_annotation(node.returns)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._record_annotation(node.annotation)
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            top = alias.name.split(".", 1)[0]
            if top == "typing_extensions":
                self._record("typing_extensions", node, alias.name)
            if top in _PICKLE_MODULES:
                self._record("pickle_family", node, alias.name)
            if top in {"asyncio", "concurrent"}:
                self._record("async_task_or_group", node, alias.name)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module == "__future__" and any(alias.name == "annotations" for alias in node.names):
            self._record("future_annotations", node, "from __future__ import annotations")
        if node.module == "typing_extensions":
            self._record("typing_extensions", node, ",".join(alias.name for alias in node.names))
        for alias in node.names:
            if alias.name in _LEGACY_TYPING:
                self._record("legacy_typing_alias", alias, alias.name)
            if alias.name in {"Any", "object"}:
                self._record("typing_any_or_object", alias, alias.name)
            if alias.name in {"Protocol", "TypedDict"}:
                self._record("protocol_or_typed_dict", alias, alias.name)

    def visit_Call(self, node: ast.Call) -> None:
        name = _call_name(node.func)
        short = name.rsplit(".", 1)[-1]
        if short in {"replace"} or name == "dataclasses.replace":
            self._record("dataclasses_replace", node, name)
        if short in {"asdict", "astuple"} or name in {"dataclasses.asdict", "dataclasses.astuple"}:
            self._record("dataclasses_asdict_astuple", node, name)
        if short == "deepcopy" or name == "copy.deepcopy":
            self._record("copy_deepcopy", node, name)
        if short == "cast" or name == "typing.cast":
            self._record("cast", node, name)
        if short in _REFLECTION_NAMES:
            self._record("reflection", node, name)
        if short in {"eval", "exec", "compile"} or name in {"builtins.eval", "builtins.exec", "builtins.compile"}:
            self._record("eval_exec_compile", node, name)
        if short in _PICKLE_MODULES or name.split(".", 1)[0] in _PICKLE_MODULES:
            self._record("pickle_family", node, name)
        if short in {"import_module", "__import__"} or name in {"importlib.import_module", "builtins.__import__"}:
            self._record("dynamic_import", node, name)
        if short in {"lru_cache", "cache"} or name in {"functools.lru_cache", "functools.cache"}:
            self._record("cache_decorator", node, name)
        if short == "cached_property" or name == "functools.cached_property":
            self._record("cached_property", node, name)
        if short == "suppress" or name == "contextlib.suppress":
            self._record("contextlib_suppress", node, name)
        if short == "hash" or name == "builtins.hash":
            self._record("built_in_hash", node, name)
        if short == "filter" or name == "builtins.filter":
            self._record("comprehension_with_filter", node, "filter()")
        if short == "open" or name == "builtins.open":
            if not any(keyword.arg == "encoding" for keyword in node.keywords):
                self._record("open_without_explicit_encoding", node, "encoding kwarg absent")
        if name in {"json.load", "json.loads"}:
            hooks = {keyword.arg for keyword in node.keywords if keyword.arg is not None}
            if not {"object_pairs_hook", "parse_constant"} <= hooks:
                self._record("json_decoder_without_strict_hooks", node, name)
        if short in {"getenv"} or name in {"os.getenv", "os.environ.get"}:
            self._record("environment_or_locale_read", node, name)
        if short in {"now", "today", "utcnow", "time", "monotonic", "perf_counter"}:
            self._record("time_or_random_read", node, name)
        if name.split(".", 1)[0] in _TIME_RANDOM_MODULES:
            self._record("time_or_random_read", node, name)
        if short in {"create_task", "gather", "TaskGroup", "run_in_executor", "ProcessPoolExecutor", "ThreadPoolExecutor"}:
            self._record("async_task_or_group", node, name)
        if short in {"next", "pop"} or name in {"builtins.next", "set.pop", "dict.pop"}:
            self._record("order_next_iter_or_pop", node, name)
        if name.startswith("subprocess.") and any(
            keyword.arg == "shell" and _constant_bool(keyword.value) is True for keyword in node.keywords
        ):
            self._record("subprocess_shell_true", node, name)
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr == "__dict__":
            self._record("reflection", node, "__dict__")
        if node.attr == "environ":
            self._record("environment_or_locale_read", node, _name_text(node))
        self.generic_visit(node)

    def visit_Assert(self, node: ast.Assert) -> None:
        self._record("assert", node)
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        broad = node.type is None or (
            isinstance(node.type, ast.Name) and node.type.id in {"Exception", "BaseException"}
        )
        if broad:
            self._record("wide_exception_handler", node, "bare" if node.type is None else _name_text(node.type))
        self.generic_visit(node)

    def visit_Try(self, node: ast.Try) -> None:
        self._try_depth += 1
        if any(isinstance(item, (ast.Return, ast.Break, ast.Continue)) for item in ast.walk(ast.Module(body=node.finalbody, type_ignores=[]))):
            self._record("exception_control_flow_in_finally", node, "return/break/continue")
        self.generic_visit(node)
        self._try_depth -= 1

    def visit_Match(self, node: ast.Match) -> None:
        self._record("match_statement", node)
        for case in node.cases:
            pattern = case.pattern
            if isinstance(pattern, ast.MatchClass) and pattern.patterns:
                self._record("positional_class_pattern", pattern, _name_text(pattern.cls))
            if isinstance(pattern, ast.MatchAs) and pattern.pattern is None and pattern.name is None:
                self._record("match_statement", pattern, "wildcard_default")
        self.generic_visit(node)

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self._record("comprehension", node, "list")
        if any(generator.ifs for generator in node.generators):
            self._record("comprehension_with_filter", node, "list")
        self.generic_visit(node)

    def visit_SetComp(self, node: ast.SetComp) -> None:
        self._record("comprehension", node, "set")
        if any(generator.ifs for generator in node.generators):
            self._record("comprehension_with_filter", node, "set")
        self.generic_visit(node)

    def visit_DictComp(self, node: ast.DictComp) -> None:
        self._record("comprehension", node, "dict")
        if any(generator.ifs for generator in node.generators):
            self._record("comprehension_with_filter", node, "dict")
        self.generic_visit(node)

    def visit_Call_order(self, node: ast.Call) -> None:
        del node

    def visit_Subscript(self, node: ast.Subscript) -> None:
        # A literal zero/last-index access is only an observation: the scanner
        # does not claim that it is a legal-order bug without a typed subject.
        slice_value: int | None = None
        if isinstance(node.slice, ast.Constant) and type(node.slice.value) is int:
            slice_value = node.slice.value
        elif (
            isinstance(node.slice, ast.UnaryOp)
            and isinstance(node.slice.op, ast.USub)
            and isinstance(node.slice.operand, ast.Constant)
            and type(node.slice.operand.value) is int
        ):
            slice_value = -node.slice.operand.value
        if slice_value in {0, -1}:
            self._record("set_or_dict_order_selection", node, repr(slice_value))
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        if self._class_depth == 0 and self._function_depth == 0:
            for target in node.targets:
                if isinstance(target, ast.Name) and isinstance(node.value, (ast.Dict, ast.List, ast.Set)):
                    self._record("module_mutable_global", node, target.id)
                if isinstance(target, ast.Name) and "REGISTRY" in target.id.upper():
                    self._record("module_registry_global", node, target.id)
        self.generic_visit(node)


def _scan_type_ignore_lines(text: str, path: str, module: str, role: str) -> list[FeatureOccurrence]:
    rows: list[FeatureOccurrence] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        for token in tokens:
            if token.type == tokenize.COMMENT and "type: ignore" in token.string:
                rows.append(
                    FeatureOccurrence(
                        path=path,
                        module=module,
                        role=role,
                        feature="type_ignore",
                        line=token.start[0],
                        column=token.start[1],
                        detail=token.string.strip()[:240],
                    )
                )
    except (tokenize.TokenError, IndentationError):
        return rows
    return rows


def _iter_python_files(root: Path, scope: str) -> Iterable[Path]:
    roots = {
        "all": (root / "src", root / "scripts", root / "tests", root / "tools"),
        "source": (root / "src",),
        "tests": (root / "tests",),
        "tooling": (root / "scripts", root / "tools"),
    }[scope]
    seen: set[Path] = set()
    for base in roots:
        if not base.exists():
            continue
        for path in sorted(base.rglob("*.py")):
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            yield path


def _role_join(root: Path) -> tuple[frozenset[str], dict[str, dict[str, object]], dict[str, object]]:
    """Return the existing cone and module-role rows without reclassifying them."""
    root_text = str(root)
    added = root_text not in sys.path
    if added:
        sys.path.insert(0, root_text)
    try:
        from scripts import inventory_module_roles

        state = inventory_module_roles.scan_module_roles(root)
        firewall = inventory_module_roles.firewall_report(root)
    finally:
        if added and sys.path and sys.path[0] == root_text:
            sys.path.pop(0)
    raw_modules = state.get("modules")
    if not isinstance(raw_modules, dict):
        raise TypeError("module-role inventory returned invalid modules")
    modules = {key: value for key, value in raw_modules.items() if isinstance(key, str) and isinstance(value, dict)}
    cone_raw = firewall.get("cone")
    if not isinstance(cone_raw, list) or not all(isinstance(item, str) for item in cone_raw):
        raise TypeError("firewall inventory returned invalid cone")
    cone = tuple(item for item in cone_raw if isinstance(item, str))
    parse_failures = firewall.get("parse_failures", [])
    if not isinstance(parse_failures, list):
        raise TypeError("firewall inventory returned invalid parse failures")
    role_counts = Counter(str(value.get("classification", "unknown")) for value in modules.values())
    return frozenset(cone), modules, {
        "status": "measured",
        "module_count": len(modules),
        "role_counts": dict(sorted(role_counts.items())),
        "cone_count": len(cone),
        "firewall_parse_failures": parse_failures,
    }


def scan_core_feature_budget(
    root: Path = _REPO_ROOT,
    *,
    features: tuple[str, ...] = CORE_BUDGET_FEATURES,
) -> dict[str, dict[str, int]]:
    """Per-file occurrence counts for budget features under ``src/lawvm/core`` only.

    Reuses the same ``_FeatureVisitor`` detectors as the full census; role join is
    skipped because it does not affect feature detection.
    """
    root = root.resolve()
    feature_set = frozenset(features)
    per_feature: dict[str, dict[str, int]] = {feature: {} for feature in features}
    core_root = root / CORE_BUDGET_SCAN_ROOT
    if not core_root.exists():
        return per_feature
    for path in sorted(core_root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        module = _module_name(path, root)
        try:
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text, filename=rel)
        except (OSError, UnicodeDecodeError, SyntaxError):
            continue
        visitor = _FeatureVisitor(rel, module, "core_support")
        visitor.visit(tree)
        for occurrence in visitor.occurrences:
            if occurrence.feature not in feature_set:
                continue
            bucket = per_feature[occurrence.feature]
            bucket[rel] = bucket.get(rel, 0) + 1
    return per_feature


def core_budget_baseline_payload(
    root: Path = _REPO_ROOT,
    *,
    features: tuple[str, ...] = CORE_BUDGET_FEATURES,
) -> dict[str, object]:
    """Build the ratchet baseline JSON for core typing/cast budgets."""
    counts = scan_core_feature_budget(root, features=features)
    any_counts = counts.get("typing_any_or_object", {})
    cast_counts = counts.get("cast", {})
    return {
        "_doc": (
            "Monotone core typing budget ratchet (Any/bare object + cast). "
            "Counts inventory features typing_any_or_object and cast in "
            "src/lawvm/core via scripts/inventory_python_language_features.py. "
            "Per-file counts may only FALL. Regenerate: uv run python "
            "tests/test_core_typing_budget_ratchet.py --update-baseline "
            "or uv run python scripts/inventory_python_language_features.py "
            "--write-budget tests/data/core_typing_budget_ratchet_baseline.json"
        ),
        "typing_any_or_object_counts": any_counts,
        "total_typing_any_or_object": sum(any_counts.values()),
        "cast_counts": cast_counts,
        "total_cast": sum(cast_counts.values()),
    }


def check_core_budget_baseline(baseline_path: Path, root: Path = _REPO_ROOT) -> list[str]:
    """Return human-readable violations when current counts exceed the baseline."""
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    current = scan_core_feature_budget(root)
    violations: list[str] = []
    for feature, counts_key in (
        ("typing_any_or_object", "typing_any_or_object_counts"),
        ("cast", "cast_counts"),
    ):
        allowed_raw = baseline.get(counts_key, {})
        if not isinstance(allowed_raw, dict):
            violations.append(f"{counts_key}: baseline entry is not a dict")
            continue
        allowed = {str(k): int(v) for k, v in allowed_raw.items() if isinstance(v, int)}
        for rel, count in sorted(current.get(feature, {}).items()):
            baseline_count = allowed.get(rel, 0)
            if count > baseline_count:
                violations.append(
                    f"  {feature} {rel}: {count} occurrence(s) (baseline {baseline_count})"
                )
    return violations


def write_core_budget_baseline(out: Path, root: Path = _REPO_ROOT) -> dict[str, object]:
    payload = core_budget_baseline_payload(root)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return payload


def run_inventory(
    root: Path = _REPO_ROOT,
    *,
    scope: str = "all",
    with_roles: bool = False,
) -> dict[str, object]:
    """Scan Python files and return a deterministic, located feature report."""
    root = root.resolve()
    if scope not in {"all", "source", "tests", "tooling"}:
        raise ValueError(f"unknown Python-feature inventory scope: {scope!r}")
    if with_roles:
        cone, module_roles, role_join = _role_join(root)
    else:
        cone, module_roles, role_join = frozenset(), {}, {
            "status": "not_requested",
            "reason": "run_inventory(..., with_roles=True) was not requested",
        }
    occurrences: list[FeatureOccurrence] = []
    parse_failures: list[dict[str, str]] = []
    files = 0
    for path in _iter_python_files(root, scope):
        files += 1
        rel = path.relative_to(root).as_posix()
        module = _module_name(path, root)
        role = _role_for_path(path, root, module, cone)
        try:
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text, filename=rel)
        except (OSError, UnicodeDecodeError, SyntaxError) as exc:
            parse_failures.append({"path": rel, "error": f"{type(exc).__name__}: {str(exc)[:240]}"})
            continue
        visitor = _FeatureVisitor(rel, module, role)
        visitor.visit(tree)
        occurrences.extend(visitor.occurrences)
        occurrences.extend(_scan_type_ignore_lines(text, rel, module, role))
    occurrences.sort(key=lambda item: (item.path, item.line, item.column, item.feature, item.detail))
    feature_counts = Counter(item.feature for item in occurrences)
    role_counts = Counter(item.role for item in occurrences)
    by_role_feature: dict[str, dict[str, int]] = {}
    for item in occurrences:
        by_role_feature.setdefault(item.role, {})
        by_role_feature[item.role][item.feature] = by_role_feature[item.role].get(item.feature, 0) + 1
    rows = [asdict(item) for item in occurrences]
    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "scope": scope,
        "files_scanned": files,
        "parse_failures": parse_failures,
        "roles": role_join,
        "module_roles": {
            module: {
                "classification": str(record.get("classification", "unknown")),
                "replay_exercised": record.get("replay_exercised"),
            }
            for module, record in sorted(module_roles.items())
        },
        "summary": {
            "occurrence_count": len(occurrences),
            "feature_counts": dict(sorted(feature_counts.items())),
            "role_counts": dict(sorted(role_counts.items())),
            "by_role_feature": {
                role: dict(sorted(features.items()))
                for role, features in sorted(by_role_feature.items())
            },
        },
        "occurrences": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("all", "source", "tests", "tooling"), default="all")
    parser.add_argument("--out", type=Path, default=None, help="write the JSON report to this path")
    parser.add_argument(
        "--without-roles",
        action="store_true",
        help="skip the module-role/firewall join (useful for a synthetic or partial tree)",
    )
    parser.add_argument(
        "--check-budget",
        type=Path,
        metavar="BASELINE",
        default=None,
        help=(
            "verify core typing/cast counts do not exceed the ratchet baseline at BASELINE "
            "(no full census rewrite)"
        ),
    )
    parser.add_argument(
        "--write-budget",
        type=Path,
        metavar="OUT",
        default=None,
        help="write core typing/cast ratchet baseline JSON to OUT",
    )
    parser.add_argument(
        "--budget-root",
        type=Path,
        default=_REPO_ROOT,
        help="repository root for --check-budget / --write-budget (default: repo root)",
    )
    args = parser.parse_args(argv)
    if args.check_budget is not None:
        violations = check_core_budget_baseline(args.check_budget, args.budget_root)
        if violations:
            print(
                "[CORE TYPING BUDGET] counts exceed baseline:\n" + "\n".join(violations),
                file=sys.stderr,
            )
            return 1
        counts = scan_core_feature_budget(args.budget_root)
        print(
            "core typing budget OK "
            f"(typing_any_or_object={sum(counts['typing_any_or_object'].values())}, "
            f"cast={sum(counts['cast'].values())})"
        )
        return 0
    if args.write_budget is not None:
        payload = write_core_budget_baseline(args.write_budget, args.budget_root)
        print(
            f"wrote {args.write_budget} "
            f"(typing_any_or_object={payload['total_typing_any_or_object']}, "
            f"cast={payload['total_cast']})"
        )
        return 0
    report = run_inventory(args.budget_root, scope=args.scope, with_roles=not args.without_roles)
    payload = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload + "\n", encoding="utf-8")
    summary_raw = report["summary"]
    if not isinstance(summary_raw, dict):
        raise TypeError("Python feature inventory returned an invalid summary")
    summary = cast(dict[str, object], summary_raw)
    parse_failures = report["parse_failures"]
    if not isinstance(parse_failures, list):
        raise TypeError("Python feature inventory returned invalid parse failures")
    roles_raw = report["roles"]
    role_status = "unknown"
    if isinstance(roles_raw, dict):
        roles = cast(dict[str, object], roles_raw)
        status = roles.get("status")
        role_status = status if isinstance(status, str) else "unknown"
    print(f"files_scanned   : {report['files_scanned']}")
    print(f"occurrences     : {summary['occurrence_count']}")
    print(f"parse_failures  : {len(parse_failures)}")
    print(f"role_join       : {role_status}")
    if args.out is not None:
        print(f"wrote           : {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
