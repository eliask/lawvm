"""Generate a bounded parser-smell inventory from source files.

The script is intentionally mechanical: it only reports explicit pattern hits that
are known to indicate fallback- or heuristic-heavy parser behavior.

It also hosts two monotone ratchet scans over every ``src/lawvm`` file except
``core/regex_safety.py``: the per-file raw-``re`` count read by
``tests/test_regex_ratchet.py`` (baseline ``tests/data/regex_ratchet_baseline.json``)
and the FW-08 frozen-residue structural sensors read by
``tests/test_frozen_residue_sensors_ratchet.py``.
"""
import argparse
import ast
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from collections.abc import Iterable

DEFAULT_FILES = (
    Path("src/lawvm/finland/grafter.py"),
    Path("src/lawvm/finland/normalize.py"),
    Path("src/lawvm/finland/payload_normalize.py"),
    Path("src/lawvm/finland/johtolause/clause_patterns.py"),
    Path("src/lawvm/uk_legislation/nlp_parser.py"),
    Path("src/lawvm/uk_legislation/source_definition_fragments.py"),
    Path("src/lawvm/uk_legislation/text_selectors.py"),
    Path("src/lawvm/new_zealand/instruction_workqueue.py"),
)

SMELL_MARKERS = {
    "fallback_heuristics": (
        "Fallback-path handling",
        r"(?i)fallback",
    ),
    "clause_modifier_filter": (
        "Clause modifier / marker filtering",
        r"(?i)\b(clause_modifier_blacklist|blacklist)\b",
    ),
    "row_target_normalization": (
        "Row/target normalization fallback",
        r"(?i)\b(continuation_row_subsections|parse_ops_fallback_heuristic|allows_omission_expansion|_sec1_fallback_peg_skip_required|_collapse_intro_list_subsections_inside_section_ir)\b",
    ),
    "regex_structural_heuristic": (
        "Regex-driven structural heuristics",
        r"(?i)\bre\.(match|search|findall|finditer|sub|subn|split|compile)\(",
    ),
    "bounded_wildcard_gap": (
        "Bounded wildcard gap needing semantic span ownership",
        r"\.\{[01],\d+\}\??",
    ),
    "regex_coverage_surface": (
        "Regex recognition coverage / skipped-span ownership surface",
        r"\b(RegexRecognitionCoverage|regex_recognition_coverage|coverage_status|ignored_spans)\b",
    ),
    "text_selector_sentinel": (
        "Stringly TEXT_* selector sentinel",
        r"\bTEXT_[A-Z0-9_]+",
    ),
}


_BOUND_COVERAGE_NEARBY_LINES = 80
_RE_PATTERN_OWNER_ASSIGNMENT = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:re\.(?:compile|finditer|search|match)|\()?"
)
_RE_FUNCTION_DEF = re.compile(r"^\s*def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_RE_COVERAGE_FUNCTION = re.compile(r"^\s*def\s+\w*coverage\w*\(")
_RE_REGEX_COVERAGE_SENSOR_FIELD = re.compile(
    r"\b(regex_recognition_coverage|coverage_status|ignored_spans)\b"
)
_RE_NAMED_CAPTURE = re.compile(r"\?P<([A-Za-z_][A-Za-z0-9_]*)>")
_SEMANTIC_CAPTURE_NAMES = frozenset(
    {
        "anchor",
        "inserted",
        "items",
        "original",
        "payload",
        "replacement",
        "terms",
        "text",
    }
)
_COVERED_BOUNDED_WILDCARD_STATUSES = frozenset(
    {
        "coverage_function_reference",
        "nearby_coverage_surface",
    }
)


def _is_comment_only_line(line: str) -> bool:
    return line.lstrip().startswith("#")


def _bounded_wildcard_semantic_role(line: str) -> str:
    capture_names = frozenset(_RE_NAMED_CAPTURE.findall(line))
    if capture_names & _SEMANTIC_CAPTURE_NAMES:
        return "semantic_payload_capture"
    if "\\b" in line or re.search(
        r"\b(?:omit|insert|substitute|replace|repeal|kumot|muut|lisät)",
        line,
        re.I,
    ):
        return "drafting_classifier"
    return "unknown_pattern_bound"


def _bounded_wildcard_soundness_risk(
    *,
    coverage_status: str,
    semantic_role: str,
) -> str:
    if coverage_status in _COVERED_BOUNDED_WILDCARD_STATUSES:
        return "covered_by_regex_coverage_surface"
    if semantic_role == "semantic_payload_capture":
        return "needs_typed_coverage_or_grammar"
    if semantic_role == "drafting_classifier":
        return "needs_classifier_safety_review"
    return "needs_triage"


def _owner_symbol_for_line(lines: list[str], line_no: int) -> str:
    """Return the closest variable/table name owning a regex pattern line."""
    start = max(0, line_no - 40)
    for idx in range(line_no - 1, start - 1, -1):
        match = _RE_PATTERN_OWNER_ASSIGNMENT.search(lines[idx])
        if match:
            return match.group(1)
    return ""


def _owner_function_for_line(lines: list[str], line_no: int) -> str:
    """Return the nearest enclosing function name for a regex pattern line."""
    for idx in range(line_no - 1, -1, -1):
        match = _RE_FUNCTION_DEF.search(lines[idx])
        if match:
            return match.group(1)
    return ""


def _is_referenced_from_coverage_function(lines: list[str], owner_symbol: str) -> bool:
    if not owner_symbol:
        return False
    for idx, line in enumerate(lines):
        if owner_symbol not in line:
            continue
        window_start = max(0, idx - 40)
        if any(_RE_COVERAGE_FUNCTION.search(prev_line) for prev_line in lines[window_start:idx + 1]):
            return True
    return False


def _bounded_wildcard_grammar_family(
    *,
    owner_symbol: str,
    owner_function: str,
    snippet: str,
    semantic_role: str,
) -> str:
    """Coarse migration family for bounded wildcard recognizers.

    The label is intentionally advisory. It helps prioritize grammar extraction
    without claiming that a line-level regex scan has proven semantics.
    """

    haystack = f"{owner_symbol} {owner_function} {snippet}".lower()
    if semantic_role != "semantic_payload_capture":
        if "omit" in haystack or "repeal" in haystack:
            return "omission_classifier"
        if "insert" in haystack:
            return "insertion_classifier"
        return "lexical_or_classifier"
    if "definition" in haystack or "entr" in haystack:
        return "definition_entry_or_definition_body_instruction"
    if "step" in haystack:
        return "step_insert_instruction"
    if "bracket" in haystack or "parenthes" in haystack:
        return "bracket_or_parenthetical_text_selector_instruction"
    if "ordinal" in haystack or "anchor" in haystack:
        return "anchor_ordered_insert_instruction"
    if "at_end" in haystack or "at the end" in haystack:
        return "at_end_insert_instruction"
    if "omit" in haystack or "repeal" in haystack:
        return "omission_instruction"
    return "unclassified_semantic_payload_instruction"


def _annotate_bounded_wildcard_coverage(
    hits: list[dict[str, Any]],
    lines: list[str],
) -> None:
    coverage_lines = sorted({
        line_no
        for line_no, line in enumerate(lines, start=1)
        if _RE_REGEX_COVERAGE_SENSOR_FIELD.search(line)
    } | {
        int(hit["line"])
        for hit in hits
        if hit["category"] == "regex_coverage_surface"
    })

    for hit in hits:
        if hit["category"] != "bounded_wildcard_gap":
            continue
        line_no = int(hit["line"])
        semantic_role = _bounded_wildcard_semantic_role(str(hit.get("snippet") or ""))
        nearest_line = min(
            coverage_lines,
            key=lambda coverage_line: abs(coverage_line - line_no),
            default=None,
        )
        nearest_distance = (
            None
            if nearest_line is None
            else abs(int(nearest_line) - line_no)
        )
        owner_symbol = _owner_symbol_for_line(lines, line_no)
        owner_function = _owner_function_for_line(lines, line_no)
        referenced_from_coverage = _is_referenced_from_coverage_function(
            lines,
            owner_symbol,
        )

        if referenced_from_coverage:
            coverage_status = "coverage_function_reference"
        elif nearest_distance is not None and nearest_distance <= _BOUND_COVERAGE_NEARBY_LINES:
            coverage_status = "nearby_coverage_surface"
        elif nearest_line is not None:
            coverage_status = "file_level_coverage_surface"
        else:
            coverage_status = "missing_coverage_surface"
        soundness_risk = _bounded_wildcard_soundness_risk(
            coverage_status=coverage_status,
            semantic_role=semantic_role,
        )

        hit["coverage_sensor"] = {
            "status": coverage_status,
            "recognizer_name": owner_symbol,
            "owner_symbol": owner_symbol,
            "owner_function": owner_function,
            "semantic_role": semantic_role,
            "soundness_risk": soundness_risk,
            "grammar_family": _bounded_wildcard_grammar_family(
                owner_symbol=owner_symbol,
                owner_function=owner_function,
                snippet=str(hit.get("snippet") or ""),
                semantic_role=semantic_role,
            ),
            "nearest_coverage_line": nearest_line,
            "nearest_coverage_distance": nearest_distance,
            "nearby_line_window": _BOUND_COVERAGE_NEARBY_LINES,
        }


def _collect_hits(path: Path, markers: dict[str, tuple[str, str]]) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8").splitlines()
    hits: list[dict[str, Any]] = []
    compiled = {
        key: (label, re.compile(pattern))
        for key, (label, pattern) in markers.items()
    }

    for line_no, line in enumerate(text, start=1):
        for key, (label, regex) in compiled.items():
            if regex.search(line):
                if key == "bounded_wildcard_gap" and _is_comment_only_line(line):
                    continue
                hits.append(
                    {
                        "category": key,
                        "label": label,
                        "line": line_no,
                        "snippet": line.strip(),
                    }
                )

    hits.sort(key=lambda hit: (hit["category"], hit["line"]))
    _annotate_bounded_wildcard_coverage(hits, text)
    return hits


def build_inventory(
    file_paths: Iterable[Path],
    markers: dict[str, tuple[str, str]] | None = None,
    *,
    categories: set[str] | None = None,
    marker_filter: str | None = None,
) -> dict[str, Any]:
    marker_map = dict(SMELL_MARKERS if markers is None else markers)
    if categories is not None:
        marker_map = {
            category: (label, pattern)
            for category, (label, pattern) in marker_map.items()
            if category in categories
        }
    marker_regex = (
        re.compile(marker_filter, re.IGNORECASE)
        if marker_filter is not None
        else None
    )
    by_file: dict[str, list[dict[str, Any]]] = {}
    category_totals: Counter[str] = Counter()
    file_totals: Counter[str] = Counter()

    for path in sorted(file_paths, key=lambda p: str(p)):
        if not path.exists():
            continue
        hits = _collect_hits(path, marker_map)
        if marker_regex is not None:
            hits = [
                hit
                for hit in hits
                if marker_regex.search(hit["snippet"]) or marker_regex.search(hit["label"])
            ]
        by_file[str(path)] = hits
        file_totals[str(path)] = len(hits)
        category_totals.update(hit["category"] for hit in hits)

    for category in marker_map:
        category_totals.setdefault(category, 0)

    bounded_wildcard_coverage_status_counts: Counter[str] = Counter(
        str(hit.get("coverage_sensor", {}).get("status") or "not_applicable")
        for hits in by_file.values()
        for hit in hits
        if hit["category"] == "bounded_wildcard_gap"
    )
    bounded_wildcard_semantic_role_counts: Counter[str] = Counter(
        str(hit.get("coverage_sensor", {}).get("semantic_role") or "unknown_pattern_bound")
        for hits in by_file.values()
        for hit in hits
        if hit["category"] == "bounded_wildcard_gap"
    )
    bounded_wildcard_soundness_risk_counts: Counter[str] = Counter(
        str(hit.get("coverage_sensor", {}).get("soundness_risk") or "needs_triage")
        for hits in by_file.values()
        for hit in hits
        if hit["category"] == "bounded_wildcard_gap"
    )
    bounded_wildcard_grammar_family_counts: Counter[str] = Counter(
        str(hit.get("coverage_sensor", {}).get("grammar_family") or "unclassified")
        for hits in by_file.values()
        for hit in hits
        if hit["category"] == "bounded_wildcard_gap"
    )
    for status in (
        "coverage_function_reference",
        "file_level_coverage_surface",
        "missing_coverage_surface",
        "nearby_coverage_surface",
    ):
        bounded_wildcard_coverage_status_counts.setdefault(status, 0)
    for role in (
        "drafting_classifier",
        "semantic_payload_capture",
        "unknown_pattern_bound",
    ):
        bounded_wildcard_semantic_role_counts.setdefault(role, 0)
    for risk in (
        "covered_by_regex_coverage_surface",
        "needs_classifier_safety_review",
        "needs_triage",
        "needs_typed_coverage_or_grammar",
    ):
        bounded_wildcard_soundness_risk_counts.setdefault(risk, 0)

    generated_at = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    category_count = len(marker_map)
    return {
        "generated_with": "scripts/inventory_parser_smells.py",
        "generated_at": generated_at,
        "hit_count": sum(file_totals.values()),
        "summary": {
            "file_count": len(file_totals),
            "category_count": category_count,
            "filtered_category_count": len(marker_map),
            "hit_count": sum(file_totals.values()),
            "bounded_wildcard_coverage_status_counts": dict(
                sorted(bounded_wildcard_coverage_status_counts.items())
            ),
            "bounded_wildcard_semantic_role_counts": dict(
                sorted(bounded_wildcard_semantic_role_counts.items())
            ),
            "bounded_wildcard_soundness_risk_counts": dict(
                sorted(bounded_wildcard_soundness_risk_counts.items())
            ),
            "bounded_wildcard_grammar_family_counts": dict(
                sorted(bounded_wildcard_grammar_family_counts.items())
            ),
            "bounded_wildcard_soundness_note": (
                "bounded wildcard regexes are recognizer-local span claims, not semantic "
                "exhaustiveness proofs; coverage sensors must still classify captured "
                "semantic slots, skipped context, and unclassified gaps"
            ),
        },
        "file_counts": dict(sorted(file_totals.items())),
        "category_counts": dict(sorted(category_totals.items())),
        "by_file": by_file,
    }


def _to_markdown(inventory: dict[str, Any]) -> str:
    summary = inventory["summary"]
    lines = [
        "# Parser Smell Inventory (Generated)",
        "",
        f"> generated_at: {inventory['generated_at']}",
        "",
        "| metric | value |",
        "| --- | ---: |",
        f"| files | {summary['file_count']} |",
        f"| categories | {summary['category_count']} |",
        f"| filtered_categories | {summary['filtered_category_count']} |",
        f"| hits | {summary['hit_count']} |",
        "",
        f"Total hit rows: {inventory['hit_count']}",
        "",
        "| File | Hits |",
        "| --- | ---: |",
    ]
    for file_path, hit_count in inventory["file_counts"].items():
        lines.append(f"| {file_path} | {hit_count} |")

    lines.extend(
        [
            "",
            "| Category | Count |",
            "| --- | ---: |",
        ]
    )
    for category, count in inventory["category_counts"].items():
        lines.append(f"| {category} | {count} |")

    coverage_status_counts = summary.get("bounded_wildcard_coverage_status_counts") or {}
    if coverage_status_counts:
        lines.extend(
            [
                "",
                "| Bounded Wildcard Coverage Status | Count |",
                "| --- | ---: |",
            ]
        )
        for status, count in sorted(coverage_status_counts.items()):
            lines.append(f"| {status} | {count} |")
        lines.extend(
            [
                "",
                "> Bounded wildcard note: a bounded regex span is not a semantic "
                "exhaustiveness proof. Coverage means the recognizer exposes owned "
                "semantic slots, skipped context, or unclassified gaps for review.",
            ]
        )

    semantic_role_counts = summary.get("bounded_wildcard_semantic_role_counts") or {}
    if semantic_role_counts:
        lines.extend(
            [
                "",
                "| Bounded Wildcard Semantic Role | Count |",
                "| --- | ---: |",
            ]
        )
        for role, count in sorted(semantic_role_counts.items()):
            lines.append(f"| {role} | {count} |")

    soundness_risk_counts = summary.get("bounded_wildcard_soundness_risk_counts") or {}
    if soundness_risk_counts:
        lines.extend(
            [
                "",
                "| Bounded Wildcard Soundness Risk | Count |",
                "| --- | ---: |",
            ]
        )
        for risk, count in sorted(soundness_risk_counts.items()):
            lines.append(f"| {risk} | {count} |")

    grammar_family_counts = summary.get("bounded_wildcard_grammar_family_counts") or {}
    if grammar_family_counts:
        lines.extend(
            [
                "",
                "| Bounded Wildcard Grammar Family | Count |",
                "| --- | ---: |",
            ]
        )
        for family, count in sorted(grammar_family_counts.items()):
            lines.append(f"| {family} | {count} |")

    for path, hits in inventory["by_file"].items():
        lines.extend(
            [
                "",
                f"## {path}",
                "",
                "| Line | Category | Label | Snippet |",
                "| --- | --- | --- | --- |",
            ]
        )
        if not hits:
            lines.append("| n/a | no smells | n/a | no matching lines |")
            continue
        for hit in hits:
            snippet = hit["snippet"].replace("|", "\\|")
            coverage_sensor = hit.get("coverage_sensor")
            if isinstance(coverage_sensor, dict):
                status = str(coverage_sensor.get("status") or "")
                recognizer = str(coverage_sensor.get("recognizer_name") or "")
                owner_function = str(coverage_sensor.get("owner_function") or "")
                role = str(coverage_sensor.get("semantic_role") or "")
                risk = str(coverage_sensor.get("soundness_risk") or "")
                family = str(coverage_sensor.get("grammar_family") or "")
                if status:
                    suffix = f" [coverage={status}"
                    if recognizer:
                        suffix += f", recognizer={recognizer}"
                    if owner_function:
                        suffix += f", function={owner_function}"
                    if role:
                        suffix += f", role={role}"
                    if risk:
                        suffix += f", risk={risk}"
                    if family:
                        suffix += f", family={family}"
                    suffix += "]"
                    snippet = f"{snippet}{suffix}"
            lines.append(
                f"| {hit['line']} | {hit['category']} | {hit['label']} | {snippet} |"
            )
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Raw-``re`` ratchet (read by tests/test_regex_ratchet.py)
# ---------------------------------------------------------------------------
#
# The counted quantity is every reference to a regex-engine function (and the
# ``Scanner`` class) of the standard ``re`` module or the third-party ``regex``
# module in a source file under ``src/lawvm``. The one exempt file is
# ``core/regex_safety.py``, which owns the bounded constructors that replace
# raw use. The count is read from the AST, so comments, strings and docstrings
# never count. These all count the same as ``re.search``: ``import re as _re``;
# ``import regex [as re]``; ``from re import search [as s]`` (each use of the
# name); ``from <any module> import re [as r]``; ``X.re.search`` chains;
# ``R = re`` and ``f = re.compile`` rebindings (each use of the new name). A
# name shadowed by a function parameter or a local binding is not counted.
# A class body can look up an enclosing name before its class-local binding
# runs, so either candidate contributes to the count there.
# These fail loud, because the counter cannot follow them: ``from re import *``,
# ``__import__``/``importlib.import_module`` of ``re``/``regex``, and
# ``getattr`` on the module, and a global/nonlocal alias export from an inner
# scope. A pattern built by a ``regex_safety`` constructor
# is not raw use, and neither is a method call on an already-compiled pattern:
# the compile that produced it is the counted site. ``re.escape``, flags and
# the ``re.Pattern`` / ``re.Match`` types do not count.
#
# Not followed (stated limits): the module reached through containers,
# attributes of other objects (``self.r = re``), ``globals()``/``vars()``,
# ``exec``/``eval``, a module object passed as an argument, and a dynamic
# import whose module name is not a string literal.

_DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[1]

RAW_RE_SCAN_ROOT = Path("src/lawvm")
RAW_RE_EXEMPT_FILES: frozenset[str] = frozenset({"src/lawvm/core/regex_safety.py"})
RAW_RE_FUNCTIONS: frozenset[str] = frozenset(
    {
        "compile", "search", "match", "fullmatch", "finditer", "findall",
        "sub", "subn", "split", "Scanner",
    }
)
RAW_RE_MODULES: frozenset[str] = frozenset({"re", "regex"})
RATCHET_BASELINE_PATH = Path("tests/data/regex_ratchet_baseline.json")


class UncountableRawReUse(ValueError):
    """A construction through which the raw-``re`` counter cannot follow the module."""


def _rel_posix(path: Path, repo_root: Path) -> str:
    try:
        return path.resolve().relative_to(repo_root).as_posix()
    except ValueError:
        return path.as_posix()


def iter_scanned_files(repo_root: Path | None = None) -> list[str]:
    """Every python file under ``src/lawvm`` except the exempt constructor owner."""
    root = (repo_root or _DEFAULT_REPO_ROOT).resolve()
    scanned: list[str] = []
    for pyfile in sorted((root / RAW_RE_SCAN_ROOT).rglob("*.py")):
        rel = _rel_posix(pyfile, root)
        if rel in RAW_RE_EXEMPT_FILES:
            continue
        scanned.append(rel)
    return scanned


_RAW_FUNCTION_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_RAW_COMPREHENSION_SCOPES = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _raw_scope_nodes(body: Iterable[ast.AST]) -> Iterable[ast.AST]:
    """Names evaluated in this scope, including headers of nested scopes."""
    stack = list(body)
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, _RAW_FUNCTION_SCOPES):
            stack.extend(ast.iter_child_nodes(node.args))
            if not isinstance(node, ast.Lambda):
                stack.extend(node.decorator_list)
                if node.returns is not None:
                    stack.append(node.returns)
        elif isinstance(node, ast.ClassDef):
            stack.extend((*node.bases, *node.keywords, *node.decorator_list))
        elif isinstance(node, _RAW_COMPREHENSION_SCOPES):
            stack.append(node.generators[0].iter)
        else:
            stack.extend(ast.iter_child_nodes(node))


def raw_re_site_lines(text: str, *, filename: str = "<text>") -> list[int]:
    """Line numbers of raw engine references, using lexical alias ownership."""
    tree = ast.parse(text, filename=filename)
    lines: list[int] = []

    def scan(
        body: Iterable[ast.AST],
        outer: dict[str, set[str]],
        parameters: Iterable[str] = (),
        *,
        class_scope: bool = False,
        module: dict[str, set[str]] | None = None,
    ) -> None:
        nodes = list(_raw_scope_nodes(body))
        local: dict[str, set[str]] = {name: set() for name in parameters}
        assignments: list[tuple[str, ast.expr]] = []
        external: dict[str, int] = {}
        globals_: set[str] = set()
        for node in nodes:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    bound = local.setdefault(alias.asname or root, set())
                    if alias.name in RAW_RE_MODULES or (root in RAW_RE_MODULES and not alias.asname):
                        bound.add("engine")
                    elif alias.name in {"importlib", "builtins"} or (root == "importlib" and not alias.asname):
                        bound.add(root)
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    bound = local.setdefault(alias.asname or alias.name, set())
                    if node.level:
                        continue
                    if node.module in RAW_RE_MODULES:
                        if alias.name == "*":
                            raise UncountableRawReUse(f"{filename}:{node.lineno}: from {node.module} import *")
                        if alias.name in RAW_RE_FUNCTIONS:
                            bound.add("site")
                    elif alias.name in RAW_RE_MODULES:
                        bound.add("engine")
                    elif (node.module, alias.name) in {("importlib", "import_module"), ("builtins", "__import__")}:
                        bound.add("dynamic_import")
                    elif (node.module, alias.name) == ("builtins", "getattr"):
                        bound.add("attribute_lookup")
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
                targets = node.targets if isinstance(node, ast.Assign) else (node.target,)
                if node.value is not None:
                    assignments.extend((target.id, node.value) for target in targets if isinstance(target, ast.Name))
            elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
                local.setdefault(node.id, set())
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                local.setdefault(node.name, set())
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                external.update((name, node.lineno) for name in node.names)
                if isinstance(node, ast.Global):
                    globals_.update(node.names)
            elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
                local.setdefault(node.name, set())
            elif isinstance(node, ast.MatchMapping) and node.rest:
                local.setdefault(node.rest, set())
        def reject_export(name: str, roles: set[str]) -> None:
            if roles and module is not None and name in external:
                raise UncountableRawReUse(
                    f"{filename}:{external[name]}: regex-related alias exported through {name!r}"
                )

        for name in external:
            declared = outer if name not in globals_ or module is None else module
            bound = local.setdefault(name, set())
            reject_export(name, bound)
            bound.update(declared.get(name, ()))

        def kinds(expr: ast.AST) -> set[str]:
            if isinstance(expr, ast.Name):
                inherited = outer.get(expr.id, set())
                owned = local.get(expr.id, inherited)
                if class_scope and expr.id not in external:
                    return owned | inherited
                return owned
            if not isinstance(expr, ast.Attribute):
                return set()
            receiver = kinds(expr.value)
            if expr.attr in RAW_RE_MODULES:
                return {"engine"}
            if expr.attr in RAW_RE_FUNCTIONS and "engine" in receiver:
                return {"site"}
            if (expr.attr == "import_module" and "importlib" in receiver) or (
                expr.attr == "__import__" and "builtins" in receiver
            ):
                return {"dynamic_import"}
            if expr.attr == "getattr" and "builtins" in receiver:
                return {"attribute_lookup"}
            return set()

        changed = True
        while changed:
            changed = False
            for name, value in assignments:
                bound = local.setdefault(name, set(outer.get(name, ())))
                derived = kinds(value)
                reject_export(name, derived)
                new = derived - bound
                if new:
                    bound.update(new)
                    changed = True

        visible = outer | local
        if module is None:
            module = visible
        enclosing = outer if class_scope else visible
        for node in nodes:
            if isinstance(node, ast.Call):
                callee = kinds(node.func)
                if "dynamic_import" in callee:
                    argument = node.args[0] if node.args else next(
                        (kw.value for kw in node.keywords if kw.arg == "name"), None
                    )
                    if (
                        isinstance(argument, ast.Constant)
                        and isinstance(argument.value, str)
                        and argument.value.split(".")[0] in RAW_RE_MODULES
                    ):
                        raise UncountableRawReUse(f"{filename}:{node.lineno}: dynamic import of {argument.value!r}")
                if "attribute_lookup" in callee and node.args and "engine" in kinds(node.args[0]):
                    raise UncountableRawReUse(f"{filename}:{node.lineno}: getattr on a regex engine")
            elif isinstance(node, (ast.Name, ast.Attribute)):
                if isinstance(node.ctx, ast.Load) and "site" in kinds(node):
                    lines.append(node.lineno)
            elif isinstance(node, _RAW_FUNCTION_SCOPES):
                args = node.args
                params = (
                    param.arg
                    for param in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg)
                    if param is not None
                )
                scan((node.body,) if isinstance(node, ast.Lambda) else node.body, enclosing, params, module=module)
            elif isinstance(node, ast.ClassDef):
                scan(node.body, enclosing, class_scope=True, module=module)
            elif isinstance(node, _RAW_COMPREHENSION_SCOPES):
                generator, *rest = node.generators
                produced = (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,)
                scan((generator.target, *generator.ifs, *rest, *produced), enclosing, module=module)

    scan(tree.body, {"__import__": {"dynamic_import"}, "getattr": {"attribute_lookup"}})
    return sorted(lines)


def scan_raw_re_counts(repo_root: Path | None = None) -> dict[str, int]:
    """``{file: raw re site count}`` over the scanned tree; files at zero omitted."""
    root = (repo_root or _DEFAULT_REPO_ROOT).resolve()
    counts: dict[str, int] = {}
    for rel in iter_scanned_files(root):
        n = len(raw_re_site_lines((root / rel).read_text(encoding="utf-8"), filename=rel))
        if n:
            counts[rel] = n
    return counts


def load_ratchet_baseline(repo_root: Path | None = None) -> dict[str, int]:
    root = (repo_root or _DEFAULT_REPO_ROOT).resolve()
    payload = json.loads((root / RATCHET_BASELINE_PATH).read_text(encoding="utf-8"))
    counts = payload["raw_re_counts"]
    return {str(rel): int(n) for rel, n in counts.items()}


def write_ratchet_baseline(repo_root: Path | None = None) -> Path:
    root = (repo_root or _DEFAULT_REPO_ROOT).resolve()
    out_path = root / RATCHET_BASELINE_PATH
    payload = {
        "_doc": (
            "Per-file count of raw `re` engine-function references under src/lawvm "
            "(core/regex_safety.py exempt). A count may not rise; when it falls the "
            "lower value must be committed. Regenerate with `uv run python "
            "scripts/inventory_parser_smells.py --update-baseline`. Counted by "
            "raw_re_site_lines in scripts/inventory_parser_smells.py."
        ),
        "raw_re_counts": dict(sorted(scan_raw_re_counts(root).items())),
    }
    out_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return out_path


# ===========================================================================
# FW-08: frozen-residue structural sensors (registry row FW-08)
# ===========================================================================
#
# FW-08 wires four LONG-KNOWN structural smell categories (the §45 enforcement
# gate (2) "frozen residue" sensors) as a monotone ratchet over the same file
# set as the raw-``re`` ratchet (``iter_scanned_files``). These are the recurring per-op-parse smell
# shapes the parser-smell inventory has flagged as prose for a while; FW-08 freezes
# the current count at a committed baseline that may only fall. All four are
# AST-based (so comments / docstrings never mis-count) and intentionally narrow —
# each is a STRUCTURAL sensor (a shape), not a semantic proof.
#
# The four categories:
#
#   per_op_fstring_regex     — an f-string (JoinedStr) used as the PATTERN argument
#                              of re.compile/re.search/.../finditer INSIDE A FUNCTION
#                              BODY. A per-op f-string-built regex bakes a value into
#                              the pattern at call time (the classic per-op recompile
#                              smell); the pattern should be a module constant or
#                              built once per value by a cached
#                              compile_classifier_regex builder. A call at module or
#                              class scope runs once at import and is not counted.
#   multi_finditer_same_src  — two or more `<X>.finditer(<same-name>)` /
#                              `re.finditer(_, <same-name>)` calls over the SAME
#                              searched-string name that can run in one call of a
#                              function (a multi-pass scan over one source —
#                              span-ownership smell). Calls in alternative arms of one
#                              if/else, conditional expression or match, or split by
#                              an early return/raise/continue/break, are one pass.
#   span_overlap_dedup       — a function that both computes a span/interval overlap
#                              (`*.start`/`*.end`/`.span()` compared) AND maintains a
#                              dedup/seen set (`seen`/`used`/`_dedup` membership) —
#                              the ad-hoc span-overlap-dedup shape that should be a
#                              typed partition/coverage account.
#   clause_boundary_dup      — rule-of-three clause-boundary duplication: three or
#                              more near-identical clause-boundary literal patterns
#                              (a repeated boundary token like a §/subsection/clause
#                              splitter) within one file — the missing-abstraction
#                              signal (AGENTS.md §2.6 rule-of-three).

_FW08_REGEX_PATTERN_METHODS = frozenset(
    {"compile", "search", "finditer", "findall", "match", "sub", "subn", "split"}
)
_FW08_BOUNDARY_TOKEN_RE = re.compile(
    r"(?:§|pykäl|momentt|subsection|paragraph|clause|kohdan|kohta)",
    re.IGNORECASE,
)
_FW08_REGEX_BINDING_RE = re.compile(
    r"(?:pattern|regex|boundary)|(?:_RE|_PATTERNS?)$",
    re.IGNORECASE,
)
_FW08_SPAN_NAME_RE = re.compile(
    r"(?:^|_)(?:start|end|span)(?:$|_)",
    re.IGNORECASE,
)
_FW08_OVERLAP_HELPER_RE = re.compile(
    r"(?:span(?:s)?_)?overlap$",
    re.IGNORECASE,
)


def _fw08_is_regex_call(call: ast.Call) -> tuple[bool, str | None]:
    """(is_regex_call, first_pattern_arg_is_fstring? marker). Recognises
    ``re.<m>(...)`` and ``<CONST>.<m>(...)`` for the targeted methods."""
    func = call.func
    if not isinstance(func, ast.Attribute):
        return False, None
    if func.attr not in _FW08_REGEX_PATTERN_METHODS:
        return False, None
    receiver = func.value
    is_re_module = isinstance(receiver, ast.Name) and receiver.id == "re"
    is_const = isinstance(receiver, ast.Name) and bool(
        re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(?:_RE|_PATTERN|_re|_pattern)", receiver.id)
    )
    if not (is_re_module or is_const):
        return False, None
    return True, None


def _searched_name(call: ast.Call) -> str | None:
    """For a `.finditer(x)` / `re.finditer(pat, x)` call, the bare NAME of the
    searched string argument (the last positional arg for re.* calls, the first
    for `<CONST>.finditer(x)`). None if not a bare name."""
    func = call.func
    if not isinstance(func, ast.Attribute):
        return None
    args = call.args
    if not args:
        return None
    is_re_module = isinstance(func.value, ast.Name) and func.value.id == "re"
    arg = args[-1] if is_re_module else args[0]
    return arg.id if isinstance(arg, ast.Name) else None


def _fw08_walk_inside_functions(tree: ast.AST) -> list[ast.AST]:
    """Every node that sits inside a function or lambda body, at any depth.

    Decorators, default values and annotations of a ``def`` are evaluated at
    definition time, so they are not part of the body."""
    inside: list[ast.AST] = []
    pending: list[tuple[ast.AST, bool]] = [(tree, False)]
    while pending:
        node, in_function = pending.pop()
        if in_function:
            inside.append(node)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for child in node.body:
                pending.append((child, True))
            for field_name in ("decorator_list", "returns"):
                value = getattr(node, field_name)
                for child in value if isinstance(value, list) else [value]:
                    if child is not None:
                        pending.append((child, in_function))
            pending.append((node.args, in_function))
        elif isinstance(node, ast.Lambda):
            pending.append((node.body, True))
            pending.append((node.args, in_function))
        else:
            for child in ast.iter_child_nodes(node):
                pending.append((child, in_function))
    return inside


def _fw08_per_op_fstring_regex(tree: ast.AST) -> list[int]:
    """Lines where an f-string (JoinedStr) is the PATTERN arg of a regex call
    inside a function body.

    A call at module or class scope runs once at import, so its f-string is a
    module constant composed from other constants, not a per-operation pattern.
    A lambda is treated like a function.
    """
    hits: list[int] = []
    for node in _fw08_walk_inside_functions(tree):
        if not isinstance(node, ast.Call):
            continue
        ok, _ = _fw08_is_regex_call(node)
        if not ok:
            continue
        func = node.func
        assert isinstance(func, ast.Attribute)
        is_re_module = isinstance(func.value, ast.Name) and func.value.id == "re"
        # Pattern arg: first positional for re.compile/re.search(...); for a
        # `<CONST>.finditer(text)` the receiver is the compiled pattern, so a
        # JoinedStr pattern only arises on the re-module form.
        if not is_re_module or not node.args:
            continue
        if isinstance(node.args[0], ast.JoinedStr):
            hits.append(getattr(node, "lineno", 0))
    return sorted(hits)


def _fw08_finditer_lines_by_name(node: ast.AST) -> dict[str, list[int]]:
    """Per searched-string name, the lines of the ``finditer`` calls on the
    heaviest single execution path through ``node``.

    The arms of one ``if``/``else``, conditional expression or ``match`` are
    alternatives: only one runs, so only the arm with the most calls counts.
    An ``if`` whose body ends in ``return``/``raise``/``continue``/``break``
    makes the statements after it the alternative to its body. Everything else
    (loops, ``try``, sequential statements) sums, so the count never
    undercounts a real multi-pass scan. Nested function, class and lambda
    bodies are their own scopes and are not folded in.
    """
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        return {}
    found: dict[str, list[int]] = {}
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "finditer":
            name = _searched_name(node)
            if name is not None:
                found[name] = [getattr(node, "lineno", 0)]
    if isinstance(node, ast.If):
        _fw08_add_lines(found, _fw08_finditer_lines_by_name(node.test))
        _fw08_add_lines(found, _fw08_heaviest_arm([list(node.body), list(node.orelse)]))
    elif isinstance(node, ast.IfExp):
        _fw08_add_lines(found, _fw08_finditer_lines_by_name(node.test))
        _fw08_add_lines(found, _fw08_heaviest_arm([[node.body], [node.orelse]]))
    elif isinstance(node, ast.Match):
        _fw08_add_lines(found, _fw08_finditer_lines_by_name(node.subject))
        _fw08_add_lines(found, _fw08_heaviest_arm([list(case.body) for case in node.cases]))
    else:
        for _, value in ast.iter_fields(node):
            if isinstance(value, list):
                _fw08_add_lines(
                    found, _fw08_finditer_lines_in_sequence([v for v in value if isinstance(v, ast.AST)])
                )
            elif isinstance(value, ast.AST):
                _fw08_add_lines(found, _fw08_finditer_lines_by_name(value))
    return found


def _fw08_add_lines(found: dict[str, list[int]], extra: dict[str, list[int]]) -> None:
    for name, lines in extra.items():
        found.setdefault(name, []).extend(lines)


def _fw08_heaviest_arm(arms: list[list[ast.AST]]) -> dict[str, list[int]]:
    """Per name, the call lines of the arm with the most calls (alternatives)."""
    best: dict[str, list[int]] = {}
    for arm in arms:
        arm_found = _fw08_finditer_lines_in_sequence(arm)
        for name, lines in arm_found.items():
            if len(lines) > len(best.get(name, [])):
                best[name] = lines
    return best


def _fw08_finditer_lines_in_sequence(nodes: list[ast.AST]) -> dict[str, list[int]]:
    found: dict[str, list[int]] = {}
    for index, node in enumerate(nodes):
        if (
            isinstance(node, ast.If)
            and node.body
            and isinstance(node.body[-1], (ast.Return, ast.Raise, ast.Continue, ast.Break))
        ):
            _fw08_add_lines(found, _fw08_finditer_lines_by_name(node.test))
            _fw08_add_lines(
                found,
                _fw08_heaviest_arm([list(node.body), [*node.orelse, *nodes[index + 1 :]]]),
            )
            break
        _fw08_add_lines(found, _fw08_finditer_lines_by_name(node))
    return found


def _fw08_multi_finditer_same_source(tree: ast.AST) -> list[int]:
    """Lines of the 2nd+ finditer call over the SAME searched-string name within a
    single function scope (a multi-pass scan over one source). Nested function and
    class bodies are visited as their own scopes, never folded into the parent.
    ``finditer`` calls in alternative arms of one ``if``/``match`` are one pass.
    """
    hits: list[int] = []
    for scope in ast.walk(tree):
        if not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for lines in _fw08_finditer_lines_in_sequence(list(scope.body)).values():
            hits.extend(sorted(lines)[:-1])
    return sorted(hits)


def _fw08_contains_span_endpoint(node: ast.AST) -> bool:
    """Whether an expression contains a span endpoint or ``span()`` call."""
    if isinstance(node, ast.Name):
        return _FW08_SPAN_NAME_RE.search(node.id) is not None
    if isinstance(node, ast.Attribute):
        return node.attr in {"start", "end", "span"}
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return node.func.attr == "span"
    return any(_fw08_contains_span_endpoint(child) for child in ast.iter_child_nodes(node))


def _fw08_span_overlap_dedup(tree: ast.AST) -> list[int]:
    """Function-def lines that compare span endpoints and keep a dedup set.

    Merely reading ``match.start()``/``match.end()`` while de-duplicating exact
    references is not an overlap algorithm.  Require a comparison containing at
    least two endpoint expressions (``start``/``end``/``span()``) so citation
    dedup and horizon checks do not masquerade as span-overlap residue.
    """
    hits: list[int] = []
    for scope in ast.walk(tree):
        if not isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        has_span_overlap = False
        has_span_source = False
        has_overlap_helper = False
        has_dedup = False
        for node in ast.walk(scope):
            if isinstance(node, ast.Attribute) and node.attr in {"start", "end", "span"}:
                has_span_source = True
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "span":
                    has_span_source = True
                if (
                    _FW08_OVERLAP_HELPER_RE.fullmatch(node.func.attr.lstrip("_"))
                    is not None
                    and len(node.args) >= 2
                ):
                    has_overlap_helper = True
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if (
                    _FW08_OVERLAP_HELPER_RE.fullmatch(node.func.id.lstrip("_"))
                    is not None
                    and len(node.args) >= 2
                ):
                    has_overlap_helper = True
            if isinstance(node, ast.Compare):
                operands = (node.left, *node.comparators)
                endpoint_count = sum(
                    1
                    for operand in operands
                    if _fw08_contains_span_endpoint(operand)
                )
                ordered = any(
                    isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE))
                    for op in node.ops
                )
                if endpoint_count >= 2 and ordered:
                    has_span_overlap = True
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                # seen.add(...) / used.add(...)
                recv = node.func.value
                if (
                    node.func.attr == "add"
                    and isinstance(recv, ast.Name)
                    and any(tok in recv.id.lower() for tok in ("seen", "used", "dedup", "emitted"))
                ):
                    has_dedup = True
            if isinstance(node, ast.Compare):
                # membership test `x in seen`
                for op, comp in zip(node.ops, node.comparators, strict=False):
                    if isinstance(op, ast.In) and isinstance(comp, ast.Name):
                        if any(tok in comp.id.lower() for tok in ("seen", "used", "dedup", "emitted")):
                            has_dedup = True
        if has_overlap_helper:
            has_span_overlap = True
        if (
            (has_overlap_helper or (has_span_overlap and has_span_source))
            and has_dedup
        ):
            hits.append(getattr(scope, "lineno", 0))
    return hits


def _fw08_is_regex_pattern_literal(
    node: ast.Constant,
    parents: dict[ast.AST, ast.AST],
) -> bool:
    """Return whether ``node`` is owned by a regex-pattern context.

    The original sensor treated every repeated string containing a boundary
    word and a regex metacharacter as a pattern.  That admitted type
    annotations, logger messages, and prose/evidence strings (for example a
    sentence mentioning ``§ 6(2)``).  Walk through expression composition and
    accept only the narrow contexts that can actually carry a pattern: the
    first argument of an ``re.*`` call, a keyword named ``pattern``/``regex``,
    or a binding whose name explicitly identifies a pattern table/constant.
    """
    current: ast.AST = node
    while current in parents:
        parent = parents[current]
        if isinstance(
            parent,
            (
                ast.BinOp,
                ast.BoolOp,
                ast.JoinedStr,
                ast.FormattedValue,
                ast.Starred,
                ast.UnaryOp,
            ),
        ):
            current = parent
            continue

        if isinstance(parent, ast.Call):
            func = parent.func
            if (
                isinstance(func, ast.Attribute)
                and func.attr in _FW08_REGEX_PATTERN_METHODS
                and isinstance(func.value, ast.Name)
                and func.value.id == "re"
                and parent.args
                and current is parent.args[0]
            ):
                return True
            return False

        if isinstance(parent, ast.keyword):
            return bool(
                parent.arg
                and re.search(r"(?:pattern|regex|boundary)", parent.arg, re.IGNORECASE)
            )

        if isinstance(parent, (ast.Assign, ast.AnnAssign)):
            targets: list[ast.expr] = []
            if isinstance(parent, ast.Assign):
                targets.extend(parent.targets)
            else:
                targets.append(parent.target)
            return any(
                isinstance(target, ast.Name)
                and _FW08_REGEX_BINDING_RE.search(target.id) is not None
                for target in targets
            )

        if isinstance(parent, (ast.Dict, ast.List, ast.Set, ast.Tuple)):
            current = parent
            continue

        return False
    return False


def _fw08_clause_boundary_dup(text: str) -> list[int]:
    """File-level rule-of-three for owned clause-boundary regex literals.

    A candidate must name a clause-boundary token, look like a regex, and occur
    in a regex-pattern context (not merely in an annotation, log message, or
    prose/evidence string).  Repeated literals are reported from their 3rd
    occurrence onward (the over-threshold duplication debt).

    NARROW by design: it flags genuine COPY duplication of the SAME boundary
    pattern (the missing-abstraction signal), not merely the presence of many
    distinct boundary patterns. A near-duplicate (differing by a char) is NOT
    caught — a verbatim-repeat sensor, not a fuzzy-similarity proof."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    by_literal: dict[str, list[int]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value
            # Looks like a regex (has a metachar) AND names a clause boundary token.
            if (
                _FW08_BOUNDARY_TOKEN_RE.search(v)
                and re.search(r"[\\\[\](){}|+*?^$]", v)
                and _fw08_is_regex_pattern_literal(node, parents)
            ):
                by_literal.setdefault(v, []).append(getattr(node, "lineno", 0))
    over: list[int] = []
    for lines in by_literal.values():
        if len(lines) >= 3:
            over.extend(sorted(lines)[2:])
    return sorted(over)


def scan_frozen_residue_sensors(repo_root: Path | None = None) -> dict[str, Any]:
    """FW-08 structural-sensor scan over ``iter_scanned_files``.

    Returns ``{"category_counts": {cat: {rel: count}}, "totals": {cat: int},
    "grand_total": int}``. Each category's per-file count is a monotone ratchet
    quantity (may only fall).
    """
    root = (repo_root or _DEFAULT_REPO_ROOT).resolve()
    category_counts: dict[str, dict[str, int]] = {
        "per_op_fstring_regex": {},
        "multi_finditer_same_src": {},
        "span_overlap_dedup": {},
        "clause_boundary_dup": {},
    }
    for rel in iter_scanned_files(root):
        path = root / rel
        try:
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text)
        except (OSError, SyntaxError):
            continue
        per_op = len(_fw08_per_op_fstring_regex(tree))
        multi = len(_fw08_multi_finditer_same_source(tree))
        span = len(_fw08_span_overlap_dedup(tree))
        clause = len(_fw08_clause_boundary_dup(text))
        if per_op:
            category_counts["per_op_fstring_regex"][rel] = per_op
        if multi:
            category_counts["multi_finditer_same_src"][rel] = multi
        if span:
            category_counts["span_overlap_dedup"][rel] = span
        if clause:
            category_counts["clause_boundary_dup"][rel] = clause
    totals = {cat: sum(files.values()) for cat, files in category_counts.items()}
    return {
        "category_counts": {
            cat: dict(sorted(files.items()))
            for cat, files in category_counts.items()
        },
        "totals": dict(sorted(totals.items())),
        "grand_total": sum(totals.values()),
    }


FROZEN_RESIDUE_SENSOR_BASELINE_PATH = Path(
    "tests/data/frozen_residue_sensor_baseline.json"
)


def frozen_residue_baseline_snapshot(repo_root: Path | None = None) -> dict[str, Any]:
    state = scan_frozen_residue_sensors(repo_root)
    return {
        "_doc": (
            "Monotone FW-08 frozen-residue structural-sensor baseline. Four "
            "AST-based categories (per_op_fstring_regex, multi_finditer_same_src, "
            "span_overlap_dedup, clause_boundary_dup) over every src/lawvm file "
            "except core/regex_safety.py (the raw-re ratchet scan set). Each per-file "
            "count may only FALL; a fall must be committed. Regenerate with "
            "`uv run python scripts/inventory_parser_smells.py "
            "--update-frozen-residue-baseline`. See "
            "tests/test_frozen_residue_sensors_ratchet.py and registry row FW-08."
        ),
        "category_counts": state["category_counts"],
        "totals": state["totals"],
        "grand_total": state["grand_total"],
    }


def write_frozen_residue_baseline(repo_root: Path | None = None) -> Path:
    root = (repo_root or _DEFAULT_REPO_ROOT).resolve()
    out_path = root / FROZEN_RESIDUE_SENSOR_BASELINE_PATH
    out_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot = frozen_residue_baseline_snapshot(root)
    if out_path.exists():
        previous = json.loads(out_path.read_text(encoding="utf-8"))["category_counts"]
        # New and temporarily tolerated sites remain visible to the frontier gate.
        for category, live in snapshot["category_counts"].items():
            counts = {
                path: min(count, live[path])
                for path, count in previous[category].items() if path in live
            }
            snapshot["category_counts"][category] = counts
            snapshot["totals"][category] = sum(counts.values())
        snapshot["grand_total"] = sum(snapshot["totals"].values())
    out_path.write_text(
        json.dumps(snapshot, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return out_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate parser smell inventory from known heuristic patterns."
    )
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help=(
            "Regenerate tests/data/regex_ratchet_baseline.json (per-file raw re "
            "counts) from the current tree. Commit it only when no file's count "
            "rose."
        ),
    )
    parser.add_argument(
        "--update-frozen-residue-baseline",
        action="store_true",
        help=(
            "Regenerate tests/data/frozen_residue_sensor_baseline.json (FW-08) "
            "from the current tree. Only ever commit a baseline whose per-category "
            "counts are <= the committed one (the ratchet only tightens)."
        ),
    )
    parser.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="Output format",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Optional output path; if omitted, prints to stdout",
    )
    parser.add_argument(
        "--category",
        action="append",
        default=None,
        help="Optional category filter (repeatable). "
        "Known values: "
        + ", ".join(sorted(SMELL_MARKERS))
        + ".",
    )
    parser.add_argument(
        "--marker",
        default=None,
        help="Optional substring/regex filter over marker snippet/label.",
    )
    parser.add_argument(
        "files",
        nargs="*",
        type=Path,
        default=DEFAULT_FILES,
        help="Files to scan; defaults to key Finland parser files",
    )
    return parser


# Backward-compatible alias retained for external callers and tests.
_build_parser = build_parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.update_baseline:
        out_path = write_ratchet_baseline()
        counts = load_ratchet_baseline()
        print(f"wrote {out_path} ({len(counts)} files, {sum(counts.values())} raw re sites)")
        return 0
    if args.update_frozen_residue_baseline:
        out_path = write_frozen_residue_baseline()
        snapshot = json.loads(out_path.read_text(encoding="utf-8"))
        print(
            f"wrote {out_path} (grand_total={snapshot['grand_total']}, "
            f"totals={snapshot['totals']})"
        )
        return 0
    categories = None if args.category is None else {category.strip() for category in args.category}
    if categories is not None:
        unknown = categories - set(SMELL_MARKERS)
        if unknown:
            raise SystemExit(f"Unknown categories: {', '.join(sorted(unknown))}")

    try:
        inventory = build_inventory(
            args.files,
            categories=categories,
            marker_filter=args.marker,
        )
    except re.error as exc:
        raise SystemExit(f"Invalid marker regex: {exc}") from exc

    if args.format == "json":
        text = json.dumps(inventory, indent=2, sort_keys=True, ensure_ascii=False)
    else:
        text = _to_markdown(inventory)

    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
