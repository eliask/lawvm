"""Occurrence-local evidence emitted by the FI resolved-op apply boundary.

This module closes a telemetry seam; it does not prove that a predicted
occupancy transition landed, that a batch is complete, or that an atomic group
committed.  Aggregate apply sinks are deliberately not accepted here because
their entries cannot be joined back to an execution-subject member safely.
"""

import datetime as dt
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar, cast

if TYPE_CHECKING:
    from lawvm.finland.ordinary_apply_subject_crosswalk import (
        FiOrdinaryApplySubjectCrosswalk,
    )

from lawvm.core.canonical_intent import ExecutionContract
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.observed_write_audit import (
    ObservedCompleteSectionReplaceAuditRefinement,
    ObservedWriteAudit,
)
from lawvm.core.phase_result import Finding
from lawvm.core.promotion_chain_carriers.hashing import (
    canonical_json_hash,
    is_content_hash,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.promotion_chain_carriers.transition_account import (
    _execution_contract_dict,
)
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.mutation_events import mutation_event_touched_paths
from lawvm.core.provenance import MigrationEvent
from lawvm.core.temporal import TemporalEvent
from lawvm.core.timeline_temporal_events import TemporalEventSelectionAccount
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.totalization import FailureClass, NoopIdempotent
from lawvm.core.tree_ops import resolve
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.execution_subject_adapter import fi_composite_operation_projection
from lawvm.finland.promotion_occupancy import (
    FiPreApplyOccupancyAssessed,
    FiPreApplyOccupancyAssessment,
    FiPreApplyOccupancyNotApplicable,
    FiPreApplyOccupancyUnresolved,
    FiRepealTargetAbsentIdempotentProposition,
)
from lawvm.finland.execution_subject_reconcile import FiClaimActionFamily
from lawvm.finland.fallback_op_ids import intrinsic_operation_id_v1
from lawvm.finland.totalization_table import FI_TOTALIZATION_TABLE
from lawvm.substrate.canonical_json import nfc

FI_LANDED_EVIDENCE_STATE_LINK_RULE_ID = (
    "fi.apply.landed_evidence_state_link.v1"
)


class FiPromotionApplyTerminalStatus(StrEnum):
    APPLIED = "applied"
    APPLY_FAILED = "apply_failed"
    NO_APPLY_PASS = "no_apply_pass"
    APPLY_EXCEPTION = "apply_exception"


@dataclass(frozen=True, slots=True)
class FiIdempotentNoWriteObserved:
    """Evidence-only observation of FI's exact absent-parent repeal cell.

    This carrier records a completed deterministic check.  It is not the
    core ``AuthorizedNoOpDisposition`` and cannot authorize replay or satisfy
    transition-account preflight.
    """

    member_ordinal: int
    subject_leaf_hash: str
    subject_operation_commitment: str
    legal_operation_projection_hash: str
    resolver_binding_account_leaf_hash: str
    prior_noop_proposition_root: str
    action: StructuralAction
    failure_class: FailureClass
    noop_code: str
    target_path: TreePath
    parent_path: TreePath
    before_state_root: str
    after_state_root: str

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.member_ordinal) is not int or self.member_ordinal < 0:
            raise TypeError("member_ordinal must be an exact non-negative int")
        for field_name, value in (
            ("subject_leaf_hash", self.subject_leaf_hash),
            (
                "subject_operation_commitment",
                self.subject_operation_commitment,
            ),
            (
                "legal_operation_projection_hash",
                self.legal_operation_projection_hash,
            ),
            (
                "resolver_binding_account_leaf_hash",
                self.resolver_binding_account_leaf_hash,
            ),
            (
                "prior_noop_proposition_root",
                self.prior_noop_proposition_root,
            ),
            ("before_state_root", self.before_state_root),
            ("after_state_root", self.after_state_root),
        ):
            if type(value) is not str or not is_content_hash(value):
                raise ValueError(f"{field_name} must be a canonical content hash")
        if type(self.action) is not StructuralAction:
            raise TypeError("action must be exactly StructuralAction")
        if type(self.failure_class) is not FailureClass:
            raise TypeError("failure_class must be exactly FailureClass")
        if (
            self.action is not StructuralAction.REPEAL
            or self.failure_class is not FailureClass.TARGET_ABSENT
        ):
            raise ValueError(
                "FI idempotent no-write observation is limited to the exact "
                "(REPEAL, TARGET_ABSENT) cell"
            )
        if (
            type(self.noop_code) is not str
            or not self.noop_code
            or self.noop_code != self.noop_code.strip()
            or self.noop_code != nfc(self.noop_code)
        ):
            raise ValueError("noop_code must be non-empty canonical NFC text")
        for field_name, path in (
            ("target_path", self.target_path),
            ("parent_path", self.parent_path),
        ):
            if (
                type(path) is not tuple
                or not path
                or any(
                    type(step) is not tuple
                    or len(step) != 2
                    or type(step[0]) is not str
                    or not step[0]
                    or type(step[1]) is not str
                    for step in path
                )
            ):
                raise TypeError(f"{field_name} must be an exact non-empty TreePath")
        if self.target_path[-1][0] != "subsection":
            raise ValueError("target_path must name a subsection leaf")
        if self.parent_path != self.target_path[:-1]:
            raise ValueError("parent_path must be the exact target parent")
        if self.before_state_root != self.after_state_root:
            raise ValueError("idempotent no-write observation requires unchanged roots")
        disposition = FI_TOTALIZATION_TABLE.lookup(self.action, self.failure_class)
        if (
            not isinstance(disposition, NoopIdempotent)
            or disposition.code != self.noop_code
        ):
            raise ValueError("noop_code disagrees with the exact FI totalization cell")


def observe_fi_idempotent_no_write(
    *,
    member_ordinal: int,
    subject_leaf_hash: str,
    resolver_binding_account_leaf_hash: str,
    assessment: FiPreApplyOccupancyAssessment,
    resolved_op: ResolvedOp,
    operation_frame: FiAppliedOperationValidationFrame,
    terminal_status: FiPromotionApplyTerminalStatus,
    before_state: ImmutableIRStateSnapshot,
    after_state: ImmutableIRStateSnapshot,
    state_identity_changed: bool,
    landed_write_evidence: FiLandedWriteEvidence | None,
    failed_records: tuple[FiFailedApplyRecord, ...],
    mutation_events: tuple[MutationEvent, ...],
    migration_events: tuple[FiMigrationEventRecord, ...],
) -> FiIdempotentNoWriteObserved | None:
    """Recognize only the typed FI ``(REPEAL, TARGET_ABSENT)`` skip.

    Every check is over occurrence-local typed values.  Findings and source
    prose are deliberately absent from this interface.
    """

    if (
        terminal_status is not FiPromotionApplyTerminalStatus.NO_APPLY_PASS
        or type(resolved_op) is not ResolvedOp
        or type(assessment) is not FiPreApplyOccupancyNotApplicable
        or assessment.action_family is not FiClaimActionFamily.REPEAL
        or assessment.target_equivalence is None
        or type(operation_frame) is not FiAppliedOperationValidationFrame
        or operation_frame.member_ordinal != member_ordinal
        or operation_frame.subject_leaf_hash != subject_leaf_hash
        or assessment.member_ordinal != member_ordinal
        or assessment.subject_leaf_hash != subject_leaf_hash
        or assessment.resolver_binding_account_leaf_hash
        != resolver_binding_account_leaf_hash
        or assessment.prior_noop_proposition is None
        or assessment.prior_noop_proposition.recompute_root()
        != assessment.prior_noop_proposition.proposition_root
        or operation_frame.legal_operation.action is not StructuralAction.REPEAL
        or operation_frame.legal_operation.target.leaf_kind() != "subsection"
        or operation_frame.legal_operation_projection_hash
        != fi_composite_operation_projection(
            operation_frame.legal_operation
        ).selected_hash
        or operation_frame.before_state_root != before_state.snapshot_root
        or state_identity_changed
        or landed_write_evidence is not None
        or failed_records
        or migration_events
        or len(mutation_events) != 1
        or before_state.snapshot_root != after_state.snapshot_root
        or before_state.recompute_root() != before_state.snapshot_root
        or after_state.recompute_root() != after_state.snapshot_root
    ):
        return None
    event = mutation_events[0]
    expected_source_statute = resolved_op.resolved_source_statute
    expected_intrinsic_operation_id = intrinsic_operation_id_v1(
        operation_frame.legal_operation,
        source_statute=expected_source_statute,
    )
    disposition = FI_TOTALIZATION_TABLE.lookup(
        StructuralAction.REPEAL,
        FailureClass.TARGET_ABSENT,
    )
    if not isinstance(disposition, NoopIdempotent):
        return None
    target_path = tuple(operation_frame.legal_operation.target.path)
    parent_path = target_path[:-1]
    equivalence = assessment.target_equivalence
    proposition = assessment.prior_noop_proposition
    if proposition is None:
        raise AssertionError("invariant violated: proposition is not None")
    if (
        event.op_id != operation_frame.legal_operation.op_id
        or event.source_statute != expected_source_statute
        or event.intrinsic_operation_id != expected_intrinsic_operation_id
        or event.operation_parse_witness
        != operation_frame.legal_operation.parse_witness
        or event.action != "repeal"
        or event.helper != "apply_op"
        or event.outcome != "skipped"
        or event.reason_code != disposition.code
        or event.resolved_target_path != target_path
        or event.parent_path != parent_path
        or mutation_event_touched_paths(event)
        or event.declared_allowances
        or equivalence.normalized_legal_path != target_path
        or equivalence.normalized_resolver_path != target_path
        or proposition.member_ordinal != member_ordinal
        or proposition.subject_leaf_hash != subject_leaf_hash
        or proposition.subject_operation_commitment
        != operation_frame.closed_executable_operation_hash
        or proposition.legal_operation_projection_hash
        != operation_frame.legal_operation_projection_hash
        or proposition.resolver_binding_account_leaf_hash
        != resolver_binding_account_leaf_hash
        or proposition.before_state_root != before_state.snapshot_root
        or proposition.expected_after_state_root != after_state.snapshot_root
        or proposition.raw_target_path != equivalence.resolver_target_path
        or proposition.normalized_target_path != target_path
        or proposition.raw_parent_path
        != equivalence.resolver_target_path[:-1]
        or proposition.normalized_parent_path != parent_path
        or resolve(
            before_state.to_ir_node(),
            proposition.raw_parent_path,
        )
        is not None
    ):
        return None
    return FiIdempotentNoWriteObserved(
        member_ordinal=member_ordinal,
        subject_leaf_hash=subject_leaf_hash,
        subject_operation_commitment=(
            operation_frame.closed_executable_operation_hash
        ),
        legal_operation_projection_hash=(
            operation_frame.legal_operation_projection_hash
        ),
        resolver_binding_account_leaf_hash=resolver_binding_account_leaf_hash,
        prior_noop_proposition_root=proposition.proposition_root,
        action=StructuralAction.REPEAL,
        failure_class=FailureClass.TARGET_ABSENT,
        noop_code=disposition.code,
        target_path=target_path,
        parent_path=parent_path,
        before_state_root=before_state.snapshot_root,
        after_state_root=after_state.snapshot_root,
    )


class FiPromotionApplyExceptionPhase(StrEnum):
    """Closed location of an exception relative to the mutation return."""

    PRE_RETURN = "pre_return"
    POST_WRITE_AUDIT = "post_write_audit"
    OCCURRENCE_CAPTURE = "occurrence_capture"


def _execution_contract_hash(contract: ExecutionContract | None) -> str:
    return canonical_json_hash(
        {
            "execution_contract": (
                _execution_contract_dict(contract)
                if contract is not None
                else None
            )
        }
    )


@dataclass(frozen=True, slots=True)
class FiAppliedOperationValidationFrame:
    """Detached typed operation and apply-boundary projection commitments."""

    member_ordinal: int
    subject_leaf_hash: str
    legal_operation: LegalOperation
    legal_operation_projection_hash: str
    closed_executable_operation_hash: str
    execution_contract: ExecutionContract | None
    execution_contract_hash: str
    before_state_root: str

    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.member_ordinal) is not int or self.member_ordinal < 0:
            raise TypeError("member_ordinal must be an exact non-negative int")
        if type(self.subject_leaf_hash) is not str or not is_content_hash(
            self.subject_leaf_hash
        ):
            raise ValueError("subject_leaf_hash must be a canonical content hash")
        if type(self.legal_operation) is not LegalOperation:
            raise TypeError("legal_operation must be exactly LegalOperation")
        if self.execution_contract is not None and type(
            self.execution_contract
        ) is not ExecutionContract:
            raise TypeError(
                "execution_contract must be exactly ExecutionContract or None"
            )
        for field_name, value in (
            ("legal_operation_projection_hash", self.legal_operation_projection_hash),
            (
                "closed_executable_operation_hash",
                self.closed_executable_operation_hash,
            ),
            ("execution_contract_hash", self.execution_contract_hash),
            ("before_state_root", self.before_state_root),
        ):
            if type(value) is not str or not is_content_hash(value):
                raise ValueError(f"{field_name} must be a canonical content hash")
        if (
            fi_composite_operation_projection(self.legal_operation).selected_hash
            != self.legal_operation_projection_hash
        ):
            raise ValueError("legal_operation_projection_hash is stale")
        if (
            _execution_contract_hash(self.execution_contract)
            != self.execution_contract_hash
        ):
            raise ValueError("execution_contract_hash is stale")


class FiMutationBoundaryDisposition(StrEnum):
    CLEAR = "clear"
    VIOLATION = "violation"


@dataclass(frozen=True, slots=True)
class FiMutationBoundaryAccount:
    """Detached result of the independent observed-vs-declared cross-check."""

    disposition: FiMutationBoundaryDisposition
    diagnostic_code: str = ""
    out_of_scope_paths: tuple[TreePath, ...] = ()

    def __post_init__(self) -> None:
        if type(self.disposition) is not FiMutationBoundaryDisposition:
            raise TypeError(
                "disposition must be exactly FiMutationBoundaryDisposition"
            )
        if type(self.diagnostic_code) is not str:
            raise TypeError("diagnostic_code must be a string")
        if self.disposition is FiMutationBoundaryDisposition.CLEAR:
            if self.diagnostic_code or self.out_of_scope_paths:
                raise ValueError("clear mutation-boundary account has no detail")
        elif not self.diagnostic_code or not self.out_of_scope_paths:
            raise ValueError(
                "violation mutation-boundary account requires code and paths"
            )


class FiMigrationWitnessDisposition(StrEnum):
    ABSENT = "absent"
    CANONICAL_STRING_MAP = "canonical_string_map"
    UNREPRESENTABLE_TYPED_RESIDUAL = "unrepresentable_typed_residual"


class FiOccurrenceProjectionSource(StrEnum):
    FAILED_RECORD = "failed_record"
    FINDING = "finding"
    MUTATION_EVENT = "mutation_event"
    MIGRATION_EVENT = "migration_event"
    AFTER_SNAPSHOT = "after_snapshot"


@dataclass(frozen=True, slots=True)
class FiOccurrenceProjectionResidual:
    """Typed ownership for one legacy slice value that could not be detached."""

    source: FiOccurrenceProjectionSource
    source_index: int
    runtime_type: str
    diagnostic: str

    def __post_init__(self) -> None:
        if type(self.source) is not FiOccurrenceProjectionSource:
            raise TypeError("source must be exactly FiOccurrenceProjectionSource")
        if type(self.source_index) is not int or self.source_index < 0:
            raise TypeError("source_index must be an exact non-negative int")
        for field_name, value in (
            ("runtime_type", self.runtime_type),
            ("diagnostic", self.diagnostic),
        ):
            if (
                type(value) is not str
                or not value
                or value != value.strip()
                or value != nfc(value)
                or len(value) > 400
            ):
                raise ValueError(f"{field_name} must be bounded canonical NFC text")


@dataclass(frozen=True, slots=True)
class FiMigrationWitnessRecord:
    """Detached, total projection of the open legacy migration witness slot."""

    disposition: FiMigrationWitnessDisposition
    string_map_entries: tuple[tuple[str, str], ...] = ()
    residual_type: str = ""

    def __post_init__(self) -> None:
        if type(self.disposition) is not FiMigrationWitnessDisposition:
            raise TypeError("disposition must be exactly FiMigrationWitnessDisposition")
        if type(self.string_map_entries) is not tuple or any(
            type(pair) is not tuple
            or len(pair) != 2
            or any(type(value) is not str for value in pair)
            for pair in self.string_map_entries
        ):
            raise TypeError("string_map_entries must be exact string pairs")
        for pair in self.string_map_entries:
            if any(value != value.strip() or value != nfc(value) for value in pair):
                raise ValueError("string_map_entries must contain canonical NFC text")
        if self.string_map_entries != tuple(sorted(self.string_map_entries)):
            raise ValueError("string_map_entries must be canonically ordered")
        if (
            type(self.residual_type) is not str
            or self.residual_type != self.residual_type.strip()
            or self.residual_type != nfc(self.residual_type)
        ):
            raise ValueError("residual_type must be canonical NFC text")
        if self.disposition is FiMigrationWitnessDisposition.ABSENT:
            if self.string_map_entries or self.residual_type:
                raise ValueError("absent witness record must carry no payload")
        elif self.disposition is FiMigrationWitnessDisposition.CANONICAL_STRING_MAP:
            if self.residual_type:
                raise ValueError("canonical map witness cannot carry a residual type")
        elif not self.residual_type or self.string_map_entries:
            raise ValueError("typed residual witness requires only its exact type")


@dataclass(frozen=True, slots=True)
class FiMigrationEventRecord:
    """Detached occurrence-local migration event; never replay authority."""

    event_id: str
    kind: str
    from_address: LegalAddress
    to_address: LegalAddress
    effective: str
    source_statute: str
    witness: FiMigrationWitnessRecord

    def __post_init__(self) -> None:
        for field_name, value in (
            ("event_id", self.event_id),
            ("kind", self.kind),
            ("effective", self.effective),
            ("source_statute", self.source_statute),
        ):
            if type(value) is not str or value != value.strip() or value != nfc(value):
                raise ValueError(f"{field_name} must be canonical NFC text")
        if not self.event_id:
            raise ValueError("event_id must be non-empty")
        if self.kind not in {"renumber", "move", "split", "merge"}:
            raise ValueError("migration kind is outside the closed core family")
        if type(self.from_address) is not LegalAddress or type(self.to_address) is not LegalAddress:
            raise TypeError("migration addresses must be exact LegalAddress values")
        if type(self.witness) is not FiMigrationWitnessRecord:
            raise TypeError("witness must be exactly FiMigrationWitnessRecord")


def capture_fi_migration_event(event: MigrationEvent) -> FiMigrationEventRecord:
    """Total projection for every exact core MigrationEvent witness shape."""

    if type(event) is not MigrationEvent:
        raise TypeError("event must be exactly MigrationEvent")
    raw_witness = event.witness
    if raw_witness is None:
        witness = FiMigrationWitnessRecord(FiMigrationWitnessDisposition.ABSENT)
    elif type(raw_witness) is dict and all(
        type(key) is str
        and type(value) is str
        and key == key.strip()
        and value == value.strip()
        and key == nfc(key)
        and value == nfc(value)
        for key, value in raw_witness.items()
    ):
        string_map = cast("dict[str, str]", raw_witness)
        witness = FiMigrationWitnessRecord(
            FiMigrationWitnessDisposition.CANONICAL_STRING_MAP,
            string_map_entries=tuple(sorted(string_map.items())),
        )
    else:
        witness_type = f"{type(raw_witness).__module__}.{type(raw_witness).__qualname__}"
        witness = FiMigrationWitnessRecord(
            FiMigrationWitnessDisposition.UNREPRESENTABLE_TYPED_RESIDUAL,
            residual_type=nfc(witness_type),
        )
    return FiMigrationEventRecord(
        event_id=nfc(event.event_id),
        kind=event.kind,
        from_address=event.from_address,
        to_address=event.to_address,
        effective=nfc(event.effective),
        source_statute=nfc(event.source_statute),
        witness=witness,
    )


@dataclass(frozen=True, slots=True)
class FiPromotionApplyAudit:
    source_statute: str
    source_effective: str
    source_expires: str
    op_id: str
    action_type: str
    description: str
    target_unit_kind: str
    target_norm: str
    target_chapter: str
    target_part: str
    target_paragraph: str
    target_item: str
    target_special: str
    disposition: FiPromotionApplyTerminalStatus

    def __post_init__(self) -> None:
        for field_name, value in (
            ("source_statute", self.source_statute),
            ("source_effective", self.source_effective),
            ("source_expires", self.source_expires),
            ("op_id", self.op_id),
            ("action_type", self.action_type),
            ("description", self.description),
            ("target_unit_kind", self.target_unit_kind),
            ("target_norm", self.target_norm),
            ("target_chapter", self.target_chapter),
            ("target_part", self.target_part),
            ("target_paragraph", self.target_paragraph),
            ("target_item", self.target_item),
            ("target_special", self.target_special),
        ):
            if type(value) is not str or value != value.strip() or value != nfc(value):
                raise ValueError(f"{field_name} must be canonical NFC text")
        if type(self.disposition) is not FiPromotionApplyTerminalStatus:
            raise TypeError("disposition must be exactly FiPromotionApplyTerminalStatus")
        if self.disposition is FiPromotionApplyTerminalStatus.APPLY_EXCEPTION:
            raise ValueError("an apply audit cannot claim the exception-only disposition")


@dataclass(frozen=True, slots=True)
class FiLandedPathState:
    """Attrs-complete values captured in the receipt producer's exact frame."""

    path: TreePath
    before_node: IRNode | None
    after_node: IRNode | None


FI_EXPIRED_TEMPORARY_SECTION_INSERT_PROOF_RULE_ID = (
    "fi.section_insert.expired_temporary_slot_occupancy.v1"
)


@dataclass(frozen=True, slots=True)
class FiExpiredTemporarySectionInsertProof:
    """Exact proof that a legal INSERT consumed one expired physical overlay."""

    target_path: TreePath
    temporary_owner_op_id: str
    temporary_owner_source_statute: str
    temporary_owner_action: StructuralAction
    temporary_owner_effective: str
    temporary_owner_expires: str
    temporary_owner_payload_hash: str
    incoming_op_id: str
    incoming_source_statute: str
    incoming_effective: str
    incoming_payload_hash: str
    underlying_repeal_op_id: str
    underlying_repeal_source_statute: str
    underlying_repeal_effective: str
    temporal_target_statute: str

    rule_id: ClassVar[str] = (
        FI_EXPIRED_TEMPORARY_SECTION_INSERT_PROOF_RULE_ID
    )

    def __post_init__(self) -> None:
        if (
            type(self.target_path) is not tuple
            or not self.target_path
            or self.target_path[-1][0] != "section"
        ):
            raise ValueError("expired-slot proof target must be an exact section path")
        for field_name, value in (
            ("temporary_owner_op_id", self.temporary_owner_op_id),
            (
                "temporary_owner_source_statute",
                self.temporary_owner_source_statute,
            ),
            ("temporary_owner_effective", self.temporary_owner_effective),
            ("temporary_owner_expires", self.temporary_owner_expires),
            ("incoming_effective", self.incoming_effective),
            ("incoming_op_id", self.incoming_op_id),
            ("incoming_source_statute", self.incoming_source_statute),
            ("underlying_repeal_op_id", self.underlying_repeal_op_id),
            (
                "underlying_repeal_source_statute",
                self.underlying_repeal_source_statute,
            ),
            ("underlying_repeal_effective", self.underlying_repeal_effective),
            ("temporal_target_statute", self.temporal_target_statute),
        ):
            if type(value) is not str or value != value.strip() or value != nfc(value):
                raise ValueError(f"{field_name} must be canonical NFC text")
        if (
            not self.temporary_owner_op_id
            or not self.temporary_owner_source_statute
            or not self.temporary_owner_effective
            or not self.temporary_owner_expires
            or not self.incoming_effective
            or not self.incoming_op_id
            or not self.incoming_source_statute
            or not self.underlying_repeal_op_id
            or not self.underlying_repeal_source_statute
            or not self.underlying_repeal_effective
            or not self.temporal_target_statute
        ):
            raise ValueError("expired-slot proof requires complete temporal ownership")
        if self.temporary_owner_action not in {
            StructuralAction.INSERT,
            StructuralAction.REPLACE,
        }:
            raise ValueError(
                "temporary owner must be an exact INSERT or REPLACE"
            )
        for field_name, value in (
            (
                "temporary_owner_payload_hash",
                self.temporary_owner_payload_hash,
            ),
            ("incoming_payload_hash", self.incoming_payload_hash),
        ):
            if (
                type(value) is not str
                or len(value) != 64
                or any(
                    character not in "0123456789abcdef"
                    for character in value
                )
            ):
                raise ValueError(
                    f"{field_name} must be a canonical structural hash"
                )
        try:
            repeal_effective = dt.date.fromisoformat(
                self.underlying_repeal_effective
            )
            temporary_effective = dt.date.fromisoformat(
                self.temporary_owner_effective
            )
            temporary_expires = dt.date.fromisoformat(
                self.temporary_owner_expires
            )
            incoming_effective = dt.date.fromisoformat(
                self.incoming_effective
            )
        except ValueError as error:
            raise ValueError(
                "expired-slot proof dates must be exact ISO dates"
            ) from error
        if not (
            repeal_effective
            < temporary_effective
            < temporary_expires
            <= incoming_effective
        ):
            raise ValueError(
                "expired-slot proof temporal ownership must be strictly ordered"
            )


@dataclass(frozen=True, slots=True)
class FiLandedWriteEvidence:
    """The exact op-level receipt/audit pair returned by one apply invocation."""

    receipt: WriteReceipt
    audit: ObservedWriteAudit
    boundary_account: FiMutationBoundaryAccount
    path_states: tuple[FiLandedPathState, ...]
    exact_target_state: FiLandedPathState | None = None
    full_tree_before: IRNode | None = None
    full_tree_after: IRNode | None = None
    expired_temporary_section_insert_proof: (
        FiExpiredTemporarySectionInsertProof | None
    ) = None
    expired_temporary_section_temporal_events_frame: (
        tuple[TemporalEvent, ...] | None
    ) = None
    expired_temporary_section_temporal_selection_account: (
        TemporalEventSelectionAccount | None
    ) = None
    complete_section_replace_audit_refinement: (
        ObservedCompleteSectionReplaceAuditRefinement | None
    ) = None

    def __post_init__(self) -> None:
        if type(self.receipt) is not WriteReceipt:
            raise TypeError("receipt must be exactly WriteReceipt")
        if type(self.audit) is not ObservedWriteAudit:
            raise TypeError("audit must be exactly ObservedWriteAudit")
        if type(self.boundary_account) is not FiMutationBoundaryAccount:
            raise TypeError(
                "boundary_account must be exactly FiMutationBoundaryAccount"
            )
        if (self.full_tree_before is None) != (
            self.full_tree_after is None
        ):
            raise ValueError(
                "full-tree before/after evidence must travel together"
            )
        if self.full_tree_before is not None and (
            type(self.full_tree_before) is not IRNode
            or type(self.full_tree_after) is not IRNode
        ):
            raise TypeError(
                "full-tree before/after evidence must use exact IRNode values"
            )
        if (
            self.expired_temporary_section_insert_proof is not None
            and type(self.expired_temporary_section_insert_proof)
            is not FiExpiredTemporarySectionInsertProof
        ):
            raise TypeError(
                "expired temporary section proof must use its exact carrier"
            )
        temporal_frames = (
            self.expired_temporary_section_temporal_events_frame,
            self.expired_temporary_section_temporal_selection_account,
        )
        if self.expired_temporary_section_insert_proof is None:
            if any(frame is not None for frame in temporal_frames):
                raise ValueError(
                    "expired temporary section temporal frames require their proof"
                )
        elif any(frame is None for frame in temporal_frames):
            raise ValueError(
                "expired temporary section proof requires temporal authority frames"
            )
        elif type(self.expired_temporary_section_temporal_selection_account) is not TemporalEventSelectionAccount:
            raise TypeError(
                "expired temporary section temporal selection must use its exact carrier"
            )
        if (
            self.complete_section_replace_audit_refinement is not None
            and type(self.complete_section_replace_audit_refinement)
            is not ObservedCompleteSectionReplaceAuditRefinement
        ):
            raise TypeError(
                "complete-section audit refinement must use its exact carrier"
            )
        if self.receipt.op_id != self.audit.op_id:
            raise ValueError("landed receipt and audit must carry the same op_id")
        if self.audit.receipt_declared_paths != self.receipt.declared_footprint():
            raise ValueError(
                "landed audit must retain the exact receipt declared footprint"
            )
        paths = tuple(state.path for state in self.path_states)
        if (
            paths != self.receipt.declared_footprint()
            or len(paths) != len(set(paths))
        ):
            raise ValueError(
                "landed path states must exactly partition the receipt footprint"
            )
        for state in self.path_states:
            address = receipt_address_string(state.path)
            if address not in self.receipt.pre_hashes or address not in self.receipt.post_hashes:
                raise ValueError(
                    "landed path state is missing its receipt hash commitment"
                )
            expected_before = (
                ""
                if state.before_node is None
                else structural_subtree_hash(state.before_node)
            )
            expected_after = (
                ""
                if state.after_node is None
                else structural_subtree_hash(state.after_node)
            )
            if self.receipt.pre_hashes[address] != expected_before:
                raise ValueError(
                    "landed path state before-node disagrees with receipt"
                )
            if self.receipt.post_hashes[address] != expected_after:
                raise ValueError(
                    "landed path state after-node disagrees with receipt"
                )


@dataclass(frozen=True, slots=True)
class FiFailedApplyRecord:
    """Detached occurrence-local projection of the mutable legacy FailedOp."""

    amendment_id: str
    description: str
    reason: str
    target_section: str
    target_unit_kind: str
    target_chapter: str
    target_part: str
    target_subsection: str
    target_item: str
    reason_code: str
    target_statute_id: str

    def __post_init__(self) -> None:
        for field_name, value in (
            ("amendment_id", self.amendment_id),
            ("description", self.description),
            ("reason", self.reason),
            ("target_section", self.target_section),
            ("target_unit_kind", self.target_unit_kind),
            ("target_chapter", self.target_chapter),
            ("target_part", self.target_part),
            ("target_subsection", self.target_subsection),
            ("target_item", self.target_item),
            ("reason_code", self.reason_code),
            ("target_statute_id", self.target_statute_id),
        ):
            if type(value) is not str:
                raise TypeError(f"{field_name} must preserve an exact legacy string")
        if self.target_unit_kind not in {"section", "chapter", "part"}:
            raise ValueError("target_unit_kind is outside the explicit neutral scope")


@dataclass(frozen=True, slots=True)
class FiPromotionApplyOccurrence:
    """One terminal, member-bound FI apply invocation.

    ``state_identity_changed`` is only an occurrence-local routing fact.  The
    attrs-complete snapshots are the state commitments.  Even a clean landed
    pair remains input to a later independent verifier, never a proof here.
    """

    member_ordinal: int
    apply_sequence_ordinal: int
    execution_subject_root: str
    subject_leaf_hash: str
    resolver_binding_account_leaf_hash: str
    assessment: FiPreApplyOccupancyAssessment
    resolved_op: ResolvedOp
    operation_frame: FiAppliedOperationValidationFrame
    terminal_status: FiPromotionApplyTerminalStatus
    before_state: ImmutableIRStateSnapshot
    after_state: ImmutableIRStateSnapshot | None
    apply_audit: FiPromotionApplyAudit | None
    state_identity_changed: bool | None
    landed_write_evidence: FiLandedWriteEvidence | None
    failed_records: tuple[FiFailedApplyRecord, ...]
    findings: tuple[Finding, ...]
    mutation_events: tuple[MutationEvent, ...]
    migration_events: tuple[FiMigrationEventRecord, ...]
    prior_noop_proposition: FiRepealTargetAbsentIdempotentProposition | None = (
        field(init=False)
    )
    idempotent_no_write_observation: FiIdempotentNoWriteObserved | None = None
    exception_phase: FiPromotionApplyExceptionPhase | None = None
    exception_type: str = ""
    exception_diagnostic: str = ""
    projection_residuals: tuple[FiOccurrenceProjectionResidual, ...] = ()
    ordinary_subject_crosswalk: (
        "FiOrdinaryApplySubjectCrosswalk | None"
    ) = None

    phase: ClassVar[str] = "post_apply_occurrence"
    authorizes_mutation: ClassVar[bool] = False
    proves_occupancy_transition: ClassVar[bool] = False

    def __post_init__(self) -> None:
        proposition = (
            self.assessment.prior_noop_proposition
            if type(self.assessment) is FiPreApplyOccupancyNotApplicable
            else None
        )
        object.__setattr__(self, "prior_noop_proposition", proposition)
        if type(self.member_ordinal) is not int or self.member_ordinal < 0:
            raise TypeError("member_ordinal must be an exact non-negative int")
        if type(self.apply_sequence_ordinal) is not int or self.apply_sequence_ordinal < 0:
            raise TypeError("apply_sequence_ordinal must be an exact non-negative int")
        if type(self.assessment) not in {
            FiPreApplyOccupancyAssessed,
            FiPreApplyOccupancyNotApplicable,
            FiPreApplyOccupancyUnresolved,
        }:
            raise TypeError("assessment must be one exact FiPreApplyOccupancyAssessment arm")
        if type(self.resolved_op) is not ResolvedOp:
            raise TypeError("resolved_op must be exactly ResolvedOp")
        if type(self.operation_frame) is not FiAppliedOperationValidationFrame:
            raise TypeError(
                "operation_frame must be exactly FiAppliedOperationValidationFrame"
            )
        if (
            self.operation_frame.member_ordinal != self.member_ordinal
            or self.operation_frame.subject_leaf_hash != self.subject_leaf_hash
            or self.operation_frame.before_state_root
            != self.before_state.snapshot_root
        ):
            raise ValueError("operation_frame header disagrees with occurrence")
        if (
            self.assessment.member_ordinal != self.member_ordinal
            or self.assessment.apply_sequence_ordinal != self.apply_sequence_ordinal
            or self.assessment.execution_subject_root != self.execution_subject_root
            or self.assessment.subject_leaf_hash != self.subject_leaf_hash
            or self.assessment.resolver_binding_account_leaf_hash
            != self.resolver_binding_account_leaf_hash
        ):
            raise ValueError("assessment header disagrees with the apply occurrence")
        if type(self.terminal_status) is not FiPromotionApplyTerminalStatus:
            raise TypeError("terminal_status must be exactly FiPromotionApplyTerminalStatus")
        if type(self.before_state) is not ImmutableIRStateSnapshot:
            raise TypeError("before_state must be exactly ImmutableIRStateSnapshot")
        if self.before_state.recompute_root() != self.before_state.snapshot_root:
            raise ValueError("before_state cached identity is stale")
        for field_name, values, expected_type in (
            ("failed_records", self.failed_records, FiFailedApplyRecord),
            ("findings", self.findings, Finding),
            ("mutation_events", self.mutation_events, MutationEvent),
            ("migration_events", self.migration_events, FiMigrationEventRecord),
            (
                "projection_residuals",
                self.projection_residuals,
                FiOccurrenceProjectionResidual,
            ),
        ):
            if type(values) is not tuple or any(type(value) is not expected_type for value in values):
                raise TypeError(f"{field_name} must be an exact tuple of {expected_type.__name__}")
        for field_name, value in (
            ("subject_leaf_hash", self.subject_leaf_hash),
            ("execution_subject_root", self.execution_subject_root),
            (
                "resolver_binding_account_leaf_hash",
                self.resolver_binding_account_leaf_hash,
            ),
            ("exception_type", self.exception_type),
            ("exception_diagnostic", self.exception_diagnostic),
        ):
            if type(value) is not str or value != value.strip() or value != nfc(value):
                raise ValueError(f"{field_name} must be canonical NFC text")
        if (
            not is_content_hash(self.execution_subject_root)
            or not is_content_hash(self.subject_leaf_hash)
            or not is_content_hash(self.resolver_binding_account_leaf_hash)
        ):
            raise ValueError("occurrence member and resolver identities must be content hashes")
        crosswalk = self.ordinary_subject_crosswalk
        if crosswalk is not None:
            from lawvm.finland.ordinary_apply_subject_crosswalk import (
                FiOrdinaryApplySubjectCrosswalk,
            )

            if type(crosswalk) is not FiOrdinaryApplySubjectCrosswalk:
                raise TypeError(
                    "ordinary_subject_crosswalk must be exactly "
                    "FiOrdinaryApplySubjectCrosswalk or None"
                )
            if (
                not crosswalk.matches_resolved_op(self.resolved_op)
                or crosswalk.apply_subject_root != self.execution_subject_root
                or crosswalk.apply_subject_leaf_hash != self.subject_leaf_hash
                or crosswalk.before_state != self.before_state
            ):
                raise ValueError(
                    "ordinary subject crosswalk disagrees with occurrence apply facts"
                )

        def _assert_landed_evidence_state_link(
            evidence: FiLandedWriteEvidence,
        ) -> None:
            """Keep raw landed trees tied to the occurrence-owned snapshots."""

            before_tree = evidence.full_tree_before
            after_tree = evidence.full_tree_after
            if before_tree is None or after_tree is None:
                raise ValueError(
                    f"{FI_LANDED_EVIDENCE_STATE_LINK_RULE_ID}: landed evidence "
                    "must retain both full-tree state witnesses"
                )
            before_root = ImmutableIRStateSnapshot(
                exclusively_owned_root=before_tree
            ).snapshot_root
            after_root = ImmutableIRStateSnapshot(
                exclusively_owned_root=after_tree
            ).snapshot_root
            if before_root != self.before_state.snapshot_root:
                raise ValueError(
                    f"{FI_LANDED_EVIDENCE_STATE_LINK_RULE_ID}: landed evidence "
                    "before tree disagrees with occurrence before state"
                )
            if self.after_state is None or after_root != self.after_state.snapshot_root:
                raise ValueError(
                    f"{FI_LANDED_EVIDENCE_STATE_LINK_RULE_ID}: landed evidence "
                    "after tree disagrees with occurrence after state"
                )

        evidence = self.landed_write_evidence
        if evidence is not None:
            if type(evidence) is not FiLandedWriteEvidence:
                raise TypeError(
                    "landed_write_evidence must be exactly FiLandedWriteEvidence"
                )
            if self.terminal_status is not FiPromotionApplyTerminalStatus.APPLY_EXCEPTION:
                _assert_landed_evidence_state_link(evidence)
            elif self.after_state is not None:
                _assert_landed_evidence_state_link(evidence)
        if len(self.exception_diagnostic) > 400:
            raise ValueError("exception_diagnostic must be at most 400 characters")
        if proposition is not None and (
            type(proposition)
            is not FiRepealTargetAbsentIdempotentProposition
            or proposition.recompute_root() != proposition.proposition_root
            or proposition.execution_subject_root != self.execution_subject_root
            or proposition.member_ordinal != self.member_ordinal
            or proposition.apply_sequence_ordinal
            != self.apply_sequence_ordinal
            or proposition.subject_leaf_hash != self.subject_leaf_hash
            or proposition.subject_operation_commitment
            != self.operation_frame.closed_executable_operation_hash
            or proposition.legal_operation_projection_hash
            != self.operation_frame.legal_operation_projection_hash
            or proposition.resolver_binding_account_leaf_hash
            != self.resolver_binding_account_leaf_hash
            or proposition.before_state_root != self.before_state.snapshot_root
            or proposition.expected_after_state_root
            != self.before_state.snapshot_root
            or proposition.normalized_target_path
            != tuple(self.operation_frame.legal_operation.target.path)
        ):
            raise ValueError(
                "prior no-op proposition disagrees with occurrence pre-apply frame"
            )
        observation = self.idempotent_no_write_observation
        if observation is not None and type(
            observation
        ) is not FiIdempotentNoWriteObserved:
            raise TypeError(
                "idempotent_no_write_observation must be exact "
                "FiIdempotentNoWriteObserved or None"
            )
        if self.terminal_status is FiPromotionApplyTerminalStatus.APPLY_EXCEPTION:
            if observation is not None:
                raise ValueError(
                    "exception occurrence cannot carry an idempotent no-write "
                    "observation"
                )
            if type(self.exception_phase) is not FiPromotionApplyExceptionPhase:
                raise TypeError("exception occurrence requires an exact exception phase")
            if not self.exception_type or not self.exception_diagnostic:
                raise ValueError("exception occurrence has an incoherent terminal envelope")
            if self.apply_audit is not None:
                raise ValueError("exception occurrence cannot claim a terminal apply audit")
            if self.exception_phase is FiPromotionApplyExceptionPhase.PRE_RETURN:
                if (
                    self.after_state is not None
                    or self.state_identity_changed is not None
                    or self.landed_write_evidence is not None
                ):
                    raise ValueError("pre-return exception cannot claim landed state")
            elif self.after_state is None:
                if (
                    self.state_identity_changed is not None
                    or (
                        self.exception_phase
                        is not FiPromotionApplyExceptionPhase.OCCURRENCE_CAPTURE
                        and not any(
                            residual.source
                            is FiOccurrenceProjectionSource.AFTER_SNAPSHOT
                            for residual in self.projection_residuals
                        )
                    )
                ):
                    raise ValueError(
                        "landed exception may lack after snapshot only with typed residue"
                    )
            else:
                if type(self.after_state) is not ImmutableIRStateSnapshot:
                    raise TypeError("landed exception after_state must be an exact snapshot")
                if self.after_state.recompute_root() != self.after_state.snapshot_root:
                    raise ValueError("landed exception after_state cached identity is stale")
                if type(self.state_identity_changed) is not bool:
                    raise TypeError("landed exception requires state_identity_changed")
                if self.landed_write_evidence is not None and type(
                    self.landed_write_evidence
                ) is not FiLandedWriteEvidence:
                    raise TypeError("landed exception evidence has the wrong type")
            return
        if type(self.after_state) is not ImmutableIRStateSnapshot:
            raise TypeError("normal occurrence requires an exact after-state snapshot")
        if self.after_state.recompute_root() != self.after_state.snapshot_root:
            raise ValueError("after_state cached identity is stale")
        if type(self.apply_audit) is not FiPromotionApplyAudit:
            raise TypeError("normal occurrence requires an exact apply audit")
        if type(self.state_identity_changed) is not bool:
            raise TypeError("normal occurrence requires exact state_identity_changed")
        if self.apply_audit.disposition is not self.terminal_status:
            raise ValueError("apply audit disposition disagrees with terminal status")
        if self.exception_type or self.exception_diagnostic:
            raise ValueError("normal occurrence must not carry exception metadata")
        if self.exception_phase is not None:
            raise ValueError("normal occurrence must not carry an exception phase")
        evidence = self.landed_write_evidence
        if self.state_identity_changed:
            if type(evidence) is not FiLandedWriteEvidence:
                raise ValueError("a changed normal return requires its exact landed pair")
            if evidence.receipt.op_id != self.apply_audit.op_id:
                raise ValueError("landed evidence op_id disagrees with the apply audit")
        elif evidence is not None:
            raise ValueError("an unchanged normal return must not carry landed evidence")
        if (
            self.terminal_status is FiPromotionApplyTerminalStatus.NO_APPLY_PASS
            and self.state_identity_changed
        ):
            raise ValueError("NO_APPLY_PASS cannot claim a changed state")
        if observation is not None and (
            self.terminal_status
            is not FiPromotionApplyTerminalStatus.NO_APPLY_PASS
            or observation.member_ordinal != self.member_ordinal
            or observation.subject_leaf_hash != self.subject_leaf_hash
            or observation.subject_operation_commitment
            != self.operation_frame.closed_executable_operation_hash
            or observation.legal_operation_projection_hash
            != self.operation_frame.legal_operation_projection_hash
            or observation.resolver_binding_account_leaf_hash
            != self.resolver_binding_account_leaf_hash
            or proposition is None
            or observation.prior_noop_proposition_root
            != proposition.proposition_root
            or observation.before_state_root != self.before_state.snapshot_root
            or observation.after_state_root != self.after_state.snapshot_root
        ):
            raise ValueError(
                "idempotent no-write observation disagrees with occurrence frame"
            )


@dataclass(frozen=True, slots=True)
class FiPromotionApplyTerminalResidual:
    """Minimal terminal owner when rich occurrence projection itself fails."""

    member_ordinal: int
    apply_sequence_ordinal: int
    execution_subject_root: str
    subject_leaf_hash: str
    assessment: FiPreApplyOccupancyAssessment
    before_state: ImmutableIRStateSnapshot
    failure_phase: FiPromotionApplyExceptionPhase
    exception_type: str
    exception_diagnostic: str
    original_terminal_phase: FiPromotionApplyExceptionPhase | None = None
    original_exception_type: str = ""
    original_exception_diagnostic: str = ""
    ordinary_subject_crosswalk: (
        "FiOrdinaryApplySubjectCrosswalk | None"
    ) = None

    authorizes_mutation: ClassVar[bool] = False
    proves_occupancy_transition: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.member_ordinal) is not int or self.member_ordinal < 0:
            raise TypeError("member_ordinal must be an exact non-negative int")
        if (
            type(self.apply_sequence_ordinal) is not int
            or self.apply_sequence_ordinal < 0
        ):
            raise TypeError("apply_sequence_ordinal must be an exact non-negative int")
        if (
            self.assessment.member_ordinal != self.member_ordinal
            or self.assessment.apply_sequence_ordinal != self.apply_sequence_ordinal
            or self.assessment.execution_subject_root != self.execution_subject_root
            or self.assessment.subject_leaf_hash != self.subject_leaf_hash
        ):
            raise ValueError("terminal residual header disagrees with assessment")
        if not is_content_hash(self.execution_subject_root) or not is_content_hash(
            self.subject_leaf_hash
        ):
            raise ValueError("terminal residual roots must be content hashes")
        crosswalk = self.ordinary_subject_crosswalk
        if crosswalk is not None:
            from lawvm.finland.ordinary_apply_subject_crosswalk import (
                FiOrdinaryApplySubjectCrosswalk,
            )

            if type(crosswalk) is not FiOrdinaryApplySubjectCrosswalk:
                raise TypeError(
                    "ordinary_subject_crosswalk must be exactly "
                    "FiOrdinaryApplySubjectCrosswalk or None"
                )
            if (
                crosswalk.apply_subject_root != self.execution_subject_root
                or crosswalk.apply_subject_leaf_hash != self.subject_leaf_hash
                or crosswalk.before_state != self.before_state
            ):
                raise ValueError(
                    "ordinary subject crosswalk disagrees with terminal residual"
                )
        if type(self.before_state) is not ImmutableIRStateSnapshot:
            raise TypeError("before_state must be exactly ImmutableIRStateSnapshot")
        if type(self.failure_phase) is not FiPromotionApplyExceptionPhase:
            raise TypeError("failure_phase must be exact FiPromotionApplyExceptionPhase")
        if self.failure_phase is not FiPromotionApplyExceptionPhase.OCCURRENCE_CAPTURE:
            raise ValueError("terminal residual always owns an occurrence-capture failure")
        for field_name, value in (
            ("exception_type", self.exception_type),
            ("exception_diagnostic", self.exception_diagnostic),
        ):
            if (
                type(value) is not str
                or not value
                or value != value.strip()
                or value != nfc(value)
                or len(value) > 400
            ):
                raise ValueError(f"{field_name} must be bounded canonical NFC text")
        if self.original_terminal_phase is None:
            if self.original_exception_type or self.original_exception_diagnostic:
                raise ValueError("original exception metadata requires its terminal phase")
        else:
            if type(self.original_terminal_phase) is not FiPromotionApplyExceptionPhase:
                raise TypeError("original terminal phase has the wrong type")
            for field_name, value in (
                ("original_exception_type", self.original_exception_type),
                ("original_exception_diagnostic", self.original_exception_diagnostic),
            ):
                if (
                    type(value) is not str
                    or not value
                    or value != value.strip()
                    or value != nfc(value)
                    or len(value) > 400
                ):
                    raise ValueError(
                        f"{field_name} must be bounded canonical NFC text"
                    )


__all__ = [
    "FiAppliedOperationValidationFrame",
    "FiMigrationEventRecord",
    "FiMigrationWitnessDisposition",
    "FiMigrationWitnessRecord",
    "FiOccurrenceProjectionResidual",
    "FiOccurrenceProjectionSource",
    "FiFailedApplyRecord",
    "FiExpiredTemporarySectionInsertProof",
    "FiLandedPathState",
    "FiLandedWriteEvidence",
    "FI_LANDED_EVIDENCE_STATE_LINK_RULE_ID",
    "FI_EXPIRED_TEMPORARY_SECTION_INSERT_PROOF_RULE_ID",
    "FiPromotionApplyAudit",
    "FiPromotionApplyExceptionPhase",
    "FiPromotionApplyOccurrence",
    "FiPromotionApplyTerminalResidual",
    "FiPromotionApplyTerminalStatus",
    "capture_fi_migration_event",
]
