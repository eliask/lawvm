"""Evidence-only S2 member/slot/scope account for the fixed FI witness.

This module composes the existing grammar-owned ``ClauseParseResult`` and
canonical ``StageResult``.  It is deliberately not a source-group binder, a
candidate set, or an execution subject: its output is a total evidence account
and never an input to replay or apply.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
import json
from collections.abc import Mapping, Sequence
from typing import cast

from lawvm.core.clause_ast import ClauseAST, ClauseNode, RefAmend, ScopedBlock, VerbGroup
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.parse_witness import ParseWitness, parse_witness_to_dict
from lawvm.core.phase_result import Finding
from lawvm.core.promotion_chain_carriers.hashing import (
    JsonValue,
    canonical_json_hash,
    is_content_hash,
)
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.stage_result import Residual, StageResult
from lawvm.finland.fallback_op_ids import intrinsic_operation_id_v1
from lawvm.finland.johtolause.api import ClauseParseResult
from lawvm.finland.ops import ResolvedOp

FI_S2_MEMBER_ACCOUNT_RULE_ID = "fi.s2.member_slot_scope_account.2022_526.v1"
FI_S2_MEMBER_ACCOUNT_SCHEMA = "lawvm.fi.s2_member_slot_scope_account.v1"
FI_S2_AFFECTING_WORK_ID = "2022/526"
FI_S2_AFFECTED_WORK_ID = "2021/978"
FI_S2_SOURCE_ARTIFACT_HASH = "sha256:f685cdd0be7b0c81faa57a475fd9595ae9cdeb99f4d950d7fe1a048c774b3045"
FI_S2_SOURCE_CLAUSE_HASH = "sha256:f3da3772380cea2853e4ee108715a895a15fdff29f3a1fc2937bd5c6c363535f"
FI_S2_UNMATCHED_SOURCE_MEMBER = "FI_S2_SOURCE_MEMBER_UNMATCHED"
FI_S2_UNMATCHED_CANONICAL_MEMBER = "FI_S2_CANONICAL_MEMBER_UNMATCHED"


class FiS2AccountStatus(StrEnum):
    """Closure status of the evidence account, never an authority grant."""

    ACCOUNTED_WITH_RESIDUALS = "accounted_with_residuals"
    BLOCKED_INPUT = "blocked_input"


class FiS2RelationStatus(StrEnum):
    MATCHED = "matched"
    UNMATCHED_SOURCE = "unmatched_source"
    UNMATCHED_CANONICAL = "unmatched_canonical"


@dataclass(frozen=True, slots=True)
class _FiS2ExpectedSourceMember:
    """Registered fixed-profile source census row."""

    action: StructuralAction
    target: LegalAddress
    is_exception: bool = False


@dataclass(frozen=True, slots=True)
class _FiS2ExpectedCanonicalMember:
    """Registered fixed-profile canonical semantic row."""

    action: StructuralAction
    target: LegalAddress
    payload_hash: str


@dataclass(frozen=True, slots=True)
class _FiS2ExpectedSlotFact:
    """Registered sparse-slot fact for the fixed 2022/526 witness."""

    finding_kind: str
    target_norm: str
    target_unit_kind: str
    operation_type: str
    payload_slot_index: int | None
    payload_slot_label: str


@dataclass(frozen=True, slots=True)
class _FiS2JoinKey:
    """Named source↔canonical join key; never use a positional semantic tuple."""

    action: str
    source_span: tuple[int, int] | None
    target_key_hash: str


@dataclass(frozen=True, slots=True)
class FiS2Coverage:
    """Named total-accounting partition for one S2 population."""

    unit: str
    total: int
    owned: int
    residual: int = 0
    violation: int = 0

    def __post_init__(self) -> None:
        if type(self.unit) is not str or not self.unit:
            raise ValueError("FiS2Coverage.unit must be non-empty text")
        values = (self.total, self.owned, self.residual, self.violation)
        if any(type(value) is not int or value < 0 for value in values):
            raise ValueError("FiS2Coverage counts must be non-negative integers")
        if self.owned + self.residual + self.violation != self.total:
            raise ValueError("FiS2Coverage counts must form a partition")

    def projection(self) -> dict[str, JsonValue]:
        return {
            "unit": self.unit,
            "total": self.total,
            "owned": self.owned,
            "residual": self.residual,
            "violation": self.violation,
        }


@dataclass(frozen=True, slots=True)
class FiS2EvidenceRow:
    """Stable, lossless textual projection of a typed finding detail."""

    kind: str
    role: str
    stage: str
    blocking: bool
    source_statute: str
    detail_json: str

    def __post_init__(self) -> None:
        for name in ("kind", "role", "stage", "source_statute", "detail_json"):
            value = getattr(self, name)
            if type(value) is not str:
                raise TypeError(f"FiS2EvidenceRow.{name} must be text")
        if type(self.blocking) is not bool:
            raise TypeError("FiS2EvidenceRow.blocking must be bool")

    def projection(self) -> dict[str, JsonValue]:
        return {
            "kind": self.kind,
            "role": self.role,
            "stage": self.stage,
            "blocking": self.blocking,
            "source_statute": self.source_statute,
            "detail_json": self.detail_json,
        }


@dataclass(frozen=True, slots=True)
class FiS2ResidualRow:
    """A retained typed residual, including its bounded offending text."""

    kind: str
    reason: str
    scope: str
    source_unit_id: str
    char_start: int | None
    char_end: int | None
    text: str
    blocking: bool

    def projection(self) -> dict[str, JsonValue]:
        return {
            "kind": self.kind,
            "reason": self.reason,
            "scope": self.scope,
            "source_unit_id": self.source_unit_id,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "text": self.text,
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True)
class FiS2SourceMember:
    """One parser-owned source member; ordinal is evidence, not identity."""

    member_id: str
    group_ordinal: int
    member_ordinal: int
    group_action: StructuralAction
    action: StructuralAction
    target: LegalAddress
    group_scope: LegalAddress | None
    source_span: tuple[int, int] | None
    parse_rule_id: str
    parse_witness_hash: str
    is_exception: bool

    def identity_projection(self) -> dict[str, JsonValue]:
        return {
            "member_id": self.member_id,
            "action": self.action.value,
            "target": _address_projection(self.target),
            "group_scope": _address_projection(self.group_scope),
            "source_span": _span_projection(self.source_span),
            "parse_rule_id": self.parse_rule_id,
            "parse_witness_hash": self.parse_witness_hash,
            "is_exception": self.is_exception,
        }

    def projection(self) -> dict[str, JsonValue]:
        return {
            **self.identity_projection(),
            "group_ordinal": self.group_ordinal,
            "member_ordinal": self.member_ordinal,
            "group_action": self.group_action.value,
        }


@dataclass(frozen=True, slots=True)
class FiS2CanonicalMember:
    """One canonical producer operation, including payload/scope commitments."""

    member_id: str
    operation_id: str
    intrinsic_operation_id: str
    action: StructuralAction
    target: LegalAddress
    target_norm: str
    target_unit_kind: str
    source_span: tuple[int, int] | None
    parse_rule_id: str
    parse_witness_hash: str
    payload_hash: str
    scope_confidence: str
    scope_hash: str

    def identity_projection(self) -> dict[str, JsonValue]:
        return {
            "member_id": self.member_id,
            "action": self.action.value,
            "target": _address_projection(self.target),
            "target_norm": self.target_norm,
            "target_unit_kind": self.target_unit_kind,
            "source_span": _span_projection(self.source_span),
            "parse_rule_id": self.parse_rule_id,
            "parse_witness_hash": self.parse_witness_hash,
            "payload_hash": self.payload_hash,
            "scope_confidence": self.scope_confidence,
            "scope_hash": self.scope_hash,
        }

    def projection(self) -> dict[str, JsonValue]:
        return {
            **self.identity_projection(),
            "operation_id": self.operation_id,
            "intrinsic_operation_id": self.intrinsic_operation_id,
        }


@dataclass(frozen=True, slots=True)
class FiS2SlotFact:
    """Typed sparse-slot/payload fact retained from canonical findings."""

    finding_kind: str
    target_norm: str
    target_unit_kind: str
    operation_type: str
    payload_slot_index: int | None
    payload_slot_label: str
    detail_json: str

    def projection(self) -> dict[str, JsonValue]:
        return {
            "finding_kind": self.finding_kind,
            "target_norm": self.target_norm,
            "target_unit_kind": self.target_unit_kind,
            "operation_type": self.operation_type,
            "payload_slot_index": self.payload_slot_index,
            "payload_slot_label": self.payload_slot_label,
            "detail_json": self.detail_json,
        }


_FI_S2_EXPECTED_SOURCE_MEMBERS: tuple[_FiS2ExpectedSourceMember, ...] = (
    _FiS2ExpectedSourceMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("section", "40"), ("subsection", "2"), ("item", "3"))),
    ),
    _FiS2ExpectedSourceMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("section", "42"), ("subsection", "1"), ("item", "4"))),
    ),
    _FiS2ExpectedSourceMember(StructuralAction.REPLACE, LegalAddress(path=(("section", "45"),))),
    _FiS2ExpectedSourceMember(StructuralAction.REPLACE, LegalAddress(path=(("section", "46"),))),
    _FiS2ExpectedSourceMember(StructuralAction.REPLACE, LegalAddress(path=(("section", "47"),))),
    _FiS2ExpectedSourceMember(StructuralAction.REPLACE, LegalAddress(path=(("section", "48"),))),
    _FiS2ExpectedSourceMember(StructuralAction.REPLACE, LegalAddress(path=(("appendix", "5"),))),
    _FiS2ExpectedSourceMember(
        StructuralAction.INSERT,
        LegalAddress(path=(("section", "40"), ("subsection", "2"), ("item", "4"))),
    ),
    _FiS2ExpectedSourceMember(
        StructuralAction.INSERT,
        LegalAddress(path=(("section", "40"), ("subsection", "3"))),
    ),
    _FiS2ExpectedSourceMember(StructuralAction.INSERT, LegalAddress(path=(("section", "45a"),))),
)

_FI_S2_EXPECTED_CANONICAL_MEMBERS: tuple[_FiS2ExpectedCanonicalMember, ...] = (
    _FiS2ExpectedCanonicalMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "5"), ("section", "40"), ("subsection", "2"), ("item", "3"))),
        "sha256:3526c4a904db95b005e39ebc0a2a8d2d3d41e39449428a479d17e959e14348eb",
    ),
    _FiS2ExpectedCanonicalMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "5"), ("section", "42"), ("subsection", "1"), ("item", "4"))),
        "sha256:105aa3788dae385536c6d9f287650d1e0c940a388357d62215485f5f33342972",
    ),
    _FiS2ExpectedCanonicalMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "6"), ("section", "45"),)),
        "sha256:dbef9365439350335af1992aca7978e6dad6e6899c07fd7679131d135166e445",
    ),
    _FiS2ExpectedCanonicalMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "6"), ("section", "46"),)),
        "sha256:64bcd921858ac6acc49323206bb501af762a11bd0ca2de4961335f4ba6291641",
    ),
    _FiS2ExpectedCanonicalMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "6"), ("section", "47"),)),
        "sha256:051c30b709fa1d83227c4533555cdbe41894b52403556f737aec3af38347c0f8",
    ),
    _FiS2ExpectedCanonicalMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "6"), ("section", "48"),)),
        "sha256:92a26e76962b189af9e3936e9905674f10e423c78b2989b74d21c4da7d68b4f0",
    ),
    _FiS2ExpectedCanonicalMember(
        StructuralAction.INSERT,
        LegalAddress(path=(("chapter", "5"), ("section", "40"), ("subsection", "2"), ("item", "4"))),
        "sha256:3526c4a904db95b005e39ebc0a2a8d2d3d41e39449428a479d17e959e14348eb",
    ),
    _FiS2ExpectedCanonicalMember(
        StructuralAction.INSERT,
        LegalAddress(path=(("chapter", "5"), ("section", "40"), ("subsection", "3"))),
        "sha256:dd1e39607368f2f08d1e9d46580ae05e4ae113f27280d45d5a0d792fbb1fbba6",
    ),
    _FiS2ExpectedCanonicalMember(
        StructuralAction.INSERT,
        LegalAddress(path=(("chapter", "6"), ("section", "45a"),)),
        "sha256:b8ff0e3a1995e11c532c67fbe22a94ed8880e95a7531093ee2f5dcbe1de39210",
    ),
)

_FI_S2_EXPECTED_SLOT_FACTS: tuple[_FiS2ExpectedSlotFact, ...] = (
    _FiS2ExpectedSlotFact(
        finding_kind="ELAB.SPARSE_SLOT_BINDING",
        target_norm="40",
        target_unit_kind="section",
        operation_type="REPLACE",
        payload_slot_index=1,
        payload_slot_label="2",
    ),
    _FiS2ExpectedSlotFact(
        finding_kind="ELAB.SPARSE_SLOT_BINDING",
        target_norm="40",
        target_unit_kind="section",
        operation_type="INSERT",
        payload_slot_index=1,
        payload_slot_label="2",
    ),
    _FiS2ExpectedSlotFact(
        finding_kind="ELAB.SPARSE_SLOT_BINDING",
        target_norm="40",
        target_unit_kind="section",
        operation_type="INSERT",
        payload_slot_index=2,
        payload_slot_label="3",
    ),
    _FiS2ExpectedSlotFact(
        finding_kind="ELAB.SPARSE_SLOT_BINDING",
        target_norm="42",
        target_unit_kind="section",
        operation_type="REPLACE",
        payload_slot_index=1,
        payload_slot_label="1",
    ),
)


@dataclass(frozen=True, slots=True)
class FiS2Relation:
    """One source↔canonical relation, including explicit unmatched rows."""

    status: FiS2RelationStatus
    source_member_id: str | None
    canonical_member_id: str | None
    canonical_operation_id: str | None
    reason_code: str

    def identity_projection(self) -> dict[str, JsonValue]:
        return {
            "status": self.status.value,
            "source_member_id": self.source_member_id,
            "canonical_member_id": self.canonical_member_id,
            "reason_code": self.reason_code,
        }

    def projection(self) -> dict[str, JsonValue]:
        return {
            **self.identity_projection(),
            "canonical_operation_id": self.canonical_operation_id,
        }


@dataclass(frozen=True, slots=True)
class FiS2MemberSlotScopeAccount:
    """Complete S2 account; no field grants replay or mutation authority."""

    account_id: str
    amendment_id: str
    affected_work_id: str
    source_artifact_hash: str
    source_clause_hash: str
    parser_lane: str
    source_members: tuple[FiS2SourceMember, ...]
    canonical_members: tuple[FiS2CanonicalMember, ...]
    relations: tuple[FiS2Relation, ...]
    slot_facts: tuple[FiS2SlotFact, ...]
    source_coverage: FiS2Coverage
    canonical_coverage: FiS2Coverage
    relation_coverage: FiS2Coverage
    parser_evidence: tuple[FiS2EvidenceRow, ...]
    canonical_evidence: tuple[FiS2EvidenceRow, ...]
    residuals: tuple[FiS2ResidualRow, ...]
    status: FiS2AccountStatus
    qualification_blocked: bool = True
    replay_authorized: bool = False
    mutation_authorized: bool = False

    def __post_init__(self) -> None:
        if not is_content_hash(self.account_id):
            raise ValueError("FiS2 account_id must be a sha256 content hash")
        if self.account_id != self.recompute_account_id():
            raise ValueError("FiS2 account_id is stale")
        if self.amendment_id != FI_S2_AFFECTING_WORK_ID:
            raise ValueError("S2 account is fixed to affecting work 2022/526")
        if self.affected_work_id != FI_S2_AFFECTED_WORK_ID:
            raise ValueError("S2 account is fixed to affected work 2021/978")
        if not is_content_hash(self.source_artifact_hash):
            raise ValueError("S2 source_artifact_hash must be a sha256 hash")
        if not is_content_hash(self.source_clause_hash):
            raise ValueError("S2 source_clause_hash must be a sha256 hash")
        if type(self.source_members) is not tuple or type(self.canonical_members) is not tuple:
            raise TypeError("S2 member populations must be exact tuples")
        if type(self.relations) is not tuple or type(self.slot_facts) is not tuple:
            raise TypeError("S2 relation/slot populations must be exact tuples")
        if type(self.qualification_blocked) is not bool:
            raise TypeError("S2 qualification_blocked must be bool")
        if self.replay_authorized or self.mutation_authorized:
            raise ValueError("S2 evidence account cannot carry authority")

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": FI_S2_MEMBER_ACCOUNT_SCHEMA,
            "rule_id": FI_S2_MEMBER_ACCOUNT_RULE_ID,
            "amendment_id": self.amendment_id,
            "affected_work_id": self.affected_work_id,
            "source_artifact_hash": self.source_artifact_hash,
            "source_clause_hash": self.source_clause_hash,
            "parser_lane": self.parser_lane,
            "source_members": [
                member.identity_projection()
                for member in sorted(self.source_members, key=lambda item: item.member_id)
            ],
            "canonical_members": [
                member.identity_projection()
                for member in sorted(self.canonical_members, key=lambda item: item.member_id)
            ],
            "relations": [
                relation.identity_projection()
                for relation in sorted(
                    self.relations,
                    key=lambda item: (
                        item.source_member_id or "",
                        item.canonical_member_id or "",
                        item.status.value,
                    ),
                )
            ],
            "slot_facts": [
                fact.projection()
                for fact in sorted(
                    self.slot_facts,
                    key=lambda item: (
                        item.finding_kind,
                        item.target_norm,
                        item.payload_slot_index or 0,
                        item.payload_slot_label,
                    ),
                )
            ],
            "source_coverage": self.source_coverage.projection(),
            "canonical_coverage": self.canonical_coverage.projection(),
            "relation_coverage": self.relation_coverage.projection(),
            "parser_evidence": [row.projection() for row in self.parser_evidence],
            "canonical_evidence": [row.projection() for row in self.canonical_evidence],
            "residuals": [row.projection() for row in self.residuals],
            "status": self.status.value,
            "qualification_blocked": self.qualification_blocked,
            "replay_authorized": False,
            "mutation_authorized": False,
        }

    def recompute_account_id(self) -> str:
        return canonical_json_hash(self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "account_id": self.account_id,
            "source_members": [member.projection() for member in self.source_members],
            "canonical_members": [member.projection() for member in self.canonical_members],
            "relations": [relation.projection() for relation in self.relations],
            "replay_authorized": False,
            "mutation_authorized": False,
        }


def _jsonable(value: object) -> JsonValue:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_jsonable(item) for item in value]
    return str(value)


def _detail_json(value: object) -> str:
    return json.dumps(
        _jsonable(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _address_projection(address: LegalAddress | None) -> JsonValue:
    if address is None:
        return None
    return {
        "path": [list(component) for component in address.path],
        "special": str(address.special) if address.special is not None else "",
        "ordinals": [list(pair) for pair in address.ordinals],
        "root": address.root,
    }


def _span_projection(span: tuple[int, int] | None) -> JsonValue:
    return list(span) if span is not None else None


def _witness_hash(witness: ParseWitness | None) -> str:
    return (
        canonical_json_hash(parse_witness_to_dict(witness))
        if type(witness) is ParseWitness
        else ""
    )


def _finding_row(finding: Finding) -> FiS2EvidenceRow:
    return FiS2EvidenceRow(
        kind=finding.kind,
        role=finding.role,
        stage=finding.stage,
        blocking=finding.blocking,
        source_statute=finding.source_statute,
        detail_json=_detail_json(finding.detail),
    )


def _stage_evidence_rows(
    stage: StageResult[list[ResolvedOp]],
    *,
    amendment_id: str,
) -> tuple[FiS2EvidenceRow, ...]:
    """Retain every typed StageResult witness instead of only its findings."""

    return tuple(
        FiS2EvidenceRow(
            kind="FI_S2.CANONICAL_STAGE_WITNESS",
            role="evidence",
            stage="canonical",
            blocking=False,
            source_statute=amendment_id,
            detail_json=_detail_json(
                {"witness_index": index, "witness": witness.to_dict()}
            ),
        )
        for index, witness in enumerate(stage.evidence.witnesses)
    )


def _residual_row(residual: Residual) -> FiS2ResidualRow:
    return FiS2ResidualRow(
        kind=residual.kind,
        reason=residual.reason,
        scope=residual.scope,
        source_unit_id=residual.source_unit_id,
        char_start=residual.char_start,
        char_end=residual.char_end,
        text=residual.text,
        blocking=residual.blocking,
    )


def _node_rows(
    node: ClauseNode,
    *,
    group_scope: LegalAddress | None,
) -> tuple[tuple[RefAmend, LegalAddress | None], ...]:
    if type(node) is RefAmend:
        return ((node, group_scope),)
    if type(node) is ScopedBlock:
        return tuple(
            child_row
            for child in node.children
            for child_row in _node_rows(child, group_scope=node.scope)
        )
    return ()


def _unsupported_node_count(node: ClauseNode) -> int:
    """Count source nodes that this fixed account does not own.

    Returning no rows for an unrecognised node would silently shrink the source
    denominator.  The count is therefore projected as one typed residual per
    unsupported node, including unsupported descendants of a scope wrapper.
    """

    if type(node) is RefAmend:
        return 0
    if type(node) is ScopedBlock:
        return sum(_unsupported_node_count(child) for child in node.children)
    return 1


def _target_key(address: LegalAddress) -> tuple[tuple[str, str], ...]:
    """Normalize parser item/paragraph vocabulary without dropping facets."""

    normalized: list[tuple[str, str]] = []
    for kind, label in address.path:
        normalized_kind = "item" if kind in {"item", "paragraph", "subitem", "subparagraph"} else kind
        # The parser owns the member's local provision address while the
        # canonical resolver may add a chapter context during target binding.
        # Chapter is retained in each carrier but is not required for this
        # fixed source↔operation join; section/subsection/item facets remain.
        if normalized_kind in {"part", "section", "subsection", "item", "appendix"}:
            normalized.append((normalized_kind, label))
    return tuple(normalized)


def _join_key(
    *,
    action: StructuralAction,
    source_span: tuple[int, int] | None,
    target: LegalAddress,
) -> _FiS2JoinKey:
    """Build the fixed account's named source↔canonical relation key."""

    return _FiS2JoinKey(
        action=action.value,
        source_span=source_span,
        target_key_hash=canonical_json_hash(
            {"target_key": [list(component) for component in _target_key(target)]}
        ),
    )


def _source_member(
    node: RefAmend,
    *,
    group_ordinal: int,
    member_ordinal: int,
    group_action: StructuralAction,
    group_scope: LegalAddress | None,
) -> FiS2SourceMember:
    witness = node.parse_witness
    source_span = witness.source_span if type(witness) is ParseWitness else node.source_tokens
    rule_id = witness.rule_id if type(witness) is ParseWitness else (node.witness_rule_id or "")
    witness_hash = _witness_hash(witness)
    identity = {
        "domain": FI_S2_MEMBER_ACCOUNT_RULE_ID + ":source",
        "action": node.action.value,
        "target": _address_projection(node.target),
        "group_scope": _address_projection(group_scope),
        "source_span": _span_projection(source_span),
        "parse_rule_id": rule_id,
        "parse_witness_hash": witness_hash,
        "is_exception": node.is_exception,
    }
    return FiS2SourceMember(
        member_id=canonical_json_hash(identity),
        group_ordinal=group_ordinal,
        member_ordinal=member_ordinal,
        group_action=group_action,
        action=node.action,
        target=node.target,
        group_scope=group_scope,
        source_span=source_span,
        parse_rule_id=rule_id,
        parse_witness_hash=witness_hash,
        is_exception=node.is_exception,
    )


def _ir_projection(node: IRNode | None) -> JsonValue:
    return None if node is None else cast(JsonValue, node.to_jsonable_dict())


def _canonical_member(resolved: ResolvedOp, *, amendment_id: str) -> FiS2CanonicalMember | None:
    operation = resolved.op.lo
    target = resolved.resolved_target_address
    if type(operation) is not LegalOperation:
        return None
    witness = operation.parse_witness
    if target is None or type(witness) is not ParseWitness:
        return None
    source_span = witness.source_span
    payload_projection: dict[str, JsonValue] = {
        "muutos_ir": _ir_projection(resolved.muutos_ir),
        "cross_ir": _ir_projection(resolved.cross_ir),
        "amend_sub_ir": _ir_projection(resolved.amend_sub_ir),
        "payload_completeness": (
            cast(JsonValue, resolved.payload_completeness.to_dict())
            if resolved.payload_completeness is not None
            else None
        ),
        "slot_assignment": (
            _detail_json(resolved.slot_assignment.summary())
            if resolved.slot_assignment is not None
            else ""
        ),
    }
    payload_hash = canonical_json_hash(payload_projection)
    confidence = resolved.resolved_scope_confidence
    confidence_text = (
        str(confidence) if confidence is not None else "not_computed"
    )
    scope_hash = canonical_json_hash(
        {
            "target": _address_projection(target),
            "confidence": confidence_text,
            "source_scope": _detail_json(resolved._source_descendant_scope_result),
        }
    )
    identity = {
        "domain": FI_S2_MEMBER_ACCOUNT_RULE_ID + ":canonical",
        "action": operation.action.value,
        "target": _address_projection(target),
        "target_norm": resolved.target_norm,
        "target_unit_kind": str(resolved.target_unit_kind),
        "source_span": _span_projection(source_span),
        "parse_rule_id": witness.rule_id,
        "parse_witness_hash": _witness_hash(witness),
        "payload_hash": payload_hash,
        "scope_confidence": confidence_text,
        "scope_hash": scope_hash,
    }
    return FiS2CanonicalMember(
        member_id=canonical_json_hash(identity),
        operation_id=resolved.op_id,
        intrinsic_operation_id=intrinsic_operation_id_v1(operation, source_statute=amendment_id),
        action=operation.action,
        target=target,
        target_norm=resolved.target_norm,
        target_unit_kind=str(resolved.target_unit_kind),
        source_span=source_span,
        parse_rule_id=witness.rule_id,
        parse_witness_hash=_witness_hash(witness),
        payload_hash=payload_hash,
        scope_confidence=confidence_text,
        scope_hash=scope_hash,
    )


def _slot_facts(findings: tuple[Finding, ...]) -> tuple[FiS2SlotFact, ...]:
    facts: list[FiS2SlotFact] = []
    for finding in findings:
        if finding.kind not in {
            "ELAB.SPARSE_SLOT_BINDING",
            "ELAB.SPARSE_PAYLOAD_LEFTOVER",
        }:
            continue
        detail = finding.detail
        target_norm = str(detail.get("target_norm") or "")
        target_unit_kind = str(detail.get("target_unit_kind") or "")
        operation_type = str(detail.get("op_type") or detail.get("operation_type") or "")
        raw_index = detail.get("payload_slot_index")
        slot_index = raw_index if type(raw_index) is int else None
        slot_label = str(detail.get("payload_slot_label") or "")
        facts.append(
            FiS2SlotFact(
                finding_kind=finding.kind,
                target_norm=target_norm,
                target_unit_kind=target_unit_kind,
                operation_type=operation_type,
                payload_slot_index=slot_index,
                payload_slot_label=slot_label,
                detail_json=_detail_json(detail),
            )
        )
    return tuple(facts)


def _slot_profile_key(fact: FiS2SlotFact) -> str:
    """Canonical key for exact fixed-profile sparse-slot census checking."""

    return canonical_json_hash(
        {
            "finding_kind": fact.finding_kind,
            "target_norm": fact.target_norm,
            "target_unit_kind": fact.target_unit_kind,
            "operation_type": fact.operation_type,
            "payload_slot_index": fact.payload_slot_index,
            "payload_slot_label": fact.payload_slot_label,
        }
    )


def _expected_slot_profile_key(fact: _FiS2ExpectedSlotFact) -> str:
    return canonical_json_hash(
        {
            "finding_kind": fact.finding_kind,
            "target_norm": fact.target_norm,
            "target_unit_kind": fact.target_unit_kind,
            "operation_type": fact.operation_type,
            "payload_slot_index": fact.payload_slot_index,
            "payload_slot_label": fact.payload_slot_label,
        }
    )


def _new_residual(*, kind: str, reason: str, clause_text: str, blocking: bool = True) -> FiS2ResidualRow:
    return FiS2ResidualRow(
        kind=kind,
        reason=reason,
        scope=FI_S2_MEMBER_ACCOUNT_RULE_ID,
        source_unit_id=FI_S2_AFFECTING_WORK_ID,
        char_start=None,
        char_end=None,
        text=clause_text[:400],
        blocking=blocking,
    )


def _source_profile_key(action: StructuralAction, target: LegalAddress, is_exception: bool) -> str:
    return canonical_json_hash(
        {
            "action": action.value,
            "target": _address_projection(target),
            "is_exception": is_exception,
        }
    )


def _canonical_profile_key(
    action: StructuralAction,
    target: LegalAddress,
    payload_hash: str,
) -> str:
    return canonical_json_hash(
        {
            "action": action.value,
            "target": _address_projection(target),
            "payload_hash": payload_hash,
        }
    )


def build_fi_s2_member_slot_scope_account(
    parse_result: ClauseParseResult,
    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...],
    *,
    source_artifact_hash: str,
    amendment_id: str = FI_S2_AFFECTING_WORK_ID,
    affected_work_id: str = FI_S2_AFFECTED_WORK_ID,
) -> FiS2MemberSlotScopeAccount:
    """Compose a fixed S2 account from the live parser and canonical stage."""

    if type(parse_result) is not ClauseParseResult:
        raise TypeError("S2 account requires exact ClauseParseResult")
    if type(canonical_stages) is not tuple:
        raise TypeError("S2 account requires a tuple of StageResult values")
    if amendment_id != FI_S2_AFFECTING_WORK_ID or affected_work_id != FI_S2_AFFECTED_WORK_ID:
        raise ValueError("S2 account is only registered for 2022/526 -> 2021/978")
    if not is_content_hash(source_artifact_hash):
        raise ValueError("S2 account requires a sha256 source artifact hash")
    clause_ast = parse_result.clause_ast
    if type(clause_ast) is not ClauseAST:
        raise TypeError("S2 account requires exact ClauseAST")

    residuals: list[FiS2ResidualRow] = []
    source_members: list[FiS2SourceMember] = []
    unsupported_source_units = 0
    if source_artifact_hash != FI_S2_SOURCE_ARTIFACT_HASH:
        residuals.append(
            _new_residual(
                kind="FI_S2_SOURCE_ARTIFACT_PROFILE",
                reason=(
                    "source artifact hash does not match the registered "
                    f"2022/526 witness: observed={source_artifact_hash}"
                ),
                clause_text=clause_ast.source_text,
            )
        )
    if parse_result.parse_error:
        residuals.append(
            _new_residual(
                kind="FI_S2_PARSE_FAILED",
                reason=parse_result.parse_error,
                clause_text=clause_ast.source_text,
            )
        )
    if parse_result.parser_lane != "grammar_owned":
        residuals.append(
            _new_residual(
                kind="FI_S2_PARSER_LANE_UNQUALIFIED",
                reason=f"parser lane {parse_result.parser_lane!r} is not grammar_owned",
                clause_text=clause_ast.source_text,
            )
        )
    for index, group in enumerate(clause_ast.verb_groups):
        if type(group) is not VerbGroup:
            unsupported_source_units += 1
            residuals.append(
                _new_residual(
                    kind="FI_S2_SOURCE_GROUP_MALFORMED",
                    reason="ClauseAST contains a non-VerbGroup value",
                    clause_text=clause_ast.source_text,
                )
            )
            continue
        unsupported_count = sum(
            _unsupported_node_count(node) for node in group.nodes
        )
        unsupported_source_units += unsupported_count
        for node_index in range(unsupported_count):
            residuals.append(
                _new_residual(
                    kind="FI_S2_SOURCE_MEMBER_UNSUPPORTED",
                    reason=(
                        "source ClauseAST contains a node outside the fixed "
                        f"RefAmend/ScopedBlock account (ordinal {node_index})"
                    ),
                    clause_text=clause_ast.source_text,
                )
            )
        rows = tuple(
            row
            for node in group.nodes
            for row in _node_rows(node, group_scope=None)
        )
        for member_index, (node, scope) in enumerate(rows):
            member = _source_member(
                node,
                group_ordinal=index,
                member_ordinal=member_index,
                group_action=group.verb,
                group_scope=scope,
            )
            if node.action is not group.verb:
                residuals.append(
                    _new_residual(
                        kind="FI_S2_SOURCE_ACTION_MISMATCH",
                        reason=(
                            f"source member action {node.action.value} differs from "
                            f"group action {group.verb.value}"
                        ),
                        clause_text=clause_ast.source_text,
                    )
                )
            source_members.append(member)

    canonical_members: list[FiS2CanonicalMember] = []
    canonical_findings: list[FiS2EvidenceRow] = []
    canonical_stage_evidence: list[FiS2EvidenceRow] = []
    canonical_residuals: list[FiS2ResidualRow] = []
    unsupported_canonical_units = 0
    if len(canonical_stages) != 1:
        residuals.append(
            _new_residual(
                kind="FI_S2_CANONICAL_STAGE_CARDINALITY",
                reason=f"expected one canonical stage, received {len(canonical_stages)}",
                clause_text=clause_ast.source_text,
            )
        )
    for stage_index, stage in enumerate(canonical_stages):
        if type(stage) is not StageResult:
            unsupported_canonical_units += 1
            residuals.append(
                _new_residual(
                    kind="FI_S2_CANONICAL_STAGE_MALFORMED",
                    reason=f"stage {stage_index} is not an exact StageResult",
                    clause_text=clause_ast.source_text,
                )
            )
            continue
        valid_stage_operation_count = sum(
            type(value) is ResolvedOp for value in stage.value
        )
        stage_declared_total = max(stage.coverage.total, len(stage.value))
        unsupported_canonical_units += max(
            0, stage_declared_total - valid_stage_operation_count
        )
        canonical_stage_evidence.extend(
            _stage_evidence_rows(stage, amendment_id=amendment_id)
        )
        canonical_findings.extend(_finding_row(finding) for finding in stage.findings)
        canonical_residuals.extend(_residual_row(residual) for residual in stage.residuals)
        if not stage.authority.is_neutral:
            residuals.append(
                _new_residual(
                    kind="FI_S2_CANONICAL_STAGE_AUTHORITY_PRESENT",
                    reason="canonical StageResult carries a non-neutral authority surface",
                    clause_text=clause_ast.source_text,
                )
            )
        if stage.coverage.unit != "candidate_ops":
            residuals.append(
                _new_residual(
                    kind="FI_S2_CANONICAL_COVERAGE_UNIT",
                    reason=f"canonical stage coverage unit is {stage.coverage.unit!r}, expected 'candidate_ops'",
                    clause_text=clause_ast.source_text,
                )
            )
        if not stage.coverage.is_partition() or stage.coverage.total != len(stage.value) or stage.coverage.owned != len(stage.value):
            residuals.append(
                _new_residual(
                    kind="FI_S2_CANONICAL_COVERAGE_INCOMPLETE",
                    reason="canonical stage does not exactly account for every observed operation",
                    clause_text=clause_ast.source_text,
                )
            )
        for value in stage.value:
            if type(value) is not ResolvedOp:
                residuals.append(
                    _new_residual(
                        kind="FI_S2_CANONICAL_MEMBER_MALFORMED",
                        reason="canonical stage contains a non-ResolvedOp value",
                        clause_text=clause_ast.source_text,
                    )
                )
                continue
            member = _canonical_member(value, amendment_id=amendment_id)
            if member is None:
                residuals.append(
                    _new_residual(
                        kind="FI_S2_CANONICAL_MEMBER_UNADDRESSABLE",
                        reason="canonical operation lacks a typed target or parse witness",
                        clause_text=clause_ast.source_text,
                    )
                )
                continue
            canonical_members.append(member)

    source_clause_hash = canonical_json_hash(
        {"domain": FI_S2_MEMBER_ACCOUNT_SCHEMA + ":source_clause", "text": clause_ast.source_text}
    )
    if source_clause_hash != FI_S2_SOURCE_CLAUSE_HASH:
        residuals.append(
            _new_residual(
                kind="FI_S2_SOURCE_CLAUSE_PROFILE",
                reason=(
                    "source clause hash does not match the registered "
                    f"2022/526 witness: observed={source_clause_hash}"
                ),
                clause_text=clause_ast.source_text,
            )
        )
    source_ids = [member.member_id for member in source_members]
    canonical_ids = [member.member_id for member in canonical_members]
    expected_source_profile = Counter(
        _source_profile_key(row.action, row.target, row.is_exception)
        for row in _FI_S2_EXPECTED_SOURCE_MEMBERS
    )
    observed_source_profile = Counter(
        _source_profile_key(member.action, member.target, member.is_exception)
        for member in source_members
    )
    if observed_source_profile != expected_source_profile:
        residuals.append(
            _new_residual(
                kind="FI_S2_SOURCE_PROFILE_CENSUS",
                reason=(
                    "fixed 2022/526 source member census differs from the "
                    f"registered profile: expected={sorted(expected_source_profile.items())!r} "
                    f"observed={sorted(observed_source_profile.items())!r}"
                ),
                clause_text=clause_ast.source_text,
            )
        )
    expected_canonical_profile = Counter(
        _canonical_profile_key(row.action, row.target, row.payload_hash)
        for row in _FI_S2_EXPECTED_CANONICAL_MEMBERS
    )
    observed_canonical_profile = Counter(
        _canonical_profile_key(member.action, member.target, member.payload_hash)
        for member in canonical_members
    )
    if observed_canonical_profile != expected_canonical_profile:
        residuals.append(
            _new_residual(
                kind="FI_S2_CANONICAL_PROFILE_CENSUS",
                reason=(
                    "fixed 2022/526 canonical member profile differs from the "
                    f"registered profile: expected={sorted(expected_canonical_profile.items())!r} "
                    f"observed={sorted(observed_canonical_profile.items())!r}"
                ),
                clause_text=clause_ast.source_text,
            )
        )
    if len(set(source_ids)) != len(source_ids):
        residuals.append(
            _new_residual(
                kind="FI_S2_DUPLICATE_SOURCE_MEMBER",
                reason="source population contains duplicate semantic member identities",
                clause_text=clause_ast.source_text,
            )
        )
    if len(set(canonical_ids)) != len(canonical_ids):
        residuals.append(
            _new_residual(
                kind="FI_S2_DUPLICATE_CANONICAL_MEMBER",
                reason="canonical population contains duplicate semantic member identities",
                clause_text=clause_ast.source_text,
            )
        )

    source_by_key: dict[_FiS2JoinKey, list[FiS2SourceMember]] = {}
    for member in source_members:
        source_by_key.setdefault(
            _join_key(
                action=member.action,
                source_span=member.source_span,
                target=member.target,
            ),
            [],
        ).append(member)
    canonical_by_key: dict[_FiS2JoinKey, list[FiS2CanonicalMember]] = {}
    for member in canonical_members:
        canonical_by_key.setdefault(
            _join_key(
                action=member.action,
                source_span=member.source_span,
                target=member.target,
            ),
            [],
        ).append(member)
    relations: list[FiS2Relation] = []
    for key, source_rows in sorted(
        source_by_key.items(),
        key=lambda item: tuple(member.member_id for member in item[1]),
    ):
        canonical_rows = canonical_by_key.get(key, [])
        if len(source_rows) == 1 and len(canonical_rows) == 1:
            source_member = source_rows[0]
            canonical_member = canonical_rows[0]
            relations.append(
                FiS2Relation(
                    status=FiS2RelationStatus.MATCHED,
                    source_member_id=source_member.member_id,
                    canonical_member_id=canonical_member.member_id,
                    canonical_operation_id=canonical_member.operation_id,
                    reason_code="",
                )
            )
            continue
        if len(source_rows) > 1 or len(canonical_rows) > 1:
            residuals.append(
                _new_residual(
                    kind="FI_S2_JOIN_KEY_COLLISION",
                    reason=(
                        "source↔canonical relation key is not one-to-one: "
                        f"source={len(source_rows)} canonical={len(canonical_rows)}"
                    ),
                    clause_text=clause_ast.source_text,
                )
            )
        for source_member in source_rows:
            relations.append(
                FiS2Relation(
                    status=FiS2RelationStatus.UNMATCHED_SOURCE,
                    source_member_id=source_member.member_id,
                    canonical_member_id=None,
                    canonical_operation_id=None,
                    reason_code=(
                        "FI_S2_JOIN_KEY_COLLISION"
                        if len(source_rows) > 1 or len(canonical_rows) > 1
                        else FI_S2_UNMATCHED_SOURCE_MEMBER
                    ),
                )
            )
            residuals.append(
                _new_residual(
                    kind=FI_S2_UNMATCHED_SOURCE_MEMBER,
                    reason=(
                        f"source member {source_member.member_id} has no unique "
                        "canonical operation"
                    ),
                    clause_text=clause_ast.source_text,
                )
            )
    for key, canonical_rows in sorted(
        canonical_by_key.items(),
        key=lambda item: tuple(member.member_id for member in item[1]),
    ):
        source_rows = source_by_key.get(key, [])
        if len(source_rows) == 1 and len(canonical_rows) == 1:
            continue
        for canonical_member in canonical_rows:
            relations.append(
                FiS2Relation(
                    status=FiS2RelationStatus.UNMATCHED_CANONICAL,
                    source_member_id=None,
                    canonical_member_id=canonical_member.member_id,
                    canonical_operation_id=canonical_member.operation_id,
                    reason_code=(
                        "FI_S2_JOIN_KEY_COLLISION"
                        if len(source_rows) > 1 or len(canonical_rows) > 1
                        else FI_S2_UNMATCHED_CANONICAL_MEMBER
                    ),
                )
            )
            residuals.append(
                _new_residual(
                    kind=FI_S2_UNMATCHED_CANONICAL_MEMBER,
                    reason=(
                        f"canonical operation {canonical_member.operation_id!r} "
                        "has no unique source member"
                    ),
                    clause_text=clause_ast.source_text,
                )
            )

    matched_count = sum(relation.status is FiS2RelationStatus.MATCHED for relation in relations)
    source_coverage = FiS2Coverage(
        unit="source_members",
        total=len(source_members) + unsupported_source_units,
        owned=len(source_members),
        residual=unsupported_source_units,
    )
    canonical_coverage = FiS2Coverage(
        unit="canonical_operations",
        total=len(canonical_members) + unsupported_canonical_units,
        owned=len(canonical_members),
        residual=unsupported_canonical_units,
    )
    relation_coverage = FiS2Coverage(
        unit="source_canonical_relations",
        total=source_coverage.total + canonical_coverage.total,
        owned=matched_count * 2,
        residual=source_coverage.total + canonical_coverage.total - matched_count * 2,
    )
    parser_evidence = tuple(
        [
            FiS2EvidenceRow(
                kind="FI_S2.PARSER_STATUS",
                role="observation",
                stage="parse",
                blocking=False,
                source_statute=amendment_id,
                detail_json=_detail_json(
                    {
                        "parser_lane": parse_result.parser_lane,
                        "parse_error": parse_result.parse_error,
                        "parse_residual_count": len(parse_result.residuals),
                        "parse_totality_residual_count": len(parse_result.parse_totality_residuals),
                    }
                ),
            ),
            *(_finding_row(finding) for finding in parse_result.findings),
            *(
                FiS2EvidenceRow(
                    kind="FI_S2.PARSE_RESIDUAL",
                    role="residual",
                    stage="parse",
                    blocking=True,
                    source_statute=amendment_id,
                    detail_json=_detail_json(value),
                )
                for value in parse_result.residuals
            ),
            *(
                FiS2EvidenceRow(
                    kind="FI_S2.PARSE_TOTALITY_RESIDUAL",
                    role="residual",
                    stage="parse_totality",
                    blocking=True,
                    source_statute=amendment_id,
                    detail_json=_detail_json(value),
                )
                for value in parse_result.parse_totality_residuals
            ),
        ]
    )
    slot_facts = _slot_facts(
        tuple(
            finding
            for stage in canonical_stages
            if type(stage) is StageResult
            for finding in stage.findings
        )
    )
    expected_slot_profile = Counter(
        _expected_slot_profile_key(fact) for fact in _FI_S2_EXPECTED_SLOT_FACTS
    )
    observed_slot_profile = Counter(
        _slot_profile_key(fact) for fact in slot_facts
    )
    if observed_slot_profile != expected_slot_profile:
        residuals.append(
            _new_residual(
                kind="FI_S2_SLOT_PROFILE_CENSUS",
                reason=(
                    "fixed 2022/526 sparse-slot census differs from the registered "
                    f"profile: expected={sorted(expected_slot_profile.items())!r} "
                    f"observed={sorted(observed_slot_profile.items())!r}"
                ),
                clause_text=clause_ast.source_text,
            )
        )
    all_residuals = tuple(residuals) + tuple(canonical_residuals)
    expected_qualification_residuals = {
        FI_S2_UNMATCHED_SOURCE_MEMBER,
        FI_S2_UNMATCHED_CANONICAL_MEMBER,
    }
    account_status = (
        FiS2AccountStatus.BLOCKED_INPUT
        if any(
            residual.kind not in expected_qualification_residuals
            for residual in all_residuals
        )
        else FiS2AccountStatus.ACCOUNTED_WITH_RESIDUALS
    )
    canonical_evidence = tuple(canonical_stage_evidence) + tuple(canonical_findings)
    account_without_id = {
        "schema": FI_S2_MEMBER_ACCOUNT_SCHEMA,
        "rule_id": FI_S2_MEMBER_ACCOUNT_RULE_ID,
        "amendment_id": amendment_id,
        "affected_work_id": affected_work_id,
        "source_artifact_hash": source_artifact_hash,
        "source_clause_hash": source_clause_hash,
        "parser_lane": parse_result.parser_lane,
        "source_members": [
            member.identity_projection()
            for member in sorted(source_members, key=lambda item: item.member_id)
        ],
        "canonical_members": [
            member.identity_projection()
            for member in sorted(canonical_members, key=lambda item: item.member_id)
        ],
        "relations": [
            relation.identity_projection()
            for relation in sorted(
                relations,
                key=lambda item: (
                    item.source_member_id or "",
                    item.canonical_member_id or "",
                    item.status.value,
                ),
            )
        ],
        "slot_facts": [
            fact.projection()
            for fact in sorted(
                slot_facts,
                key=lambda item: (
                    item.finding_kind,
                    item.target_norm,
                    item.payload_slot_index or 0,
                    item.payload_slot_label,
                ),
            )
        ],
        "source_coverage": source_coverage.projection(),
        "canonical_coverage": canonical_coverage.projection(),
        "relation_coverage": relation_coverage.projection(),
        "parser_evidence": [row.projection() for row in parser_evidence],
        "canonical_evidence": [row.projection() for row in canonical_evidence],
        "residuals": [row.projection() for row in all_residuals],
        "status": account_status.value,
        "qualification_blocked": True,
        "replay_authorized": False,
        "mutation_authorized": False,
    }
    account_id = canonical_json_hash(account_without_id)
    return FiS2MemberSlotScopeAccount(
        account_id=account_id,
        amendment_id=amendment_id,
        affected_work_id=affected_work_id,
        source_artifact_hash=source_artifact_hash,
        source_clause_hash=source_clause_hash,
        parser_lane=parse_result.parser_lane,
        source_members=tuple(source_members),
        canonical_members=tuple(canonical_members),
        relations=tuple(relations),
        slot_facts=slot_facts,
        source_coverage=source_coverage,
        canonical_coverage=canonical_coverage,
        relation_coverage=relation_coverage,
        parser_evidence=parser_evidence,
        canonical_evidence=canonical_evidence,
        residuals=all_residuals,
        status=account_status,
    )


__all__ = [
    "FI_S2_AFFECTED_WORK_ID",
    "FI_S2_AFFECTING_WORK_ID",
    "FI_S2_MEMBER_ACCOUNT_RULE_ID",
    "FI_S2_MEMBER_ACCOUNT_SCHEMA",
    "FI_S2_SOURCE_ARTIFACT_HASH",
    "FI_S2_SOURCE_CLAUSE_HASH",
    "FiS2AccountStatus",
    "FiS2CanonicalMember",
    "FiS2Coverage",
    "FiS2EvidenceRow",
    "FiS2MemberSlotScopeAccount",
    "FiS2Relation",
    "FiS2RelationStatus",
    "FiS2ResidualRow",
    "FiS2SlotFact",
    "FiS2SourceMember",
    "build_fi_s2_member_slot_scope_account",
]
