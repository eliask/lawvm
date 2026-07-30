"""Evidence-only binding from FI ClauseAST groups to canonical operations.

This narrow seam answers one question: which exact canonical operations did the
real producer emit for the typed members of a source ``VerbGroup``?  It does not
assert that the group is an atomic legal execution subject, modify either
representation, or feed replay.  Qualification fails closed when either side is
not uniquely and totally accounted for.

Lifecycle (AGENTS.md §2.6a): the real ``2026/87`` occurrence is the first
production witness.  Bank only the exact binding account, opt-in sink, and
falsifiers.  Stop before a generic group ontology/schema or any atomic
execution/admission claim.  Replacement parity requires the durable
occurrence/candidate owner to reproduce every qualified binding, residual, and
noninterference assertion here; delete this module and sink plumbing when that
owner consumes the seam.  If a second heterogeneous case needs materially more
pilot plumbing before that owner exists, stop for architecture review.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import json

from lawvm.core.clause_ast import ClauseAST, RefAmend, ScopedBlock, VerbGroup
from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.phase_result import Finding
from lawvm.core.parse_witness import parse_witness_to_dict
from lawvm.core.promotion_chain_carriers.execution_subject import (
    UnrepresentableSubjectError,
    closed_legal_operation_projection,
)
from lawvm.core.promotion_chain_carriers.hashing import (
    JsonValue,
    canonical_json_hash,
    is_content_hash,
)
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.finland.johtolause.api import ClauseParseResult
from lawvm.finland.fallback_op_ids import intrinsic_operation_id_v1
from lawvm.finland.execution_subject_adapter import (
    extract_closed_executable_operation,
)
from lawvm.finland.ops import ResolvedOp
from lawvm.substrate.canonical_json import nfc

FI_SOURCE_GROUP_BINDING_RULE_ID = "fi.source_group.canonical_binding.v1"
FI_SOURCE_GROUP_BINDING_SCHEMA = "lawvm.fi.source_group_binding.v1"
FI_SOURCE_GROUP_BINDING_PILOT_AMENDMENT_ID = "2026/87"

FI_SOURCE_GROUP_BINDING_QUALIFIED = "EVID.FI_SOURCE_GROUP_BINDING_QUALIFIED"
FI_SOURCE_GROUP_BINDING_UNQUALIFIED = "EVID.FI_SOURCE_GROUP_BINDING_UNQUALIFIED"


class FiSourceGroupExecutionStatus(StrEnum):
    """What this evidence says about execution semantics."""

    ATOMICITY_UNPROVED = "source_group_atomicity_unproved"


@dataclass(frozen=True, slots=True)
class _MemberKey:
    action: StructuralAction
    target: LegalAddress
    anchor: LegalAddress | None
    rule_id: str
    source_span: tuple[int, int]
    parse_witness_hash: str

    def projection(self) -> dict[str, JsonValue]:
        return {
            "action": self.action.value,
            "target": _address_projection(self.target),
            "anchor": _address_projection(self.anchor),
            "rule_id": self.rule_id,
            "source_span": list(self.source_span),
            "parse_witness_hash": self.parse_witness_hash,
        }


@dataclass(frozen=True, slots=True)
class _SourceMember:
    key: _MemberKey


@dataclass(frozen=True, slots=True)
class _CanonicalMember:
    key: _MemberKey
    op_id: str
    intrinsic_operation_id: str
    closed_execution_projection_hash: str
    semantic_execution_projection_hash: str


@dataclass(frozen=True, slots=True)
class FiSourceGroupMemberBinding:
    """One exact typed source-member ↔ canonical-operation evidence join."""

    source_member: _MemberKey
    canonical_op_id: str
    canonical_intrinsic_operation_id: str
    canonical_closed_execution_projection_hash: str
    canonical_semantic_execution_projection_hash: str

    def projection(self) -> dict[str, JsonValue]:
        return {
            "source_member": self.source_member.projection(),
            "canonical_op_id": self.canonical_op_id,
            "canonical_intrinsic_operation_id": (
                self.canonical_intrinsic_operation_id
            ),
            "canonical_closed_execution_projection_hash": (
                self.canonical_closed_execution_projection_hash
            ),
            "canonical_semantic_execution_projection_hash": (
                self.canonical_semantic_execution_projection_hash
            ),
        }

    def identity_projection(self) -> dict[str, JsonValue]:
        """Stable evidence identity without producer-list op ordinals."""

        return {
            "source_member": self.source_member.projection(),
            "canonical_semantic_execution_projection_hash": (
                self.canonical_semantic_execution_projection_hash
            ),
        }


@dataclass(frozen=True, slots=True)
class FiSourceGroupBinding:
    """Qualified evidence for one source group; never execution authority."""

    evidence_id: str
    amendment_id: str
    source_artifact_hash: str
    source_clause_hash: str
    source_group_id: str
    governing_action: StructuralAction
    members: tuple[FiSourceGroupMemberBinding, ...]
    execution_status: FiSourceGroupExecutionStatus = (
        FiSourceGroupExecutionStatus.ATOMICITY_UNPROVED
    )

    def __post_init__(self) -> None:
        if (
            type(self.evidence_id) is not str
            or not is_content_hash(self.evidence_id)
            or type(self.amendment_id) is not str
            or not self.amendment_id
            or self.amendment_id != self.amendment_id.strip()
            or self.amendment_id != nfc(self.amendment_id)
            or len(self.amendment_id) > 400
            or type(self.source_artifact_hash) is not str
            or not is_content_hash(self.source_artifact_hash)
            or type(self.source_clause_hash) is not str
            or not is_content_hash(self.source_clause_hash)
            or type(self.source_group_id) is not str
            or not is_content_hash(self.source_group_id)
        ):
            raise ValueError(
                "source-group binding identities must be exact non-empty "
                "canonical strings and source hashes"
            )
        if type(self.governing_action) is not StructuralAction:
            raise TypeError("governing_action must be exactly StructuralAction")
        if (
            type(self.members) is not tuple
            or not self.members
            or any(
                type(member) is not FiSourceGroupMemberBinding
                for member in self.members
            )
        ):
            raise TypeError(
                "members must be a non-empty exact tuple of "
                "FiSourceGroupMemberBinding values"
            )
        if (
            type(self.execution_status) is not FiSourceGroupExecutionStatus
            or self.execution_status
            is not FiSourceGroupExecutionStatus.ATOMICITY_UNPROVED
        ):
            raise ValueError(
                "source-group binding v1 must remain atomicity-unproved"
            )
        if self.evidence_id != self.recompute_evidence_id():
            raise ValueError("source-group binding evidence_id is stale")

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "domain": FI_SOURCE_GROUP_BINDING_SCHEMA,
            "amendment_id": self.amendment_id,
            "source_artifact_hash": self.source_artifact_hash,
            "source_clause_hash": self.source_clause_hash,
            "source_group_id": self.source_group_id,
            "governing_action": self.governing_action.value,
            "members": [
                member.identity_projection() for member in self.members
            ],
            "execution_status": self.execution_status.value,
        }

    def recompute_evidence_id(self) -> str:
        return canonical_json_hash(self._identity_body())

    def projection(self) -> dict[str, JsonValue]:
        return {
            "schema": FI_SOURCE_GROUP_BINDING_SCHEMA,
            "evidence_id": self.evidence_id,
            "amendment_id": self.amendment_id,
            "source_artifact_hash": self.source_artifact_hash,
            "source_clause_hash": self.source_clause_hash,
            "source_group_id": self.source_group_id,
            "governing_action": self.governing_action.value,
            "members": [member.projection() for member in self.members],
            "execution_status": self.execution_status.value,
            "replay_authorized": False,
        }


def _address_projection(address: LegalAddress | None) -> JsonValue:
    if address is None:
        return None
    return {
        "path": [list(component) for component in address.path],
        "special": str(address.special) if address.special is not None else "",
        "ordinals": list(address.ordinals),
        "root": address.root,
    }


def _residual(
    *,
    kind: str,
    amendment_id: str,
    reason: str,
    clause_text: str,
) -> Residual:
    return Residual(
        kind=kind,
        reason=reason,
        scope=FI_SOURCE_GROUP_BINDING_RULE_ID,
        source_unit_id=amendment_id,
        text=clause_text[:400],
        blocking=True,
    )


def _source_member(node: RefAmend) -> _SourceMember | None:
    witness = node.parse_witness
    if witness is None or witness.source_span is None:
        return None
    return _SourceMember(
        key=_MemberKey(
            action=node.action,
            target=node.target,
            anchor=node.anchor,
            rule_id=witness.rule_id,
            source_span=witness.source_span,
            parse_witness_hash=canonical_json_hash(
                parse_witness_to_dict(witness)
            ),
        ),
    )


def _canonical_member(
    resolved: ResolvedOp,
    *,
    amendment_id: str,
) -> tuple[_CanonicalMember | None, str | None]:
    operation = resolved.op.lo
    if type(operation) is not LegalOperation:
        return None, "canonical_operation_missing"
    if operation.group_id not in {None, ""}:
        return None, "canonical_operation_group_id_present"
    if operation.op_id != resolved.op_id:
        return None, "canonical_operation_id_parity_mismatch"
    if operation.action.value.upper() != resolved.resolved_action_type.value:
        return None, "canonical_action_parity_mismatch"
    if operation.target != resolved.resolved_target_address:
        return None, "canonical_target_parity_mismatch"
    if operation.source != resolved.resolved_op_source:
        return None, "canonical_source_parity_mismatch"
    if (
        operation.destination is not None
        or operation.move_destination is not None
        or resolved.resolved_destination_address is not None
    ):
        return None, "canonical_relocation_unsupported_by_ref_amend_v1"
    if resolved.resolved_source_statute != amendment_id:
        return None, "canonical_source_statute_mismatch"
    if not resolved.op_id:
        return None, "canonical_op_id_missing"
    witness = operation.parse_witness
    if witness is None or witness.source_span is None:
        return None, "canonical_parse_witness_missing"
    intrinsic_operation_id = intrinsic_operation_id_v1(
        operation,
        source_statute=amendment_id,
    )
    if not intrinsic_operation_id:
        return None, "canonical_intrinsic_operation_id_missing"
    try:
        closed_execution = extract_closed_executable_operation(resolved)
    except UnrepresentableSubjectError:
        return None, "canonical_executable_projection_unrepresentable"
    closed_execution_projection_hash = canonical_json_hash(closed_execution)
    operation_identity = closed_execution["operation_identity"]
    if not isinstance(operation_identity, dict):
        return None, "canonical_executable_identity_malformed"
    semantic_operation_identity = dict(operation_identity)
    # Producer-local op_0-style ids remain in the exact projection hash above,
    # but cannot become durable evidence identity (AGENTS.md §2.8). The
    # intrinsic semantic identity remains and the rest of the closed executable
    # projection—including payload, intent, routing, scope, and provenance—is
    # unchanged.
    semantic_operation_identity["op_id"] = ""
    semantic_operation_identity["amendment_op_id"] = ""
    semantic_operation_identity["legal_operation_id"] = ""
    semantic_execution = dict(closed_execution)
    semantic_execution["operation_identity"] = semantic_operation_identity
    semantic_legal_operation = closed_legal_operation_projection(operation)
    semantic_legal_operation["op_id"] = ""
    semantic_legal_operation["sequence"] = 0
    mutation_boundary_binding = semantic_execution[
        "mutation_boundary_binding"
    ]
    if not isinstance(mutation_boundary_binding, dict):
        return None, "canonical_mutation_boundary_binding_malformed"
    semantic_mutation_boundary_binding = dict(mutation_boundary_binding)
    semantic_mutation_boundary_binding[
        "legal_operation_projection_hash"
    ] = canonical_json_hash(semantic_legal_operation)
    semantic_execution["mutation_boundary_binding"] = (
        semantic_mutation_boundary_binding
    )
    semantic_execution_projection_hash = canonical_json_hash(
        semantic_execution
    )
    return (
        _CanonicalMember(
            key=_MemberKey(
                action=operation.action,
                target=operation.target,
                anchor=operation.anchor,
                rule_id=witness.rule_id,
                source_span=witness.source_span,
                parse_witness_hash=canonical_json_hash(
                    parse_witness_to_dict(witness)
                ),
            ),
            op_id=resolved.op_id,
            intrinsic_operation_id=intrinsic_operation_id,
            closed_execution_projection_hash=(
                closed_execution_projection_hash
            ),
            semantic_execution_projection_hash=(
                semantic_execution_projection_hash
            ),
        ),
        None,
    )


def _source_group_id(
    *,
    amendment_id: str,
    group: VerbGroup,
    members: tuple[_SourceMember, ...],
    source_artifact_hash: str,
    source_clause_hash: str,
) -> str:
    return canonical_json_hash(
        {
            "domain": "lawvm.fi.source_group_identity.v1",
            "amendment_id": amendment_id,
            "source_artifact_hash": source_artifact_hash,
            "source_clause_hash": source_clause_hash,
            "governing_action": group.verb.value,
            "members": [member.key.projection() for member in members],
        }
    )


def bind_fi_source_groups_to_canonical_stage(
    parse_result: ClauseParseResult,
    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...],
    *,
    amendment_id: str,
    source_artifact_hash: str,
) -> StageResult[tuple[FiSourceGroupBinding, ...]]:
    """Bind exact typed group members to the exact producer stage.

    Matching is by typed action, legal addresses, parse rule, and source span.
    Canonical list position is deliberately absent from identity and matching.
    Any missing, duplicate, surplus, ambiguous, unsupported, or mismatched unit
    blocks this evidence qualification only; the input stage and replay path are
    untouched.
    """

    if type(parse_result) is not ClauseParseResult:
        raise TypeError("source-group binding requires exact ClauseParseResult")
    if type(canonical_stages) is not tuple:
        raise TypeError("source-group binding requires a tuple of producer stages")
    if not amendment_id:
        raise ValueError("source-group binding requires amendment_id")
    if not source_artifact_hash.startswith("sha256:"):
        raise ValueError(
            "source-group binding requires a sha256 source artifact hash"
        )

    clause_ast = parse_result.clause_ast
    if type(clause_ast) is not ClauseAST:
        raise TypeError("source-group binding requires exact ClauseAST")
    clause_text = clause_ast.source_text
    source_clause_hash = canonical_json_hash(
        {
            "domain": "lawvm.fi.source_group_clause_text.v1",
            "text": clause_text,
        }
    )
    if len(canonical_stages) != 1:
        residual = _residual(
            kind="fi_source_group_canonical_stage_cardinality",
            amendment_id=amendment_id,
            reason=(
                "source-group binding requires exactly one canonical producer "
                f"stage; received {len(canonical_stages)}"
            ),
            clause_text=clause_text,
        )
        return StageResult(
            value=(),
            residuals=(residual,),
            findings=(
                Finding(
                    kind=FI_SOURCE_GROUP_BINDING_UNQUALIFIED,
                    role="observation",
                    stage="source_to_canonical_binding",
                    detail={
                        "rule_id": FI_SOURCE_GROUP_BINDING_RULE_ID,
                        "amendment_id": amendment_id,
                        "residual_kinds": [residual.kind],
                        "canonical_stage_count": len(canonical_stages),
                        "clause_text": clause_text[:400],
                        "execution_status": (
                            FiSourceGroupExecutionStatus
                            .ATOMICITY_UNPROVED.value
                        ),
                    },
                    source_statute=amendment_id,
                    blocking=False,
                ),
            ),
            coverage=CoverageCertificate(
                unit="canonical_producer_stage_capture",
                total=max(1, len(canonical_stages)),
                residual=max(1, len(canonical_stages)),
            ),
        )
    canonical_stage = canonical_stages[0]
    if type(canonical_stage) is not StageResult:
        raise TypeError("source-group binding requires exact StageResult")
    residuals: list[Residual] = []
    if parse_result.parse_error is not None:
        residuals.append(
            _residual(
                kind="fi_source_group_parse_failed",
                amendment_id=amendment_id,
                reason=(
                    "canonical parser reported an internal error: "
                    f"{parse_result.parse_error}"
                ),
                clause_text=clause_text,
            )
        )
    if parse_result.used_legacy_fallback:
        residuals.append(
            _residual(
                kind="fi_source_group_parser_lane_unqualified",
                amendment_id=amendment_id,
                reason=(
                    "source-group qualification requires the grammar-owned "
                    f"parser lane; received {parse_result.parser_lane}"
                ),
                clause_text=clause_text,
            )
        )
    if parse_result.residuals or parse_result.parse_totality_residuals:
        residuals.append(
            _residual(
                kind="fi_source_group_parse_population_incomplete",
                amendment_id=amendment_id,
                reason=(
                    "canonical parse carries residual source units: "
                    f"parser={len(parse_result.residuals)} "
                    "totality="
                    f"{len(parse_result.parse_totality_residuals)}"
                ),
                clause_text=clause_text,
            )
        )
    if any(finding.blocking for finding in parse_result.findings):
        residuals.append(
            _residual(
                kind="fi_source_group_parse_finding_blocking",
                amendment_id=amendment_id,
                reason=(
                    "canonical parse carries a blocking typed finding; "
                    "visible AST members cannot qualify a subset"
                ),
                clause_text=clause_text,
            )
        )
    stage_coverage = canonical_stage.coverage
    if (
        canonical_stage.has_blocking_residual
        or not stage_coverage.is_partition()
        or stage_coverage.total != len(canonical_stage.value)
        or stage_coverage.owned != len(canonical_stage.value)
        or stage_coverage.benign
        or stage_coverage.residual
        or stage_coverage.violation
        or not canonical_stage.authority.is_neutral
        or any(finding.blocking for finding in canonical_stage.findings)
    ):
        residuals.append(
            _residual(
                kind="fi_source_group_canonical_stage_incomplete",
                amendment_id=amendment_id,
                reason=(
                    "canonical producer stage is not a complete neutral "
                    "all-owned operation population"
                ),
                clause_text=clause_text,
            )
        )
    source_groups: list[tuple[VerbGroup, tuple[_SourceMember, ...], str]] = []
    source_unit_count = 0

    for group in clause_ast.verb_groups:
        if type(group) is not VerbGroup:
            residuals.append(
                _residual(
                    kind="fi_source_group_malformed",
                    amendment_id=amendment_id,
                    reason="ClauseAST contains a non-VerbGroup group container",
                    clause_text=clause_text,
                )
            )
            continue
        if type(group.verb) is not StructuralAction:
            residuals.append(
                _residual(
                    kind="fi_source_group_governing_action_malformed",
                    amendment_id=amendment_id,
                    reason="source VerbGroup has no typed StructuralAction verb",
                    clause_text=clause_text,
                )
            )
            continue
        members: list[_SourceMember] = []
        for node in group.nodes:
            source_unit_count += 1
            if type(node) is ScopedBlock:
                residuals.append(
                    _residual(
                        kind="fi_source_group_scoped_block_unsupported",
                        amendment_id=amendment_id,
                        reason=(
                            "source-group binding v1 does not flatten or infer "
                            "ScopedBlock scope"
                        ),
                        clause_text=clause_text,
                    )
                )
                continue
            if type(node) is not RefAmend:
                residuals.append(
                    _residual(
                        kind="fi_source_group_unsupported_member",
                        amendment_id=amendment_id,
                        reason=(
                            "source-group binding v1 owns RefAmend members only; "
                            f"received {type(node).__name__}"
                        ),
                        clause_text=clause_text,
                    )
                )
                continue
            if node.action is not group.verb:
                residuals.append(
                    _residual(
                        kind="fi_source_group_governing_action_mismatch",
                        amendment_id=amendment_id,
                        reason=(
                            "source member action differs from its governing "
                            f"VerbGroup action: {node.action.value} != "
                            f"{group.verb.value}"
                        ),
                        clause_text=clause_text,
                    )
                )
                continue
            member = _source_member(node)
            if member is None:
                residuals.append(
                    _residual(
                        kind="fi_source_group_member_unaddressable",
                        amendment_id=amendment_id,
                        reason=(
                            "source member lacks the typed parse witness span "
                            "required for occurrence identity"
                        ),
                        clause_text=clause_text,
                    )
                )
                continue
            members.append(member)
        member_tuple = tuple(members)
        if not member_tuple:
            residuals.append(
                _residual(
                    kind="fi_source_group_empty",
                    amendment_id=amendment_id,
                    reason="source VerbGroup has no addressable RefAmend members",
                    clause_text=clause_text,
                )
            )
        source_groups.append(
            (
                group,
                member_tuple,
                _source_group_id(
                    amendment_id=amendment_id,
                    group=group,
                    members=member_tuple,
                    source_artifact_hash=source_artifact_hash,
                    source_clause_hash=source_clause_hash,
                ),
            )
        )

    group_id_counts: dict[str, int] = {}
    for _, _, group_id in source_groups:
        group_id_counts[group_id] = group_id_counts.get(group_id, 0) + 1
    duplicate_group_ids = {
        group_id for group_id, count in group_id_counts.items() if count > 1
    }
    for group_id in sorted(duplicate_group_ids):
        residuals.append(
            _residual(
                kind="fi_source_group_occurrence_ambiguous",
                amendment_id=amendment_id,
                reason=(
                    "multiple source groups have indistinguishable stable "
                    f"identity {group_id}"
                ),
                clause_text=clause_text,
            )
        )

    canonical_members: list[_CanonicalMember] = []
    for resolved in canonical_stage.value:
        if type(resolved) is not ResolvedOp:
            residuals.append(
                _residual(
                    kind="fi_source_group_canonical_member_malformed",
                    amendment_id=amendment_id,
                    reason="canonical stage contains a non-ResolvedOp member",
                    clause_text=clause_text,
                )
            )
            continue
        member, reason_code = _canonical_member(
            resolved,
            amendment_id=amendment_id,
        )
        if member is None:
            residuals.append(
                _residual(
                    kind=f"fi_source_group_{reason_code}",
                    amendment_id=amendment_id,
                    reason=(
                        "canonical member cannot participate in source-group "
                        f"qualification: {reason_code}"
                    ),
                    clause_text=clause_text,
                )
            )
            continue
        canonical_members.append(member)

    source_key_counts: dict[_MemberKey, int] = {}
    for _, group_members, _ in source_groups:
        for member in group_members:
            source_key_counts[member.key] = source_key_counts.get(member.key, 0) + 1
    duplicate_source_keys = {
        key for key, count in source_key_counts.items() if count > 1
    }
    for key in duplicate_source_keys:
        residuals.append(
            _residual(
                kind="fi_source_group_duplicate_source_member",
                amendment_id=amendment_id,
                reason=(
                    "source population contains indistinguishable member "
                    f"{key.projection()}"
                ),
                clause_text=clause_text,
            )
        )

    canonical_by_key: dict[_MemberKey, list[_CanonicalMember]] = {}
    for member in canonical_members:
        canonical_by_key.setdefault(member.key, []).append(member)
    for key, matching_canonical_members in canonical_by_key.items():
        if len(matching_canonical_members) > 1:
            residuals.append(
                _residual(
                    kind="fi_source_group_ambiguous_canonical_member",
                    amendment_id=amendment_id,
                    reason=(
                        "multiple canonical operations match one typed source "
                        f"member {key.projection()}"
                    ),
                    clause_text=clause_text,
                )
            )

    consumed_op_ids: set[str] = set()
    candidate_bindings: list[FiSourceGroupBinding] = []
    owned_units = 0
    population_cardinality_equal = source_unit_count == len(canonical_stage.value)
    for group, source_members, group_id in source_groups:
        if group_id in duplicate_group_ids:
            continue
        member_bindings: list[FiSourceGroupMemberBinding] = []
        group_failed = False
        for member in source_members:
            if member.key in duplicate_source_keys:
                group_failed = True
                continue
            matches = canonical_by_key.get(member.key, [])
            if len(matches) != 1:
                group_failed = True
                residuals.append(
                    _residual(
                        kind=(
                            "fi_source_group_member_mismatch"
                            if not matches and population_cardinality_equal
                            else "fi_source_group_member_missing"
                            if not matches
                            else "fi_source_group_member_ambiguous"
                        ),
                        amendment_id=amendment_id,
                        reason=(
                            "typed source member has "
                            f"{len(matches)} canonical matches: "
                            f"{member.key.projection()}"
                        ),
                        clause_text=clause_text,
                    )
                )
                continue
            canonical = matches[0]
            if canonical.op_id in consumed_op_ids:
                group_failed = True
                residuals.append(
                    _residual(
                        kind="fi_source_group_member_duplicate_consumption",
                        amendment_id=amendment_id,
                        reason=(
                            "canonical operation would be consumed by more than "
                            f"one source member: {canonical.op_id}"
                        ),
                        clause_text=clause_text,
                    )
                )
                continue
            consumed_op_ids.add(canonical.op_id)
            owned_units += 2
            member_bindings.append(
                FiSourceGroupMemberBinding(
                    source_member=member.key,
                    canonical_op_id=canonical.op_id,
                    canonical_intrinsic_operation_id=(
                        canonical.intrinsic_operation_id
                    ),
                    canonical_closed_execution_projection_hash=(
                        canonical.closed_execution_projection_hash
                    ),
                    canonical_semantic_execution_projection_hash=(
                        canonical.semantic_execution_projection_hash
                    ),
                )
            )
        if (
            source_members
            and not group_failed
            and len(member_bindings) == len(source_members)
        ):
            binding_members = tuple(member_bindings)
            binding_without_id = {
                "domain": FI_SOURCE_GROUP_BINDING_SCHEMA,
                "amendment_id": amendment_id,
                "source_artifact_hash": source_artifact_hash,
                "source_clause_hash": source_clause_hash,
                "source_group_id": group_id,
                "governing_action": group.verb.value,
                "members": [
                    member.identity_projection()
                    for member in binding_members
                ],
                "execution_status": (
                    FiSourceGroupExecutionStatus.ATOMICITY_UNPROVED.value
                ),
            }
            candidate_bindings.append(
                FiSourceGroupBinding(
                    evidence_id=canonical_json_hash(binding_without_id),
                    amendment_id=amendment_id,
                    source_artifact_hash=source_artifact_hash,
                    source_clause_hash=source_clause_hash,
                    source_group_id=group_id,
                    governing_action=group.verb,
                    members=binding_members,
                )
            )

    surplus = [
        member
        for member in canonical_members
        if member.op_id not in consumed_op_ids
    ]
    for member in surplus:
        residuals.append(
            _residual(
                kind="fi_source_group_canonical_member_surplus",
                amendment_id=amendment_id,
                reason=(
                    "canonical operation has no uniquely matching source-group "
                    f"member: {member.op_id} {member.key.projection()}"
                ),
                clause_text=clause_text,
            )
        )

    total_units = source_unit_count + len(canonical_stage.value)
    if residuals:
        bindings: tuple[FiSourceGroupBinding, ...] = ()
        owned_units = 0
        withheld_population = {
            "source_groups": [
                {
                    "source_group_id": group_id,
                    "governing_action": group.verb.value,
                    "members": [
                        member.key.projection() for member in members
                    ],
                }
                for group, members, group_id in source_groups
            ],
            "canonical_members": [
                {
                    "op_id": member.op_id,
                    "intrinsic_operation_id": member.intrinsic_operation_id,
                    "closed_execution_projection_hash": (
                        member.closed_execution_projection_hash
                    ),
                    "semantic_execution_projection_hash": (
                        member.semantic_execution_projection_hash
                    ),
                    "member": member.key.projection(),
                }
                for member in canonical_members
            ],
        }
        residuals.append(
            _residual(
                kind="fi_source_group_binding_withheld",
                amendment_id=amendment_id,
                reason=(
                    "whole source-to-canonical binding population withheld: "
                    + json.dumps(
                        withheld_population,
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    )
                ),
                clause_text=clause_text,
            )
        )
        finding = Finding(
            kind=FI_SOURCE_GROUP_BINDING_UNQUALIFIED,
            role="observation",
            stage="source_to_canonical_binding",
            detail={
                "rule_id": FI_SOURCE_GROUP_BINDING_RULE_ID,
                "amendment_id": amendment_id,
                "residual_kinds": sorted(
                    {residual.kind for residual in residuals}
                ),
                "source_group_count": len(source_groups),
                "source_member_count": source_unit_count,
                "canonical_member_count": len(canonical_stage.value),
                "withheld_population": withheld_population,
                "clause_text": clause_text[:400],
                "execution_status": (
                    FiSourceGroupExecutionStatus.ATOMICITY_UNPROVED.value
                ),
            },
            source_statute=amendment_id,
            blocking=False,
        )
    else:
        bindings = tuple(candidate_bindings)
        finding = Finding(
            kind=FI_SOURCE_GROUP_BINDING_QUALIFIED,
            role="observation",
            stage="source_to_canonical_binding",
            detail={
                "rule_id": FI_SOURCE_GROUP_BINDING_RULE_ID,
                "amendment_id": amendment_id,
                "bindings": [
                    binding.projection() for binding in bindings
                ],
                "execution_status": (
                    FiSourceGroupExecutionStatus.ATOMICITY_UNPROVED.value
                ),
            },
            source_statute=amendment_id,
            blocking=False,
        )

    return StageResult(
        value=bindings,
        residuals=tuple(residuals),
        findings=(finding,),
        coverage=CoverageCertificate(
            unit="source_and_canonical_group_members",
            total=total_units,
            owned=owned_units,
            residual=max(total_units - owned_units, 0),
            totality_claimed=True,
        ),
    )
