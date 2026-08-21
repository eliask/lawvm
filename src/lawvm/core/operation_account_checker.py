"""Independent checking for the internal neutral operation account.

The producer-side account in :mod:`lawvm.core.operation_account` composes
apply receipts and audits.  This module is a deliberately separate read-only
checker: it reconstructs the account commitment from the typed operation,
outcome, footprints, receipt, audit, lineage ids, and residual codes instead
of trusting the producer's root or a caller-provided ``verified`` flag.

The checker is intentionally narrow.  It qualifies only whole-node
``replace``, ``insert``, and ``repeal`` families; every other action remains a
typed unsupported result.  A verified result is evidence for a future
phase-local admission owner, never replay authority or a portable capability.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Literal, final

from lawvm.core.ir import LegalOperation
from lawvm.core.mutation_boundary import path_has_prefix, paths_related
from lawvm.core.operation_account import (
    AccountResidualCode,
    DeclaredFootprint,
    FootprintComparison,
    FootprintComparisonStatus,
    NeutralTransitionAccount,
    ObservedFootprint,
    compare_footprints,
)
from lawvm.core.operation_calculus import (
    NoOpRecord,
    OperationOutcomeDisposition,
    OperationIdentityProjection,
    OperationOutcome,
    OperationOutcomeResidual,
    OperationOutcomeSubtype,
    project_operation_identity,
)
from lawvm.core.operation_closure import OperationFamily, operation_family
from lawvm.core.mutation_boundary import TreePath, TreePaths, validate_tree_path
from lawvm.core.semantic_types import FacetKind
from lawvm.core.statute_tree_paths import rooted_operation_for_statute_audit
from lawvm.substrate.canonical_json import JsonValue, semantic_hash

OPERATION_ACCOUNT_CHECKER_PROTOCOL = "lawvm.operation_account_checker.internal.v1"
OPERATION_ACCOUNT_CHECKER_ID = "lawvm.core.operation_account_checker"
OPERATION_OBSERVATION_SNAPSHOT_PROTOCOL = (
    "lawvm.operation_account_observation_snapshot.internal.v1"
)
OPERATION_OBSERVATION_PATH_FRAME_RULE_ID = (
    "core.operation_observation.path_frame.statute_rooted.v1"
)


# The independent checker qualifies only the three whole-node families whose
# observation/receipt relation is owned here.  Use the canonical family
# classifier rather than the surface ``StructuralAction`` alone: a
# ``REPLACE`` carrying ``TextPatchSpec`` is the distinct ``PATCH_TEXT`` family
# at the closure waist and must remain unsupported until it has its own exact
# physical observation owner.
_QUALIFIED_OPERATION_FAMILIES = frozenset(
    {
        OperationFamily.REPLACE_NODE,
        OperationFamily.INSERT_NODE,
        OperationFamily.REPEAL_NODE,
    }
)


class OperationAccountCheckStatus(StrEnum):
    VERIFIED = "verified"
    REJECTED = "rejected"
    UNSUPPORTED = "unsupported"
    UNCHECKABLE = "uncheckable"


class OperationAccountCheckCode(StrEnum):
    INPUT_TYPE_INVALID = "input_type_invalid"
    ACTION_UNSUPPORTED = "action_unsupported"
    TARGET_FACET_UNSUPPORTED = "target_facet_unsupported"
    IDENTITY_UNRESOLVED = "identity_unresolved"
    IDENTITY_MISMATCH = "identity_mismatch"
    OUTCOME_IDENTITY_MISMATCH = "outcome_identity_mismatch"
    ACCOUNT_ROOT_MISMATCH = "account_root_mismatch"
    FOOTPRINT_RECONSTRUCTION_MISMATCH = "footprint_reconstruction_mismatch"
    FOOTPRINT_UNCHECKABLE = "footprint_uncheckable"
    OBSERVATION_SOURCE_UNINDEPENDENT = "observation_source_unindependent"
    RECEIPT_REQUIRED = "receipt_required"
    RECEIPT_FORBIDDEN = "receipt_forbidden"
    RECEIPT_BINDING_MISMATCH = "receipt_binding_mismatch"
    AUDIT_MISSING = "audit_missing"
    AUDIT_INCONSISTENT = "audit_inconsistent"
    AUDIT_VIOLATION = "audit_violation"
    OUTCOME_RESIDUAL = "outcome_residual"
    OUTCOME_ACCOUNTING_MISMATCH = "outcome_accounting_mismatch"
    NOOP_WITNESS_MISSING = "noop_witness_missing"
    REJECTED_RESIDUAL_MISSING = "rejected_residual_missing"
    LINEAGE_UNACCOUNTED = "lineage_unaccounted"
    OBSERVATION_DISPOSITION_UNRESOLVED = "observation_disposition_unresolved"
    OBSERVATION_SNAPSHOT_INCOMPLETE = "observation_snapshot_incomplete"
    OBSERVATION_STATE_HEAD_INVALID = "observation_state_head_invalid"
    OBSERVATION_STATE_HEAD_MISMATCH = "observation_state_head_mismatch"
    OBSERVATION_NOOP_CONTRADICTION = "observation_noop_contradiction"
    OBSERVATION_SUBTYPE_MISMATCH = "observation_subtype_mismatch"
    OBSERVATION_PATH_FRAME_MISMATCH = "observation_path_frame_mismatch"


class ObservationPathFrameKind(StrEnum):
    """Coordinate frame used by an independent structural observation."""

    OPERATION_RELATIVE = "operation_relative"
    IR_STATUTE_ROOTED = "ir_statute_rooted"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ObservationPathFrame:
    """Typed path-frame adapter for the checker-owned footprint projection.

    Legal operation addresses remain relative to their frontend root.  The
    ``IRStatute`` tree diff, however, is intentionally rooted in the
    ``lawvm_root:<compartment>`` evidence frame.  This carrier records that
    exact coordinate conversion; it is not a forgiving path-prefix search and
    it cannot be selected by a caller independently of the operation subject.
    """

    kind: ObservationPathFrameKind = ObservationPathFrameKind.OPERATION_RELATIVE
    root: str | None = None

    replay_authorized: ClassVar[bool] = False

    @classmethod
    def operation_relative(cls) -> "ObservationPathFrame":  # pep649-forward-ref: runtime-name / icontract
        return cls()

    @classmethod
    def ir_statute_rooted(cls, root: str | None) -> "ObservationPathFrame":  # pep649-forward-ref: runtime-name / icontract
        return cls(kind=ObservationPathFrameKind.IR_STATUTE_ROOTED, root=root)

    def __post_init__(self) -> None:
        if type(self.kind) is not ObservationPathFrameKind:
            raise TypeError("observation path frame kind must be closed")
        if self.kind is ObservationPathFrameKind.OPERATION_RELATIVE:
            if self.root is not None:
                raise ValueError("operation-relative frame cannot carry a root")
            return
        if type(self.root) is not str or not self.root.strip():
            raise ValueError("IRStatute-rooted frame requires a non-empty root")
        if self.root == "forest":
            raise ValueError("IRStatute forest is not a compartment path frame")

    def footprint_operation(self, operation: LegalOperation) -> LegalOperation | None:
        """Project exactly one operation into the observation footprint frame."""

        if type(operation) is not LegalOperation:
            raise TypeError("operation must be exactly LegalOperation")
        if self.kind is ObservationPathFrameKind.OPERATION_RELATIVE:
            return operation
        if operation.target.special == "whole_act":
            return rooted_operation_for_statute_audit(operation)
        operation_root = operation.target.root or "body"
        if operation_root != self.root:
            return None
        if operation.destination is not None:
            destination_root = operation.destination.root or "body"
            if destination_root != self.root:
                return None
        return rooted_operation_for_statute_audit(operation)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationObservationSnapshot:
    """Primitive actual-transition observations for the narrow checker.

    This is deliberately not an account or an apply result.  ``observed_paths``
    and state heads must come from a separately owned before/after observation;
    ``receipt_*`` fields are optional producer claims that the checker compares
    against that observation.  No root, ``verified`` bit, or replay capability
    is accepted here.

    The snapshot is intentionally bounded to exact tree-diff observations.  A
    char-span source is retained as a typed unsupported observation so it cannot
    be mistaken for a whole-node structural proof.
    """

    observed_paths: TreePaths
    before_state_head: str
    after_state_head: str
    source: Literal["tree_diff", "char_span"] = "tree_diff"
    complete: bool = True
    receipt_op_id: str | None = None
    receipt_paths: TreePaths = ()
    audit_status: Literal["not_provided", "clean", "qualified", "violation"] = (
        "not_provided"
    )
    no_op_record: NoOpRecord | None = None
    outcome_residuals: tuple[OperationOutcomeResidual, ...] = ()
    outcome_subtype: OperationOutcomeSubtype | None = None
    lineage_event_ids: tuple[str, ...] = ()
    path_frame: ObservationPathFrame = field(
        default_factory=ObservationPathFrame.operation_relative
    )
    protocol_id: str = OPERATION_OBSERVATION_SNAPSHOT_PROTOCOL

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _validate_snapshot_paths(self.observed_paths, field_name="observed_paths")
        _validate_snapshot_paths(self.receipt_paths, field_name="receipt_paths")
        for field_name, value in (
            ("before_state_head", self.before_state_head),
            ("after_state_head", self.after_state_head),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        if self.source not in {"tree_diff", "char_span"}:
            raise ValueError("observation snapshot source is not supported")
        if type(self.complete) is not bool:
            raise TypeError("observation snapshot complete must be bool")
        if self.receipt_op_id is not None and (
            type(self.receipt_op_id) is not str or not self.receipt_op_id.strip()
        ):
            raise ValueError("receipt_op_id must be non-empty text or None")
        if self.receipt_op_id is None and self.receipt_paths:
            raise ValueError("receipt paths require a bound receipt operation id")
        if self.audit_status not in {"not_provided", "clean", "qualified", "violation"}:
            raise ValueError("audit_status is not supported")
        if self.no_op_record is not None and type(self.no_op_record) is not NoOpRecord:
            raise TypeError("no_op_record must be NoOpRecord or None")
        if type(self.outcome_residuals) is not tuple or any(
            type(value) is not OperationOutcomeResidual
            for value in self.outcome_residuals
        ):
            raise TypeError("outcome_residuals must contain OperationOutcomeResidual")
        if self.outcome_subtype is not None and type(self.outcome_subtype) is not OperationOutcomeSubtype:
            raise TypeError("outcome_subtype must be OperationOutcomeSubtype or None")
        if type(self.lineage_event_ids) is not tuple or any(
            type(value) is not str or not value.strip() for value in self.lineage_event_ids
        ):
            raise TypeError("lineage_event_ids must contain non-empty strings")
        if type(self.path_frame) is not ObservationPathFrame:
            raise TypeError("path_frame must be ObservationPathFrame")
        if type(self.protocol_id) is not str or self.protocol_id != OPERATION_OBSERVATION_SNAPSHOT_PROTOCOL:
            raise ValueError("observation snapshot protocol is not caller-selectable")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationObservationCheckInput:
    """Operation plus independent observations and an optional comparison root."""

    operation: LegalOperation
    observation: OperationObservationSnapshot
    supplied_account_root: str | None = None
    protocol_id: str = OPERATION_OBSERVATION_SNAPSHOT_PROTOCOL

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.operation) is not LegalOperation:
            raise TypeError("OperationObservationCheckInput.operation must be LegalOperation")
        if type(self.observation) is not OperationObservationSnapshot:
            raise TypeError(
                "OperationObservationCheckInput.observation must be OperationObservationSnapshot"
            )
        if self.supplied_account_root is not None and (
            type(self.supplied_account_root) is not str or not self.supplied_account_root.strip()
        ):
            raise TypeError("supplied_account_root must be non-empty str or None")
        if type(self.protocol_id) is not str or self.protocol_id != OPERATION_OBSERVATION_SNAPSHOT_PROTOCOL:
            raise ValueError("observation checker protocol is not caller-selectable")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationAccountCheckResidual:
    code: OperationAccountCheckCode
    detail: str
    blocking: bool = True

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not OperationAccountCheckCode:
            raise TypeError("operation-account residual code must be closed")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("operation-account residual detail must be non-empty")
        if type(self.blocking) is not bool:
            raise TypeError("operation-account residual blocking must be bool")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationAccountCheckInput:
    """Exact typed subject supplied to the independent checker."""

    operation: LegalOperation
    account: NeutralTransitionAccount
    protocol_id: str = OPERATION_ACCOUNT_CHECKER_PROTOCOL

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.operation) is not LegalOperation:
            raise TypeError("OperationAccountCheckInput.operation must be LegalOperation")
        if type(self.account) is not NeutralTransitionAccount:
            raise TypeError(
                "OperationAccountCheckInput.account must be NeutralTransitionAccount"
            )
        if type(self.protocol_id) is not str or self.protocol_id != OPERATION_ACCOUNT_CHECKER_PROTOCOL:
            raise ValueError("operation-account checker protocol is not caller-selectable")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationAccountCheckResult:
    status: OperationAccountCheckStatus
    effect_id: str
    occurrence_id: str | None
    expected_account_root: str | None
    supplied_account_root: str | None
    residuals: tuple[OperationAccountCheckResidual, ...]
    checker_id: str = OPERATION_ACCOUNT_CHECKER_ID
    protocol_id: str = OPERATION_ACCOUNT_CHECKER_PROTOCOL

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.status) is not OperationAccountCheckStatus:
            raise TypeError("operation-account status must be closed")
        if type(self.residuals) is not tuple or any(
            type(value) is not OperationAccountCheckResidual for value in self.residuals
        ):
            raise TypeError("residuals must contain OperationAccountCheckResidual")
        unresolved_identity = any(
            value.code is OperationAccountCheckCode.IDENTITY_UNRESOLVED
            for value in self.residuals
        )
        for field_name, value in (
            ("effect_id", self.effect_id),
            ("checker_id", self.checker_id),
            ("protocol_id", self.protocol_id),
        ):
            if type(value) is not str:
                raise ValueError(f"{field_name} must be non-empty text")
            if not value.strip() and not (
                field_name == "effect_id" and value == "" and unresolved_identity
            ):
                raise ValueError(f"{field_name} must be non-empty text")
        if self.protocol_id != OPERATION_ACCOUNT_CHECKER_PROTOCOL:
            raise ValueError("operation-account protocol cannot be caller-selected")
        if self.occurrence_id is not None and type(self.occurrence_id) is not str:
            raise TypeError("occurrence_id must be str or None")
        for field_name, value in (
            ("expected_account_root", self.expected_account_root),
            ("supplied_account_root", self.supplied_account_root),
        ):
            if value is not None and (type(value) is not str or not value.strip()):
                raise TypeError(f"{field_name} must be non-empty str or None")

    @property
    def verified(self) -> bool:
        return self.status is OperationAccountCheckStatus.VERIFIED


def _path_projection(paths: tuple[tuple[tuple[str, str], ...], ...]) -> list[JsonValue]:
    return [
        [[kind, label] for kind, label in path]
        for path in paths
    ]


def _validate_snapshot_paths(paths: TreePaths, *, field_name: str) -> None:
    if type(paths) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple[TreePath, ...]")
    seen: set[TreePath] = set()
    for index, path in enumerate(paths):
        if type(path) is not tuple:
            raise TypeError(f"{field_name}[{index}] must be exactly tuple")
        issues = validate_tree_path(path, field_name=f"{field_name}[{index}]")
        if issues:
            raise ValueError("; ".join(issues))
        if path in seen:
            raise ValueError(f"{field_name}[{index}] duplicates an earlier path")
        seen.add(path)


def _is_canonical_state_head(value: str) -> bool:
    """Return whether a supplied observation head has the canonical hash shape.

    Apply-owned structural observations derive heads with ``semantic_hash``.
    The independent checker must not let a caller replace that typed boundary
    with an arbitrary label: doing so would make the account root depend on an
    unbound representation while still presenting a state-head field.
    """

    return (
        type(value) is str
        and len(value) == 71
        and value.startswith("sha256:")
        and all(character in "0123456789abcdef" for character in value[7:])
    )


def _observation_disposition(
    observation: OperationObservationSnapshot,
) -> OperationOutcomeDisposition | None:
    if observation.observed_paths:
        return OperationOutcomeDisposition.APPLIED
    if observation.no_op_record is not None:
        return OperationOutcomeDisposition.DECLARED_NOOP
    if observation.outcome_residuals:
        return OperationOutcomeDisposition.REJECTED
    return None


def _observation_subtype(
    observation: OperationObservationSnapshot,
    disposition: OperationOutcomeDisposition,
) -> OperationOutcomeSubtype:
    if observation.outcome_subtype is not None:
        return observation.outcome_subtype
    if disposition is OperationOutcomeDisposition.APPLIED:
        return OperationOutcomeSubtype.LANDED
    if disposition is OperationOutcomeDisposition.DECLARED_NOOP:
        return OperationOutcomeSubtype.DECLARED_NOOP
    return OperationOutcomeSubtype.UNCHECKABLE


def _subtype_matches_disposition(
    disposition: OperationOutcomeDisposition,
    subtype: OperationOutcomeSubtype,
) -> bool:
    if disposition is OperationOutcomeDisposition.APPLIED:
        return subtype in {
            OperationOutcomeSubtype.LANDED,
            OperationOutcomeSubtype.RECOVERY_REWRITTEN,
        }
    if disposition is OperationOutcomeDisposition.DECLARED_NOOP:
        return subtype is OperationOutcomeSubtype.DECLARED_NOOP
    return subtype in {
        OperationOutcomeSubtype.SKIPPED,
        OperationOutcomeSubtype.FAILED_CANDIDATE_WRITE,
        OperationOutcomeSubtype.INVARIANT_REJECTED,
        OperationOutcomeSubtype.UNCHECKABLE,
    }


def _observation_outcome(
    operation: LegalOperation,
    identity: OperationIdentityProjection,
    observation: OperationObservationSnapshot,
    disposition: OperationOutcomeDisposition,
) -> OperationOutcome:
    """Build an outcome from primitive observations, not a producer outcome."""

    subtype = _observation_subtype(observation, disposition)
    # The independent checker reports a supplied subtype mismatch as a typed
    # residual above.  Keep that lane reportable while still constructing a
    # matrix-valid outcome carrier for account-root reconstruction; otherwise
    # a malformed observation would escape conservation as a constructor
    # exception.
    if not _subtype_matches_disposition(disposition, subtype):
        subtype = {
            OperationOutcomeDisposition.APPLIED: OperationOutcomeSubtype.LANDED,
            OperationOutcomeDisposition.DECLARED_NOOP: OperationOutcomeSubtype.DECLARED_NOOP,
            OperationOutcomeDisposition.REJECTED: OperationOutcomeSubtype.UNCHECKABLE,
        }[disposition]

    return OperationOutcome(
        disposition=disposition,
        subtype=subtype,
        operation_identity=identity,
        target=operation.target,
        before_state_head=observation.before_state_head,
        after_state_head=observation.after_state_head,
        no_op_record=(
            observation.no_op_record
            if disposition is OperationOutcomeDisposition.DECLARED_NOOP
            else None
        ),
        residuals=observation.outcome_residuals,
        receipt_present=observation.receipt_op_id is not None,
    )


def _observation_audit_status(
    observation: OperationObservationSnapshot,
) -> tuple[str, bool]:
    """Return the supplied audit lane and whether its path claim is coherent."""

    if observation.audit_status == "not_provided":
        return "not_provided", True
    if observation.receipt_op_id is None:
        return observation.audit_status, False
    paths_match = observation.receipt_paths == observation.observed_paths
    expected = "clean" if paths_match else "violation"
    if observation.audit_status == "qualified":
        # Qualified audits are reserved for a named recovery relation.  This
        # bounded snapshot has no such independent rule carrier.
        return expected, False
    return expected, observation.audit_status == expected


def _observation_account_residual_codes(
    *,
    declared: DeclaredFootprint,
    observed: ObservedFootprint,
    unexplained_paths: TreePaths,
    unobserved_paths: TreePaths,
    outcome: OperationOutcome,
    observation: OperationObservationSnapshot,
) -> tuple[str, ...]:
    """Reconstruct producer residual *codes* from primitive observations."""

    codes: list[str] = []
    if outcome.disposition is OperationOutcomeDisposition.DECLARED_NOOP:
        if outcome.no_op_record is None:
            codes.append(str(AccountResidualCode.NOOP_RECORD_MISSING))
    elif outcome.disposition is OperationOutcomeDisposition.REJECTED:
        if not outcome.residuals:
            codes.append(str(AccountResidualCode.REJECTED_RESIDUAL_MISSING))
    codes.extend(
        f"{AccountResidualCode.OUTCOME_RESIDUAL_PRESENT}:{value.code}"
        for value in outcome.residuals
    )
    if not declared.complete:
        codes.append(str(AccountResidualCode.DECLARED_FOOTPRINT_INCOMPLETE))
    if not observed.complete:
        codes.append(str(AccountResidualCode.OBSERVED_FOOTPRINT_INCOMPLETE))
    if unexplained_paths:
        codes.append(str(AccountResidualCode.OBSERVED_OUTSIDE_DECLARED))
    if unobserved_paths:
        codes.append(str(AccountResidualCode.EXPECTED_PATH_UNOBSERVED))
    if outcome.disposition is OperationOutcomeDisposition.APPLIED:
        if not observed.changed_paths:
            codes.append(str(AccountResidualCode.APPLIED_WITHOUT_OBSERVED_WRITE))
    elif observed.changed_paths:
        codes.append(str(AccountResidualCode.NON_APPLIED_WITH_OBSERVED_WRITE))
    if observation.receipt_op_id is not None:
        if observation.receipt_paths != observed.changed_paths:
            # Preserve one canonical receipt-vs-observation mismatch row; the
            # independent audit status remains available on the observation.
            codes.append(str(AccountResidualCode.RECEIPT_AUDIT_MISMATCH))
        if outcome.disposition is not OperationOutcomeDisposition.APPLIED:
            codes.append(str(AccountResidualCode.RECEIPT_WITHOUT_APPLIED_OUTCOME))
    if declared.migration_paths and not observation.lineage_event_ids:
        codes.append(str(AccountResidualCode.MIGRATION_LINEAGE_UNACCOUNTED))
    if (
        outcome.disposition
        in {
            OperationOutcomeDisposition.DECLARED_NOOP,
            OperationOutcomeDisposition.REJECTED,
        }
        and observation.before_state_head != observation.after_state_head
    ):
        codes.append("observation_state_head_mismatch")
    return tuple(codes)


def _observation_account_projection(
    *,
    operation: LegalOperation,
    identity: OperationIdentityProjection,
    observation: OperationObservationSnapshot,
    declared: DeclaredFootprint,
    observed: ObservedFootprint,
    comparison: FootprintComparison,
    outcome: OperationOutcome,
    residual_codes: tuple[str, ...],
) -> dict[str, JsonValue]:
    """Project a neutral account body from independent observations."""

    receipt_present = observation.receipt_op_id is not None
    audit_status, _audit_coherent = _observation_audit_status(observation)
    return {
        "effect_id": identity.effect_id,
        "occurrence_id": identity.occurrence_id,
        "outcome": outcome.to_projection(),
        "declared_paths": _path_projection(declared.all_paths),
        "expected_paths": _path_projection(declared.expected_paths),
        "observed_paths": _path_projection(observed.changed_paths),
        "receipt_paths": (
            _path_projection(observation.receipt_paths) if receipt_present else []
        ),
        "receipt_observation": None,
        "footprint_status": comparison.status.value,
        "receipt_present": receipt_present,
        "audit_status": audit_status,
        "lineage_event_ids": list(observation.lineage_event_ids),
        "residual_codes": list(residual_codes),
        "replay_authorized": False,
    }


def _independent_account_projection(account: NeutralTransitionAccount) -> dict[str, JsonValue]:
    """Rebuild the neutral root body without calling the producer projection."""

    receipt = account.receipt
    audit = account.observed_audit
    body: dict[str, JsonValue] = {
        "effect_id": account.identity.effect_id,
        "occurrence_id": account.identity.occurrence_id,
        "outcome": account.outcome.to_projection(),
        "declared_paths": _path_projection(account.declared_footprint.all_paths),
        "expected_paths": _path_projection(account.declared_footprint.expected_paths),
        "observed_paths": _path_projection(account.observed_footprint.changed_paths),
        "receipt_paths": (
            _path_projection(account.receipt_footprint.changed_paths)
            if account.receipt_footprint is not None
            else []
        ),
        "receipt_observation": (
            account.receipt_observation.to_projection()
            if account.receipt_observation is not None
            else None
        ),
        "footprint_status": account.footprint_comparison.status.value,
        "receipt_present": receipt is not None,
        "audit_status": audit.audit_status if audit is not None else "not_provided",
        "lineage_event_ids": list(account.lineage_event_ids),
        "residual_codes": [str(value.code) for value in account.residuals],
        "replay_authorized": False,
    }
    return body


def _check_footprint(account: NeutralTransitionAccount) -> tuple[OperationAccountCheckResidual, ...]:
    declared = account.declared_footprint.all_paths
    observed = account.observed_footprint.changed_paths
    expected = account.declared_footprint.expected_paths
    unexplained = tuple(path for path in observed if not path_has_prefix(path, declared))
    unobserved = tuple(
        path
        for path in expected
        if not any(paths_related(path, observed_path) for observed_path in observed)
    )
    residuals: list[OperationAccountCheckResidual] = []
    comparison = account.footprint_comparison
    recomputed_status = (
        FootprintComparisonStatus.UNCHECKABLE
        if not account.declared_footprint.complete or not account.observed_footprint.complete
        else FootprintComparisonStatus.VIOLATED
        if unexplained or unobserved
        else FootprintComparisonStatus.PROVED
    )
    if (
        comparison.declared_paths != declared
        or comparison.expected_paths != expected
        or comparison.observed_paths != observed
        or comparison.unexplained_paths != unexplained
        or comparison.unobserved_paths != unobserved
        or comparison.status is not recomputed_status
    ):
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.FOOTPRINT_RECONSTRUCTION_MISMATCH,
                detail="stored footprint comparison differs from independently reconstructed paths",
            )
        )
    if recomputed_status is FootprintComparisonStatus.UNCHECKABLE:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.FOOTPRINT_UNCHECKABLE,
                detail="declared or observed footprint population is incomplete",
            )
        )
    return tuple(residuals)


def check_operation_observations(
    value: OperationObservationCheckInput,
) -> OperationAccountCheckResult:
    """Check one operation using an independently supplied actual snapshot.

    The checker derives the operation identity, declared footprint, outcome,
    footprint relation, residual-code list, and account root itself.  The only
    root accepted from the caller is an optional comparison value; it is never
    used as actual state.  This function is the bounded CO7 qualification seam
    for exact tree-diff whole-node operations.  It does not call a materializer
    or consume a ``NeutralTransitionAccount``.
    """

    if type(value) is not OperationObservationCheckInput:
        raise TypeError("value must be exactly OperationObservationCheckInput")
    operation = value.operation
    observation = value.observation
    residuals: list[OperationAccountCheckResidual] = []
    family = operation_family(operation)
    if family not in _QUALIFIED_OPERATION_FAMILIES:
        family_label = family.value if family is not None else operation.action.value
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.ACTION_UNSUPPORTED,
                detail=f"operation family {family_label!r} is outside the qualified whole-node profile",
            )
        )
    if (
        operation.target.special is not None
        and operation.target.special is not FacetKind.WHOLE_ACT
    ):
        # A host-node tree diff is not proof of an exact facet write.  Keep
        # this independent checker conservative until a facet-specific path,
        # occupancy, and receipt relation has a single canonical owner.
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.TARGET_FACET_UNSUPPORTED,
                detail="concrete typed facet is outside the qualified whole-node observation profile",
            )
        )
    if observation.source != "tree_diff":
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.OBSERVATION_SOURCE_UNINDEPENDENT,
                detail="only an independent tree-diff observation qualifies this whole-node profile",
            )
        )
    if not observation.complete:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.OBSERVATION_SNAPSHOT_INCOMPLETE,
                detail="the independently supplied changed-path population is incomplete",
            )
        )
    for field_name, state_head in (
        ("before_state_head", observation.before_state_head),
        ("after_state_head", observation.after_state_head),
    ):
        if not _is_canonical_state_head(state_head):
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.OBSERVATION_STATE_HEAD_INVALID,
                    detail=f"{field_name} is not a canonical semantic state head",
                )
            )
    identity = project_operation_identity(operation)
    if identity.residuals:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.IDENTITY_UNRESOLVED,
                detail="operation identity contains unresolved source/effect residuals",
            )
        )

    footprint_operation = observation.path_frame.footprint_operation(operation)
    if footprint_operation is None:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.OBSERVATION_PATH_FRAME_MISMATCH,
                detail="observation path frame does not match the operation compartment root",
            )
        )
        # Keep the account reconstruction deterministic even for a mismatched
        # frame.  The residual above blocks qualification; this fallback does
        # not broaden the declared region or repair the observation.
        footprint_operation = operation
    declared = DeclaredFootprint.from_operation(footprint_operation)
    observed = ObservedFootprint(
        changed_paths=observation.observed_paths,
        source=observation.source,
        complete=observation.complete,
    )
    comparison = compare_footprints(
        declared,
        observed,
        require_expected=bool(observation.observed_paths),
    )
    unexplained = tuple(
        path
        for path in observed.changed_paths
        if not path_has_prefix(path, declared.all_paths)
    )
    unobserved = tuple(
        path
        for path in declared.expected_paths
        if not any(paths_related(path, observed_path) for observed_path in observed.changed_paths)
    )
    if comparison.status is FootprintComparisonStatus.UNCHECKABLE:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.FOOTPRINT_UNCHECKABLE,
                detail="declared or observed footprint population is incomplete",
            )
        )
    if comparison.status is FootprintComparisonStatus.VIOLATED:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.FOOTPRINT_RECONSTRUCTION_MISMATCH,
                detail="independent changed paths do not satisfy the declared footprint",
            )
        )

    disposition = _observation_disposition(observation)
    if disposition is None:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.OBSERVATION_DISPOSITION_UNRESOLVED,
                detail="snapshot has neither changed paths, a typed no-op witness, nor a rejection residual",
            )
        )
        return OperationAccountCheckResult(
            status=(
                OperationAccountCheckStatus.UNSUPPORTED
                if any(
                    item.code
                    in {
                        OperationAccountCheckCode.ACTION_UNSUPPORTED,
                        OperationAccountCheckCode.TARGET_FACET_UNSUPPORTED,
                    }
                    for item in residuals
                )
                else OperationAccountCheckStatus.UNCHECKABLE
            ),
            effect_id=identity.effect_id,
            occurrence_id=identity.occurrence_id,
            expected_account_root=None,
            supplied_account_root=value.supplied_account_root,
            residuals=tuple(residuals),
            protocol_id=OPERATION_ACCOUNT_CHECKER_PROTOCOL,
        )
    subtype = _observation_subtype(observation, disposition)
    if not _subtype_matches_disposition(disposition, subtype):
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.OBSERVATION_SUBTYPE_MISMATCH,
                detail="observation subtype is incompatible with the disposition derived from actual paths",
            )
        )
    if observation.observed_paths and observation.no_op_record is not None:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.OBSERVATION_NOOP_CONTRADICTION,
                detail="actual changed paths cannot coexist with a declared no-op witness",
            )
        )
    if (
        disposition
        in {
            OperationOutcomeDisposition.DECLARED_NOOP,
            OperationOutcomeDisposition.REJECTED,
        }
        and observation.before_state_head != observation.after_state_head
    ):
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.OBSERVATION_STATE_HEAD_MISMATCH,
                detail="a no-write disposition must preserve the independently observed state head",
            )
        )
    if observation.receipt_op_id is not None:
        if observation.receipt_op_id != operation.op_id:
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.RECEIPT_BINDING_MISMATCH,
                    detail="receipt operation id is not bound to the operation subject",
                )
            )
    _audit_status, audit_coherent = _observation_audit_status(observation)
    if not audit_coherent:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.AUDIT_INCONSISTENT,
                detail="supplied audit status does not agree with the independently observed and receipt paths",
            )
        )
    elif observation.audit_status == "violation":
        # A truthful violation is still a failed qualification, not a clean
        # observation.  The checker must preserve the producer's blocking
        # receipt/audit residual instead of treating agreement on the word
        # ``violation`` as proof of the write.
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.AUDIT_VIOLATION,
                detail="independent receipt audit reports a path divergence",
            )
        )
    if disposition is OperationOutcomeDisposition.APPLIED:
        if not observation.observed_paths:
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.OUTCOME_ACCOUNTING_MISMATCH,
                    detail="applied disposition has no independently observed changed paths",
                )
            )
        if observation.receipt_op_id is None:
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.RECEIPT_REQUIRED,
                    detail="qualified applied operations require a landed receipt claim",
                )
            )
    elif disposition is OperationOutcomeDisposition.DECLARED_NOOP:
        if observation.receipt_op_id is not None:
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.RECEIPT_FORBIDDEN,
                    detail="declared no-op cannot carry a landed receipt claim",
                )
            )
    elif observation.receipt_op_id is not None:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.RECEIPT_FORBIDDEN,
                detail="rejected operation cannot carry a landed receipt claim",
            )
        )
    if observation.outcome_residuals and disposition is OperationOutcomeDisposition.APPLIED:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.OUTCOME_RESIDUAL,
                detail="applied observation carries residuals that prevent clean qualification",
            )
        )
    if declared.migration_paths and not observation.lineage_event_ids:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.LINEAGE_UNACCOUNTED,
                detail="declared migration paths lack independently supplied lineage ids",
            )
        )
    outcome = _observation_outcome(operation, identity, observation, disposition)
    residual_codes = _observation_account_residual_codes(
        declared=declared,
        observed=observed,
        unexplained_paths=unexplained,
        unobserved_paths=unobserved,
        outcome=outcome,
        observation=observation,
    )
    expected_root = semantic_hash(
        _observation_account_projection(
                operation=operation,
                identity=identity,
                observation=observation,
                declared=declared,
                observed=observed,
                comparison=comparison,
                outcome=outcome,
                residual_codes=residual_codes,
            )
    )
    if value.supplied_account_root is not None and value.supplied_account_root != expected_root:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.ACCOUNT_ROOT_MISMATCH,
                detail="supplied account root differs from the independently reconstructed account body",
            )
        )
    if residuals:
        status = (
            OperationAccountCheckStatus.UNSUPPORTED
            if any(
                item.code
                in {
                    OperationAccountCheckCode.ACTION_UNSUPPORTED,
                    OperationAccountCheckCode.TARGET_FACET_UNSUPPORTED,
                }
                for item in residuals
            )
            else OperationAccountCheckStatus.UNCHECKABLE
        )
    else:
        status = OperationAccountCheckStatus.VERIFIED
    return OperationAccountCheckResult(
        status=status,
        effect_id=identity.effect_id,
        occurrence_id=identity.occurrence_id,
        expected_account_root=expected_root,
        supplied_account_root=value.supplied_account_root,
        residuals=tuple(residuals),
        protocol_id=OPERATION_ACCOUNT_CHECKER_PROTOCOL,
    )


def check_operation_account(value: OperationAccountCheckInput) -> OperationAccountCheckResult:
    """Reconstruct and check one neutral operation account.

    No value named ``verified``, ``qualified``, ``replay_authorized``, or
    ``account_root`` from the caller controls the result.  The checker derives
    the identity, footprint relation, outcome obligations, and account root
    from the typed inputs and emits a non-authorizing report.
    """

    if type(value) is not OperationAccountCheckInput:
        raise TypeError("value must be exactly OperationAccountCheckInput")
    operation = value.operation
    account = value.account
    residuals: list[OperationAccountCheckResidual] = []
    family = operation_family(operation)
    if family not in _QUALIFIED_OPERATION_FAMILIES:
        family_label = family.value if family is not None else operation.action.value
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.ACTION_UNSUPPORTED,
                detail=f"operation family {family_label!r} is outside the qualified whole-node profile",
            )
        )

    identity: OperationIdentityProjection = project_operation_identity(operation)
    if identity.residuals:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.IDENTITY_UNRESOLVED,
                detail="operation identity contains unresolved source/effect residuals",
            )
        )
    if account.identity != identity:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.IDENTITY_MISMATCH,
                detail="account identity is not the deterministic identity of the operation",
            )
        )
    if account.outcome.operation_identity != account.identity:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.OUTCOME_IDENTITY_MISMATCH,
                detail="outcome identity is not bound to the account identity",
            )
        )

    residuals.extend(_check_footprint(account))
    if account.observed_footprint.source not in {"tree_diff", "observed_audit", "char_span"}:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.OBSERVATION_SOURCE_UNINDEPENDENT,
                detail="receipt-only observations cannot qualify as independent actual state evidence",
            )
        )

    outcome = account.outcome
    if outcome.disposition is OperationOutcomeDisposition.APPLIED:
        if not account.observed_footprint.changed_paths:
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.OUTCOME_ACCOUNTING_MISMATCH,
                    detail="applied outcome has no observed changed paths",
                )
            )
        if account.receipt is None:
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.RECEIPT_REQUIRED,
                    detail="qualified applied operations require a landed write receipt",
                )
            )
        elif account.receipt.op_id != operation.op_id:
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.RECEIPT_BINDING_MISMATCH,
                    detail="receipt op_id is not bound to the operation subject",
                )
            )
        if account.observed_audit is None and account.observed_footprint.source != "tree_diff":
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.AUDIT_MISSING,
                    detail="non-tree-diff applied observations require an observed-write audit",
                )
            )
    elif outcome.disposition is OperationOutcomeDisposition.DECLARED_NOOP:
        if account.observed_footprint.changed_paths:
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.OUTCOME_ACCOUNTING_MISMATCH,
                    detail="declared no-op carries observed changed paths",
                )
            )
        if outcome.no_op_record is None:
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.NOOP_WITNESS_MISSING,
                    detail="declared no-op lacks an explicit idempotence witness",
                )
            )
        if account.receipt is not None:
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.RECEIPT_FORBIDDEN,
                    detail="declared no-op cannot carry a landed receipt",
                )
            )
    else:
        if account.observed_footprint.changed_paths:
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.OUTCOME_ACCOUNTING_MISMATCH,
                    detail="rejected outcome carries observed changed paths",
                )
            )
        if account.receipt is not None:
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.RECEIPT_FORBIDDEN,
                    detail="rejected outcome cannot carry a landed receipt",
                )
            )
        if not outcome.residuals:
            residuals.append(
                OperationAccountCheckResidual(
                    code=OperationAccountCheckCode.REJECTED_RESIDUAL_MISSING,
                    detail="rejected outcome lacks a conserved residual",
                )
            )

    if outcome.residuals and outcome.disposition is OperationOutcomeDisposition.APPLIED:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.OUTCOME_RESIDUAL,
                detail="applied outcome carries residuals that prevent clean account qualification",
            )
        )
    if account.declared_footprint.migration_paths and not account.lineage_event_ids:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.LINEAGE_UNACCOUNTED,
                detail="declared migration paths lack lineage event ids",
            )
        )

    expected_root = semantic_hash(_independent_account_projection(account))
    supplied_root = account.account_root
    if expected_root != supplied_root:
        residuals.append(
            OperationAccountCheckResidual(
                code=OperationAccountCheckCode.ACCOUNT_ROOT_MISMATCH,
                detail="account root differs from the independently reconstructed account body",
            )
        )

    if residuals:
        # Unsupported is reserved for a family outside this checker.  For a
        # supported family with a missing proof/observation, preserve the
        # stronger distinction as uncheckable/rejected evidence.
        status = (
            OperationAccountCheckStatus.UNSUPPORTED
            if any(item.code is OperationAccountCheckCode.ACTION_UNSUPPORTED for item in residuals)
            else OperationAccountCheckStatus.UNCHECKABLE
        )
    else:
        status = OperationAccountCheckStatus.VERIFIED
    return OperationAccountCheckResult(
        status=status,
        effect_id=identity.effect_id,
        occurrence_id=identity.occurrence_id,
        expected_account_root=expected_root,
        supplied_account_root=supplied_root,
        residuals=tuple(residuals),
    )


def operation_account_claim_tcb_manifest():
    """Evidence-only TCB / common-cause account for this checker vs its producer.

    Imports the internal claim-TCB carrier so the ordinary checker module remains
    a production-reachable owner of the shared-canonicalizer common-cause edge.
    Never authorizes mutation.
    """

    from lawvm.core.claim_tcb import (
        ClaimTcbManifest,
        build_operation_account_claim_tcb_manifest,
    )

    manifest: ClaimTcbManifest = build_operation_account_claim_tcb_manifest()
    return manifest


__all__ = [
    "OPERATION_ACCOUNT_CHECKER_ID",
    "OPERATION_ACCOUNT_CHECKER_PROTOCOL",
    "OPERATION_OBSERVATION_PATH_FRAME_RULE_ID",
    "OPERATION_OBSERVATION_SNAPSHOT_PROTOCOL",
    "OperationAccountCheckCode",
    "OperationAccountCheckInput",
    "OperationAccountCheckResidual",
    "OperationAccountCheckResult",
    "OperationAccountCheckStatus",
    "ObservationPathFrame",
    "ObservationPathFrameKind",
    "OperationObservationCheckInput",
    "OperationObservationSnapshot",
    "check_operation_account",
    "check_operation_observations",
    "operation_account_claim_tcb_manifest",
]
