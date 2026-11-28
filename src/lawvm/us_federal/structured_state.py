"""Structured U.S. source state and the universal apply execution seam.

This module is the Stage 2 vertical slice.  It converts the existing typed
``UscSourceDocument``/USLM parser output into the shared immutable ``IRNode``
tree, then applies a deliberately small set of already-typed operations through
the universal core ``apply_op`` seam, whose frontend materializer uses witnessed
``tree_ops``.  It does not mutate XML, re-parse raw amendment prose, or create
a second U.S.-local tree kernel.

The annual/string dry-run remains available as an observation-only comparator;
this structured seam is the only owner of the structured pilot state.
"""

import hashlib
from dataclasses import dataclass, field, replace as dataclass_replace
from enum import StrEnum
from collections.abc import Mapping, Sequence

from typing import cast
from lawvm.core.apply_seam import (
    ApplyInvariantAccount,
    ApplyOutcome,
    ApplyProfile,
    AppliedOp,
    CoverageDelta,
    MaterializeResult,
    NoOpRecord,
    apply_op,
    default_phase_local_admission,
)
from lawvm.core.execution_authorization import (
    AssessmentVerdict,
    ExecutionAuthorization,
)
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    TextOccurrenceSelection,
    TextSelector,
)
from lawvm.core.operation_calculus import OperationOutcome
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_boundary import TreePath, diff_ir_paths_identity_pruned
from lawvm.core.mutation_events import DeclaredMutationAllowance
from lawvm.core.phase_result import Finding
from lawvm.core.tree_ops import (
    MissingPathError,
    WriteOutcome,
    insert_relative_witnessed,
    insert_sorted_witnessed,
    move_at_witnessed,
    remove_at_witnessed,
    replace_at_witnessed,
    resolve,
    resolve_required,
)
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.substrate.canonical_json import JsonValue
from lawvm.us_federal.release_points import (
    PublicLawRef,
    ReleasePointCoordinate,
    ReleasePointStraddle,
    StraddleStatus,
    resolve_straddle,
)
from lawvm.us_federal.amendatory import (
    RULE_STRIKE_INSERT_THROUGH_TAIL,
    RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT,
    RULE_STRIKE_INSERT_THROUGH_TAIL_PAYLOAD,
)
from lawvm.us_federal.clause_ast import ClauseAST, ClauseASTNodeKind
from lawvm.us_federal.source_tree import (
    UscSection,
    UscSourceDocument,
    UscSubsectionNode,
    parse_uslm_title_document,
    split_statutory_subsections,
    split_uslm_subsections,
)
from lawvm.us_federal.sources import UsArchiveReader

STRUCTURED_IR_CONVERSION_RULE_ID = "us_structured_state_ir_conversion"
STRUCTURED_SOURCE_DIGEST_RULE_ID = "us_structured_state_source_digest_mismatch"
STRUCTURED_SOURCE_UNAVAILABLE_RULE_ID = "us_structured_state_source_unavailable"
STRUCTURED_TARGET_TITLE_RULE_ID = "us_structured_state_target_title_mismatch"
STRUCTURED_TARGET_MISSING_RULE_ID = "us_structured_state_target_missing"
STRUCTURED_UNSUPPORTED_ACTION_RULE_ID = "us_structured_state_action_not_supported"
STRUCTURED_TEXT_SELECTOR_RULE_ID = "us_structured_state_text_selector_unresolved"
STRUCTURED_OCCUPIED_DESTINATION_RULE_ID = "us_structured_state_occupied_destination"
STRUCTURED_MIGRATION_RULE_ID = "us_structured_state_relabel_migration"
STRUCTURED_MOVE_RULE_ID = "us_structured_state_move_destination"
STRUCTURED_DEPENDENCY_RULE_ID = "us_structured_state_dependency_unresolved"
STRUCTURED_CLAUSE_AST_DEPENDENCY_RULE_ID = "us_structured_state_clause_ast_dependency"
STRUCTURED_CLAUSE_AST_DEPENDENCY_REJECTED_RULE_ID = (
    "us_structured_state_clause_ast_dependency_rejected"
)
STRUCTURED_CHILD_APPEND_RULE_ID = "us_structured_state_child_append"
STRUCTURED_CHILD_APPEND_REJECTED_RULE_ID = "us_structured_state_child_append_rejected"
STRUCTURED_PAYLOAD_PROJECTION_RULE_ID = "us_structured_state_payload_projection"
STRUCTURED_APPLY_SEAM_REJECTED_RULE_ID = "us_structured_state_apply_seam_rejected"
STRUCTURED_APPLY_NOOP_RULE_ID = "us_structured_state_apply_noop"
STRUCTURED_PARENT_TEXT_COMPOSITION_RULE_ID = (
    "us_structured_state_parent_text_composition"
)
STRUCTURED_PARENT_TEXT_COMPOSITION_UNRESOLVED_RULE_ID = (
    "us_structured_state_parent_text_composition_unresolved"
)
STRUCTURED_PARENT_TEXT_COMPOSITION_PARTIAL_RULE_ID = (
    "us_structured_state_parent_text_composition_partial_source"
)
_STRUCTURED_PARENT_COMPOSITION_ACTIONS = frozenset(
    {
        StructuralAction.TEXT_PATCH,
        StructuralAction.REPLACE,
        StructuralAction.INSERT,
        StructuralAction.REPEAL,
        StructuralAction.MOVE,
    }
)
STRUCTURED_PARITY_RULE_ID = "us_structured_state_parity"
STRUCTURED_PARITY_BLOCKED_RULE_ID = "us_structured_state_parity_blocked"
STRUCTURED_PARITY_PROJECTION_RULE_ID = "us_structured_state_parity_source_footing_projection"
STRUCTURED_PILOT_RULE_ID = "us_structured_state_release_point_pilot"
STRUCTURED_PILOT_BLOCKED_RULE_ID = "us_structured_state_release_point_pilot_blocked"
STRUCTURED_PILOT_REFUSED_RULE_ID = "us_structured_state_release_point_pilot_refused"

_STRUCTURED_PARITY_SOURCE_ATTRS = frozenset(
    {
        "source_digest",
        "source_locator",
        "source_year",
        "year",
        "source_credit",
    }
)


class StructuredApplyStatus(StrEnum):
    """Closed status of one structured operation attempt."""

    APPLIED = "applied"
    REFUSED = "refused"
    NO_OP = "no_op"


class StructuredParityStatus(StrEnum):
    """Closed outcome of a commensurability-gated structured comparison."""

    EXACT = "exact"
    DIVERGENT = "divergent"
    BLOCKED = "blocked"


class StructuredPilotStatus(StrEnum):
    """Closed outcome of the source-to-state release-point pilot."""

    EXACT = "exact"
    DIVERGENT = "divergent"
    REFUSED = "refused"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class StructuredFinding:
    """Typed source/structured-state residual."""

    rule_id: str
    message: str
    section_key: str = ""
    detail: Mapping[str, str] = field(default_factory=dict)

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "message": self.message,
            "section_key": self.section_key,
            "detail": dict(self.detail),
        }


@dataclass(frozen=True, slots=True)
class UscStructuredState:
    """Structured state plus its source document and non-authoritative findings."""

    statute: IRStatute
    source_document: UscSourceDocument
    source_digest: str
    findings: tuple[StructuredFinding, ...] = ()

    @property
    def root(self) -> IRNode:
        return self.statute.body

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "statute": self.statute.to_jsonable_dict(),
            "source_digest": self.source_digest,
            "findings": [finding.to_jsonable() for finding in self.findings],
        }


@dataclass(frozen=True, slots=True)
class StructuredStateParity:
    """Evidence-only comparison of a replayed root against an after release.

    The comparison is admitted only after :class:`ReleasePointStraddle` proves
    one base and one oracle coordinate for the same required Public Law set.
    The result never selects or rewrites replay state; it records the structural
    difference for adjudication.
    """

    status: StructuredParityStatus
    rule_id: str
    reason: str
    base_source_digest: str
    oracle_source_digest: str
    replayed_tree_digest: str = ""
    oracle_tree_digest: str = ""
    changed_paths: tuple[TreePath, ...] = ()
    projection_rule_id: str = STRUCTURED_PARITY_PROJECTION_RULE_ID

    @property
    def exact(self) -> bool:
        return self.status is StructuredParityStatus.EXACT

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "status": self.status.value,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "base_source_digest": self.base_source_digest,
            "oracle_source_digest": self.oracle_source_digest,
            "replayed_tree_digest": self.replayed_tree_digest,
            "oracle_tree_digest": self.oracle_tree_digest,
            "projection_rule_id": self.projection_rule_id,
            "changed_paths": [
                _path_to_jsonable(path) or [] for path in self.changed_paths
            ],
        }


@dataclass(frozen=True, slots=True)
class StructuredApplyResult:
    """Structured apply result: value and landed receipt stay inseparable."""

    state: IRNode
    status: StructuredApplyStatus
    receipt: WriteReceipt | None = None
    audit_status: str = ""
    finding: StructuredFinding | None = None
    invariant_account: ApplyInvariantAccount | None = None
    coverage_delta: CoverageDelta = field(default_factory=CoverageDelta)
    observations: tuple[Finding, ...] = ()
    # The universal seam emits the canonical ``OperationOutcome``.  Refusal
    # paths that do not enter the seam retain the older additive compatibility
    # projection; both are typed and expose the same non-authorizing no-op field.
    outcome: ApplyOutcome | OperationOutcome = field(default_factory=ApplyOutcome)

    @property
    def applied(self) -> bool:
        return self.status is StructuredApplyStatus.APPLIED

    @property
    def no_op(self) -> bool:
        return self.status is StructuredApplyStatus.NO_OP

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "status": self.status.value,
            "receipt": _receipt_to_jsonable(self.receipt),
            "audit_status": self.audit_status,
            "finding": self.finding.to_jsonable() if self.finding is not None else None,
            "invariant_account": (
                _invariant_account_to_jsonable(self.invariant_account)
                if self.invariant_account is not None
                else None
            ),
            "coverage_delta": _coverage_delta_to_jsonable(self.coverage_delta),
            "observations": [_finding_to_jsonable(observation) for observation in self.observations],
            "outcome": _apply_outcome_to_jsonable(self.outcome),
        }


@dataclass(frozen=True, slots=True)
class _StructuredParentComposition:
    """Typed result of synchronizing a source-owned section aggregate."""

    state: IRNode
    allowances: tuple[DeclaredMutationAllowance, ...] = ()
    finding: StructuredFinding | None = None
    observations: tuple[StructuredFinding, ...] = ()


@dataclass(frozen=True, slots=True)
class StructuredDependency:
    """A proved predecessor edge supplied by source elaboration."""

    predecessor_op_id: str
    successor_op_id: str
    rule_id: str = STRUCTURED_DEPENDENCY_RULE_ID

    def __post_init__(self) -> None:
        for field_name, value in (
            ("predecessor_op_id", self.predecessor_op_id),
            ("successor_op_id", self.successor_op_id),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"{STRUCTURED_DEPENDENCY_RULE_ID}: {field_name} must be non-empty text"
                )
        if self.predecessor_op_id == self.successor_op_id:
            raise ValueError(f"{STRUCTURED_DEPENDENCY_RULE_ID}: self dependency")
        if type(self.rule_id) is not str or not self.rule_id.strip():
            raise ValueError(f"{STRUCTURED_DEPENDENCY_RULE_ID}: rule_id must be non-empty text")


@dataclass(frozen=True, slots=True)
class ClauseASTDependencyProjection:
    """Evidence-only admission of source ClauseAST edges into structured apply.

    The projection converts only edges whose endpoints are typed operation
    nodes.  Parent/container edges and missing endpoints remain findings, so a
    source tree cannot silently become an execution dependency merely by being
    present.  Callers must still pass the accepted dependencies explicitly to
    :func:`apply_us_structured_operations`.
    """

    dependencies: tuple[StructuredDependency, ...]
    findings: tuple[StructuredFinding, ...] = ()
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if self.replay_authorized:
            raise ValueError(
                f"{STRUCTURED_CLAUSE_AST_DEPENDENCY_RULE_ID}: projection cannot authorize replay"
            )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "dependencies": [
                {
                    "predecessor_op_id": dependency.predecessor_op_id,
                    "successor_op_id": dependency.successor_op_id,
                    "rule_id": dependency.rule_id,
                }
                for dependency in self.dependencies
            ],
            "findings": [finding.to_jsonable() for finding in self.findings],
            "replay_authorized": False,
        }


def project_clause_ast_dependencies(ast: ClauseAST) -> ClauseASTDependencyProjection:
    """Project exact ClauseAST operation edges into a non-authorizing carrier."""

    if not isinstance(ast, ClauseAST):
        raise TypeError("project_clause_ast_dependencies requires ClauseAST")
    nodes = ast.node_by_id
    accepted: list[StructuredDependency] = []
    findings: list[StructuredFinding] = []
    seen: set[tuple[str, str, str]] = set()
    for edge in ast.dependencies:
        predecessor = nodes.get(edge.predecessor_id)
        successor = nodes.get(edge.successor_id)
        if predecessor is None or successor is None:
            findings.append(
                StructuredFinding(
                    rule_id=STRUCTURED_CLAUSE_AST_DEPENDENCY_REJECTED_RULE_ID,
                    message=(
                        f"{STRUCTURED_CLAUSE_AST_DEPENDENCY_REJECTED_RULE_ID}: "
                        "ClauseAST dependency endpoint is absent"
                    ),
                    detail={
                        "predecessor_id": edge.predecessor_id,
                        "successor_id": edge.successor_id,
                    },
                )
            )
            continue
        if (
            predecessor.kind is not ClauseASTNodeKind.OPERATION
            or successor.kind is not ClauseASTNodeKind.OPERATION
            or not predecessor.operation_id.strip()
            or not successor.operation_id.strip()
        ):
            findings.append(
                StructuredFinding(
                    rule_id=STRUCTURED_CLAUSE_AST_DEPENDENCY_REJECTED_RULE_ID,
                    message=(
                        f"{STRUCTURED_CLAUSE_AST_DEPENDENCY_REJECTED_RULE_ID}: "
                        "only typed operation endpoints may enter structured ordering"
                    ),
                    detail={
                        "predecessor_id": edge.predecessor_id,
                        "successor_id": edge.successor_id,
                        "predecessor_kind": predecessor.kind.value,
                        "successor_kind": successor.kind.value,
                    },
                )
            )
            continue
        key = (predecessor.operation_id, successor.operation_id, edge.rule_id)
        if key in seen:
            findings.append(
                StructuredFinding(
                    rule_id=STRUCTURED_CLAUSE_AST_DEPENDENCY_REJECTED_RULE_ID,
                    message=(
                        f"{STRUCTURED_CLAUSE_AST_DEPENDENCY_REJECTED_RULE_ID}: "
                        "duplicate ClauseAST dependency is retained as a finding"
                    ),
                    detail={
                        "predecessor_op_id": predecessor.operation_id,
                        "successor_op_id": successor.operation_id,
                        "rule_id": edge.rule_id,
                    },
                )
            )
            continue
        seen.add(key)
        try:
            accepted.append(
                StructuredDependency(
                    predecessor_op_id=predecessor.operation_id,
                    successor_op_id=successor.operation_id,
                    rule_id=edge.rule_id or STRUCTURED_CLAUSE_AST_DEPENDENCY_RULE_ID,
                )
            )
        except ValueError as exc:
            findings.append(
                StructuredFinding(
                    rule_id=STRUCTURED_CLAUSE_AST_DEPENDENCY_REJECTED_RULE_ID,
                    message=str(exc),
                    detail={
                        "predecessor_id": edge.predecessor_id,
                        "successor_id": edge.successor_id,
                    },
                )
            )
    return ClauseASTDependencyProjection(
        dependencies=tuple(accepted),
        findings=tuple(findings),
    )


@dataclass(frozen=True, slots=True)
class StructuredBatchResult:
    """Ordered structural apply account for a dependency-checked batch."""

    state: IRNode
    results: tuple[StructuredApplyResult, ...]
    dependencies: tuple[StructuredDependency, ...]

    @property
    def applied_count(self) -> int:
        return sum(result.applied for result in self.results)

    @property
    def refused_count(self) -> int:
        return sum(result.status is StructuredApplyStatus.REFUSED for result in self.results)

    @property
    def no_op_count(self) -> int:
        return sum(result.no_op for result in self.results)

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "results": [result.to_jsonable() for result in self.results],
            "dependencies": [
                {
                    "predecessor_op_id": dependency.predecessor_op_id,
                    "successor_op_id": dependency.successor_op_id,
                    "rule_id": dependency.rule_id,
                }
                for dependency in self.dependencies
            ],
            "applied_count": self.applied_count,
            "refused_count": self.refused_count,
            "no_op_count": self.no_op_count,
        }


@dataclass(frozen=True, slots=True)
class StructuredReleasePointPilot:
    """One complete, evidence-only release-point source-to-state pilot.

    The pilot is intentionally a report carrier rather than a replay authority:
    it records the admitted straddle, parsed source states, ordered apply
    account, and after-release parity.  A missing or ambiguous prior release
    point stops the pilot before any after tree can be used as a replay base.
    """

    title: int
    required_laws: tuple[PublicLawRef, ...]
    candidates: tuple[ReleasePointCoordinate, ...]
    after: ReleasePointCoordinate
    straddle: ReleasePointStraddle
    status: StructuredPilotStatus
    base_state: UscStructuredState | None = None
    oracle_state: UscStructuredState | None = None
    batch: StructuredBatchResult | None = None
    parity: StructuredStateParity | None = None
    rule_id: str = STRUCTURED_PILOT_RULE_ID
    reason: str = ""

    @property
    def comparable(self) -> bool:
        return self.status in {
            StructuredPilotStatus.EXACT,
            StructuredPilotStatus.DIVERGENT,
            StructuredPilotStatus.REFUSED,
        }

    @property
    def replay_authorized(self) -> bool:
        return False

    def __post_init__(self) -> None:
        if self.title <= 0:
            raise ValueError("StructuredReleasePointPilot.title must be positive")
        if any(not isinstance(law, PublicLawRef) for law in self.required_laws):
            raise TypeError("StructuredReleasePointPilot.required_laws must contain PublicLawRef values")
        if any(not isinstance(coordinate, ReleasePointCoordinate) for coordinate in self.candidates):
            raise TypeError("StructuredReleasePointPilot.candidates must contain ReleasePointCoordinate values")
        if not isinstance(self.after, ReleasePointCoordinate):
            raise TypeError("StructuredReleasePointPilot.after must be ReleasePointCoordinate")
        if not isinstance(self.straddle, ReleasePointStraddle):
            raise TypeError("StructuredReleasePointPilot.straddle must be ReleasePointStraddle")
        if not isinstance(self.status, StructuredPilotStatus):
            raise TypeError("StructuredReleasePointPilot.status must be StructuredPilotStatus")
        if self.replay_authorized:
            raise ValueError(f"{STRUCTURED_PILOT_RULE_ID}: pilot cannot authorize replay")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "title": self.title,
            "required_laws": [law.label for law in self.required_laws],
            "candidates": [candidate.to_jsonable() for candidate in self.candidates],
            "after": self.after.to_jsonable(),
            "straddle": self.straddle.to_jsonable(),
            "status": self.status.value,
            "comparable": self.comparable,
            "reason": self.reason,
            "base_source_digest": self.base_state.source_digest if self.base_state else "",
            "oracle_source_digest": self.oracle_state.source_digest if self.oracle_state else "",
            "batch": self.batch.to_jsonable() if self.batch else None,
            "parity": self.parity.to_jsonable() if self.parity else None,
            "replay_authorized": False,
        }


def structured_dependencies_from_ast(ast: ClauseAST) -> tuple[StructuredDependency, ...]:
    """Project ClauseAST predecessor edges into the execution seam.

    Only operation nodes with explicit operation IDs cross this projection.  A
    malformed edge remains a typed dependency error instead of inventing an ID
    from a node ordinal.
    """

    by_id = ast.node_by_id
    dependencies: list[StructuredDependency] = []
    for edge in ast.dependencies:
        predecessor = by_id.get(edge.predecessor_id)
        successor = by_id.get(edge.successor_id)
        if predecessor is None or successor is None:
            raise ValueError(
                f"{STRUCTURED_DEPENDENCY_RULE_ID}: ClauseAST edge names an absent node"
            )
        if not predecessor.operation_id or not successor.operation_id:
            raise ValueError(
                f"{STRUCTURED_DEPENDENCY_RULE_ID}: ClauseAST edge lacks typed operation IDs"
            )
        dependencies.append(
            StructuredDependency(
                predecessor_op_id=predecessor.operation_id,
                successor_op_id=successor.operation_id,
                rule_id=edge.rule_id,
            )
        )
    return tuple(dependencies)


def _path_to_jsonable(path: TreePath | None) -> list[list[str]] | None:
    return [list(step) for step in path] if path is not None else None


def _receipt_to_jsonable(receipt: WriteReceipt | None) -> dict[str, JsonValue] | None:
    if receipt is None:
        return None
    return {
        "op_id": receipt.op_id,
        "helper": receipt.helper,
        "action": receipt.action,
        "bound_target_path": _path_to_jsonable(receipt.bound_target_path),
        "landed_primary_path": _path_to_jsonable(receipt.landed_primary_path),
        "created_paths": [[list(step) for step in path] for path in receipt.created_paths],
        "replaced_paths": [[list(step) for step in path] for path in receipt.replaced_paths],
        "removed_paths": [[list(step) for step in path] for path in receipt.removed_paths],
        "pre_hashes": dict(receipt.pre_hashes),
        "post_hashes": dict(receipt.post_hashes),
        "named_rule_ids": list(receipt.named_rule_ids()),
    }


def _finding_to_jsonable(finding: Finding) -> dict[str, JsonValue]:
    """Project a core seam observation without leaking dynamic detail shape."""

    return {
        "kind": finding.kind,
        "role": finding.role,
        "stage": finding.stage,
        "blocking": finding.blocking,
        "source_statute": finding.source_statute,
        "detail": {key: str(value) for key, value in finding.detail.items()},
    }


def _invariant_account_to_jsonable(
    account: ApplyInvariantAccount,
) -> dict[str, JsonValue]:
    """Expose the universal account's closed status fields in the seam dump."""

    report = account.receipt_totality_report
    return {
        "materializer_claimed_applied": account.materializer_claimed_applied,
        "materializer_claim_status": account.materializer_claim_status,
        "candidate_write": account.candidate_write,
        "failed_candidate_write": account.failed_candidate_write,
        "landed_write": account.landed_write,
        "invariant_rejection_codes": list(account.invariant_rejection_codes),
        "recovery_disposition": account.recovery_disposition,
        "recovery_reason_code": account.recovery_reason_code,
        "recovery_declaration_status": account.recovery_declaration_status,
        "recovery_declaration_issues": list(account.recovery_declaration_issues),
        "mutation_boundary_status": account.mutation_boundary_status,
        "receipts_expected": account.receipts_expected,
        "receipt_totality_status": account.receipt_totality_status,
        "receipt_totality": {
            "landed_writes": report.landed_writes,
            "receipts": report.receipts,
            "missing_receipt_op_ids": list(report.missing_receipt_op_ids),
            "spurious_receipt_op_ids": list(report.spurious_receipt_op_ids),
        },
        "authorization_assessment_status": account.authorization_assessment_status,
        "phase_local_admission_mode": account.phase_local_admission_mode,
        "phase_local_admission_status": account.phase_local_admission_status,
        "phase_local_admission_rule_id": account.phase_local_admission_rule_id,
        "phase_local_admission_reason_code": account.phase_local_admission_reason_code,
        "occupancy_status": account.occupancy_status,
        "provenance_status": account.provenance_status,
        "coverage_status": account.coverage_status,
    }


def _coverage_delta_to_jsonable(delta: CoverageDelta) -> dict[str, JsonValue]:
    return {
        "claims": [
            {
                "claim_kind": claim.claim_kind,
                "target": str(claim.target),
                "covered_unit_ids": sorted(claim.covered_unit_ids),
                "evidence": list(claim.evidence),
            }
            for claim in delta.claims
        ]
    }


def _apply_outcome_to_jsonable(
    outcome: ApplyOutcome | OperationOutcome,
) -> dict[str, JsonValue]:
    no_op = outcome.no_op_record
    return {
        "no_op": (
            {
                "rule_id": no_op.rule_id,
                "reason_code": no_op.reason_code,
                "idempotent": no_op.idempotent,
            }
            if no_op is not None
            else None
        )
    }


_SOURCE_KIND_TO_IR: dict[str, IRNodeKind] = {
    "subsection": IRNodeKind.SUBSECTION,
    "paragraph": IRNodeKind.PARAGRAPH,
    "subparagraph": IRNodeKind.SUBPARAGRAPH,
    "clause": IRNodeKind.BLOCK,
    "subclause": IRNodeKind.BLOCK,
    "item": IRNodeKind.ITEM,
    "sub-item": IRNodeKind.ITEM,
}


def _source_kind_to_ir(kind: str) -> IRNodeKind:
    try:
        return _SOURCE_KIND_TO_IR[kind]
    except KeyError as exc:
        raise ValueError(
            f"{STRUCTURED_IR_CONVERSION_RULE_ID}: unsupported US source kind {kind!r}"
        ) from exc


def _section_attrs(section: UscSection, *, locator: str, source_digest: str) -> dict[str, str | bool]:
    return {
        "title": str(section.title),
        "section": section.section,
        "heading": section.heading,
        "source_credit": section.source_credit_raw,
        "repealed": section.repealed,
        "chapter": section.chapter,
        "subchapter": section.subchapter,
        "source_locator": locator,
        "source_digest": source_digest,
        "source_kind": "section",
    }


def _structural_node(
    source: UscSubsectionNode,
    *,
    children: tuple[IRNode, ...] = (),
) -> IRNode:
    return IRNode(
        kind=_source_kind_to_ir(source.kind),
        label=source.label or None,
        text=source.text,
        attrs={
            "source_kind": source.kind,
            "source_address": str(source.address),
            "indent_depth": source.indent_depth,
        },
        children=children,
    )


def _build_structural_children(
    section: UscSection,
    nodes: Sequence[UscSubsectionNode],
) -> tuple[IRNode, ...]:
    """Build a pre-order USLM/annual split into an immutable hierarchy.

    The splitter emits nodes in source order.  Parent lookup is therefore made
    against the latest previously emitted exact prefix; no label broadening or
    sibling absorption occurs.  Duplicate exact paths remain duplicate sibling
    nodes, preserving the source shape for a later ordinal resolver.
    """

    base_depth = len(section.address.path)

    def append_to_latest_parent(
        current: tuple[IRNode, ...],
        parent_path: tuple[tuple[str, str], ...],
        child: IRNode,
        prefix: tuple[tuple[str, str], ...] = (),
    ) -> tuple[tuple[IRNode, ...], bool]:
        """Append to the latest exact parent path, rebuilding its ancestors."""

        for index in range(len(current) - 1, -1, -1):
            candidate = current[index]
            candidate_path = prefix + (
                (str(candidate.attrs.get("source_kind", "")), candidate.label or ""),
            )
            if candidate_path == parent_path:
                rebuilt = IRNode(
                    kind=candidate.kind,
                    label=candidate.label,
                    text=candidate.text,
                    attrs=candidate.attrs,
                    children=(*candidate.children, child),
                )
                return (*current[:index], rebuilt, *current[index + 1 :]), True
            if parent_path[: len(candidate_path)] != candidate_path or not candidate.children:
                continue
            rebuilt_children, attached = append_to_latest_parent(
                candidate.children,
                parent_path,
                child,
                candidate_path,
            )
            if attached:
                rebuilt = IRNode(
                    kind=candidate.kind,
                    label=candidate.label,
                    text=candidate.text,
                    attrs=candidate.attrs,
                    children=rebuilt_children,
                )
                return (*current[:index], rebuilt, *current[index + 1 :]), True
        return current, False

    roots: tuple[IRNode, ...] = ()
    for source in nodes:
        path = source.address.path[base_depth:]
        if not path:
            continue
        node = _structural_node(source)
        parent_path = path[:-1]
        if not parent_path:
            roots = (*roots, node)
            continue
        roots, attached = append_to_latest_parent(roots, parent_path, node)
        if not attached:
            # The source splitter should emit parents first. Preserve the
            # orphan as a root and leave the anomaly visible through the source
            # parser's own finding rather than inventing a parent.
            roots = (*roots, node)
    return roots


def source_document_to_ir(
    document: UscSourceDocument,
    *,
    structural_nodes_by_section: Mapping[str, Sequence[UscSubsectionNode]] | None = None,
    source_digest: str = "",
) -> UscStructuredState:
    """Convert an existing typed USC document to the shared ``IRNode`` tree."""

    findings: list[StructuredFinding] = []
    section_nodes: list[IRNode] = []
    for section in document.sections:
        supplied = (
            structural_nodes_by_section.get(section.section)
            if structural_nodes_by_section is not None
            else None
        )
        if supplied is None:
            split_nodes, split_findings = split_statutory_subsections(section)
            nodes = split_nodes
            findings.extend(
                StructuredFinding(
                    rule_id=str(finding.get("rule_id", STRUCTURED_IR_CONVERSION_RULE_ID)),
                    message=str(finding.get("reason", "US subsection split finding")),
                    section_key=f"{document.title}:{section.section}",
                    detail={key: value for key, value in finding.items() if key != "reason"},
                )
                for finding in split_findings
            )
        else:
            nodes = tuple(supplied)
        children = _build_structural_children(section, nodes)
        section_nodes.append(
            IRNode(
                kind=IRNodeKind.SECTION,
                label=section.section,
                text=section.statutory_text,
                attrs=_section_attrs(
                    section, locator=document.locator, source_digest=source_digest
                ),
                children=children,
            )
        )

    body = IRNode(
        kind=IRNodeKind.BODY,
        label=str(document.title),
        attrs={
            "title": str(document.title),
            "year": document.year,
            "source_locator": document.locator,
            "source_digest": source_digest,
            "source_kind": "body",
        },
        children=tuple(section_nodes),
    )
    statute = IRStatute(
        statute_id=f"us-title-{document.title}",
        title=f"Title {document.title}",
        body=body,
        metadata={
            "jurisdiction": "us_federal",
            "source_locator": document.locator,
            "source_digest": source_digest,
            "source_year": document.year,
        },
    )
    return UscStructuredState(
        statute=statute,
        source_document=document,
        source_digest=source_digest,
        findings=tuple(findings),
    )


def uslm_bytes_to_structured_state(
    uslm_bytes: bytes,
    *,
    title: int,
    coordinate: ReleasePointCoordinate,
) -> UscStructuredState:
    """Parse one release-point USLM title and convert it to structured state."""

    digest = "sha256:" + hashlib.sha256(uslm_bytes).hexdigest()
    if digest != coordinate.digest:
        raise ValueError(
            f"{STRUCTURED_SOURCE_DIGEST_RULE_ID}: coordinate digest {coordinate.digest} "
            f"does not match bytes {digest}"
        )
    document = parse_uslm_title_document(
        uslm_bytes,
        title=title,
        year=coordinate.release_label,
        locator=coordinate.source_locator,
    )
    structural: dict[str, tuple[UscSubsectionNode, ...]] = {}
    findings: list[StructuredFinding] = []
    for section in document.sections:
        nodes, raw_findings = split_uslm_subsections(section, uslm_bytes)
        structural[section.section] = nodes
        findings.extend(
            StructuredFinding(
                rule_id=str(finding.get("rule_id", STRUCTURED_IR_CONVERSION_RULE_ID)),
                message=str(finding.get("reason", "USLM structural finding")),
                section_key=f"{title}:{section.section}",
                detail={key: value for key, value in finding.items() if key != "reason"},
            )
            for finding in raw_findings
        )
    state = source_document_to_ir(
        document,
        structural_nodes_by_section=structural,
        source_digest=digest,
    )
    return UscStructuredState(
        statute=state.statute,
        source_document=state.source_document,
        source_digest=state.source_digest,
        findings=(*state.findings, *findings),
    )


def structured_state_from_archive(
    archive: UsArchiveReader,
    *,
    coordinate: ReleasePointCoordinate,
    title: int,
) -> UscStructuredState:
    """Read a coordinate's exact bytes and convert them to structured state."""

    data = archive.get(coordinate.source_locator)
    if data is None:
        raise ValueError(
            f"{STRUCTURED_SOURCE_UNAVAILABLE_RULE_ID}: {coordinate.source_locator}"
        )
    return uslm_bytes_to_structured_state(data, title=title, coordinate=coordinate)


def _structured_parity_projection(node: IRNode) -> IRNode:
    """Drop only source-footing attrs before comparing legal-state structure."""

    return IRNode(
        kind=node.kind,
        label=node.label,
        text=node.text,
        attrs={
            key: value
            for key, value in node.attrs.items()
            if key not in _STRUCTURED_PARITY_SOURCE_ATTRS
        },
        children=tuple(_structured_parity_projection(child) for child in node.children),
    )


def compare_structured_after_release(
    replayed_root: IRNode,
    *,
    base_state: UscStructuredState,
    oracle_state: UscStructuredState,
    straddle: ReleasePointStraddle,
) -> StructuredStateParity:
    """Compare one structured replay result to a commensurate after release.

    Source digests are checked before the tree diff.  A blocked or mismatched
    straddle remains a typed comparison residual; no oracle text is used as a
    replacement state or as a target-resolution fallback.
    """

    base_coordinate = straddle.base
    if not straddle.comparable or base_coordinate is None:
        return StructuredStateParity(
            status=StructuredParityStatus.BLOCKED,
            rule_id=STRUCTURED_PARITY_BLOCKED_RULE_ID,
            reason=(
                f"{STRUCTURED_PARITY_BLOCKED_RULE_ID}: release-point straddle "
                f"is not comparable ({straddle.status.value})"
            ),
            base_source_digest=base_state.source_digest,
            oracle_source_digest=oracle_state.source_digest,
        )
    if base_state.source_digest != base_coordinate.digest:
        return StructuredStateParity(
            status=StructuredParityStatus.BLOCKED,
            rule_id=STRUCTURED_PARITY_BLOCKED_RULE_ID,
            reason=(
                f"{STRUCTURED_PARITY_BLOCKED_RULE_ID}: base state digest does not "
                "match the admitted base coordinate"
            ),
            base_source_digest=base_state.source_digest,
            oracle_source_digest=oracle_state.source_digest,
        )
    if oracle_state.source_digest != straddle.after.digest:
        return StructuredStateParity(
            status=StructuredParityStatus.BLOCKED,
            rule_id=STRUCTURED_PARITY_BLOCKED_RULE_ID,
            reason=(
                f"{STRUCTURED_PARITY_BLOCKED_RULE_ID}: oracle state digest does not "
                "match the admitted after coordinate"
            ),
            base_source_digest=base_state.source_digest,
            oracle_source_digest=oracle_state.source_digest,
        )
    replayed_projection = _structured_parity_projection(replayed_root)
    oracle_projection = _structured_parity_projection(oracle_state.root)
    changed_paths = diff_ir_paths_identity_pruned(
        replayed_projection,
        oracle_projection,
    )
    replayed_digest = structural_subtree_hash(replayed_projection)
    oracle_digest = structural_subtree_hash(oracle_projection)
    exact = not changed_paths
    return StructuredStateParity(
        status=(
            StructuredParityStatus.EXACT
            if exact
            else StructuredParityStatus.DIVERGENT
        ),
        rule_id=STRUCTURED_PARITY_RULE_ID,
        reason=(
            "structured replay root is structurally identical to the admitted "
            "after release"
            if exact
            else "structured replay differs from the admitted after release"
        ),
        base_source_digest=base_state.source_digest,
        oracle_source_digest=oracle_state.source_digest,
        replayed_tree_digest=replayed_digest,
        oracle_tree_digest=oracle_digest,
        changed_paths=changed_paths,
    )


def _tree_path_for_address(state: IRNode, address: LegalAddress) -> TreePath:
    if len(address.path) < 2 or address.path[0][0] != "title":
        raise ValueError(
            f"{STRUCTURED_TARGET_TITLE_RULE_ID}: US structured target must carry "
            "an explicit title/section address"
        )
    if address.path[0][1] != (state.label or ""):
        raise ValueError(
            f"{STRUCTURED_TARGET_TITLE_RULE_ID}: target title {address.path[0][1]!r} "
            f"does not match state title {state.label!r}"
        )
    return tuple((kind, label) for kind, label in address.path[1:])


def _replace_text(node: IRNode, text: str) -> IRNode:
    return IRNode(kind=node.kind, label=node.label, text=text, attrs=node.attrs, children=node.children)


def _subtree_nodes(
    node: IRNode,
    path: tuple[int, ...] = (),
) -> tuple[tuple[tuple[int, ...], IRNode], ...]:
    """Return the target subtree in source order with stable local paths."""

    entries: list[tuple[tuple[int, ...], IRNode]] = [(path, node)]
    entries.extend(
        descendant
        for index, child in enumerate(node.children)
        for descendant in _subtree_nodes(child, (*path, index))
    )
    return tuple(entries)


def _rebuild_subtree_text(
    node: IRNode,
    *,
    replacement_by_path: Mapping[tuple[int, ...], str],
    dropped_paths: frozenset[tuple[int, ...]],
    path: tuple[int, ...] = (),
) -> IRNode | None:
    """Rebuild one immutable subtree after a typed bounded text range."""

    if path in dropped_paths:
        return None
    children: list[IRNode] = []
    for index, child in enumerate(node.children):
        rebuilt = _rebuild_subtree_text(
            child,
            replacement_by_path=replacement_by_path,
            dropped_paths=dropped_paths,
            path=(*path, index),
        )
        if rebuilt is not None:
            children.append(rebuilt)
    return IRNode(
        kind=node.kind,
        label=node.label,
        text=replacement_by_path.get(path, node.text),
        attrs=node.attrs,
        children=tuple(children),
    )


def _apply_bounded_text_patch_to_subtree(
    node: IRNode,
    operation: LegalOperation,
) -> IRNode | None:
    """Apply a proved bounded selector across one target subtree.

    Annual USC trees keep a paragraph's chapeau and its subparagraphs as typed
    descendants.  A source ``strike ... through`` may therefore start in the
    chapeau and end in a descendant.  This helper keeps the operation inside the
    named target subtree, removes only the typed nodes in the bounded range, and
    carries the proven right-side suffix back to the start node.  It returns
    ``None`` when the selector has no descendant witness so the caller can use
    the ordinary node-local path.
    """

    patch = operation.text_patch
    if patch is None or patch.selector.end_match_text is None or not node.children:
        return None
    if not (
        RULE_STRIKE_INSERT_THROUGH_TAIL in operation.provenance_tags
        or RULE_STRIKE_INSERT_THROUGH_TAIL_PAYLOAD in operation.provenance_tags
        or RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT in operation.provenance_tags
    ):
        return None
    selector = patch.selector
    end_match_text = selector.end_match_text
    if not end_match_text:
        raise ValueError(f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: bounded end selector is empty")

    entries = _subtree_nodes(node)
    start_hits = [
        (index, offset)
        for index, (_path, candidate) in enumerate(entries)
        for offset in _find_all_literal(candidate.text, selector.match_text)
    ]
    if not start_hits:
        return None
    if selector.selection is not None:
        chosen = _us_explicit_hit_index(selector, len(start_hits))
        if chosen is None:
            raise ValueError(
                f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: Each is not a bounded start"
            )
        start_index, start_offset = start_hits[chosen]
    elif selector.occurrence_mode == "Last":
        start_index, start_offset = start_hits[-1]
    else:
        if selector.occurrence < 0 or selector.occurrence >= len(start_hits):
            raise ValueError(
                f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: bounded start occurrence "
                f"{selector.occurrence} is absent from target subtree"
            )
        start_index, start_offset = start_hits[selector.occurrence]

    start_node = entries[start_index][1]
    end_hits: list[tuple[int, int]] = []
    for index in range(start_index, len(entries)):
        candidate = entries[index][1]
        minimum = start_offset + len(selector.match_text) if index == start_index else 0
        end_hits.extend(
            (index, offset)
            for offset in _find_all_literal(candidate.text, end_match_text)
            if offset >= minimum
        )
    if not end_hits:
        raise ValueError(
            f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: bounded end anchor is absent "
            "or precedes the selected start"
        )
    if (
        RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT in operation.provenance_tags
    ):
        end_index, end_offset = end_hits[-1]
    else:
        if selector.end_occurrence >= len(end_hits):
            raise ValueError(
                f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: bounded end occurrence "
                f"{selector.end_occurrence} is absent from target subtree"
            )
        end_index, end_offset = end_hits[selector.end_occurrence]
    end_path, end_node = entries[end_index]
    end_position = end_offset + len(end_match_text)
    if (
        RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT in operation.provenance_tags
        and end_node.text[end_position:].strip()
    ):
        raise ValueError(
            f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: terminal bounded end "
            "anchor is not at the end of the target node"
        )

    start_path, _ = entries[start_index]
    replacement = patch.replacement or ""
    if start_index == end_index:
        new_text = (
            start_node.text[:start_offset]
            + replacement
            + start_node.text[end_position:]
        )
        rebuilt = _rebuild_subtree_text(
            node,
            replacement_by_path={start_path: new_text},
            dropped_paths=frozenset(),
        )
        if rebuilt is None:
            raise AssertionError("invariant violated: rebuilt is not None")
        return rebuilt
    if end_node.children:
        raise ValueError(
            f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: bounded end anchor lands on "
            "a container node with unowned descendants"
        )

    new_start_text = (
        start_node.text[:start_offset]
        + replacement
        + end_node.text[end_position:]
    )
    dropped_paths = frozenset(
        entries[index][0] for index in range(start_index + 1, end_index + 1)
    )
    rebuilt = _rebuild_subtree_text(
        node,
        replacement_by_path={start_path: new_start_text},
        dropped_paths=dropped_paths,
    )
    if rebuilt is None:
        raise AssertionError("invariant violated: rebuilt is not None")
    return rebuilt


def _find_all_literal(text: str, needle: str) -> tuple[int, ...]:
    if not needle:
        return ()
    offsets: list[int] = []
    start = 0
    while True:
        found = text.find(needle, start)
        if found < 0:
            return tuple(offsets)
        offsets.append(found)
        start = found + len(needle)


def _nodes_at_path(root: IRNode, path: TreePath) -> tuple[IRNode, ...]:
    """Resolve every exact path occurrence without label broadening."""

    current: tuple[IRNode, ...] = (root,)
    for kind, label in path:
        current = tuple(
            child
            for parent in current
            for child in parent.children
            if child.kind.value == kind and (child.label or "") == label
        )
        if not current:
            break
    return current


def _composed_node_surface(node: IRNode) -> str:
    """Return the parser's source-order, whitespace-normalized node surface.

    Annual USC section text is a typed aggregate while child ``IRNode.text``
    values retain their own markers.  This helper compares those two typed
    representations; it never scans amendment prose or derives legal action.
    """

    parts = tuple(
        candidate.text.strip()
        for path, candidate in _subtree_nodes(node)
        if path and candidate.text.strip()
    )
    return " ".join(parts)


def _section_aggregate_path(path: Sequence[tuple[str, str]]) -> TreePath | None:
    """Return the strict section ancestor of a body-relative operation path."""

    for index, (kind, _label) in enumerate(path):
        if kind == IRNodeKind.SECTION.value and index + 1 < len(path):
            return tuple(path[: index + 1])
    return None


def _composition_section_paths(operation: LegalOperation) -> tuple[TreePath, ...]:
    """Collect exact section ancestors affected by one typed operation."""

    paths: list[TreePath] = []
    for address in (operation.target, operation.anchor, operation.destination):
        if address is None:
            continue
        section_path = _section_aggregate_path(address.path)
        if section_path is not None and section_path not in paths:
            paths.append(section_path)
    return tuple(paths)


def _parent_composition_finding(
    section_path: TreePath,
    reason: str,
    *,
    detail: Mapping[str, str],
) -> StructuredFinding:
    """Build the blocking residual for an unproved aggregate-text rewrite."""

    return StructuredFinding(
        rule_id=STRUCTURED_PARENT_TEXT_COMPOSITION_UNRESOLVED_RULE_ID,
        message=(
            f"{STRUCTURED_PARENT_TEXT_COMPOSITION_UNRESOLVED_RULE_ID}: "
            f"{reason}"
        ),
        section_key=str(section_path),
        detail=dict(detail),
    )


def _synchronize_parent_section_text(
    before: IRNode,
    candidate: IRNode,
    operation: LegalOperation,
) -> _StructuredParentComposition:
    """Synchronize source-owned section aggregate text after child writes.

    ``UscSection.statutory_text`` is retained on the section node in addition
    to typed descendants.  A child operation therefore has one declared
    target and one derived section-text projection.  The projection is
    admitted only when the exact old composed surface occurs once in the
    source-owned section text; ambiguity or missing composition is a blocking
    finding, never a first-match repair.
    """

    if operation.action not in _STRUCTURED_PARENT_COMPOSITION_ACTIONS:
        return _StructuredParentComposition(state=candidate)
    current = candidate
    allowances: list[DeclaredMutationAllowance] = []
    for section_path in _composition_section_paths(operation):
        before_nodes = _nodes_at_path(before, section_path)
        candidate_nodes = _nodes_at_path(current, section_path)
        if len(before_nodes) != 1 or len(candidate_nodes) != 1:
            return _StructuredParentComposition(
                state=before,
                finding=_parent_composition_finding(
                    section_path,
                    "section aggregate path is absent or ambiguous",
                    detail={
                        "before_occurrences": str(len(before_nodes)),
                        "candidate_occurrences": str(len(candidate_nodes)),
                    },
                ),
            )
        before_section = before_nodes[0]
        candidate_section = candidate_nodes[0]
        old_surface = _composed_node_surface(before_section)
        new_surface = _composed_node_surface(candidate_section)
        if old_surface == new_surface:
            continue
        if not old_surface:
            return _StructuredParentComposition(
                state=before,
                finding=_parent_composition_finding(
                    section_path,
                    "old composed surface is empty",
                    detail={"new_surface_length": str(len(new_surface))},
                ),
            )
        occurrences = before_section.text.count(old_surface)
        if occurrences == 0:
            return _StructuredParentComposition(
                state=candidate,
                observations=(
                    StructuredFinding(
                        rule_id=STRUCTURED_PARENT_TEXT_COMPOSITION_PARTIAL_RULE_ID,
                        message=(
                            f"{STRUCTURED_PARENT_TEXT_COMPOSITION_PARTIAL_RULE_ID}: "
                            "section text is a typed partial source witness; "
                            "ancestor projection is not admitted"
                        ),
                        section_key=str(section_path),
                        detail={
                            "section_text_length": str(len(before_section.text)),
                            "composed_surface_length": str(len(old_surface)),
                            "composition_witness": "absent",
                        },
                    ),
                ),
            )
        if occurrences != 1:
            return _StructuredParentComposition(
                state=before,
                finding=_parent_composition_finding(
                    section_path,
                    "old composed surface is not unique in section text",
                    detail={
                        "occurrences": str(occurrences),
                        "surface_excerpt": old_surface[:360],
                    },
                ),
            )
        composed_text = before_section.text.replace(old_surface, new_surface, 1)
        try:
            outcome = replace_at_witnessed(
                current,
                section_path,
                _replace_text(candidate_section, composed_text),
                op_id=operation.op_id,
                helper="us_structured_state.apply.parent_text_composition",
            )
        except (MissingPathError, ValueError) as exc:
            return _StructuredParentComposition(
                state=before,
                finding=_parent_composition_finding(
                    section_path,
                    "section aggregate rewrite could not be witnessed",
                    detail={"error": str(exc)},
                ),
            )
        current = outcome.tree
        allowances.append(
            DeclaredMutationAllowance(
                kind="recovery_path",
                paths=(section_path,),
                rule_id=STRUCTURED_PARENT_TEXT_COMPOSITION_RULE_ID,
                note=(
                    "typed section aggregate projection from exact child surface; "
                    f"old/new lengths {len(old_surface)}/{len(new_surface)}"
                ),
            )
        )
    return _StructuredParentComposition(
        state=current,
        allowances=tuple(allowances),
    )


def _structured_parent_composition_allowance_valid(
    operation: LegalOperation,
    allowance: DeclaredMutationAllowance,
    before: IRNode,
    candidate: IRNode,
) -> bool:
    """Validate one section aggregate allowance against exact state paths."""

    if (
        allowance.kind != "recovery_path"
        or allowance.rule_id != STRUCTURED_PARENT_TEXT_COMPOSITION_RULE_ID
        or len(allowance.paths) != 1
    ):
        return False
    section_path = allowance.paths[0]
    if not section_path or section_path[-1][0] != IRNodeKind.SECTION.value:
        return False
    candidate_addresses = tuple(
        address
        for address in (operation.target, operation.anchor, operation.destination)
        if address is not None
    )
    if not any(
        len(section_path) < len(address.path)
        and tuple(address.path[: len(section_path)]) == section_path
        for address in candidate_addresses
    ):
        return False
    before_nodes = _nodes_at_path(before, section_path)
    candidate_nodes = _nodes_at_path(candidate, section_path)
    if len(before_nodes) != 1 or len(candidate_nodes) != 1:
        return False
    before_section = before_nodes[0]
    candidate_section = candidate_nodes[0]
    old_surface = _composed_node_surface(before_section)
    new_surface = _composed_node_surface(candidate_section)
    if not old_surface or old_surface == new_surface:
        return False
    if before_section.text.count(old_surface) != 1:
        return False
    expected_text = before_section.text.replace(old_surface, new_surface, 1)
    return candidate_section.text == expected_text


def us_occurrence_selection(
    occurrence: int,
    occurrence_mode: str = "Auto",
) -> TextOccurrenceSelection:
    """US legacy integer: -1 is every hit, 0 is the first hit only.

    ``occurrence_mode == "Last"`` is the rightmost hit once, including when the
    integer is -1. This is not the UK reading of those integers.
    """

    if occurrence_mode == "Last":
        return TextOccurrenceSelection.LAST
    if occurrence == -1:
        return TextOccurrenceSelection.EACH
    if occurrence == 0 or occurrence_mode == "First":
        return TextOccurrenceSelection.FIRST
    if occurrence > 0:
        return TextOccurrenceSelection.NTH
    raise ValueError(f"US occurrence {occurrence} is not a legacy selector")


def _us_explicit_hit_index(selector: TextSelector, hit_count: int) -> int | None:
    """Index of one explicit hit, or None when the selection replaces every hit.

    The legacy integer is not read here. ``NTH`` is 1-based.
    """

    choice = selector.selection
    if choice is None:
        raise ValueError("US explicit hit index requires a selection")
    if choice is TextOccurrenceSelection.EACH:
        return None
    if hit_count <= 0:
        raise ValueError(
            f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: match text is absent from target node"
        )
    if choice is TextOccurrenceSelection.LAST:
        return hit_count - 1
    if choice is TextOccurrenceSelection.FIRST:
        return 0
    if choice is TextOccurrenceSelection.NTH:
        index = selector.occurrence - 1
        if index < 0 or index >= hit_count:
            raise ValueError(
                f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: occurrence {selector.occurrence} "
                f"is absent from {hit_count} matches"
            )
        return index
    raise ValueError(
        f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: US text apply cannot apply {choice!r}"
    )


def _apply_text_patch(node: IRNode, operation: LegalOperation) -> IRNode:
    patch = operation.text_patch
    if patch is None:
        raise ValueError(f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: text patch carrier is absent")
    selector = patch.selector
    replacement = patch.replacement or ""
    text = node.text
    subtree_result = _apply_bounded_text_patch_to_subtree(node, operation)
    if subtree_result is not None:
        return subtree_result
    if selector.end_match_text is not None:
        end_match_text = selector.end_match_text
        if not end_match_text:
            raise ValueError(
                f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: bounded end selector is empty"
            )
        if selector.selection is None and (
            selector.occurrence < 0 or selector.occurrence >= text.count(selector.match_text)
        ):
            raise ValueError(
                f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: bounded start occurrence "
                f"{selector.occurrence} is absent from target node"
            )
        start_positions: list[int] = []
        start = 0
        while True:
            found = text.find(selector.match_text, start)
            if found < 0:
                break
            start_positions.append(found)
            start = found + len(selector.match_text)
        if selector.selection is not None:
            chosen = _us_explicit_hit_index(selector, len(start_positions))
            if chosen is None:
                raise ValueError(
                    f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: Each is not a bounded start"
                )
            selected_start = start_positions[chosen]
        else:
            selected_start = (
                start_positions[-1]
                if selector.occurrence_mode == "Last"
                else start_positions[selector.occurrence]
            )
        end_start = text.find(end_match_text, selected_start + len(selector.match_text))
        if end_start < 0:
            raise ValueError(
                f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: bounded end anchor is absent "
                "or precedes the selected start"
            )
        end_pos = end_start + len(end_match_text)
        if RULE_STRIKE_INSERT_THROUGH_TAIL_END_PUNCT in operation.provenance_tags:
            if text[end_pos:].strip():
                raise ValueError(
                    f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: terminal bounded end "
                    "anchor is not at the end of the target node"
                )
        return _replace_text(
            node,
            text[:selected_start] + replacement + text[end_pos:],
        )
    positions: list[int] = []
    start = 0
    while True:
        found = text.find(selector.match_text, start)
        if found < 0:
            break
        positions.append(found)
        start = found + len(selector.match_text)
    if not positions:
        raise ValueError(
            f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: match text is absent from target node"
        )
    if selector.selection is not None:
        chosen = _us_explicit_hit_index(selector, len(positions))
        if chosen is None:
            return _replace_text(node, text.replace(selector.match_text, replacement))
        selected = positions[chosen]
        return _replace_text(
            node,
            text[:selected] + replacement + text[selected + len(selector.match_text) :],
        )
    if selector.occurrence_mode == "Last":
        selected = positions[-1]
        return _replace_text(
            node,
            text[:selected] + replacement + text[selected + len(selector.match_text) :],
        )
    if selector.occurrence == -1:
        return _replace_text(node, text.replace(selector.match_text, replacement))
    occurrence = selector.occurrence
    if occurrence >= len(positions):
        raise ValueError(
            f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: occurrence {occurrence} is absent "
            f"from {len(positions)} matches"
        )
    selected = positions[occurrence]
    return _replace_text(
        node,
        text[:selected] + replacement + text[selected + len(selector.match_text) :],
    )


def _outcome_result(
    outcome: WriteOutcome,
    *,
    migration_rule_ids: tuple[str, ...] = (),
    recovery_rule_ids: tuple[str, ...] = (),
    landed_primary_path: TreePath | None = None,
) -> StructuredApplyResult:
    receipt = outcome.receipt
    if (
        migration_rule_ids
        or recovery_rule_ids
        or landed_primary_path is not None
    ):
        receipt = dataclass_replace(
            receipt,
            migration_rule_ids=(*receipt.migration_rule_ids, *migration_rule_ids),
            recovery_rule_ids=(*receipt.recovery_rule_ids, *recovery_rule_ids),
            landed_primary_path=landed_primary_path or receipt.landed_primary_path,
        )
    return StructuredApplyResult(
        state=outcome.tree,
        status=StructuredApplyStatus.APPLIED,
        receipt=receipt,
        audit_status=outcome.audit.audit_status,
    )


def _refused(state: IRNode, rule_id: str, message: str, *, section_key: str = "") -> StructuredApplyResult:
    return StructuredApplyResult(
        state=state,
        status=StructuredApplyStatus.REFUSED,
        finding=StructuredFinding(rule_id=rule_id, message=message, section_key=section_key),
    )


def _renamed_node(node: IRNode, label: str) -> IRNode:
    return IRNode(
        kind=node.kind,
        label=label,
        text=node.text,
        attrs=node.attrs,
        children=node.children,
    )


def _path_is_occupied(state: IRNode, path: TreePath) -> bool:
    return resolve(state, path) is not None


def _payload_source_kind(payload: IRNode) -> str:
    """Return the source-kind witness carried by a typed payload node."""

    source_kind = payload.attrs.get("source_kind")
    return source_kind if isinstance(source_kind, str) and source_kind else payload.kind.value


_STRUCTURAL_CHILD_PARENT_KINDS: Mapping[str, frozenset[str]] = {
    "subsection": frozenset({"section"}),
    "paragraph": frozenset({"subsection"}),
    "subparagraph": frozenset({"paragraph"}),
    "clause": frozenset({"subparagraph"}),
    "subclause": frozenset({"clause"}),
    "item": frozenset({"clause", "subclause"}),
    "sub-item": frozenset({"item"}),
}


def _single_structural_payload_child(payload: IRNode) -> IRNode | None:
    """Unwrap one source-owned structural child from a quoted content carrier."""

    if payload.kind is not IRNodeKind.CONTENT or len(payload.children) != 1:
        return None
    child = payload.children[0]
    return child if child.label and _payload_source_kind(child) in _STRUCTURAL_CHILD_PARENT_KINDS else None


def _single_section_payload_child(payload: IRNode) -> IRNode | None:
    """Unwrap one source-owned SECTION from a quoted content carrier.

    Whole-section INSERT/REPLACE instructions use the same typed ``CONTENT``
    carrier as child inserts, but a section is a root-level payload rather than
    a child under ``_STRUCTURAL_CHILD_PARENT_KINDS``.  Admit exactly one
    labelled section; multiple children remain refused so a broad carrier can
    never smuggle siblings into a single destination.
    """

    if payload.kind is not IRNodeKind.CONTENT or len(payload.children) != 1:
        return None
    child = payload.children[0]
    if child.kind is not IRNodeKind.SECTION or not child.label:
        return None
    return child if _payload_source_kind(child) == IRNodeKind.SECTION.value else None


def _append_child_operation(
    state: IRNode,
    operation: LegalOperation,
    host_path: TreePath,
    payload: IRNode,
) -> StructuredApplyResult:
    """Append one proved structural child under an exact host target."""

    child = _single_structural_payload_child(payload)
    if child is None:
        return _refused(
            state,
            STRUCTURED_CHILD_APPEND_REJECTED_RULE_ID,
            f"{STRUCTURED_CHILD_APPEND_REJECTED_RULE_ID}: append requires one "
            "labeled typed child in a quoted content carrier",
            section_key=str(operation.target),
        )
    child_source_kind = _payload_source_kind(child)
    host_kind = host_path[-1][0] if host_path else ""
    if host_kind not in _STRUCTURAL_CHILD_PARENT_KINDS.get(child_source_kind, frozenset()):
        return _refused(
            state,
            STRUCTURED_CHILD_APPEND_REJECTED_RULE_ID,
            f"{STRUCTURED_CHILD_APPEND_REJECTED_RULE_ID}: child kind "
            f"{child_source_kind!r} is not a proved child of host kind {host_kind!r}",
            section_key=str(operation.target),
        )
    destination = host_path + ((child.kind.value, child.label or ""),)
    if _path_is_occupied(state, destination):
        return _refused(
            state,
            STRUCTURED_OCCUPIED_DESTINATION_RULE_ID,
            f"{STRUCTURED_OCCUPIED_DESTINATION_RULE_ID}: append destination "
            f"{destination!r} is occupied",
            section_key=str(operation.target),
        )
    try:
        host = resolve_required(state, host_path)
        if any(existing.kind is not child.kind for existing in host.children):
            return _refused(
                state,
                STRUCTURED_CHILD_APPEND_REJECTED_RULE_ID,
                f"{STRUCTURED_CHILD_APPEND_REJECTED_RULE_ID}: host children have "
                "mixed kinds, so source-order append is not proved",
                section_key=str(operation.target),
            )
        if host.children:
            anchor = host.children[-1]
            if not anchor.label:
                return _refused(
                    state,
                    STRUCTURED_CHILD_APPEND_REJECTED_RULE_ID,
                    f"{STRUCTURED_CHILD_APPEND_REJECTED_RULE_ID}: final host child "
                    "has no stable label for an append witness",
                    section_key=str(operation.target),
                )
            outcome = insert_relative_witnessed(
                state,
                host_path,
                anchor.label,
                child,
                before=False,
                op_id=operation.op_id,
                helper="us_structured_state.apply.child_append",
            )
        else:
            outcome = insert_sorted_witnessed(
                state,
                host_path,
                child,
                op_id=operation.op_id,
                helper="us_structured_state.apply.child_append",
            )
    except (MissingPathError, ValueError) as exc:
        return _refused(
            state,
            STRUCTURED_CHILD_APPEND_REJECTED_RULE_ID,
            f"{STRUCTURED_CHILD_APPEND_REJECTED_RULE_ID}: append was not admitted: {exc}",
            section_key=str(operation.target),
        )
    return _outcome_result(
        outcome,
        landed_primary_path=destination,
    )


def _project_insert_payload(
    payload: IRNode,
    *,
    target_kind: str,
) -> IRNode | None:
    """Project a one-child quotedContent carrier to its typed insert payload."""

    if payload.kind is IRNodeKind.CONTENT:
        child = _single_structural_payload_child(payload)
        if child is None:
            child = _single_section_payload_child(payload)
        if child is None or _payload_source_kind(child) != target_kind:
            return None
        return child
    return payload if _payload_source_kind(payload) == target_kind else None


def _insert_operation(
    state: IRNode,
    operation: LegalOperation,
    path: TreePath,
) -> StructuredApplyResult:
    payload = operation.payload
    if payload is None:
        return _refused(
            state,
            STRUCTURED_UNSUPPORTED_ACTION_RULE_ID,
            f"{STRUCTURED_UNSUPPORTED_ACTION_RULE_ID}: insert payload is absent",
            section_key=str(operation.target),
        )
    if not path:
        return _refused(
            state,
            STRUCTURED_TARGET_MISSING_RULE_ID,
            f"{STRUCTURED_TARGET_MISSING_RULE_ID}: insert target path is empty",
            section_key=str(operation.target),
        )
    if operation.anchor == operation.target and payload.kind is IRNodeKind.CONTENT:
        return _append_child_operation(state, operation, path, payload)
    parent_path = path[:-1]
    target_kind, target_label = path[-1]
    projected_payload = _project_insert_payload(payload, target_kind=target_kind)
    if projected_payload is None:
        return _refused(
            state,
            STRUCTURED_PAYLOAD_PROJECTION_RULE_ID,
            f"{STRUCTURED_PAYLOAD_PROJECTION_RULE_ID}: payload kind "
            f"{_payload_source_kind(payload)!r} "
            f"does not match target kind {target_kind!r}",
            section_key=str(operation.target),
        )
    payload = projected_payload
    try:
        resolve_required(state, parent_path)
    except MissingPathError as exc:
        return _refused(
            state,
            STRUCTURED_TARGET_MISSING_RULE_ID,
            f"{STRUCTURED_TARGET_MISSING_RULE_ID}: insert parent is absent: {exc}",
            section_key=str(operation.target),
        )
    if _path_is_occupied(state, path):
        return _refused(
            state,
            STRUCTURED_OCCUPIED_DESTINATION_RULE_ID,
            f"{STRUCTURED_OCCUPIED_DESTINATION_RULE_ID}: destination {path!r} is occupied",
            section_key=str(operation.target),
        )
    if operation.anchor is not None:
        try:
            anchor_path = _tree_path_for_address(state, operation.anchor)
            resolve_required(state, anchor_path)
        except (ValueError, MissingPathError) as exc:
            return _refused(
                state,
                STRUCTURED_TARGET_MISSING_RULE_ID,
                f"{STRUCTURED_TARGET_MISSING_RULE_ID}: insert anchor is unresolved: {exc}",
                section_key=str(operation.target),
            )
        if anchor_path[:-1] != parent_path or anchor_path[-1][0] != target_kind:
            return _refused(
                state,
                STRUCTURED_TARGET_MISSING_RULE_ID,
                f"{STRUCTURED_TARGET_MISSING_RULE_ID}: anchor and destination do not "
                "share an exact sibling parent",
                section_key=str(operation.target),
            )
    try:
        if operation.anchor is not None:
            before = "before" in (operation.witness_rule_id or "")
            outcome = insert_relative_witnessed(
                state,
                parent_path,
                operation.anchor.path[-1][1],
                payload,
                before=before,
                op_id=operation.op_id,
                helper="us_structured_state.apply.insert_relative",
            )
        else:
            outcome = insert_sorted_witnessed(
                state,
                parent_path,
                payload,
                op_id=operation.op_id,
                helper="us_structured_state.apply.insert",
            )
    except (MissingPathError, ValueError) as exc:
        return _refused(
            state,
            STRUCTURED_TARGET_MISSING_RULE_ID,
            f"{STRUCTURED_TARGET_MISSING_RULE_ID}: insert was not admitted: {exc}",
            section_key=str(operation.target),
        )
    return _outcome_result(
        outcome,
        landed_primary_path=path,
    )


def _renumber_operation(
    state: IRNode,
    operation: LegalOperation,
    path: TreePath,
) -> StructuredApplyResult:
    if operation.destination is None:
        return _refused(
            state,
            STRUCTURED_MIGRATION_RULE_ID,
            f"{STRUCTURED_MIGRATION_RULE_ID}: renumber destination is absent",
            section_key=str(operation.target),
        )
    try:
        destination = _tree_path_for_address(state, operation.destination)
        source = resolve_required(state, path)
    except (ValueError, MissingPathError) as exc:
        return _refused(
            state,
            STRUCTURED_TARGET_MISSING_RULE_ID,
            f"{STRUCTURED_TARGET_MISSING_RULE_ID}: renumber source/destination unresolved: {exc}",
            section_key=str(operation.target),
        )
    if destination[:-1] != path[:-1] or destination[-1][0] != path[-1][0]:
        return _refused(
            state,
            STRUCTURED_MIGRATION_RULE_ID,
            f"{STRUCTURED_MIGRATION_RULE_ID}: only same-parent relabels are admitted",
            section_key=str(operation.target),
        )
    if destination != path and _path_is_occupied(state, destination):
        return _refused(
            state,
            STRUCTURED_OCCUPIED_DESTINATION_RULE_ID,
            f"{STRUCTURED_OCCUPIED_DESTINATION_RULE_ID}: renumber destination {destination!r} is occupied",
            section_key=str(operation.target),
        )
    if source is None:
        raise AssertionError("invariant violated: source is not None")
    outcome = replace_at_witnessed(
        state,
        path,
        _renamed_node(source, destination[-1][1]),
        op_id=operation.op_id,
        helper="us_structured_state.apply.renumber",
    )
    return _outcome_result(
        outcome,
        migration_rule_ids=(STRUCTURED_MIGRATION_RULE_ID,),
        landed_primary_path=destination,
    )


def _move_operation(
    state: IRNode,
    operation: LegalOperation,
    path: TreePath,
) -> StructuredApplyResult:
    if operation.destination is None:
        return _refused(
            state,
            STRUCTURED_MOVE_RULE_ID,
            f"{STRUCTURED_MOVE_RULE_ID}: move destination is absent",
            section_key=str(operation.target),
        )
    try:
        destination = _tree_path_for_address(state, operation.destination)
        resolve_required(state, destination[:-1])
        resolve_required(state, path)
    except (ValueError, MissingPathError) as exc:
        return _refused(
            state,
            STRUCTURED_TARGET_MISSING_RULE_ID,
            f"{STRUCTURED_TARGET_MISSING_RULE_ID}: move source/destination unresolved: {exc}",
            section_key=str(operation.target),
        )
    if destination[-1][0] != path[-1][0]:
        return _refused(
            state,
            STRUCTURED_MOVE_RULE_ID,
            f"{STRUCTURED_MOVE_RULE_ID}: move destination kind differs from source",
            section_key=str(operation.target),
        )
    try:
        outcome = move_at_witnessed(
            state,
            path,
            destination[:-1],
            destination_label=destination[-1][1],
            op_id=operation.op_id,
            helper="us_structured_state.apply.move",
        )
    except (MissingPathError, ValueError) as exc:
        rule_id = (
            STRUCTURED_OCCUPIED_DESTINATION_RULE_ID
            if "occupied" in str(exc)
            else STRUCTURED_MOVE_RULE_ID
        )
        return _refused(state, rule_id, f"{rule_id}: {exc}", section_key=str(operation.target))
    return _outcome_result(
        outcome,
        migration_rule_ids=(STRUCTURED_MOVE_RULE_ID,),
        landed_primary_path=destination,
    )


def _apply_us_structured_operation_direct(
    state: IRNode,
    operation: LegalOperation,
) -> StructuredApplyResult:
    """Materialize one supported operation through witnessed core ``tree_ops``.

    The pilot supports typed replace, repeal, insert, renumber, move, and text-patch operations.  Every
    mutation returns a local receipt/audit pair for the materializer boundary;
    the public wrapper below routes the resulting candidate through the
    universal apply seam, which owns the returned receipt and invariant account.
    Unsupported or unresolved operations remain visible as typed refusals.
    """

    try:
        path = _tree_path_for_address(state, operation.target)
    except ValueError as exc:
        return _refused(state, STRUCTURED_TARGET_TITLE_RULE_ID, str(exc))
    target: IRNode | None = None
    if operation.action is StructuralAction.INSERT:
        try:
            resolve_required(state, path[:-1])
        except MissingPathError as exc:
            return _refused(
                state,
                STRUCTURED_TARGET_MISSING_RULE_ID,
                f"{STRUCTURED_TARGET_MISSING_RULE_ID}: {exc}",
                section_key=str(operation.target),
            )
    else:
        try:
            target = resolve_required(state, path)
        except MissingPathError as exc:
            return _refused(
                state,
                STRUCTURED_TARGET_MISSING_RULE_ID,
                f"{STRUCTURED_TARGET_MISSING_RULE_ID}: {exc}",
                section_key=str(operation.target),
            )

    if operation.action is StructuralAction.INSERT:
        return _insert_operation(state, operation, path)
    if operation.action is StructuralAction.RENUMBER:
        return _renumber_operation(state, operation, path)
    if operation.action is StructuralAction.MOVE:
        return _move_operation(state, operation, path)

    if operation.action is StructuralAction.REPLACE:
        if operation.payload is None:
            return _refused(
                state,
                STRUCTURED_UNSUPPORTED_ACTION_RULE_ID,
                "replace operation has no typed payload",
                section_key=str(operation.target),
            )
        projected_payload = _project_insert_payload(
            operation.payload,
            target_kind=path[-1][0],
        )
        if projected_payload is None:
            return _refused(
                state,
                STRUCTURED_PAYLOAD_PROJECTION_RULE_ID,
                f"{STRUCTURED_PAYLOAD_PROJECTION_RULE_ID}: replacement payload "
                f"kind {_payload_source_kind(operation.payload)!r} does not match "
                f"target kind {path[-1][0]!r}",
                section_key=str(operation.target),
            )
        return _outcome_result(
            replace_at_witnessed(
                state,
                path,
                projected_payload,
                op_id=operation.op_id,
                helper="us_structured_state.apply.replace",
            )
        )
    if operation.action is StructuralAction.REPEAL:
        return _outcome_result(
            remove_at_witnessed(
                state,
                path,
                op_id=operation.op_id,
                helper="us_structured_state.apply.repeal",
            )
        )
    if operation.action is StructuralAction.TEXT_PATCH:
        try:
            if target is None:
                raise AssertionError("invariant violated: target is not None")
            replacement = _apply_text_patch(target, operation)
        except ValueError as exc:
            return _refused(
                state,
                STRUCTURED_TEXT_SELECTOR_RULE_ID,
                str(exc),
                section_key=str(operation.target),
            )
        return _outcome_result(
            replace_at_witnessed(
                state,
                path,
                replacement,
                op_id=operation.op_id,
                helper="us_structured_state.apply.text_patch",
            )
        )
    return _refused(
        state,
        STRUCTURED_UNSUPPORTED_ACTION_RULE_ID,
        f"{STRUCTURED_UNSUPPORTED_ACTION_RULE_ID}: action {operation.action.value!r} "
        "is outside the Stage 2 pilot",
        section_key=str(operation.target),
    )


def _structured_relative_address(
    address: LegalAddress,
    state: IRNode,
) -> LegalAddress:
    """Project an explicit title address into the body-root IR coordinate."""

    _tree_path_for_address(state, address)
    return dataclass_replace(
        address,
        path=address.path[1:],
        ordinals=tuple((index - 1, ordinal) for index, ordinal in address.ordinals if index > 0),
    )


def _structured_body_operation(
    state: IRNode,
    operation: LegalOperation,
) -> LegalOperation:
    """Build the seam's body-relative operation without dropping source proof."""

    return dataclass_replace(
        operation,
        target=_structured_relative_address(operation.target, state),
        anchor=(
            _structured_relative_address(operation.anchor, state)
            if operation.anchor is not None
            else None
        ),
        destination=(
            _structured_relative_address(operation.destination, state)
            if operation.destination is not None
            else None
        ),
    )


def _structured_source_operation(
    state: IRNode,
    operation: LegalOperation,
) -> LegalOperation:
    """Restore the title coordinate before frontend materialization."""

    title = state.label or ""

    def restore(address: LegalAddress | None) -> LegalAddress | None:
        if address is None:
            return None
        return dataclass_replace(
            address,
            path=(("title", title), *address.path),
            ordinals=tuple((index + 1, ordinal) for index, ordinal in address.ordinals),
        )

    return dataclass_replace(
        operation,
        target=restore(operation.target),
        anchor=restore(operation.anchor),
        destination=restore(operation.destination),
    )


def _structured_materializer(
    state: IRNode,
    operation: LegalOperation,
) -> MaterializeResult[IRNode]:
    """Adapt the typed structured materializer to the universal seam waist."""

    source_operation = _structured_source_operation(state, operation)
    direct = _apply_us_structured_operation_direct(state, source_operation)
    findings: tuple[object, ...] = (
        (direct.finding,) if direct.finding is not None else ()
    )
    if not direct.applied:
        return MaterializeResult[IRNode](
            new_state=state,
            findings=cast(tuple[Finding, ...], findings),
            applied=False,
        )
    composed = _synchronize_parent_section_text(state, direct.state, operation)
    if composed.finding is not None:
        return MaterializeResult[IRNode](
            new_state=state,
            findings=cast(tuple[Finding, ...], (*findings, composed.finding)),
            applied=False,
        )
    changed = tuple(
        path
        for path in _changed_paths(state, composed.state)
    )
    if not changed:
        return MaterializeResult[IRNode](
            new_state=state,
            findings=cast(tuple[Finding, ...], (*findings, *composed.observations)),
            applied=False,
            no_op=NoOpRecord(
                rule_id=STRUCTURED_APPLY_NOOP_RULE_ID,
                reason_code="content_identical_materialization",
            ),
        )
    return MaterializeResult[IRNode](
        new_state=composed.state,
        findings=cast(tuple[Finding, ...], (*findings, *composed.observations)),
        applied=True,
        declared_recovery_allowances=composed.allowances,
    )


def _changed_paths(before: IRNode, after: IRNode) -> tuple[TreePath, ...]:
    return diff_ir_paths_identity_pruned(before, after)


def _structured_receipt_landed_path(
    operation: LegalOperation,
    observed_paths: tuple[TreePath, ...],
) -> TreePath | None:
    """Project a host-scoped child insert onto its unique observed child.

    The callback receives only the already-typed body-relative operation and
    the core diff.  It cannot authorize a path or infer one from source text;
    the core receipt seam additionally rejects any path outside that observed
    region.  Returning ``None`` leaves the ordinary bound-target receipt intact.
    """

    if (
        operation.action is not StructuralAction.INSERT
        or operation.anchor != operation.target
        or operation.payload is None
        or operation.payload.kind is not IRNodeKind.CONTENT
    ):
        return None
    host_path: TreePath = tuple(operation.target.path)
    child = _single_structural_payload_child(operation.payload)
    if child is None or not child.label:
        return None
    candidate = host_path + ((child.kind.value, child.label),)
    return candidate if any(path == host_path for path in observed_paths) else None


def _structured_operation_assessment(
    operation: LegalOperation,
) -> ExecutionAuthorization | None:
    """Non-granting assessment for an already-typed structured US operation.

    The structured pilot only admits operations that already carry a typed
    action and a non-empty target path.  The assessment is evidence for the
    phase-local admission validator; it is not a portable mutation permit.
    """

    if operation.execution_authorization is not None:
        return operation.execution_authorization
    if not operation.target.path:
        return None
    return ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="typed_us_structured_operation_assessment",
        authorization_rule_id="us_federal.structured_state.typed_operation.v1",
        owner_phase="us_federal.structured.apply",
        strict_disposition="record",
        quirks_disposition=QuirksDisposition.RECORD,
        required_proofs=("typed_action", "non_empty_target_path"),
        safe_default="execute_only_after_phase_local_admission",
        forbidden_shortcuts=(
            "raw_xml_mutation_outside_structured_seam",
            "portable_execution_authorization_boolean",
        ),
        detail={
            "frontend": "us_federal.structured_state",
            "op_id": operation.op_id,
            "action": operation.action.value,
        },
    )


def _structured_apply_profile() -> ApplyProfile[IRNode]:
    return ApplyProfile(
        jurisdiction="us_federal",
        materializer=_structured_materializer,
        boundary_mode="block",
        recovery_allowance_validator=_structured_parent_composition_allowance_valid,
        renumber_migration_rule_ids=(STRUCTURED_MIGRATION_RULE_ID,),
        receipt_helper_prefix="us_structured_state.apply",
        receipt_landed_path_resolver=_structured_receipt_landed_path,
        receipt_landed_path_rule_id=STRUCTURED_CHILD_APPEND_RULE_ID,
        authorization_resolver=_structured_operation_assessment,
        phase_local_admission_validator=default_phase_local_admission,
        phase_local_admission_mode="block",
    )


def _structured_apply_result(
    applied: AppliedOp[IRNode],
    operation: LegalOperation,
    *,
    receipt_operation: LegalOperation,
) -> StructuredApplyResult:
    finding = next(
        (candidate for candidate in applied.findings if isinstance(candidate, StructuredFinding)),
        None,
    )
    if not applied.applied and finding is None and applied.outcome.no_op_record is None:
        rejection_codes = ",".join(
            applied.invariant_account.invariant_rejection_codes
        ) or "materializer_refused"
        finding = StructuredFinding(
            rule_id=STRUCTURED_APPLY_SEAM_REJECTED_RULE_ID,
            message=(
                f"{STRUCTURED_APPLY_SEAM_REJECTED_RULE_ID}: universal apply seam "
                f"did not admit operation ({rejection_codes})"
            ),
            section_key=str(operation.target),
            detail={"rejection_codes": rejection_codes},
        )
    receipt = applied.write_receipt
    if receipt is not None and receipt_operation.action is StructuralAction.MOVE:
        destination = receipt_operation.destination
        if destination is not None:
            receipt = dataclass_replace(
                receipt,
                landed_primary_path=destination.path,
                migration_rule_ids=(*receipt.migration_rule_ids, STRUCTURED_MOVE_RULE_ID),
            )
    status = (
        StructuredApplyStatus.APPLIED
        if applied.applied
        else StructuredApplyStatus.NO_OP
        if applied.outcome.no_op_record is not None
        else StructuredApplyStatus.REFUSED
    )
    return StructuredApplyResult(
        state=applied.new_state,
        status=status,
        receipt=receipt,
        audit_status=applied.invariant_account.mutation_boundary_status,
        finding=finding,
        invariant_account=applied.invariant_account,
        coverage_delta=applied.coverage_delta,
        observations=applied.observations,
        outcome=applied.outcome,
    )


def apply_us_structured_operation(
    state: IRNode,
    operation: LegalOperation,
) -> StructuredApplyResult:
    """Apply one typed operation through the universal core apply seam."""

    try:
        body_operation = _structured_body_operation(state, operation)
    except ValueError as exc:
        rule_id = (
            STRUCTURED_TARGET_TITLE_RULE_ID
            if STRUCTURED_TARGET_TITLE_RULE_ID in str(exc)
            else STRUCTURED_TARGET_MISSING_RULE_ID
        )
        return _refused(state, rule_id, str(exc), section_key=str(operation.target))
    applied = apply_op(
        state,
        body_operation,
        provenance=body_operation.source,
        profile=_structured_apply_profile(),
        source_statute=(
            body_operation.source.statute_id
            if body_operation.source is not None
            else ""
        ),
    )
    return _structured_apply_result(
        applied,
        operation,
        receipt_operation=body_operation,
    )


def apply_us_structured_operations(
    state: IRNode,
    operations: Sequence[LegalOperation],
    *,
    dependencies: Sequence[StructuredDependency] = (),
) -> StructuredBatchResult:
    """Apply a source-ordered batch while enforcing proved predecessor edges.

    The function never topologically reorders a caller's source stream.  A
    successor presented before its witnessed predecessor is refused and remains
    in the result account; this preserves the distinction between a source-order
    dependency and Python/list iteration order.
    """

    by_successor: dict[str, tuple[StructuredDependency, ...]] = {}
    known_ids = {operation.op_id for operation in operations}
    if len(known_ids) != len(operations):
        raise ValueError(
            f"{STRUCTURED_DEPENDENCY_RULE_ID}: duplicate operation IDs cannot be ordered"
        )
    for dependency in dependencies:
        if not isinstance(dependency, StructuredDependency):
            raise TypeError(
                f"{STRUCTURED_DEPENDENCY_RULE_ID}: dependencies must contain "
                "StructuredDependency values"
            )
        if dependency.predecessor_op_id not in known_ids:
            raise ValueError(
                f"{STRUCTURED_DEPENDENCY_RULE_ID}: dependency predecessor "
                f"{dependency.predecessor_op_id!r} is not in the batch"
            )
        if dependency.successor_op_id not in known_ids:
            raise ValueError(
                f"{STRUCTURED_DEPENDENCY_RULE_ID}: dependency successor "
                f"{dependency.successor_op_id!r} is not in the batch"
            )
        by_successor[dependency.successor_op_id] = (
            *by_successor.get(dependency.successor_op_id, ()),
            dependency,
        )

    current = state
    results: list[StructuredApplyResult] = []
    applied_ids: set[str] = set()
    for operation in operations:
        blockers = tuple(
            dependency
            for dependency in by_successor.get(operation.op_id, ())
            if dependency.predecessor_op_id not in applied_ids
        )
        if blockers:
            result = _refused(
                current,
                STRUCTURED_DEPENDENCY_RULE_ID,
                f"{STRUCTURED_DEPENDENCY_RULE_ID}: predecessor(s) "
                + ", ".join(
                    dependency.predecessor_op_id for dependency in blockers
                )
                + " must land before successor",
                section_key=str(operation.target),
            )
        else:
            result = apply_us_structured_operation(current, operation)
            if result.applied:
                current = result.state
                applied_ids.add(operation.op_id)
            elif result.no_op:
                # A witnessed no-op still completed its source instruction and
                # therefore supplies the post-state on which a dependent
                # selector may be evaluated.  Treating it as absent would turn
                # a valid dependency into an order-only refusal.
                applied_ids.add(operation.op_id)
        results.append(result)
    return StructuredBatchResult(
        state=current,
        results=tuple(results),
        dependencies=tuple(dependencies),
    )


def run_us_structured_release_point_pilot(
    archive: UsArchiveReader,
    *,
    title: int,
    candidates: Sequence[ReleasePointCoordinate],
    after: ReleasePointCoordinate,
    required_laws: Sequence[PublicLawRef],
    operations: Sequence[LegalOperation] = (),
    dependencies: Sequence[StructuredDependency] = (),
) -> StructuredReleasePointPilot:
    """Run one release-point source→state→parity pilot.

    The source coordinate and digest are checked before parsing.  Straddle
    admission is the first gate: if it is not exact, neither the after tree nor
    an unproved candidate is allowed to become the replay base.  Once admitted,
    both USLM documents are parsed through :func:`parse_uslm_title_document`,
    operations are applied through the universal core seam, and the resulting
    state is compared to the independent after release.
    """

    if title <= 0:
        raise ValueError("run_us_structured_release_point_pilot.title must be positive")
    required_input = tuple(required_laws)
    if any(not isinstance(law, PublicLawRef) for law in required_input):
        raise TypeError(
            "run_us_structured_release_point_pilot required_laws must contain "
            "PublicLawRef values"
        )
    required = tuple(sorted(set(required_input)))
    candidate_tuple = tuple(candidates)
    if any(not isinstance(coordinate, ReleasePointCoordinate) for coordinate in candidate_tuple):
        raise TypeError("run_us_structured_release_point_pilot candidates must be ReleasePointCoordinate values")
    if not isinstance(after, ReleasePointCoordinate):
        raise TypeError("run_us_structured_release_point_pilot after must be ReleasePointCoordinate")
    if after.title_code != str(title).lower():
        straddle = ReleasePointStraddle(
            status=StraddleStatus.INCOMMENSURATE,
            after=after,
            candidates=(),
            required_laws=required,
            reason=(
                f"{STRUCTURED_PILOT_BLOCKED_RULE_ID}: after title {after.title_code!r} "
                f"does not match requested title {title!r}"
            ),
        )
        return StructuredReleasePointPilot(
            title=title,
            required_laws=required,
            candidates=candidate_tuple,
            after=after,
            straddle=straddle,
            status=StructuredPilotStatus.BLOCKED,
            rule_id=STRUCTURED_PILOT_BLOCKED_RULE_ID,
            reason=straddle.reason,
        )

    straddle = resolve_straddle(
        candidate_tuple,
        after,
        required_laws=required,
        title_code=str(title),
    )
    if not straddle.comparable or straddle.base is None:
        return StructuredReleasePointPilot(
            title=title,
            required_laws=required,
            candidates=candidate_tuple,
            after=after,
            straddle=straddle,
            status=StructuredPilotStatus.BLOCKED,
            rule_id=STRUCTURED_PILOT_BLOCKED_RULE_ID,
            reason=straddle.reason,
        )

    base_state = structured_state_from_archive(
        archive,
        coordinate=straddle.base,
        title=title,
    )
    oracle_state = structured_state_from_archive(
        archive,
        coordinate=after,
        title=title,
    )
    batch = apply_us_structured_operations(
        base_state.root,
        tuple(operations),
        dependencies=tuple(dependencies),
    )
    parity = compare_structured_after_release(
        batch.state,
        base_state=base_state,
        oracle_state=oracle_state,
        straddle=straddle,
    )
    if any(result.status is StructuredApplyStatus.REFUSED for result in batch.results):
        status = StructuredPilotStatus.REFUSED
        reason = (
            f"{STRUCTURED_PILOT_REFUSED_RULE_ID}: one or more typed operations "
            "were refused before after-release comparison"
        )
    elif parity.status is StructuredParityStatus.EXACT:
        status = StructuredPilotStatus.EXACT
        reason = parity.reason
    else:
        status = StructuredPilotStatus.DIVERGENT
        reason = parity.reason
    return StructuredReleasePointPilot(
        title=title,
        required_laws=required,
        candidates=candidate_tuple,
        after=after,
        straddle=straddle,
        status=status,
        base_state=base_state,
        oracle_state=oracle_state,
        batch=batch,
        parity=parity,
        reason=reason,
    )
