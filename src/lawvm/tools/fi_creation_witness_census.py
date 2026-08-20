"""Evidence-only census of FI structural INSERT apply occurrences.

The census consumes the occurrence-local apply evidence already emitted by the
FI apply boundary.  It does not resolve a target, replay an operation, infer
occupancy from a missing lookup, or mint an entity/incarnation identity.  Every
supplied occurrence is retained in the ordered account; non-INSERT occurrences
remain visible as out-of-scope residual rows rather than disappearing.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, cast
from collections.abc import Sequence

from lawvm.core.ir import IRNode
from lawvm.core.occupancy import OccupancyAction, OccupancyClass
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.tree_ops import resolve
from lawvm.finland.execution_subject_reconcile import FiClaimActionFamily
from lawvm.finland.promotion_apply_occurrence import (
    FiLandedPathState,
    FiPromotionApplyOccurrence,
    FiPromotionApplyTerminalStatus,
)
from lawvm.finland.promotion_occupancy import (
    FiPreApplyOccupancyAssessed,
    FiPreApplyOccupancyAssessmentReason,
    FiPreApplyOccupancyAssessmentStatus,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash, seq_root


FI_CREATION_CENSUS_SCHEMA = "lawvm.fi.creation_witness_census.v0"
FI_CREATION_CENSUS_RULE_ID = "audit.fi.apply_creation_candidate.v1"
FI_CREATION_CENSUS_NEUTRAL_WRAPPER_RULE_ID = (
    "fi.creation_witness_census.neutral_wrapper_path.v1"
)
FI_CREATION_CENSUS_ITEM_PARAGRAPH_RULE_ID = (
    "fi.creation_witness_census.item_paragraph_projection.v1"
)


class FiCreationCensusDisposition(StrEnum):
    """Closed disposition for one observed apply occurrence."""

    ELIGIBLE = "eligible"
    RESIDUAL = "residual"


class FiCreationCensusReason(StrEnum):
    """Named mechanical reasons an occurrence cannot be a creation witness."""

    ACTION_NOT_INSERT = "action_not_insert"
    ACTION_FRAME_MISMATCH = "action_frame_mismatch"
    TARGET_MISSING = "target_missing"
    PARENT_ABSENT = "parent_absent"
    TARGET_NOT_ABSENT = "target_not_absent"
    ASSESSMENT_MISSING = "assessment_missing"
    ASSESSMENT_NOT_ABSENT = "assessment_not_absent"
    ASSESSMENT_ACTION_MISMATCH = "assessment_action_mismatch"
    ASSESSMENT_NOT_COMPATIBLE = "assessment_not_compatible"
    TERMINAL_NOT_LANDED = "terminal_not_landed"
    STATE_NOT_CHANGED = "state_not_changed"
    LANDED_EVIDENCE_MISSING = "landed_evidence_missing"
    TARGET_EVIDENCE_MISMATCH = "target_evidence_mismatch"
    BEFORE_TARGET_NOT_ABSENT = "before_target_not_absent"
    AFTER_TARGET_NOT_SUBSTANTIVE = "after_target_not_substantive"
    RECEIPT_INCOMPLETE = "receipt_incomplete"
    CHANGED_PATH_OUTSIDE_TARGET = "changed_path_outside_target"
    FAILED_RECORD_PRESENT = "failed_record_present"
    PROJECTION_RESIDUAL_PRESENT = "projection_residual_present"
    BLOCKING_FINDING_PRESENT = "blocking_finding_present"
    MIGRATION_PRESENT = "migration_present"


def _path_projection(path: tuple[tuple[str, str], ...]) -> list[list[str]]:
    return [[kind, label] for kind, label in path]


def _optional_path_projection(
    path: tuple[tuple[str, str], ...] | None,
) -> list[list[str]] | None:
    return None if path is None else _path_projection(tuple(path))


def _finding_projection(finding: Finding) -> dict[str, JsonValue]:
    """Project finding identity without treating detail text as semantics."""

    return {
        "kind": finding.kind,
        "role": finding.role,
        "stage": finding.stage,
        "source_statute": finding.source_statute,
        "blocking": finding.blocking,
        "detail_root": leaf_hash(
            "fi.creation_witness_census.finding_detail",
            cast(JsonValue, dict(finding.detail)),
        ),
    }


def _occurrence_root(occurrence: FiPromotionApplyOccurrence) -> str:
    """Commit occurrence-local typed evidence, excluding producer display IDs."""

    operation = occurrence.operation_frame.legal_operation
    source = operation.source
    return leaf_hash(
        "fi.creation_witness_census.occurrence",
        {
            "member_ordinal": occurrence.member_ordinal,
            "apply_sequence_ordinal": occurrence.apply_sequence_ordinal,
            "execution_subject_root": occurrence.execution_subject_root,
            "subject_leaf_hash": occurrence.subject_leaf_hash,
            "resolver_binding_account_leaf_hash": (
                occurrence.resolver_binding_account_leaf_hash
            ),
            "closed_executable_operation_hash": (
                occurrence.operation_frame.closed_executable_operation_hash
            ),
            "legal_operation_projection_hash": (
                occurrence.operation_frame.legal_operation_projection_hash
            ),
            "action": operation.action.value,
            "target": _path_projection(tuple(operation.target.path)),
            "source_statute": "" if source is None else source.statute_id,
            "before_state_root": occurrence.before_state.snapshot_root,
            "after_state_root": (
                None
                if occurrence.after_state is None
                else occurrence.after_state.snapshot_root
            ),
            "terminal_status": occurrence.terminal_status.value,
            "state_identity_changed": occurrence.state_identity_changed,
        },
    )


def _is_declared_insert(occurrence: FiPromotionApplyOccurrence) -> bool:
    return occurrence.resolved_op.resolved_action_type.value == "INSERT"


def _target_path(occurrence: FiPromotionApplyOccurrence) -> tuple[tuple[str, str], ...]:
    return tuple(occurrence.operation_frame.legal_operation.target.path)


def _path_within(
    path: tuple[tuple[str, str], ...],
    target: tuple[tuple[str, str], ...],
) -> bool:
    """Check a receipt path against the typed operation boundary.

    FI's item INSERT lowering may materialize the item as a ``paragraph``
    child.  That is a producer-owned structural projection, not a licence to
    broaden the target: every preceding path step and the leaf label remain
    exact, and only the registered item/paragraph leaf pair is accepted.
    """

    if not target or len(path) < len(target) or path[: len(target) - 1] != target[: len(target) - 1]:
        return False
    target_kind, target_label = target[-1]
    path_kind, path_label = path[len(target) - 1]
    if target_label != path_label:
        return False
    if path == target:
        return True
    return target_kind == "item" and path_kind == "paragraph"


def _resolve_under_neutral_wrappers(
    tree: IRNode,
    path: tuple[tuple[str, str], ...],
) -> IRNode | None:
    """Resolve a legal path through the FI's unlabeled structural wrapper."""

    direct = resolve(tree, path)
    if direct is not None:
        return direct
    matches = tuple(
        resolved
        for child in tree.children
        if type(child) is IRNode
        if child.kind.value == "hcontainer" and child.label is None
        if (resolved := _resolve_under_neutral_wrappers(child, path)) is not None
    )
    if len(matches) == 1:
        return matches[0]
    return None


def _creation_reasons(
    occurrence: FiPromotionApplyOccurrence,
) -> tuple[FiCreationCensusReason, ...]:
    reasons: list[FiCreationCensusReason] = []

    declared_insert = _is_declared_insert(occurrence)
    if not declared_insert:
        reasons.append(FiCreationCensusReason.ACTION_NOT_INSERT)

    operation = occurrence.operation_frame.legal_operation
    if operation.action is not StructuralAction.INSERT:
        if declared_insert:
            reasons.append(FiCreationCensusReason.ACTION_FRAME_MISMATCH)

    target = _target_path(occurrence)
    before_tree = occurrence.before_state.to_ir_node()
    if not target:
        reasons.append(FiCreationCensusReason.TARGET_MISSING)
    else:
        parent = _resolve_under_neutral_wrappers(before_tree, target[:-1])
        if parent is None:
            reasons.append(FiCreationCensusReason.PARENT_ABSENT)
        if _resolve_under_neutral_wrappers(before_tree, target) is not None:
            reasons.append(FiCreationCensusReason.TARGET_NOT_ABSENT)

    assessment = occurrence.assessment
    if type(assessment) is not FiPreApplyOccupancyAssessed:
        reasons.append(FiCreationCensusReason.ASSESSMENT_MISSING)
    else:
        if assessment.observed_before is not OccupancyClass.ABSENT:
            reasons.append(FiCreationCensusReason.ASSESSMENT_NOT_ABSENT)
        if (
            assessment.action_family is not FiClaimActionFamily.INSERT
            or assessment.intended_action is not OccupancyAction.INSERT
        ):
            reasons.append(FiCreationCensusReason.ASSESSMENT_ACTION_MISMATCH)
        if (
            assessment.assessment_status
            is not FiPreApplyOccupancyAssessmentStatus.COMPATIBLE
            or assessment.reason is not FiPreApplyOccupancyAssessmentReason.TRANSITION_VALIDATED
            or assessment.predicted_transition is None
            or assessment.predicted_transition.to_state
            is not OccupancyClass.SUBSTANTIVE
        ):
            reasons.append(FiCreationCensusReason.ASSESSMENT_NOT_COMPATIBLE)
        if (
            assessment.target_equivalence.normalized_legal_path
            != tuple(operation.target.path)
        ):
            reasons.append(FiCreationCensusReason.TARGET_EVIDENCE_MISMATCH)

    if occurrence.terminal_status is not FiPromotionApplyTerminalStatus.APPLIED:
        reasons.append(FiCreationCensusReason.TERMINAL_NOT_LANDED)
    if occurrence.state_identity_changed is not True:
        reasons.append(FiCreationCensusReason.STATE_NOT_CHANGED)

    evidence = occurrence.landed_write_evidence
    if evidence is None:
        reasons.append(FiCreationCensusReason.LANDED_EVIDENCE_MISSING)
    else:
        exact_target = evidence.exact_target_state
        if exact_target is None or type(exact_target) is not FiLandedPathState:
            reasons.append(FiCreationCensusReason.TARGET_EVIDENCE_MISMATCH)
        else:
            if not _path_within(tuple(exact_target.path), target):
                reasons.append(FiCreationCensusReason.TARGET_EVIDENCE_MISMATCH)
            if exact_target.before_node is not None:
                reasons.append(FiCreationCensusReason.BEFORE_TARGET_NOT_ABSENT)
            if type(exact_target.after_node) is not IRNode:
                reasons.append(FiCreationCensusReason.AFTER_TARGET_NOT_SUBSTANTIVE)
        receipt = evidence.receipt
        audit = evidence.audit
        if (
            occurrence.apply_audit is None
            or receipt.op_id != audit.op_id
            or occurrence.apply_audit.op_id != receipt.op_id
            or not receipt.declared_footprint
        ):
            reasons.append(FiCreationCensusReason.RECEIPT_INCOMPLETE)
        elif any(
            not _path_within(tuple(path), target)
            for path in receipt.declared_footprint
        ):
            reasons.append(FiCreationCensusReason.CHANGED_PATH_OUTSIDE_TARGET)

    if occurrence.failed_records:
        reasons.append(FiCreationCensusReason.FAILED_RECORD_PRESENT)
    if occurrence.projection_residuals:
        reasons.append(FiCreationCensusReason.PROJECTION_RESIDUAL_PRESENT)
    if any(finding.blocking for finding in occurrence.findings):
        reasons.append(FiCreationCensusReason.BLOCKING_FINDING_PRESENT)
    if occurrence.migration_events:
        reasons.append(FiCreationCensusReason.MIGRATION_PRESENT)

    return tuple(dict.fromkeys(reasons))


@dataclass(frozen=True, slots=True)
class FiCreationCensusRow:
    """One complete occurrence and its mechanical census disposition."""

    occurrence: FiPromotionApplyOccurrence
    disposition: FiCreationCensusDisposition
    reasons: tuple[FiCreationCensusReason, ...]
    occurrence_root: str = ""
    row_root: str = ""

    def __post_init__(self) -> None:
        if type(self.occurrence) is not FiPromotionApplyOccurrence:
            raise TypeError("occurrence must be exactly FiPromotionApplyOccurrence")
        if type(self.disposition) is not FiCreationCensusDisposition:
            raise TypeError("disposition must be exactly FiCreationCensusDisposition")
        if type(self.reasons) is not tuple or any(
            type(reason) is not FiCreationCensusReason for reason in self.reasons
        ):
            raise TypeError("reasons must be an exact tuple of FiCreationCensusReason")
        if self.reasons != tuple(
            dict.fromkeys(self.reasons)
        ):
            raise ValueError("reasons must not contain duplicates")
        expected_reasons = _creation_reasons(self.occurrence)
        if self.reasons != expected_reasons:
            raise ValueError("reasons do not match the retained occurrence evidence")
        expected_occurrence_root = _occurrence_root(self.occurrence)
        if self.occurrence_root and self.occurrence_root != expected_occurrence_root:
            raise ValueError("occurrence_root does not match the retained occurrence")
        object.__setattr__(self, "occurrence_root", expected_occurrence_root)
        expected_disposition = (
            FiCreationCensusDisposition.ELIGIBLE
            if not self.reasons
            else FiCreationCensusDisposition.RESIDUAL
        )
        if self.disposition is not expected_disposition:
            raise ValueError("disposition disagrees with mechanical reasons")
        expected_row_root = leaf_hash(
            "fi.creation_witness_census.row",
            {
                "occurrence_root": expected_occurrence_root,
                "disposition": self.disposition.value,
                "reasons": [reason.value for reason in self.reasons],
            },
        )
        if self.row_root and self.row_root != expected_row_root:
            raise ValueError("row_root does not match the retained row")
        object.__setattr__(self, "row_root", expected_row_root)

    @property
    def is_insert_attempt(self) -> bool:
        return _is_declared_insert(self.occurrence)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        occurrence = self.occurrence
        operation = occurrence.operation_frame.legal_operation
        evidence = occurrence.landed_write_evidence
        target = tuple(operation.target.path)
        return {
            "schema": FI_CREATION_CENSUS_SCHEMA,
            "rule_id": FI_CREATION_CENSUS_RULE_ID,
            "occurrence_root": self.occurrence_root,
            "row_root": self.row_root,
            "disposition": self.disposition.value,
            "reasons": [reason.value for reason in self.reasons],
            "member_ordinal": occurrence.member_ordinal,
            "apply_sequence_ordinal": occurrence.apply_sequence_ordinal,
            "execution_subject_root": occurrence.execution_subject_root,
            "subject_leaf_hash": occurrence.subject_leaf_hash,
            "resolver_binding_account_leaf_hash": (
                occurrence.resolver_binding_account_leaf_hash
            ),
            "action": operation.action.value,
            "target": _path_projection(target),
            "before_state_root": occurrence.before_state.snapshot_root,
            "after_state_root": (
                None
                if occurrence.after_state is None
                else occurrence.after_state.snapshot_root
            ),
            "terminal_status": occurrence.terminal_status.value,
            "receipt_root": (
                None
                if evidence is None
                else leaf_hash(
                    "fi.creation_witness_census.receipt",
                    {
                        "op_id": evidence.receipt.op_id,
                        "declared_footprint": [
                            _path_projection(tuple(path))
                            for path in evidence.receipt.declared_footprint
                        ],
                        "bound_target_path": _optional_path_projection(
                            evidence.receipt.bound_target_path
                        ),
                        "landed_primary_path": _optional_path_projection(
                            evidence.receipt.landed_primary_path
                        ),
                    },
                )
            ),
            "findings": [_finding_projection(finding) for finding in occurrence.findings],
            "failed_record_count": len(occurrence.failed_records),
            "projection_residual_count": len(occurrence.projection_residuals),
            "replay_authorized": False,
            "authorizes_mutation": False,
            "neutral_wrapper_rule_id": FI_CREATION_CENSUS_NEUTRAL_WRAPPER_RULE_ID,
            "item_paragraph_rule_id": FI_CREATION_CENSUS_ITEM_PARAGRAPH_RULE_ID,
        }


@dataclass(frozen=True, slots=True)
class FiCreationWitnessCensus:
    """Complete, ordered, non-authorizing creation-candidate census."""

    rows: tuple[FiCreationCensusRow, ...]
    input_count: int
    insert_attempt_count: int
    eligible_count: int
    census_root: str = ""

    schema: ClassVar[str] = FI_CREATION_CENSUS_SCHEMA
    rule_id: ClassVar[str] = FI_CREATION_CENSUS_RULE_ID
    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.rows) is not tuple or any(
            type(row) is not FiCreationCensusRow for row in self.rows
        ):
            raise TypeError("rows must be an exact tuple of FiCreationCensusRow")
        if type(self.input_count) is not int or self.input_count != len(self.rows):
            raise ValueError("input_count must equal the retained row denominator")
        if type(self.insert_attempt_count) is not int or not (
            0 <= self.insert_attempt_count <= self.input_count
        ):
            raise ValueError("insert_attempt_count is outside the retained denominator")
        expected_insert_count = sum(row.is_insert_attempt for row in self.rows)
        if self.insert_attempt_count != expected_insert_count:
            raise ValueError("insert_attempt_count disagrees with retained occurrences")
        if type(self.eligible_count) is not int or not (
            0 <= self.eligible_count <= self.insert_attempt_count
        ):
            raise ValueError("eligible_count is outside the insert denominator")
        expected_eligible_count = sum(
            row.disposition is FiCreationCensusDisposition.ELIGIBLE
            for row in self.rows
        )
        if self.eligible_count != expected_eligible_count:
            raise ValueError("eligible_count disagrees with retained dispositions")
        expected_root = self._recompute_root()
        if self.census_root and self.census_root != expected_root:
            raise ValueError("census_root does not match the retained census")
        object.__setattr__(self, "census_root", expected_root)

    def _recompute_root(self) -> str:
        # Position is used only to retain ordered stream multiplicity; the row
        # and occurrence roots themselves remain content-addressed and omit
        # producer/display IDs.
        row_sequence = tuple(
            leaf_hash(
                "fi.creation_witness_census.row_entry",
                {"position": position, "row_root": row.row_root},
            )
            for position, row in enumerate(self.rows)
        )
        return leaf_hash(
            "fi.creation_witness_census",
            {
                "schema": self.schema,
                "rule_id": self.rule_id,
                "rows_root": seq_root(
                    "fi.creation_witness_census.rows", row_sequence
                ),
                "input_count": self.input_count,
                "insert_attempt_count": self.insert_attempt_count,
                "eligible_count": self.eligible_count,
                "replay_authorized": False,
                "authorizes_mutation": False,
                "neutral_wrapper_rule_id": FI_CREATION_CENSUS_NEUTRAL_WRAPPER_RULE_ID,
                "item_paragraph_rule_id": FI_CREATION_CENSUS_ITEM_PARAGRAPH_RULE_ID,
            },
        )

    @property
    def residual_rows(self) -> tuple[FiCreationCensusRow, ...]:
        return tuple(
            row
            for row in self.rows
            if row.disposition is FiCreationCensusDisposition.RESIDUAL
        )

    @property
    def complete(self) -> bool:
        """Whether every supplied occurrence has one typed disposition."""

        return self.input_count == len(self.rows)

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "rule_id": self.rule_id,
            "rows": [row.to_canonical_dict() for row in self.rows],
            "input_count": self.input_count,
            "insert_attempt_count": self.insert_attempt_count,
            "eligible_count": self.eligible_count,
            "census_root": self.census_root,
            "replay_authorized": False,
            "authorizes_mutation": False,
            "neutral_wrapper_rule_id": FI_CREATION_CENSUS_NEUTRAL_WRAPPER_RULE_ID,
            "item_paragraph_rule_id": FI_CREATION_CENSUS_ITEM_PARAGRAPH_RULE_ID,
        }


def build_fi_creation_witness_census(
    occurrences: Sequence[FiPromotionApplyOccurrence],
) -> FiCreationWitnessCensus:
    """Build a complete census over an existing occurrence sink.

    The sequence is copied once into a tuple and never mutated.  A caller must
    supply exact occurrence carriers; no aggregate receipt or rendered tree is
    accepted as a substitute for the occurrence-local owner.
    """

    if type(occurrences) not in {tuple, list}:
        raise TypeError("occurrences must be an exact tuple or list")
    retained = tuple(occurrences)
    if any(type(occurrence) is not FiPromotionApplyOccurrence for occurrence in retained):
        raise TypeError("occurrences must contain exact FiPromotionApplyOccurrence values")
    rows = tuple(
        FiCreationCensusRow(
            occurrence=occurrence,
            disposition=(
                FiCreationCensusDisposition.RESIDUAL
                if (reasons := _creation_reasons(occurrence))
                else FiCreationCensusDisposition.ELIGIBLE
            ),
            reasons=reasons,
        )
        for occurrence in retained
    )
    return FiCreationWitnessCensus(
        rows=rows,
        input_count=len(rows),
        insert_attempt_count=sum(row.is_insert_attempt for row in rows),
        eligible_count=sum(
            row.disposition is FiCreationCensusDisposition.ELIGIBLE
            for row in rows
        ),
    )


__all__ = [
    "FI_CREATION_CENSUS_RULE_ID",
    "FI_CREATION_CENSUS_SCHEMA",
    "FI_CREATION_CENSUS_NEUTRAL_WRAPPER_RULE_ID",
    "FI_CREATION_CENSUS_ITEM_PARAGRAPH_RULE_ID",
    "FiCreationCensusDisposition",
    "FiCreationCensusReason",
    "FiCreationCensusRow",
    "FiCreationWitnessCensus",
    "build_fi_creation_witness_census",
]
