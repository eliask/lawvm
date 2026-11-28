"""Frozen/slots discipline curtain for the five §1.9 in-scope carriers.

AGENTS.md §1.9 ("Typed carriers over dynamic shape") requires that
semantic-field dataclasses at phase boundaries be `@dataclass(frozen=True,
slots=True)` so the legal-state, evidence, and source planes stay
type-distinct and a value cannot silently mutate across a phase seam.

This is a targeted ratchet over the seven semantic carriers named across the
§1.9 task ("Frozen/slots discipline for legal-state carriers") and its
Wave-2 follow-up (scope-confidence protocol riders):

  - lawvm.core.ir:ProvisionVersion        (legal-state plane)
  - lawvm.core.ir:ProvisionTimeline       (legal-state plane)
  - lawvm.core.timeline_consistency:ConsistencyDivergence  (evidence plane)
  - lawvm.finland.fixed_term_expiry:FixedTermDiagnostic   (evidence plane)
  - lawvm.finland.fixed_term_expiry:FixedTermExtraction   (evidence plane)
  - lawvm.finland.ops:ScopeConfidence     (Wave-2 — scope-confidence carrier)
  - lawvm.norway.scope_confidence:NOScopeConfidence  (Wave-2 — NO sibling)

Each in-scope carrier MUST be `@dataclass(frozen=True, slots=True)`,
unless it is registered in ``_BLOCKED_MIGRATION`` (a typed carrier that
MUST be frozen per §1.9 but is blocked by an in-place mutation consumer
outside the strict task scope) or ``_GENUINELY_MUTABLE`` (mutable
runtime-state by design — accumulator sinks, builder patterns, mutable
per-call contexts).

Adding NEW entries to ``_BLOCKED_MIGRATION`` is allowed only with a
consumer-site witness (file:line) in the justification text, so every
allowlisted deferral is bounded by an audit task — not forgetfulness.

The curtain is also widened to all of ``src/lawvm/core`` (including
``promotion_chain_carriers``): every ``@dataclass`` there must be
``frozen=True`` and ``slots=True`` unless allowlisted or recorded in the
monotone debt baseline
(``tests/data/core_dataclass_frozen_slots_debt_baseline.json``).
"""

import ast
import dataclasses
import functools
import json
import pathlib
import re
import sys
from typing import NamedTuple, Optional, TypedDict, override, Any, cast

import pytest

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    ProvisionTimeline,
    ProvisionVersion,
)
from lawvm.core.semantic_types import IRNodeKind

# One worker owns this module so its cached live-tree scan runs once.
pytestmark = pytest.mark.xdist_group("test_frozen_slots_discipline")

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


@functools.cache
def _repo_python_sources() -> tuple[tuple[pathlib.Path, str], ...]:
    """Repo-relative path and text of every tracked-style ``*.py``, read once."""
    skip_roots = {"subprojects", ".venv", "data", "notes_internal", "__pycache__"}
    out: list[tuple[pathlib.Path, str]] = []
    for path in sorted(_REPO_ROOT.rglob("*.py")):
        rel = path.relative_to(_REPO_ROOT)
        if any(part in skip_roots or part.startswith(".") for part in rel.parts):
            continue
        out.append((rel, path.read_text(encoding="utf-8")))
    return tuple(out)


def test_repo_uses_stdlib_override_on_the_python314_floor() -> None:
    """Tracked Python must not carry a compatibility import for ``override``."""

    offenders: list[str] = []
    for rel, text in _repo_python_sources():
        tree = ast.parse(text, filename=str(_REPO_ROOT / rel))
        for node in tree.body:
            if not isinstance(node, ast.ImportFrom) or node.module != "typing_extensions":
                continue
            if any(alias.name == "override" for alias in node.names):
                offenders.append(str(rel))

    assert offenders == []


def scan_future_annotations_imports(
    text: str, *, rel_path: str = "<synthetic>"
) -> list[tuple[str, int]]:
    """Return ``(rel_path, lineno)`` for PEP 563 ``future annotations`` imports."""
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - defensive
        return []
    hits: list[tuple[str, int]] = []
    for node in tree.body:
        if not isinstance(node, ast.ImportFrom) or node.module != "__future__":
            continue
        if any(alias.name == "annotations" for alias in node.names):
            hits.append((rel_path, node.lineno))
    return hits


def test_repo_does_not_use_pep563_future_annotations_on_the_python314_floor() -> None:
    """Tracked Python uses PEP 649 deferred annotations, not PEP 563 stringification."""

    offenders: list[str] = []
    for rel, text in _repo_python_sources():
        hits = scan_future_annotations_imports(text, rel_path=str(rel))
        offenders.extend(path for path, _lineno in hits)

    assert offenders == []


class TestFutureAnnotationsGuardLiveness:
    def test_future_annotations_import_is_flagged(self) -> None:
        text = "from __future__ import annotations\n\nx = 1\n"
        assert scan_future_annotations_imports(text) == [("<synthetic>", 1)]

    def test_future_annotations_with_other_future_imports_is_flagged(self) -> None:
        text = "from __future__ import annotations, print_function\n"
        assert scan_future_annotations_imports(text) == [("<synthetic>", 1)]

    def test_plain_import_is_clean(self) -> None:
        text = "from typing import override\n\nx = 1\n"
        assert scan_future_annotations_imports(text) == []

    def test_runtime_annotations_string_in_docstring_is_clean(self) -> None:
        text = '"""Uses annotations as a word, not PEP 563."""\n\nx = 1\n'
        assert scan_future_annotations_imports(text) == []


def test_stdlib_override_marks_the_runtime_contract() -> None:
    class Base:
        def value(self) -> str:
            return "base"

    class Child(Base):
        @override
        def value(self) -> str:
            return "child"

    # The marker is intentionally an implementation detail of the decorator;
    # this test-local reflection keeps the production semantic cone static.
    assert getattr(Child.value, "__override__", False) is True


class Carrier(NamedTuple):
    """One in-scope @dataclass carrier to assert discipline over."""

    module: str  # dotted import path of the containing module
    cls: str
    file: str  # repo-relative path of the module file


_IN_SCOPE_CARRIERS: tuple[Carrier, ...] = (
    Carrier("lawvm.core.ir", "ProvisionVersion", "src/lawvm/core/ir.py"),
    Carrier("lawvm.core.ir", "ProvisionTimeline", "src/lawvm/core/ir.py"),
    Carrier(
        "lawvm.core.timeline_consistency",
        "ConsistencyDivergence",
        "src/lawvm/core/timeline_consistency.py",
    ),
    Carrier(
        "lawvm.finland.fixed_term_expiry",
        "FixedTermDiagnostic",
        "src/lawvm/finland/fixed_term_expiry.py",
    ),
    Carrier(
        "lawvm.finland.fixed_term_expiry",
        "FixedTermExtraction",
        "src/lawvm/finland/fixed_term_expiry.py",
    ),
    # --- Wave-2 follow-up: scope-confidence protocol riders
    # (AGENTS.md §1.9 / §2.2 — frontend-owned typed witness stored on
    # ``LegalOperation.scope_confidence``; the nominal contract lives in
    # ``lawvm.core.scope_confidence`` and these are the producer instances
    # registered by the AST parity check in test_scope_confidence_contract.py).
    Carrier(
        "lawvm.finland.ops",
        "ScopeConfidence",
        "src/lawvm/finland/ops.py",
    ),
    Carrier(
        "lawvm.norway.scope_confidence",
        "NOScopeConfidence",
        "src/lawvm/norway/scope_confidence.py",
    ),
)


# Each allowlist key is "<dotted.module>:<ClassName>" -> justification.
#
# BLOCKED-MIGRATION entries must, in their justification text, name at least
# one consumer-site witness in the form "<path>:<line>" so removing the
# entry is bounded by a concrete migration task. Each entry's text
# is verified by ``test_blocked_migration_allowlist_names_consumer_sites``.

_BLOCKED_MIGRATION: dict[str, str] = {
    # Empty as of iter2 W5 H5 — ProvisionVersion + ProvisionTimeline were
    # promoted to ``@dataclass(frozen=True, slots=True)`` and every in-place
    # mutation consumer (timeline.py / timeline_lineage.py /
    # timeline_temporal_events.py / timeline_consistency.py /
    # finland/replay_products.py) was migrated to ``dataclasses.replace``.
    # New blockers go here with a "<path>:<line>" consumer-site witness.
}


_GENUINELY_MUTABLE: dict[str, str] = {
    # --- core widen: mutable runtime-state by design (accumulators / caches) ---
    "lawvm.core.cross_jurisdiction_parity:_ProfileLiterals": (
        "AST harvest accumulator; fields assigned during ApplyProfile scan "
        "(src/lawvm/core/cross_jurisdiction_parity.py:287)."
    ),
    "lawvm.core.evidence_kernel:_EvalContext": (
        "Per-evaluation context with in-place set mutation "
        "(src/lawvm/core/evidence_kernel.py:271)."
    ),
    "lawvm.core.graph:BuildMeta": (
        "CorpusGraph build metadata filled incrementally during graph assembly "
        "(src/lawvm/core/graph.py:96)."
    ),
    "lawvm.core.graph:StatuteGraph": (
        "Mutable graph view container with list/dict fields populated during build "
        "(src/lawvm/core/graph.py:106)."
    ),
    "lawvm.core.graph:CorpusGraph": (
        "Mutable corpus graph builder with dict/list fields "
        "(src/lawvm/core/graph.py:129)."
    ),
    "lawvm.core.ir_helpers:_StructuralHashScope": (
        "Replay-local LRU hash cache; entries mutated in-place "
        "(src/lawvm/core/ir_helpers.py:105)."
    ),
    "lawvm.core.operation_calculus:_CanonicalNodeBytesCache": (
        "Bounded identity cache; _remember mutates entries in-place "
        "(src/lawvm/core/operation_calculus.py:93)."
    ),
    "lawvm.core.operation_calculus:StateHeadMemo": (
        "Bounded state-head memo; _node_cache cleared/mutated per replay step "
        "(src/lawvm/core/operation_calculus.py:232)."
    ),
    "lawvm.core.phase_result:PhaseBuilder": (
        "Explicit mutable stage-local builder frozen into PhaseResult "
        "(src/lawvm/core/phase_result.py:649)."
    ),
    "lawvm.core.pipeline_capture:AmendmentCapture": (
        "Pipeline capture accumulator; fields assigned in-place during capture "
        "(scripts/capture_gold.py:78)."
    ),
    "lawvm.core.promotion_chain_carriers.state_snapshot:_CaptureBudget": (
        "Traversal budget counters incremented during IR snapshot capture "
        "(src/lawvm/core/promotion_chain_carriers/state_snapshot.py:66)."
    ),
    "lawvm.core.regex_safety:RegexPrefilterStats": (
        "Module-level prefilter telemetry counters mutated via += "
        "(src/lawvm/core/regex_safety.py:803)."
    ),
    "lawvm.core.stage_artifact_store:_MutableStageRuntimeTotals": (
        "Stage runtime totals accumulator mutated on every cache hit/miss "
        "(src/lawvm/core/stage_artifact_store.py:997)."
    ),
    "lawvm.core.promotion_chain_carriers.state_snapshot:OwnedStateSnapshots": (
        "One-entry identity reuse of the last root capture; _last reassigned "
        "on each new root "
        "(src/lawvm/core/promotion_chain_carriers/state_snapshot.py:662)."
    ),
    "lawvm.core.state_head:StateHeadCache": (
        "Two-entry identity cache; _entries appended/truncated in-place "
        "(src/lawvm/core/state_head.py:41)."
    ),
    "lawvm.core.text_instruction_scope:_JsonTraversalBudget": (
        "JSON traversal budget decremented and seen-container set mutated "
        "(src/lawvm/core/text_instruction_scope.py:464)."
    ),
}

_CORE_SCAN_ROOT = "src/lawvm/core"
_CORE_DEBT_BASELINE_PATH = "tests/data/core_dataclass_frozen_slots_debt_baseline.json"


class CoreDataclassRecord(NamedTuple):
    """One @dataclass decoration under ``src/lawvm/core``."""

    key: str  # dotted.module:ClassName
    file: str
    line: int
    frozen: bool
    slots: bool
    kw_only: bool


class CoreDebtEntry(TypedDict):
    file: str
    line: int
    violations: list[str]


# --- AST scan helpers -------------------------------------------------------


def _is_dataclass_decorator(node: ast.expr) -> bool:
    """True for ``@dataclass`` / ``@dataclass(...)`` / ``@dataclasses.dataclass``."""
    func = node.func if isinstance(node, ast.Call) else node
    return (
        isinstance(func, ast.Name) and func.id == "dataclass"
    ) or (
        isinstance(func, ast.Attribute) and func.attr == "dataclass"
    )


def _decorator_kwargs(node: ast.expr) -> dict[str, ast.expr]:
    if isinstance(node, ast.Call):
        return {kw.arg: kw.value for kw in node.keywords if kw.arg is not None}
    return {}


def _is_true_value(value: Optional[ast.expr]) -> bool:
    """Return True when ``value`` literal-evaluates to True.

    Recognises ``True``, ``1``, and other truthy ``ast.Constant`` values,
    plus the ``True`` name (which appears when ``from __future__ import
    annotations`` is mixed with old-style ``frozen=True`` kwargs).
    """
    if value is None:
        return False
    if isinstance(value, ast.Constant):
        return bool(value.value)
    if isinstance(value, ast.Name) and value.id == "True":
        return True
    return False


def _extract_dataclass_flags(
    cls_node: ast.ClassDef,
) -> Optional[tuple[bool, bool, bool]]:
    """Return ``(frozen, slots, kw_only)`` for the first ``@dataclass``, or None."""
    for dec in cls_node.decorator_list:
        if not _is_dataclass_decorator(dec):
            continue
        kwargs = _decorator_kwargs(dec)
        return (
            _is_true_value(kwargs.get("frozen")),
            _is_true_value(kwargs.get("slots")),
            _is_true_value(kwargs.get("kw_only")),
        )
    return None


def _extract_dataclass_decoration(
    cls_node: ast.ClassDef,
) -> Optional[tuple[bool, bool]]:
    """Return ``(frozen, slots)`` for the first ``@dataclass`` on cls, or None."""
    flags = _extract_dataclass_flags(cls_node)
    if flags is None:
        return None
    frozen, slots, _kw_only = flags
    return frozen, slots


def _module_name_from_path(path: pathlib.Path, *, repo_root: pathlib.Path) -> str:
    rel = path.relative_to(repo_root / "src")
    return ".".join(rel.with_suffix("").parts)


def scan_core_dataclass_records(repo_root: pathlib.Path) -> list[CoreDataclassRecord]:
    """Return every ``@dataclass`` class under ``src/lawvm/core``."""
    records: list[CoreDataclassRecord] = []
    core_root = repo_root / _CORE_SCAN_ROOT
    for path in sorted(core_root.rglob("*.py")):
        rel = str(path.relative_to(repo_root))
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError:  # pragma: no cover - defensive
            continue
        mod = _module_name_from_path(path, repo_root=repo_root)
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            for dec in node.decorator_list:
                if not _is_dataclass_decorator(dec):
                    continue
                flags = _extract_dataclass_flags(node)
                if flags is None:
                    continue
                frozen, slots, kw_only = flags
                records.append(
                    CoreDataclassRecord(
                        key=f"{mod}:{node.name}",
                        file=rel,
                        line=node.lineno,
                        frozen=frozen,
                        slots=slots,
                        kw_only=kw_only,
                    )
                )
                break
    return records


@functools.cache
def _live_core_records() -> list[CoreDataclassRecord]:
    """Live-tree dataclass scan, computed once per module and only read."""
    return scan_core_dataclass_records(_REPO_ROOT)


def compute_core_frozen_slots_debt(
    records: list[CoreDataclassRecord],
) -> dict[str, CoreDebtEntry]:
    """Debt entries: non-compliant classes not in the allowlists."""
    debt: dict[str, CoreDebtEntry] = {}
    for rec in records:
        if rec.key in _BLOCKED_MIGRATION or rec.key in _GENUINELY_MUTABLE:
            continue
        if rec.frozen and rec.slots:
            continue
        violations: list[str] = []
        if not rec.frozen:
            violations.append("missing_frozen")
        if not rec.slots:
            violations.append("missing_slots")
        debt[rec.key] = {
            "file": rec.file,
            "line": rec.line,
            "violations": violations,
        }
    return debt


def _core_debt_totals(debt: dict[str, CoreDebtEntry]) -> dict[str, int]:
    return {
        "debt_classes": len(debt),
        "missing_frozen": sum(
            1 for entry in debt.values() if "missing_frozen" in entry["violations"]
        ),
        "missing_slots": sum(
            1 for entry in debt.values() if "missing_slots" in entry["violations"]
        ),
    }


def _load_core_debt_baseline() -> dict[str, object]:
    path = _REPO_ROOT / _CORE_DEBT_BASELINE_PATH
    assert path.exists(), (
        f"Missing core frozen/slots debt baseline at {path}. Generate with "
        "`uv run python tests/test_frozen_slots_discipline.py "
        "--update-core-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


def _read_carrier_decoration(carrier: Carrier) -> tuple[bool, bool]:
    """Read the ``(frozen, slots)`` flags from ``carrier``'s @dataclass."""
    path = _REPO_ROOT / carrier.file
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef) or node.name != carrier.cls:
            continue
        result = _extract_dataclass_decoration(node)
        if result is not None:
            return result
    raise AssertionError(
        f"carrier {carrier.module}:{carrier.cls} not found in {carrier.file}; "
        "did the class move or rename? Update _IN_SCOPE_CARRIERS."
    )


# --- Tests ------------------------------------------------------------------


def test_in_scope_carriers_are_frozen_and_slot() -> None:
    """Every in-scope §1.9 carrier is ``@dataclass(frozen=True, slots=True)``.

    Allowlist exceptions:
      - ``_BLOCKED_MIGRATION``: typed carrier frozen-pending-consumer-migration.
      - ``_GENUINELY_MUTABLE``: mutable runtime-state by design.

    A NEW violation here is a regression: either freeze+slot the class or
    register it (with a consumer-site witness) in ``_BLOCKED_MIGRATION``.
    """
    bad: list[str] = []
    for carrier in _IN_SCOPE_CARRIERS:
        frozen, slots = _read_carrier_decoration(carrier)
        if frozen and slots:
            continue
        key = f"{carrier.module}:{carrier.cls}"
        if key in _BLOCKED_MIGRATION:
            continue
        if key in _GENUINELY_MUTABLE:
            continue
        bad.append(
            f"{carrier.file}: {carrier.cls} "
            f"@dataclass(frozen={frozen}, slots={slots}) must be "
            f"frozen=True AND slots=True per AGENTS.md §1.9."
        )
    assert not bad, (
        "§1.9 frozen/slots discipline violations:\n  "
        + "\n  ".join(bad)
        + "\n\nFix: add `frozen=True, slots=True` to the @dataclass decorator,"
        + " or register the carrier in _BLOCKED_MIGRATION "
        + "(with a file:line consumer-site witness) / _GENUINELY_MUTABLE."
    )


# Match "<path>.py:<line>" or "<path>.py:<line>-<line>" possibly with a
# trailing comma-separated list of further "<line>" tokens. Used to
# police that BLOCKED_MIGRATION justifications name the consumer sites
# that block freezing the carrier.
_WITNESS_PATTERN = re.compile(r"\b\S+\.py:\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*")


def test_genuinely_mutable_allowlist_names_witness_sites() -> None:
    """Each ``_GENUINELY_MUTABLE`` entry must name at least one
    ``<path>:<line>`` witness site."""
    for key, justification in _GENUINELY_MUTABLE.items():
        assert _WITNESS_PATTERN.search(justification), (
            f"_GENUINELY_MUTABLE entry {key!r} must name at least one "
            f"'<path>:<line>' witness site in its justification "
            f"(got: {justification!r})."
        )


def test_blocked_migration_allowlist_names_consumer_sites() -> None:
    """Each ``_BLOCKED_MIGRATION`` entry must name at least one
    ``<path>:<line>`` consumer site, so removing the entry is bounded by
    an audit task — not forgetfulness."""
    for key, justification in _BLOCKED_MIGRATION.items():
        assert _WITNESS_PATTERN.search(justification), (
            f"_BLOCKED_MIGRATION entry {key!r} must name at least one "
            f"'<path>:<line>' consumer site in its justification "
            f"(got: {justification!r})."
        )
        # Confirm the carrier is currently in-scope (otherwise the
        # allowlist entry is stale and should be deleted).
        assert any(
            f"{c.module}:{c.cls}" == key for c in _IN_SCOPE_CARRIERS
        ), (
            f"_BLOCKED_MIGRATION entry {key!r} does not match any "
            "in-scope carrier — delete this stale entry."
        )


# --- Core-wide frozen/slots curtain (monotone debt baseline) ---------------


class TestCoreDataclassFrozenSlotsCurtain:
    def test_no_new_core_frozen_slots_debt(self) -> None:
        baseline = _load_core_debt_baseline()
        allowed_raw = cast(dict[str, Any], baseline["debt_by_class"])
        assert isinstance(allowed_raw, dict)
        allowed = {str(k): v for k, v in allowed_raw.items()}
        current = compute_core_frozen_slots_debt(_live_core_records())
        new_keys = sorted(set(current) - set(allowed))
        if new_keys:
            lines = [
                f"  {key}: {current[key]['file']}:{current[key]['line']} "
                f"{current[key]['violations']}"
                for key in new_keys
            ]
            pytest.fail(
                "\n[CORE FROZEN/SLOTS] NEW non-compliant @dataclass(es) in "
                f"src/lawvm/core ({len(new_keys)}):\n"
                + "\n".join(lines)
                + "\n\nFix: add frozen=True, slots=True, allowlist in "
                "_GENUINELY_MUTABLE/_BLOCKED_MIGRATION (with witness), or "
                "consciously bump the baseline via --update-core-baseline."
            )

    def test_core_debt_ratchet_only_tightens(self) -> None:
        baseline = _load_core_debt_baseline()
        allowed_raw = cast(dict[str, Any], baseline["debt_by_class"])
        assert isinstance(allowed_raw, dict)
        allowed = {str(k): v for k, v in allowed_raw.items()}
        current = compute_core_frozen_slots_debt(_live_core_records())
        removed = sorted(set(allowed) - set(current))
        if removed:
            lines = [f"  {key} (was in baseline)" for key in removed]
            pytest.fail(
                "\n[CORE FROZEN/SLOTS] Debt DROPPED — lower the baseline:\n"
                + "\n".join(lines)
                + "\n\n  uv run python tests/test_frozen_slots_discipline.py "
                "--update-core-baseline"
            )

    def test_core_debt_totals_consistent(self) -> None:
        baseline = _load_core_debt_baseline()
        allowed_raw = cast(dict[str, Any], baseline["debt_by_class"])
        assert isinstance(allowed_raw, dict)
        totals_raw = cast(dict[str, Any], baseline["totals"])
        assert isinstance(totals_raw, dict)
        expected = _core_debt_totals(
            cast(Any, {str(k): v for k, v in allowed_raw.items()})
        )
        for key, value in expected.items():
            assert totals_raw.get(key) == value, (
                f"baseline totals[{key!r}]={totals_raw.get(key)!r} != "
                f"computed {value} from debt_by_class"
            )


def _update_core_debt_baseline() -> None:
    debt = compute_core_frozen_slots_debt(scan_core_dataclass_records(_REPO_ROOT))
    payload = {
        "_doc": (
            "Monotone declining baseline for @dataclass frozen/slots debt in "
            "src/lawvm/core. Classes must be frozen=True and slots=True unless "
            "allowlisted. debt_by_class may only shrink. Regenerate: uv run "
            "python tests/test_frozen_slots_discipline.py --update-core-baseline"
        ),
        "debt_by_class": dict(sorted(debt.items())),
        "totals": _core_debt_totals(debt),
    }
    out = _REPO_ROOT / _CORE_DEBT_BASELINE_PATH
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    totals = payload["totals"]
    print(
        f"wrote {out} "
        f"(debt_classes={totals['debt_classes']} "
        f"missing_frozen={totals['missing_frozen']} "
        f"missing_slots={totals['missing_slots']})"
    )


# --- Positive freeze tests (instance-level curtains) ---------------------


def test_provision_version_setattr_is_blocked() -> None:
    """``ProvisionVersion`` is ``frozen=True`` so setattr must raise.

    Pins the §1.9 invariant that the legal-state-plane carrier cannot be
    silently mutated past construction. The matching ``_BLOCKED_MIGRATION``
    allowlist entry was removed when iter2 W5 H5 migrated every in-place
    mutation consumer to ``dataclasses.replace``.
    """
    version = ProvisionVersion(effective="2025-01-01", enacted="2025-01-01")
    with pytest.raises(dataclasses.FrozenInstanceError):
        version.expires = "2025-02-01"  # ty: ignore[invalid-assignment]
    with pytest.raises(dataclasses.FrozenInstanceError):
        version.variant_kind = "temporary"  # ty: ignore[invalid-assignment]


def test_provision_timeline_setattr_is_blocked() -> None:
    """``ProvisionTimeline`` is ``frozen=True`` so setattr must raise.

    Pins the §1.9 invariant that the legal-state-plane carrier cannot be
    silently mutated past construction. The matching ``_BLOCKED_MIGRATION``
    allowlist entry was removed when iter2 W5 H5 migrated every in-place
    mutation consumer to ``dataclasses.replace``.
    """
    address = LegalAddress(path=(("section", "1"),))
    version = ProvisionVersion(effective="2025-01-01", enacted="2025-01-01")
    timeline = ProvisionTimeline(address=address, versions=(version,))
    with pytest.raises(dataclasses.FrozenInstanceError):
        timeline.versions = (version, version)  # ty: ignore[invalid-assignment]


def test_provision_timeline_versions_is_tuple_at_runtime() -> None:
    """``ProvisionTimeline.versions`` is an immutable tuple at runtime.

    Construction accepts a list literal (ergonomic for callers) but coerces
    to a tuple in ``__post_init__`` — per the §1.9 immutable-carrier rule,
    callers MUST go through ``dataclasses.replace`` to append/sort.
    """
    address = LegalAddress(path=(("section", "1"),))
    version = ProvisionVersion(effective="2025-01-01", enacted="2025-01-01")
    timeline = ProvisionTimeline(address=address, versions=[version])
    assert isinstance(timeline.versions, tuple)
    # Empty-case default is also a tuple, not a list.
    empty_timeline = ProvisionTimeline(address=address)
    assert isinstance(empty_timeline.versions, tuple)
    assert empty_timeline.versions == ()
    # And the field has no in-place ``.append``/``.sort`` / ``.pop`` surface.
    assert not hasattr(timeline.versions, "append")
    assert not hasattr(timeline.versions, "sort")


def test_provision_timeline_construction_accepts_iterable_and_freezes() -> None:
    """Construction accepts any iterable but stores an immutable tuple."""
    address = LegalAddress(path=(("section", "1"),))
    v1 = ProvisionVersion(effective="2025-01-01", enacted="2025-01-01")
    v2 = ProvisionVersion(effective="2025-02-01", enacted="2025-02-01")
    timeline = ProvisionTimeline(address=address, versions=[v1, v2])
    assert timeline.versions == (v1, v2)
    assert timeline.versions[0] is v1
    # The stored tuple is independent of the input list mutation.
    # ``IRNode`` is imported to ensure the placeholder construction path
    # is exercised; same shape as the real ProvisionTimeline consumers.
    assert IRNodeKind.SECTION is not None
    assert IRNode  # noqa: B015 — import-survival smoke check


if __name__ == "__main__":
    if "--update-core-baseline" in sys.argv:
        _update_core_debt_baseline()
    else:
        debt = compute_core_frozen_slots_debt(scan_core_dataclass_records(_REPO_ROOT))
        print(json.dumps(_core_debt_totals(debt), indent=2))
