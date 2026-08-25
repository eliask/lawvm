"""The bounded, evidence-only FI ordinary candidate-population account.

This banked A3a module models the first-link account for the selected unscoped
``2026/87 → 2023/127`` witness.  It recomputes the source-member ↔ canonical
operation crosswalk from the typed ``ClauseParseResult`` and the canonical
``ResolvedOp`` stage; it never consumes the pilot binder's qualified status,
raw prose, list position, or a producer-carried authorization flag.

The A3b observation sink is now live on the exact populated archive witness,
but the existing ``FiSourceGroupBinding`` remains the sole canonical
production owner until an independent old/new parity packet proves an identity
crosswalk and supplies a deletion/projection migration for that legacy owner.
This module has no replay or apply authority.  Missing or rejected acquisition
is retained as ``FiOrdinaryCandidateDossierRejection``; no synthetic parse or
canonical-operation owner is invented for an absent source.

The two member candidate sets are deliberately compiler-emitted interpretation
populations, not claims of legal-interpretation exhaustiveness.  Subjects are
``SubjectKind.SINGLE`` evidence descriptors with an explicit unbound-resolver
marker; A4/A5 must replace that marker with the actual apply-owned resolver
attempt before any occurrence/account promotion can be considered.
"""

from dataclasses import dataclass, field
from collections.abc import Mapping
import json
from typing import ClassVar, TypeAlias, cast

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.clause_ast import ClauseAST, RefAmend, VerbGroup
from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.operation_calculus import project_operation_identity
from lawvm.core.parse_witness import parse_witness_to_dict
from lawvm.core.provenance import OperationSource
from lawvm.core.promotion_chain_carriers.candidate import CandidateClaim
from lawvm.core.promotion_chain_carriers.candidate_set import (
    CandidateRecord,
    CandidateSet,
)
from lawvm.core.candidate_set_coverage import (
    CANDIDATE_SET_COMPLETE,
    CandidateSetCoverage,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    applicability_extent_commitment,
    elaborated_payload_commitment,
    ExecutionSubjectDescriptor,
    ExecutionSubjectMember,
    SubjectKind,
    UnrepresentableSubjectError,
)
from lawvm.core.promotion_chain_carriers.hashing import (
        canonical_json_hash,
    content_address,
    is_content_hash,
)
from lawvm.core.promotion_chain_carriers.types import (
    EffectiveTimeScope,
    PayloadMaterialityKind,
)
from lawvm.core.filter_result import FilterResult, RejectedItem
from lawvm.core.phase_result import Finding, phase_detail_mapping_or_none
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.stage_result import CoverageCertificate, EvidenceBundle, StageResult
from lawvm.finland.execution_subject_adapter import extract_closed_executable_operation
from lawvm.finland.execution_subject_reconcile import (
    ActionReconciliationError,
    reconcile_action_family,
)
from lawvm.finland.johtolause.api import ClauseParseResult
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.source_history_qualification import (
    FI_2026_87_AFFECTED_WORK_ID,
    FI_2026_87_AFFECTING_WORK_ID,
    FI_2026_87_SOURCE_RULE_ID,
    FiHistoricalSourceResidualCode,
    FiHistoricalSourcePopulationQualification,
)
from lawvm.substrate.roots import leaf_hash

FI_ORDINARY_CANDIDATE_RULE_ID = "fi.ordinary_candidate_population.2026_87.v1"
FI_ORDINARY_CANDIDATE_GENERATOR_RULE_ID = (
    "fi.ordinary_candidate_generator.closed_resolved_op.v1"
)
FI_ORDINARY_GROUP_RULE_ID = "fi.ordinary_candidate_group.sequential_nonatomic.v1"
FI_ORDINARY_UNBOUND_RESOLVER_RULE_ID = "fi.ordinary_candidate.resolver_unbound.v1"
FI_ORDINARY_A3B_REGISTERED_NONBLOCKING_RULE_ID = (
    "fi.ordinary_candidate.a3b.registered_nonblocking.v1"
)
FI_ORDINARY_A3B_REJECTION_RULE_ID = "fi.ordinary_candidate.a3b.rejection.v1"
FI_ORDINARY_A3B_ALLOWED_SOURCE_RESIDUAL_CODES = frozenset(
    {
        FiHistoricalSourceResidualCode.CURRENTNESS_NOT_COMPUTED,
        FiHistoricalSourceResidualCode.CORRECTION_NOT_COMPUTED,
    }
)
FI_ORDINARY_A3B_ALLOWED_STAGE_FINDING_KIND = "ELAB.PAYLOAD_COMPLETENESS"
FI_ORDINARY_A3A_POLICY_ID = "fi.ordinary_candidate.policy.a3a_strict.v1"
FI_ORDINARY_A3B_POLICY_ID = FI_ORDINARY_A3B_REGISTERED_NONBLOCKING_RULE_ID


@dataclass(frozen=True, slots=True)
class _ExpectedOrdinarySourceMember:
    action: str
    target_address: tuple[tuple[str, str], ...]
    target_special: str | None
    target_ordinals: tuple[tuple[int, int], ...]
    target_root: str | None
    is_exception: bool


@dataclass(frozen=True, slots=True)
class _AddressFacets:
    special: str | None
    ordinals: tuple[tuple[int, int], ...]
    root: str | None


@dataclass(frozen=True, slots=True)
class _SourceWitnessKey:
    """Named duplicate-detection projection for one parser-owned witness."""

    action: str
    target_address: tuple[tuple[str, str], ...]
    rule_id: str
    source_span: tuple[int, int]
    parse_witness_hash: str


@dataclass(frozen=True, slots=True)
class _RegisteredPayloadFindingKey:
    target_norm: str
    reasons: tuple[str, ...]
    tail_policy: str
    target_chapter: str


def _registered_payload_finding_sort_key(
    key: _RegisteredPayloadFindingKey,
) -> tuple[str, tuple[str, ...], str, str]:
    return (key.target_norm, key.reasons, key.tail_policy, key.target_chapter)


FI_ORDINARY_A3B_EXPECTED_PAYLOAD_FINDING_KEYS = (
    _RegisteredPayloadFindingKey(
        target_norm="3",
        reasons=("no_sparse_or_fragmentary_signals",),
        tail_policy="replace_if_target_scope_requires",
        target_chapter="",
    ),
    _RegisteredPayloadFindingKey(
        target_norm="4",
        reasons=("no_sparse_or_fragmentary_signals",),
        tail_policy="replace_if_target_scope_requires",
        target_chapter="",
    ),
)


_FI_2026_87_EXPECTED_SOURCE_MEMBERS: tuple[_ExpectedOrdinarySourceMember, ...] = (
    _ExpectedOrdinarySourceMember(
        action="replace",
        target_address=(("section", "3"),),
        target_special=None,
        target_ordinals=(),
        target_root=None,
        is_exception=False,
    ),
    _ExpectedOrdinarySourceMember(
        action="replace",
        target_address=(("section", "4"),),
        target_special=None,
        target_ordinals=(),
        target_root=None,
        is_exception=False,
    ),
)
_FI_CANONICAL_ACTION_FAMILY: dict[str, str] = {
    "replace": "fi.replace",
    "insert": "fi.insert",
    "repeal": "fi.repeal",
    "renumber": "fi.relabel",
}
FI_ORDINARY_CANDIDATE_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "draft_source_group_binding_status",
    "canonical_list_position",
    "legacy_or_display_operation_id",
    "raw_text_reparse_after_typed_parse",
    "legal_interpretation_exhaustiveness",
    "execution_authorization",
)


@dataclass(frozen=True, slots=True)
class FiOrdinaryCandidateResidual:
    """One typed first-link population residual."""

    code: str
    subject_id: str
    detail: str
    blocking: bool = True
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        for name in ("code", "subject_id", "detail"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"candidate residual {name} must be non-empty text")
        if type(self.blocking) is not bool:
            raise TypeError("candidate residual blocking must be bool")
        object.__setattr__(
            self,
            "residual_id",
            leaf_hash(
                "fi_ordinary_candidate_residual",
                {
                    "code": self.code,
                    "subject_id": self.subject_id,
                    "detail": self.detail,
                    "blocking": self.blocking,
                },
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_candidate_residual.v1",
            "code": self.code,
            "subject_id": self.subject_id,
            "detail": self.detail,
            "blocking": self.blocking,
            "residual_id": self.residual_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiOrdinaryCandidateDossierRejection:
    """Typed A3b terminal for a requested dossier that cannot be built.

    The observation sink must distinguish an enabled-but-unavailable source
    from an intentionally disabled sink.  This carrier is deliberately not a
    dossier and cannot be consumed by replay, apply, or promotion admission.
    It retains the concrete boundary failure without inventing parse or
    canonical-operation owners that were never acquired.
    """

    amendment_id: str
    code: str
    detail: str
    evidence_refs: tuple[str, ...] = ()
    blocking: bool = True
    rejection_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in ("amendment_id", "code", "detail"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"ordinary dossier rejection {name} is required")
        if type(self.evidence_refs) is not tuple or any(
            type(ref) is not str or not ref.strip() for ref in self.evidence_refs
        ):
            raise TypeError("ordinary dossier rejection evidence_refs must be text tuple")
        if type(self.blocking) is not bool or not self.blocking:
            raise ValueError("ordinary dossier rejection must be blocking")
        object.__setattr__(
            self,
            "rejection_id",
            content_address(
                "fi_ordinary_candidate_dossier_rejection",
                {
                    "schema": "lawvm.fi.ordinary_candidate_dossier_rejection.v1",
                    "rule_id": FI_ORDINARY_A3B_REJECTION_RULE_ID,
                    "amendment_id": self.amendment_id,
                    "code": self.code,
                    "detail": self.detail,
                    "evidence_refs": list(self.evidence_refs),
                    "blocking": self.blocking,
                },
            ),
        )

    @property
    def valid(self) -> bool:
        return False

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_candidate_dossier_rejection.v1",
            "rule_id": FI_ORDINARY_A3B_REJECTION_RULE_ID,
            "amendment_id": self.amendment_id,
            "code": self.code,
            "detail": self.detail,
            "evidence_refs": list(self.evidence_refs),
            "blocking": self.blocking,
            "rejection_id": self.rejection_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }


def _address_projection(address: LegalAddress) -> tuple[tuple[str, str], ...]:
    return tuple((kind, label) for kind, label in address.path)


def _address_full_projection(address: LegalAddress) -> dict[str, JsonValue]:
    return {
        "path": [[kind, label] for kind, label in address.path],
        "special": address.special.value if address.special is not None else None,
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
        "root": address.root,
    }


def _address_facets(
    address: LegalAddress,
) -> _AddressFacets:
    return _AddressFacets(
        special=address.special.value if address.special is not None else None,
        ordinals=tuple(address.ordinals),
        root=address.root,
    )


def _optional_address_digest(address: LegalAddress | None) -> str:
    return canonical_json_hash(
        None if address is None else _address_full_projection(address)
    )


def _witness_hash(node: RefAmend) -> str | None:
    witness = node.parse_witness
    if witness is None or witness.source_span is None:
        return None
    return canonical_json_hash(parse_witness_to_dict(witness))


def _witness_span(node: RefAmend) -> tuple[int, int] | None:
    witness = node.parse_witness
    if witness is None:
        return None
    return witness.source_span


def _evidence_witness_projection(
    witness: DigestWitness | SourceWitness,
) -> dict[str, JsonValue]:
    if type(witness) is DigestWitness:
        return {
            "kind": "digest",
            "digest_algorithm": witness.digest_algorithm,
            "digest": witness.digest,
        }
    if type(witness) is SourceWitness:
        return {
            "kind": "source",
            **(witness.to_dict()),
        }
    raise TypeError("ordinary canonical evidence contains an unsupported witness")


def _evidence_bundle_projection(bundle: EvidenceBundle) -> list[JsonValue]:
    projections = [
        _evidence_witness_projection(witness) for witness in bundle.witnesses
    ]
    return sorted(projections, key=canonical_json_hash)


def _bounded_json_detail(label: str, value: object) -> str:
    try:
        wire_value: WireValue = to_wire_jsonable(
            value,
            path="fi_ordinary_candidate.detail",
        )
        encoded = json.dumps(wire_value, sort_keys=True, ensure_ascii=False)
    except (RecursionError, TypeError, ValueError) as error:
        encoded = f"<unserializable:{type(error).__name__}:{error}> {value!r}"
    digest = canonical_json_hash(encoded)
    return f"{label} digest={digest} payload={encoded[:400]}"


def _semantic_closed_projection(closed: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """Normalize the immutable subject projection for semantic identity.

    The FI adapter must retain those labels in the closed execution subject for
    compatibility tracing, but they are not intrinsic identity.  The semantic
    candidate crosswalk therefore commits the intrinsic operation id and the
    remaining closed projection, never ``op_0``/``op_1`` or another display id.

    The boundary projection hash is itself derived from a producer-owned
    ``LegalOperation`` projection and therefore cannot be carried into a
    producer-independent identity.  It is deliberately replaced with a
    versioned neutral marker; all other closed lanes remain present and are
    hashed unchanged.
    """

    identity = cast(dict[str, JsonValue], closed["operation_identity"])
    semantic_identity: dict[str, JsonValue] = {
        key: identity[key]
        for key in identity
        if key not in {"op_id", "amendment_op_id", "legal_operation_id"}
    }
    boundary = cast(dict[str, JsonValue], closed["mutation_boundary_binding"])
    semantic_boundary = {
        **boundary,
        "legal_operation_projection_hash": (
            "fi.ordinary.semantic_subject.boundary_hash.neutralized.v1"
        ),
    }
    return {
        **closed,
        "operation_identity": semantic_identity,
        "mutation_boundary_binding": semantic_boundary,
    }


def _execution_identity_digest(closed: dict[str, JsonValue]) -> str:
    identity = cast(dict[str, JsonValue], closed["operation_identity"])
    return canonical_json_hash(
        {
            key: identity[key]
            for key in (
                "intrinsic_operation_id",
                "intrinsic_identity_schema",
                "intrinsic_identity_role",
                "qualification_residual_code",
            )
        }
    )


@dataclass(frozen=True, slots=True)
class FiOrdinarySourceMember:
    """One parser-owned source member in source order."""

    member_id: str
    group_id: str
    group_order: int
    action: str
    is_exception: bool
    target_address: tuple[tuple[str, str], ...]
    target_special: str | None
    target_ordinals: tuple[tuple[int, int], ...]
    target_root: str | None
    anchor_digest: str
    rule_id: str
    source_span: tuple[int, int]
    parse_witness_hash: str

    def __post_init__(self) -> None:
        for name in (
            "member_id",
            "group_id",
            "action",
            "anchor_digest",
            "rule_id",
            "parse_witness_hash",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise TypeError(f"ordinary source member {name} must be non-empty text")
        if not is_content_hash(self.member_id):
            raise ValueError("ordinary source member member_id must be a content hash")
        if type(self.group_order) is not int or isinstance(self.group_order, bool) or self.group_order < 0:
            raise ValueError("ordinary source member group_order must be a non-negative int")
        if type(self.is_exception) is not bool:
            raise TypeError("ordinary source member is_exception must be bool")
        if type(self.target_address) is not tuple or any(
            type(pair) is not tuple
            or len(pair) != 2
            or any(type(value) is not str or not value.strip() for value in pair)
            for pair in self.target_address
        ):
            raise TypeError("ordinary source member target_address must be tuple pairs")
        if self.target_special is not None and (
            type(self.target_special) is not str or not self.target_special.strip()
        ):
            raise TypeError("ordinary source member target_special must be text or None")
        if type(self.target_ordinals) is not tuple or any(
            type(pair) is not tuple
            or len(pair) != 2
            or any(type(value) is not int or isinstance(value, bool) for value in pair)
            for pair in self.target_ordinals
        ):
            raise TypeError("ordinary source member target_ordinals must be tuple pairs")
        if self.target_root is not None and (
            type(self.target_root) is not str or not self.target_root.strip()
        ):
            raise TypeError("ordinary source member target_root must be text or None")
        if (
            type(self.source_span) is not tuple
            or len(self.source_span) != 2
            or any(type(value) is not int or isinstance(value, bool) for value in self.source_span)
            or self.source_span[0] < 0
            or self.source_span[1] < self.source_span[0]
        ):
            raise ValueError("ordinary source member source_span must be an ordered pair")
        if self.member_id != self.recompute_member_id():
            raise ValueError("ordinary source member member_id does not bind its fields")

    def recompute_member_id(self) -> str:
        return content_address(
            "fi_ordinary_source_member",
            {
                "group_id": self.group_id,
                "action": self.action,
                "is_exception": self.is_exception,
                "target": {
                    "path": [list(item) for item in self.target_address],
                    "special": self.target_special,
                    "ordinals": [list(item) for item in self.target_ordinals],
                    "root": self.target_root,
                },
                "anchor_digest": self.anchor_digest,
                "rule_id": self.rule_id,
                "source_span": list(self.source_span),
                "parse_witness_hash": self.parse_witness_hash,
            },
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_source_member.v1",
            "member_id": self.member_id,
            "group_id": self.group_id,
            "group_order": self.group_order,
            "action": self.action,
            "is_exception": self.is_exception,
            "target_address": [list(item) for item in self.target_address],
            "target_special": self.target_special,
            "target_ordinals": [list(item) for item in self.target_ordinals],
            "target_root": self.target_root,
            "anchor_digest": self.anchor_digest,
            "rule_id": self.rule_id,
            "source_span": list(self.source_span),
            "parse_witness_hash": self.parse_witness_hash,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiOrdinaryPopulationUnit:
    """One observed outer-population unit in an explicit filter lane.

    ``unit_id`` is an evidence observation address, not a provision identity.
    It remains present when the unit is rejected so a malformed, surplus, or
    duplicate canonical input cannot disappear behind a residual string.
    """

    unit_id: str
    unit_kind: str
    subject_id: str
    observation: FiOrdinaryPopulationObservation

    def __post_init__(self) -> None:
        if not is_content_hash(self.unit_id):
            raise ValueError("ordinary population unit_id must be a content hash")
        if self.unit_kind not in {"source_member", "canonical_member"}:
            raise ValueError("ordinary population unit_kind is not recognised")
        if type(self.subject_id) is not str or not self.subject_id.strip():
            raise ValueError("ordinary population subject_id is required")
        if type(self.observation) is not FiOrdinaryPopulationObservation:
            raise TypeError("ordinary population observation must be exact")
        expected_domain = (
            "fi_ordinary_source_observation"
            if self.unit_kind == "source_member"
            else "fi_ordinary_canonical_observation"
        )
        if self.observation.identity_domain != expected_domain:
            raise ValueError(
                "ordinary population observation domain does not bind its unit kind"
            )
        if self.observation.observation_id != self.subject_id:
            raise ValueError("ordinary population subject_id must bind its observation")
        if self.unit_id != _population_unit_id(self.unit_kind, self.subject_id):
            raise ValueError(
                "ordinary population unit_id must bind its unit kind and subject"
            )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_population_unit.v1",
            "unit_id": self.unit_id,
            "unit_kind": self.unit_kind,
            "subject_id": self.subject_id,
            "observation": self.observation.to_canonical_dict(),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiOrdinaryCanonicalMember:
    """One canonical member matched without positional identity."""

    source_member_id: str
    member_id: str
    operation_id: str
    intrinsic_operation_id: str
    effect_id: str
    occurrence_id: str
    execution_identity_digest: str
    semantic_projection_hash: str
    action: str
    target_address: tuple[tuple[str, str], ...]
    target_special: str | None
    target_ordinals: tuple[tuple[int, int], ...]
    target_root: str | None
    anchor_digest: str
    rule_id: str
    source_span: tuple[int, int]
    parse_witness_hash: str

    def __post_init__(self) -> None:
        for name in (
            "source_member_id",
            "member_id",
            "operation_id",
            "intrinsic_operation_id",
            "effect_id",
            "occurrence_id",
            "execution_identity_digest",
            "semantic_projection_hash",
            "action",
            "anchor_digest",
            "rule_id",
            "parse_witness_hash",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise TypeError(
                    f"ordinary canonical member {name} must be non-empty text"
                )
        for name in (
            "source_member_id",
            "member_id",
            "execution_identity_digest",
            "semantic_projection_hash",
            "parse_witness_hash",
        ):
            if not is_content_hash(getattr(self, name)):
                raise ValueError(
                    f"ordinary canonical member {name} must be a content hash"
                )
        if type(self.target_address) is not tuple or any(
            type(pair) is not tuple
            or len(pair) != 2
            or any(type(value) is not str or not value.strip() for value in pair)
            for pair in self.target_address
        ):
            raise TypeError("ordinary canonical member target_address must be tuple pairs")
        if self.target_special is not None and (
            type(self.target_special) is not str or not self.target_special.strip()
        ):
            raise TypeError("ordinary canonical member target_special must be text or None")
        if type(self.target_ordinals) is not tuple or any(
            type(pair) is not tuple
            or len(pair) != 2
            or any(type(value) is not int or isinstance(value, bool) for value in pair)
            for pair in self.target_ordinals
        ):
            raise TypeError("ordinary canonical member target_ordinals must be tuple pairs")
        if self.target_root is not None and (
            type(self.target_root) is not str or not self.target_root.strip()
        ):
            raise TypeError("ordinary canonical member target_root must be text or None")
        if (
            type(self.source_span) is not tuple
            or len(self.source_span) != 2
            or any(type(value) is not int or isinstance(value, bool) for value in self.source_span)
            or self.source_span[0] < 0
            or self.source_span[1] < self.source_span[0]
        ):
            raise ValueError("ordinary canonical member source_span must be an ordered pair")
        if self.member_id != self.recompute_member_id():
            raise ValueError("ordinary canonical member member_id does not bind its fields")

    def recompute_member_id(self) -> str:
        return content_address(
            "fi_ordinary_canonical_member",
            {
                "source_member_id": self.source_member_id,
                "intrinsic_operation_id": self.intrinsic_operation_id,
                "occurrence_id": self.occurrence_id,
                "effect_id": self.effect_id,
                "execution_identity_digest": self.execution_identity_digest,
                "semantic_projection_hash": self.semantic_projection_hash,
                "anchor_digest": self.anchor_digest,
                "parse_witness_hash": self.parse_witness_hash,
            },
        )

    def identity_projection(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_canonical_member.identity.v1",
            "source_member_id": self.source_member_id,
            "member_id": self.member_id,
            "intrinsic_operation_id": self.intrinsic_operation_id,
            "effect_id": self.effect_id,
            "occurrence_id": self.occurrence_id,
            "execution_identity_digest": self.execution_identity_digest,
            "semantic_projection_hash": self.semantic_projection_hash,
            "action": self.action,
            "target_address": [list(item) for item in self.target_address],
            "target_special": self.target_special,
            "target_ordinals": [list(item) for item in self.target_ordinals],
            "target_root": self.target_root,
            "anchor_digest": self.anchor_digest,
            "rule_id": self.rule_id,
            "source_span": list(self.source_span),
            "parse_witness_hash": self.parse_witness_hash,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_canonical_member.v1",
            "source_member_id": self.source_member_id,
            "member_id": self.member_id,
            "operation_id": self.operation_id,
            "intrinsic_operation_id": self.intrinsic_operation_id,
            "effect_id": self.effect_id,
            "occurrence_id": self.occurrence_id,
            "execution_identity_digest": self.execution_identity_digest,
            "semantic_projection_hash": self.semantic_projection_hash,
            "action": self.action,
            "target_address": [list(item) for item in self.target_address],
            "target_special": self.target_special,
            "target_ordinals": [list(item) for item in self.target_ordinals],
            "target_root": self.target_root,
            "anchor_digest": self.anchor_digest,
            "rule_id": self.rule_id,
            "source_span": list(self.source_span),
            "parse_witness_hash": self.parse_witness_hash,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiOrdinaryPopulationObservation:
    """Inspectable typed descriptor for every outer-population observation."""

    observation_id: str
    identity_domain: str
    owner_id: str | None
    carrier_type: str
    action: str | None = None
    is_exception: bool | None = None
    target_address: tuple[tuple[str, str], ...] = ()
    target_special: str | None = None
    target_ordinals: tuple[tuple[int, int], ...] = ()
    target_root: str | None = None
    group_id: str | None = None
    anchor_digest: str | None = None
    rule_id: str | None = None
    source_span: tuple[int, int] | None = None
    parse_witness_hash: str | None = None
    source_statute: str | None = None
    occurrence_id: str | None = None
    effect_id: str | None = None

    def __post_init__(self) -> None:
        if not is_content_hash(self.observation_id):
            raise ValueError("population observation id must be a content hash")
        if self.identity_domain not in {
            "fi_ordinary_source_observation",
            "fi_ordinary_canonical_observation",
        }:
            raise ValueError("population observation identity domain is not registered")
        if type(self.carrier_type) is not str or not self.carrier_type.strip():
            raise TypeError("population observation carrier_type is required")
        if self.owner_id is not None and (
            type(self.owner_id) is not str or not self.owner_id.strip()
        ):
            raise TypeError("population observation owner_id must be text or None")
        if self.action is not None and (
            type(self.action) is not str or not self.action.strip()
        ):
            raise TypeError("population observation action must be text or None")
        if self.is_exception is not None and type(self.is_exception) is not bool:
            raise TypeError("population observation is_exception must be bool or None")
        if type(self.target_address) is not tuple or any(
            type(pair) is not tuple
            or len(pair) != 2
            or any(type(value) is not str or not value.strip() for value in pair)
            for pair in self.target_address
        ):
            raise TypeError("population observation target_address must be tuple pairs")
        if type(self.target_ordinals) is not tuple or any(
            type(pair) is not tuple
            or len(pair) != 2
            or any(type(value) is not int or isinstance(value, bool) for value in pair)
            for pair in self.target_ordinals
        ):
            raise TypeError("population observation target_ordinals must be tuple pairs")
        for name in (
            "target_special",
            "target_root",
            "group_id",
            "anchor_digest",
            "rule_id",
            "parse_witness_hash",
            "source_statute",
            "occurrence_id",
            "effect_id",
        ):
            value = getattr(self, name)
            if value is not None and (type(value) is not str or not value.strip()):
                raise TypeError(f"population observation {name} must be text or None")
        if self.source_span is not None and (
            type(self.source_span) is not tuple
            or len(self.source_span) != 2
            or any(type(value) is not int or isinstance(value, bool) for value in self.source_span)
            or self.source_span[0] < 0
            or self.source_span[1] < self.source_span[0]
        ):
            raise ValueError("population observation source_span is not ordered")
        if self.observation_id != self.recompute_observation_id():
            raise ValueError("population observation id does not bind its descriptor")

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "owner_id": self.owner_id,
            "carrier_type": self.carrier_type,
            "action": self.action,
            "is_exception": self.is_exception,
            "target_address": [list(item) for item in self.target_address],
            "target_special": self.target_special,
            "target_ordinals": [list(item) for item in self.target_ordinals],
            "target_root": self.target_root,
            "group_id": self.group_id,
            "anchor_digest": self.anchor_digest,
            "rule_id": self.rule_id,
            "source_span": (
                list(self.source_span) if self.source_span is not None else None
            ),
            "parse_witness_hash": self.parse_witness_hash,
            "source_statute": self.source_statute,
            "occurrence_id": self.occurrence_id,
            "effect_id": self.effect_id,
        }

    def recompute_observation_id(self) -> str:
        return content_address(self.identity_domain, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_population_observation.v1",
            "observation_id": self.observation_id,
            "identity_domain": self.identity_domain,
            **self._identity_body(),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def _source_member_population_observation(
    member: FiOrdinarySourceMember,
) -> FiOrdinaryPopulationObservation:
    return FiOrdinaryPopulationObservation(
        observation_id=content_address(
            "fi_ordinary_source_observation",
            {
                "owner_id": member.member_id,
                "carrier_type": "FiOrdinarySourceMember",
                "action": member.action,
                "is_exception": member.is_exception,
                "target_address": [list(item) for item in member.target_address],
                "target_special": member.target_special,
                "target_ordinals": [list(item) for item in member.target_ordinals],
                "target_root": member.target_root,
                "group_id": member.group_id,
                "anchor_digest": member.anchor_digest,
                "rule_id": member.rule_id,
                "source_span": list(member.source_span),
                "parse_witness_hash": member.parse_witness_hash,
                "source_statute": None,
                "occurrence_id": None,
                "effect_id": None,
            },
        ),
        identity_domain="fi_ordinary_source_observation",
        owner_id=member.member_id,
        carrier_type="FiOrdinarySourceMember",
        action=member.action,
        is_exception=member.is_exception,
        target_address=member.target_address,
        target_special=member.target_special,
        target_ordinals=member.target_ordinals,
        target_root=member.target_root,
        group_id=member.group_id,
        anchor_digest=member.anchor_digest,
        rule_id=member.rule_id,
        source_span=member.source_span,
        parse_witness_hash=member.parse_witness_hash,
    )


def _canonical_member_population_observation(
    member: FiOrdinaryCanonicalMember,
) -> FiOrdinaryPopulationObservation:
    return FiOrdinaryPopulationObservation(
        observation_id=content_address(
            "fi_ordinary_canonical_observation",
            {
                "owner_id": member.member_id,
                "carrier_type": "FiOrdinaryCanonicalMember",
                "action": member.action,
                "is_exception": None,
                "target_address": [list(item) for item in member.target_address],
                "target_special": member.target_special,
                "target_ordinals": [list(item) for item in member.target_ordinals],
                "target_root": member.target_root,
                "group_id": None,
                "anchor_digest": member.anchor_digest,
                "rule_id": member.rule_id,
                "source_span": list(member.source_span),
                "parse_witness_hash": member.parse_witness_hash,
                "source_statute": None,
                "occurrence_id": member.occurrence_id,
                "effect_id": member.effect_id,
            },
        ),
        identity_domain="fi_ordinary_canonical_observation",
        owner_id=member.member_id,
        carrier_type="FiOrdinaryCanonicalMember",
        action=member.action,
        target_address=member.target_address,
        target_special=member.target_special,
        target_ordinals=member.target_ordinals,
        target_root=member.target_root,
        anchor_digest=member.anchor_digest,
        rule_id=member.rule_id,
        source_span=member.source_span,
        parse_witness_hash=member.parse_witness_hash,
        occurrence_id=member.occurrence_id,
        effect_id=member.effect_id,
    )


def _source_node_population_observation(
    node: object,
) -> FiOrdinaryPopulationObservation:
    if type(node) is RefAmend:
        witness = node.parse_witness
        action = node.action.value
        is_exception = node.is_exception
        target_address = _address_projection(node.target)
        address_facets = _address_facets(node.target)
        target_special = address_facets.special
        target_ordinals = address_facets.ordinals
        target_root = address_facets.root
        anchor_digest = _optional_address_digest(node.anchor)
        rule_id = witness.rule_id if witness is not None else None
        source_span = witness.source_span if witness is not None else None
        parse_witness_hash = _witness_hash(node)
        carrier_type = "RefAmend"
        group_id = None
    else:
        action = None
        is_exception = None
        target_address = ()
        target_special = None
        target_ordinals = ()
        target_root = None
        anchor_digest = None
        rule_id = None
        source_span = None
        parse_witness_hash = None
        carrier_type = f"{type(node).__module__}.{type(node).__qualname__}"
        group_id = None
    body: dict[str, JsonValue] = {
        "owner_id": None,
        "carrier_type": carrier_type,
        "action": action,
        "is_exception": is_exception,
        "target_address": [list(item) for item in target_address],
        "target_special": target_special,
        "target_ordinals": [list(item) for item in target_ordinals],
        "target_root": target_root,
        "group_id": group_id,
        "anchor_digest": anchor_digest,
        "rule_id": rule_id,
        "source_span": list(source_span) if source_span is not None else None,
        "parse_witness_hash": parse_witness_hash,
        "source_statute": None,
        "occurrence_id": None,
        "effect_id": None,
    }
    return FiOrdinaryPopulationObservation(
        observation_id=content_address("fi_ordinary_source_observation", body),
        identity_domain="fi_ordinary_source_observation",
        owner_id=None,
        carrier_type=carrier_type,
        action=action,
        is_exception=is_exception,
        target_address=target_address,
        target_special=target_special,
        target_ordinals=target_ordinals,
        target_root=target_root,
        group_id=group_id,
        anchor_digest=anchor_digest,
        rule_id=rule_id,
        source_span=source_span,
        parse_witness_hash=parse_witness_hash,
    )


def _canonical_operation_population_observation(
    rop: object,
) -> FiOrdinaryPopulationObservation:
    carrier_type = f"{type(rop).__module__}.{type(rop).__qualname__}"
    action: str | None = None
    target_address: tuple[tuple[str, str], ...] = ()
    target_special: str | None = None
    target_ordinals: tuple[tuple[int, int], ...] = ()
    target_root: str | None = None
    anchor_digest: str | None = None
    rule_id: str | None = None
    source_span: tuple[int, int] | None = None
    source_statute: str | None = None
    occurrence_id: str | None = None
    effect_id: str | None = None
    group_id: str | None = None
    parse_witness_hash: str | None = None
    if type(rop) is ResolvedOp and type(rop.op.lo) is LegalOperation:
        operation = rop.op.lo
        action = operation.action.value
        target_address = _address_projection(operation.target)
        address_facets = _address_facets(operation.target)
        target_special = address_facets.special
        target_ordinals = address_facets.ordinals
        target_root = address_facets.root
        anchor_digest = _optional_address_digest(operation.anchor)
        witness = operation.parse_witness
        rule_id = witness.rule_id if witness is not None else None
        source_span = witness.source_span if witness is not None else None
        if witness is not None and witness.source_span is not None:
            parse_witness_hash = canonical_json_hash(parse_witness_to_dict(witness))
        source_statute = operation.source.statute_id if operation.source is not None else None
        group_id = operation.group_id
        try:
            projection = project_operation_identity(operation)
        except (TypeError, ValueError):
            projection = None
        if projection is not None:
            occurrence_id = projection.occurrence_id
            effect_id = projection.effect_id
    body: dict[str, JsonValue] = {
        "owner_id": None,
        "carrier_type": carrier_type,
        "action": action,
        "is_exception": None,
        "target_address": [list(item) for item in target_address],
        "target_special": target_special,
        "target_ordinals": [list(item) for item in target_ordinals],
        "target_root": target_root,
        "group_id": group_id,
        "anchor_digest": anchor_digest,
        "rule_id": rule_id,
        "source_span": list(source_span) if source_span is not None else None,
        "parse_witness_hash": parse_witness_hash,
        "source_statute": source_statute,
        "occurrence_id": occurrence_id,
        "effect_id": effect_id,
    }
    return FiOrdinaryPopulationObservation(
        observation_id=content_address("fi_ordinary_canonical_observation", body),
        identity_domain="fi_ordinary_canonical_observation",
        owner_id=None,
        carrier_type=carrier_type,
        action=action,
        target_address=target_address,
        target_special=target_special,
        target_ordinals=target_ordinals,
        target_root=target_root,
        group_id=group_id,
        anchor_digest=anchor_digest,
        rule_id=rule_id,
        source_span=source_span,
        parse_witness_hash=parse_witness_hash,
        source_statute=source_statute,
        occurrence_id=occurrence_id,
        effect_id=effect_id,
    )


@dataclass(frozen=True, slots=True)
class FiOrdinaryGroupContext:
    """Ordered source context; atomicity is intentionally unproved."""

    group_id: str
    member_ids: tuple[str, ...]
    execution_status: str = "source_group_atomicity_unproved"
    context_id: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.group_id) is not str or not self.group_id.strip():
            raise ValueError("ordinary group context group_id is required")
        if type(self.member_ids) is not tuple or not self.member_ids:
            raise ValueError("ordinary group context requires member ids")
        if self.execution_status != "source_group_atomicity_unproved":
            raise ValueError("ordinary group context cannot prove atomicity")
        object.__setattr__(
            self,
            "context_id",
            leaf_hash(
                "fi_ordinary_group_context",
                {
                    "rule_id": FI_ORDINARY_GROUP_RULE_ID,
                    "group_id": self.group_id,
                    "member_ids": list(self.member_ids),
                    "execution_status": self.execution_status,
                },
            ),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_group_context.v1",
            "group_id": self.group_id,
            "member_ids": list(self.member_ids),
            "execution_status": self.execution_status,
            "context_id": self.context_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    def recompute_context_id(self) -> str:
        return leaf_hash(
            "fi_ordinary_group_context",
            {
                "rule_id": FI_ORDINARY_GROUP_RULE_ID,
                "group_id": self.group_id,
                "member_ids": list(self.member_ids),
                "execution_status": self.execution_status,
            },
        )


@dataclass(frozen=True, slots=True)
class _SourceMemberBuild:
    source_members: tuple[FiOrdinarySourceMember, ...]
    group_context: FiOrdinaryGroupContext | None
    residuals: tuple[FiOrdinaryCandidateResidual, ...]


@dataclass(frozen=True, slots=True)
class FiOrdinaryCandidateMember:
    """One singleton candidate account bound to the outer population."""

    source_member: FiOrdinarySourceMember
    canonical_member: FiOrdinaryCanonicalMember
    occurrence_id: str
    effect_id: str
    source_population_id: str
    outer_population_root: str
    candidate_set: CandidateSet
    selected_claim: CandidateClaim
    execution_subject: ExecutionSubjectDescriptor
    resolver_binding_status: str = "unbound"
    resolver_binding_rule_id: str = FI_ORDINARY_UNBOUND_RESOLVER_RULE_ID
    member_id: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.source_member) is not FiOrdinarySourceMember:
            raise TypeError("source_member must be FiOrdinarySourceMember")
        if type(self.canonical_member) is not FiOrdinaryCanonicalMember:
            raise TypeError("canonical_member must be FiOrdinaryCanonicalMember")
        if type(self.candidate_set) is not CandidateSet:
            raise TypeError("candidate_set must be CandidateSet")
        if type(self.selected_claim) is not CandidateClaim:
            raise TypeError("selected_claim must be CandidateClaim")
        if type(self.execution_subject) is not ExecutionSubjectDescriptor:
            raise TypeError("execution_subject must be ExecutionSubjectDescriptor")
        if self.execution_subject.kind is not SubjectKind.SINGLE:
            raise ValueError("ordinary candidate members must use SubjectKind.SINGLE")
        if self.source_member.is_exception:
            raise ValueError(
                "ordinary candidate members cannot represent an exception source member"
            )
        if self.resolver_binding_status != "unbound":
            raise ValueError("A3 subjects must remain explicitly resolver-unbound")
        if self.resolver_binding_rule_id != FI_ORDINARY_UNBOUND_RESOLVER_RULE_ID:
            raise ValueError("A3 subjects must use the registered unbound resolver marker")
        if self.selected_claim.candidate_set_hash != self.candidate_set.candidate_set_hash:
            raise ValueError("selected claim is bound to another candidate set")
        accepted = self.candidate_set.candidates.accepted_items
        if len(accepted) != 1 or accepted[0].candidate_id != self.selected_claim.candidate_id:
            raise ValueError("selected claim is not the unique accepted candidate")
        candidate = accepted[0]
        if candidate.candidate_id != _candidate_record_id(
            self.source_member,
            self.canonical_member,
            source_population_id=self.source_population_id,
            outer_population_root=self.outer_population_root,
        ):
            raise ValueError(
                "candidate record identity does not bind the current member and outer root"
            )
        if self.candidate_set.generator_fingerprint != _candidate_generator_fingerprint(
            self.source_member,
            self.canonical_member,
            source_population_id=self.source_population_id,
            outer_population_root=self.outer_population_root,
        ):
            raise ValueError(
                "candidate generator fingerprint does not bind the current member and outer root"
            )
        if (
            candidate.action_family != self.selected_claim.action_family
            or candidate.target_address != self.selected_claim.target_address
            or candidate.target_region != self.selected_claim.target_region
            or candidate.payload_materiality_kind
            != self.selected_claim.payload_materiality_kind
            or candidate.payload_materiality_commitment
            != self.selected_claim.payload_materiality_commitment
            or candidate.effective_time_scope
            != self.selected_claim.effective_time_scope
            or candidate.extent_commitment != self.selected_claim.extent_commitment
            or candidate.branch_id != self.selected_claim.branch_id
            or candidate.authority_regime != self.selected_claim.authority_regime
            or candidate.jurisdiction != self.selected_claim.jurisdiction
        ):
            raise ValueError("selected claim does not denote the accepted candidate")
        if not is_content_hash(self.source_population_id):
            raise ValueError("candidate member source population id is invalid")
        if not is_content_hash(self.outer_population_root):
            raise ValueError("candidate member outer population root is invalid")
        if self.selected_claim.source_witness_set_id != self.source_population_id:
            raise ValueError("candidate claim source witness does not bind the outer population")
        if (
            self.source_member.target_special is not None
            or self.source_member.target_ordinals
            or self.source_member.target_root is not None
        ):
            raise ValueError("candidate member target facets are not representable in the neutral claim")
        if self.canonical_member.source_member_id != self.source_member.member_id:
            raise ValueError("canonical member is bound to another source member")
        if (
            self.canonical_member.action != self.source_member.action
            or self.canonical_member.target_address != self.source_member.target_address
            or self.canonical_member.target_special != self.source_member.target_special
            or self.canonical_member.target_ordinals != self.source_member.target_ordinals
            or self.canonical_member.target_root != self.source_member.target_root
            or self.canonical_member.anchor_digest
            != self.source_member.anchor_digest
            or self.canonical_member.rule_id != self.source_member.rule_id
            or self.canonical_member.source_span != self.source_member.source_span
            or self.canonical_member.parse_witness_hash
            != self.source_member.parse_witness_hash
        ):
            raise ValueError("canonical member does not denote its source member")
        expected_action_family = _FI_CANONICAL_ACTION_FAMILY.get(
            self.canonical_member.action
        )
        if expected_action_family is None or candidate.action_family != expected_action_family:
            raise ValueError("candidate action family does not denote its canonical member")
        if (
            candidate.target_address != self.canonical_member.target_address
            or self.candidate_set.scope_id != self.source_member.member_id
        ):
            raise ValueError("candidate scope/target does not denote its canonical member")
        if (
            self.occurrence_id != self.canonical_member.occurrence_id
            or self.effect_id != self.canonical_member.effect_id
        ):
            raise ValueError("candidate occurrence/effect does not denote its canonical member")
        subject_members = self.execution_subject.members
        if len(subject_members) != 1:
            raise ValueError("ordinary candidate member requires one subject member")
        subject_member = subject_members[0]
        subject_closed = cast(
            dict[str, JsonValue], subject_member.closed_executable_operation
        )
        if _execution_identity_digest(subject_closed) != self.canonical_member.execution_identity_digest:
            raise ValueError(
                "execution subject identity does not bind the canonical member"
            )
        if subject_member.operation_id != self.canonical_member.operation_id:
            raise ValueError(
                "canonical producer operation_id is detached from the execution subject"
            )
        if (
            canonical_json_hash(_semantic_closed_projection(subject_closed))
            != self.canonical_member.semantic_projection_hash
        ):
            raise ValueError(
                "execution subject semantic projection does not bind the canonical member"
            )
        if subject_member.candidate_claim.candidate_claim_id != self.selected_claim.candidate_claim_id:
            raise ValueError("execution subject is bound to another candidate claim")
        if subject_member.candidate_claim.candidate_id != candidate.candidate_id:
            raise ValueError("execution subject is bound to another candidate record")
        if subject_member.resolver_binding_id != _ordinary_resolver_binding_id(
            self.selected_claim.candidate_claim_id,
            self.canonical_member.member_id,
            self.outer_population_root,
        ):
            raise ValueError("execution subject resolver binding does not bind the outer root")
        object.__setattr__(
            self,
            "member_id",
            self.recompute_member_id(),
        )

    def recompute_member_id(self) -> str:
        return content_address(
            "fi_ordinary_candidate_member",
            {
                "source_member_id": self.source_member.member_id,
                "canonical_member_id": self.canonical_member.member_id,
                "occurrence_id": self.occurrence_id,
                "effect_id": self.effect_id,
                "source_population_id": self.source_population_id,
                "outer_population_root": self.outer_population_root,
                "execution_subject_semantic_commitment": (
                    self.canonical_member.semantic_projection_hash
                ),
                "candidate_set_hash": self.candidate_set.candidate_set_hash,
                "candidate_claim_id": self.selected_claim.candidate_claim_id,
                "resolver_binding_status": self.resolver_binding_status,
                "resolver_binding_rule_id": self.resolver_binding_rule_id,
            },
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_candidate_member.v1",
            "member_id": self.member_id,
            "source_member": self.source_member.to_canonical_dict(),
            "canonical_member": self.canonical_member.to_canonical_dict(),
            "occurrence_id": self.occurrence_id,
            "effect_id": self.effect_id,
            "outer_population_root": self.outer_population_root,
            "candidate_set": self.candidate_set.to_canonical_dict(),
            "selected_claim": self.selected_claim.to_canonical_dict(),
            "execution_subject": self.execution_subject.to_canonical_dict(),
            "resolver_binding_status": self.resolver_binding_status,
            "resolver_binding_rule_id": self.resolver_binding_rule_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    def identity_projection(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_candidate_member.identity.v1",
            "member_id": self.member_id,
            "source_member_id": self.source_member.member_id,
            "canonical_member": self.canonical_member.identity_projection(),
            "occurrence_id": self.occurrence_id,
            "effect_id": self.effect_id,
            "source_population_id": self.source_population_id,
            "outer_population_root": self.outer_population_root,
            "execution_subject_semantic_commitment": (
                self.canonical_member.semantic_projection_hash
            ),
            "candidate_set_hash": self.candidate_set.candidate_set_hash,
            "candidate_claim_id": self.selected_claim.candidate_claim_id,
            "resolver_binding_status": self.resolver_binding_status,
            "resolver_binding_rule_id": self.resolver_binding_rule_id,
        }


@dataclass(frozen=True, slots=True)
class FiOrdinaryCandidateDossier:
    """Complete two-member first-link dossier; never an execution permit."""

    amendment_id: str
    source_artifact_hash: str
    source_population: FiHistoricalSourcePopulationQualification
    outer_population_root: str
    outer_lanes: FilterResult[FiOrdinaryPopulationUnit]
    outer_missing_unit_count: int
    source_members: tuple[FiOrdinarySourceMember, ...]
    canonical_members: tuple[FiOrdinaryCanonicalMember, ...]
    members: tuple[FiOrdinaryCandidateMember, ...]
    outer_coverage: CoverageCertificate
    canonical_evidence: EvidenceBundle
    group_context: FiOrdinaryGroupContext | None
    residuals: tuple[FiOrdinaryCandidateResidual, ...] = ()
    # A3b may carry a tiny registered set of nonblocking upstream diagnostics
    # that do not belong to the ordinary-member proposition (for example the
    # source-history adapter's explicit currentness/correction nonclaims). They
    # remain committed evidence and are never silently converted to authority.
    nonblocking_diagnostics: tuple[FiOrdinaryCandidateResidual, ...] = ()
    registered_policy_id: str = FI_ORDINARY_A3A_POLICY_ID
    dossier_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    proves_legal_interpretation_exhaustiveness: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.amendment_id) is not str or not self.amendment_id.strip():
            raise ValueError("ordinary candidate dossier amendment_id is required")
        if not is_content_hash(self.source_artifact_hash):
            raise ValueError("ordinary candidate dossier source artifact hash is invalid")
        if type(self.source_population) is not FiHistoricalSourcePopulationQualification:
            raise TypeError("source_population must be the exact A2 qualification")
        if not is_content_hash(self.outer_population_root):
            raise ValueError("ordinary dossier outer population root is invalid")
        if not isinstance(self.outer_lanes, FilterResult):
            raise TypeError("ordinary dossier outer_lanes must be a FilterResult")
        if any(
            type(item) is not FiOrdinaryPopulationUnit
            for item in self.outer_lanes.accepted_items
        ) or any(
            type(rejected.item) is not FiOrdinaryPopulationUnit
            for rejected in self.outer_lanes.rejected_items
        ) or any(
            type(pending.item) is not FiOrdinaryPopulationUnit
            for pending in self.outer_lanes.pending_items
        ):
            raise TypeError(
                "ordinary dossier outer_lanes must carry exact FiOrdinaryPopulationUnit payloads"
            )
        if (
            type(self.outer_missing_unit_count) is not int
            or self.outer_missing_unit_count < 0
        ):
            raise ValueError("ordinary dossier outer_missing_unit_count must be non-negative")
        if type(self.source_members) is not tuple or any(
            type(item) is not FiOrdinarySourceMember for item in self.source_members
        ):
            raise TypeError("source_members must be typed")
        if type(self.canonical_members) is not tuple or any(
            type(item) is not FiOrdinaryCanonicalMember for item in self.canonical_members
        ):
            raise TypeError("canonical_members must be typed")
        if type(self.members) is not tuple or any(
            type(item) is not FiOrdinaryCandidateMember for item in self.members
        ):
            raise TypeError("members must be typed")
        if type(self.outer_coverage) is not CoverageCertificate:
            raise TypeError("outer_coverage must be exactly CoverageCertificate")
        if type(self.canonical_evidence) is not EvidenceBundle:
            raise TypeError("canonical_evidence must be exactly EvidenceBundle")
        if self.group_context is not None and type(self.group_context) is not FiOrdinaryGroupContext:
            raise TypeError("group_context must be exactly FiOrdinaryGroupContext or None")
        if type(self.residuals) is not tuple or any(
            type(item) is not FiOrdinaryCandidateResidual for item in self.residuals
        ):
            raise TypeError("candidate dossier residuals must be typed")
        object.__setattr__(self, "residuals", tuple(sorted(self.residuals, key=lambda item: item.residual_id)))
        if type(self.nonblocking_diagnostics) is not tuple or any(
            type(item) is not FiOrdinaryCandidateResidual
            or item.blocking
            for item in self.nonblocking_diagnostics
        ):
            raise TypeError(
                "candidate dossier nonblocking diagnostics must be typed and nonblocking"
            )
        object.__setattr__(
            self,
            "nonblocking_diagnostics",
            tuple(
                sorted(
                    self.nonblocking_diagnostics,
                    key=lambda item: item.residual_id,
                )
            ),
        )
        if self.registered_policy_id not in {
            FI_ORDINARY_A3A_POLICY_ID,
            FI_ORDINARY_A3B_POLICY_ID,
        }:
            raise ValueError(
                "ordinary dossier registered_policy_id is not a registered policy"
            )
        object.__setattr__(self, "dossier_id", self.recompute_dossier_id())

    @property
    def valid(self) -> bool:
        if self.dossier_id != self.recompute_dossier_id():
            return False
        if self.amendment_id != FI_2026_87_AFFECTING_WORK_ID:
            return False
        if self.source_population.affecting_work_id != FI_2026_87_AFFECTING_WORK_ID:
            return False
        if self.source_population.affected_work_id != FI_2026_87_AFFECTED_WORK_ID:
            return False
        if self.source_population.profile_rule_id != FI_2026_87_SOURCE_RULE_ID:
            return False
        if not self.source_population.valid:
            return False
        if not _registered_source_nonblocking_residuals_only(self.source_population):
            return False
        crosswalks = tuple(
            bundle.occurrence_crosswalk
            for bundle in self.source_population.bundles
        )
        if any(crosswalk is None for crosswalk in crosswalks):
            return False
        qualified_crosswalks = tuple(
            crosswalk for crosswalk in crosswalks if crosswalk is not None
        )
        crosswalk_pairs = {
            (item.occurrence_id, item.effect_id)
            for item in qualified_crosswalks
        }
        occurrence_pairs = {
            (item.occurrence_id, item.effect_id)
            for item in self.source_population.occurrences
        }
        canonical_pairs = {
            (item.occurrence_id, item.effect_id)
            for item in self.canonical_members
        }
        if (
            len(qualified_crosswalks) != len(self.source_population.bundles)
            or len(crosswalk_pairs) != len(qualified_crosswalks)
            or crosswalk_pairs != occurrence_pairs
            or canonical_pairs != crosswalk_pairs
        ):
            return False
        affecting_witness_hashes = {
            observation.raw_witness_hash
            for bundle in self.source_population.bundles
            for observation in bundle.observations
            if observation.work_id == FI_2026_87_AFFECTING_WORK_ID
        }
        if self.source_artifact_hash not in affecting_witness_hashes:
            return False
        if self.residuals:
            return False
        if any(
            not _is_registered_nonblocking_diagnostic(item)
            for item in self.nonblocking_diagnostics
        ):
            return False
        if (
            self.registered_policy_id == FI_ORDINARY_A3A_POLICY_ID
            and self.nonblocking_diagnostics
        ):
            return False
        if self.registered_policy_id == FI_ORDINARY_A3B_POLICY_ID:
            if not _registered_source_nonclaim_owner_shape(self.source_population):
                return False
            expected_diagnostic_ids = tuple(
                sorted(
                    (
                        *_registered_source_nonclaim_diagnostic_ids(
                            self.source_population
                        ),
                        *_registered_payload_diagnostic_ids(),
                    )
                )
            )
            if tuple(
                sorted(item.residual_id for item in self.nonblocking_diagnostics)
            ) != expected_diagnostic_ids:
                return False
        if (
            not self.outer_coverage.is_partition()
            or self.outer_coverage.unit != "fi_ordinary_source_canonical_members"
            or self.outer_coverage.total != 4
            or self.outer_coverage.owned != 4
            or self.outer_coverage.residual != 0
            or self.outer_coverage.violation != 0
        ):
            return False
        if self.outer_missing_unit_count != 0:
            return False
        accepted_units = self.outer_lanes.accepted_items
        if (
            self.outer_lanes.rejected_items
            or self.outer_lanes.pending_items
            or len(accepted_units) != 4
        ):
            return False
        if any(
            type(item) is not FiOrdinaryPopulationUnit for item in accepted_units
        ) or any(
            type(rejected.item) is not FiOrdinaryPopulationUnit
            for rejected in self.outer_lanes.rejected_items
        ) or any(
            type(pending.item) is not FiOrdinaryPopulationUnit
            for pending in self.outer_lanes.pending_items
        ):
            return False
        if any(
            item.observation.owner_id is None
            or item.observation.carrier_type
            != (
                "FiOrdinarySourceMember"
                if item.unit_kind == "source_member"
                else "FiOrdinaryCanonicalMember"
            )
            for item in accepted_units
        ):
            return False
        source_observations = {
            member.member_id: _source_member_population_observation(member)
            for member in self.source_members
        }
        canonical_observations = {
            member.member_id: _canonical_member_population_observation(member)
            for member in self.canonical_members
        }
        for item in accepted_units:
            owner_id = item.observation.owner_id
            if owner_id is None:
                return False
            expected_observations = (
                source_observations
                if item.unit_kind == "source_member"
                else canonical_observations
            )
            if item.observation != expected_observations.get(owner_id):
                return False
        if {
            item.observation.owner_id
            for item in accepted_units
            if item.unit_kind == "source_member"
        } != {item.member_id for item in self.source_members}:
            return False
        if {
            item.observation.owner_id
            for item in accepted_units
            if item.unit_kind == "canonical_member"
        } != {item.member_id for item in self.canonical_members}:
            return False
        if self.outer_population_root != self.recompute_outer_population_root():
            return False
        if len(self.source_members) != 2 or len(self.canonical_members) != 2 or len(self.members) != 2:
            return False
        expected_group_id = _source_group_id(
            amendment_id=self.amendment_id,
            source_artifact_hash=self.source_artifact_hash,
            descriptors=tuple(
                _source_group_identity_descriptor_from_member(item)
                for item in self.source_members
            ),
        )
        if any(item.group_id != expected_group_id for item in self.source_members):
            return False
        if self.group_context is None:
            return False
        if type(self.group_context) is not FiOrdinaryGroupContext:
            return False
        if self.group_context.context_id != self.group_context.recompute_context_id():
            return False
        if any(
            item.member_id != item.recompute_member_id()
            for item in self.source_members
        ):
            return False
        if any(
            item.member_id != item.recompute_member_id()
            for item in self.canonical_members
        ):
            return False
        if any(
            item.group_id != self.group_context.group_id
            or item.group_order != order
            for order, item in enumerate(self.source_members)
        ):
            return False
        if self.group_context.member_ids != tuple(item.member_id for item in self.source_members):
            return False
        if {
            item.member_id for item in self.source_members
        } != {item.source_member_id for item in self.canonical_members}:
            return False
        if {
            item.source_member.member_id for item in self.members
        } != {item.member_id for item in self.source_members}:
            return False
        if tuple(item.source_member.member_id for item in self.members) != tuple(
            item.member_id for item in self.source_members
        ):
            return False
        source_by_id = {item.member_id: item for item in self.source_members}
        canonical_by_source_id = {
            item.source_member_id: item for item in self.canonical_members
        }
        if len(source_by_id) != len(self.source_members) or len(
            canonical_by_source_id
        ) != len(self.canonical_members):
            return False
        if any(
            item.source_member is not source_by_id.get(item.source_member.member_id)
            or item.canonical_member
            is not canonical_by_source_id.get(item.source_member.member_id)
            for item in self.members
        ):
            return False
        return all(
            item.candidate_set.is_mintable
            and item.execution_subject.kind is SubjectKind.SINGLE
            and item.source_population_id == self.source_population.population_id
            and item.selected_claim.source_witness_set_id
            == self.source_population.population_id
            and item.execution_subject.recompute_root()
            == item.execution_subject.execution_subject_root
            and item.outer_population_root == self.outer_population_root
            and item.member_id == item.recompute_member_id()
            and item.candidate_set.generator_fingerprint
            == _candidate_generator_fingerprint(
                item.source_member,
                item.canonical_member,
                source_population_id=self.source_population.population_id,
                outer_population_root=self.outer_population_root,
            )
            and item.candidate_set.candidates.accepted_items[0].candidate_id
            == _candidate_record_id(
                item.source_member,
                item.canonical_member,
                source_population_id=self.source_population.population_id,
                outer_population_root=self.outer_population_root,
            )
            and item.occurrence_id == item.canonical_member.occurrence_id
            and item.effect_id == item.canonical_member.effect_id
            and item.canonical_member.operation_id
            == item.execution_subject.members[0].operation_id
            and item.canonical_member.rule_id == item.source_member.rule_id
            and item.canonical_member.source_span == item.source_member.source_span
            and item.canonical_member.parse_witness_hash
            == item.source_member.parse_witness_hash
            and _execution_identity_digest(
                cast(
                    dict[str, JsonValue],
                    item.execution_subject.members[0].closed_executable_operation,
                )
            )
            == item.canonical_member.execution_identity_digest
            and canonical_json_hash(
                _semantic_closed_projection(
                    cast(
                        dict[str, JsonValue],
                        item.execution_subject.members[0].closed_executable_operation,
                    )
                )
            )
            == item.canonical_member.semantic_projection_hash
            and item.execution_subject.members[0].candidate_claim.candidate_claim_id
            == item.selected_claim.candidate_claim_id
            and item.execution_subject.members[0].resolver_binding_id
            == _ordinary_resolver_binding_id(
                item.selected_claim.candidate_claim_id,
                item.canonical_member.member_id,
                self.outer_population_root,
            )
        for item in self.members
        )

    def recompute_dossier_id(self) -> str:
        return content_address("fi_ordinary_candidate_dossier", self._identity_body())

    def recompute_outer_population_root(self) -> str:
        return _outer_population_root(
            source_population_id=self.source_population.population_id,
            source_artifact_hash=self.source_artifact_hash,
            source_members=self.source_members,
            canonical_members=self.canonical_members,
            outer_coverage=self.outer_coverage,
            outer_lanes=self.outer_lanes,
            outer_missing_unit_count=self.outer_missing_unit_count,
            residuals=self.residuals,
            nonblocking_diagnostics=self.nonblocking_diagnostics,
            canonical_evidence=self.canonical_evidence,
            registered_policy_id=self.registered_policy_id,
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.ordinary_candidate_dossier.v1",
            "rule_id": FI_ORDINARY_CANDIDATE_RULE_ID,
            "registered_policy_id": self.registered_policy_id,
            "amendment_id": self.amendment_id,
            "source_artifact_hash": self.source_artifact_hash,
            "source_population_id": self.source_population.population_id,
            "outer_population_root": self.outer_population_root,
            "outer_missing_unit_count": self.outer_missing_unit_count,
            "source_members": [item.to_canonical_dict() for item in self.source_members],
            "canonical_members": [
                item.identity_projection()
                for item in sorted(self.canonical_members, key=lambda item: item.member_id)
            ],
            "members": [item.identity_projection() for item in self.members],
            "canonical_evidence": _evidence_bundle_projection(self.canonical_evidence),
            "outer_coverage": {
                "unit": self.outer_coverage.unit,
                "total": self.outer_coverage.total,
                "owned": self.outer_coverage.owned,
                "benign": self.outer_coverage.benign,
                "residual": self.outer_coverage.residual,
                "violation": self.outer_coverage.violation,
                "totality_claimed": self.outer_coverage.totality_claimed,
            },
            "outer_lanes": {
                "accepted_items": [
                    item.to_canonical_dict()
                    for item in sorted(
                        self.outer_lanes.accepted_items,
                        key=lambda item: item.unit_id,
                    )
                ],
                "rejected_items": [
                    {
                        "item": rejected.item.to_canonical_dict(),
                        "reason": rejected.reason,
                        "reason_code": rejected.reason_code,
                        "blocking": rejected.blocking,
                    }
                    for rejected in sorted(
                        self.outer_lanes.rejected_items,
                        key=lambda item: (
                            item.item.unit_id,
                            item.reason_code,
                            item.reason,
                        ),
                    )
                ],
                "pending_items": [
                    {
                        "item": pending.item.to_canonical_dict(),
                        "reason": pending.reason,
                        "reason_code": pending.reason_code,
                        "condition": pending.condition,
                    }
                    for pending in sorted(
                        self.outer_lanes.pending_items,
                        key=lambda item: (
                            item.item.unit_id,
                            item.reason_code,
                            item.reason,
                        ),
                    )
                ],
            },
            "group_context": (
                self.group_context.to_canonical_dict() if self.group_context is not None else None
            ),
            "residuals": [item.to_canonical_dict() for item in self.residuals],
            "nonblocking_diagnostics": [
                item.to_canonical_dict()
                for item in self.nonblocking_diagnostics
            ],
            "authorizes_mutation": False,
            "replay_authorized": False,
            "proves_legal_interpretation_exhaustiveness": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "canonical_member_compatibility": [
                {
                    "member_id": item.member_id,
                    "operation_id": item.operation_id,
                    "compatibility_role": "producer_display_identity",
                }
                for item in self.canonical_members
            ],
            "dossier_id": self.dossier_id,
        }


FiOrdinaryCandidateDossierResult: TypeAlias = (
    FiOrdinaryCandidateDossier | FiOrdinaryCandidateDossierRejection
)


def _is_registered_nonblocking_diagnostic(
    residual: FiOrdinaryCandidateResidual,
) -> bool:
    return (
        type(residual) is FiOrdinaryCandidateResidual
        and not residual.blocking
        and residual.code
        in {
            "FI_ORDINARY_A3B_SOURCE_NONCLAIM",
            "FI_ORDINARY_A3B_STAGE_FINDING",
        }
        and bool(residual.subject_id)
    )


def _registered_source_nonclaim_owner_shape(
    source_population: FiHistoricalSourcePopulationQualification,
) -> bool:
    """Require the fixed A2 owner set, not merely an allowlisted subset."""

    owners = (
        source_population.residuals,
        *(bundle.residuals for bundle in source_population.bundles),
    )
    expected_owner = tuple(
        sorted(

                (code.value, FI_2026_87_SOURCE_RULE_ID, False)
                for code in FI_ORDINARY_A3B_ALLOWED_SOURCE_RESIDUAL_CODES

        )
    )
    return all(
        tuple(
            sorted(
                (residual.code.value, residual.subject, residual.blocking)
                for residual in residuals
            )
        )
        == expected_owner
        for residuals in owners
    )


def _registered_source_nonclaim_diagnostic_ids(
    source_population: FiHistoricalSourcePopulationQualification,
) -> tuple[str, ...]:
    owners = (
        ("population", source_population.residuals),
        *(
            ("bundle", bundle.residuals)
            for bundle in source_population.bundles
        ),
    )
    return tuple(
        sorted(
            _residual(
                "FI_ORDINARY_A3B_SOURCE_NONCLAIM",
                upstream.subject,
                f"A2 source {owner} nonclaim is retained without entering "
                "the ordinary-member proposition under "
                f"{FI_ORDINARY_A3B_REGISTERED_NONBLOCKING_RULE_ID}: "
                f"{upstream.residual_id} ({upstream.code.value}): {upstream.detail}",
                blocking=False,
            ).residual_id
            for owner, residuals in owners
            for upstream in residuals
        )
    )


def _registered_payload_finding_key(
    finding: Finding,
) -> _RegisteredPayloadFindingKey | None:
    if (
        type(finding) is not Finding
        or finding.kind != FI_ORDINARY_A3B_ALLOWED_STAGE_FINDING_KIND
        or finding.blocking
        or finding.source_statute != FI_2026_87_AFFECTING_WORK_ID
        or not isinstance(finding.detail, Mapping)
    ):
        return None
    detail = finding.detail
    nested = phase_detail_mapping_or_none(
        detail.get("detail"),
        field_name="detail",
    )
    reasons = nested.get("reasons") if nested is not None else None
    if not isinstance(reasons, (tuple, list)) or any(
        type(reason) is not str for reason in reasons
    ):
        return None
    if (
        set(detail) != {
            "kind",
            "stage",
            "detail",
            "source_statute",
            "target_unit_kind",
            "target_norm",
            "target_chapter",
        }
        or nested is None
        or set(nested)
        != {"payload_completeness_kind", "reasons", "tail_policy"}
        or detail.get("kind") != FI_ORDINARY_A3B_ALLOWED_STAGE_FINDING_KIND
        or finding.stage != "_elaborate_group"
        or finding.role != "observation"
        or detail.get("stage") != "group_payload_normalization"
        or detail.get("target_unit_kind") != "section"
        or type(detail.get("target_norm")) is not str
        or nested.get("payload_completeness_kind") != "complete"
        or type(nested.get("tail_policy")) is not str
        or type(detail.get("target_chapter")) is not str
    ):
        return None
    return _RegisteredPayloadFindingKey(
        target_norm=cast(str, detail["target_norm"]),
        reasons=tuple(cast(str, reason) for reason in reasons),
        tail_policy=cast(str, nested["tail_policy"]),
        target_chapter=cast(str, detail["target_chapter"]),
    )


def _registered_payload_diagnostic_ids() -> tuple[str, ...]:
    result: list[str] = []
    for key in FI_ORDINARY_A3B_EXPECTED_PAYLOAD_FINDING_KEYS:
        finding_detail = {
            "kind": FI_ORDINARY_A3B_ALLOWED_STAGE_FINDING_KIND,
            "stage": "group_payload_normalization",
            "detail": {
                "payload_completeness_kind": "complete",
                "reasons": key.reasons,
                "tail_policy": key.tail_policy,
            },
            "source_statute": FI_2026_87_AFFECTING_WORK_ID,
            "target_unit_kind": "section",
            "target_norm": key.target_norm,
            "target_chapter": key.target_chapter,
        }
        result.append(
            _residual(
                "FI_ORDINARY_A3B_STAGE_FINDING",
                FI_2026_87_AFFECTING_WORK_ID,
                _bounded_json_detail(
                    "upstream canonical stage finding",
                    {
                        "kind": FI_ORDINARY_A3B_ALLOWED_STAGE_FINDING_KIND,
                        "role": "observation",
                        "stage": "_elaborate_group",
                        "source_statute": FI_2026_87_AFFECTING_WORK_ID,
                        "blocking": False,
                        "detail": finding_detail,
                    },
                ),
                blocking=False,
            ).residual_id
        )
    return tuple(sorted(result))


def _registered_source_nonblocking_residuals_only(
    source_population: FiHistoricalSourcePopulationQualification,
) -> bool:
    source_residuals = source_population.residuals
    bundle_residuals = tuple(
        residual
        for bundle in source_population.bundles
        for residual in bundle.residuals
    )
    return all(
        not residual.blocking
        and residual.code in FI_ORDINARY_A3B_ALLOWED_SOURCE_RESIDUAL_CODES
        for residual in (*source_residuals, *bundle_residuals)
    )


def _residual(
    code: str,
    subject_id: str,
    detail: str,
    *,
    blocking: bool = True,
) -> FiOrdinaryCandidateResidual:
    return FiOrdinaryCandidateResidual(
        code=code,
        subject_id=subject_id,
        detail=detail,
        blocking=blocking,
    )


def _population_unit_id(unit_kind: str, subject_id: str) -> str:
    return content_address(
        "fi_ordinary_population_unit",
        {"unit_kind": unit_kind, "subject_id": subject_id},
    )


def _candidate_record_id(
    source_member: FiOrdinarySourceMember,
    canonical_member: FiOrdinaryCanonicalMember,
    *,
    source_population_id: str,
    outer_population_root: str,
) -> str:
    return content_address(
        "fi_ordinary_candidate_record",
        {
            "rule_id": FI_ORDINARY_CANDIDATE_GENERATOR_RULE_ID,
            "source_population_id": source_population_id,
            "outer_population_root": outer_population_root,
            "source_member_id": source_member.member_id,
            "canonical_member_id": canonical_member.member_id,
            "occurrence_id": canonical_member.occurrence_id,
            "effect_id": canonical_member.effect_id,
            "intrinsic_operation_id": canonical_member.intrinsic_operation_id,
            "semantic_projection_hash": canonical_member.semantic_projection_hash,
        },
    )


def _candidate_generator_fingerprint(
    source_member: FiOrdinarySourceMember,
    canonical_member: FiOrdinaryCanonicalMember,
    *,
    source_population_id: str,
    outer_population_root: str,
) -> str:
    return content_address(
        "fi_ordinary_candidate_generator",
        {
            "rule_id": FI_ORDINARY_CANDIDATE_GENERATOR_RULE_ID,
            "source_population_id": source_population_id,
            "outer_population_root": outer_population_root,
            "source_member_id": source_member.member_id,
            "canonical_member_id": canonical_member.member_id,
        },
    )


def _ordinary_resolver_binding_id(
    candidate_claim_id: str,
    canonical_member_id: str,
    outer_population_root: str,
) -> str:
    return content_address(
        FI_ORDINARY_UNBOUND_RESOLVER_RULE_ID,
        {
            "candidate_claim_id": candidate_claim_id,
            "canonical_member_id": canonical_member_id,
            "outer_population_root": outer_population_root,
            "resolver_binding_status": "unbound",
        },
    )


def _outer_population_root(
    *,
    source_population_id: str,
    source_artifact_hash: str,
    source_members: tuple[FiOrdinarySourceMember, ...],
    canonical_members: tuple[FiOrdinaryCanonicalMember, ...],
    outer_coverage: CoverageCertificate,
    outer_lanes: FilterResult[FiOrdinaryPopulationUnit],
    outer_missing_unit_count: int,
    residuals: tuple[FiOrdinaryCandidateResidual, ...],
    canonical_evidence: EvidenceBundle,
    nonblocking_diagnostics: tuple[FiOrdinaryCandidateResidual, ...] = (),
    registered_policy_id: str = FI_ORDINARY_A3A_POLICY_ID,
) -> str:
    return content_address(
        "fi_ordinary_outer_population",
        {
            "rule_id": FI_ORDINARY_CANDIDATE_RULE_ID,
            "registered_policy_id": registered_policy_id,
            "source_population_id": source_population_id,
            "source_artifact_hash": source_artifact_hash,
            "source_members": [item.to_canonical_dict() for item in source_members],
            "canonical_members": [
                item.identity_projection()
                for item in sorted(canonical_members, key=lambda item: item.member_id)
            ],
            "outer_coverage": {
                "unit": outer_coverage.unit,
                "total": outer_coverage.total,
                "owned": outer_coverage.owned,
                "benign": outer_coverage.benign,
                "residual": outer_coverage.residual,
                "violation": outer_coverage.violation,
                "totality_claimed": outer_coverage.totality_claimed,
            },
            "outer_missing_unit_count": outer_missing_unit_count,
            "residuals": [
                item.to_canonical_dict()
                for item in sorted(residuals, key=lambda item: item.residual_id)
            ],
            "nonblocking_diagnostics": [
                item.to_canonical_dict()
                for item in sorted(
                    nonblocking_diagnostics,
                    key=lambda item: item.residual_id,
                )
            ],
            "canonical_evidence": _evidence_bundle_projection(canonical_evidence),
            "accepted_units": [
                item.to_canonical_dict()
                for item in sorted(
                    outer_lanes.accepted_items, key=lambda item: item.unit_id
                )
            ],
            "rejected_units": [
                {
                    "item": rejected.item.to_canonical_dict(),
                    "reason": rejected.reason,
                    "reason_code": rejected.reason_code,
                    "blocking": rejected.blocking,
                }
                for rejected in sorted(
                    outer_lanes.rejected_items,
                    key=lambda item: (item.item.unit_id, item.reason_code, item.reason),
                )
            ],
            "pending_units": [
                {
                    "item": pending.item.to_canonical_dict(),
                    "reason": pending.reason,
                    "reason_code": pending.reason_code,
                    "condition": pending.condition,
                }
                for pending in sorted(
                    outer_lanes.pending_items,
                    key=lambda item: (item.item.unit_id, item.reason_code, item.reason),
                )
            ],
        },
    )


def _source_group_descriptor(node: RefAmend) -> dict[str, JsonValue]:
    witness = node.parse_witness
    return {
        "action": node.action.value,
        "is_exception": node.is_exception,
        "target": _address_full_projection(node.target),
        "rule_id": witness.rule_id if witness is not None else None,
        "span": list(witness.source_span) if witness is not None and witness.source_span is not None else None,
        "parse_witness_hash": _witness_hash(node),
        "anchor": _address_full_projection(node.anchor) if node.anchor is not None else None,
    }


def _source_group_identity_descriptor(node: RefAmend) -> dict[str, JsonValue]:
    witness = node.parse_witness
    return {
        "action": node.action.value,
        "is_exception": node.is_exception,
        "target": _address_full_projection(node.target),
        "rule_id": witness.rule_id if witness is not None else None,
        "source_span": (
            list(witness.source_span)
            if witness is not None and witness.source_span is not None
            else None
        ),
        "parse_witness_hash": _witness_hash(node),
        "anchor_digest": _optional_address_digest(node.anchor),
    }


def _source_group_identity_descriptor_from_member(
    member: FiOrdinarySourceMember,
) -> dict[str, JsonValue]:
    return {
        "action": member.action,
        "is_exception": member.is_exception,
        "target": {
            "path": [list(item) for item in member.target_address],
            "special": member.target_special,
            "ordinals": [list(item) for item in member.target_ordinals],
            "root": member.target_root,
        },
        "rule_id": member.rule_id,
        "source_span": list(member.source_span),
        "parse_witness_hash": member.parse_witness_hash,
        "anchor_digest": member.anchor_digest,
    }


def _source_group_id(
    *,
    amendment_id: str,
    source_artifact_hash: str,
    descriptors: tuple[dict[str, JsonValue], ...],
) -> str:
    return content_address(
        "fi_ordinary_source_group",
        {
            "rule_id": FI_ORDINARY_GROUP_RULE_ID,
            "amendment_id": amendment_id,
            "source_artifact_hash": source_artifact_hash,
            "members": sorted(descriptors, key=canonical_json_hash),
        },
    )


def _residual_source_observation_units(
    parse_result: ClauseParseResult,
) -> tuple[FiOrdinaryPopulationUnit, ...]:
    """Retain typed source nodes when the one-group owner cannot qualify them."""

    ast = parse_result.clause_ast
    if (
        len(ast.verb_groups) == 1
        and type(ast.verb_groups[0]) is VerbGroup
        and all(type(node) is RefAmend for node in ast.verb_groups[0].nodes)
    ):
        # Valid, witnessed RefAmends are owned by ``_source_members``.  A
        # witnessless RefAmend is still an observed source unit and must stay
        # visible in the rejected lane rather than vanishing behind the
        # member-construction residual.
        observed = tuple(
            node
            for node in ast.verb_groups[0].nodes
            if not (
                type(node) is RefAmend
                and _witness_span(node) is not None
                and _witness_hash(node) is not None
            )
        )
        if not observed:
            return ()
        groups = ((ast.verb_groups[0], observed),)
    else:
        groups = tuple((group, group.nodes) for group in ast.verb_groups)
    units: list[FiOrdinaryPopulationUnit] = []
    for group, nodes in groups:
        if type(group) is not VerbGroup:
            continue
        for node in nodes:
            observation = _source_node_population_observation(node)
            units.append(
                FiOrdinaryPopulationUnit(
                    unit_id=_population_unit_id(
                        "source_member", observation.observation_id
                    ),
                    unit_kind="source_member",
                    subject_id=observation.observation_id,
                    observation=observation,
                )
            )
    return tuple(units)


def _source_members(
    parse_result: ClauseParseResult,
    *,
    source_artifact_hash: str,
    amendment_id: str,
    allow_registered_shared_span: bool = False,
) -> _SourceMemberBuild:
    residuals: list[FiOrdinaryCandidateResidual] = []
    if type(parse_result) is not ClauseParseResult:
        raise TypeError("parse_result must be exactly ClauseParseResult")
    ast = parse_result.clause_ast
    if type(ast) is not ClauseAST:
        raise TypeError("parse_result.clause_ast must be exactly ClauseAST")
    if parse_result.parse_error is not None:
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_PARSE_ERROR",
                amendment_id,
                _bounded_json_detail(
                    "typed parser error",
                    {"parse_error": parse_result.parse_error},
                ),
            )
        )
    for index, upstream in enumerate(parse_result.residuals):
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_PARSE_RESIDUAL",
                amendment_id,
                _bounded_json_detail(
                    f"typed parser residual[{index}]",
                    upstream,
                ),
            )
        )
    for index, upstream in enumerate(parse_result.parse_totality_residuals):
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_PARSE_TOTALITY_RESIDUAL",
                amendment_id,
                _bounded_json_detail(
                    f"typed parse-totality residual[{index}]",
                    upstream.to_detail(),
                ),
            )
        )
    if parse_result.used_legacy_fallback:
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_PARSER_LANE_UNQUALIFIED",
                amendment_id,
                f"ordinary candidates require the grammar-owned parser lane; received {parse_result.parser_lane}",
            )
        )
    if parse_result.findings:
        for finding in parse_result.findings:
            residuals.append(
                _residual(
                    "FI_ORDINARY_SOURCE_PARSE_FINDING",
                    finding.source_statute or amendment_id,
                    _bounded_json_detail(
                        "typed parser finding",
                        {
                            "kind": finding.kind,
                            "role": finding.role,
                            "stage": finding.stage,
                            "source_statute": finding.source_statute,
                            "blocking": finding.blocking,
                            "detail": finding.detail,
                        },
                    ),
                )
            )
    if len(ast.verb_groups) != 1:
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_GROUP_CARDINALITY",
                amendment_id,
                "the fixed witness requires one complete two-member source group",
            )
        )
        return _SourceMemberBuild((), None, tuple(residuals))
    group = ast.verb_groups[0]
    if type(group) is not VerbGroup:
        raise TypeError("ClauseAST verb group must be exactly VerbGroup")
    if any(type(node) is not RefAmend for node in group.nodes):
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_MEMBER_CARDINALITY",
                amendment_id,
                "the fixed witness requires typed RefAmend members for every source unit",
            )
        )
        return _SourceMemberBuild((), None, tuple(residuals))
    if any(cast(RefAmend, node).action != group.verb for node in group.nodes):
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_ACTION_MISMATCH",
                amendment_id,
                "source member action differs from the governing typed verb group",
            )
        )
    if any(cast(RefAmend, node).is_exception for node in group.nodes):
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_EXCEPTION_MEMBER",
                amendment_id,
                "an exception member excludes a target from a broader source range and cannot mint an ordinary singleton candidate",
            )
        )
    if len(group.nodes) != 2:
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_MEMBER_CARDINALITY",
                amendment_id,
                "the fixed witness requires exactly two typed RefAmend members; all observed members are retained as residual evidence",
            )
        )
    group_id = _source_group_id(
        amendment_id=amendment_id,
        source_artifact_hash=source_artifact_hash,
        descriptors=tuple(
            _source_group_identity_descriptor(cast(RefAmend, node))
            for node in group.nodes
        ),
    )
    members: list[FiOrdinarySourceMember] = []
    for order, node in enumerate(group.nodes):
        member = cast(RefAmend, node)
        witness = member.parse_witness
        if witness is None or witness.source_span is None:
            residuals.append(
                _residual(
                    "FI_ORDINARY_SOURCE_MEMBER_WITNESS_MISSING",
                    group_id,
                    "each source member requires its typed parser witness span",
                )
            )
            continue
        witness_hash = _witness_hash(member)
        if witness_hash is None:
            residuals.append(
                _residual(
                    "FI_ORDINARY_SOURCE_MEMBER_WITNESS_MISSING",
                    group_id,
                    "each source member requires a typed parser witness hash",
                )
            )
            continue
        member_id = content_address(
            "fi_ordinary_source_member",
            {
                "group_id": group_id,
                "action": member.action.value,
                "is_exception": member.is_exception,
                "target": _address_full_projection(member.target),
                "anchor_digest": _optional_address_digest(member.anchor),
                "rule_id": witness.rule_id,
                "source_span": list(witness.source_span),
                "parse_witness_hash": witness_hash,
            },
        )
        members.append(
            FiOrdinarySourceMember(
                member_id=member_id,
                group_id=group_id,
                group_order=order,
                action=member.action.value,
                is_exception=member.is_exception,
                target_address=_address_projection(member.target),
                target_special=_address_facets(member.target).special,
                target_ordinals=_address_facets(member.target).ordinals,
                target_root=_address_facets(member.target).root,
                anchor_digest=_optional_address_digest(member.anchor),
                rule_id=witness.rule_id,
                source_span=witness.source_span,
                parse_witness_hash=witness_hash,
            )
        )
    if residuals:
        return _SourceMemberBuild(tuple(members), None, tuple(residuals))
    spans = [item.source_span for item in members]
    shared_span_shape = (
        allow_registered_shared_span
        and tuple(
            _ExpectedOrdinarySourceMember(
                action=item.action,
                target_address=item.target_address,
                target_special=item.target_special,
                target_ordinals=item.target_ordinals,
                target_root=item.target_root,
                is_exception=item.is_exception,
            )
            for item in members
        )
        == _FI_2026_87_EXPECTED_SOURCE_MEMBERS
        and len(set(spans)) == 1
    )
    if (
        spans != sorted(spans)
        or (
            any(
                earlier[1] > later[0]
                for earlier, later in zip(spans, spans[1:], strict=False)
            )
            and not shared_span_shape
        )
    ):
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_MEMBER_ORDER_MISMATCH",
                group_id,
                "parser member order disagrees with the owned source spans",
            )
        )
        return _SourceMemberBuild(tuple(members), None, tuple(residuals))
    source_keys = {
        _SourceWitnessKey(
            action=item.action,
            target_address=item.target_address,
            rule_id=item.rule_id,
            source_span=item.source_span,
            parse_witness_hash=item.parse_witness_hash,
        )
        for item in members
    }
    if len(source_keys) != len(members):
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_MEMBER_DUPLICATE",
                group_id,
                "two parser members carry the same typed semantic witness key",
            )
        )
        return _SourceMemberBuild(tuple(members), None, tuple(residuals))
    actual_shape = tuple(
        _ExpectedOrdinarySourceMember(
            action=item.action,
            target_address=item.target_address,
            target_special=item.target_special,
            target_ordinals=item.target_ordinals,
            target_root=item.target_root,
            is_exception=item.is_exception,
        )
        for item in members
    )
    if actual_shape != _FI_2026_87_EXPECTED_SOURCE_MEMBERS:
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_WITNESS_SEMANTICS_MISMATCH",
                group_id,
                "the fixed 2026/87 witness must contain the exact ordered "
                "REPLACE section 3 and section 4 member set",
            )
        )
    return _SourceMemberBuild(
        source_members=tuple(members),
        group_context=FiOrdinaryGroupContext(
            group_id=group_id,
            member_ids=tuple(item.member_id for item in members),
        ),
        residuals=tuple(residuals),
    )


def _branch_id(source: OperationSource) -> str | None:
    if source.branch_id.strip():
        return source.branch_id
    if (
        source.authority_layer == "enacted"
        and source.legal_status == "commenced"
        and not source.scenario_id
    ):
        return "actual"
    return None


def _candidate_for_member(
    source_member: FiOrdinarySourceMember,
    canonical_member: FiOrdinaryCanonicalMember,
    rop: ResolvedOp,
    *,
    source_population: FiHistoricalSourcePopulationQualification,
    outer_population_root: str,
) -> FiOrdinaryCandidateMember | FiOrdinaryCandidateResidual:
    if (
        source_member.target_special is not None
        or source_member.target_ordinals
        or source_member.target_root is not None
    ):
        return _residual(
            "FI_ORDINARY_CANDIDATE_ADDRESS_FACET_UNREPRESENTABLE",
            source_member.member_id,
            "the neutral CandidateClaim target carrier cannot represent this LegalAddress facet",
        )
    source = rop.resolved_op_source
    if source is None or not source.effective:
        return _residual(
            "FI_ORDINARY_CANDIDATE_TEMPORAL_UNRESOLVED",
            source_member.member_id,
            "candidate effective time is absent from the typed operation source",
        )
    branch_id = _branch_id(source)
    if branch_id is None:
        return _residual(
            "FI_ORDINARY_CANDIDATE_BRANCH_UNRESOLVED",
            source_member.member_id,
            "candidate branch identity has no named enacted/default crosswalk",
        )
    try:
        closed = extract_closed_executable_operation(rop)
    except (TypeError, ValueError) as exc:
        return _residual(
            "FI_ORDINARY_CANDIDATE_EXECUTION_PROJECTION_UNREPRESENTABLE",
            source_member.member_id,
            f"closed FI execution projection rejected the member: {str(exc)[:300]}",
        )
    bundle = closed.get("elaboration_bundle")
    applicability = closed.get("applicability")
    if type(bundle) is not dict or applicability is None:
        return _residual(
            "FI_ORDINARY_CANDIDATE_EXECUTION_PROJECTION_MALFORMED",
            source_member.member_id,
            "closed execution projection omitted its elaboration/applicability lanes",
        )
    bundle_map = cast(dict[str, JsonValue], bundle)
    try:
        reconciled_action_family = reconcile_action_family(
            rop,
            presented_projection=closed,
        )
    except (ActionReconciliationError, UnrepresentableSubjectError) as exc:
        return _residual(
            "FI_ORDINARY_CANDIDATE_ACTION_UNRECONCILED",
            source_member.member_id,
            f"typed FI action/intent/claim family reconciliation rejected the member: {exc}",
        )
    payload_kind_value = bundle_map.get("payload_materiality_kind")
    if type(payload_kind_value) is not str:
        return _residual(
            "FI_ORDINARY_CANDIDATE_PAYLOAD_KIND_MISSING",
            source_member.member_id,
            "closed execution projection has no typed payload materiality kind",
        )
    try:
        payload_kind = PayloadMaterialityKind(payload_kind_value)
    except ValueError:
        return _residual(
            "FI_ORDINARY_CANDIDATE_PAYLOAD_KIND_UNKNOWN",
            source_member.member_id,
            f"closed execution projection has unknown payload kind {payload_kind_value!r}",
        )
    scope = EffectiveTimeScope(valid_from=source.effective, valid_to=source.expires)
    target_address = source_member.target_address
    target_region = tuple(f"{kind}:{label}" for kind, label in target_address)
    candidate_id = _candidate_record_id(
        source_member,
        canonical_member,
        source_population_id=source_population.population_id,
        outer_population_root=outer_population_root,
    )
    candidate = CandidateRecord(
        candidate_id=candidate_id,
        action_family=reconciled_action_family.value,
        target_address=target_address,
        target_region=target_region,
        payload_materiality_kind=payload_kind,
        payload_materiality_commitment=elaborated_payload_commitment(bundle_map),
        effective_time_scope=scope,
        extent_commitment=applicability_extent_commitment(applicability),
        branch_id=branch_id,
        authority_regime=source.authority_layer,
        jurisdiction="fi",
    )
    coverage = CandidateSetCoverage(
        scope_id=source_member.member_id,
        candidate_set_kind="compiler_emitted_interpretations",
        phase="elaborate",
        rule_id=FI_ORDINARY_CANDIDATE_GENERATOR_RULE_ID,
        reason="one exact compiler-emitted interpretation for one source member; legal exhaustiveness is not claimed",
        completeness_status=CANDIDATE_SET_COMPLETE,
        candidate_count=1,
        candidate_ids=(candidate.candidate_id,),
        missing_candidate_count=0,
        selected_candidate_ids=(candidate.candidate_id,),
        blocker_counts={},
        blocker_families=(),
        next_promotion_allowed=True,
        next_promotion_requires=(),
    )
    candidate_set = CandidateSet(
        construction_family="fi_ordinary_whole_section_replace_interpretation",
        scope_id=source_member.member_id,
        candidates=FilterResult(accepted_items=(candidate,)),
        coverage=coverage,
        generator_fingerprint=_candidate_generator_fingerprint(
            source_member,
            canonical_member,
            source_population_id=source_population.population_id,
            outer_population_root=outer_population_root,
        ),
        residuals=(),
    )
    claim = CandidateClaim(
        source_witness_set_id=source_population.population_id,
        candidate_set_hash=candidate_set.candidate_set_hash,
        candidate_id=candidate.candidate_id,
        action_family=candidate.action_family,
        target_address=candidate.target_address,
        target_region=candidate.target_region,
        payload_materiality_kind=candidate.payload_materiality_kind,
        payload_materiality_commitment=candidate.payload_materiality_commitment,
        effective_time_scope=candidate.effective_time_scope,
        extent_commitment=candidate.extent_commitment,
        branch_id=candidate.branch_id,
        authority_regime=candidate.authority_regime,
        jurisdiction=candidate.jurisdiction,
        parser_lineage_id=f"{source_member.rule_id}:grammar_owned",
        elaborator_lineage_id="fi.compile_group.elaborate_group",
        lowerer_lineage_id="fi.compile_group.lower_group",
        residual_ids=(),
        forbidden_shortcuts=FI_ORDINARY_CANDIDATE_FORBIDDEN_SHORTCUTS,
    )
    resolver_binding_id = _ordinary_resolver_binding_id(
        claim.candidate_claim_id,
        canonical_member.member_id,
        outer_population_root,
    )
    try:
        subject = ExecutionSubjectDescriptor(
            kind=SubjectKind.SINGLE,
            members=(
                ExecutionSubjectMember(
                    member_ordinal=0,
                    candidate_claim=claim,
                    resolver_binding_id=resolver_binding_id,
                    closed_executable_operation=closed,
                ),
            ),
        )
    except (TypeError, ValueError) as exc:
        return _residual(
            "FI_ORDINARY_CANDIDATE_SUBJECT_UNREPRESENTABLE",
            source_member.member_id,
            f"singleton execution subject rejected the closed projection: {str(exc)[:300]}",
        )
    return FiOrdinaryCandidateMember(
        source_member=source_member,
        canonical_member=canonical_member,
        occurrence_id=canonical_member.occurrence_id,
        effect_id=canonical_member.effect_id,
        source_population_id=source_population.population_id,
        outer_population_root=outer_population_root,
        candidate_set=candidate_set,
        selected_claim=claim,
        execution_subject=subject,
    )


def _canonical_observation_unit(rop: object) -> FiOrdinaryPopulationUnit:
    """Create a lossless evidence lane item before canonical validation.

    The fallback seed is deliberately a typed-shape observation.  It is never
    used as a provision identity or a replay key; unresolved operations remain
    rejected lane evidence with their residual code.
    """

    observation = _canonical_operation_population_observation(rop)
    return FiOrdinaryPopulationUnit(
        unit_id=_population_unit_id("canonical_member", observation.observation_id),
        unit_kind="canonical_member",
        subject_id=observation.observation_id,
        observation=observation,
    )


def _rejected_population_unit(
    unit: FiOrdinaryPopulationUnit,
    *,
    reason_code: str,
    reason: str,
) -> RejectedItem[FiOrdinaryPopulationUnit]:
    return RejectedItem(
        item=unit,
        reason=reason,
        reason_code=reason_code,
        blocking=True,
    )


def _retain_canonical_stage_diagnostics(
    residuals: list[FiOrdinaryCandidateResidual],
    nonblocking_diagnostics: list[FiOrdinaryCandidateResidual],
    stage: StageResult[list[ResolvedOp]],
    *,
    stage_index: int,
    allow_registered_nonblocking: bool = False,
) -> None:
    for upstream in stage.residuals:
        residuals.append(
            _residual(
                "FI_ORDINARY_CANONICAL_STAGE_RESIDUAL",
                upstream.source_unit_id
                or f"{FI_2026_87_AFFECTING_WORK_ID}:stage:{stage_index}",
                _bounded_json_detail(
                    "upstream canonical stage residual",
                    {
                        "kind": upstream.kind,
                        "reason": upstream.reason,
                        "scope": upstream.scope,
                        "source_unit_id": upstream.source_unit_id,
                        "char_start": upstream.char_start,
                        "char_end": upstream.char_end,
                        "text": upstream.text,
                        "blocking": upstream.blocking,
                    },
                ),
            )
        )
    for finding in stage.findings:
        detail = _bounded_json_detail(
            "upstream canonical stage finding",
            {
                "kind": finding.kind,
                "role": finding.role,
                "stage": finding.stage,
                "source_statute": finding.source_statute,
                "blocking": finding.blocking,
                "detail": finding.detail,
            },
        )
        subject_id = finding.source_statute or (
            f"{FI_2026_87_AFFECTING_WORK_ID}:stage:{stage_index}"
        )
        if allow_registered_nonblocking and _is_registered_payload_completeness_finding(
            finding
        ):
            nonblocking_diagnostics.append(
                _residual(
                    "FI_ORDINARY_A3B_STAGE_FINDING",
                    subject_id,
                    detail,
                    blocking=False,
                )
            )
        else:
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_STAGE_FINDING",
                    subject_id,
                    detail,
                )
            )


def _is_registered_payload_completeness_finding(finding: Finding) -> bool:
    key = _registered_payload_finding_key(finding)
    return key in FI_ORDINARY_A3B_EXPECTED_PAYLOAD_FINDING_KEYS


def _build_fi_2026_87_ordinary_candidate_dossier(
    parse_result: ClauseParseResult,
    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...],
    *,
    source_population: FiHistoricalSourcePopulationQualification,
    source_artifact_hash: str,
    allow_registered_nonblocking: bool = False,
) -> FiOrdinaryCandidateDossier:
    """Build the complete fixed two-member ordinary candidate dossier."""

    if type(parse_result) is not ClauseParseResult:
        raise TypeError("parse_result must be exactly ClauseParseResult")
    if type(canonical_stages) is not tuple:
        raise TypeError("canonical_stages must be an exact tuple")
    if type(source_population) is not FiHistoricalSourcePopulationQualification:
        raise TypeError("source_population must be the exact A2 qualification")
    if not is_content_hash(source_artifact_hash):
        raise ValueError("source_artifact_hash must be a content hash")
    registered_policy_id = (
        FI_ORDINARY_A3B_POLICY_ID
        if allow_registered_nonblocking
        else FI_ORDINARY_A3A_POLICY_ID
    )
    source_build = _source_members(
        parse_result,
        source_artifact_hash=source_artifact_hash,
        amendment_id=FI_2026_87_AFFECTING_WORK_ID,
        allow_registered_shared_span=allow_registered_nonblocking,
    )
    source_members = source_build.source_members
    group_context = source_build.group_context
    residuals = list(source_build.residuals)
    nonblocking_diagnostics: list[FiOrdinaryCandidateResidual] = []
    residual_source_units = _residual_source_observation_units(parse_result)
    if (
        source_population.profile_rule_id != FI_2026_87_SOURCE_RULE_ID
        or source_population.affecting_work_id != FI_2026_87_AFFECTING_WORK_ID
        or source_population.affected_work_id != FI_2026_87_AFFECTED_WORK_ID
    ):
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_POPULATION_PROFILE_MISMATCH",
                FI_2026_87_AFFECTING_WORK_ID,
                "ordinary candidates require the exact A2 2026/87 to 2023/127 profile",
            )
        )
    if not source_population.valid:
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_POPULATION_UNQUALIFIED",
                source_population.population_id,
                "ordinary candidates require a valid complete A2 source population",
            )
        )
    for upstream in source_population.residuals:
        if (
            allow_registered_nonblocking
            and not upstream.blocking
            and upstream.code in FI_ORDINARY_A3B_ALLOWED_SOURCE_RESIDUAL_CODES
        ):
            nonblocking_diagnostics.append(
                _residual(
                    "FI_ORDINARY_A3B_SOURCE_NONCLAIM",
                    upstream.subject,
                    "A2 source population nonclaim is retained without entering "
                    "the ordinary-member proposition under "
                    f"{FI_ORDINARY_A3B_REGISTERED_NONBLOCKING_RULE_ID}: "
                    f"{upstream.residual_id} "
                    f"({upstream.code.value}): {upstream.detail}",
                    blocking=False,
                )
            )
        else:
            residuals.append(
                _residual(
                    "FI_ORDINARY_SOURCE_POPULATION_RESIDUAL",
                    upstream.subject,
                    "A2 source population residual is retained and blocks ordinary "
                    f"candidate qualification: {upstream.residual_id} "
                    f"({upstream.code.value}): {upstream.detail}",
                )
            )
    for bundle in source_population.bundles:
        for upstream in bundle.residuals:
            if (
                allow_registered_nonblocking
                and not upstream.blocking
                and upstream.code in FI_ORDINARY_A3B_ALLOWED_SOURCE_RESIDUAL_CODES
            ):
                nonblocking_diagnostics.append(
                    _residual(
                        "FI_ORDINARY_A3B_SOURCE_NONCLAIM",
                        upstream.subject,
                        "A2 source bundle nonclaim is retained without entering "
                        "the ordinary-member proposition under "
                        f"{FI_ORDINARY_A3B_REGISTERED_NONBLOCKING_RULE_ID}: "
                        f"{upstream.residual_id} "
                        f"({upstream.code.value}): {upstream.detail}",
                        blocking=False,
                    )
                )
            else:
                residuals.append(
                    _residual(
                        "FI_ORDINARY_SOURCE_BUNDLE_RESIDUAL",
                        upstream.subject,
                        "A2 source bundle residual is retained and blocks ordinary "
                        f"candidate qualification: {upstream.residual_id} "
                        f"({upstream.code.value}): {upstream.detail}",
                    )
                )
    if allow_registered_nonblocking and not _registered_source_nonclaim_owner_shape(
        source_population
    ):
        residuals.append(
            _residual(
                "FI_ORDINARY_A3B_SOURCE_NONCLAIM_SET_MISMATCH",
                source_population.population_id,
                "the fixed A3b policy requires exactly one nonblocking currentness "
                "and correction nonclaim from the population and every source bundle",
            )
        )
    affecting_witness_hashes = {
        observation.raw_witness_hash
        for bundle in source_population.bundles
        for observation in bundle.observations
        if observation.work_id == FI_2026_87_AFFECTING_WORK_ID
    }
    if source_artifact_hash not in affecting_witness_hashes:
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_ARTIFACT_MISMATCH",
                FI_2026_87_AFFECTING_WORK_ID,
                "outer dossier source artifact hash must match the A2 affecting-byte witness",
            )
        )
    canonical_stage_items: list[tuple[int, StageResult[list[ResolvedOp]]]] = []
    canonical_witnesses: list[DigestWitness | SourceWitness] = []
    for stage_index, stage in enumerate(canonical_stages):
        if type(stage) is not StageResult:
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_STAGE_MALFORMED",
                    f"{FI_2026_87_AFFECTING_WORK_ID}:stage:{stage_index}",
                    "canonical stage tuple contains a non-StageResult item; it is retained as a typed residual rather than skipped",
                )
            )
            continue
        canonical_stage_items.append((stage_index, stage))
        canonical_witnesses.extend(stage.evidence.witnesses)
    canonical_evidence = EvidenceBundle(witnesses=tuple(canonical_witnesses))
    canonical_values: tuple[ResolvedOp, ...] = ()
    canonical_lane_values: tuple[object, ...] = ()
    canonical_stage_unowned_units = 0
    if len(canonical_stages) != 1:
        residuals.append(
            _residual(
                "FI_ORDINARY_CANONICAL_STAGE_CARDINALITY",
                FI_2026_87_AFFECTING_WORK_ID,
                "the fixed witness requires one complete canonical stage",
            )
        )
        canonical_lane_values = tuple(
            item
            for _stage_index, stage in canonical_stage_items
            for item in stage.value
        )
        canonical_stage_unowned_units = sum(
            max(stage.coverage.total - len(stage.value), 0)
            for _stage_index, stage in canonical_stage_items
        )
        for stage_index, stage in canonical_stage_items:
            _retain_canonical_stage_diagnostics(
                residuals,
                nonblocking_diagnostics,
                stage,
                stage_index=stage_index,
                allow_registered_nonblocking=allow_registered_nonblocking,
            )
    else:
        stage = canonical_stages[0]
        if type(stage) is not StageResult:
            canonical_values = ()
            canonical_lane_values = ()
            canonical_stage_unowned_units = 0
        else:
            _retain_canonical_stage_diagnostics(
                residuals,
                nonblocking_diagnostics,
                stage,
                stage_index=0,
                allow_registered_nonblocking=allow_registered_nonblocking,
            )
        if type(stage) is StageResult and stage.coverage.unit != "candidate_ops":
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_STAGE_UNIT_MISMATCH",
                    FI_2026_87_AFFECTING_WORK_ID,
                    "ordinary candidates require the candidate_ops "
                    f"coverage unit, received {stage.coverage.unit!r}",
                )
            )
        unexpected_stage_findings = (
            tuple(stage.findings)
            if type(stage) is StageResult
            else ()
        )
        if allow_registered_nonblocking and type(stage) is StageResult:
            unexpected_stage_findings = tuple(
                finding
                for finding in unexpected_stage_findings
                if not _is_registered_payload_completeness_finding(finding)
            )
            registered_stage_keys = tuple(
                sorted(
                    (
                        key
                        for key in (
                            _registered_payload_finding_key(finding)
                            for finding in stage.findings
                        )
                        if key is not None
                    ),
                    key=_registered_payload_finding_sort_key,
                )
            )
            if (
                registered_stage_keys
                != tuple(
                    sorted(
                        FI_ORDINARY_A3B_EXPECTED_PAYLOAD_FINDING_KEYS,
                        key=_registered_payload_finding_sort_key,
                    )
                )
            ):
                residuals.append(
                    _residual(
                        "FI_ORDINARY_A3B_STAGE_FINDING_SET_MISMATCH",
                        FI_2026_87_AFFECTING_WORK_ID,
                        "the fixed A3b policy requires exactly one complete "
                        "payload finding for section 3 and section 4",
                    )
                )
        elif allow_registered_nonblocking:
            residuals.append(
                _residual(
                    "FI_ORDINARY_A3B_STAGE_FINDING_SET_MISMATCH",
                    FI_2026_87_AFFECTING_WORK_ID,
                    "the fixed A3b policy requires one typed canonical StageResult",
                )
            )
        if type(stage) is StageResult and (
            stage.residuals
            or stage.has_blocking_residual
            or stage.coverage.unit != "candidate_ops"
            or not stage.coverage.is_partition()
            or stage.coverage.total != len(stage.value)
            or stage.coverage.owned != len(stage.value)
            or stage.coverage.benign
            or stage.coverage.residual
            or stage.coverage.violation
            or not stage.authority.is_neutral
            or unexpected_stage_findings
        ):
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_STAGE_INCOMPLETE",
                    FI_2026_87_AFFECTING_WORK_ID,
                    "canonical stage is not a complete neutral all-owned operation population",
                )
            )
        if type(stage) is StageResult:
            canonical_values = tuple(stage.value)
            canonical_lane_values = canonical_values
            canonical_stage_unowned_units = max(
                stage.coverage.total - len(stage.value),
                0,
            )
    if len(source_members) != 2 or len(canonical_values) != 2:
        residuals.append(
            _residual(
                "FI_ORDINARY_OUTER_POPULATION_CARDINALITY",
                FI_2026_87_AFFECTING_WORK_ID,
                "the outer source/canonical population must contain exactly four owned units",
            )
        )

    outer_total = max(
        4,
        len(source_members)
        + len(canonical_lane_values)
        + len(residual_source_units)
        + canonical_stage_unowned_units,
    )

    crosswalks = tuple(
        bundle.occurrence_crosswalk
        for bundle in source_population.bundles
        if bundle.occurrence_crosswalk is not None
    )
    occurrence_map = {
        crosswalk.occurrence_id: crosswalk for crosswalk in crosswalks
    }
    if len(occurrence_map) != len(crosswalks):
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_OCCURRENCE_DUPLICATE",
                source_population.population_id,
                "the A2 population exposes duplicate occurrence crosswalk keys",
            )
        )
    occurrence_pairs = {
        (item.occurrence_id, item.effect_id)
        for item in source_population.occurrences
    }
    crosswalk_pairs = {
        (item.occurrence_id, item.effect_id)
        for item in crosswalks
    }
    if occurrence_pairs != crosswalk_pairs:
        residuals.append(
            _residual(
                "FI_ORDINARY_SOURCE_OCCURRENCE_EFFECT_MISMATCH",
                source_population.population_id,
                "A2 occurrence/effect pairs disagree with the complete bundle "
                "crosswalk; no canonical member may be promoted",
            )
        )
    canonical_members: list[FiOrdinaryCanonicalMember] = []
    canonical_accepted_units: list[FiOrdinaryPopulationUnit] = []
    canonical_rejected_items: list[RejectedItem[FiOrdinaryPopulationUnit]] = []
    rops_by_member: dict[str, ResolvedOp] = {}
    for rop in canonical_lane_values:
        observation_unit = _canonical_observation_unit(rop)
        if len(canonical_stages) != 1:
            canonical_rejected_items.append(
                _rejected_population_unit(
                    observation_unit,
                    reason_code="FI_ORDINARY_CANONICAL_STAGE_CARDINALITY",
                    reason="canonical operation is retained but rejected because the stage population is not singular",
                )
            )
            continue
        if type(rop) is not ResolvedOp:
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_MEMBER_MALFORMED",
                    FI_2026_87_AFFECTING_WORK_ID,
                    "canonical stage contains a non-ResolvedOp member",
                )
            )
            canonical_rejected_items.append(
                _rejected_population_unit(
                    observation_unit,
                    reason_code="FI_ORDINARY_CANONICAL_MEMBER_MALFORMED",
                    reason="canonical stage contains a non-ResolvedOp member",
                )
            )
            continue
        operation = rop.op.lo
        if type(operation) is not LegalOperation:
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_OPERATION_MISSING",
                    observation_unit.unit_id,
                    "canonical ResolvedOp has no exact LegalOperation precursor",
                )
            )
            canonical_rejected_items.append(
                _rejected_population_unit(
                    observation_unit,
                    reason_code="FI_ORDINARY_CANONICAL_OPERATION_MISSING",
                    reason="canonical ResolvedOp has no exact LegalOperation precursor",
                )
            )
            continue
        witness = operation.parse_witness
        source = operation.source
        if (
            witness is None
            or witness.source_span is None
            or source is None
            or rop.resolved_op_source is None
            or rop.resolved_op_source != source
        ):
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_MEMBER_WITNESS_MISSING",
                    observation_unit.unit_id,
                    "canonical member lacks one exact shared source/witness carrier needed for binding",
                )
            )
            canonical_rejected_items.append(
                _rejected_population_unit(
                    observation_unit,
                    reason_code="FI_ORDINARY_CANONICAL_MEMBER_WITNESS_MISSING",
                    reason="canonical member lacks one exact shared source/witness carrier needed for binding",
                )
            )
            continue
        if source.statute_id != FI_2026_87_AFFECTING_WORK_ID:
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_SOURCE_MISMATCH",
                    observation_unit.unit_id,
                    "canonical member source statute is outside the fixed witness",
                )
            )
            canonical_rejected_items.append(
                _rejected_population_unit(
                    observation_unit,
                    reason_code="FI_ORDINARY_CANONICAL_SOURCE_MISMATCH",
                    reason="canonical member source statute is outside the fixed witness",
                )
            )
            continue
        if operation.group_id not in {None, ""}:
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_GROUP_MARKER_PRESENT",
                    observation_unit.unit_id,
                    "ordinary singleton candidates reject a producer group marker rather than inferring atomicity",
                )
            )
            canonical_rejected_items.append(
                _rejected_population_unit(
                    observation_unit,
                    reason_code="FI_ORDINARY_CANONICAL_GROUP_MARKER_PRESENT",
                    reason="ordinary singleton candidates reject a producer group marker rather than inferring atomicity",
                )
            )
            continue
        projection = project_operation_identity(operation)
        if projection.occurrence_id is None or not projection.effect_id or projection.residuals:
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_IDENTITY_UNRESOLVED",
                    observation_unit.unit_id,
                    "canonical member operation identity is unresolved",
                )
            )
            canonical_rejected_items.append(
                _rejected_population_unit(
                    observation_unit,
                    reason_code="FI_ORDINARY_CANONICAL_IDENTITY_UNRESOLVED",
                    reason="canonical member operation identity is unresolved",
                )
            )
            continue
        crosswalk = occurrence_map.get(projection.occurrence_id)
        if crosswalk is None or crosswalk.effect_id != projection.effect_id:
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_SOURCE_OCCURRENCE_MISMATCH",
                    observation_unit.unit_id,
                    "canonical member occurrence/effect is absent from the complete A2 source population",
                )
            )
            canonical_rejected_items.append(
                _rejected_population_unit(
                    observation_unit,
                    reason_code="FI_ORDINARY_CANONICAL_SOURCE_OCCURRENCE_MISMATCH",
                    reason="canonical member occurrence/effect is absent from the complete A2 source population",
                )
            )
            continue
        witness_hash = canonical_json_hash(parse_witness_to_dict(witness))
        matching = [
            member
            for member in source_members
            if not member.is_exception
            and member.action == operation.action.value
            and member.target_address == _address_projection(operation.target)
            and member.target_special == _address_facets(operation.target).special
            and member.target_ordinals == _address_facets(operation.target).ordinals
            and member.target_root == _address_facets(operation.target).root
            and member.anchor_digest == _optional_address_digest(operation.anchor)
            and member.rule_id == witness.rule_id
            and member.source_span == witness.source_span
            and member.parse_witness_hash == witness_hash
        ]
        if len(matching) == 0:
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_MEMBER_MISSING",
                    observation_unit.unit_id,
                    "typed canonical member has no exact typed source-member match",
                )
            )
            canonical_rejected_items.append(
                _rejected_population_unit(
                    observation_unit,
                    reason_code="FI_ORDINARY_CANONICAL_MEMBER_MISSING",
                    reason="typed canonical member has no exact typed source-member match",
                )
            )
            continue
        if len(matching) > 1:
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_MEMBER_AMBIGUOUS",
                    observation_unit.unit_id,
                    f"typed canonical member has {len(matching)} source-member matches",
                )
            )
            canonical_rejected_items.append(
                _rejected_population_unit(
                    observation_unit,
                    reason_code="FI_ORDINARY_CANONICAL_MEMBER_AMBIGUOUS",
                    reason=f"typed canonical member has {len(matching)} source-member matches",
                )
            )
            continue
        source_member = matching[0]
        if source_member.member_id in rops_by_member:
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_MEMBER_DUPLICATE",
                    source_member.member_id,
                    "multiple canonical operations match one source member",
                )
            )
            canonical_rejected_items.append(
                _rejected_population_unit(
                    observation_unit,
                    reason_code="FI_ORDINARY_CANONICAL_MEMBER_DUPLICATE",
                    reason="multiple canonical operations match one source member",
                )
            )
            continue
        try:
            closed = extract_closed_executable_operation(rop)
        except (TypeError, ValueError) as exc:
            residuals.append(
                _residual(
                    "FI_ORDINARY_CANONICAL_EXECUTION_UNREPRESENTABLE",
                    observation_unit.unit_id,
                    f"closed execution projection rejected canonical member: {str(exc)[:300]}",
                )
            )
            canonical_rejected_items.append(
                _rejected_population_unit(
                    observation_unit,
                    reason_code="FI_ORDINARY_CANONICAL_EXECUTION_UNREPRESENTABLE",
                    reason=f"closed execution projection rejected canonical member: {str(exc)[:300]}",
                )
            )
            continue
        canonical_member_id = content_address(
            "fi_ordinary_canonical_member",
            {
                "source_member_id": source_member.member_id,
                "intrinsic_operation_id": projection.effect_id,
                "occurrence_id": projection.occurrence_id,
                "effect_id": projection.effect_id,
                "execution_identity_digest": _execution_identity_digest(closed),
                "anchor_digest": _optional_address_digest(operation.anchor),
                "parse_witness_hash": witness_hash,
                "semantic_projection_hash": canonical_json_hash(
                    _semantic_closed_projection(closed)
                ),
            },
        )
        semantic_projection_hash = canonical_json_hash(
            _semantic_closed_projection(closed)
        )
        canonical_member = FiOrdinaryCanonicalMember(
            source_member_id=source_member.member_id,
            member_id=canonical_member_id,
            operation_id=rop.op_id,
            intrinsic_operation_id=projection.effect_id,
            effect_id=projection.effect_id,
            occurrence_id=projection.occurrence_id,
            execution_identity_digest=_execution_identity_digest(closed),
            semantic_projection_hash=semantic_projection_hash,
            action=operation.action.value,
            target_address=_address_projection(operation.target),
            target_special=_address_facets(operation.target).special,
            target_ordinals=_address_facets(operation.target).ordinals,
            target_root=_address_facets(operation.target).root,
            anchor_digest=_optional_address_digest(operation.anchor),
            rule_id=witness.rule_id,
            source_span=witness.source_span,
            parse_witness_hash=witness_hash,
        )
        canonical_members.append(canonical_member)
        canonical_observation = _canonical_member_population_observation(
            canonical_member
        )
        canonical_accepted_units.append(
            FiOrdinaryPopulationUnit(
                unit_id=_population_unit_id(
                    "canonical_member", canonical_observation.observation_id
                ),
                unit_kind="canonical_member",
                subject_id=canonical_observation.observation_id,
                observation=canonical_observation,
            )
        )
        rops_by_member[source_member.member_id] = rop
    canonical_members.sort(key=lambda item: item.source_member_id)
    if len(canonical_members) != len(source_members):
        residuals.append(
            _residual(
                "FI_ORDINARY_CANONICAL_MEMBER_SURPLUS_OR_MISSING",
                FI_2026_87_AFFECTING_WORK_ID,
                "source and canonical populations are not a total one-to-one account",
            )
        )

    accepted_units: list[FiOrdinaryPopulationUnit] = []
    source_rejected_items: list[RejectedItem[FiOrdinaryPopulationUnit]] = []
    source_rejected_items.extend(
        _rejected_population_unit(
            unit,
            reason_code="FI_ORDINARY_SOURCE_OBSERVATION_REJECTED",
            reason="source observation is retained but rejected because the typed source member cannot enter the fixed ordinary-member lane",
        )
        for unit in residual_source_units
    )
    for source_member in source_members:
        source_observation = _source_member_population_observation(source_member)
        source_unit = FiOrdinaryPopulationUnit(
            unit_id=_population_unit_id(
                "source_member", source_observation.observation_id
            ),
            unit_kind="source_member",
            subject_id=source_observation.observation_id,
            observation=source_observation,
        )
        if source_member.member_id in rops_by_member:
            accepted_units.append(source_unit)
        else:
            source_rejected_items.append(
                _rejected_population_unit(
                    source_unit,
                    reason_code="FI_ORDINARY_SOURCE_MEMBER_UNMATCHED",
                    reason="source member has no accepted canonical counterpart",
                )
            )
    accepted_units.extend(canonical_accepted_units)
    rejected_items = tuple(
        sorted(
            (*source_rejected_items, *canonical_rejected_items),
            key=lambda item: (item.item.unit_id, item.reason_code, item.reason),
        )
    )
    outer_lanes = FilterResult(
        accepted_items=tuple(
            sorted(accepted_units, key=lambda item: (item.unit_kind, item.subject_id))
        ),
        rejected_items=rejected_items,
    )
    outer_missing_unit_count = max(
        outer_total
        - len(outer_lanes.accepted_items)
        - len(outer_lanes.rejected_items),
        canonical_stage_unowned_units,
    )
    outer_coverage = CoverageCertificate(
        unit="fi_ordinary_source_canonical_members",
        total=outer_total,
        owned=len(outer_lanes.accepted_items),
        residual=max(outer_total - len(outer_lanes.accepted_items), 0),
        totality_claimed=True,
    )
    outer_population_root = _outer_population_root(
        source_population_id=source_population.population_id,
        source_artifact_hash=source_artifact_hash,
        source_members=source_members,
        canonical_members=tuple(canonical_members),
        outer_coverage=outer_coverage,
        outer_lanes=outer_lanes,
        outer_missing_unit_count=outer_missing_unit_count,
        residuals=tuple(residuals),
        canonical_evidence=canonical_evidence,
        nonblocking_diagnostics=tuple(nonblocking_diagnostics),
        registered_policy_id=registered_policy_id,
    )

    # A singleton candidate is a promotable-looking object even though A3 is
    # evidence-only.  Do not expose one for a partially accounted outer
    # population: callers must never be able to select the one surviving
    # member of a missing/foreign/surplus population as a shortcut around the
    # totality proof.  Build candidates only after the exact positive outer
    # shape is closed, and clear the whole set if candidate construction itself
    # discovers a blocking residual.
    outer_population_closed = (
        len(source_members) == 2
        and len(canonical_values) == 2
        and len(canonical_members) == 2
        and len(rops_by_member) == 2
        and outer_missing_unit_count == 0
        and not outer_lanes.rejected_items
        and not residuals
    )
    candidate_members: list[FiOrdinaryCandidateMember] = []
    if outer_population_closed:
        for source_member in source_members:
            canonical_member = next(
                (
                    item
                    for item in canonical_members
                    if item.source_member_id == source_member.member_id
                ),
                None,
            )
            rop = rops_by_member.get(source_member.member_id)
            if canonical_member is None or rop is None:
                continue
            result = _candidate_for_member(
                source_member,
                canonical_member,
                rop,
                source_population=source_population,
                outer_population_root=outer_population_root,
            )
            if isinstance(result, FiOrdinaryCandidateResidual):
                residuals.append(result)
            else:
                candidate_members.append(result)
        if any(item.blocking for item in residuals):
            candidate_members.clear()
        # Candidate construction can discover a final typed blocker after the
        # initial outer account was closed.  Re-root the rejected dossier over
        # the complete, canonically ordered residual ledger; no partially
        # minted member may retain the pre-blocker root.
        outer_population_root = _outer_population_root(
            source_population_id=source_population.population_id,
            source_artifact_hash=source_artifact_hash,
            source_members=source_members,
            canonical_members=tuple(canonical_members),
            outer_coverage=outer_coverage,
            outer_lanes=outer_lanes,
            outer_missing_unit_count=outer_missing_unit_count,
            residuals=tuple(residuals),
            canonical_evidence=canonical_evidence,
            nonblocking_diagnostics=tuple(nonblocking_diagnostics),
            registered_policy_id=registered_policy_id,
        )

    return FiOrdinaryCandidateDossier(
        amendment_id=FI_2026_87_AFFECTING_WORK_ID,
        source_artifact_hash=source_artifact_hash,
        source_population=source_population,
        outer_population_root=outer_population_root,
        outer_lanes=outer_lanes,
        outer_missing_unit_count=outer_missing_unit_count,
        source_members=source_members,
        canonical_members=tuple(canonical_members),
        members=tuple(candidate_members),
        outer_coverage=outer_coverage,
        canonical_evidence=canonical_evidence,
        group_context=group_context,
        residuals=tuple(residuals),
        nonblocking_diagnostics=tuple(nonblocking_diagnostics),
        registered_policy_id=registered_policy_id,
    )


def build_fi_2026_87_ordinary_candidate_dossier(
    parse_result: ClauseParseResult,
    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...],
    *,
    source_population: FiHistoricalSourcePopulationQualification,
    source_artifact_hash: str,
) -> FiOrdinaryCandidateDossier:
    """Build the strict A3a banked dossier.

    The strict scaffold deliberately stops on every upstream residual/finding;
    only the named production wrapper below may use the registered A3b
    nonclaim policy.
    """

    return _build_fi_2026_87_ordinary_candidate_dossier(
        parse_result,
        canonical_stages,
        source_population=source_population,
        source_artifact_hash=source_artifact_hash,
        allow_registered_nonblocking=False,
    )


def _build_fi_2026_87_ordinary_candidate_dossier_production(
    parse_result: ClauseParseResult,
    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...],
    *,
    source_population: FiHistoricalSourcePopulationQualification,
    source_artifact_hash: str,
) -> FiOrdinaryCandidateDossier:
    """Build the fixed A3b production observation dossier.

    This is not a caller-selected semantic mode: the wrapper is the sole
    registered owner of the exact 2026/87 production-policy exceptions (two
    explicit source-history nonclaims, two complete payload findings, and the
    parser's shared source span).
    """

    return _build_fi_2026_87_ordinary_candidate_dossier(
        parse_result,
        canonical_stages,
        source_population=source_population,
        source_artifact_hash=source_artifact_hash,
        allow_registered_nonblocking=True,
    )


__all__ = [
    "FI_ORDINARY_CANDIDATE_FORBIDDEN_SHORTCUTS",
    "FI_ORDINARY_CANDIDATE_GENERATOR_RULE_ID",
    "FI_ORDINARY_CANDIDATE_RULE_ID",
    "FI_ORDINARY_A3B_REJECTION_RULE_ID",
    "FiOrdinaryCandidateDossier",
    "FiOrdinaryCandidateDossierRejection",
    "FiOrdinaryCandidateDossierResult",
    "FiOrdinaryCandidateMember",
    "FiOrdinaryCandidateResidual",
    "FiOrdinaryCanonicalMember",
    "FiOrdinaryGroupContext",
    "FiOrdinaryPopulationObservation",
    "FiOrdinaryPopulationUnit",
    "FiOrdinarySourceMember",
    "build_fi_2026_87_ordinary_candidate_dossier",
]
