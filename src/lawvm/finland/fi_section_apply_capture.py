"""Exact production-apply evidence for the pinned Finland pilot.

This module is an output-only seam.  It records the prefix state, canonical
section resolver result, detached binding, and closed executable projection
that the real FI apply path used.  Nothing here authorizes or selects a write.

AGENTS.md §2.6a lifecycle: stop at the one pinned pilot and add no schema;
bank exact scheduled-operation/capture parity; replace this transient when a
maintained generic fold-output seam has another real consumer; delete it when
the real promotion runner owns detached executable inputs.
"""

import json
from copy import deepcopy
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import ClassVar, TypeAlias, cast

from lawvm.core.promotion_chain_carriers.execution_subject import (
    validate_closed_executable_projection,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.ir import LegalOperation
from lawvm.core.provenance import MigrationEvent
from lawvm.core.resolver_binding import ResolverBinding
from lawvm.finland.execution_subject_adapter import (
    extract_closed_executable_operation,
)
from lawvm.finland.apply_resolved_op import ApplyResolvedOpResult
from lawvm.finland.apply_policy import FiSectionResolverAttempt
from lawvm.finland.ops import ResolvedOp, SectionPathResolution
from lawvm.finland.standalone_targets import StandaloneSectionTarget
from lawvm.finland.statute import ReplayState
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes, nfc

class FiSectionApplyCaptureRejectionCode(StrEnum):
    """Closed reasons why the exact pilot apply evidence could not be captured."""

    OUT_OF_SCOPE = "out_of_scope"
    RESOLVER_BINDING_REJECTED = "resolver_binding_rejected"
    PREFIX_SNAPSHOT_REJECTED = "prefix_snapshot_rejected"
    CLOSED_OPERATION_REJECTED = "closed_operation_rejected"
    CANDIDATE_JOIN_REJECTED = "candidate_join_rejected"
    CAPTURE_CARDINALITY_REJECTED = "capture_cardinality_rejected"
    TERMINAL_RESULT_REJECTED = "terminal_result_rejected"


@dataclass(frozen=True, slots=True)
class FiSectionApplyCaptured:
    """Detached evidence emitted at the real canonical section-apply boundary."""

    prefix_state: ImmutableIRStateSnapshot
    prefix_revision: int
    resolution: SectionPathResolution
    binding: ResolverBinding
    closed_operation_canonical_json: str
    intrinsic_operation_id: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.prefix_state) is not ImmutableIRStateSnapshot:
            raise TypeError("prefix_state must be exactly ImmutableIRStateSnapshot")
        if self.prefix_state.snapshot_root != self.prefix_state.recompute_root():
            raise ValueError("prefix_state cached identity is stale")
        if type(self.prefix_revision) is not int or self.prefix_revision < 0:
            raise TypeError("prefix_revision must be an exact non-negative int")
        if type(self.resolution) is not SectionPathResolution:
            raise TypeError("resolution must be exactly SectionPathResolution")
        if type(self.binding) is not ResolverBinding:
            raise TypeError("binding must be exactly ResolverBinding")
        if self.binding.target_path != self.resolution.path:
            raise ValueError("binding target path differs from the canonical resolution")
        if type(self.closed_operation_canonical_json) is not str:
            raise TypeError("closed_operation_canonical_json must be exactly str")
        parsed = cast("dict[str, JsonValue]", json.loads(self.closed_operation_canonical_json))
        if canonical_json_bytes(parsed).decode("utf-8") != self.closed_operation_canonical_json:
            raise ValueError("closed operation is not canonical JSON")
        identity = cast("dict[str, JsonValue]", parsed["operation_identity"])
        if identity["intrinsic_operation_id"] != self.intrinsic_operation_id:
            raise ValueError("intrinsic operation id differs from the closed projection")

    def closed_operation(self) -> JsonValue:
        """Return a fresh parse of the immutable canonical operation bytes."""

        return json.loads(self.closed_operation_canonical_json)


@dataclass(frozen=True, slots=True)
class FiSectionApplyCaptureRejected:
    """Typed preservation of an unavailable or contradictory capture."""

    code: FiSectionApplyCaptureRejectionCode
    diagnostic: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not FiSectionApplyCaptureRejectionCode:
            raise TypeError("code must be a registered capture rejection")
        diagnostic = nfc(self.diagnostic.strip())[:400]
        if not diagnostic or diagnostic != self.diagnostic:
            raise ValueError("diagnostic must be bounded non-empty canonical NFC text")


FiSectionApplyCaptureResult: TypeAlias = (
    FiSectionApplyCaptured | FiSectionApplyCaptureRejected
)


@dataclass(frozen=True, slots=True)
class FiSectionApplyExecutionInput:
    """Process-private assembly of detached input and typed terminal evidence.

    This transient is consumed before ``process_muutoslaki`` returns.  It is not
    a persistence or projection carrier; keeping the values together prevents a
    caller from correlating two positional lists.  ``apply_result`` is output
    evidence only: it cannot authorize mutation or reseed replay state.
    """

    capture: FiSectionApplyCaptured
    resolved_op: ResolvedOp
    path_hint: tuple[tuple[str, str], ...] | None
    standalone_section_targets: frozenset[StandaloneSectionTarget]
    atomic_subsection_wave_authorization_present: bool
    atomic_subsection_wave_block_present: bool
    migration_history_seed: tuple[MigrationEvent, ...]
    replay_history_seed: tuple[LegalOperation, ...]
    apply_result: ApplyResolvedOpResult | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.capture) is not FiSectionApplyCaptured:
            raise TypeError("capture must be exactly FiPilotSectionApplyCaptured")
        if type(self.resolved_op) is not ResolvedOp:
            raise TypeError("resolved_op must be exactly ResolvedOp")
        if self.path_hint is not None and (
            type(self.path_hint) is not tuple
            or any(type(step) is not tuple or len(step) != 2 for step in self.path_hint)
        ):
            raise TypeError("path_hint must be an exact typed path or None")
        if type(self.standalone_section_targets) is not frozenset or any(
            type(target) is not StandaloneSectionTarget
            for target in self.standalone_section_targets
        ):
            raise TypeError("standalone_section_targets must be an exact frozenset")
        if (
            type(self.atomic_subsection_wave_authorization_present) is not bool
            or type(self.atomic_subsection_wave_block_present) is not bool
        ):
            raise TypeError("atomic-wave presence facts must be exact bools")
        if type(self.migration_history_seed) is not tuple or any(
            type(event) is not MigrationEvent
            for event in self.migration_history_seed
        ):
            raise TypeError("migration_history_seed must be an exact typed tuple")
        if type(self.replay_history_seed) is not tuple or any(
            type(operation) is not LegalOperation
            for operation in self.replay_history_seed
        ):
            raise TypeError("replay_history_seed must be an exact typed tuple")
        if self.apply_result is not None:
            if type(self.apply_result) is not ApplyResolvedOpResult:
                raise TypeError(
                    "apply_result must be exactly ApplyResolvedOpResult or None"
                )
            if self.apply_result.audit.op_id != (self.resolved_op.op_id or ""):
                raise ValueError(
                    "apply terminal op id differs from the scheduled operation"
                )
            if self.apply_result.audit.disposition != self.apply_result.disposition:
                raise ValueError(
                    "apply terminal audit disposition differs from its result"
                )
        projection = validate_closed_executable_projection(
            extract_closed_executable_operation(self.resolved_op)
        )
        canonical = canonical_json_bytes(projection).decode("utf-8")
        if canonical != self.capture.closed_operation_canonical_json:
            raise ValueError("scheduled operation differs from its detached capture")


FiSectionApplyObservation: TypeAlias = (
    FiSectionApplyExecutionInput | FiSectionApplyCaptureRejected
)


class FiSectionApplyRecorder:
    """Process-owned append-only recorder for canonical section attempts."""

    __slots__ = ("_environment", "_out")

    authorizes_mutation: ClassVar[bool] = False

    def __init__(self, out: list[FiSectionApplyObservation]) -> None:
        if type(out) is not list:
            raise TypeError("capture output must be exactly list")
        self._out = out
        self._environment: tuple[
            tuple[tuple[str, str], ...] | None,
            frozenset[StandaloneSectionTarget],
            bool,
            bool,
            tuple[MigrationEvent, ...],
            tuple[LegalOperation, ...],
        ] | None = None

    def record_environment(
        self,
        *,
        path_hint: tuple[tuple[str, str], ...] | None,
        standalone_section_targets: frozenset[StandaloneSectionTarget],
        atomic_subsection_wave_authorization_present: bool,
        atomic_subsection_wave_block_present: bool,
        migration_history_seed: tuple[MigrationEvent, ...],
        replay_history_seed: tuple[LegalOperation, ...],
    ) -> None:
        if type(standalone_section_targets) is not frozenset:
            raise TypeError("standalone_section_targets must be exactly frozenset")
        self._environment = (
            tuple(path_hint) if path_hint is not None else None,
            frozenset(standalone_section_targets),
            atomic_subsection_wave_authorization_present,
            atomic_subsection_wave_block_present,
            tuple(migration_history_seed),
            tuple(replay_history_seed),
        )

    def record(
        self,
        state: ReplayState,
        rop: ResolvedOp,
        attempt: FiSectionResolverAttempt,
    ) -> None:
        if type(state) is not ReplayState:
            raise TypeError("state must be exactly ReplayState")
        if type(rop) is not ResolvedOp:
            raise TypeError("rop must be exactly ResolvedOp")
        if type(attempt) is not FiSectionResolverAttempt:
            raise TypeError("attempt must be exactly FiSectionResolverAttempt")
        if self._environment is None:
            raise RuntimeError("apply environment was not recorded before resolution")
        try:
            (
                path_hint,
                standalone_section_targets,
                atomic_authorization_present,
                atomic_block_present,
                migration_history_seed,
                replay_history_seed,
            ) = self._environment
        except (KeyError, TypeError, ValueError) as error:
            self._out.append(
                FiSectionApplyCaptureRejected(
                    code=(
                        FiSectionApplyCaptureRejectionCode
                        .CLOSED_OPERATION_REJECTED
                    ),
                    diagnostic=_diagnostic(error),
                )
            )
            return
        self._out.append(
            capture_fi_draft_section_apply_input(
                state=state,
                rop=rop,
                attempt=attempt,
                path_hint=path_hint,
                standalone_section_targets=standalone_section_targets,
                atomic_subsection_wave_authorization_present=(
                    atomic_authorization_present
                ),
                atomic_subsection_wave_block_present=atomic_block_present,
                migration_history_seed=migration_history_seed,
                replay_history_seed=replay_history_seed,
            )
        )

    def record_prefetched_observation(
        self,
        observation: FiSectionApplyObservation,
    ) -> None:
        """Append an already-detached capture result without re-projecting."""

        if type(observation) not in (
            FiSectionApplyExecutionInput,
            FiSectionApplyCaptureRejected,
        ):
            raise TypeError(
                "observation must be exactly FiSectionApplyExecutionInput "
                "or FiSectionApplyCaptureRejected"
            )
        self._out.append(observation)

    def record_terminal(self, result: ApplyResolvedOpResult) -> None:
        """Attach the exact typed apply terminal without influencing apply."""
        if type(result) is not ApplyResolvedOpResult:
            raise TypeError("apply terminal must be exactly ApplyResolvedOpResult")
        if not self._out:
            self._out.append(
                FiSectionApplyCaptureRejected(
                    code=(
                        FiSectionApplyCaptureRejectionCode.TERMINAL_RESULT_REJECTED
                    ),
                    diagnostic="apply terminal arrived without a resolver capture",
                )
            )
            return
        pending = self._out[-1]
        if type(pending) is FiSectionApplyCaptureRejected:
            # The resolver/capture lane already has one exact typed owner.
            # A successful apply terminal cannot repair or supersede it.
            return
        if (
            type(pending) is not FiSectionApplyExecutionInput
            or pending.apply_result is not None
        ):
            self._out.append(
                FiSectionApplyCaptureRejected(
                    code=(
                        FiSectionApplyCaptureRejectionCode.TERMINAL_RESULT_REJECTED
                    ),
                    diagnostic=(
                        "apply terminal did not have one unresolved execution input"
                    ),
                )
            )
            return
        try:
            self._out[-1] = replace(
                pending,
                apply_result=deepcopy(result),
            )
        except (TypeError, ValueError) as error:
            self._out[-1] = FiSectionApplyCaptureRejected(
                code=(
                    FiSectionApplyCaptureRejectionCode.TERMINAL_RESULT_REJECTED
                ),
                diagnostic=_diagnostic(error),
            )


def capture_fi_draft_section_apply_input(
    *,
    state: ReplayState,
    rop: ResolvedOp,
    attempt: FiSectionResolverAttempt,
    path_hint: tuple[tuple[str, str], ...] | None,
    standalone_section_targets: frozenset[StandaloneSectionTarget],
    atomic_subsection_wave_authorization_present: bool,
    atomic_subsection_wave_block_present: bool,
    migration_history_seed: tuple[MigrationEvent, ...],
    replay_history_seed: tuple[LegalOperation, ...],
) -> FiSectionApplyObservation:
    """Detach the exact pre-write section input without authorizing mutation."""

    if type(state) is not ReplayState:
        raise TypeError("state must be exactly ReplayState")
    if type(rop) is not ResolvedOp:
        raise TypeError("rop must be exactly ResolvedOp")
    if type(attempt) is not FiSectionResolverAttempt:
        raise TypeError("attempt must be exactly FiSectionResolverAttempt")
    if attempt.binding is None:
        return FiSectionApplyCaptureRejected(
            code=(
                FiSectionApplyCaptureRejectionCode.RESOLVER_BINDING_REJECTED
            ),
            diagnostic=attempt.rejection_diagnostic,
        )
    try:
        snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=state.ir)
    except (TypeError, ValueError) as error:
        return FiSectionApplyCaptureRejected(
            code=(
                FiSectionApplyCaptureRejectionCode.PREFIX_SNAPSHOT_REJECTED
            ),
            diagnostic=_diagnostic(error),
        )
    try:
        projection = validate_closed_executable_projection(
            extract_closed_executable_operation(rop)
        )
        canonical = canonical_json_bytes(projection).decode("utf-8")
        identity = cast("dict[str, JsonValue]", projection["operation_identity"])
        intrinsic_operation_id = cast("str", identity["intrinsic_operation_id"])
        captured = FiSectionApplyCaptured(
            prefix_state=snapshot,
            prefix_revision=state.revision,
            resolution=SectionPathResolution(
                path=(
                    tuple(attempt.resolution.path)
                    if attempt.resolution.path is not None
                    else None
                ),
                reason_code=attempt.resolution.reason_code,
                rung_id=attempt.resolution.rung_id,
                global_candidate_count=attempt.resolution.global_candidate_count,
            ),
            binding=_owned_binding(attempt.binding),
            closed_operation_canonical_json=canonical,
            intrinsic_operation_id=intrinsic_operation_id,
        )
        return FiSectionApplyExecutionInput(
            capture=captured,
            resolved_op=rop,
            path_hint=path_hint,
            standalone_section_targets=standalone_section_targets,
            atomic_subsection_wave_authorization_present=(
                atomic_subsection_wave_authorization_present
            ),
            atomic_subsection_wave_block_present=(
                atomic_subsection_wave_block_present
            ),
            migration_history_seed=migration_history_seed,
            replay_history_seed=replay_history_seed,
        )
    except (KeyError, TypeError, ValueError) as error:
        return FiSectionApplyCaptureRejected(
            code=(
                FiSectionApplyCaptureRejectionCode.CLOSED_OPERATION_REJECTED
            ),
            diagnostic=_diagnostic(error),
        )


def _diagnostic(error: Exception) -> str:
    return nfc(str(error).strip())[:400] or type(error).__name__


def _owned_binding(binding: ResolverBinding) -> ResolverBinding:
    return ResolverBinding(
        binding_id=binding.binding_id,
        op_label=binding.op_label,
        target_text=binding.target_text,
        target_path=(
            tuple(binding.target_path) if binding.target_path is not None else None
        ),
        binding_status=binding.binding_status,
        policy_id=binding.policy_id,
        rung_id=binding.rung_id,
        candidate_count=binding.candidate_count,
        fallback_used=binding.fallback_used,
        fallback_rule_id=binding.fallback_rule_id,
        rejection_reasons=tuple(binding.rejection_reasons),
        finding_refs=tuple(binding.finding_refs),
        candidate_set=binding.candidate_set,
        detail=dict(binding.detail),
    )


__all__ = [
    "FiSectionApplyCaptureRejected",
    "FiSectionApplyCaptureRejectionCode",
    "FiSectionApplyCaptureResult",
    "FiSectionApplyCaptured",
    "FiSectionApplyRecorder",
    "capture_fi_draft_section_apply_input",
]
