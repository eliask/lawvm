"""Finland apply entrypoint and public compatibility shell.

Dispatch selection lives in :mod:`lawvm.finland.apply_intent_facade`; granularity
slices remain in the named ``apply_*`` modules catalogued there.

No grafter.py imports.  Depends only on:
  - Python stdlib
  - lawvm.core.ir
  - lawvm.finland.ops

XMLStatute is referenced only under TYPE_CHECKING to avoid circular imports.
grafter.py re-exports every public symbol from here for backward compatibility.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from lawvm.core.compile_result import SourcePathology
from lawvm.core.ir import IRNode
from lawvm.core.ir import LegalOperation as _LegalOperation
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.phase_result import Finding
from lawvm.core.tree_ops import Path
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.apply_intent_facade import (
    _dispatch_apply_intent_with_prepared_section_attempt,
    dispatch_apply_intent,
)
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.ops import AmendmentOp, FailedOp, ResolvedOp, StrictProfile
from lawvm.finland.apply_policy import (
    FiSectionResolverAttempt,
    FiSectionResolverAttemptRecorder,
)
from lawvm.finland.standalone_targets import StandaloneSectionTargetsInput

if TYPE_CHECKING:
    from lawvm.finland.payload_normalize import SubsectionSlotAssignmentResult
    from lawvm.finland.statute import ReplayState, StatuteContext

__all__ = [
    "ApplyMutationEvent",
    "apply_op",
]


def apply_op(
    state: ReplayState,
    op: AmendmentOp | None,
    ctx: StatuteContext,
    muutos_ir: IRNode | None,
    cross_ir: IRNode | None = None,
    amend_sub_ir: IRNode | None = None,
    slot_assignment: "SubsectionSlotAssignmentResult | None" = None,
    replay_mode: Literal["official_consolidation", "legal_pit"] = "official_consolidation",
    failed_ops_out: list[FailedOp] | None = None,
    source_pathologies_out: list[SourcePathology] | None = None,
    mutation_events_out: list[ApplyMutationEvent] | None = None,
    findings_out: list[Finding] | None = None,
    path_hint: Path | None = None,
    rop: ResolvedOp | None = None,
    standalone_section_targets: StandaloneSectionTargetsInput = None,
    migration_ledger: MigrationLedger | None = None,
    replay_history_ops: list[_LegalOperation] | None = None,
    strict_profile: StrictProfile | None = None,
    write_audits_out: list[ObservedWriteAudit] | None = None,
) -> ReplayState:
    """Apply one amendment operation. Pure: state in → state out, no mutation.

    Routes through :func:`lawvm.finland.apply_intent_facade.dispatch_apply_intent`.
    """
    return _apply_op_with_attempt_recorder(
        state,
        op,
        ctx,
        muutos_ir,
        recorder=None,
        cross_ir=cross_ir,
        amend_sub_ir=amend_sub_ir,
        slot_assignment=slot_assignment,
        replay_mode=replay_mode,
        failed_ops_out=failed_ops_out,
        source_pathologies_out=source_pathologies_out,
        mutation_events_out=mutation_events_out,
        findings_out=findings_out,
        path_hint=path_hint,
        rop=rop,
        standalone_section_targets=standalone_section_targets,
        migration_ledger=migration_ledger,
        replay_history_ops=replay_history_ops,
        strict_profile=strict_profile,
        write_audits_out=write_audits_out,
    )


def _apply_op_with_attempt_recorder(
    state: ReplayState,
    op: AmendmentOp | None,
    ctx: StatuteContext,
    muutos_ir: IRNode | None,
    *,
    recorder: FiSectionResolverAttemptRecorder | None,
    section_attempts_out: list[FiSectionResolverAttempt] | None = None,
    cross_ir: IRNode | None = None,
    amend_sub_ir: IRNode | None = None,
    slot_assignment: "SubsectionSlotAssignmentResult | None" = None,
    replay_mode: Literal[
        "official_consolidation", "legal_pit"
    ] = "official_consolidation",
    failed_ops_out: list[FailedOp] | None = None,
    source_pathologies_out: list[SourcePathology] | None = None,
    mutation_events_out: list[ApplyMutationEvent] | None = None,
    findings_out: list[Finding] | None = None,
    path_hint: Path | None = None,
    rop: ResolvedOp | None = None,
    standalone_section_targets: StandaloneSectionTargetsInput = None,
    migration_ledger: MigrationLedger | None = None,
    replay_history_ops: list[_LegalOperation] | None = None,
    strict_profile: StrictProfile | None = None,
    write_audits_out: list[ObservedWriteAudit] | None = None,
    _section_attempt_prepared: FiSectionResolverAttempt | None = None,
) -> ReplayState:
    """Run the canonical apply path with an output-only evidence recorder."""

    if _section_attempt_prepared is not None:
        return _dispatch_apply_intent_with_prepared_section_attempt(
            state,
            op,
            ctx,
            muutos_ir,
            cross_ir=cross_ir,
            amend_sub_ir=amend_sub_ir,
            slot_assignment=slot_assignment,
            replay_mode=replay_mode,
            failed_ops_out=failed_ops_out,
            source_pathologies_out=source_pathologies_out,
            mutation_events_out=mutation_events_out,
            findings_out=findings_out,
            path_hint=path_hint,
            rop=rop,
            standalone_section_targets=standalone_section_targets,
            migration_ledger=migration_ledger,
            replay_history_ops=replay_history_ops,
            strict_profile=strict_profile,
            write_audits_out=write_audits_out,
            _section_attempt_recorder=recorder,
            section_attempt_prepared=_section_attempt_prepared,
            _section_attempts_out=section_attempts_out,
        )
    return dispatch_apply_intent(
        state,
        op,
        ctx,
        muutos_ir,
        cross_ir=cross_ir,
        amend_sub_ir=amend_sub_ir,
        slot_assignment=slot_assignment,
        replay_mode=replay_mode,
        failed_ops_out=failed_ops_out,
        source_pathologies_out=source_pathologies_out,
        mutation_events_out=mutation_events_out,
        findings_out=findings_out,
        path_hint=path_hint,
        rop=rop,
        standalone_section_targets=standalone_section_targets,
        migration_ledger=migration_ledger,
        replay_history_ops=replay_history_ops,
        strict_profile=strict_profile,
        write_audits_out=write_audits_out,
        _section_attempt_recorder=recorder,
        _section_attempts_out=section_attempts_out,
    )
