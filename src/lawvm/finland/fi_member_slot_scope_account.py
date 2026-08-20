"""Evidence-only S2 member/slot/scope account for the fixed FI witness.

This module composes the existing grammar-owned ``ClauseParseResult`` and
canonical ``StageResult``.  It is deliberately not a source-group binder, a
candidate set, or an execution subject: its output is a total evidence account
and never an input to replay or apply.
"""

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
import json
from collections.abc import Mapping, Sequence
from typing import cast

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.clause_ast import ClauseAST, ClauseNode, RefAmend, ScopedBlock, VerbGroup
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.mutation_events import mutation_event_touched_paths
from lawvm.core.occupancy import OccupancyClass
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
from lawvm.finland.apply_policy import observe_fi_section_occupancy
from lawvm.finland.promotion_apply_occurrence import (
    FiPreApplyOccupancyAssessed,
    FiPreApplyOccupancyNotApplicable,
    FiPreApplyOccupancyUnresolved,
    FiPromotionApplyOccurrence,
    FiPromotionApplyTerminalStatus,
)
from lawvm.finland.promotion_occupancy import FiPreApplyOccupancyUnresolvedReason
from lawvm.finland.statute import ReplayState
from lawvm.substrate.canonical_json import nfc

def _occurrence_intrinsic_id(occurrence: FiPromotionApplyOccurrence) -> str:
    return intrinsic_operation_id_v1(
        occurrence.operation_frame.legal_operation,
        source_statute=occurrence.resolved_op.resolved_source_statute,
    )


def _occurrence_target_path(
    occurrence: FiPromotionApplyOccurrence,
) -> TreePath | None:
    assessment = occurrence.assessment
    if type(assessment) is FiPreApplyOccupancyAssessed:
        return assessment.target_path
    if type(assessment) is FiPreApplyOccupancyNotApplicable:
        equivalence = assessment.target_equivalence
        return equivalence.resolver_target_path if equivalence is not None else None
    if type(assessment) is FiPreApplyOccupancyUnresolved:
        return assessment.evaluated_path
    raise TypeError("occurrence assessment has an unknown exact type")


def _s2_changed_path_projection(path: TreePath) -> TreePath:
    """Normalize the core replay wrapper before the S2 path carrier.

    Mutation events are emitted in the canonical replay-root coordinate frame,
    which may include the anonymous ``hcontainer`` wrapper.  The S2 account's
    exact apply-path grammar deliberately excludes that empty presentation
    wrapper; retaining the substantive path is a projection, not a resolver
    reinterpretation.
    """

    if path and path[0] == ("hcontainer", ""):
        return path[1:]
    return path

FI_MEMBER_SLOT_ACCOUNT_RULE_ID = "fi.s2.member_slot_scope_account.2022_526.v1"
FI_MEMBER_SLOT_ACCOUNT_SCHEMA = "lawvm.fi.s2_member_slot_scope_account.v1"
FI_MEMBER_SLOT_AFFECTING_WORK_ID = "2022/526"
FI_MEMBER_SLOT_AFFECTED_WORK_ID = "2021/978"
FI_MEMBER_SLOT_SOURCE_ARTIFACT_HASH = "sha256:f685cdd0be7b0c81faa57a475fd9595ae9cdeb99f4d950d7fe1a048c774b3045"
FI_MEMBER_SLOT_SOURCE_CLAUSE_HASH = "sha256:f3da3772380cea2853e4ee108715a895a15fdff29f3a1fc2937bd5c6c363535f"
FI_MEMBER_SLOT_UNMATCHED_SOURCE_MEMBER = "FI_S2_SOURCE_MEMBER_UNMATCHED"
FI_MEMBER_SLOT_UNMATCHED_CANONICAL_MEMBER = "FI_S2_CANONICAL_MEMBER_UNMATCHED"
FI_MEMBER_SLOT_RESOLVER_TARGET_DIVERGENT = "FI_S2_RESOLVER_TARGET_DIVERGENT"


class FiMemberSlotAccountStatus(StrEnum):
    """Closure status of the evidence account, never an authority grant."""

    ACCOUNTED_WITH_RESIDUALS = "accounted_with_residuals"
    BLOCKED_INPUT = "blocked_input"


class FiMemberSlotRelationStatus(StrEnum):
    MATCHED = "matched"
    UNMATCHED_SOURCE = "unmatched_source"
    UNMATCHED_CANONICAL = "unmatched_canonical"


@dataclass(frozen=True, slots=True)
class _FiMemberSlotExpectedSourceMember:
    """Registered fixed-profile source census row."""

    action: StructuralAction
    target: LegalAddress
    is_exception: bool = False


@dataclass(frozen=True, slots=True)
class _FiMemberSlotExpectedCanonicalMember:
    """Registered fixed-profile canonical semantic row."""

    action: StructuralAction
    target: LegalAddress
    payload_hash: str


@dataclass(frozen=True, slots=True)
class _FiMemberSlotExpectedSlotFact:
    """Registered sparse-slot fact for the fixed 2022/526 witness."""

    finding_kind: str
    target_norm: str
    target_unit_kind: str
    operation_type: str
    payload_slot_index: int | None
    payload_slot_label: str


@dataclass(frozen=True, slots=True)
class _FiMemberSlotJoinKey:
    """Named source↔canonical join key; never use a positional semantic tuple."""

    action: str
    source_span: tuple[int, int] | None
    target_key_hash: str


@dataclass(frozen=True, slots=True)
class FiMemberSlotCoverage:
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
class FiMemberSlotEvidenceRow:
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
class FiMemberSlotResidualRow:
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
class FiMemberSlotSourceMember:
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
class FiMemberSlotCanonicalMember:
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
class FiMemberSlotSlotFact:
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


_FI_S2_EXPECTED_SOURCE_MEMBERS: tuple[_FiMemberSlotExpectedSourceMember, ...] = (
    _FiMemberSlotExpectedSourceMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("section", "40"), ("subsection", "2"), ("item", "3"))),
    ),
    _FiMemberSlotExpectedSourceMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("section", "42"), ("subsection", "1"), ("item", "4"))),
    ),
    _FiMemberSlotExpectedSourceMember(StructuralAction.REPLACE, LegalAddress(path=(("section", "45"),))),
    _FiMemberSlotExpectedSourceMember(StructuralAction.REPLACE, LegalAddress(path=(("section", "46"),))),
    _FiMemberSlotExpectedSourceMember(StructuralAction.REPLACE, LegalAddress(path=(("section", "47"),))),
    _FiMemberSlotExpectedSourceMember(StructuralAction.REPLACE, LegalAddress(path=(("section", "48"),))),
    _FiMemberSlotExpectedSourceMember(StructuralAction.REPLACE, LegalAddress(path=(("appendix", "5"),))),
    _FiMemberSlotExpectedSourceMember(
        StructuralAction.INSERT,
        LegalAddress(path=(("section", "40"), ("subsection", "2"), ("item", "4"))),
    ),
    _FiMemberSlotExpectedSourceMember(
        StructuralAction.INSERT,
        LegalAddress(path=(("section", "40"), ("subsection", "3"))),
    ),
    _FiMemberSlotExpectedSourceMember(StructuralAction.INSERT, LegalAddress(path=(("section", "45a"),))),
)

_FI_S2_EXPECTED_CANONICAL_MEMBERS: tuple[_FiMemberSlotExpectedCanonicalMember, ...] = (
    _FiMemberSlotExpectedCanonicalMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "5"), ("section", "40"), ("subsection", "2"), ("item", "3"))),
        "sha256:3526c4a904db95b005e39ebc0a2a8d2d3d41e39449428a479d17e959e14348eb",
    ),
    _FiMemberSlotExpectedCanonicalMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "5"), ("section", "42"), ("subsection", "1"), ("item", "4"))),
        "sha256:105aa3788dae385536c6d9f287650d1e0c940a388357d62215485f5f33342972",
    ),
    _FiMemberSlotExpectedCanonicalMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "6"), ("section", "45"),)),
        "sha256:dbef9365439350335af1992aca7978e6dad6e6899c07fd7679131d135166e445",
    ),
    _FiMemberSlotExpectedCanonicalMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "6"), ("section", "46"),)),
        "sha256:64bcd921858ac6acc49323206bb501af762a11bd0ca2de4961335f4ba6291641",
    ),
    _FiMemberSlotExpectedCanonicalMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "6"), ("section", "47"),)),
        "sha256:051c30b709fa1d83227c4533555cdbe41894b52403556f737aec3af38347c0f8",
    ),
    _FiMemberSlotExpectedCanonicalMember(
        StructuralAction.REPLACE,
        LegalAddress(path=(("chapter", "6"), ("section", "48"),)),
        "sha256:92a26e76962b189af9e3936e9905674f10e423c78b2989b74d21c4da7d68b4f0",
    ),
    _FiMemberSlotExpectedCanonicalMember(
        StructuralAction.INSERT,
        LegalAddress(path=(("chapter", "5"), ("section", "40"), ("subsection", "2"), ("item", "4"))),
        "sha256:3526c4a904db95b005e39ebc0a2a8d2d3d41e39449428a479d17e959e14348eb",
    ),
    _FiMemberSlotExpectedCanonicalMember(
        StructuralAction.INSERT,
        LegalAddress(path=(("chapter", "5"), ("section", "40"), ("subsection", "3"))),
        "sha256:dd1e39607368f2f08d1e9d46580ae05e4ae113f27280d45d5a0d792fbb1fbba6",
    ),
    _FiMemberSlotExpectedCanonicalMember(
        StructuralAction.INSERT,
        LegalAddress(path=(("chapter", "6"), ("section", "45a"),)),
        "sha256:b8ff0e3a1995e11c532c67fbe22a94ed8880e95a7531093ee2f5dcbe1de39210",
    ),
)

_FI_S2_EXPECTED_SLOT_FACTS: tuple[_FiMemberSlotExpectedSlotFact, ...] = (
    _FiMemberSlotExpectedSlotFact(
        finding_kind="ELAB.SPARSE_SLOT_BINDING",
        target_norm="40",
        target_unit_kind="section",
        operation_type="REPLACE",
        payload_slot_index=1,
        payload_slot_label="2",
    ),
    _FiMemberSlotExpectedSlotFact(
        finding_kind="ELAB.SPARSE_SLOT_BINDING",
        target_norm="40",
        target_unit_kind="section",
        operation_type="INSERT",
        payload_slot_index=1,
        payload_slot_label="2",
    ),
    _FiMemberSlotExpectedSlotFact(
        finding_kind="ELAB.SPARSE_SLOT_BINDING",
        target_norm="40",
        target_unit_kind="section",
        operation_type="INSERT",
        payload_slot_index=2,
        payload_slot_label="3",
    ),
    _FiMemberSlotExpectedSlotFact(
        finding_kind="ELAB.SPARSE_SLOT_BINDING",
        target_norm="42",
        target_unit_kind="section",
        operation_type="REPLACE",
        payload_slot_index=1,
        payload_slot_label="1",
    ),
)


@dataclass(frozen=True, slots=True)
class FiMemberSlotRelation:
    """One source↔canonical relation, including explicit unmatched rows."""

    relation_status: FiMemberSlotRelationStatus
    source_member_id: str | None
    canonical_member_id: str | None
    canonical_operation_id: str | None
    reason_code: str

    @property
    def status(self) -> FiMemberSlotRelationStatus:
        """Compatibility view; the serialized field is relation-scoped."""
        return self.relation_status

    def identity_projection(self) -> dict[str, JsonValue]:
        return {
            "relation_status": self.relation_status.value,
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
class FiMemberSlotScopeAccount:
    """Complete S2 account; no field grants replay or mutation authority."""

    account_id: str
    amendment_id: str
    affected_work_id: str
    source_artifact_hash: str
    source_clause_hash: str
    parser_lane: str
    source_members: tuple[FiMemberSlotSourceMember, ...]
    canonical_members: tuple[FiMemberSlotCanonicalMember, ...]
    relations: tuple[FiMemberSlotRelation, ...]
    slot_facts: tuple[FiMemberSlotSlotFact, ...]
    source_coverage: FiMemberSlotCoverage
    canonical_coverage: FiMemberSlotCoverage
    relation_coverage: FiMemberSlotCoverage
    parser_evidence: tuple[FiMemberSlotEvidenceRow, ...]
    canonical_evidence: tuple[FiMemberSlotEvidenceRow, ...]
    residuals: tuple[FiMemberSlotResidualRow, ...]
    account_status: FiMemberSlotAccountStatus
    qualification_blocked: bool = True
    replay_authorized: bool = False
    mutation_authorized: bool = False

    @property
    def status(self) -> FiMemberSlotAccountStatus:
        """Compatibility view; account status is namespaced on the wire."""
        return self.account_status

    def __post_init__(self) -> None:
        if not is_content_hash(self.account_id):
            raise ValueError("FiS2 account_id must be a sha256 content hash")
        if self.account_id != self.recompute_account_id():
            raise ValueError("FiS2 account_id is stale")
        if self.amendment_id != FI_MEMBER_SLOT_AFFECTING_WORK_ID:
            raise ValueError("S2 account is fixed to affecting work 2022/526")
        if self.affected_work_id != FI_MEMBER_SLOT_AFFECTED_WORK_ID:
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
            "schema": FI_MEMBER_SLOT_ACCOUNT_SCHEMA,
            "rule_id": FI_MEMBER_SLOT_ACCOUNT_RULE_ID,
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
                        item.relation_status.value,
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
            "account_status": self.account_status.value,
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


FI_MEMBER_SLOT_APPLY_ACCOUNT_RULE_ID = "fi.s2.group_apply_account.2022_526.v1"
FI_MEMBER_SLOT_APPLY_ACCOUNT_SCHEMA = "lawvm.fi.s2_group_apply_account.v1"


class FiMemberSlotApplyAccountStatus(StrEnum):
    """Observation-only closure status for the three-member INSERT group."""

    OBSERVED_WITH_RESIDUALS = "observed_with_residuals"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class FiMemberSlotApplyResidualRow:
    """One explicit apply-account gap; no missing terminal is implicit."""

    kind: str
    reason: str
    member_id: str
    expected: str
    actual: str

    def __post_init__(self) -> None:
        for name, value in (
            ("kind", self.kind),
            ("reason", self.reason),
            ("member_id", self.member_id),
            ("expected", self.expected),
            ("actual", self.actual),
        ):
            if type(value) is not str or value != value.strip() or value != nfc(value):
                raise ValueError(f"{name} must be canonical NFC text")

    def projection(self) -> dict[str, JsonValue]:
        return {
            "kind": self.kind,
            "reason": self.reason,
            "member_id": self.member_id,
            "expected": self.expected,
            "actual": self.actual,
        }


@dataclass(frozen=True, slots=True)
class FiMemberSlotApplyOrderEvidence:
    """Named source/apply order lanes; neither lane is an identity key."""

    source_member_ids: tuple[str, ...]
    apply_intrinsic_operation_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        for field_name, values in (
            ("source_member_ids", self.source_member_ids),
            ("apply_intrinsic_operation_ids", self.apply_intrinsic_operation_ids),
        ):
            if type(values) is not tuple or any(
                type(value) is not str
                or not value
                or value != value.strip()
                or value != nfc(value)
                for value in values
            ):
                raise TypeError(f"{field_name} must be an exact text tuple")

    def projection(self) -> dict[str, JsonValue]:
        return {
            "source_member_ids": list(self.source_member_ids),
            "apply_intrinsic_operation_ids": list(
                self.apply_intrinsic_operation_ids
            ),
        }


def _exact_apply_path(value: object) -> bool:
    return type(value) is tuple and all(
        type(step) is tuple
        and len(step) == 2
        and type(step[0]) is str
        and type(step[1]) is str
        and bool(step[0])
        and bool(step[1])
        and step[0] == nfc(step[0])
        and step[1] == nfc(step[1])
        for step in value
    )


@dataclass(frozen=True, slots=True)
class FiMemberSlotApplyMemberObservation:
    """One canonical S2 member joined to an apply-owned occurrence, if any."""

    source_member_id: str
    canonical_member_id: str
    operation_id: str
    intrinsic_operation_id: str
    occurrence: FiPromotionApplyOccurrence | None
    terminal_status: FiPromotionApplyTerminalStatus | None
    before_state_root: str | None
    after_state_root: str | None
    resolver_target_path: TreePath | None
    pre_occupancy: OccupancyClass | None
    post_occupancy: OccupancyClass | None
    receipt_op_id: str | None
    receipt_declared_paths: tuple[TreePath, ...]
    changed_paths: tuple[TreePath, ...]
    residual_codes: tuple[str, ...]

    def __post_init__(self) -> None:
        for field_name, value in (
            ("source_member_id", self.source_member_id),
            ("canonical_member_id", self.canonical_member_id),
            ("operation_id", self.operation_id),
            ("intrinsic_operation_id", self.intrinsic_operation_id),
        ):
            if type(value) is not str or not value or value != nfc(value):
                raise ValueError(f"{field_name} must be canonical non-empty text")
        for field_name, value in (
            ("before_state_root", self.before_state_root),
            ("after_state_root", self.after_state_root),
        ):
            if value is not None and (type(value) is not str or not is_content_hash(value)):
                raise ValueError(f"{field_name} must be a content hash or None")
        if self.resolver_target_path is not None and not _exact_apply_path(
            self.resolver_target_path
        ):
            raise TypeError("resolver_target_path must be an exact TreePath or None")
        for field_name, paths in (
            ("receipt_declared_paths", self.receipt_declared_paths),
            ("changed_paths", self.changed_paths),
        ):
            if type(paths) is not tuple or any(not _exact_apply_path(path) for path in paths):
                raise TypeError(f"{field_name} must be an exact TreePath tuple")
        if type(self.receipt_op_id) is not str and self.receipt_op_id is not None:
            raise TypeError("receipt_op_id must be canonical text or None")
        if self.receipt_op_id is not None and not self.receipt_op_id:
            raise ValueError("receipt_op_id must be non-empty when present")
        if type(self.terminal_status) is not FiPromotionApplyTerminalStatus and (
            self.terminal_status is not None
        ):
            raise TypeError("terminal_status must be exact or None")
        for field_name, value in (
            ("pre_occupancy", self.pre_occupancy),
            ("post_occupancy", self.post_occupancy),
        ):
            if value is not None and type(value) is not OccupancyClass:
                raise TypeError(f"{field_name} must be exact OccupancyClass or None")
        if type(self.residual_codes) is not tuple or any(
            type(code) is not str
            or not code
            or code != code.strip()
            or code != nfc(code)
            for code in self.residual_codes
        ):
            raise TypeError("residual_codes must be an exact canonical text tuple")
        occurrence = self.occurrence
        if occurrence is None:
            if any(
                value is not None
                for value in (
                    self.terminal_status,
                    self.before_state_root,
                    self.after_state_root,
                    self.resolver_target_path,
                    self.pre_occupancy,
                    self.post_occupancy,
                    self.receipt_op_id,
                )
            ) or self.receipt_declared_paths or self.changed_paths:
                raise ValueError("a missing occurrence cannot claim apply facts")
            if not self.residual_codes:
                raise ValueError("a missing occurrence requires a typed residual")
            return
        if type(occurrence) is not FiPromotionApplyOccurrence:
            raise TypeError("occurrence must be exactly FiPromotionApplyOccurrence or None")
        if self.operation_id != occurrence.resolved_op.op_id:
            raise ValueError("operation_id disagrees with the occurrence")
        if self.intrinsic_operation_id != _occurrence_intrinsic_id(occurrence):
            raise ValueError("intrinsic_operation_id disagrees with the occurrence")
        if self.terminal_status is not occurrence.terminal_status:
            raise ValueError("terminal status disagrees with the occurrence")
        if self.before_state_root != occurrence.before_state.snapshot_root:
            raise ValueError("before state root disagrees with the occurrence")
        expected_after_root = (
            occurrence.after_state.snapshot_root if occurrence.after_state is not None else None
        )
        if self.after_state_root != expected_after_root:
            raise ValueError("after state root disagrees with the occurrence")
        expected_target = _occurrence_target_path(occurrence)
        if self.resolver_target_path != expected_target:
            raise ValueError("resolver target path disagrees with the occurrence")
        expected_pre = (
            occurrence.assessment.observed_before
            if type(occurrence.assessment) is FiPreApplyOccupancyAssessed
            else None
        )
        if self.pre_occupancy is not expected_pre:
            raise ValueError("pre-occupancy fact disagrees with the occurrence")
        expected_post = None
        if occurrence.after_state is not None:
            expected_post = observe_fi_section_occupancy(
                ReplayState(occurrence.after_state.to_ir_node()),
                expected_target,
            )
        if self.post_occupancy is not expected_post:
            raise ValueError("post-occupancy fact disagrees with the occurrence")
        evidence = occurrence.landed_write_evidence
        expected_receipt_op_id = evidence.receipt.op_id if evidence is not None else None
        expected_receipt_paths = evidence.receipt.declared_footprint if evidence is not None else ()
        if self.receipt_op_id != expected_receipt_op_id:
            raise ValueError("receipt operation id disagrees with the occurrence")
        if self.receipt_declared_paths != expected_receipt_paths:
            raise ValueError("receipt footprint disagrees with the occurrence")
        expected_changed_paths = tuple(
            sorted(
                {
                    _s2_changed_path_projection(path)
                    for event in occurrence.mutation_events
                    for path in mutation_event_touched_paths(event)
                }
            )
        )
        if self.changed_paths != expected_changed_paths:
            raise ValueError("changed paths disagree with the occurrence")

    def identity_projection(self) -> dict[str, JsonValue]:
        return {
            "source_member_id": self.source_member_id,
            "canonical_member_id": self.canonical_member_id,
            "operation_id": self.operation_id,
            "intrinsic_operation_id": self.intrinsic_operation_id,
            "terminal_status": (
                self.terminal_status.value if self.terminal_status is not None else None
            ),
            "before_state_root": self.before_state_root,
            "after_state_root": self.after_state_root,
            "resolver_target_path": (
                [list(step) for step in self.resolver_target_path]
                if self.resolver_target_path is not None
                else None
            ),
            "pre_occupancy": self.pre_occupancy.value if self.pre_occupancy is not None else None,
            "post_occupancy": self.post_occupancy.value if self.post_occupancy is not None else None,
            "receipt_op_id": self.receipt_op_id,
            "receipt_declared_paths": [
                [list(step) for step in path] for path in self.receipt_declared_paths
            ],
            "changed_paths": [[list(step) for step in path] for path in self.changed_paths],
            "residual_codes": list(self.residual_codes),
        }

    def projection(self) -> dict[str, JsonValue]:
        return self.identity_projection()


@dataclass(frozen=True, slots=True)
class FiMemberSlotGroupApplyAccount:
    """Group-local apply evidence; never a standalone execution subject."""

    account_id: str
    s2_account_id: str
    amendment_id: str
    affected_work_id: str
    source_member_ids: tuple[str, ...]
    canonical_member_ids: tuple[str, ...]
    member_observations: tuple[FiMemberSlotApplyMemberObservation, ...]
    order_evidence: FiMemberSlotApplyOrderEvidence
    outer_residuals: tuple[FiMemberSlotResidualRow, ...]
    unmatched_occurrences: tuple[FiPromotionApplyOccurrence, ...]
    residuals: tuple[FiMemberSlotApplyResidualRow, ...]
    apply_status: FiMemberSlotApplyAccountStatus
    sequential_nonatomic: bool = True
    atomicity_not_computed: bool = True
    qualification_blocked: bool = True
    replay_authorized: bool = False
    mutation_authorized: bool = False

    @property
    def status(self) -> FiMemberSlotApplyAccountStatus:
        """Compatibility view; apply status is namespaced on the wire."""
        return self.apply_status

    def __post_init__(self) -> None:
        if not is_content_hash(self.account_id) or self.account_id != self.recompute_account_id():
            raise ValueError("S2 apply account_id is stale")
        if self.s2_account_id != self.s2_account_id.strip() or not is_content_hash(
            self.s2_account_id
        ):
            raise ValueError("s2_account_id must be a content hash")
        if self.amendment_id != FI_MEMBER_SLOT_AFFECTING_WORK_ID or self.affected_work_id != FI_MEMBER_SLOT_AFFECTED_WORK_ID:
            raise ValueError("S2 apply account has the wrong fixed work pair")
        for field_name, values in (
            ("source_member_ids", self.source_member_ids),
            ("canonical_member_ids", self.canonical_member_ids),
        ):
            if type(values) is not tuple or any(type(value) is not str or not value for value in values):
                raise TypeError(f"{field_name} must be an exact text tuple")
        if type(self.member_observations) is not tuple or any(
            type(row) is not FiMemberSlotApplyMemberObservation for row in self.member_observations
        ):
            raise TypeError("member_observations must be exact typed rows")
        if type(self.outer_residuals) is not tuple or any(
            type(row) is not FiMemberSlotResidualRow for row in self.outer_residuals
        ):
            raise TypeError("outer_residuals must be exact S2 residual rows")
        if type(self.unmatched_occurrences) is not tuple or any(
            type(row) is not FiPromotionApplyOccurrence for row in self.unmatched_occurrences
        ):
            raise TypeError("unmatched_occurrences must be exact occurrences")
        if type(self.residuals) is not tuple or any(
            type(row) is not FiMemberSlotApplyResidualRow for row in self.residuals
        ):
            raise TypeError("residuals must be exact apply residual rows")
        if type(self.apply_status) is not FiMemberSlotApplyAccountStatus:
            raise TypeError("status must be exact FiS2ApplyAccountStatus")
        for field_name, value in (
            ("sequential_nonatomic", self.sequential_nonatomic),
            ("atomicity_not_computed", self.atomicity_not_computed),
            ("qualification_blocked", self.qualification_blocked),
            ("replay_authorized", self.replay_authorized),
            ("mutation_authorized", self.mutation_authorized),
        ):
            if type(value) is not bool:
                raise TypeError(f"{field_name} must be bool")
        if not self.sequential_nonatomic or not self.atomicity_not_computed:
            raise ValueError("S2 apply account must stay sequential and non-atomic")
        if self.replay_authorized or self.mutation_authorized or not self.qualification_blocked:
            raise ValueError("S2 apply account cannot carry authority or qualification")

    def _identity_body(self) -> dict[str, JsonValue]:
        return _s2_apply_identity_body(self)

    def recompute_account_id(self) -> str:
        return canonical_json_hash(self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "account_id": self.account_id,
            "member_observations": [row.projection() for row in self.member_observations],
            "outer_residuals": [row.projection() for row in self.outer_residuals],
            "replay_authorized": False,
            "mutation_authorized": False,
        }


def _s2_apply_identity_body(account: FiMemberSlotGroupApplyAccount) -> dict[str, JsonValue]:
    return {
        "schema": FI_MEMBER_SLOT_APPLY_ACCOUNT_SCHEMA,
        "rule_id": FI_MEMBER_SLOT_APPLY_ACCOUNT_RULE_ID,
        "s2_account_id": account.s2_account_id,
        "amendment_id": account.amendment_id,
        "affected_work_id": account.affected_work_id,
        "source_member_ids": list(account.source_member_ids),
        "canonical_member_ids": list(account.canonical_member_ids),
        "member_observations": [
            row.identity_projection()
            for row in sorted(
                account.member_observations,
                key=lambda item: item.canonical_member_id,
            )
        ],
        "order_evidence": account.order_evidence.projection(),
        "outer_residuals": [
            row.projection()
            for row in sorted(
                account.outer_residuals,
                key=lambda item: (item.kind, item.source_unit_id, item.text),
            )
        ],
        "unmatched_occurrences": [
            {
                "op_id": occurrence.resolved_op.op_id,
                "intrinsic_operation_id": _occurrence_intrinsic_id(occurrence),
                "member_ordinal": occurrence.member_ordinal,
                "apply_sequence_ordinal": occurrence.apply_sequence_ordinal,
                "before_state_root": occurrence.before_state.snapshot_root,
                "after_state_root": (
                    occurrence.after_state.snapshot_root
                    if occurrence.after_state is not None
                    else None
                ),
            }
            for occurrence in sorted(
                account.unmatched_occurrences,
                key=lambda item: (
                    _occurrence_intrinsic_id(item),
                    item.apply_sequence_ordinal,
                ),
            )
        ],
        "residuals": [
            row.projection()
            for row in sorted(
                account.residuals,
                key=lambda item: (item.kind, item.member_id, item.actual),
            )
        ],
        "apply_status": account.apply_status.value,
        "sequential_nonatomic": True,
        "atomicity_not_computed": True,
        "qualification_blocked": True,
        "replay_authorized": False,
        "mutation_authorized": False,
    }


def _new_s2_apply_residual(
    *,
    kind: str,
    reason: str,
    member_id: str,
    expected: str = "",
    actual: str = "",
) -> FiMemberSlotApplyResidualRow:
    return FiMemberSlotApplyResidualRow(
        kind=kind,
        reason=reason,
        member_id=member_id,
        expected=expected[:400],
        actual=actual[:400],
    )


def _s2_apply_member_observation(
    *,
    source_member_id: str,
    canonical_member: FiMemberSlotCanonicalMember,
    occurrence: FiPromotionApplyOccurrence | None,
    residual_codes: list[str],
) -> FiMemberSlotApplyMemberObservation:
    if occurrence is None:
        return FiMemberSlotApplyMemberObservation(
            source_member_id=source_member_id,
            canonical_member_id=canonical_member.member_id,
            operation_id=canonical_member.operation_id,
            intrinsic_operation_id=canonical_member.intrinsic_operation_id,
            occurrence=None,
            terminal_status=None,
            before_state_root=None,
            after_state_root=None,
            resolver_target_path=None,
            pre_occupancy=None,
            post_occupancy=None,
            receipt_op_id=None,
            receipt_declared_paths=(),
            changed_paths=(),
            residual_codes=tuple(sorted(set(residual_codes))),
        )

    pre_occupancy = (
        occurrence.assessment.observed_before
        if type(occurrence.assessment) is FiPreApplyOccupancyAssessed
        else None
    )
    if pre_occupancy is None:
        residual_codes.append("FI_S2_PRE_OCCUPANCY_NOT_COMPUTED")
    if (
        type(occurrence.assessment) is FiPreApplyOccupancyUnresolved
        and occurrence.assessment.reason
        is FiPreApplyOccupancyUnresolvedReason.RESOLVER_TARGET_DIVERGENT
    ):
        # Keep the apply-owned resolver mismatch visible at the S2 account
        # waist as well as inside the nested occurrence.  The account remains
        # residual-bearing; this code never selects or repairs a target.
        residual_codes.append(FI_MEMBER_SLOT_RESOLVER_TARGET_DIVERGENT)
    post_occupancy = None
    if occurrence.after_state is not None:
        post_occupancy = observe_fi_section_occupancy(
            ReplayState(occurrence.after_state.to_ir_node()),
            _occurrence_target_path(occurrence),
        )
    if post_occupancy is None:
        residual_codes.append("FI_S2_POST_OCCUPANCY_NOT_COMPUTED")
    if occurrence.projection_residuals:
        residual_codes.append("FI_S2_OCCURRENCE_PROJECTION_RESIDUAL")
    evidence = occurrence.landed_write_evidence
    receipt_op_id = evidence.receipt.op_id if evidence is not None else None
    receipt_declared_paths = evidence.receipt.declared_footprint if evidence is not None else ()
    changed_paths = tuple(
        sorted(
            {
                _s2_changed_path_projection(path)
                for event in occurrence.mutation_events
                for path in mutation_event_touched_paths(event)
            }
        )
    )
    return FiMemberSlotApplyMemberObservation(
        source_member_id=source_member_id,
        canonical_member_id=canonical_member.member_id,
        operation_id=occurrence.resolved_op.op_id,
        intrinsic_operation_id=_occurrence_intrinsic_id(occurrence),
        occurrence=occurrence,
        terminal_status=occurrence.terminal_status,
        before_state_root=occurrence.before_state.snapshot_root,
        after_state_root=(
            occurrence.after_state.snapshot_root
            if occurrence.after_state is not None
            else None
        ),
        resolver_target_path=_occurrence_target_path(occurrence),
        pre_occupancy=pre_occupancy,
        post_occupancy=post_occupancy,
        receipt_op_id=receipt_op_id,
        receipt_declared_paths=receipt_declared_paths,
        changed_paths=changed_paths,
        residual_codes=tuple(sorted(set(residual_codes))),
    )


def build_fi_member_slot_group_apply_account(
    account: FiMemberSlotScopeAccount,
    occurrences: Sequence[FiPromotionApplyOccurrence],
) -> FiMemberSlotGroupApplyAccount:
    """Join apply-owned occurrences to the fixed S2 INSERT group.

    The S2 parser/canonical account supplies only the expected member set.  It
    never creates a resolver attempt or a terminal.  Missing, duplicate, or
    foreign occurrences remain typed residuals/rows, and the returned account
    is always non-authorizing.
    """

    if type(account) is not FiMemberSlotScopeAccount:
        raise TypeError("account must be exactly FiS2MemberSlotScopeAccount")
    if type(occurrences) not in (tuple, list):
        raise TypeError("occurrences must be an exact tuple or list")
    residuals: list[FiMemberSlotApplyResidualRow] = []
    typed_occurrences: list[FiPromotionApplyOccurrence] = []
    for index, occurrence in enumerate(occurrences):
        if type(occurrence) is not FiPromotionApplyOccurrence:
            residuals.append(
                _new_s2_apply_residual(
                    kind="FI_S2_APPLY_OCCURRENCE_TYPE",
                    reason="apply occurrence is not the exact typed owner",
                    member_id=f"occurrence:{index}",
                    expected="FiPromotionApplyOccurrence",
                    actual=f"{type(occurrence).__module__}.{type(occurrence).__qualname__}",
                )
            )
            continue
        typed_occurrences.append(occurrence)

    source_members = tuple(
        sorted(
            (
                member
                for member in account.source_members
                if member.group_ordinal == 1
            ),
            key=lambda member: member.member_ordinal,
        )
    )
    if len(source_members) != 3:
        residuals.append(
            _new_s2_apply_residual(
                kind="FI_S2_APPLY_GROUP_CENSUS",
                reason="fixed S2 INSERT group is not exactly three source members",
                member_id="group:1",
                expected="3",
                actual=str(len(source_members)),
            )
        )

    canonical_by_id = {
        member.member_id: member for member in account.canonical_members
    }
    canonical_group: dict[str, FiMemberSlotCanonicalMember] = {}
    source_to_canonical: dict[str, str] = {}
    for source_member in source_members:
        matching_relations = tuple(
            relation
            for relation in account.relations
            if relation.source_member_id == source_member.member_id
        )
        if len(matching_relations) != 1:
            residuals.append(
                _new_s2_apply_residual(
                    kind="FI_S2_APPLY_SOURCE_RELATION",
                    reason="source member lacks one exact canonical relation",
                    member_id=source_member.member_id,
                    expected="one matched relation",
                    actual=str(len(matching_relations)),
                )
            )
            continue
        relation = matching_relations[0]
        if relation.canonical_member_id is None:
            residuals.append(
                _new_s2_apply_residual(
                    kind="FI_S2_APPLY_CANONICAL_MEMBER_MISSING",
                    reason="S2 relation has no canonical member",
                    member_id=source_member.member_id,
                    expected="canonical member id",
                    actual="none",
                )
            )
            continue
        canonical_member = canonical_by_id.get(relation.canonical_member_id)
        if canonical_member is None:
            residuals.append(
                _new_s2_apply_residual(
                    kind="FI_S2_APPLY_CANONICAL_MEMBER_MISSING",
                    reason="S2 relation points outside the canonical population",
                    member_id=source_member.member_id,
                    expected=relation.canonical_member_id,
                    actual="absent",
                )
            )
            continue
        source_to_canonical[source_member.member_id] = canonical_member.member_id
        canonical_group[canonical_member.member_id] = canonical_member
        if source_member.action is not StructuralAction.INSERT or canonical_member.action is not StructuralAction.INSERT:
            residuals.append(
                _new_s2_apply_residual(
                    kind="FI_S2_APPLY_ACTION_FAMILY_MISMATCH",
                    reason="group-local apply account is limited to INSERT members",
                    member_id=source_member.member_id,
                    expected="insert",
                    actual=f"{source_member.action.value}/{canonical_member.action.value}",
                )
            )

    if len(canonical_group) != 3:
        residuals.append(
            _new_s2_apply_residual(
                kind="FI_S2_APPLY_CANONICAL_GROUP_CENSUS",
                reason="fixed S2 INSERT group is not exactly three canonical members",
                member_id="group:1",
                expected="3",
                actual=str(len(canonical_group)),
            )
        )

    expected_by_intrinsic = {
        member.intrinsic_operation_id: member
        for member in canonical_group.values()
    }
    matched: dict[str, FiPromotionApplyOccurrence] = {}
    unmatched: list[FiPromotionApplyOccurrence] = []
    for occurrence in typed_occurrences:
        intrinsic_id = _occurrence_intrinsic_id(occurrence)
        expected_member = expected_by_intrinsic.get(intrinsic_id)
        if expected_member is None:
            unmatched.append(occurrence)
            residuals.append(
                _new_s2_apply_residual(
                    kind="FI_S2_APPLY_SURPLUS_OCCURRENCE",
                    reason="occurrence is outside the exact S2 INSERT group",
                    member_id=intrinsic_id,
                    expected="one of the three S2 canonical intrinsic ids",
                    actual=occurrence.resolved_op.op_id,
                )
            )
            continue
        if intrinsic_id in matched:
            unmatched.append(occurrence)
            residuals.append(
                _new_s2_apply_residual(
                    kind="FI_S2_APPLY_DUPLICATE_TERMINAL",
                    reason="more than one apply terminal claims one canonical member",
                    member_id=expected_member.member_id,
                    expected="one occurrence",
                    actual=occurrence.resolved_op.op_id,
                )
            )
            continue
        matched[intrinsic_id] = occurrence

    observations: list[FiMemberSlotApplyMemberObservation] = []
    for source_member in source_members:
        canonical_id = source_to_canonical.get(source_member.member_id)
        if canonical_id is None:
            continue
        canonical_member = canonical_by_id[canonical_id]
        occurrence = matched.get(canonical_member.intrinsic_operation_id)
        member_residuals: list[str] = []
        if occurrence is None:
            member_residuals.append("FI_S2_APPLY_TERMINAL_MISSING")
            residuals.append(
                _new_s2_apply_residual(
                    kind="FI_S2_APPLY_TERMINAL_MISSING",
                    reason="the ordinary replay path supplied no apply-owned occurrence",
                    member_id=canonical_member.member_id,
                    expected=canonical_member.operation_id,
                    actual="missing",
                )
            )
        else:
            if occurrence.resolved_op.op_id != canonical_member.operation_id:
                member_residuals.append("FI_S2_APPLY_OPERATION_ID_MISMATCH")
                residuals.append(
                    _new_s2_apply_residual(
                        kind="FI_S2_APPLY_OPERATION_ID_MISMATCH",
                        reason="occurrence intrinsic identity is paired with a different producer id",
                        member_id=canonical_member.member_id,
                        expected=canonical_member.operation_id,
                        actual=occurrence.resolved_op.op_id,
                    )
                )
            if occurrence.operation_frame.legal_operation.action is not StructuralAction.INSERT:
                member_residuals.append("FI_S2_APPLY_ACTION_FAMILY_MISMATCH")
            if occurrence.resolved_op.resolved_source_statute != FI_MEMBER_SLOT_AFFECTING_WORK_ID:
                member_residuals.append("FI_S2_APPLY_SOURCE_STATUTE_MISMATCH")
        observation = _s2_apply_member_observation(
            source_member_id=source_member.member_id,
            canonical_member=canonical_member,
            occurrence=occurrence,
            residual_codes=member_residuals,
        )
        observations.append(observation)
        for code in observation.residual_codes:
            if not any(
                row.kind == code and row.member_id == canonical_member.member_id
                for row in residuals
            ):
                residuals.append(
                    _new_s2_apply_residual(
                        kind=code,
                        reason="member apply observation is not complete",
                        member_id=canonical_member.member_id,
                    )
                )

    ordered_occurrences = tuple(
        sorted(
            matched.values(),
            key=lambda occurrence: occurrence.apply_sequence_ordinal,
        )
    )
    for previous, current in zip(
        ordered_occurrences,
        ordered_occurrences[1:],
        strict=False,
    ):
        if previous.after_state is None or previous.after_state.snapshot_root != current.before_state.snapshot_root:
            residuals.append(
                _new_s2_apply_residual(
                    kind="FI_S2_APPLY_STATE_CHAIN_DISCONTINUITY",
                    reason="sequential apply occurrences do not share an exact state root",
                    member_id=current.resolved_op.op_id,
                    expected=(
                        previous.after_state.snapshot_root
                        if previous.after_state is not None
                        else "after-state-root"
                    ),
                    actual=current.before_state.snapshot_root,
                )
            )

    order_evidence = FiMemberSlotApplyOrderEvidence(
        source_member_ids=tuple(member.member_id for member in source_members),
        apply_intrinsic_operation_ids=tuple(
            _occurrence_intrinsic_id(occurrence)
            for occurrence in ordered_occurrences
        ),
    )
    status = (
        FiMemberSlotApplyAccountStatus.OBSERVED_WITH_RESIDUALS
        if not residuals
        else FiMemberSlotApplyAccountStatus.BLOCKED
    )
    provisional = object.__new__(FiMemberSlotGroupApplyAccount)
    object.__setattr__(provisional, "s2_account_id", account.account_id)
    object.__setattr__(provisional, "amendment_id", account.amendment_id)
    object.__setattr__(provisional, "affected_work_id", account.affected_work_id)
    object.__setattr__(provisional, "source_member_ids", tuple(member.member_id for member in source_members))
    object.__setattr__(provisional, "canonical_member_ids", tuple(sorted(canonical_group)))
    object.__setattr__(provisional, "member_observations", tuple(observations))
    object.__setattr__(provisional, "order_evidence", order_evidence)
    object.__setattr__(provisional, "outer_residuals", tuple(account.residuals))
    object.__setattr__(provisional, "unmatched_occurrences", tuple(unmatched))
    object.__setattr__(provisional, "residuals", tuple(residuals))
    object.__setattr__(provisional, "apply_status", status)
    account_id = canonical_json_hash(_s2_apply_identity_body(provisional))
    return FiMemberSlotGroupApplyAccount(
        account_id=account_id,
        s2_account_id=account.account_id,
        amendment_id=account.amendment_id,
        affected_work_id=account.affected_work_id,
        source_member_ids=tuple(member.member_id for member in source_members),
        canonical_member_ids=tuple(sorted(canonical_group)),
        member_observations=tuple(observations),
        order_evidence=order_evidence,
        outer_residuals=tuple(account.residuals),
        unmatched_occurrences=tuple(unmatched),
        residuals=tuple(residuals),
        apply_status=status,
    )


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


def _finding_row(finding: Finding) -> FiMemberSlotEvidenceRow:
    return FiMemberSlotEvidenceRow(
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
) -> tuple[FiMemberSlotEvidenceRow, ...]:
    """Retain every typed StageResult witness instead of only its findings."""

    return tuple(
        FiMemberSlotEvidenceRow(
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


def _residual_row(residual: Residual) -> FiMemberSlotResidualRow:
    return FiMemberSlotResidualRow(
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
) -> _FiMemberSlotJoinKey:
    """Build the fixed account's named source↔canonical relation key."""

    return _FiMemberSlotJoinKey(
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
) -> FiMemberSlotSourceMember:
    witness = node.parse_witness
    source_span = witness.source_span if type(witness) is ParseWitness else node.source_tokens
    rule_id = witness.rule_id if type(witness) is ParseWitness else (node.witness_rule_id or "")
    witness_hash = _witness_hash(witness)
    identity = {
        "domain": FI_MEMBER_SLOT_ACCOUNT_RULE_ID + ":source",
        "action": node.action.value,
        "target": _address_projection(node.target),
        "group_scope": _address_projection(group_scope),
        "source_span": _span_projection(source_span),
        "parse_rule_id": rule_id,
        "parse_witness_hash": witness_hash,
        "is_exception": node.is_exception,
    }
    return FiMemberSlotSourceMember(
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


def _canonical_member(resolved: ResolvedOp, *, amendment_id: str) -> FiMemberSlotCanonicalMember | None:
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
            "scope_resolution_confidence": confidence_text,
            "source_scope": _detail_json(resolved._source_descendant_scope_result),
        }
    )
    identity = {
        "domain": FI_MEMBER_SLOT_ACCOUNT_RULE_ID + ":canonical",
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
    return FiMemberSlotCanonicalMember(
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


def _slot_facts(findings: tuple[Finding, ...]) -> tuple[FiMemberSlotSlotFact, ...]:
    facts: list[FiMemberSlotSlotFact] = []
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
            FiMemberSlotSlotFact(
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


def _slot_profile_key(fact: FiMemberSlotSlotFact) -> str:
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


def _expected_slot_profile_key(fact: _FiMemberSlotExpectedSlotFact) -> str:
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


def _new_residual(*, kind: str, reason: str, clause_text: str, blocking: bool = True) -> FiMemberSlotResidualRow:
    return FiMemberSlotResidualRow(
        kind=kind,
        reason=reason,
        scope=FI_MEMBER_SLOT_ACCOUNT_RULE_ID,
        source_unit_id=FI_MEMBER_SLOT_AFFECTING_WORK_ID,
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


def build_fi_member_slot_scope_account(
    parse_result: ClauseParseResult,
    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...],
    *,
    source_artifact_hash: str,
    amendment_id: str = FI_MEMBER_SLOT_AFFECTING_WORK_ID,
    affected_work_id: str = FI_MEMBER_SLOT_AFFECTED_WORK_ID,
) -> FiMemberSlotScopeAccount:
    """Compose a fixed S2 account from the live parser and canonical stage."""

    if type(parse_result) is not ClauseParseResult:
        raise TypeError("S2 account requires exact ClauseParseResult")
    if type(canonical_stages) is not tuple:
        raise TypeError("S2 account requires a tuple of StageResult values")
    if amendment_id != FI_MEMBER_SLOT_AFFECTING_WORK_ID or affected_work_id != FI_MEMBER_SLOT_AFFECTED_WORK_ID:
        raise ValueError("S2 account is only registered for 2022/526 -> 2021/978")
    if not is_content_hash(source_artifact_hash):
        raise ValueError("S2 account requires a sha256 source artifact hash")
    clause_ast = parse_result.clause_ast
    if type(clause_ast) is not ClauseAST:
        raise TypeError("S2 account requires exact ClauseAST")

    residuals: list[FiMemberSlotResidualRow] = []
    source_members: list[FiMemberSlotSourceMember] = []
    unsupported_source_units = 0
    if source_artifact_hash != FI_MEMBER_SLOT_SOURCE_ARTIFACT_HASH:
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

    canonical_members: list[FiMemberSlotCanonicalMember] = []
    canonical_findings: list[FiMemberSlotEvidenceRow] = []
    canonical_stage_evidence: list[FiMemberSlotEvidenceRow] = []
    canonical_residuals: list[FiMemberSlotResidualRow] = []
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
        {"domain": FI_MEMBER_SLOT_ACCOUNT_SCHEMA + ":source_clause", "text": clause_ast.source_text}
    )
    if source_clause_hash != FI_MEMBER_SLOT_SOURCE_CLAUSE_HASH:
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

    source_by_key: dict[_FiMemberSlotJoinKey, list[FiMemberSlotSourceMember]] = {}
    for member in source_members:
        source_by_key.setdefault(
            _join_key(
                action=member.action,
                source_span=member.source_span,
                target=member.target,
            ),
            [],
        ).append(member)
    canonical_by_key: dict[_FiMemberSlotJoinKey, list[FiMemberSlotCanonicalMember]] = {}
    for member in canonical_members:
        canonical_by_key.setdefault(
            _join_key(
                action=member.action,
                source_span=member.source_span,
                target=member.target,
            ),
            [],
        ).append(member)
    relations: list[FiMemberSlotRelation] = []
    for key, source_rows in sorted(
        source_by_key.items(),
        key=lambda item: tuple(member.member_id for member in item[1]),
    ):
        canonical_rows = (canonical_by_key[key] if key in canonical_by_key else [])
        if len(source_rows) == 1 and len(canonical_rows) == 1:
            source_member = source_rows[0]
            canonical_member = canonical_rows[0]
            relations.append(
                FiMemberSlotRelation(
                    relation_status=FiMemberSlotRelationStatus.MATCHED,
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
                FiMemberSlotRelation(
                    relation_status=FiMemberSlotRelationStatus.UNMATCHED_SOURCE,
                    source_member_id=source_member.member_id,
                    canonical_member_id=None,
                    canonical_operation_id=None,
                    reason_code=(
                        "FI_S2_JOIN_KEY_COLLISION"
                        if len(source_rows) > 1 or len(canonical_rows) > 1
                        else FI_MEMBER_SLOT_UNMATCHED_SOURCE_MEMBER
                    ),
                )
            )
            residuals.append(
                _new_residual(
                    kind=FI_MEMBER_SLOT_UNMATCHED_SOURCE_MEMBER,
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
        source_rows = (source_by_key[key] if key in source_by_key else [])
        if len(source_rows) == 1 and len(canonical_rows) == 1:
            continue
        for canonical_member in canonical_rows:
            relations.append(
                FiMemberSlotRelation(
                    relation_status=FiMemberSlotRelationStatus.UNMATCHED_CANONICAL,
                    source_member_id=None,
                    canonical_member_id=canonical_member.member_id,
                    canonical_operation_id=canonical_member.operation_id,
                    reason_code=(
                        "FI_S2_JOIN_KEY_COLLISION"
                        if len(source_rows) > 1 or len(canonical_rows) > 1
                        else FI_MEMBER_SLOT_UNMATCHED_CANONICAL_MEMBER
                    ),
                )
            )
            residuals.append(
                _new_residual(
                    kind=FI_MEMBER_SLOT_UNMATCHED_CANONICAL_MEMBER,
                    reason=(
                        f"canonical operation {canonical_member.operation_id!r} "
                        "has no unique source member"
                    ),
                    clause_text=clause_ast.source_text,
                )
            )

    matched_count = sum(relation.status is FiMemberSlotRelationStatus.MATCHED for relation in relations)
    source_coverage = FiMemberSlotCoverage(
        unit="source_members",
        total=len(source_members) + unsupported_source_units,
        owned=len(source_members),
        residual=unsupported_source_units,
    )
    canonical_coverage = FiMemberSlotCoverage(
        unit="canonical_operations",
        total=len(canonical_members) + unsupported_canonical_units,
        owned=len(canonical_members),
        residual=unsupported_canonical_units,
    )
    relation_coverage = FiMemberSlotCoverage(
        unit="source_canonical_relations",
        total=source_coverage.total + canonical_coverage.total,
        owned=matched_count * 2,
        residual=source_coverage.total + canonical_coverage.total - matched_count * 2,
    )
    parser_evidence = tuple(
        [
            FiMemberSlotEvidenceRow(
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
                FiMemberSlotEvidenceRow(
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
                FiMemberSlotEvidenceRow(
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
        FI_MEMBER_SLOT_UNMATCHED_SOURCE_MEMBER,
        FI_MEMBER_SLOT_UNMATCHED_CANONICAL_MEMBER,
    }
    account_status = (
        FiMemberSlotAccountStatus.BLOCKED_INPUT
        if any(
            residual.kind not in expected_qualification_residuals
            for residual in all_residuals
        )
        else FiMemberSlotAccountStatus.ACCOUNTED_WITH_RESIDUALS
    )
    canonical_evidence = tuple(canonical_stage_evidence) + tuple(canonical_findings)
    account_without_id = {
        "schema": FI_MEMBER_SLOT_ACCOUNT_SCHEMA,
        "rule_id": FI_MEMBER_SLOT_ACCOUNT_RULE_ID,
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
                    item.relation_status.value,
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
        "account_status": account_status.value,
        "qualification_blocked": True,
        "replay_authorized": False,
        "mutation_authorized": False,
    }
    account_id = canonical_json_hash(account_without_id)
    return FiMemberSlotScopeAccount(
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
        account_status=account_status,
    )


__all__ = [
    "FI_MEMBER_SLOT_AFFECTED_WORK_ID",
    "FI_MEMBER_SLOT_AFFECTING_WORK_ID",
    "FI_MEMBER_SLOT_ACCOUNT_RULE_ID",
    "FI_MEMBER_SLOT_ACCOUNT_SCHEMA",
    "FI_MEMBER_SLOT_SOURCE_ARTIFACT_HASH",
    "FI_MEMBER_SLOT_SOURCE_CLAUSE_HASH",
    "FI_MEMBER_SLOT_APPLY_ACCOUNT_RULE_ID",
    "FI_MEMBER_SLOT_APPLY_ACCOUNT_SCHEMA",
    "FI_MEMBER_SLOT_RESOLVER_TARGET_DIVERGENT",
    "FiMemberSlotAccountStatus",
    "FiMemberSlotApplyAccountStatus",
    "FiMemberSlotApplyMemberObservation",
    "FiMemberSlotApplyOrderEvidence",
    "FiMemberSlotApplyResidualRow",
    "FiMemberSlotCanonicalMember",
    "FiMemberSlotCoverage",
    "FiMemberSlotGroupApplyAccount",
    "FiMemberSlotEvidenceRow",
    "FiMemberSlotScopeAccount",
    "FiMemberSlotRelation",
    "FiMemberSlotRelationStatus",
    "FiMemberSlotResidualRow",
    "FiMemberSlotSlotFact",
    "FiMemberSlotSourceMember",
    "build_fi_member_slot_group_apply_account",
    "build_fi_member_slot_scope_account",
]
