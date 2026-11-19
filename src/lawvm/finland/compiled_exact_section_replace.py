"""Internal Finland exact-section Replace occurrence and total account.

The adapter in this module consumes one already typed member-effect
population and revalidates that upstream waist before constructing anything.
It can carry a chapter proved by the immutable base while preserving the
source selector. Live occupancy belongs to the transition receiver. Its result is an internal,
non-authorizing input for a later planning step.
"""

from collections import Counter
from dataclasses import dataclass, field, replace
from enum import Enum, StrEnum
from typing import final

from lawvm.core.canonical_intent import (
    CoverageMode,
    ExecutionContract,
    IntentKind,
    NodeTarget,
    Replace,
)
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.occupancy import OccupancyPolicy
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.finland import amendment_member_effect as _member_effect
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
    FinlandMemberInvalidInputCommitment,
    FinlandMemberPayloadBindingObservation,
    FinlandMemberPayloadLookupAttempt,
    FinlandMemberPayloadLookupTerminal,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionMemberReference,
    SourceExpressionScopeKind,
    SourceExpressionSubReference,
    source_expression_member_root,
)
from lawvm.finland.language import finland_sid_to_work_ref
from lawvm.finland.payload_realization_binding import (
    PayloadRealizationBinding,
    PayloadRealizationBindingStatus,
    PayloadRealizationRelation,
)
from lawvm.finland.scope import checked_whole_section_replace_address
from lawvm.finland.scoped_section_resolver import is_checked_whole_section_path
from lawvm.finland.source_coordinate_provenance import (
    FinlandSourceCoordinateMember,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
    validate_finland_source_formula_occurrence_account,
    validate_finland_source_formula_occurrence_request,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    FinlandSourceFormulaOccurrenceAccount,
)


_OCCURRENCE_DOMAIN = "fi.compiled_exact_section_replace_occurrence.v1"
_SUCCESS_POPULATION_DOMAIN = "fi.compiled_exact_section_replace_success_population.v1"
_ACCOUNT_DOMAIN = "fi.compiled_exact_section_replace_account.v1"
_UPSTREAM_RESIDUAL_DOMAIN = "fi.compiled_exact_section_replace_residual.v1"
_COMPILED_PROFILE_ID = "lawvm.fi.compiled_exact_whole_section_replace.v1"
_PRODUCER_ID = "lawvm.finland.member_effect_to_compiled_exact_section_replace_adapter.v1"
_JURISDICTION = "FI"
_MAX_DECLARED_MEMBERS = 64
_MAX_SOURCE_BYTE_SEGMENTS = 64
_MAX_SOURCE_EVIDENCE_REFS = 64
_MAX_BINDING_PROOF_REFS = 64


class _CompiledPositiveRelation(StrEnum):
    """Producer copy of the checker-owned closed positive grammar."""

    FORMULA_ACCOUNT = "formula_account"
    POPULATION_SOURCE_ROOTS = "population_source_roots"
    MEMBER_IDENTITY = "member_identity"
    LOOKUP_CARDINALITY = "lookup_cardinality"
    MEMBER_ACCEPTED = "member_accepted"
    MEMBER_REFERENCE_SHAPE = "member_reference_shape"
    MEMBER_SCOPE = "member_scope"
    FORMULA_SOURCE = "formula_source"
    MEMBER_COORDINATE = "member_coordinate"
    MEMBER_ATTEMPT = "member_attempt"
    PAYLOAD_BINDING = "payload_binding"
    PAYLOAD_VALUE = "payload_value"
    REPLACE_ACTION = "replace_action"
    SOURCE_CLAIMS = "source_claims"


COMPILED_EXACT_SECTION_POSITIVE_RELATION_NAMES = tuple(relation.value for relation in _CompiledPositiveRelation)


@dataclass(frozen=True, slots=True)
class _CompiledPositiveRelationResult:
    relation: _CompiledPositiveRelation
    holds: bool


@final
class FinlandCompiledOccurrenceIntrinsicCollision(ValueError):
    """Two positive rows claimed one intrinsic source occurrence."""


@final
class FinlandCompiledSourceTemporalStatus(Enum):
    """Source temporal claim available at this compilation waist."""

    NOT_COMPUTED = "not_computed"


@final
class FinlandCompiledApplicabilityStatus(Enum):
    """Source applicability claim available at this compilation waist."""

    NOT_COMPUTED = "not_computed"


@final
class FinlandCompiledLineageStatus(Enum):
    """Source lineage claim available at this compilation waist."""

    NOT_ASSERTED = "not_asserted"


@final
class FinlandCompiledContextualBindingNeed(Enum):
    """Whether this source occurrence needs a later source-context search."""

    NOT_REQUIRED = "not_required"


@final
class ConservedUpstreamResidualKind(Enum):
    """Closed account-only units outside the declared-member denominator."""

    EXCESS_LOOKUP_ATTEMPT = "excess_lookup_attempt"
    INVALID_INPUT = "invalid_input"


@dataclass(frozen=True, slots=True, order=True)
class _ResidualCoordinate:
    """Account-local multiplicity coordinate for one upstream residual unit.

    ``unit_occurrence_index`` is not a source occurrence ID, cross-run
    correspondence, deduplication key, legal or operation identity, or durable
    public identifier.
    """

    residual_kind: str
    source_order: int
    unit_root: str
    unit_occurrence_index: int


def _require_sha256(value: str, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(character not in "0123456789abcdef" for character in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _require_bounded_text(value: str, field_name: str, maximum: int = 400) -> str:
    if type(value) is not str or not value or not value.strip() or value != value.strip() or len(value) > maximum:
        raise ValueError(f"{field_name} must be bounded exact non-blank text")
    return value


def _payload_values_join(
    left: object,
    right: object,
    *,
    expected_root: str | None,
) -> bool:
    """Compare exact payload carriers by canonical value and their shared root."""

    return (
        type(left) is IRNode
        and type(right) is IRNode
        and type(expected_root) is str
        and left.to_jsonable_dict() == right.to_jsonable_dict()
        and _member_effect._payload_value_root(left) == expected_root
        and _member_effect._payload_value_root(right) == expected_root
    )


def _address_projection(address: LegalAddress) -> dict[str, JsonValue]:
    if type(address) is not LegalAddress:
        raise TypeError("compiled occurrence address must be exactly LegalAddress")
    return {
        "root": address.root,
        "path": [list(segment) for segment in address.path],
        "ordinals": [list(pair) for pair in address.ordinals],
        "special": address.special.value if address.special is not None else None,
    }


def _scope_projection(
    member: SourceExpressionMemberReference,
) -> dict[str, JsonValue]:
    return {
        "chapter": {
            "kind": member.chapter_scope.kind.value,
            "value": member.chapter_scope.value,
        },
        "part": {
            "kind": member.part_scope.kind.value,
            "value": member.part_scope.value,
        },
    }


def _subreference_projection(
    reference: SourceExpressionSubReference,
) -> dict[str, JsonValue]:
    if type(reference) is not SourceExpressionSubReference:
        raise TypeError("compiled source subreference must be exactly typed")
    return {
        "momentti": reference.momentti,
        "momentti_suffix": reference.momentti_suffix,
        "item": reference.item,
        "subitem": reference.subitem,
        "facet": reference.facet.value if reference.facet is not None else None,
        "special": reference.special,
        "dotted_coordinate": (
            list(reference.dotted_coordinate.parts) if reference.dotted_coordinate is not None else None
        ),
    }


def _intrinsic_member_projection(
    member: SourceExpressionMemberReference,
) -> dict[str, JsonValue]:
    if type(member) is not SourceExpressionMemberReference:
        raise TypeError("compiled source member must be exactly typed")
    subreferences = [_subreference_projection(reference) for reference in member.subreferences]
    if subreferences:
        raise ValueError("exact whole-section source member cannot have subreferences")
    if (
        member.chapter_scope.kind is not SourceExpressionScopeKind.UNSPECIFIED
        or member.part_scope.kind is not SourceExpressionScopeKind.UNSPECIFIED
    ):
        raise ValueError("exact whole-section source member requires unspecified scope")
    return {
        "label": member.label,
        "scope": _scope_projection(member),
        "subreferences": subreferences,
    }


def _coordinate_projection(
    coordinate: FinlandSourceCoordinateMember,
) -> dict[str, JsonValue]:
    if type(coordinate) is not FinlandSourceCoordinateMember:
        raise TypeError("compiled source coordinate must be exactly typed")
    return {
        "source_byte_segments": [list(segment) for segment in sorted(coordinate.source_byte_span.segments)],
        "quote_hash": coordinate.quote_hash,
    }


def _binding_projection(binding: PayloadRealizationBinding) -> dict[str, JsonValue]:
    if type(binding) is not PayloadRealizationBinding:
        raise TypeError("compiled payload binding must be exactly typed")
    digest = binding.payload_subtree_digest
    if digest is None:
        raise ValueError("compiled payload binding requires its subtree digest")
    expression = binding.payload_expression_ref.expression
    work = expression.work
    return {
        "effect_occurrence_id": binding.effect_occurrence_id,
        "legal_target": _address_projection(binding.legal_target),
        "payload_expression": {
            "work": {
                "jurisdiction": work.jurisdiction,
                "work_kind": work.work_kind,
                "local_id": work.local_id,
                "canonical_id": work.canonical_id,
            },
            "language": expression.language.value,
            "address": _address_projection(binding.payload_expression_ref.address),
        },
        "payload_source_address": _address_projection(binding.payload_source_address),
        "payload_source_unit_id": binding.payload_source_unit_id,
        "relation": binding.relation.value,
        "binding_status": binding.binding_status.value,
        "payload_subtree_digest": {
            "algorithm": digest.digest_algorithm,
            "digest": digest.digest,
        },
        "validator_rule_id": binding.validator_rule_id,
    }


def _exact_section_contract() -> ExecutionContract:
    return ExecutionContract(
        occupancy=OccupancyPolicy.same_slot_replace(),
        coverage=CoverageMode.EXACT,
        insert_order=None,
        placeholder=None,
    )


def _is_exact_section_address(address: LegalAddress) -> bool:
    return (
        type(address) is LegalAddress
        and address.root is None
        and address.special is None
        and not address.ordinals
        and is_checked_whole_section_path(address.path)
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCompiledExactSectionReplaceSource:
    """Exact checked source facts used by one compiled occurrence."""

    request: FinlandSourceFormulaOccurrenceRequest
    formula_account: FinlandSourceFormulaOccurrenceAccount
    member: SourceExpressionMemberReference
    coordinate: FinlandSourceCoordinateMember
    payload_binding_observation: FinlandMemberPayloadBindingObservation

    def __post_init__(self) -> None:
        if type(self.request) is not FinlandSourceFormulaOccurrenceRequest:
            raise TypeError("compiled source request must be exactly typed")
        validate_finland_source_formula_occurrence_request(self.request)
        if type(self.formula_account) is not FinlandSourceFormulaOccurrenceAccount:
            raise TypeError("compiled source formula account must be exactly typed")
        validate_finland_source_formula_occurrence_account(
            self.formula_account,
            request=self.request,
        )
        occurrence = self.formula_account.occurrence
        if (
            self.formula_account.disposition is not FinlandPhysicalOccurrenceDisposition.VERIFIED
            or occurrence is None
            or self.formula_account.source_witness_record_leaf_hash is None
        ):
            raise ValueError("compiled positive source requires a verified formula")
        if type(self.member) is not SourceExpressionMemberReference:
            raise TypeError("compiled source member must be exactly typed")
        if type(self.coordinate) is not FinlandSourceCoordinateMember:
            raise TypeError("compiled source coordinate must be exactly typed")
        if type(self.payload_binding_observation) is not FinlandMemberPayloadBindingObservation:
            raise TypeError("compiled source payload binding must be exactly typed")
        member = self.member
        coordinate = self.coordinate
        observation = self.payload_binding_observation
        binding = observation.binding
        _intrinsic_member_projection(member)
        expected_labels = self.request.source_expression_request.expected_labels
        if member.source_order != coordinate.source_order or member.label != coordinate.label:
            raise ValueError("compiled source member and coordinate do not join")
        if member.source_order >= len(expected_labels) or expected_labels[member.source_order] != member.label:
            raise ValueError("compiled source member is outside the request denominator")
        if not 1 <= len(coordinate.source_byte_span.segments) <= _MAX_SOURCE_BYTE_SEGMENTS:
            raise ValueError("compiled source byte segments exceed the bounded shape")
        if len(occurrence.source_evidence_refs) > _MAX_SOURCE_EVIDENCE_REFS:
            raise ValueError("compiled formula source evidence exceeds the bounded shape")
        if type(binding) is not PayloadRealizationBinding:
            raise TypeError("compiled source binding must be exactly typed")
        if not 1 <= len(binding.proof_refs) <= _MAX_BINDING_PROOF_REFS:
            raise ValueError("compiled payload proof references exceed the bounded shape")
        if (
            binding.binding_status is not PayloadRealizationBindingStatus.PROVED
            or binding.relation is not PayloadRealizationRelation.IDENTICAL_ADDRESS
        ):
            raise ValueError("compiled source requires a proved identical-address binding")
        expected_target = LegalAddress(path=(("section", member.label),))
        query = observation.lookup.query
        if (
            observation.operation_address != expected_target
            or binding.legal_target != expected_target
            or binding.payload_source_address != expected_target
            or binding.payload_expression_ref.address != expected_target
            or query.unit_kind != "section"
            or query.label != member.label
            or query.chapter != member.chapter_scope.value
            or query.part != member.part_scope.value
            or observation.lookup.candidate_unit_ids != (binding.payload_source_unit_id,)
            or observation.lookup.lookup_status != "unique"
            or observation.lookup.body_lookup_status != "unique"
            or observation.lookup.payload_basis != "body_inventory"
            or observation.lookup.binding != binding
        ):
            raise ValueError("compiled source payload correspondence does not join member")
        if (
            observation.formula_source_artifact_id != self.request.profile.source_artifact_id
            or observation.formula_source_revision_id != occurrence.source_revision_id
            or observation.formula_manifestation_id != occurrence.manifestation_id
            or observation.formula_occurrence_id != occurrence.physical_occurrence_id
            or binding.payload_expression_ref.expression.work
            != finland_sid_to_work_ref(self.request.profile.source_artifact_id)
        ):
            raise ValueError("compiled source payload correspondence does not join formula")
        if (
            binding.payload_subtree_digest is None
            or binding.payload_subtree_digest != observation.payload_expression_digest
            or observation.native_source_digest.digest_algorithm != "sha256"
            or f"sha256:{observation.native_source_digest.digest}" != occurrence.source_revision_id
            or observation.payload_expression_digest.digest_algorithm != "sha256"
        ):
            raise ValueError("compiled source digest correspondence is not exact")
        _require_sha256(
            occurrence.physical_occurrence_id,
            "formula physical occurrence id",
        )
        _require_sha256(
            self.formula_account.source_witness_record_leaf_hash,
            "formula selected witness root",
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCompiledExactSectionReplaceConstruction:
    """Existing exact-section Replace value and its detached value roots."""

    affected_work_id: str
    target: NodeTarget
    payload: IRNode
    payload_value_root: str
    replace_value: Replace
    replace_action_root: str

    def __post_init__(self) -> None:
        _require_bounded_text(self.affected_work_id, "construction affected work", 80)
        if type(self.target) is not NodeTarget:
            raise TypeError("compiled construction target must be exactly NodeTarget")
        if not _is_exact_section_address(self.target.address):
            raise ValueError("compiled construction target must identify one section node")
        if type(self.payload) is not IRNode:
            raise TypeError("compiled construction payload must be exactly IRNode")
        if self.payload.kind is not IRNodeKind.SECTION:
            raise ValueError("compiled construction payload must be a section")
        if self.payload.label != self.target.address.path[-1][1]:
            raise ValueError("compiled construction member and payload labels differ")
        _require_sha256(self.payload_value_root, "construction payload value root")
        if self.payload_value_root != _member_effect._payload_value_root(self.payload):
            raise ValueError("compiled construction payload value root is stale")
        if type(self.replace_value) is not Replace:
            raise TypeError("compiled construction action must be exactly Replace")
        if (
            self.replace_value.kind is not IntentKind.REPLACE
            or type(self.replace_value.target) is not NodeTarget
            or self.replace_value.target != self.target
            or not _payload_values_join(
                self.replace_value.payload,
                self.payload,
                expected_root=self.payload_value_root,
            )
            or self.replace_value.contract != _exact_section_contract()
        ):
            raise ValueError("compiled construction carries a forged Replace join")
        _require_sha256(self.replace_action_root, "construction Replace action root")
        expected_action_root = _member_effect._replace_action_root(
            intent=self.replace_value,
            payload_value_root=self.payload_value_root,
        )
        if self.replace_action_root != expected_action_root:
            raise ValueError("compiled construction Replace action root is stale")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCompiledExactSectionReplaceSourceClaims:
    """Field-specific source claims and exact non-results for this profile."""

    temporal: FinlandCompiledSourceTemporalStatus
    applicability: FinlandCompiledApplicabilityStatus
    lineage: FinlandCompiledLineageStatus
    contextual_binding_need: FinlandCompiledContextualBindingNeed

    def __post_init__(self) -> None:
        if self.temporal is not FinlandCompiledSourceTemporalStatus.NOT_COMPUTED:
            raise ValueError("compiled source temporal status must be NOT_COMPUTED")
        if self.applicability is not FinlandCompiledApplicabilityStatus.NOT_COMPUTED:
            raise ValueError("compiled applicability status must be NOT_COMPUTED")
        if self.lineage is not FinlandCompiledLineageStatus.NOT_ASSERTED:
            raise ValueError("compiled lineage status must be NOT_ASSERTED")
        if self.contextual_binding_need is not FinlandCompiledContextualBindingNeed.NOT_REQUIRED:
            raise ValueError("compiled contextual binding need must be NOT_REQUIRED")


def _occurrence_preimage(
    *,
    source: FinlandCompiledExactSectionReplaceSource,
) -> dict[str, JsonValue]:
    occurrence = source.formula_account.occurrence
    witness_root = source.formula_account.source_witness_record_leaf_hash
    if occurrence is None or witness_root is None:
        raise ValueError("compiled occurrence source is not positive")
    profile = source.request.profile
    return {
        "schema": "lawvm.fi.compiled_exact_section_replace_occurrence.v1",
        "profile": {
            "compiled_profile_id": _COMPILED_PROFILE_ID,
            "jurisdiction": _JURISDICTION,
            "source_extraction_profile_id": profile.extraction_profile_id,
            "source_construction_family": profile.construction_family,
            "source_occurrence_discriminator": profile.occurrence_discriminator,
        },
        "affecting_work_id": source.request.affecting_work_id,
        "affected_work_id": source.request.affected_work_id,
        "formula_physical_occurrence_id": occurrence.physical_occurrence_id,
        "source_witness_record_leaf_hash": witness_root,
        "source_member": _intrinsic_member_projection(source.member),
        "source_coordinate": _coordinate_projection(source.coordinate),
        "payload_correspondence": _binding_projection(source.payload_binding_observation.binding),
    }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCompiledExactSectionReplaceOccurrence:
    """One intrinsic source occurrence joined to one existing Replace value."""

    source: FinlandCompiledExactSectionReplaceSource
    construction: FinlandCompiledExactSectionReplaceConstruction
    source_claims: FinlandCompiledExactSectionReplaceSourceClaims
    occurrence_id: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.source) is not FinlandCompiledExactSectionReplaceSource:
            raise TypeError("compiled occurrence source must be exactly typed")
        if type(self.construction) is not FinlandCompiledExactSectionReplaceConstruction:
            raise TypeError("compiled occurrence construction must be exactly typed")
        if type(self.source_claims) is not FinlandCompiledExactSectionReplaceSourceClaims:
            raise TypeError("compiled occurrence source claims must be exactly typed")
        if self.construction.affected_work_id != self.source.request.affected_work_id:
            raise ValueError("compiled occurrence affected work does not join request")
        label = self.source.member.label
        target = self.construction.target.address
        if (
            target.path[-1][1] != label
            or self.construction.payload.label != label
        ):
            raise ValueError("compiled occurrence member, target, and payload do not join")
        object.__setattr__(
            self,
            "occurrence_id",
            leaf_hash(_OCCURRENCE_DOMAIN, _occurrence_preimage(source=self.source)),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCompiledMemberSourceRelation:
    """One declared member's exact effect, lookup, and integrity relation."""

    source_order: int
    member_effect: FinlandAmendmentMemberEffect
    lookup_attempt: FinlandMemberPayloadLookupAttempt
    invalid_input_commitments: tuple[FinlandMemberInvalidInputCommitment, ...]

    def __post_init__(self) -> None:
        if type(self.source_order) is not int or self.source_order < 0:
            raise ValueError("compiled member source order must be non-negative")
        if type(self.member_effect) is not FinlandAmendmentMemberEffect:
            raise TypeError("compiled member effect must be exactly typed")
        if type(self.lookup_attempt) is not FinlandMemberPayloadLookupAttempt:
            raise TypeError("compiled member lookup attempt must be exactly typed")
        if self.lookup_attempt.source_order != self.source_order:
            raise ValueError("compiled member lookup source order does not join")
        member_reference = self.member_effect.member_reference
        if member_reference is not None and member_reference.source_order != self.source_order:
            raise ValueError("compiled member reference source order does not join")
        if (
            self.lookup_attempt.member_label != self.member_effect.label
            and self.member_effect.disposition is not FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        ):
            raise ValueError("compiled member lookup label does not join effect")
        if type(self.invalid_input_commitments) is not tuple:
            raise TypeError("compiled member integrity commitments must be a tuple")
        if any(
            type(commitment) is not FinlandMemberInvalidInputCommitment for commitment in self.invalid_input_commitments
        ):
            raise TypeError("compiled member integrity commitment is not typed")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CompiledExactSectionReplace:
    """Positive declared-member terminal with exactly one occurrence."""

    source_relation: FinlandCompiledMemberSourceRelation
    occurrence: FinlandCompiledExactSectionReplaceOccurrence

    def __post_init__(self) -> None:
        if type(self.source_relation) is not FinlandCompiledMemberSourceRelation:
            raise TypeError("positive terminal source relation must be exactly typed")
        if type(self.occurrence) is not FinlandCompiledExactSectionReplaceOccurrence:
            raise TypeError("positive terminal occurrence must be exactly typed")
        member = self.source_relation.member_effect
        attempt = self.source_relation.lookup_attempt
        if member.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED:
            raise ValueError("positive terminal requires an accepted member")
        if attempt.terminal is not FinlandMemberPayloadLookupTerminal.OBSERVED:
            raise ValueError("positive terminal requires an observed lookup attempt")
        if (
            attempt.member_reference != member.member_reference
            or attempt.payload_binding_observation != member.payload_binding_observation
            or attempt.payload_value_root != member.payload_value_root
            or not _payload_values_join(
                attempt.detached_payload,
                member.payload,
                expected_root=member.payload_value_root,
            )
            or member.member_reference != self.occurrence.source.member
            or member.coordinate_member != self.occurrence.source.coordinate
            or member.payload_binding_observation != self.occurrence.source.payload_binding_observation
            or member.payload_value_root != self.occurrence.construction.payload_value_root
            or not _payload_values_join(
                member.payload,
                self.occurrence.construction.payload,
                expected_root=member.payload_value_root,
            )
            or member.replace_intent is None
            or replace(member.replace_intent, target=self.occurrence.construction.target)
            != self.occurrence.construction.replace_value
        ):
            raise ValueError("positive terminal occurrence does not join member effect")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class NonPositiveMember:
    """Adapter-selected member terminal that cannot carry an occurrence."""

    source_relation: FinlandCompiledMemberSourceRelation
    disposition: FinlandAmendmentMemberDisposition

    def __post_init__(self) -> None:
        if type(self.source_relation) is not FinlandCompiledMemberSourceRelation:
            raise TypeError("non-positive terminal source relation must be exactly typed")
        if type(self.disposition) is not FinlandAmendmentMemberDisposition:
            raise TypeError("non-positive terminal disposition must be exactly typed")
        if self.disposition is FinlandAmendmentMemberDisposition.ACCEPTED:
            raise ValueError("accepted disposition cannot enter a non-positive terminal")


FinlandCompiledMemberTerminal = CompiledExactSectionReplace | NonPositiveMember


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ConservedUpstreamResidual:
    """One exact excess lookup or invalid-input unit retained in the account.

    ``unit_occurrence_index`` and derived ``residual_id`` are account-local
    multiplicity coordinates only.  Neither is a source occurrence ID,
    cross-run correspondence, deduplication key, legal or operation identity,
    or durable public identifier.
    """

    residual_kind: ConservedUpstreamResidualKind
    excess_lookup_attempt: FinlandMemberPayloadLookupAttempt | None
    invalid_input_commitment: FinlandMemberInvalidInputCommitment | None
    source_population_root: str
    unit_occurrence_index: int
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.residual_kind) is not ConservedUpstreamResidualKind:
            raise TypeError("upstream residual kind must be exactly typed")
        if self.residual_kind is ConservedUpstreamResidualKind.EXCESS_LOOKUP_ATTEMPT:
            if (
                type(self.excess_lookup_attempt) is not FinlandMemberPayloadLookupAttempt
                or self.excess_lookup_attempt.terminal is not FinlandMemberPayloadLookupTerminal.EXCESS
                or self.invalid_input_commitment is not None
            ):
                raise ValueError("excess residual must carry only one excess attempt")
        elif self.residual_kind is ConservedUpstreamResidualKind.INVALID_INPUT:
            if (
                type(self.invalid_input_commitment) is not FinlandMemberInvalidInputCommitment
                or self.excess_lookup_attempt is not None
            ):
                raise ValueError("invalid-input residual must carry only one commitment")
        _require_sha256(self.source_population_root, "residual source population root")
        if type(self.unit_occurrence_index) is not int or self.unit_occurrence_index < 0:
            raise ValueError("residual unit occurrence index must be non-negative")
        unit_root = (
            self.excess_lookup_attempt.attempt_root
            if self.excess_lookup_attempt is not None
            else self.invalid_input_commitment.commitment_root
            if self.invalid_input_commitment is not None
            else None
        )
        if unit_root is None:
            raise ValueError("upstream residual has no retained unit")
        object.__setattr__(
            self,
            "residual_id",
            leaf_hash(
                _UPSTREAM_RESIDUAL_DOMAIN,
                {
                    "source_population_root": self.source_population_root,
                    "residual_kind": self.residual_kind.value,
                    "unit_root": unit_root,
                    "unit_occurrence_index": self.unit_occurrence_index,
                },
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCompiledOccurrenceCoverage:
    """Cardinalities proving member and upstream-output conservation."""

    input_member_total: int
    member_terminal_total: int
    positive_terminal_total: int
    non_positive_terminal_total: int
    upstream_residual_input_total: int
    upstream_residual_terminal_total: int
    output_terminal_total: int

    def __post_init__(self) -> None:
        counts = (
            self.input_member_total,
            self.member_terminal_total,
            self.positive_terminal_total,
            self.non_positive_terminal_total,
            self.upstream_residual_input_total,
            self.upstream_residual_terminal_total,
            self.output_terminal_total,
        )
        if any(type(count) is not int or count < 0 for count in counts):
            raise ValueError("compiled occurrence coverage counts must be non-negative ints")
        if not 1 <= self.input_member_total <= _MAX_DECLARED_MEMBERS:
            raise ValueError("compiled occurrence member count is outside its bound")
        if self.member_terminal_total != self.input_member_total:
            raise ValueError("compiled occurrence member denominator is not conserved")
        if self.positive_terminal_total + self.non_positive_terminal_total != self.member_terminal_total:
            raise ValueError("compiled occurrence member terminals do not partition input")
        if self.upstream_residual_terminal_total != self.upstream_residual_input_total:
            raise ValueError("compiled occurrence upstream residuals are not conserved")
        if self.output_terminal_total != self.member_terminal_total + self.upstream_residual_terminal_total:
            raise ValueError("compiled occurrence output terminal count is not total")


def _terminal_source_order(terminal: FinlandCompiledMemberTerminal) -> int:
    if type(terminal) is CompiledExactSectionReplace:
        return terminal.source_relation.source_order
    if type(terminal) is NonPositiveMember:
        return terminal.source_relation.source_order
    raise TypeError("compiled member terminal is outside the closed algebra")


def _terminal_relation(
    terminal: FinlandCompiledMemberTerminal,
) -> FinlandCompiledMemberSourceRelation:
    if type(terminal) is CompiledExactSectionReplace:
        return terminal.source_relation
    if type(terminal) is NonPositiveMember:
        return terminal.source_relation
    raise TypeError("compiled member terminal is outside the closed algebra")


def _terminal_projection(
    terminal: FinlandCompiledMemberTerminal,
) -> dict[str, JsonValue]:
    relation = _terminal_relation(terminal)
    member = relation.member_effect
    attempt = relation.lookup_attempt
    common: dict[str, JsonValue] = {
        "source_order": relation.source_order,
        "label": member.label,
        "member_effect_root": member.effect_root,
        "member_identity": member.member_identity,
        "source_expression_member_root": member.source_expression_member_root,
        "coordinate_member_root": member.coordinate_member_root,
        "lookup_attempt_root": attempt.attempt_root,
        "lookup_terminal": attempt.terminal.value,
        "integrity_commitment_roots": sorted(
            commitment.commitment_root for commitment in relation.invalid_input_commitments
        ),
        "detail": member.detail,
    }
    if type(terminal) is CompiledExactSectionReplace:
        common["terminal"] = "compiled_exact_section_replace"
        common["disposition"] = FinlandAmendmentMemberDisposition.ACCEPTED.value
        common["occurrence_id"] = terminal.occurrence.occurrence_id
        common["replace_action_root"] = terminal.occurrence.construction.replace_action_root
        return common
    if type(terminal) is NonPositiveMember:
        common["terminal"] = "non_positive_member"
        common["disposition"] = terminal.disposition.value
        common["occurrence_id"] = None
        common["replace_action_root"] = None
        return common
    raise TypeError("compiled member terminal is outside the closed algebra")


def _lookup_attempt_projection(
    attempt: FinlandMemberPayloadLookupAttempt,
) -> dict[str, JsonValue]:
    if type(attempt) is not FinlandMemberPayloadLookupAttempt:
        raise TypeError("compiled account lookup attempt must be exactly typed")
    return {
        "source_order": attempt.source_order,
        "member_label": attempt.member_label,
        "terminal": attempt.terminal.value,
        "attempt_root": attempt.attempt_root,
        "member_root": (
            source_expression_member_root(attempt.member_reference) if attempt.member_reference is not None else None
        ),
        "payload_binding_observation_root": (
            attempt.payload_binding_observation.observation_root
            if attempt.payload_binding_observation is not None
            else None
        ),
        "payload_value_root": attempt.payload_value_root,
        "failure_root": attempt.failure.failure_root if attempt.failure is not None else None,
    }


def _invalid_input_projection(
    commitment: FinlandMemberInvalidInputCommitment,
) -> dict[str, JsonValue]:
    if type(commitment) is not FinlandMemberInvalidInputCommitment:
        raise TypeError("compiled account invalid-input commitment must be typed")
    return {
        "input_kind": commitment.input_kind.value,
        "failure_code": commitment.failure_code.value,
        "supplied_root": commitment.supplied_root,
        "recomputed_root": commitment.recomputed_root,
        "commitment_root": commitment.commitment_root,
    }


def _invalid_input_sort_key(
    commitment: FinlandMemberInvalidInputCommitment,
) -> tuple[str, str, str]:
    if type(commitment) is not FinlandMemberInvalidInputCommitment:
        raise TypeError("compiled account invalid-input commitment must be typed")
    return (
        commitment.input_kind.value,
        commitment.failure_code.value,
        commitment.commitment_root,
    )


def _residual_coordinate(
    residual: ConservedUpstreamResidual,
) -> _ResidualCoordinate:
    if type(residual) is not ConservedUpstreamResidual:
        raise TypeError("compiled upstream residual must be exactly typed")
    if residual.excess_lookup_attempt is not None:
        return _ResidualCoordinate(
            residual_kind=residual.residual_kind.value,
            source_order=residual.excess_lookup_attempt.source_order,
            unit_root=residual.excess_lookup_attempt.attempt_root,
            unit_occurrence_index=residual.unit_occurrence_index,
        )
    commitment = residual.invalid_input_commitment
    if commitment is None:
        raise ValueError("compiled upstream residual has no retained unit")
    return _ResidualCoordinate(
        residual_kind=residual.residual_kind.value,
        source_order=-1,
        unit_root=commitment.commitment_root,
        unit_occurrence_index=residual.unit_occurrence_index,
    )


def _residual_sort_key(
    residual: ConservedUpstreamResidual,
) -> _ResidualCoordinate:
    return _residual_coordinate(residual)


def _coverage_projection(
    coverage: FinlandCompiledOccurrenceCoverage,
) -> dict[str, JsonValue]:
    if type(coverage) is not FinlandCompiledOccurrenceCoverage:
        raise TypeError("compiled occurrence coverage must be exactly typed")
    return {
        "input_member_total": coverage.input_member_total,
        "member_terminal_total": coverage.member_terminal_total,
        "positive_terminal_total": coverage.positive_terminal_total,
        "non_positive_terminal_total": coverage.non_positive_terminal_total,
        "upstream_residual_input_total": coverage.upstream_residual_input_total,
        "upstream_residual_terminal_total": coverage.upstream_residual_terminal_total,
        "output_terminal_total": coverage.output_terminal_total,
    }


def _success_pairs(
    terminals: tuple[FinlandCompiledMemberTerminal, ...],
) -> list[tuple[str, str]]:
    pairs = sorted(
        (
            terminal.occurrence.occurrence_id,
            terminal.occurrence.construction.replace_action_root,
        )
        for terminal in terminals
        if type(terminal) is CompiledExactSectionReplace
    )
    occurrence_ids = [occurrence_id for occurrence_id, _action_root in pairs]
    for index in range(1, len(occurrence_ids)):
        previous = occurrence_ids[index - 1]
        current = occurrence_ids[index]
        if previous == current:
            raise FinlandCompiledOccurrenceIntrinsicCollision(
                "duplicate intrinsic source member cannot be repaired by an ordinal"
            )
    return pairs


def _expected_upstream_residuals(
    population: FinlandAmendmentMemberEffectPopulation,
) -> tuple[ConservedUpstreamResidual, ...]:
    account = population.payload_lookup_account
    occurrence_counts: dict[_ResidualCoordinate, int] = {}
    residuals: list[ConservedUpstreamResidual] = []
    for excess_attempt in sorted(
        account.attempts[account.expected_count :],
        key=lambda attempt: (attempt.source_order, attempt.attempt_root),
    ):
        unit_key = _ResidualCoordinate(
            residual_kind=ConservedUpstreamResidualKind.EXCESS_LOOKUP_ATTEMPT.value,
            source_order=excess_attempt.source_order,
            unit_root=excess_attempt.attempt_root,
            unit_occurrence_index=0,
        )
        unit_occurrence_index = occurrence_counts.get(unit_key, 0)
        occurrence_counts[unit_key] = unit_occurrence_index + 1
        residuals.append(
            ConservedUpstreamResidual(
                residual_kind=ConservedUpstreamResidualKind.EXCESS_LOOKUP_ATTEMPT,
                excess_lookup_attempt=excess_attempt,
                invalid_input_commitment=None,
                source_population_root=population.population_root,
                unit_occurrence_index=unit_occurrence_index,
            )
        )
    for invalid_commitment in sorted(
        population.invalid_input_commitments,
        key=_invalid_input_sort_key,
    ):
        unit_key = _ResidualCoordinate(
            residual_kind=ConservedUpstreamResidualKind.INVALID_INPUT.value,
            source_order=-1,
            unit_root=invalid_commitment.commitment_root,
            unit_occurrence_index=0,
        )
        unit_occurrence_index = occurrence_counts.get(unit_key, 0)
        occurrence_counts[unit_key] = unit_occurrence_index + 1
        residuals.append(
            ConservedUpstreamResidual(
                residual_kind=ConservedUpstreamResidualKind.INVALID_INPUT,
                excess_lookup_attempt=None,
                invalid_input_commitment=invalid_commitment,
                source_population_root=population.population_root,
                unit_occurrence_index=unit_occurrence_index,
            )
        )
    return tuple(sorted(residuals, key=_residual_sort_key))


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinlandCompiledExactSectionReplaceAccount:
    """Complete internal occurrence-or-terminal account for one population."""

    source_population: FinlandAmendmentMemberEffectPopulation
    member_terminals: tuple[FinlandCompiledMemberTerminal, ...]
    upstream_residuals: tuple[ConservedUpstreamResidual, ...]
    coverage: FinlandCompiledOccurrenceCoverage
    scope_base: IRNode | None = field(default=None, repr=False, compare=False)
    successful_population_root: str = field(init=False)
    account_root: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.source_population) is not FinlandAmendmentMemberEffectPopulation:
            raise TypeError("compiled account source population must be exactly typed")
        check_finland_amendment_member_effect_population(self.source_population)
        if type(self.member_terminals) is not tuple:
            raise TypeError("compiled account member terminals must be a tuple")
        if len(self.member_terminals) > _MAX_DECLARED_MEMBERS:
            raise ValueError("compiled account member terminals exceed the bound")
        if any(
            type(terminal) not in (CompiledExactSectionReplace, NonPositiveMember) for terminal in self.member_terminals
        ):
            raise TypeError("compiled account member terminal is outside the algebra")
        if type(self.upstream_residuals) is not tuple:
            raise TypeError("compiled account upstream residuals must be a tuple")
        if any(type(residual) is not ConservedUpstreamResidual for residual in self.upstream_residuals):
            raise TypeError("compiled account upstream residual is outside the algebra")
        if type(self.coverage) is not FinlandCompiledOccurrenceCoverage:
            raise TypeError("compiled account coverage must be exactly typed")

        ordered_terminals = sorted(self.member_terminals, key=_terminal_source_order)
        if [_terminal_source_order(terminal) for terminal in ordered_terminals] != list(
            range(len(self.source_population.members))
        ):
            raise ValueError("compiled account member terminal coordinates are not exact")
        invalid_roots = sorted(
            commitment.commitment_root for commitment in self.source_population.invalid_input_commitments
        )
        for terminal, member, attempt in zip(
            ordered_terminals,
            self.source_population.members,
            self.source_population.payload_lookup_account.attempts[: len(self.source_population.members)],
            strict=True,
        ):
            relation = _terminal_relation(terminal)
            if relation.member_effect != member or relation.lookup_attempt != attempt:
                raise ValueError("compiled account terminal does not join source population")
            if sorted(commitment.commitment_root for commitment in relation.invalid_input_commitments) != invalid_roots:
                raise ValueError("compiled account terminal lost integrity evidence")
            selected_disposition = _selected_non_positive_disposition(
                population=self.source_population,
                member=member,
                attempt=attempt,
            )
            if selected_disposition is None and _section_replace_address(member, self.scope_base) is None:
                selected_disposition = FinlandAmendmentMemberDisposition.UNAVAILABLE
            if selected_disposition is None:
                if type(terminal) is not CompiledExactSectionReplace:
                    raise ValueError("compiled account lost an eligible positive member")
                occurrence = terminal.occurrence
                if (
                    occurrence.source.request != self.source_population.request
                    or occurrence.source.formula_account != self.source_population.formula_account
                ):
                    raise ValueError("compiled occurrence does not join source population")
            elif type(terminal) is not NonPositiveMember or terminal.disposition is not selected_disposition:
                raise ValueError("compiled account member terminal selection is not exact")

        expected_residuals = _expected_upstream_residuals(self.source_population)
        supplied_residuals = tuple(sorted(self.upstream_residuals, key=_residual_sort_key))
        if supplied_residuals != expected_residuals:
            raise ValueError("compiled account upstream residual population is not exact")

        success_pairs = _success_pairs(self.member_terminals)
        positive_count = len(success_pairs)
        non_positive_count = len(self.member_terminals) - positive_count
        expected_coverage = FinlandCompiledOccurrenceCoverage(
            input_member_total=len(self.source_population.members),
            member_terminal_total=len(self.member_terminals),
            positive_terminal_total=positive_count,
            non_positive_terminal_total=non_positive_count,
            upstream_residual_input_total=len(expected_residuals),
            upstream_residual_terminal_total=len(self.upstream_residuals),
            output_terminal_total=(len(self.member_terminals) + len(self.upstream_residuals)),
        )
        if self.coverage != expected_coverage:
            raise ValueError("compiled account coverage does not match its population")
        successful_population_root = leaf_hash(
            _SUCCESS_POPULATION_DOMAIN,
            {
                "schema": ("lawvm.fi.compiled_exact_section_replace_success_population.v1"),
                "profile": _COMPILED_PROFILE_ID,
                "count": len(success_pairs),
                "occurrence_action_pairs": [
                    {
                        "occurrence_id": occurrence_id,
                        "replace_action_root": action_root,
                    }
                    for occurrence_id, action_root in success_pairs
                ],
            },
        )
        object.__setattr__(
            self,
            "successful_population_root",
            successful_population_root,
        )
        population = self.source_population
        ordered_residuals = sorted(self.upstream_residuals, key=_residual_sort_key)
        object.__setattr__(
            self,
            "account_root",
            leaf_hash(
                _ACCOUNT_DOMAIN,
                {
                    "schema": "lawvm.fi.compiled_exact_section_replace_account.v1",
                    "profile": _COMPILED_PROFILE_ID,
                    "producer": _PRODUCER_ID,
                    "source_population_root": population.population_root,
                    "formula_account_root": population.formula_account_root,
                    "source_expression_observation_root": (population.source_expression_observation_root),
                    "coordinate_observation_root": population.coordinate_observation_root,
                    "payload_lookup_account_root": (population.payload_lookup_account.account_root),
                    "successful_population_root": successful_population_root,
                    "member_terminals": [_terminal_projection(terminal) for terminal in ordered_terminals],
                    "lookup_attempts": [
                        _lookup_attempt_projection(attempt) for attempt in population.payload_lookup_account.attempts
                    ],
                    "invalid_input_commitments": [
                        _invalid_input_projection(commitment)
                        for commitment in sorted(
                            population.invalid_input_commitments,
                            key=_invalid_input_sort_key,
                        )
                    ],
                    "upstream_residuals": [
                        {
                            "residual_id": residual.residual_id,
                            "residual_kind": residual.residual_kind.value,
                            "source_order": (
                                residual.excess_lookup_attempt.source_order
                                if residual.excess_lookup_attempt is not None
                                else None
                            ),
                            "unit_occurrence_index": residual.unit_occurrence_index,
                            "unit_root": (
                                residual.excess_lookup_attempt.attempt_root
                                if residual.excess_lookup_attempt is not None
                                else residual.invalid_input_commitment.commitment_root
                                if residual.invalid_input_commitment is not None
                                else None
                            ),
                        }
                        for residual in ordered_residuals
                    ],
                    "coverage": _coverage_projection(self.coverage),
                },
            ),
        )


def _source_claims() -> FinlandCompiledExactSectionReplaceSourceClaims:
    return FinlandCompiledExactSectionReplaceSourceClaims(
        temporal=FinlandCompiledSourceTemporalStatus.NOT_COMPUTED,
        applicability=FinlandCompiledApplicabilityStatus.NOT_COMPUTED,
        lineage=FinlandCompiledLineageStatus.NOT_ASSERTED,
        contextual_binding_need=FinlandCompiledContextualBindingNeed.NOT_REQUIRED,
    )


def _formula_account_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del member, attempt, terminal
    formula_account = population.formula_account
    return (
        type(formula_account) is FinlandSourceFormulaOccurrenceAccount
        and not population.invalid_input_commitments
        and formula_account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
        and formula_account.occurrence is not None
        and formula_account.source_witness_record_leaf_hash is not None
    )


def _population_source_roots_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del member, attempt, terminal
    return (
        population.source_expression_observation_root is not None and population.coordinate_observation_root is not None
    )


def _member_identity_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del population, attempt, terminal
    return (
        member.disposition
        not in {
            FinlandAmendmentMemberDisposition.UNACCOUNTED,
            FinlandAmendmentMemberDisposition.CONTRADICTION,
        }
        and member.member_reference is not None
        and member.coordinate_member is not None
    )


def _lookup_cardinality_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del member, attempt, terminal
    lookup_account = population.payload_lookup_account
    return lookup_account.supplied_count <= lookup_account.expected_count


def _member_accepted_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del population, attempt, terminal
    return member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED


def _member_reference_shape_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del population, attempt, terminal
    member_reference = member.member_reference
    return type(member_reference) is SourceExpressionMemberReference and not member_reference.subreferences


def _member_scope_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del population, attempt, terminal
    member_reference = member.member_reference
    return (
        type(member_reference) is SourceExpressionMemberReference
        and member_reference.chapter_scope.kind is SourceExpressionScopeKind.UNSPECIFIED
        and member_reference.part_scope.kind is SourceExpressionScopeKind.UNSPECIFIED
    )


def _formula_source_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del member, attempt
    formula_account = population.formula_account
    if type(formula_account) is not FinlandSourceFormulaOccurrenceAccount:
        return False
    occurrence = formula_account.occurrence
    if occurrence is None or len(occurrence.source_evidence_refs) > _MAX_SOURCE_EVIDENCE_REFS:
        return False
    if terminal is None:
        return True
    if (
        type(terminal) is not CompiledExactSectionReplace
        or type(terminal.occurrence) is not FinlandCompiledExactSectionReplaceOccurrence
        or type(terminal.occurrence.source) is not FinlandCompiledExactSectionReplaceSource
    ):
        return False
    source = terminal.occurrence.source
    return source.request == population.request and source.formula_account == formula_account


def _member_coordinate_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del attempt
    member_reference = member.member_reference
    coordinate = member.coordinate_member
    expected_labels = population.request.source_expression_request.expected_labels
    if (
        type(member_reference) is not SourceExpressionMemberReference
        or type(coordinate) is not FinlandSourceCoordinateMember
        or member_reference.source_order != coordinate.source_order
        or member_reference.label != coordinate.label
        or member_reference.label != member.label
        or member_reference.source_order >= len(expected_labels)
        or expected_labels[member_reference.source_order] != member.label
        or not 1 <= len(coordinate.source_byte_span.segments) <= _MAX_SOURCE_BYTE_SEGMENTS
    ):
        return False
    if terminal is None:
        return True
    if (
        type(terminal) is not CompiledExactSectionReplace
        or type(terminal.occurrence) is not FinlandCompiledExactSectionReplaceOccurrence
        or type(terminal.occurrence.source) is not FinlandCompiledExactSectionReplaceSource
    ):
        return False
    source = terminal.occurrence.source
    return source.member == member_reference and source.coordinate == coordinate


def _member_attempt_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    member_reference = member.member_reference
    if (
        type(member_reference) is not SourceExpressionMemberReference
        or attempt.terminal is not FinlandMemberPayloadLookupTerminal.OBSERVED
        or member_reference.source_order != attempt.source_order
        or attempt.member_label != member.label
        or attempt.member_reference != member_reference
    ):
        return False
    if terminal is None:
        return True
    if type(terminal) is not CompiledExactSectionReplace:
        return False
    relation = terminal.source_relation
    return (
        type(relation) is FinlandCompiledMemberSourceRelation
        and relation.source_order == member_reference.source_order
        and relation.member_effect == member
        and relation.lookup_attempt == attempt
        and type(relation.invalid_input_commitments) is tuple
        and Counter(relation.invalid_input_commitments) == Counter(population.invalid_input_commitments)
    )


def _payload_binding_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    member_reference = member.member_reference
    observation = member.payload_binding_observation
    if (
        type(member_reference) is not SourceExpressionMemberReference
        or type(observation) is not FinlandMemberPayloadBindingObservation
        or attempt.payload_binding_observation != observation
    ):
        return False
    formula_account = population.formula_account
    if type(formula_account) is not FinlandSourceFormulaOccurrenceAccount or formula_account.occurrence is None:
        return False
    occurrence = formula_account.occurrence
    binding = observation.binding
    expected_target = LegalAddress(path=(("section", member.label),))
    query = observation.lookup.query
    if (
        type(binding) is not PayloadRealizationBinding
        or not 1 <= len(binding.proof_refs) <= _MAX_BINDING_PROOF_REFS
        or binding.binding_status is not PayloadRealizationBindingStatus.PROVED
        or binding.relation is not PayloadRealizationRelation.IDENTICAL_ADDRESS
        or observation.operation_address != expected_target
        or binding.legal_target != expected_target
        or binding.payload_source_address != expected_target
        or binding.payload_expression_ref.address != expected_target
        or query.unit_kind != "section"
        or query.label != member.label
        or query.chapter != member_reference.chapter_scope.value
        or query.part != member_reference.part_scope.value
        or observation.lookup.candidate_unit_ids != (binding.payload_source_unit_id,)
        or observation.lookup.lookup_status != "unique"
        or observation.lookup.body_lookup_status != "unique"
        or observation.lookup.payload_basis != "body_inventory"
        or observation.lookup.binding != binding
        or observation.formula_source_artifact_id != population.request.profile.source_artifact_id
        or observation.formula_source_revision_id != occurrence.source_revision_id
        or observation.formula_manifestation_id != occurrence.manifestation_id
        or observation.formula_occurrence_id != occurrence.physical_occurrence_id
        or binding.payload_expression_ref.expression.work
        != finland_sid_to_work_ref(population.request.profile.source_artifact_id)
        or binding.payload_subtree_digest is None
        or binding.payload_subtree_digest != observation.payload_expression_digest
        or observation.native_source_digest.digest_algorithm != "sha256"
        or f"sha256:{observation.native_source_digest.digest}" != occurrence.source_revision_id
        or observation.payload_expression_digest.digest_algorithm != "sha256"
    ):
        return False
    if terminal is None:
        return True
    if (
        type(terminal) is not CompiledExactSectionReplace
        or type(terminal.occurrence) is not FinlandCompiledExactSectionReplaceOccurrence
        or type(terminal.occurrence.source) is not FinlandCompiledExactSectionReplaceSource
    ):
        return False
    return terminal.occurrence.source.payload_binding_observation == observation


def _payload_value_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del population
    payload = member.payload
    payload_value_root = member.payload_value_root
    if (
        type(payload) is not IRNode
        or type(payload_value_root) is not str
        or payload.kind is not IRNodeKind.SECTION
        or payload.label != member.label
        or payload_value_root != _member_effect._payload_value_root(payload)
        or attempt.payload_value_root != payload_value_root
        or not _payload_values_join(
            attempt.detached_payload,
            payload,
            expected_root=payload_value_root,
        )
    ):
        return False
    if terminal is None:
        return True
    if (
        type(terminal) is not CompiledExactSectionReplace
        or type(terminal.occurrence) is not FinlandCompiledExactSectionReplaceOccurrence
        or type(terminal.occurrence.construction) is not FinlandCompiledExactSectionReplaceConstruction
    ):
        return False
    construction = terminal.occurrence.construction
    return construction.payload_value_root == payload_value_root and _payload_values_join(
        construction.payload,
        payload,
        expected_root=payload_value_root,
    )


def _replace_action_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del attempt
    payload = member.payload
    payload_value_root = member.payload_value_root
    replace_value = member.replace_intent
    replace_action_root = member.replace_action_root
    expected_target = LegalAddress(path=(("section", member.label),))
    if (
        type(payload) is not IRNode
        or type(payload_value_root) is not str
        or type(replace_value) is not Replace
        or type(replace_action_root) is not str
        or replace_value.kind is not IntentKind.REPLACE
        or type(replace_value.target) is not NodeTarget
        or replace_value.target.address != expected_target
        or not _payload_values_join(
            replace_value.payload,
            payload,
            expected_root=payload_value_root,
        )
        or replace_value.contract != _exact_section_contract()
        or replace_action_root
        != _member_effect._replace_action_root(
            intent=replace_value,
            payload_value_root=payload_value_root,
        )
    ):
        return False
    if terminal is None:
        return True
    if (
        type(terminal) is not CompiledExactSectionReplace
        or type(terminal.occurrence) is not FinlandCompiledExactSectionReplaceOccurrence
        or type(terminal.occurrence.construction) is not FinlandCompiledExactSectionReplaceConstruction
        or type(terminal.occurrence.source) is not FinlandCompiledExactSectionReplaceSource
    ):
        return False
    occurrence = terminal.occurrence
    construction = occurrence.construction
    return (
        construction.affected_work_id == population.request.affected_work_id
        and construction.replace_value == replace(replace_value, target=construction.target)
        and occurrence.source.payload_binding_observation.operation_address == expected_target
        and occurrence.source.payload_binding_observation.binding.legal_target == expected_target
    )


def _source_claims_relation_holds(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    del population, member, attempt
    if terminal is None:
        return True
    if (
        type(terminal) is not CompiledExactSectionReplace
        or type(terminal.occurrence) is not FinlandCompiledExactSectionReplaceOccurrence
    ):
        return False
    claims = terminal.occurrence.source_claims
    return (
        type(claims) is FinlandCompiledExactSectionReplaceSourceClaims
        and claims.temporal is FinlandCompiledSourceTemporalStatus.NOT_COMPUTED
        and claims.applicability is FinlandCompiledApplicabilityStatus.NOT_COMPUTED
        and claims.lineage is FinlandCompiledLineageStatus.NOT_ASSERTED
        and claims.contextual_binding_need is FinlandCompiledContextualBindingNeed.NOT_REQUIRED
    )


def _compiled_positive_relation_holds(
    relation: _CompiledPositiveRelation,
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None,
) -> bool:
    predicates = {
        _CompiledPositiveRelation.FORMULA_ACCOUNT: _formula_account_relation_holds,
        _CompiledPositiveRelation.POPULATION_SOURCE_ROOTS: _population_source_roots_relation_holds,
        _CompiledPositiveRelation.MEMBER_IDENTITY: _member_identity_relation_holds,
        _CompiledPositiveRelation.LOOKUP_CARDINALITY: _lookup_cardinality_relation_holds,
        _CompiledPositiveRelation.MEMBER_ACCEPTED: _member_accepted_relation_holds,
        _CompiledPositiveRelation.MEMBER_REFERENCE_SHAPE: _member_reference_shape_relation_holds,
        _CompiledPositiveRelation.MEMBER_SCOPE: _member_scope_relation_holds,
        _CompiledPositiveRelation.FORMULA_SOURCE: _formula_source_relation_holds,
        _CompiledPositiveRelation.MEMBER_COORDINATE: _member_coordinate_relation_holds,
        _CompiledPositiveRelation.MEMBER_ATTEMPT: _member_attempt_relation_holds,
        _CompiledPositiveRelation.PAYLOAD_BINDING: _payload_binding_relation_holds,
        _CompiledPositiveRelation.PAYLOAD_VALUE: _payload_value_relation_holds,
        _CompiledPositiveRelation.REPLACE_ACTION: _replace_action_relation_holds,
        _CompiledPositiveRelation.SOURCE_CLAIMS: _source_claims_relation_holds,
    }
    return predicates[relation](
        population=population,
        member=member,
        attempt=attempt,
        terminal=terminal,
    )


def _accepted_row_positive_relation_results(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    terminal: CompiledExactSectionReplace | None = None,
) -> tuple[_CompiledPositiveRelationResult, ...]:
    """Evaluate the producer copy of every checker-owned relation by name."""

    results: list[_CompiledPositiveRelationResult] = []
    applicable = True
    for relation in _CompiledPositiveRelation:
        holds = not applicable or _compiled_positive_relation_holds(
            relation,
            population=population,
            member=member,
            attempt=attempt,
            terminal=terminal,
        )
        results.append(_CompiledPositiveRelationResult(relation=relation, holds=holds))
        applicable = applicable and holds
    return tuple(results)


def _accepted_row_has_closed_positive_shape(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
) -> bool:
    """Return true only when every named producer relation closes."""

    return all(
        result.holds
        for result in _accepted_row_positive_relation_results(
            population=population,
            member=member,
            attempt=attempt,
        )
    )


def _relation_failure_disposition(
    relation: _CompiledPositiveRelation,
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
) -> FinlandAmendmentMemberDisposition:
    if relation is _CompiledPositiveRelation.FORMULA_ACCOUNT:
        formula_account = population.formula_account
        if formula_account is None or population.invalid_input_commitments:
            return FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        return FinlandAmendmentMemberDisposition.UNAVAILABLE
    if relation is _CompiledPositiveRelation.POPULATION_SOURCE_ROOTS:
        return FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
    if relation is _CompiledPositiveRelation.MEMBER_IDENTITY:
        if member.disposition in {
            FinlandAmendmentMemberDisposition.UNACCOUNTED,
            FinlandAmendmentMemberDisposition.CONTRADICTION,
        }:
            return member.disposition
        if member.member_reference is None:
            return FinlandAmendmentMemberDisposition.UNACCOUNTED
        return FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
    if relation is _CompiledPositiveRelation.LOOKUP_CARDINALITY:
        return FinlandAmendmentMemberDisposition.CONTRADICTION
    if relation is _CompiledPositiveRelation.MEMBER_ACCEPTED:
        return member.disposition
    if relation is _CompiledPositiveRelation.MEMBER_REFERENCE_SHAPE:
        return FinlandAmendmentMemberDisposition.UNSUPPORTED
    if relation is _CompiledPositiveRelation.MEMBER_SCOPE:
        return FinlandAmendmentMemberDisposition.AMBIGUOUS
    if relation is _CompiledPositiveRelation.MEMBER_ATTEMPT:
        if attempt.terminal in {
            FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
            FinlandMemberPayloadLookupTerminal.PAYLOAD_LOOKUP_FAILURE,
            FinlandMemberPayloadLookupTerminal.MISSING,
        }:
            return FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
        if attempt.terminal is FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE:
            failure = attempt.failure
            if failure is not None and failure.exception_type in {
                "PayloadValueUnavailable",
                "PayloadValueClosureResidual",
            }:
                return FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_UNAVAILABLE
    return FinlandAmendmentMemberDisposition.CONTRADICTION


def _selected_non_positive_disposition(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
) -> FinlandAmendmentMemberDisposition | None:
    """Select the packet-defined terminal from primitives; ``None`` is positive.

    The producer-ordered global precedence is: invalid input or absent formula;
    valid but non-verified formula; verified-formula source/coordinate-root
    integrity; missing member/coordinate join; identity contradiction; and
    excess lookup count. Existing member disposition, accepted source-shape
    exclusions, lookup terminal, and positive-shape closure follow that global
    ladder.
    """

    for result in _accepted_row_positive_relation_results(
        population=population,
        member=member,
        attempt=attempt,
    ):
        if not result.holds:
            return _relation_failure_disposition(
                result.relation,
                population=population,
                member=member,
                attempt=attempt,
            )
    return None


def _section_replace_address(
    member: FinlandAmendmentMemberEffect, scope_base: IRNode | None,
) -> LegalAddress | None:
    observation = member.payload_binding_observation
    if observation is None:
        raise ValueError("accepted member lacks its bare source selector")
    return checked_whole_section_replace_address(observation.operation_address, scope_base)


def _compile_positive_terminal(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    relation: FinlandCompiledMemberSourceRelation,
    address: LegalAddress,
) -> CompiledExactSectionReplace:
    member = relation.member_effect
    if member.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED:
        raise ValueError("positive compilation requires an accepted member")
    formula_account = population.formula_account
    member_reference = member.member_reference
    coordinate_member = member.coordinate_member
    binding_observation = member.payload_binding_observation
    payload = member.payload
    payload_value_root = member.payload_value_root
    replace_value = member.replace_intent
    replace_action_root = member.replace_action_root
    if (
        formula_account is None
        or member_reference is None
        or coordinate_member is None
        or binding_observation is None
        or payload is None
        or payload_value_root is None
        or replace_value is None
        or replace_action_root is None
    ):
        raise ValueError("accepted member lacks a required positive field")
    replace_target = replace_value.target
    if type(replace_target) is not NodeTarget:
        raise TypeError("accepted member Replace target must be exactly NodeTarget")
    if address != replace_target.address:
        replace_target = NodeTarget(address=address)
        replace_value = replace(replace_value, target=replace_target)
        replace_action_root = _member_effect._replace_action_root(
            intent=replace_value, payload_value_root=payload_value_root,
        )
    source = FinlandCompiledExactSectionReplaceSource(
        request=population.request,
        formula_account=formula_account,
        member=member_reference,
        coordinate=coordinate_member,
        payload_binding_observation=binding_observation,
    )
    construction = FinlandCompiledExactSectionReplaceConstruction(
        affected_work_id=population.request.affected_work_id,
        target=replace_target,
        payload=payload,
        payload_value_root=payload_value_root,
        replace_value=replace_value,
        replace_action_root=replace_action_root,
    )
    occurrence = FinlandCompiledExactSectionReplaceOccurrence(
        source=source,
        construction=construction,
        source_claims=_source_claims(),
    )
    return CompiledExactSectionReplace(
        source_relation=relation,
        occurrence=occurrence,
    )


def adapt_finland_amendment_member_effect_population(
    *,
    checked_population: FinlandAmendmentMemberEffectPopulation,
    scope_base: IRNode | None = None,
) -> FinlandCompiledExactSectionReplaceAccount:
    """Map every checked member and upstream residual to one closed terminal."""

    if type(checked_population) is not FinlandAmendmentMemberEffectPopulation:
        raise TypeError("adapter input must be exactly FinlandAmendmentMemberEffectPopulation")
    check_finland_amendment_member_effect_population(checked_population)
    member_count = len(checked_population.members)
    expected_attempts = checked_population.payload_lookup_account.attempts[:member_count]
    terminals: list[FinlandCompiledMemberTerminal] = []
    scope_base_used = False
    for source_order, (member, attempt) in enumerate(zip(checked_population.members, expected_attempts, strict=True)):
        relation = FinlandCompiledMemberSourceRelation(
            source_order=source_order,
            member_effect=member,
            lookup_attempt=attempt,
            invalid_input_commitments=checked_population.invalid_input_commitments,
        )
        selected_disposition = _selected_non_positive_disposition(
            population=checked_population,
            member=member,
            attempt=attempt,
        )
        if selected_disposition is None:
            address = _section_replace_address(member, scope_base)
            scope_base_used |= address is None or len(address.path) == 2
            if address is not None:
                terminals.append(
                    _compile_positive_terminal(
                        population=checked_population,
                        relation=relation,
                        address=address,
                    )
                )
                continue
            selected_disposition = FinlandAmendmentMemberDisposition.UNAVAILABLE
        terminals.append(
            NonPositiveMember(
                source_relation=relation,
                disposition=selected_disposition,
            )
        )
    upstream_residuals = _expected_upstream_residuals(checked_population)
    positive_count = sum(type(terminal) is CompiledExactSectionReplace for terminal in terminals)
    coverage = FinlandCompiledOccurrenceCoverage(
        input_member_total=member_count,
        member_terminal_total=len(terminals),
        positive_terminal_total=positive_count,
        non_positive_terminal_total=len(terminals) - positive_count,
        upstream_residual_input_total=len(upstream_residuals),
        upstream_residual_terminal_total=len(upstream_residuals),
        output_terminal_total=len(terminals) + len(upstream_residuals),
    )
    return FinlandCompiledExactSectionReplaceAccount(
        source_population=checked_population,
        member_terminals=tuple(terminals),
        upstream_residuals=upstream_residuals,
        coverage=coverage,
        scope_base=scope_base if scope_base_used else None,
    )
