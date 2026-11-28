#!/usr/bin/env python3
"""population-multiplicity population/multiplicity/ordering census + LP-3 teeth.

Scans ``src/lawvm/core`` and optionally Finland apply-cone modules for Pro
profile §4.3 / population-multiplicity families:

* non-strict ``zip`` at claimed correspondence
* ``dict(zip(...))`` / dict-comp mapping overwrite
* set/dict dedup that may collapse multiplicity
* equal-rank ``sorted`` without a complete tie-breaker (heuristic)
* ``sorted(...)[0]/[-1]`` / ``next(iter(sorted(...)))`` winner selection
  with an incomplete key (promoted hard-zero subfamily)
* owner-aware ``Name[0]`` / ``Name[-1]`` / ``.pop(0)`` on candidate/match/
  winner/ready/occurrence populations (P-05 / TASK-200 observation)
* ``seq[True]`` / ``seq[False]`` bool-literal subscripts (hard-zero)
* custom ``__index__`` / ``__int__`` on classes (hard-zero; PY-223 adjacent)
* public generator/iterator semantic functions

Default mode is observation (exit 0). ``--check`` enforces the hard-zero core
families in ``HARD_ZERO_CORE_FAMILIES`` and subfamilies in
``HARD_ZERO_CORE_SUBFAMILIES`` (new sites fail; no bank). Other families remain
inventory evidence until a semantic subject can be identified without flagging
every ordinary ``zip`` / ``set`` / ``sorted`` / list index.
"""

import argparse
import ast
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable, cast

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCHEMA_ID = "lawvm.population_multiplicity_census"
_SCHEMA_VERSION = 1

CORE_ROOT = _REPO_ROOT / "src/lawvm/core"
FI_APPLY_PATTERNS = (
    "apply*.py",
    "apply_loop_state.py",
    "ops.py",
    "replay*.py",
    "resolved_op*.py",
    "filter*.py",
    "fi_apply*.py",
)

FAMILIES: tuple[str, ...] = (
    "non_strict_zip",
    "dict_zip_mapping",
    "dict_comp_mapping",
    "population_dedup",
    "equal_rank_sort",
    "lazy_semantic_generator",
    # P-05 / TASK-200 — owner-aware first/last selection (not every list[0]).
    "population_first_last_subscript",
    "bool_literal_subscript",
    "custom_index_protocol",
)

# Identifier tokens (underscore-split) that mark a candidate/match/winner
# population rather than a structural path/tuple index.
_SELECTION_POPULATION_TOKENS: frozenset[str] = frozenset(
    {
        "candidate",
        "candidates",
        "match",
        "matches",
        "winner",
        "winners",
        "ready",
        "occurrence",
        "occurrences",
    }
)

# LP-3 hard teeth (core only). Clear semantic risk + currently-zero residue;
# do not widen to every zip / sorted / set or mass-rewrite FI apply.
HARD_ZERO_CORE_FAMILIES: frozenset[str] = frozenset(
    {
        "non_strict_zip",
        "dict_zip_mapping",
        "bool_literal_subscript",
        "custom_index_protocol",
    }
)
# Subfamily-scoped teeth: promote only high-confidence forms (not every sorted()).
HARD_ZERO_CORE_SUBFAMILIES: frozenset[tuple[str, str]] = frozenset(
    {
        ("equal_rank_sort", "selection_incomplete_key"),
    }
)

# Observation family with shrink-only site baseline (P-05 DETECTOR).
OBSERVATION_SHRINK_FAMILIES: frozenset[str] = frozenset(
    {
        "population_first_last_subscript",
    }
)
POPULATION_FIRST_LAST_BASELINE_PATH = (
    _REPO_ROOT / "tests/data/population_first_last_subscript_baseline.json"
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CensusSite:
    family: str
    subfamily: str
    path: str
    line: int
    column: int
    symbol: str
    detail: str


def _call_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        base = _call_name(func.value)
        return f"{base}.{func.attr}" if base else func.attr
    return ""


def _unparse(node: ast.AST) -> str:
    if hasattr(ast, "unparse"):
        return ast.unparse(node)
    return type(node).__name__


def _is_schema_frozenset_literal(node: ast.Call) -> bool:
    """Heuristic: frozenset({...}) field-name literals in carrier schemas."""
    if _call_name(node.func) != "frozenset":
        return False
    if not node.args:
        return False
    arg = node.args[0]
    if isinstance(arg, ast.Set):
        return all(isinstance(elt, ast.Constant) and isinstance(elt.value, str) for elt in arg.elts)
    return False


def _lambda_has_composite_key(lambda_node: ast.Lambda) -> bool:
    body = lambda_node.body
    if isinstance(body, ast.Tuple) and len(body.elts) >= 2:
        return True
    if isinstance(body, ast.Call) and _call_name(body.func) in {"tuple", "builtins.tuple"}:
        return True
    return False


def _leaf_identifier(expr: ast.expr) -> str | None:
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        return expr.attr
    return None


def _is_selection_population_name(name: str) -> bool:
    tokens = {part.lower() for part in name.split("_") if part}
    return bool(tokens & _SELECTION_POPULATION_TOKENS)


def _selection_population_owner(expr: ast.expr) -> str | None:
    """Return leaf id when expr names a candidate/match/winner-shaped population."""
    name = _leaf_identifier(expr)
    if name is None or not _is_selection_population_name(name):
        return None
    return name


def _subscript_index_constant(slice_node: ast.AST) -> object | None:
    """Return a Constant index value, including unary-minus ``-1`` forms."""
    if isinstance(slice_node, ast.Constant):
        return slice_node.value
    if (
        isinstance(slice_node, ast.UnaryOp)
        and isinstance(slice_node.op, ast.USub)
        and isinstance(slice_node.operand, ast.Constant)
        and type(slice_node.operand.value) is int
    ):
        return -slice_node.operand.value
    return None


def admit_exact_int_index(index: object) -> int:
    """Admit a semantic subscript index only when ``type(index) is int``.

    Rejects ``bool`` (``True``/``False`` subclass ``int`` but must not select)
    and any ``__index__``-protocol object. Python itself would accept both at
    ``seq[index]``; LawVM selection must not.
    """
    if type(index) is not int:
        raise TypeError(
            "semantic subscript index requires type(index) is int "
            f"(bool and __index__ objects rejected); got {type(index).__name__}"
        )
    return index


class _PopulationCensusVisitor(ast.NodeVisitor):
    def __init__(self, path: str, source_lines: list[str]) -> None:
        self.path = path
        self._lines = source_lines
        self.sites: list[CensusSite] = []
        self._class_stack: list[str] = []
        self._func_stack: list[str] = []

    def _snippet(self, node: ast.AST) -> str:
        lineno = getattr(node, "lineno", 1)
        if 1 <= lineno <= len(self._lines):
            return self._lines[lineno - 1].strip()[:160]
        return ""

    def _symbol(self, fallback: str = "") -> str:
        parts = [*self._class_stack, *self._func_stack]
        return ".".join(parts) if parts else fallback or "<module>"

    def _record(
        self,
        family: str,
        node: ast.AST,
        *,
        subfamily: str = "",
        symbol: str = "",
        detail: str = "",
    ) -> None:
        if family not in FAMILIES:
            raise ValueError(f"unknown population-multiplicity family: {family}")
        self.sites.append(
            CensusSite(
                family=family,
                subfamily=subfamily,
                path=self.path,
                line=getattr(node, "lineno", 1),
                column=getattr(node, "col_offset", 0),
                symbol=symbol or self._symbol(),
                detail=(detail or self._snippet(node))[:200],
            )
        )

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._class_stack.append(node.name)
        self.generic_visit(node)
        self._class_stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        is_public = not node.name.startswith("_")
        has_yield = any(isinstance(item, (ast.Yield, ast.YieldFrom)) for item in ast.walk(node))
        ret_text = _return_annotation_text(node.returns)
        annotated_iterator = any(token in ret_text for token in ("Generator", "Iterator", "Iterable"))
        self._func_stack.append(node.name)
        if is_public and (has_yield or annotated_iterator):
            subfamily = "yield_in_body" if has_yield else "annotated_iterator"
            self._record(
                "lazy_semantic_generator",
                node,
                subfamily=subfamily,
                symbol=node.name,
                detail=f"public {node.name} ({subfamily})",
            )
        if node.name in {"__index__", "__int__"} and self._class_stack:
            self._record(
                "custom_index_protocol",
                node,
                subfamily=node.name,
                symbol=self._symbol(node.name),
                detail=f"class {self._class_stack[-1]} defines {node.name}",
            )
        self.generic_visit(node)
        self._func_stack.pop()

    def _inspect_population_first_last_subscript(self, node: ast.Subscript) -> None:
        owner = _selection_population_owner(node.value)
        if owner is None:
            return
        index_value = _subscript_index_constant(node.slice)
        if index_value == 0:
            subfamily = "subscript_first"
        elif index_value == -1:
            subfamily = "subscript_last"
        else:
            return
        self._record(
            "population_first_last_subscript",
            node,
            subfamily=subfamily,
            detail=f"{owner}[{index_value}] population first/last selection",
        )

    def _inspect_bool_literal_subscript(self, node: ast.Subscript) -> None:
        # ``Literal[True]`` is a type expression, not a sequence index.
        if _call_name(node.value).rsplit(".", 1)[-1] == "Literal":
            return
        index_value = _subscript_index_constant(node.slice)
        if type(index_value) is not bool:
            return
        self._record(
            "bool_literal_subscript",
            node,
            subfamily="constant_bool",
            detail=f"subscript[{index_value!r}] coerces bool-as-int",
        )

    def _inspect_population_pop_first(self, node: ast.Call) -> None:
        if not isinstance(node.func, ast.Attribute) or node.func.attr != "pop":
            return
        if not node.args:
            return
        arg0 = node.args[0]
        if not isinstance(arg0, ast.Constant) or arg0.value != 0:
            return
        owner = _selection_population_owner(node.func.value)
        if owner is None:
            return
        self._record(
            "population_first_last_subscript",
            node,
            subfamily="pop_first",
            detail=f"{owner}.pop(0) population first selection",
        )

    def visit_Subscript(self, node: ast.Subscript) -> None:
        # sorted(...)[0] / sorted(...)[-1] as winner selection with incomplete key.
        if isinstance(node.value, ast.Call) and _call_name(node.value.func).rsplit(".", 1)[-1] == "sorted":
            index_value = _subscript_index_constant(node.slice)
            if index_value in {0, -1}:
                self._record_sorted_selection(
                    node.value,
                    node,
                    how=f"subscript[{index_value}]",
                )
        self._inspect_population_first_last_subscript(node)
        self._inspect_bool_literal_subscript(node)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        name = _call_name(node.func)
        short = name.rsplit(".", 1)[-1]

        self._inspect_population_pop_first(node)

        if short == "zip":
            strict_value = _zip_strict_keyword(node)
            if strict_value is True:
                pass
            elif strict_value is False:
                self._record(
                    "non_strict_zip",
                    node,
                    subfamily="explicit_strict_false",
                    detail="zip(..., strict=False)",
                )
            else:
                self._record(
                    "non_strict_zip",
                    node,
                    subfamily="default_non_strict",
                    detail=f"zip(...) without strict=True ({len(node.args)} positional args)",
                )

        if short == "dict" and node.args:
            arg0 = node.args[0]
            if isinstance(arg0, ast.Call) and _call_name(arg0.func) == "zip":
                self._record(
                    "dict_zip_mapping",
                    node,
                    subfamily="dict_zip",
                    detail="dict(zip(...))",
                )

        if short in {"set", "frozenset"}:
            if _is_schema_frozenset_literal(node):
                pass
            else:
                subfamily = "frozenset_conversion" if short == "frozenset" else "set_conversion"
                self._record(
                    "population_dedup",
                    node,
                    subfamily=subfamily,
                    detail=f"{short}(...) conversion",
                )

        if short == "sorted":
            self._inspect_sorted(node)

        if short == "next" and node.args:
            self._inspect_next_sorted_selection(node)

        self.generic_visit(node)

    def _sorted_key_node(self, node: ast.Call) -> ast.expr | None:
        key_node: ast.expr | None = None
        if len(node.args) >= 2:
            key_node = node.args[1]
        for keyword in node.keywords:
            if keyword.arg == "key":
                key_node = keyword.value
        return key_node

    def _sorted_key_incomplete(self, key_node: ast.expr | None) -> bool:
        if key_node is None:
            return True
        if isinstance(key_node, ast.Lambda) and not _lambda_has_composite_key(key_node):
            return True
        if isinstance(key_node, (ast.Name, ast.Attribute, ast.Subscript)):
            return True
        return False

    def _record_sorted_selection(self, sorted_call: ast.Call, site: ast.AST, *, how: str) -> None:
        key_node = self._sorted_key_node(sorted_call)
        if not self._sorted_key_incomplete(key_node):
            return
        key_detail = "no key=" if key_node is None else f"key={_unparse(key_node)[:80]}"
        self._record(
            "equal_rank_sort",
            site,
            subfamily="selection_incomplete_key",
            detail=f"sorted(...) selection via {how} with incomplete tie-breaker ({key_detail})",
        )

    def _inspect_next_sorted_selection(self, node: ast.Call) -> None:
        arg0 = node.args[0]
        sorted_call: ast.Call | None = None
        how = ""
        if isinstance(arg0, ast.Call) and _call_name(arg0.func).rsplit(".", 1)[-1] == "sorted":
            sorted_call = arg0
            how = "next(sorted(...))"
        elif (
            isinstance(arg0, ast.Call)
            and _call_name(arg0.func).rsplit(".", 1)[-1] == "iter"
            and arg0.args
            and isinstance(arg0.args[0], ast.Call)
            and _call_name(arg0.args[0].func).rsplit(".", 1)[-1] == "sorted"
        ):
            sorted_call = arg0.args[0]
            how = "next(iter(sorted(...)))"
        if sorted_call is not None:
            self._record_sorted_selection(sorted_call, node, how=how)

    def _inspect_sorted(self, node: ast.Call) -> None:
        key_node = self._sorted_key_node(node)

        if node.args:
            arg0 = node.args[0]
            if isinstance(arg0, ast.Call) and _call_name(arg0.func) == "set":
                self._record(
                    "population_dedup",
                    node,
                    subfamily="sorted_set_dedup",
                    detail="sorted(set(...))",
                )

        if key_node is None:
            self._record(
                "equal_rank_sort",
                node,
                subfamily="no_explicit_key",
                detail="sorted(iterable) without key=",
            )
            return

        if isinstance(key_node, ast.Lambda) and not _lambda_has_composite_key(key_node):
            self._record(
                "equal_rank_sort",
                node,
                subfamily="simple_lambda_key",
                detail=f"key={_unparse(key_node)[:100]}",
            )
        elif isinstance(key_node, (ast.Name, ast.Attribute, ast.Subscript)):
            self._record(
                "equal_rank_sort",
                node,
                subfamily="simple_key",
                detail=f"key={_unparse(key_node)[:100]}",
            )

    def visit_Compare(self, node: ast.Compare) -> None:
        for expr in (node.left, *node.comparators):
            if _is_len_of_set(expr):
                self._record(
                    "population_dedup",
                    node,
                    subfamily="duplicate_guard",
                    detail="len(...) vs len(set(...)) multiplicity check",
                )
                break
        self.generic_visit(node)

    def visit_DictComp(self, node: ast.DictComp) -> None:
        self._record(
            "dict_comp_mapping",
            node,
            subfamily="dict_comp",
            detail="dict comprehension (duplicate keys: last wins)",
        )
        self.generic_visit(node)

    def visit_SetComp(self, node: ast.SetComp) -> None:
        self._record(
            "population_dedup",
            node,
            subfamily="set_comp",
            detail="set comprehension",
        )
        self.generic_visit(node)


def _zip_strict_keyword(node: ast.Call) -> bool | None:
    for keyword in node.keywords:
        if keyword.arg == "strict":
            if isinstance(keyword.value, ast.Constant) and type(keyword.value.value) is bool:
                return keyword.value.value
    return None


def _return_annotation_text(node: ast.expr | None) -> str:
    if node is None:
        return ""
    return _unparse(node)


def _is_len_of_set(expr: ast.expr) -> bool:
    if not isinstance(expr, ast.Call) or _call_name(expr.func) != "len":
        return False
    if not expr.args:
        return False
    inner = expr.args[0]
    return isinstance(inner, ast.Call) and _call_name(inner.func) in {"set", "frozenset"}


def _scan_file(path: Path, root: Path) -> list[CensusSite]:
    rel = path.relative_to(root).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=rel)
    except (OSError, UnicodeDecodeError, SyntaxError):
        return []
    visitor = _PopulationCensusVisitor(rel, text.splitlines())
    visitor.visit(tree)
    return visitor.sites


def _iter_core_files() -> Iterable[Path]:
    if not CORE_ROOT.exists():
        return
    yield from sorted(CORE_ROOT.rglob("*.py"))


def _iter_fi_apply_files() -> Iterable[Path]:
    fi_root = _REPO_ROOT / "src/lawvm/finland"
    if not fi_root.exists():
        return
    seen: set[Path] = set()
    for pattern in FI_APPLY_PATTERNS:
        for path in sorted(fi_root.glob(pattern)):
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                yield path


def run_census(*, include_fi_apply: bool = True) -> dict[str, object]:
    root = _REPO_ROOT.resolve()
    core_sites: list[CensusSite] = []
    for path in _iter_core_files():
        core_sites.extend(_scan_file(path, root))

    fi_sites: list[CensusSite] = []
    fi_files: list[str] = []
    if include_fi_apply:
        for path in _iter_fi_apply_files():
            fi_files.append(path.relative_to(root).as_posix())
            fi_sites.extend(_scan_file(path, root))

    def _pack(sites: list[CensusSite]) -> dict[str, object]:
        counts = dict(sorted(Counter(site.family for site in sites).items()))
        subcounts = {
            f"{family}/{subfamily}": count
            for (family, subfamily), count in sorted(
                Counter((site.family, site.subfamily) for site in sites).items()
            )
        }
        rows = [
            asdict(site)
            for site in sorted(sites, key=lambda item: (item.family, item.path, item.line, item.column))
        ]
        return {"counts": counts, "counts_by_subfamily": subcounts, "site_count": len(sites), "sites": rows}

    return {
        "schema_id": _SCHEMA_ID,
        "schema_version": _SCHEMA_VERSION,
        "core_root": CORE_ROOT.relative_to(root).as_posix(),
        "hard_zero_core_families": sorted(HARD_ZERO_CORE_FAMILIES),
        "hard_zero_core_subfamilies": [
            f"{family}/{subfamily}" for family, subfamily in sorted(HARD_ZERO_CORE_SUBFAMILIES)
        ],
        "core": _pack(core_sites),
        "fi_apply": {
            "files_scanned": fi_files,
            **_pack(fi_sites),
        },
    }


def _is_hard_zero_site(site: CensusSite) -> bool:
    if site.family in HARD_ZERO_CORE_FAMILIES:
        return True
    return (site.family, site.subfamily) in HARD_ZERO_CORE_SUBFAMILIES


def core_hard_zero_sites() -> list[CensusSite]:
    """Scan ``src/lawvm/core`` for hard-zero family/subfamily teeth."""
    root = _REPO_ROOT.resolve()
    violations: list[CensusSite] = []
    for path in _iter_core_files():
        for site in _scan_file(path, root):
            if _is_hard_zero_site(site):
                violations.append(site)
    return violations


def format_hard_zero_failure(violations: list[CensusSite]) -> str:
    subfamilies = [f"{family}/{sub}" for family, sub in sorted(HARD_ZERO_CORE_SUBFAMILIES)]
    lines = [
        "LP-3 hard-zero core population/multiplicity families violated:",
        f"  families: {', '.join(sorted(HARD_ZERO_CORE_FAMILIES))}",
        f"  subfamilies: {', '.join(subfamilies)}",
        "  sites:",
    ]
    for site in violations:
        lines.append(
            f"    {site.path}:{site.line} [{site.family}/{site.subfamily}] {site.detail}"
        )
    lines.append(
        "Use zip(..., strict=True) for claimed correspondence; do not build "
        "dict(zip(...)) without an owned duplicate-key disposition; do not "
        "select winners via sorted(...)[0]/[-1] or next(iter(sorted(...))) "
        "with an incomplete tie-breaker; do not subscript with bool literals; "
        "do not define __index__/__int__ on semantic carriers."
    )
    return "\n".join(lines)


def site_key(site: CensusSite) -> str:
    return f"{site.path}:{site.line}:{site.column}:{site.family}/{site.subfamily}"


def core_observation_sites(family: str) -> list[CensusSite]:
    """Scan ``src/lawvm/core`` for an observation family (shrink-only baseline)."""
    if family not in OBSERVATION_SHRINK_FAMILIES:
        raise ValueError(f"not an observation shrink family: {family}")
    root = _REPO_ROOT.resolve()
    sites: list[CensusSite] = []
    for path in _iter_core_files():
        for site in _scan_file(path, root):
            if site.family == family:
                sites.append(site)
    return sites


def population_first_last_site_keys() -> list[str]:
    return sorted(site_key(site) for site in core_observation_sites("population_first_last_subscript"))


def write_population_first_last_baseline(path: Path | None = None) -> dict[str, object]:
    keys = population_first_last_site_keys()
    payload: dict[str, object] = {
        "_doc": (
            "Shrink-only baseline for population_first_last_subscript under "
            "src/lawvm/core (P-05 / TASK-200). Site keys may only disappear. "
            "Regenerate: uv run python scripts/population_multiplicity_census.py "
            "--write-first-last-baseline"
        ),
        "schema_id": "lawvm.population_first_last_subscript_baseline",
        "schema_version": 1,
        "family": "population_first_last_subscript",
        "scan_root": "src/lawvm/core",
        "site_keys": keys,
        "site_count": len(keys),
    }
    out = path or POPULATION_FIRST_LAST_BASELINE_PATH
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="write JSON census report (default: stdout summary only)",
    )
    parser.add_argument(
        "--no-fi-apply",
        action="store_true",
        help="skip Finland apply-cone modules",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help=(
            "fail if HARD_ZERO_CORE_FAMILIES have any sites under src/lawvm/core "
            "(LP-3 teeth; does not rewrite FI apply)"
        ),
    )
    parser.add_argument(
        "--write-first-last-baseline",
        action="store_true",
        help="rewrite tests/data/population_first_last_subscript_baseline.json",
    )
    args = parser.parse_args(argv)
    if args.write_first_last_baseline:
        payload = write_population_first_last_baseline()
        print(
            f"wrote {POPULATION_FIRST_LAST_BASELINE_PATH} "
            f"(site_count={payload['site_count']})"
        )
        return 0

    report = run_census(include_fi_apply=not args.no_fi_apply)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    core = cast(dict[str, Any], report["core"])
    mode = "check" if args.check else "observation"
    print(f"population-multiplicity census ({mode})")
    print(f"  core sites: {core['site_count']}")
    print(f"  core counts: {core['counts']}")
    print(f"  hard-zero core families: {sorted(HARD_ZERO_CORE_FAMILIES)}")
    print(
        "  hard-zero core subfamilies: "
        + str([f"{family}/{sub}" for family, sub in sorted(HARD_ZERO_CORE_SUBFAMILIES)])
    )
    core_counts = cast(dict[str, int], core["counts"])
    print(
        "  population_first_last_subscript: "
        f"{core_counts.get('population_first_last_subscript', 0)}"
    )
    fi = cast(dict[str, Any], report["fi_apply"])
    files_scanned = cast(list[str], fi["files_scanned"])
    print(f"  fi_apply sites: {fi['site_count']} ({len(files_scanned)} files)")
    if fi["site_count"]:
        print(f"  fi_apply counts: {fi['counts']}")
    if args.out is not None:
        print(f"  wrote: {args.out}")

    if args.check:
        violations = core_hard_zero_sites()
        if violations:
            print(format_hard_zero_failure(violations), file=sys.stderr)
            return 1
        print("  hard-zero check: CLEAR")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
