"""§2.9 production-lane guard-liveness for the UK timeline-invariants probe (Tier B PR5).

Wired at commit `74d7c552`; pit_date-unavailable skip added at `d36a47f2`;
pit_date CLI threading fixed at `7deef9da`. Migrated to the shared
``lawvm.uk_legislation.probe_base`` harness per §2.6.

The TimelineInvariantViolation→CompileAdjudication conversion now uses
``detail_mapping_to_json_safe_dict`` + ``make_probe_observed_adjudication``
from the harness. The pit_date-unavailable and general-exception skip cases
both flow through ``make_probe_skip_adjudication`` with their custom
reason text in ``shortfall_probe_skip_reason``.
"""
from __future__ import annotations

from collections import defaultdict
from typing import List, Optional, Sequence

from lawvm.core.ir import IRStatute, LegalOperation
from lawvm.core.provenance import MigrationEvent
from lawvm.core.timeline import Timelines, compile_timelines
from lawvm.core.timeline_invariants import (
    TimelineInvariantViolation,
    check_all_timeline_invariants_typed,
)
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.probe_base import (
    ProbeSpec,
    detail_mapping_to_json_safe_dict,
    make_probe_observed_adjudication,
    make_probe_skip_adjudication,
    probe_env_enabled,
)
from lawvm.uk_legislation.witness_builders import _uk_temporal_events_from_ops
from lawvm.uk_legislation.replay_state import (
    UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID,
)

UK_TIMELINE_INVARIANTS_KIND = "uk_replay_timeline_invariants_observed"

_PROBE_SPEC = ProbeSpec(
    env_flag="LAWVM_UK_TIMELINE_INVARIANTS_PROBE",
    kind=UK_TIMELINE_INVARIANTS_KIND,
    skipped_kind="uk_replay_timeline_invariants_probe_skipped",
    family="timeline_invariants",
    audit_module_path=(
        "core.timeline_invariants.check_all_timeline_invariants_typed + "
        "core.timeline.compile_timelines"
    ),
    witness_prior_art=(
        "fi_replay_timeline_diagnostics_project_timeline_invariant_findings"
    ),
    # No single core_registry_finding_kind — the audit emits a family of
    # invariant-kind codes (temporal_overlap, temporary_overlay,
    # expiry_chain, replay_timeline, replay_timeline_robust); each
    # violation carries its own ``kind`` field exposed as ``audit_kind``.
    core_registry_finding_kind="",
)


def _timeline_ops_with_physical_snapshots(
    ops: Sequence[LegalOperation],
    replay_snapshots: Sequence[LegalOperation],
) -> list[LegalOperation]:
    """Bind timeline projection to one exact replay-owned physical snapshot.

    UK effect rows often address ``section:N`` while the enacted IR stores that
    section below a transparent ``part``/``crossheading`` carrier.  The replay
    executor already records a physical snapshot at the mutation site, with a
    stable witness rule and an op-id suffix naming its source operation.  This
    helper uses that evidence only for the timeline *projection*; it never
    changes the replay operation stream or resolves a target from raw text.

    A snapshot is admitted only when exactly one source operation matches its
    sequence/group/source identity and the snapshot id has that operation's
    exact suffix.  If no unique witness exists, the original operation remains
    in the stream so the invariant probe reports the unresolved address instead
    of silently selecting by list order.
    """
    if not ops or not replay_snapshots:
        return list(ops)

    indexed: dict[tuple[int, str, str], list[tuple[int, LegalOperation]]] = defaultdict(list)
    for index, operation in enumerate(ops):
        source_id = operation.source.statute_id if operation.source is not None else ""
        indexed[(operation.sequence, str(operation.group_id or ""), source_id)].append(
            (index, operation)
        )

    snapshots_by_index: dict[int, list[LegalOperation]] = defaultdict(list)
    for snapshot in replay_snapshots:
        if snapshot.witness_rule_id != UK_REPLAY_PHYSICAL_SNAPSHOT_BINDING_RULE_ID:
            continue
        source_id = snapshot.source.statute_id if snapshot.source is not None else ""
        key = (snapshot.sequence, str(snapshot.group_id or ""), source_id)
        candidates = [
            (index, operation)
            for index, operation in indexed.get(key, ())
            if snapshot.op_id.endswith("_" + operation.op_id)
        ]
        if len(candidates) == 1:
            snapshots_by_index[candidates[0][0]].append(snapshot)

    projected: list[LegalOperation] = []
    for index, operation in enumerate(ops):
        candidates = snapshots_by_index.get(index, ())
        if len(candidates) == 1:
            snapshot = next(iter(candidates))
            # Admit only an exact *leaf* binding: the physical path must be a
            # strict wrapper extension whose suffix is the source path.  A
            # wrapper-root snapshot (for example ``part:PART I``) is too broad
            # to stand in for a section operation and stays on the source op.
            source_path = tuple(
                (str(kind).strip().casefold(), str(label).strip().casefold())
                for kind, label in operation.target.path
            )
            physical_path = tuple(
                (str(kind).strip().casefold(), str(label).strip().casefold())
                for kind, label in snapshot.target.path
            )
            suffix = physical_path[-len(source_path):] if source_path else ()
            if (
                len(physical_path) > len(source_path)
                and suffix == source_path
            ):
                projected.append(snapshot)
                continue
        projected.append(operation)
    return projected


def probe_uk_timeline_invariants(
    base_ir: Optional[IRStatute],
    ops: Optional[Sequence[LegalOperation]],
    *,
    adjudications_out: Optional[list[CompileAdjudication]] = None,
    source_statute: str = "",
    pit_date: str = "",
    materialized_ir: Optional[IRStatute] = None,
    migration_events: Optional[Sequence[MigrationEvent]] = None,
    replay_snapshots: Optional[Sequence[LegalOperation]] = None,
) -> List[TimelineInvariantViolation]:
    """Run the timeline-invariants probe, appending a non-blocking
    ``CompileAdjudication`` per ``TimelineInvariantViolation``.

    See the module docstring for the composition details (compile_timelines
    issue_sink=None deduplication + pit_date resolution + pit_date_
    unavailable skip) — these are preserved unchanged from the pre-migration
    ``74d7c552`` / ``d36a47f2`` / ``7deef9da`` implementations.
    """
    if not probe_env_enabled(_PROBE_SPEC.env_flag):
        return []
    if base_ir is None or not ops:
        return []
    statute_id = str(source_statute or base_ir.statute_id or "")
    # Timelines are compiled from the enacted base plus accepted operations,
    # but replay consistency must be checked against the materialized PIT tree.
    # The old UK wire passed ``base_ir`` to both sides, which made every active
    # inserted provision look like ``timeline_without_ir`` even when replay had
    # landed it.  Keep the base as the backwards-compatible default for direct
    # probe callers; production folds pass the replayed IR explicitly.
    materialized = materialized_ir if materialized_ir is not None else base_ir
    if not pit_date:
        metadata = base_ir.metadata or {}
        pit_date = str(
            metadata.get("pit_date")
            or metadata.get("effective_date")
            or metadata.get("enacted_date")
            or ""
        )
    if not pit_date:
        if adjudications_out is not None:
            adjudications_out.append(
                make_probe_skip_adjudication(
                    _PROBE_SPEC,
                    statute_id=statute_id,
                    reason=(
                        "pit_date_unavailable: base_ir.metadata carries no "
                        "pit_date / effective_date / enacted_date AND the "
                        "caller did not supply an explicit pit_date argument; "
                        "check_all_timeline_invariants_typed requires a "
                        "non-empty as_of to select versions. Fix: invoke "
                        "lawvm uk-replay with --pit-date YYYY-MM-DD."
                    ),
                )
            )
        return []
    try:
        timeline_ops = _timeline_ops_with_physical_snapshots(
            ops,
            tuple(replay_snapshots or ()),
        )
        temporal_events = _uk_temporal_events_from_ops(
            timeline_ops,
            target_statute=statute_id,
        )
        timelines: Timelines = compile_timelines(
            base_ir,
            timeline_ops,
            temporal_events=temporal_events,
            migration_events=tuple(migration_events or ()),
            issue_sink=None,
            authorizations=(),
        )
        violations: List[TimelineInvariantViolation] = (
            check_all_timeline_invariants_typed(
                materialized,
                timelines,
                pit_date,
                families=None,
            )
        )
    except Exception as exc:  # noqa: BLE001 — fail-loud-as-no-op, never strict
        if adjudications_out is not None:
            adjudications_out.append(
                make_probe_skip_adjudication(
                    _PROBE_SPEC,
                    statute_id=statute_id,
                    reason=(
                        f"probe_unexpected_error: "
                        f"{exc.__class__.__name__}: {exc!r}"
                    ),
                )
            )
        return []
    if not violations:
        return []
    for violation in violations:
        violation_detail = detail_mapping_to_json_safe_dict(violation.detail)
        adjudication = make_probe_observed_adjudication(
            _PROBE_SPEC,
            statute_id=statute_id,
            message=(
                "UK replay fold exit: a timeline invariant is breached for "
                f"the materialized IRStatute at pit_date={pit_date or '<empty>'}. "
                "Per check_all_timeline_invariants_typed (FI's C3 evidence "
                "wiring). Emitted observably; strict enforcement stays multi-"
                "session pending a UK strict_profile lane."
            ),
            extra_detail={
                "reason_code": "timeline_invariant_violation_observed",
                "audit_kind": str(violation.kind),
                "section_label": str(violation.section_label),
                "address_path": str(violation.address_path),
                "audit_message": str(violation.message),
                "violation_detail": violation_detail,
                "pit_date": str(pit_date or ""),
            },
        )
        if adjudications_out is not None:
            adjudications_out.append(adjudication)
    return violations


__all__ = [
    "UK_TIMELINE_INVARIANTS_KIND",
    "probe_uk_timeline_invariants",
]
