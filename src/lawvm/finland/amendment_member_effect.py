"""Finland-local member-effect population for one whole-section formula.

This owner fans one producer-validated formula account into two seeded
source members.  It proposes correspondence and a static pre-prestate
``CanonicalIntent.Replace`` body.  It does not admit, apply, or authorize.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from typing import cast

from lawvm.core.canonical_intent import (
    CoverageMode,
    ExecutionContract,
    IntentKind,
    NodeTarget,
    Replace,
    _IRNodeLike,
)
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.occupancy import OccupancyPolicy
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionMemberReference,
    SourceExpressionPopulation,
)
from lawvm.finland.source_coordinate_provenance import (
    FinlandSourceCoordinateMember,
    FinlandSourceCoordinateObservation,
    FinlandSourceCoordinateStatus,
)
from lawvm.finland.source_formula_carriage import (
    FINLAND_SOURCE_FORMULA_LABELS,
    FinlandSourceFormulaOccurrenceRequest,
    validate_finland_source_formula_occurrence_request,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    FinlandSourceFormulaOccurrenceAccount,
    FinlandSourceOccurrenceError,
    extract_xml_physical_spans,
)
from lawvm.substrate.roots import leaf_hash


SEEDED_MEMBER_LABELS = FINLAND_SOURCE_FORMULA_LABELS


@dataclass(frozen=True, slots=True)
class FinlandMemberEffectCompileInputs:
    """Detached inputs for proposing the member-effect population at lowering."""

    request: FinlandSourceFormulaOccurrenceRequest
    formula_account: FinlandSourceFormulaOccurrenceAccount
    source_expression_population: SourceExpressionPopulation | None
    coordinate_observation: FinlandSourceCoordinateObservation | None


def member_effect_compile_inputs_from_formula_products(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    formula_account: FinlandSourceFormulaOccurrenceAccount,
    source_expression_population: SourceExpressionPopulation | None,
    raw_bytes: bytes | None,
    source_witness: object | None,
    selection: object | None,
    parser_evidence: object | None,
) -> FinlandMemberEffectCompileInputs:
    """Rebuild the existing coordinate observation from Packet 1 products."""

    from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
    from lawvm.finland.johtolause.api import ClauseParserEvidenceTape
    from lawvm.finland.metadata import FinlandOperativeClauseSelection
    from lawvm.finland.source_coordinate_provenance import (
        build_finland_source_coordinate_provenance,
    )

    coordinate_observation = None
    if (
        type(raw_bytes) is bytes
        and type(source_witness) is SourceWitnessRecord
        and type(selection) is FinlandOperativeClauseSelection
        and type(parser_evidence) is ClauseParserEvidenceTape
        and type(source_expression_population) is SourceExpressionPopulation
    ):
        coordinate_observation = build_finland_source_coordinate_provenance(
            raw_bytes=raw_bytes,
            statute_id=request.profile.source_artifact_id,
            source_witness=source_witness,
            selection=selection,
            parser_evidence=parser_evidence,
            source_expression_population=source_expression_population,
        )
    return FinlandMemberEffectCompileInputs(
        request=request,
        formula_account=formula_account,
        source_expression_population=source_expression_population,
        coordinate_observation=coordinate_observation,
    )
_IDENTITY_DOMAIN = "fi.amendment_member_identity.v1"
_CORRESPONDENCE_DOMAIN = "fi.amendment_member_payload_correspondence.v1"
_EFFECT_DOMAIN = "fi.amendment_member_effect.v1"
_POPULATION_DOMAIN = "fi.amendment_member_effect_population.v1"


class FinlandAmendmentMemberDisposition(StrEnum):
    """One terminal for one seeded amendment member."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"
    UNSUPPORTED = "unsupported"
    AMBIGUOUS = "ambiguous"
    UNAVAILABLE = "unavailable"
    UNACCOUNTED = "unaccounted"
    CONTRADICTION = "contradiction"
    INTEGRITY_VIOLATION = "integrity_violation"
    MEMBER_PAYLOAD_IR_CORRESPONDENCE_UNAVAILABLE = (
        "member_payload_ir_correspondence_unavailable"
    )


def _require_hash(value: object, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _static_replace_contract() -> ExecutionContract:
    return ExecutionContract(
        occupancy=OccupancyPolicy.same_slot_replace(),
        coverage=CoverageMode.EXACT,
    )


def _member_identity_digest(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    label: str,
    byte_span: tuple[int, int] | None,
    quote_hash: str | None,
    formula_account_root: str,
    member_reference: SourceExpressionMemberReference | None,
) -> str:
    return leaf_hash(
        _IDENTITY_DOMAIN,
        {
            "affecting_work_id": request.affecting_work_id,
            "affected_work_id": request.affected_work_id,
            "label": label,
            "byte_span": list(byte_span) if byte_span is not None else None,
            "quote_hash": quote_hash,
            "formula_account_root": formula_account_root,
            "member_label": (
                None if member_reference is None else member_reference.label
            ),
            "member_source_order": (
                None if member_reference is None else member_reference.source_order
            ),
            "chapter_scope": (
                None
                if member_reference is None
                else member_reference.chapter_scope.value
            ),
            "part_scope": (
                None if member_reference is None else member_reference.part_scope.value
            ),
        },
    )


@dataclass(frozen=True, slots=True)
class FinlandMemberPayloadCorrespondence:
    """Producer-owned source-coordinate to normalized IR commitment."""

    source_artifact_id: str
    source_revision_id: str
    payload_source_path: tuple[tuple[str, str], ...]
    semantic_ir_path: tuple[tuple[str, str], ...]
    semantic_ir_hash: str
    producer_rule_id: str
    correspondence_root: str = field(init=False)

    def __post_init__(self) -> None:
        _require_hash(self.source_revision_id, "source_revision_id")
        _require_hash(self.semantic_ir_hash, "semantic_ir_hash")
        if type(self.source_artifact_id) is not str or not self.source_artifact_id:
            raise ValueError("source_artifact_id must be non-empty text")
        if type(self.producer_rule_id) is not str or not self.producer_rule_id:
            raise ValueError("producer_rule_id must be non-empty text")
        object.__setattr__(
            self,
            "correspondence_root",
            leaf_hash(
                _CORRESPONDENCE_DOMAIN,
                {
                    "source_artifact_id": self.source_artifact_id,
                    "source_revision_id": self.source_revision_id,
                    "payload_source_path": [list(step) for step in self.payload_source_path],
                    "semantic_ir_path": [list(step) for step in self.semantic_ir_path],
                    "semantic_ir_hash": self.semantic_ir_hash,
                    "producer_rule_id": self.producer_rule_id,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandAmendmentMemberEffect:
    """One seeded member's identity, correspondence, and action terminal."""

    label: str
    member_identity: str
    source_byte_span: tuple[int, int] | None
    quote_hash: str | None
    member_reference: SourceExpressionMemberReference | None
    correspondence: FinlandMemberPayloadCorrespondence | None
    action: Replace | None
    disposition: FinlandAmendmentMemberDisposition
    detail: str
    effect_root: str = field(init=False)

    def __post_init__(self) -> None:
        if self.label not in SEEDED_MEMBER_LABELS:
            raise ValueError("member label is outside the seeded two-member universe")
        _require_hash(self.member_identity, "member_identity")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("member detail must be non-empty text of at most 400 characters")
        if self.disposition is FinlandAmendmentMemberDisposition.ACCEPTED:
            if self.correspondence is None or self.action is None:
                raise ValueError("an accepted member requires correspondence and Replace")
            if self.action.kind is not IntentKind.REPLACE:
                raise ValueError("accepted member action must be CanonicalIntent.Replace")
        elif self.action is not None:
            raise ValueError("a residual member cannot carry a Replace body")
        object.__setattr__(
            self,
            "effect_root",
            leaf_hash(
                _EFFECT_DOMAIN,
                {
                    "label": self.label,
                    "member_identity": self.member_identity,
                    "source_byte_span": (
                        list(self.source_byte_span)
                        if self.source_byte_span is not None
                        else None
                    ),
                    "quote_hash": self.quote_hash,
                    "correspondence_root": (
                        None
                        if self.correspondence is None
                        else self.correspondence.correspondence_root
                    ),
                    "action_kind": None if self.action is None else self.action.kind.value,
                    "disposition": self.disposition.value,
                    "detail": self.detail,
                },
            ),
        )

    @property
    def authorizes_mutation(self) -> bool:
        return False


@dataclass(frozen=True, slots=True)
class FinlandAmendmentMemberEffectPopulation:
    """Total two-member account for one opted-in formula."""

    request: FinlandSourceFormulaOccurrenceRequest
    formula_account_root: str
    members: tuple[FinlandAmendmentMemberEffect, ...]
    coverage_total: int
    coverage_owned: int
    coverage_residual: int
    population_root: str = field(init=False)

    def __post_init__(self) -> None:
        validate_finland_source_formula_occurrence_request(self.request)
        _require_hash(self.formula_account_root, "formula_account_root")
        if type(self.members) is not tuple or len(self.members) != 2:
            raise ValueError("population must account for exactly two seeded members")
        labels = tuple(member.label for member in self.members)
        if labels != SEEDED_MEMBER_LABELS:
            raise ValueError("population members must be the seeded labels in source order")
        identities = tuple(member.member_identity for member in self.members)
        if len(set(identities)) != 2:
            raise ValueError("seeded members must remain identity-distinct")
        if self.coverage_total != 2:
            raise ValueError("population coverage total must be 2")
        if self.coverage_owned + self.coverage_residual != 2:
            raise ValueError("population coverage must partition the two seeded members")
        owned = sum(
            1
            for member in self.members
            if member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED
        )
        if owned != self.coverage_owned:
            raise ValueError("owned coverage must match accepted members")
        object.__setattr__(
            self,
            "population_root",
            leaf_hash(
                _POPULATION_DOMAIN,
                {
                    "formula_account_root": self.formula_account_root,
                    "member_effect_roots": [member.effect_root for member in self.members],
                    "coverage_total": self.coverage_total,
                    "coverage_owned": self.coverage_owned,
                    "coverage_residual": self.coverage_residual,
                },
            ),
        )

    @property
    def authorizes_mutation(self) -> bool:
        return False


def _terminal_member(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    label: str,
    formula_account_root: str,
    disposition: FinlandAmendmentMemberDisposition,
    detail: str,
    member_reference: SourceExpressionMemberReference | None = None,
    coordinate_member: FinlandSourceCoordinateMember | None = None,
) -> FinlandAmendmentMemberEffect:
    byte_span = None
    quote_hash = None
    if coordinate_member is not None:
        contiguous = coordinate_member.source_byte_span.contiguous
        byte_span = contiguous
        quote_hash = coordinate_member.quote_hash
    return FinlandAmendmentMemberEffect(
        label=label,
        member_identity=_member_identity_digest(
            request=request,
            label=label,
            byte_span=byte_span,
            quote_hash=quote_hash,
            formula_account_root=formula_account_root,
            member_reference=member_reference,
        ),
        source_byte_span=byte_span,
        quote_hash=quote_hash,
        member_reference=member_reference,
        correspondence=None,
        action=None,
        disposition=disposition,
        detail=detail[:400],
    )


def _a1_members(
    population: SourceExpressionPopulation | None,
) -> dict[str, SourceExpressionMemberReference]:
    if population is None or not population.expressions:
        return {}
    expression = population.expressions[0]
    return {member.label: member for member in expression.members}


def _coordinate_members(
    observation: FinlandSourceCoordinateObservation | None,
) -> dict[str, FinlandSourceCoordinateMember]:
    if (
        observation is None
        or observation.observation_status is not FinlandSourceCoordinateStatus.VERIFIED
        or observation.provenance is None
    ):
        return {}
    return {member.label: member for member in observation.provenance.members}


def _hash_digest(value: str) -> str:
    if value.startswith("sha256:"):
        return value
    return f"sha256:{value}"


def prove_finland_member_payload_correspondence(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    formula_account: FinlandSourceFormulaOccurrenceAccount,
    label: str,
    payload_node: IRNode | None,
    source_bytes: bytes | None,
) -> tuple[
    FinlandMemberPayloadCorrespondence | None,
    FinlandAmendmentMemberDisposition | None,
    str,
]:
    """Prove source-coordinate to payload-IR correspondence for one member.

    The payload IR must come from the existing amendment payload owner, not
    from a reverse resolved-operation read.  B is used only for the source
    revision identity, never as the payload witness.
    """

    if payload_node is None or type(payload_node) is not IRNode:
        return (
            None,
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_IR_CORRESPONDENCE_UNAVAILABLE,
            "member payload IR is unavailable",
        )
    if payload_node.kind is not IRNodeKind.SECTION or str(payload_node.label or "") != label:
        return (
            None,
            FinlandAmendmentMemberDisposition.CONTRADICTION,
            "payload IR node does not match the seeded member label",
        )
    digest = structural_subtree_hash(payload_node)
    if type(digest) is not str or not digest:
        return (
            None,
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_IR_CORRESPONDENCE_UNAVAILABLE,
            "payload IR subtree hash is unavailable",
        )
    if type(source_bytes) is not bytes:
        return (
            None,
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_IR_CORRESPONDENCE_UNAVAILABLE,
            "amendment source bytes are unavailable for payload coordinates",
        )
    try:
        spans = extract_xml_physical_spans(source_bytes, labels=(label,))
    except FinlandSourceOccurrenceError as error:
        return (
            None,
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_IR_CORRESPONDENCE_UNAVAILABLE,
            f"payload source coordinates withheld: {error}"[:400],
        )
    if not spans:
        return (
            None,
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_IR_CORRESPONDENCE_UNAVAILABLE,
            "no unique payload source span for the seeded member",
        )
    if len(spans) != 1:
        return (
            None,
            FinlandAmendmentMemberDisposition.AMBIGUOUS,
            "payload source span is ambiguous for the seeded member",
        )
    span = spans[0]
    occurrence = formula_account.occurrence
    if occurrence is None or not occurrence.source_revision_id:
        return (
            None,
            FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_IR_CORRESPONDENCE_UNAVAILABLE,
            "formula occurrence does not bind a source revision",
        )
    correspondence = FinlandMemberPayloadCorrespondence(
        source_artifact_id=request.profile.source_artifact_id,
        source_revision_id=occurrence.source_revision_id,
        payload_source_path=span.xml_path,
        semantic_ir_path=(("section", label),),
        semantic_ir_hash=_hash_digest(digest),
        producer_rule_id="fi.amendment_member_payload_ir_correspondence.v1",
    )
    return (correspondence, None, "member payload/IR correspondence proved")


def build_finland_amendment_member_effect_population(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    formula_account: FinlandSourceFormulaOccurrenceAccount,
    source_expression_population: SourceExpressionPopulation | None,
    coordinate_observation: FinlandSourceCoordinateObservation | None,
    payload_nodes: dict[str, IRNode] | None = None,
    source_bytes: bytes | None = None,
) -> FinlandAmendmentMemberEffectPopulation:
    """Propose the two-member effect population from detached producer facts."""

    validate_finland_source_formula_occurrence_request(request)
    if type(formula_account) is not FinlandSourceFormulaOccurrenceAccount:
        raise TypeError(
            "formula_account must be exactly FinlandSourceFormulaOccurrenceAccount"
        )
    formula_root = formula_account.evidence_root
    a1_by_label = _a1_members(source_expression_population)
    coord_by_label = _coordinate_members(coordinate_observation)
    nodes = payload_nodes or {}
    members: list[FinlandAmendmentMemberEffect] = []

    if formula_account.disposition is not FinlandPhysicalOccurrenceDisposition.VERIFIED:
        detail = (
            "upstream formula account is not verified; members are unavailable"
        )
        for label in SEEDED_MEMBER_LABELS:
            members.append(
                _terminal_member(
                    request=request,
                    label=label,
                    formula_account_root=formula_root,
                    disposition=FinlandAmendmentMemberDisposition.UNAVAILABLE,
                    detail=detail,
                    member_reference=a1_by_label.get(label),
                    coordinate_member=coord_by_label.get(label),
                )
            )
        return FinlandAmendmentMemberEffectPopulation(
            request=request,
            formula_account_root=formula_root,
            members=tuple(members),
            coverage_total=2,
            coverage_owned=0,
            coverage_residual=2,
        )

    identity_seen: dict[str, str] = {}
    for label in SEEDED_MEMBER_LABELS:
        member_reference = a1_by_label.get(label)
        coordinate_member = coord_by_label.get(label)
        if member_reference is None or coordinate_member is None:
            members.append(
                _terminal_member(
                    request=request,
                    label=label,
                    formula_account_root=formula_root,
                    disposition=FinlandAmendmentMemberDisposition.UNACCOUNTED,
                    detail="seeded member lacks a producer-owned source-member witness",
                    member_reference=member_reference,
                    coordinate_member=coordinate_member,
                )
            )
            continue
        identity = _member_identity_digest(
            request=request,
            label=label,
            byte_span=coordinate_member.source_byte_span.contiguous,
            quote_hash=coordinate_member.quote_hash,
            formula_account_root=formula_root,
            member_reference=member_reference,
        )
        prior = identity_seen.get(identity)
        if prior is not None:
            members.append(
                _terminal_member(
                    request=request,
                    label=label,
                    formula_account_root=formula_root,
                    disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
                    detail=(
                        "seeded member identity collides with another member "
                        f"at label {prior}"
                    ),
                    member_reference=member_reference,
                    coordinate_member=coordinate_member,
                )
            )
            continue
        identity_seen[identity] = label
        correspondence, residual, residual_detail = (
            prove_finland_member_payload_correspondence(
                request=request,
                formula_account=formula_account,
                label=label,
                payload_node=nodes.get(label),
                source_bytes=source_bytes,
            )
        )
        if correspondence is None or residual is not None:
            members.append(
                _terminal_member(
                    request=request,
                    label=label,
                    formula_account_root=formula_root,
                    disposition=(
                        residual
                        or FinlandAmendmentMemberDisposition
                        .MEMBER_PAYLOAD_IR_CORRESPONDENCE_UNAVAILABLE
                    ),
                    detail=residual_detail,
                    member_reference=member_reference,
                    coordinate_member=coordinate_member,
                )
            )
            continue
        accepted_payload = nodes[label]
        action = Replace(
            kind=IntentKind.REPLACE,
            target=NodeTarget(LegalAddress(path=(("section", label),))),
            payload=cast(_IRNodeLike, accepted_payload),
            contract=_static_replace_contract(),
        )
        members.append(
            FinlandAmendmentMemberEffect(
                label=label,
                member_identity=identity,
                source_byte_span=coordinate_member.source_byte_span.contiguous,
                quote_hash=coordinate_member.quote_hash,
                member_reference=member_reference,
                correspondence=correspondence,
                action=action,
                disposition=FinlandAmendmentMemberDisposition.ACCEPTED,
                detail="member effect accepted with static pre-prestate Replace",
            )
        )

    owned = sum(
        1
        for member in members
        if member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED
    )
    return FinlandAmendmentMemberEffectPopulation(
        request=request,
        formula_account_root=formula_root,
        members=tuple(members),
        coverage_total=2,
        coverage_owned=owned,
        coverage_residual=2 - owned,
    )
