#!/usr/bin/env python3
"""Generated semantic effect-audit dashboard (LawVM Python enforcement §9 join).

Aggregates specialized gate reports — day-one profile/ambient/exc/capability
plus post-Packet1 curtains — categorical-predicate gates (decorator caches,
manual caches) and baseline curtains (CM suppress, class-pattern, third-party
protocols, typeguard, runtime annotation) — into one JSON dashboard and gate
exit code.
Imports existing inventory helpers; does not replace the specialized gate
owners.

Non-authority: this harness is evidence only. It is not a sandbox, does not
grant replay or publication authority, and does not prove semantic purity or
effect-audit completeness. Runtime perturbation packets (cold/warm cache,
hash-seed / ``-O`` subprocess parity, detect-only audit observation) live in
sibling tests / ``scripts/semantic_effect_subprocess_runner.py`` and are not
claimed as a full audit.
"""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast

_REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA_ID = "lawvm.semantic_effect_audit_dashboard"
SCHEMA_VERSION = 2

KNOWN_FAMILIES = frozenset(
    {
        "profile_assignment",
        "ambient_effects",
        "exc_lazy_async",
        "capability_gates",
        "decorator_caches",
        "manual_semantic_caches",
        "context_manager_suppress_cleanup",
        "class_pattern_profile",
        "third_party_object_protocols",
        "typeguard_predicates",
        "runtime_annotation",
    }
)

CAPABILITY_SUB_GATES = frozenset({"dunder", "doc", "parser"})

_GATE_STATUS_CLEAR = "clear"
_GATE_STATUS_HARD_ZERO = "hard_zero_open"
_GATE_STATUS_UNBANKED = "unbanked_open"
_GATE_STATUS_UNAVAILABLE = "unavailable"

_HARD_ZERO_DASHBOARD_KINDS = frozenset({"parse_failure", "unknown_kind", "builder_failure"})


@dataclass(frozen=True, slots=True)
class DashboardResidual:
    kind: str
    family: str
    detail: str


class EffectAuditHarnessError(RuntimeError):
    """Raised when the joined effect-audit harness gate fails."""


def _ensure_repo_import_path(repo_root: Path) -> None:
    root_text = str(repo_root.resolve())
    if root_text not in sys.path:
        sys.path.insert(0, root_text)


def _baseline_exists(repo_root: Path, rel_path: str) -> bool:
    return (repo_root / rel_path).is_file()


def _int_field(row: dict[str, object], key: str) -> int:
    value = row.get(key, 0)
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return 0


def _summarize_profile_assignment(repo_root: Path) -> tuple[dict[str, object], list[str]]:
    from scripts.inventory_python_profile_assignment import (
        BASELINE_PATH,
        _BANKABLE_RESIDUAL_KINDS,
        bankable_residual_keys,
        baseline_banked_keys,
        build_profile_assignment_report,
        evaluate_against_baseline,
        hard_zero_residuals,
        load_baseline,
    )

    report = build_profile_assignment_report(repo_root)
    baseline_path = repo_root / BASELINE_PATH
    hard_residuals = hard_zero_residuals(report)
    bankable = bankable_residual_keys(report)
    bankable_total = sum(len(keys) for keys in bankable.values())
    hit_count = len(cast(list[object], report.get("residuals") or []))
    kind_counts = dict(cast(dict[str, int], report.get("residual_counts") or {}))

    banked_open = 0
    unbanked_open = 0
    violations: list[str] = []
    gate_status = _GATE_STATUS_CLEAR

    if not baseline_path.exists():
        if hard_residuals or bankable_total:
            gate_status = _GATE_STATUS_UNAVAILABLE
            violations.append(f"profile_assignment: missing baseline at {BASELINE_PATH}")
            unbanked_open = bankable_total
    else:
        baseline = load_baseline(baseline_path)
        violations = evaluate_against_baseline(report, baseline)
        banked_keys = baseline_banked_keys(baseline)
        for kind in sorted(_BANKABLE_RESIDUAL_KINDS):
            current = bankable[kind]
            banked_open += len(current & banked_keys[kind])
            unbanked_open += len(current - banked_keys[kind])

    if hard_residuals:
        gate_status = _GATE_STATUS_HARD_ZERO
    elif unbanked_open:
        gate_status = _GATE_STATUS_UNBANKED
    elif gate_status != _GATE_STATUS_UNAVAILABLE:
        gate_status = _GATE_STATUS_CLEAR

    summary: dict[str, object] = {
        "family": "profile_assignment",
        "schema_id": report.get("schema_id"),
        "baseline_path": str(BASELINE_PATH),
        "baseline_present": baseline_path.exists(),
        "hit_count": hit_count,
        "kind_counts": kind_counts,
        "hard_zero_residual_count": len(hard_residuals),
        "hard_zero_hit_count": 0,
        "banked_open_count": banked_open,
        "unbanked_open_count": unbanked_open,
        "gate_status": gate_status,
        "violations": violations,
    }
    return summary, violations


def _summarize_site_family(
    *,
    family: str,
    repo_root: Path,
    baseline_rel: str,
    build_report,
    hard_zero_residuals,
    hard_zero_hits,
    bankable_site_keys,
    evaluate_against_baseline,
    load_baseline,
    baseline_banked_keys,
    kind_counts_key: str = "kind_counts",
    sub_gate_field: str | None = None,
) -> tuple[dict[str, object], list[str]]:
    report = build_report(repo_root)
    baseline_path = repo_root / baseline_rel
    hard_residuals = hard_zero_residuals(report)
    hard_hits = hard_zero_hits(report) if hard_zero_hits is not None else []
    current_sites = bankable_site_keys(report)
    hit_count = int(cast(int, report.get("hit_count", 0)))

    if kind_counts_key == "gate_kind_counts":
        kind_counts = dict(cast(dict[str, object], report.get("gate_kind_counts") or {}))
    else:
        kind_counts = dict(cast(dict[str, int], report.get(kind_counts_key) or {}))

    banked_open = 0
    unbanked_open = 0
    violations: list[str] = []
    gate_status = _GATE_STATUS_CLEAR

    if not baseline_path.exists():
        if hard_residuals or hard_hits or current_sites:
            gate_status = _GATE_STATUS_UNAVAILABLE
            violations.append(f"{family}: missing baseline at {baseline_rel}")
            unbanked_open = len(current_sites)
    else:
        baseline = load_baseline(baseline_path)
        violations = evaluate_against_baseline(report, baseline)
        banked = baseline_banked_keys(baseline)
        banked_open = len(current_sites & banked)
        unbanked_open = len(current_sites - banked)

    if hard_residuals or hard_hits:
        gate_status = _GATE_STATUS_HARD_ZERO
    elif unbanked_open:
        gate_status = _GATE_STATUS_UNBANKED
    elif gate_status != _GATE_STATUS_UNAVAILABLE:
        gate_status = _GATE_STATUS_CLEAR

    summary: dict[str, object] = {
        "family": family,
        "schema_id": report.get("schema_id"),
        "baseline_path": baseline_rel,
        "baseline_present": baseline_path.exists(),
        "hit_count": hit_count,
        "kind_counts": kind_counts,
        "hard_zero_residual_count": len(hard_residuals),
        "hard_zero_hit_count": len(hard_hits),
        "banked_open_count": banked_open,
        "unbanked_open_count": unbanked_open,
        "gate_status": gate_status,
        "violations": violations,
    }

    if sub_gate_field == "gate" and family == "capability_gates":
        sub_summaries: dict[str, object] = {}
        hits = cast(list[dict[str, object]], report.get("hits") or [])
        residuals = cast(list[dict[str, object]], report.get("residuals") or [])
        gate_kind_counts = cast(dict[str, dict[str, int]], report.get("gate_kind_counts") or {})
        from scripts.inventory_python_capability_gates import GATE_SPECS

        for sub_gate in sorted(CAPABILITY_SUB_GATES):
            sub_hits = [row for row in hits if str(row.get("gate", "")) == sub_gate]
            hard_kinds = GATE_SPECS[sub_gate]["hard_zero_kinds"]
            sub_hard_hits = [
                row for row in sub_hits if str(row.get("kind", "")) in hard_kinds
            ]
            sub_residuals = [
                row for row in residuals if str(row.get("gate", "")) == sub_gate
            ]
            sub_hard_residuals = [
                row
                for row in sub_residuals
                if str(row.get("kind", "")) in {"parse_failure", "unknown_kind"}
            ]
            sub_kind_counts = gate_kind_counts.get(sub_gate, {})
            sub_status = _GATE_STATUS_CLEAR
            if sub_hard_residuals or sub_hard_hits:
                sub_status = _GATE_STATUS_HARD_ZERO
            sub_summaries[sub_gate] = {
                "hit_count": len(sub_hits),
                "kind_counts": sub_kind_counts,
                "hard_zero_residual_count": len(sub_hard_residuals),
                "hard_zero_hit_count": len(sub_hard_hits),
                "gate_status": sub_status,
            }
        summary["sub_families"] = sub_summaries

    return summary, violations


def _kind_counts_from_rows(rows: list[Any]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for row in rows:
        kind = getattr(row, "kind", None)
        if kind is None and isinstance(row, dict):
            kind = row.get("kind")
        if kind is None:
            continue
        counts[str(kind)] += 1
    return dict(sorted(counts.items()))


def _summarize_scan_curtain_family(
    *,
    family: str,
    repo_root: Path,
    baseline_rel: str,
    schema_id: str,
    scan: Callable[[], tuple[list[Any], list[Any]]],
    bankable_site_keys: Callable[[list[Any]], list[str] | set[str]],
    hard_zero_residuals: Callable[[list[Any]], list[Any]],
    hard_zero_hits: Callable[[list[Any]], list[Any]] | None,
    evaluate_against_baseline: Callable[..., None],
    load_baseline: Callable[[Path], dict[str, object]],
) -> tuple[dict[str, object], list[str]]:
    """Join a Packet1-style scan_tree + raise-on-fail curtain into the dashboard."""
    hits, residuals = scan()
    baseline_path = repo_root / baseline_rel
    hard_residuals = hard_zero_residuals(residuals)
    hard_hits = hard_zero_hits(hits) if hard_zero_hits is not None else []
    current_sites = set(bankable_site_keys(hits))
    kind_counts = _kind_counts_from_rows(hits)
    hit_count = len(hits)

    banked_open = 0
    unbanked_open = 0
    violations: list[str] = []
    gate_status = _GATE_STATUS_CLEAR

    if not baseline_path.exists():
        if hard_residuals or hard_hits or current_sites:
            gate_status = _GATE_STATUS_UNAVAILABLE
            violations.append(f"{family}: missing baseline at {baseline_rel}")
            unbanked_open = len(current_sites)
    else:
        baseline = load_baseline(baseline_path)
        banked_raw = baseline.get("banked_sites", [])
        banked: set[str] = set()
        if isinstance(banked_raw, list):
            banked = {str(item) for item in banked_raw}
        banked_open = len(current_sites & banked)
        unbanked_open = len(current_sites - banked)
        try:
            evaluate_against_baseline(hits, residuals, baseline)
        except Exception as exc:  # noqa: BLE001 — surface owner curtain as HARD
            first = str(exc).strip().splitlines()[0][:360] if str(exc).strip() else type(exc).__name__
            if first.startswith("HARD") or first.startswith("NEW"):
                violations.append(first)
            else:
                violations.append(f"HARD {family}: {first}")

    if hard_residuals or hard_hits:
        gate_status = _GATE_STATUS_HARD_ZERO
    elif unbanked_open:
        gate_status = _GATE_STATUS_UNBANKED
    elif violations and gate_status != _GATE_STATUS_UNAVAILABLE:
        # Owner curtain failed for a non-bank-shape reason (e.g. typed=True).
        gate_status = _GATE_STATUS_HARD_ZERO
    elif gate_status != _GATE_STATUS_UNAVAILABLE:
        gate_status = _GATE_STATUS_CLEAR

    summary: dict[str, object] = {
        "family": family,
        "schema_id": schema_id,
        "baseline_path": baseline_rel,
        "baseline_present": baseline_path.exists(),
        "hit_count": hit_count,
        "kind_counts": kind_counts,
        "hard_zero_residual_count": len(hard_residuals),
        "hard_zero_hit_count": len(hard_hits),
        "banked_open_count": banked_open,
        "unbanked_open_count": unbanked_open,
        "gate_status": gate_status,
        "violations": violations,
    }
    return summary, violations


def _summarize_categorical_family(
    *,
    family: str,
    schema_id: str,
    scan: Callable[[], tuple[list[Any], list[Any]]],
    hard_zero_residuals: Callable[[list[Any]], list[Any]],
    violating_hits: Callable[[list[Any]], list[Any]],
    gate_failures: Callable[[list[Any], list[Any]], list[str]],
) -> tuple[dict[str, object], list[str]]:
    """Join a categorical-predicate curtain: every non-conforming hit is hard zero."""
    hits, residuals = scan()
    violations = [f"HARD {family}: {failure}" for failure in gate_failures(hits, residuals)]
    summary: dict[str, object] = {
        "family": family,
        "schema_id": schema_id,
        "hit_count": len(hits),
        "kind_counts": _kind_counts_from_rows(hits),
        "hard_zero_residual_count": len(hard_zero_residuals(residuals)),
        "hard_zero_hit_count": len(violating_hits(hits)),
        "banked_open_count": 0,
        "unbanked_open_count": 0,
        "gate_status": _GATE_STATUS_HARD_ZERO if violations else _GATE_STATUS_CLEAR,
        "violations": violations,
    }
    return summary, violations


def build_effect_audit_dashboard(repo_root: Path | None = None) -> dict[str, object]:
    """Join specialized semantic effect gate reports into one dashboard."""
    root = (repo_root or _REPO_ROOT).resolve()
    _ensure_repo_import_path(root)

    families: dict[str, object] = {}
    dashboard_residuals: list[DashboardResidual] = []
    all_violations: list[str] = []

    def record_builder_failure(family: str, exc: BaseException) -> None:
        dashboard_residuals.append(
            DashboardResidual(
                kind="builder_failure",
                family=family,
                detail=f"{type(exc).__name__}: {str(exc)[:240]}",
            )
        )
        families[family] = {
            "family": family,
            "gate_status": _GATE_STATUS_UNAVAILABLE,
            "hit_count": 0,
            "kind_counts": {},
            "hard_zero_residual_count": 0,
            "hard_zero_hit_count": 0,
            "banked_open_count": 0,
            "unbanked_open_count": 0,
            "baseline_present": False,
            "violations": [f"builder_failure: {exc}"],
        }

    def join_family(family: str, builder: Callable[[], tuple[dict[str, object], list[str]]]) -> None:
        try:
            summary, violations = builder()
            families[family] = summary
            all_violations.extend(violations)
        except Exception as exc:  # noqa: BLE001 — aggregation must fail loud
            record_builder_failure(family, exc)

    join_family("profile_assignment", lambda: _summarize_profile_assignment(root))

    def _ambient() -> tuple[dict[str, object], list[str]]:
        from scripts.inventory_semantic_ambient_effects import (
            BASELINE_PATH as AMBIENT_BASELINE,
            bankable_site_keys as ambient_bankable,
            baseline_banked_keys as ambient_baseline_keys,
            build_ambient_effects_report,
            evaluate_against_baseline as ambient_evaluate,
            hard_zero_residuals as ambient_hard_residuals,
            load_baseline as ambient_load_baseline,
        )

        return _summarize_site_family(
            family="ambient_effects",
            repo_root=root,
            baseline_rel=str(AMBIENT_BASELINE),
            build_report=build_ambient_effects_report,
            hard_zero_residuals=ambient_hard_residuals,
            hard_zero_hits=lambda _report: [],
            bankable_site_keys=ambient_bankable,
            evaluate_against_baseline=ambient_evaluate,
            load_baseline=ambient_load_baseline,
            baseline_banked_keys=ambient_baseline_keys,
        )

    join_family("ambient_effects", _ambient)

    def _exc() -> tuple[dict[str, object], list[str]]:
        from scripts.inventory_semantic_exc_lazy_async import (
            BASELINE_PATH as EXC_BASELINE,
            bankable_site_keys as exc_bankable,
            baseline_banked_keys as exc_baseline_keys,
            build_exc_lazy_async_report,
            evaluate_against_baseline as exc_evaluate,
            hard_zero_hits as exc_hard_hits,
            hard_zero_residuals as exc_hard_residuals,
            load_baseline as exc_load_baseline,
        )

        return _summarize_site_family(
            family="exc_lazy_async",
            repo_root=root,
            baseline_rel=str(EXC_BASELINE),
            build_report=build_exc_lazy_async_report,
            hard_zero_residuals=exc_hard_residuals,
            hard_zero_hits=exc_hard_hits,
            bankable_site_keys=exc_bankable,
            evaluate_against_baseline=exc_evaluate,
            load_baseline=exc_load_baseline,
            baseline_banked_keys=exc_baseline_keys,
        )

    join_family("exc_lazy_async", _exc)

    def _capability() -> tuple[dict[str, object], list[str]]:
        from scripts.inventory_python_capability_gates import (
            BASELINE_PATH as CAP_BASELINE,
            bankable_site_keys as cap_bankable,
            baseline_banked_keys as cap_baseline_keys,
            build_capability_gates_report,
            evaluate_against_baseline as cap_evaluate,
            hard_zero_hits as cap_hard_hits,
            hard_zero_residuals as cap_hard_residuals,
            load_baseline as cap_load_baseline,
        )

        return _summarize_site_family(
            family="capability_gates",
            repo_root=root,
            baseline_rel=str(CAP_BASELINE),
            build_report=build_capability_gates_report,
            hard_zero_residuals=cap_hard_residuals,
            hard_zero_hits=cap_hard_hits,
            bankable_site_keys=cap_bankable,
            evaluate_against_baseline=cap_evaluate,
            load_baseline=cap_load_baseline,
            baseline_banked_keys=cap_baseline_keys,
            kind_counts_key="gate_kind_counts",
            sub_gate_field="gate",
        )

    join_family("capability_gates", _capability)

    def _decorator_caches() -> tuple[dict[str, object], list[str]]:
        from scripts.inventory_semantic_decorator_caches import (
            SCHEMA_ID as DEC_SCHEMA,
            gate_failures,
            hard_zero_residuals,
            scan_tree,
            violating_hits,
        )

        return _summarize_categorical_family(
            family="decorator_caches",
            schema_id=DEC_SCHEMA,
            scan=lambda: scan_tree(root),
            hard_zero_residuals=hard_zero_residuals,
            violating_hits=violating_hits,
            gate_failures=gate_failures,
        )

    join_family("decorator_caches", _decorator_caches)

    def _manual_caches() -> tuple[dict[str, object], list[str]]:
        from scripts.inventory_manual_semantic_caches import (
            SCHEMA_ID as MANUAL_SCHEMA,
            gate_failures,
            hard_zero_residuals,
            scan_tree,
            violating_hits,
        )

        return _summarize_categorical_family(
            family="manual_semantic_caches",
            schema_id=MANUAL_SCHEMA,
            scan=lambda: scan_tree(root),
            hard_zero_residuals=hard_zero_residuals,
            violating_hits=violating_hits,
            gate_failures=gate_failures,
        )

    join_family("manual_semantic_caches", _manual_caches)

    def _cm_suppress() -> tuple[dict[str, object], list[str]]:
        from scripts.inventory_context_manager_suppress_cleanup import (
            BASELINE_PATH,
            SCHEMA_ID as CM_SCHEMA,
            bankable_site_keys,
            evaluate_against_baseline,
            hard_zero_hits,
            hard_zero_residuals,
            load_baseline,
            scan_tree,
        )

        return _summarize_scan_curtain_family(
            family="context_manager_suppress_cleanup",
            repo_root=root,
            baseline_rel=str(BASELINE_PATH),
            schema_id=CM_SCHEMA,
            scan=lambda: scan_tree(root),
            bankable_site_keys=bankable_site_keys,
            hard_zero_residuals=hard_zero_residuals,
            hard_zero_hits=hard_zero_hits,
            evaluate_against_baseline=evaluate_against_baseline,
            load_baseline=load_baseline,
        )

    join_family("context_manager_suppress_cleanup", _cm_suppress)

    def _class_pattern() -> tuple[dict[str, object], list[str]]:
        from scripts.inventory_class_pattern_profile import (
            BASELINE_PATH,
            SCHEMA_ID as CP_SCHEMA,
            bankable_site_keys,
            evaluate_against_baseline,
            hard_zero_hits,
            hard_zero_residuals,
            load_baseline,
            scan_tree,
        )

        return _summarize_scan_curtain_family(
            family="class_pattern_profile",
            repo_root=root,
            baseline_rel=str(BASELINE_PATH),
            schema_id=CP_SCHEMA,
            scan=lambda: scan_tree(root),
            bankable_site_keys=bankable_site_keys,
            hard_zero_residuals=hard_zero_residuals,
            hard_zero_hits=hard_zero_hits,
            evaluate_against_baseline=evaluate_against_baseline,
            load_baseline=load_baseline,
        )

    join_family("class_pattern_profile", _class_pattern)

    def _third_party() -> tuple[dict[str, object], list[str]]:
        from scripts.inventory_third_party_object_protocols import (
            BASELINE_PATH,
            SCHEMA_ID as TP_SCHEMA,
            bankable_site_keys,
            evaluate_against_baseline,
            hard_zero_hits,
            hard_zero_residuals,
            load_baseline,
            scan_tree,
        )

        return _summarize_scan_curtain_family(
            family="third_party_object_protocols",
            repo_root=root,
            baseline_rel=str(BASELINE_PATH),
            schema_id=TP_SCHEMA,
            scan=lambda: scan_tree(root),
            bankable_site_keys=bankable_site_keys,
            hard_zero_residuals=hard_zero_residuals,
            hard_zero_hits=hard_zero_hits,
            evaluate_against_baseline=evaluate_against_baseline,
            load_baseline=load_baseline,
        )

    join_family("third_party_object_protocols", _third_party)

    def _typeguard() -> tuple[dict[str, object], list[str]]:
        from scripts.inventory_typeguard_predicates import (
            BASELINE_PATH,
            SCHEMA_ID as TG_SCHEMA,
            bankable_site_keys,
            evaluate_against_baseline,
            hard_zero_residuals,
            load_baseline,
            scan_tree,
        )

        roots = (
            root / "src" / "lawvm" / "core",
            root / "src" / "lawvm" / "substrate",
        )
        return _summarize_scan_curtain_family(
            family="typeguard_predicates",
            repo_root=root,
            baseline_rel=str(BASELINE_PATH),
            schema_id=TG_SCHEMA,
            scan=lambda: scan_tree(roots, repo_root=root),
            bankable_site_keys=bankable_site_keys,
            hard_zero_residuals=hard_zero_residuals,
            hard_zero_hits=None,
            evaluate_against_baseline=evaluate_against_baseline,
            load_baseline=load_baseline,
        )

    join_family("typeguard_predicates", _typeguard)

    def _runtime_annotation() -> tuple[dict[str, object], list[str]]:
        from scripts.inventory_runtime_annotation_consumers import (
            BASELINE_PATH,
            SCHEMA_ID as RA_SCHEMA,
            bankable_site_keys,
            evaluate_against_baseline,
            hard_zero_hits,
            hard_zero_residuals,
            load_baseline,
            scan_tree,
        )

        return _summarize_scan_curtain_family(
            family="runtime_annotation",
            repo_root=root,
            baseline_rel=str(BASELINE_PATH),
            schema_id=RA_SCHEMA,
            scan=lambda: scan_tree(root),
            bankable_site_keys=bankable_site_keys,
            hard_zero_residuals=hard_zero_residuals,
            hard_zero_hits=hard_zero_hits,
            evaluate_against_baseline=evaluate_against_baseline,
            load_baseline=load_baseline,
        )

    join_family("runtime_annotation", _runtime_annotation)

    unknown_families = set(families) - KNOWN_FAMILIES
    for family in sorted(unknown_families):
        dashboard_residuals.append(
            DashboardResidual(
                kind="unknown_kind",
                family=family,
                detail=f"unexpected dashboard family key: {family}",
            )
        )

    gate_status_counts = Counter(
        str(cast(dict[str, object], row).get("gate_status", ""))
        for row in families.values()
        if isinstance(row, dict)
    )
    hard_zero_total = sum(
        _int_field(cast(dict[str, object], row), "hard_zero_residual_count")
        + _int_field(cast(dict[str, object], row), "hard_zero_hit_count")
        for row in families.values()
        if isinstance(row, dict)
    )
    unbanked_total = sum(
        _int_field(cast(dict[str, object], row), "unbanked_open_count")
        for row in families.values()
        if isinstance(row, dict)
    )
    banked_total = sum(
        _int_field(cast(dict[str, object], row), "banked_open_count")
        for row in families.values()
        if isinstance(row, dict)
    )

    overall_status = _GATE_STATUS_CLEAR
    if dashboard_residuals or hard_zero_total:
        overall_status = _GATE_STATUS_HARD_ZERO
    elif unbanked_total or _GATE_STATUS_UNAVAILABLE in gate_status_counts:
        if _GATE_STATUS_UNAVAILABLE in gate_status_counts and not unbanked_total:
            overall_status = _GATE_STATUS_UNAVAILABLE
        else:
            overall_status = _GATE_STATUS_UNBANKED

    return {
        "schema_id": SCHEMA_ID,
        "schema_version": SCHEMA_VERSION,
        "families": families,
        "joined_summary": {
            "family_count": len(families),
            "gate_status_counts": dict(sorted(gate_status_counts.items())),
            "overall_gate_status": overall_status,
            "hard_zero_open_total": hard_zero_total,
            "unbanked_open_total": unbanked_total,
            "banked_open_total": banked_total,
            "violation_count": len(all_violations),
        },
        "residuals": [
            asdict(item)
            for item in sorted(
                dashboard_residuals,
                key=lambda item: (item.kind, item.family, item.detail),
            )
        ],
        "violations": all_violations,
    }


def harness_gate_failures(dashboard: dict[str, object]) -> list[str]:
    """Return human-readable failures for the joined harness gate."""
    failures: list[str] = []
    residuals = dashboard.get("residuals")
    if isinstance(residuals, list):
        for row in residuals:
            if not isinstance(row, dict):
                continue
            row_dict = cast(dict[str, object], row)
            kind = str(row_dict.get("kind", ""))
            if kind in _HARD_ZERO_DASHBOARD_KINDS:
                failures.append(
                    f"DASHBOARD {kind}: {row_dict.get('family')} {row_dict.get('detail')}"
                )

    families = dashboard.get("families")
    if isinstance(families, dict):
        for family_name, summary in sorted(families.items()):
            if family_name not in KNOWN_FAMILIES:
                failures.append(f"UNKNOWN dashboard family: {family_name}")
            if not isinstance(summary, dict):
                continue
            summary_dict = cast(dict[str, object], summary)
            status = str(summary_dict.get("gate_status", ""))
            if status == _GATE_STATUS_HARD_ZERO:
                failures.append(
                    f"{family_name}: hard_zero_open "
                    f"(residuals={summary_dict.get('hard_zero_residual_count')} "
                    f"hits={summary_dict.get('hard_zero_hit_count')})"
                )
            elif status == _GATE_STATUS_UNBANKED:
                failures.append(
                    f"{family_name}: unbanked_open "
                    f"(count={summary_dict.get('unbanked_open_count')})"
                )
            elif status == _GATE_STATUS_UNAVAILABLE:
                failures.append(f"{family_name}: unavailable (baseline/builder)")
            violation_rows = summary_dict.get("violations")
            if isinstance(violation_rows, list):
                for violation in cast(list[object], violation_rows):
                    text = str(violation)
                    if text.startswith("HARD") or text.startswith("NEW"):
                        failures.append(f"{family_name}: {text}")

    # De-duplicate while preserving order.
    seen: set[str] = set()
    ordered: list[str] = []
    for item in failures:
        if item in seen:
            continue
        seen.add(item)
        ordered.append(item)
    return ordered


def assert_effect_audit_harness(repo_root: Path | None = None) -> dict[str, object]:
    """Build the dashboard and raise on joined gate failures."""
    root = (repo_root or _REPO_ROOT).resolve()
    dashboard = build_effect_audit_dashboard(root)
    failures = harness_gate_failures(dashboard)
    if failures:
        sample = "\n".join(f"  {item}" for item in failures[:40])
        extra = ""
        if len(failures) > 40:
            extra = f"\n  ... and {len(failures) - 40} more"
        raise EffectAuditHarnessError(
            "Semantic effect-audit harness failed:\n" + sample + extra
        )
    return dashboard


def gate_exit_code(dashboard: dict[str, object]) -> int:
    """Return 0 when clear against baselines; 1 on hard-zero/unbanked/parse failures."""
    return 0 if not harness_gate_failures(dashboard) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=_REPO_ROOT)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--gate", action="store_true")
    parser.add_argument("--json", action="store_true", dest="json_output")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    dashboard = build_effect_audit_dashboard(root)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(dashboard, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    if args.gate:
        code = gate_exit_code(dashboard)
        if code != 0:
            for line in harness_gate_failures(dashboard)[:40]:
                print(line, file=sys.stderr)
            return code
        joined = cast(dict[str, object], dashboard.get("joined_summary") or {})
        if args.json_output:
            print(
                json.dumps(
                    {
                        "status": "clear",
                        "overall_gate_status": joined.get("overall_gate_status"),
                        "gate_status_counts": joined.get("gate_status_counts"),
                    },
                    sort_keys=True,
                )
            )
        else:
            print(
                "semantic effect-audit harness clear: "
                f"families={joined.get('family_count')} "
                f"banked_open={joined.get('banked_open_total')} "
                f"status={joined.get('overall_gate_status')}"
            )
        return 0

    if args.json_output or args.out is None:
        summary = {
            "schema_id": dashboard["schema_id"],
            "schema_version": dashboard["schema_version"],
            "joined_summary": dashboard["joined_summary"],
            "family_gate_status": {
                name: cast(dict[str, object], summary).get("gate_status")
                for name, summary in cast(dict[str, object], dashboard["families"]).items()
                if isinstance(summary, dict)
            },
        }
        print(json.dumps(summary, indent=2, sort_keys=True))
    return gate_exit_code(dashboard)


if __name__ == "__main__":
    raise SystemExit(main())
