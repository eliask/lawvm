#!/usr/bin/env python3
"""Census + curtain for descriptor / @property inertness (Packet1 #2).

Scans semantic-profile roots (core + substrate) for property and descriptor
surface area, heuristically buckets each @property, splits Protocol stubs from
concrete carriers, and evaluates a shrink-only bank for ``@property`` on frozen
``@dataclass`` carriers.

Hard-zero (never banked):
  - ``cached_property``
  - custom ``__get__`` / ``__set__`` / ``__delete__`` descriptor methods
  - parse failures

Shrink-only banked debt: frozen-dataclass ``@property`` site keys
(``path:Class.prop``). Protocol ``@property`` stubs are excluded from debt.
Evidence only — does not authorize replay or amend the standard.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_ROOTS = (
    _REPO_ROOT / "src" / "lawvm" / "core",
    _REPO_ROOT / "src" / "lawvm" / "substrate",
)

SCHEMA_ID = "lawvm.descriptor_property_inertness_inventory"
SCHEMA_VERSION = 2
BASELINE_SCHEMA_ID = "lawvm.descriptor_property_inertness_baseline"
BASELINE_PATH = Path("tests/data/descriptor_property_inertness_baseline.json")

DISPOSITIONS = (
    "STORED_FIELD_ONLY",  # no @property; dataclass field access
    "CONSTANT_SENTINEL",
    "FIELD_ALIAS",
    "PURE_IDENTITY_ROOT",
    "PURE_DERIVED_PROJECTION",
    "AUTHORITY_ADJACENT",  # name or body touches authority/admission/eligible
    "UNCATEGORIZED",
)

_JOIN_METHODS = frozenset({"__eq__", "__hash__", "to_canonical_dict"})

_AUTHORITY_NAME_RE = re.compile(
    r"(authoriz|eligible|permit|authority|admission|standing|denominator|"
    r"replay_authorized|certif|validity|mutation)",
    re.I,
)
_ID_ROOT_RE = re.compile(r"(leaf_hash|content_address|_id$|_root$|_hash$)", re.I)
_SIDE_EFFECT_HINTS = (
    "open(",
    "os.environ",
    "getenv",
    "time.",
    "datetime.",
    "random.",
    "uuid.",
    "lru_cache",
    "cached_property",
    "global ",
    "self._cache",
    "self._mut",
)

_PROTOCOL_BASE_NAMES = frozenset({"Protocol", "typing.Protocol"})
_DESCRIPTOR_METHOD_NAMES = frozenset({"__get__", "__set__", "__delete__"})


@dataclass(frozen=True, slots=True)
class PropertyRecord:
    key: str
    path: str
    line: int
    class_name: str
    prop_name: str
    frozen_dataclass: bool
    is_protocol: bool
    disposition: str
    reliance_adjacent_name: bool
    body_lines: int
    side_effect_hints: tuple[str, ...]
    reasons: tuple[str, ...]

    @property
    def bank_key(self) -> str:
        """Stable shrink-only key (no line — edits that only move lines are inert)."""
        return f"{self.path}:{self.class_name}.{self.prop_name}"


@dataclass(frozen=True, slots=True)
class DescriptorHit:
    path: str
    line: int
    class_name: str
    kind: str
    label: str

    @property
    def site_key(self) -> str:
        return f"{self.path}:{self.line}:{self.kind}:{self.class_name}.{self.label}"


@dataclass(frozen=True, slots=True)
class PropertyJoinRead:
    path: str
    line: int
    class_name: str
    method_name: str
    prop_name: str

    @property
    def site_key(self) -> str:
        return (
            f"{self.path}:{self.line}:{self.class_name}."
            f"{self.method_name}->self.{self.prop_name}"
        )


@dataclass(frozen=True, slots=True)
class InventoryResidual:
    kind: str
    path: str
    detail: str


class DescriptorPropertyCurtainError(RuntimeError):
    """Raised when the descriptor/property curtain gate fails."""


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


def _dataclass_frozen(class_node: ast.ClassDef) -> bool:
    for deco in class_node.decorator_list:
        name = _decorator_name(deco)
        if name not in {"dataclass", "dataclasses.dataclass"}:
            continue
        if not isinstance(deco, ast.Call):
            return False
        for keyword in deco.keywords:
            if keyword.arg == "frozen":
                if isinstance(keyword.value, ast.Constant):
                    return keyword.value.value is True
    return False


def _is_protocol_class(class_node: ast.ClassDef) -> bool:
    for base in class_node.bases:
        name = _decorator_name(base) if not isinstance(base, ast.Subscript) else ""
        if isinstance(base, ast.Name) and base.id == "Protocol":
            return True
        if isinstance(base, ast.Attribute) and base.attr == "Protocol":
            return True
        if isinstance(base, ast.Subscript):
            inner = base.value
            if isinstance(inner, ast.Name) and inner.id == "Protocol":
                return True
            if isinstance(inner, ast.Attribute) and inner.attr == "Protocol":
                return True
        if name in _PROTOCOL_BASE_NAMES:
            return True
    return False


def _property_body_source(
    source_lines: Sequence[str], node: ast.FunctionDef | ast.AsyncFunctionDef
) -> str:
    start = node.lineno - 1
    end = node.end_lineno or node.lineno
    return "\n".join(source_lines[start:end])


def _classify_property(
    prop_name: str,
    body: str,
) -> tuple[str, tuple[str, ...]]:
    reasons: list[str] = []
    stripped = body.strip()
    side_hints = tuple(h for h in _SIDE_EFFECT_HINTS if h in body)

    if _AUTHORITY_NAME_RE.search(prop_name):
        reasons.append("authority_adjacent_name")
        return "AUTHORITY_ADJACENT", tuple(reasons)

    # Constant return: return False / return True / return None
    if re.search(r"^\s*return\s+(False|True|None)\s*$", stripped, re.M):
        reasons.append("constant_return")
        return "CONSTANT_SENTINEL", tuple(reasons)

    # Alias: return self.<field> possibly with comment only
    if re.search(r"^\s*return\s+self\.\w+\s*$", stripped, re.M) and "leaf_hash" not in body:
        reasons.append("field_alias")
        return "FIELD_ALIAS", tuple(reasons)

    if _ID_ROOT_RE.search(prop_name) or "leaf_hash(" in body or "content_address(" in body:
        reasons.append("identity_root_pattern")
        return "PURE_IDENTITY_ROOT", tuple(reasons)

    if side_hints:
        reasons.append("side_effect_hint")
        return "UNCATEGORIZED", tuple(reasons)

    if "return " in body:
        reasons.append("derived_projection")
        return "PURE_DERIVED_PROJECTION", tuple(reasons)

    reasons.append("empty_or_non_return")
    return "UNCATEGORIZED", tuple(reasons)


def _self_attr_reads(method: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(method):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "self"
        ):
            names.add(node.attr)
    return names


class _PropertyVisitor(ast.NodeVisitor):
    def __init__(self, *, path: str, source_lines: Sequence[str]) -> None:
        self.path = path
        self.source_lines = list(source_lines)
        self.records: list[PropertyRecord] = []
        self.descriptor_hits: list[DescriptorHit] = []
        self.cached_property_hits: list[DescriptorHit] = []
        self.join_reads: list[PropertyJoinRead] = []
        self._class_stack: list[str] = []
        self._frozen_stack: list[bool] = []
        self._protocol_stack: list[bool] = []

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._class_stack.append(node.name)
        self._frozen_stack.append(_dataclass_frozen(node))
        self._protocol_stack.append(_is_protocol_class(node))

        prop_names: set[str] = set()
        methods: dict[str, ast.AST] = {}
        for item in node.body:
            if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            methods[item.name] = item
            for deco in item.decorator_list:
                dname = _decorator_name(deco)
                if dname == "property":
                    prop_names.add(item.name)
                if dname in {"cached_property", "functools.cached_property"}:
                    self.cached_property_hits.append(
                        DescriptorHit(
                            path=self.path,
                            line=item.lineno,
                            class_name=node.name,
                            kind="cached_property",
                            label=item.name,
                        )
                    )
            if item.name in _DESCRIPTOR_METHOD_NAMES:
                self.descriptor_hits.append(
                    DescriptorHit(
                        path=self.path,
                        line=item.lineno,
                        class_name=node.name,
                        kind="custom_descriptor",
                        label=item.name,
                    )
                )

        for method_name in _JOIN_METHODS:
            method = methods.get(method_name)
            if method is None or not prop_names:
                continue
            method_lineno = getattr(method, "lineno", 0)
            assert isinstance(method_lineno, int)
            for attr in sorted(_self_attr_reads(method) & prop_names):
                self.join_reads.append(
                    PropertyJoinRead(
                        path=self.path,
                        line=method_lineno,
                        class_name=node.name,
                        method_name=method_name,
                        prop_name=attr,
                    )
                )

        self.generic_visit(node)
        self._class_stack.pop()
        self._frozen_stack.pop()
        self._protocol_stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._record_property_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._record_property_function(node)

    def _record_property_function(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef
    ) -> None:
        if not any(_decorator_name(d) == "property" for d in node.decorator_list):
            return
        class_name = self._class_stack[-1] if self._class_stack else "<module>"
        frozen = self._frozen_stack[-1] if self._frozen_stack else False
        is_protocol = self._protocol_stack[-1] if self._protocol_stack else False
        body = _property_body_source(self.source_lines, node)
        disposition, reasons = _classify_property(node.name, body)
        side_hints = tuple(h for h in _SIDE_EFFECT_HINTS if h in body)
        self.records.append(
            PropertyRecord(
                key=f"{self.path}:{node.lineno}:{class_name}.{node.name}",
                path=self.path,
                line=node.lineno,
                class_name=class_name,
                prop_name=node.name,
                frozen_dataclass=frozen,
                is_protocol=is_protocol,
                disposition=disposition,
                reliance_adjacent_name=bool(_AUTHORITY_NAME_RE.search(node.name)),
                body_lines=(node.end_lineno or node.lineno) - node.lineno + 1,
                side_effect_hints=side_hints,
                reasons=reasons,
            )
        )


def scan_source_text(
    text: str, *, rel_path: str = "<synthetic>"
) -> tuple[
    list[PropertyRecord],
    list[DescriptorHit],
    list[DescriptorHit],
    list[PropertyJoinRead],
    InventoryResidual | None,
]:
    """Parse one source buffer (tests / synthetic). Same shape as file scan."""
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return (
            [],
            [],
            [],
            [],
            InventoryResidual(
                kind="parse_failure",
                path=rel_path,
                detail=f"{exc.lineno}: {exc.msg}",
            ),
        )
    visitor = _PropertyVisitor(path=rel_path, source_lines=text.splitlines())
    visitor.visit(tree)
    return (
        visitor.records,
        visitor.cached_property_hits,
        visitor.descriptor_hits,
        visitor.join_reads,
        None,
    )


def _scan_file(
    path: Path, repo_root: Path
) -> tuple[
    list[PropertyRecord],
    list[DescriptorHit],
    list[DescriptorHit],
    list[PropertyJoinRead],
    InventoryResidual | None,
]:
    rel = path.relative_to(repo_root).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return (
            [],
            [],
            [],
            [],
            InventoryResidual(kind="parse_failure", path=rel, detail=str(exc)),
        )
    return scan_source_text(text, rel_path=rel)


def scan_tree(
    roots: tuple[Path, ...] = _DEFAULT_ROOTS,
    *,
    repo_root: Path = _REPO_ROOT,
) -> tuple[
    list[PropertyRecord],
    list[DescriptorHit],
    list[DescriptorHit],
    list[PropertyJoinRead],
    list[InventoryResidual],
]:
    records: list[PropertyRecord] = []
    cached: list[DescriptorHit] = []
    descriptors: list[DescriptorHit] = []
    join_reads: list[PropertyJoinRead] = []
    residuals: list[InventoryResidual] = []

    for root in roots:
        if not root.exists():
            residuals.append(
                InventoryResidual(
                    kind="missing_root",
                    path=str(root),
                    detail="root missing",
                )
            )
            continue
        for path in sorted(root.rglob("*.py")):
            file_records, file_cached, file_desc, file_joins, residual = _scan_file(
                path, repo_root
            )
            records.extend(file_records)
            cached.extend(file_cached)
            descriptors.extend(file_desc)
            join_reads.extend(file_joins)
            if residual is not None:
                residuals.append(residual)
    return records, cached, descriptors, join_reads, residuals


def bankable_property_keys(records: list[PropertyRecord]) -> list[str]:
    """Frozen-dataclass @property sites that are not Protocol stubs."""
    return sorted(
        {
            r.bank_key
            for r in records
            if r.frozen_dataclass and not r.is_protocol
        }
    )


def protocol_property_keys(records: list[PropertyRecord]) -> list[str]:
    return sorted({r.bank_key for r in records if r.is_protocol})


def hard_zero_residuals(residuals: list[InventoryResidual]) -> list[InventoryResidual]:
    return [r for r in residuals if r.kind == "parse_failure"]


def hard_zero_cached_property(
    hits: list[DescriptorHit],
) -> list[DescriptorHit]:
    return list(hits)


def hard_zero_custom_descriptors(
    hits: list[DescriptorHit],
) -> list[DescriptorHit]:
    return list(hits)


def baseline_payload(
    records: list[PropertyRecord],
    *,
    site_notes: dict[str, str] | None = None,
) -> dict[str, object]:
    banked = bankable_property_keys(records)
    frozen = [r for r in records if r.frozen_dataclass and not r.is_protocol]
    return {
        "_doc": (
            "Shrink-only banked @property sites on frozen @dataclass carriers in "
            "semantic-profile core+substrate (Packet1 #2 DETECTOR_REFINED). "
            "Protocol @property stubs are excluded. Hard-zero: cached_property, "
            "custom __get__/__set__/__delete__, parse_failure. New unbanked "
            "frozen-carrier properties fail. Regenerate with "
            "`uv run python scripts/inventory_descriptor_property_inertness.py "
            "--update-baseline` after paying down sites. Does not authorize "
            "replay or claim all banked properties were line-reviewed."
        ),
        "schema_id": BASELINE_SCHEMA_ID,
        "schema_version": 1,
        "banked_sites": banked,
        "banked_count": len(banked),
        "disposition_counts": dict(
            sorted(Counter(r.disposition for r in frozen).items())
        ),
        "site_notes": site_notes or {},
    }


def load_baseline(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def evaluate_against_baseline(
    records: list[PropertyRecord],
    cached_hits: list[DescriptorHit],
    descriptor_hits: list[DescriptorHit],
    residuals: list[InventoryResidual],
    baseline: dict[str, object],
) -> None:
    hard_r = hard_zero_residuals(residuals)
    if hard_r:
        raise DescriptorPropertyCurtainError(
            "Hard-zero residuals:\n"
            + "\n".join(f"  {r.kind} {r.path} {r.detail}" for r in hard_r)
        )
    hard_cached = hard_zero_cached_property(cached_hits)
    if hard_cached:
        raise DescriptorPropertyCurtainError(
            "cached_property is hard-zero in semantic profile:\n"
            + "\n".join(f"  {h.site_key}" for h in hard_cached)
        )
    hard_desc = hard_zero_custom_descriptors(descriptor_hits)
    if hard_desc:
        raise DescriptorPropertyCurtainError(
            "custom __get__/__set__/__delete__ is hard-zero in semantic profile:\n"
            + "\n".join(f"  {h.site_key}" for h in hard_desc)
        )
    banked_raw = baseline.get("banked_sites", [])
    if not isinstance(banked_raw, list):
        raise DescriptorPropertyCurtainError("baseline banked_sites must be a list")
    banked = {str(item) for item in banked_raw}
    current = set(bankable_property_keys(records))
    new = sorted(current - banked)
    if new:
        raise DescriptorPropertyCurtainError(
            "New unbanked @property on frozen @dataclass carriers:\n  "
            + "\n  ".join(new)
            + "\n\nPrefer an explicit named projection / init=False stored field, "
            "or regenerate the baseline only after review via "
            "`uv run python scripts/inventory_descriptor_property_inertness.py "
            "--update-baseline`."
        )
    stale = sorted(banked - current)
    if stale:
        raise DescriptorPropertyCurtainError(
            "Baseline lists paid-down @property sites — shrink the baseline:\n  "
            + "\n  ".join(stale)
        )


def build_report(
    roots: tuple[Path, ...] = _DEFAULT_ROOTS,
    *,
    repo_root: Path = _REPO_ROOT,
) -> dict[str, object]:
    records, cached, descriptors, join_reads, residuals = scan_tree(
        roots, repo_root=repo_root
    )
    disposition_counts = Counter(r.disposition for r in records)
    frozen_with_prop = [
        r for r in records if r.frozen_dataclass and not r.is_protocol
    ]
    protocol_props = [r for r in records if r.is_protocol]
    authority_adjacent = [r for r in records if r.disposition == "AUTHORITY_ADJACENT"]
    side_effect = [r for r in records if r.side_effect_hints]
    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "property_count": len(records),
        "property_files": len({r.path for r in records}),
        "frozen_dataclass_property_count": len(frozen_with_prop),
        "protocol_property_count": len(protocol_props),
        "bankable_property_count": len(bankable_property_keys(records)),
        "disposition_counts": dict(sorted(disposition_counts.items())),
        "cached_property_hits": [asdict(h) for h in cached],
        "custom_descriptor_hits": [asdict(h) for h in descriptors],
        "join_property_read_count": len(join_reads),
        "join_property_reads_sample": [asdict(j) for j in join_reads[:40]],
        "authority_adjacent_properties": [asdict(r) for r in authority_adjacent[:40]],
        "authority_adjacent_total": len(authority_adjacent),
        "side_effect_hint_properties": [asdict(r) for r in side_effect[:20]],
        "side_effect_hint_total": len(side_effect),
        "protocol_property_keys": protocol_property_keys(records),
        "residuals": [asdict(r) for r in residuals],
        "records_sample": [asdict(r) for r in records[:15]],
    }


def _scan_roots(roots: tuple[Path, ...], repo_root: Path) -> dict[str, object]:
    """Backward-compatible report builder used by older exam callers."""
    return build_report(roots, repo_root=repo_root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit full JSON report to stdout",
    )
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help="Rewrite tests/data/descriptor_property_inertness_baseline.json",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=_REPO_ROOT / BASELINE_PATH,
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Evaluate current census against the shrink-only baseline",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=_REPO_ROOT,
        help="Repository root (default: parent of scripts/)",
    )
    args = parser.parse_args(argv)
    records, cached, descriptors, _join_reads, residuals = scan_tree(
        _DEFAULT_ROOTS, repo_root=args.repo_root
    )
    if args.update_baseline:
        payload = baseline_payload(records)
        args.baseline.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"Wrote {payload['banked_count']} banked sites to {args.baseline}")
        return 0

    if args.check:
        baseline = load_baseline(args.baseline)
        evaluate_against_baseline(records, cached, descriptors, residuals, baseline)
        print(
            f"gate clear: banked={len(bankable_property_keys(records))} "
            f"cached_property=0 custom_descriptor=0"
        )
        return 0

    report = build_report(_DEFAULT_ROOTS, repo_root=args.repo_root)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(f"properties: {report['property_count']} in {report['property_files']} files")
        print(
            f"frozen-dataclass properties (excl. Protocol): "
            f"{report['frozen_dataclass_property_count']}"
        )
        print(f"protocol properties: {report['protocol_property_count']}")
        print("dispositions:", report["disposition_counts"])
        print(f"cached_property hits: {len(cached)}")
        print(f"custom descriptor hits: {len(descriptors)}")
        print(f"join property reads: {report['join_property_read_count']}")
        print(f"authority-adjacent: {report['authority_adjacent_total']}")
        print(f"side-effect hints: {report['side_effect_hint_total']}")
        if report["residuals"]:
            print("residuals:", report["residuals"])
    return 1 if residuals else 0


if __name__ == "__main__":
    sys.exit(main())
