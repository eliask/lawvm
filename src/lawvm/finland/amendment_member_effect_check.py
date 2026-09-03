"""Independent checker for a Finland member-effect population.

Reconstructs identity, binding observations, attrs-inclusive payload values,
Replace actions, coverage, and roots from detached facts.  It must not import
the population builder, incumbent lowerer, resolver, executor, timeline, PIT,
oracle, or parser.
"""

from lawvm.core.canonical_intent import (
    CoverageMode,
    ExecutionContract,
    IntentKind,
    NodeTarget,
    Replace,
)
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.occupancy import OccupancyPolicy
from lawvm.core.provenance import SourceAnchor
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.amendment_member_effect import (
    FinlandMemberInvalidInputCommitment,
    FinlandMemberInvalidInputKind,
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffectPopulation,
    FinlandMemberPayloadBindingObservation,
    FinlandMemberPayloadLookupAttempt,
    FinlandMemberPayloadLookupAccount,
    FinlandMemberPayloadLookupObservation,
    FinlandMemberPayloadLookupQuery,
    FinlandMemberPayloadLookupTerminal,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionMemberReference,
    SourceExpressionSubReference,
)
from lawvm.finland.source_coordinate_provenance import (
    FinlandSourceCoordinateCoverage,
    FinlandSourceCoordinateMember,
)
from lawvm.finland.payload_realization_binding import PayloadRealizationBinding
from lawvm.finland.exact_replace_idempotence import (
    FinlandExactReplaceEqualityRule,
    FinlandExactReplaceIdempotenceProposition,
    FinlandExactReplaceTargetKind,
)
from lawvm.finland.language import finland_sid_to_work_ref
from lawvm.finland.source_formula_carriage import (
    validate_finland_source_formula_occurrence_account,
    validate_finland_source_formula_occurrence_request,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    FinlandSourceCrosswalkObservation,
    FinlandSourceFormulaOccurrenceAccount,
    FinlandSourceRevisionPhysicalOccurrence,
    FinlandSourceStructuralAnchor,
)
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.canonical_json import JsonValue

_IDENTITY_DOMAIN = "fi.amendment_member_identity.v2"
_COORDINATE_MEMBER_DOMAIN = "fi.amendment_member_coordinate_member.v1"
_PAYLOAD_VALUE_DOMAIN = "fi.amendment_member_payload_value.v1"
_REPLACE_ACTION_DOMAIN = "fi.amendment_member_replace_action.v1"
_EFFECT_DOMAIN = "fi.amendment_member_effect.v4"
_POPULATION_DOMAIN = "fi.amendment_member_effect_population.v4"
_BINDING_OBSERVATION_DOMAIN = "fi.amendment_member_payload_binding_observation.v1"
_LOOKUP_ATTEMPT_DOMAIN = "fi.amendment_member_payload_lookup_attempt.v3"


def _address_projection(address: object) -> dict[str, JsonValue]:
    if type(address) is not LegalAddress:
        raise TypeError("binding address is not LegalAddress")
    return {
        "root": address.root,
        "path": [list(step) for step in address.path],
        "ordinals": [list(pair) for pair in address.ordinals],
        "special": address.special.value if address.special is not None else None,
    }


def _binding_projection(binding: PayloadRealizationBinding) -> dict[str, JsonValue]:
    if type(binding) is not PayloadRealizationBinding:
        raise TypeError("binding is not PayloadRealizationBinding")
    expression = binding.payload_expression_ref.expression
    work = expression.work
    digest = binding.payload_subtree_digest
    return {
        "effect_occurrence_id": binding.effect_occurrence_id,
        "legal_target": _address_projection(binding.legal_target),
        "payload_expression": {
            "language": expression.language.value,
            "jurisdiction": work.jurisdiction,
            "work_kind": work.work_kind,
            "local_id": work.local_id,
            "canonical_id": work.canonical_id,
            "address": _address_projection(binding.payload_expression_ref.address),
        },
        "payload_source_address": _address_projection(binding.payload_source_address),
        "payload_source_unit_id": binding.payload_source_unit_id,
        "relation": binding.relation.value,
        "binding_status": binding.binding_status.value,
        "payload_subtree_digest": (
            None if digest is None else {
                "digest_algorithm": digest.digest_algorithm,
                "digest": digest.digest,
            }
        ),
        "proof_refs": list(binding.proof_refs),
        "blocking_residual": binding.blocking_residual,
        "validator_rule_id": binding.validator_rule_id,
    }


def _lookup_projection(lookup: FinlandMemberPayloadLookupObservation) -> dict[str, JsonValue]:
    if type(lookup) is not FinlandMemberPayloadLookupObservation:
        raise TypeError("lookup observation is not typed")
    query = lookup.query
    if type(query) is not FinlandMemberPayloadLookupQuery:
        raise TypeError("lookup query is not FinlandMemberPayloadLookupQuery")
    return {
        "lookup_status": lookup.lookup_status,
        "body_lookup_status": lookup.body_lookup_status,
        "query": {
            "unit_kind": query.unit_kind,
            "label": query.label,
            "chapter": query.chapter,
            "part": query.part,
        },
        "candidate_unit_ids": list(lookup.candidate_unit_ids),
        "payload_basis": lookup.payload_basis,
        "payload_binding": _binding_projection(lookup.binding),
    }


def _payload_value_root(payload: IRNode) -> str:
    if type(payload) is not IRNode:
        raise TypeError("payload value is not IRNode")
    return leaf_hash(
        _PAYLOAD_VALUE_DOMAIN,
        {
            "attrs": "included_complete",
            "child_order": "document_order",
            "canonical_json_profile": "lawvm.canonical_json.v1",
            "tree": payload.to_jsonable_dict(),
        },
    )


def _payload_values_join(
    left: object,
    right: object,
    *,
    expected_root: str | None,
) -> bool:
    """Check exact payload species, canonical value equality, and both roots."""

    return (
        type(left) is IRNode
        and type(right) is IRNode
        and type(expected_root) is str
        and left.to_jsonable_dict() == right.to_jsonable_dict()
        and _payload_value_root(left) == expected_root
        and _payload_value_root(right) == expected_root
    )


def _occupancy_projection(policy: OccupancyPolicy) -> dict[str, JsonValue]:
    if type(policy) is not OccupancyPolicy:
        raise TypeError("occupancy policy is not OccupancyPolicy")
    return {
        "primary_expected_from": sorted(
            occupancy.value for occupancy in policy.primary_expected_from
        ),
        "allowed_from": sorted(occupancy.value for occupancy in policy.allowed_from),
        "result": policy.result.value,
    }


def _execution_contract_projection(contract: ExecutionContract) -> dict[str, JsonValue]:
    if type(contract) is not ExecutionContract:
        raise TypeError("execution contract is not ExecutionContract")
    return {
        "occupancy": _occupancy_projection(contract.occupancy),
        "coverage": contract.coverage.value,
        "insert_order": (
            None if contract.insert_order is None else contract.insert_order.value
        ),
        "placeholder": (
            None if contract.placeholder is None else contract.placeholder.value
        ),
    }


def _exact_section_replace_contract() -> ExecutionContract:
    return ExecutionContract(
        occupancy=OccupancyPolicy.same_slot_replace(),
        coverage=CoverageMode.EXACT,
        insert_order=None,
        placeholder=None,
    )


def _replace_action_root(*, intent: Replace, payload_value_root: str) -> str:
    if type(intent) is not Replace:
        raise TypeError("replace intent is not Replace")
    _require_hash(payload_value_root, "payload_value_root")
    if type(intent.target) is not NodeTarget:
        raise TypeError("replace target is not NodeTarget")
    return leaf_hash(
        _REPLACE_ACTION_DOMAIN,
        {
            "kind": intent.kind.value,
            "target": _address_projection(intent.target.address),
            "payload_value_root": payload_value_root,
            "contract": _execution_contract_projection(intent.contract),
        },
    )


def _require_hash(value: str | None, field_name: str) -> None:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} is not a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} is not a sha256 digest")


def _coordinate_member_root(member: FinlandSourceCoordinateMember) -> str:
    if type(member) is not FinlandSourceCoordinateMember:
        raise TypeError("coordinate member must be exactly FinlandSourceCoordinateMember")
    return leaf_hash(
        _COORDINATE_MEMBER_DOMAIN,
        {
            "source_order": member.source_order,
            "label": member.label,
            "parser_token_span": list(member.parser_token_span),
            "parser_char_span": list(member.parser_char_span),
            "source_byte_span": [
                list(segment) for segment in member.source_byte_span.segments
            ],
            "quote_hash": member.quote_hash,
        },
    )


def _member_identity(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    formula_account_join_root: str,
    member_label: str,
    member_reference: SourceExpressionMemberReference | None,
    source_byte_span: tuple[int, int] | None,
    quote_hash: str | None,
    coordinate_member_root: str | None,
) -> str:
    return leaf_hash(
        _IDENTITY_DOMAIN,
        {
            "affecting_work_id": population.request.affecting_work_id,
            "affected_work_id": population.request.affected_work_id,
            "label": member_label,
            "byte_span": list(source_byte_span) if source_byte_span is not None else None,
            "quote_hash": quote_hash,
            "formula_account_evidence_root": formula_account_join_root,
            "source_expression_observation_root": population.source_expression_observation_root,
            "source_expression_member_root": (
                None
                if member_reference is None
                else _reconstruct_source_expression_member_root(member_reference)
            ),
            "coordinate_observation_root": population.coordinate_observation_root,
            "coordinate_member_root": coordinate_member_root,
            "request_expected_action": population.request.source_expression_request.expected_action.value,
            "request_expected_labels": list(population.request.source_expression_request.expected_labels),
            "member_label": None if member_reference is None else member_reference.label,
            "member_source_order": (
                None if member_reference is None else member_reference.source_order
            ),
            "chapter_scope": (
                None
                if member_reference is None
                else {
                    "kind": member_reference.chapter_scope.kind.value,
                    "value": member_reference.chapter_scope.value,
                }
            ),
            "part_scope": (
                None
                if member_reference is None
                else {
                    "kind": member_reference.part_scope.kind.value,
                    "value": member_reference.part_scope.value,
                }
            ),
        },
    )


def _reconstruct_source_expression_member_root(
    member: SourceExpressionMemberReference,
) -> str:
    """Reconstruct the source-member leaf without importing its producer."""
    if type(member) is not SourceExpressionMemberReference:
        raise TypeError("source expression member must be exactly typed")

    def _subreference_projection(
        reference: SourceExpressionSubReference,
    ) -> dict[str, JsonValue]:
        if type(reference) is not SourceExpressionSubReference:
            raise TypeError("source expression subreference is not typed")
        return {
            "momentti": reference.momentti,
            "momentti_suffix": reference.momentti_suffix,
            "item": reference.item,
            "subitem": reference.subitem,
            "facet": reference.facet.value if reference.facet is not None else None,
            "special": reference.special,
            "dotted_coordinate": (
                list(reference.dotted_coordinate.parts)
                if reference.dotted_coordinate is not None
                else None
            ),
        }

    return leaf_hash(
        "lawvm.fi.source_expression_member.v1",
        {
            "source_order": member.source_order,
            "label": member.label,
            "chapter_scope": {
                "kind": member.chapter_scope.kind.value,
                "value": member.chapter_scope.value,
            },
            "part_scope": {
                "kind": member.part_scope.kind.value,
                "value": member.part_scope.value,
            },
            "subreferences": [
                _subreference_projection(reference)
                for reference in member.subreferences
            ],
        },
    )


def _require_nonblank_text(value: object, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != value.strip():
        raise ValueError(f"{field_name} is not exact non-blank text")
    return value


def _validate_source_path(value: object, field_name: str) -> None:
    if type(value) is not tuple:
        raise ValueError(f"{field_name} is not a tuple")
    for index, step in enumerate(value):
        if type(step) is not tuple or len(step) != 2:
            raise ValueError(f"{field_name}[{index}] is not a pair")
        if type(step[0]) is not str or not step[0].strip() or step[0] != step[0].strip():
            raise ValueError(f"{field_name}[{index}].kind is not exact non-blank text")
        if type(step[1]) is not str:
            raise ValueError(f"{field_name}[{index}].label is not text")


def _rebuild_validated_occurrence(
    occurrence: FinlandSourceRevisionPhysicalOccurrence,
) -> FinlandSourceRevisionPhysicalOccurrence:
    """Type-check occurrence fields before any carrier hash or recompute."""

    if type(occurrence) is not FinlandSourceRevisionPhysicalOccurrence:
        raise ValueError("formula occurrence is not exactly typed")
    _require_nonblank_text(occurrence.source_coordinate_id, "source_coordinate_id")
    _require_hash(occurrence.source_revision_id, "source_revision_id")
    _require_nonblank_text(occurrence.manifestation_id, "manifestation_id")
    _require_nonblank_text(occurrence.extraction_profile_id, "extraction_profile_id")
    _require_nonblank_text(occurrence.construction_family, "construction_family")
    if type(occurrence.occurrence_discriminator) is not str:
        raise ValueError("occurrence_discriminator is not text")
    if type(occurrence.disposition) is not FinlandPhysicalOccurrenceDisposition:
        raise ValueError("occurrence disposition is not typed")
    if type(occurrence.detail) is not str:
        raise ValueError("occurrence detail is not text")
    if type(occurrence.source_evidence_refs) is not tuple:
        raise ValueError("source evidence refs are not a tuple")
    for ref in occurrence.source_evidence_refs:
        _require_hash(ref, "source_evidence_refs")
    _require_hash(occurrence.physical_occurrence_id, "physical_occurrence_id")
    _validate_source_path(occurrence.source_xml_path, "source_xml_path")
    if occurrence.source_anchor is not None:
        if type(occurrence.source_anchor) is not SourceAnchor:
            raise ValueError("source anchor is not typed")
        SourceAnchor(
            source_artifact_id=occurrence.source_anchor.source_artifact_id,
            byte_offset=occurrence.source_anchor.byte_offset,
            byte_len=occurrence.source_anchor.byte_len,
            quote_hash=occurrence.source_anchor.quote_hash,
        )
    if occurrence.structural_anchor is not None:
        if type(occurrence.structural_anchor) is not FinlandSourceStructuralAnchor:
            raise ValueError("structural anchor is not typed")
        FinlandSourceStructuralAnchor(
            node_kind=occurrence.structural_anchor.node_kind,
            node_label=occurrence.structural_anchor.node_label,
            structural_hash=occurrence.structural_anchor.structural_hash,
            address_path=occurrence.structural_anchor.address_path,
        )
    if occurrence.crosswalk_observation is not None:
        if type(occurrence.crosswalk_observation) is not FinlandSourceCrosswalkObservation:
            raise ValueError("crosswalk observation is not typed")
        FinlandSourceCrosswalkObservation(
            source_revision_id=occurrence.crosswalk_observation.source_revision_id,
            source_xml_path=occurrence.crosswalk_observation.source_xml_path,
            semantic_ir_path=occurrence.crosswalk_observation.semantic_ir_path,
            semantic_ir_hash=occurrence.crosswalk_observation.semantic_ir_hash,
            scope_rule_id=occurrence.crosswalk_observation.scope_rule_id,
            observation_root=occurrence.crosswalk_observation.observation_root,
        )
    rebuilt = FinlandSourceRevisionPhysicalOccurrence(
        source_coordinate_id=occurrence.source_coordinate_id,
        source_revision_id=occurrence.source_revision_id,
        manifestation_id=occurrence.manifestation_id,
        source_anchor=occurrence.source_anchor,
        structural_anchor=occurrence.structural_anchor,
        extraction_profile_id=occurrence.extraction_profile_id,
        construction_family=occurrence.construction_family,
        occurrence_discriminator=occurrence.occurrence_discriminator,
        disposition=occurrence.disposition,
        source_evidence_refs=occurrence.source_evidence_refs,
        physical_occurrence_id=occurrence.physical_occurrence_id,
        detail=occurrence.detail,
        source_xml_path=occurrence.source_xml_path,
        crosswalk_observation=occurrence.crosswalk_observation,
    )
    if rebuilt.physical_occurrence_id != occurrence.physical_occurrence_id:
        raise ValueError("formula occurrence identity is not reproducible")
    return rebuilt


def _recompute_formula_account_root(
    account: FinlandSourceFormulaOccurrenceAccount,
) -> str:
    """Validate types, bounds, and nested carriers before any root method."""

    if type(account) is not FinlandSourceFormulaOccurrenceAccount:
        raise ValueError("formula account is not exactly typed")
    if type(account.disposition) is not FinlandPhysicalOccurrenceDisposition:
        raise ValueError("formula account disposition is not typed")
    if type(account.coverage) is not FinlandSourceCoordinateCoverage:
        raise ValueError("formula account coverage is not typed")
    coverage = account.coverage
    if any(
        type(value) is not int or value < 0
        for value in (
            coverage.total,
            coverage.owned,
            coverage.residual,
            coverage.benign,
            coverage.violation,
        )
    ):
        raise ValueError("formula account coverage contains an invalid count")
    if coverage.owned + coverage.residual + coverage.benign != coverage.total:
        raise ValueError("formula account coverage does not partition its total")
    if type(account.detail) is not str or not account.detail.strip() or len(account.detail) > 400:
        raise ValueError("formula account detail is not bounded")
    if account.source_witness_record_leaf_hash is not None:
        _require_hash(
            account.source_witness_record_leaf_hash,
            "source_witness_record_leaf_hash",
        )
    if account.coordinate_observation_root is not None:
        _require_hash(
            account.coordinate_observation_root,
            "coordinate_observation_root",
        )
    occurrence = account.occurrence
    if occurrence is None:
        occurrence_root = None
    else:
        rebuilt_occurrence = _rebuild_validated_occurrence(occurrence)
        if rebuilt_occurrence.disposition is not account.disposition:
            raise ValueError("formula occurrence disposition does not join account")
        if account.source_witness_record_leaf_hash is not None:
            if (
                not rebuilt_occurrence.source_evidence_refs
                or rebuilt_occurrence.source_evidence_refs[0]
                != account.source_witness_record_leaf_hash
            ):
                raise ValueError("witness leaf is not the first occurrence evidence ref")
        if account.coordinate_observation_root is not None:
            if (
                len(rebuilt_occurrence.source_evidence_refs) < 2
                or rebuilt_occurrence.source_evidence_refs[1]
                != account.coordinate_observation_root
            ):
                raise ValueError("coordinate root is not the second occurrence evidence ref")
        occurrence_root = rebuilt_occurrence.evidence_root
    if account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED:
        if (
            occurrence is None
            or not occurrence.is_verified
            or occurrence.source_anchor is None
            or account.source_witness_record_leaf_hash is None
            or account.coordinate_observation_root is None
            or coverage != FinlandSourceCoordinateCoverage(1, 1, 0)
        ):
            raise ValueError("verified formula account is incomplete")
    elif coverage != FinlandSourceCoordinateCoverage(1, 0, 1):
        raise ValueError("formula terminal account coverage is not residual")
    expected_root = leaf_hash(
        "fi.source_formula_occurrence_account.v1",
        {
            "occurrence_evidence_root": occurrence_root,
            "disposition": account.disposition.value,
            "coverage": {
                "total": coverage.total,
                "owned": coverage.owned,
                "residual": coverage.residual,
                "benign": coverage.benign,
                "violation": coverage.violation,
            },
            "source_witness_record_leaf_hash": account.source_witness_record_leaf_hash,
            "coordinate_observation_root": account.coordinate_observation_root,
            "detail": account.detail,
        },
    )
    if account.evidence_root != expected_root:
        raise ValueError("formula account evidence root is not reproducible")
    return expected_root


def _formula_invalid_commitments(
    commitments: tuple[FinlandMemberInvalidInputCommitment, ...],
) -> tuple[FinlandMemberInvalidInputCommitment, ...]:
    return tuple(
        commitment
        for commitment in commitments
        if commitment.input_kind is FinlandMemberInvalidInputKind.FORMULA_ACCOUNT
    )


def _formula_join_root_from_invalid_commitment(
    commitment: FinlandMemberInvalidInputCommitment,
) -> str:
    if commitment.supplied_root is not None:
        return commitment.supplied_root
    if commitment.recomputed_root is not None:
        return commitment.recomputed_root
    return commitment.commitment_root


def _check_reconstructible_payload_binding_observation(
    observation: object,
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member_label: str,
    member_reference: SourceExpressionMemberReference | None,
) -> None:
    """Recompute type, nested carriers, formula join, and observation root."""

    if type(observation) is not FinlandMemberPayloadBindingObservation:
        raise ValueError("payload binding observation is not typed")
    if observation.lookup.binding != observation.binding:
        raise ValueError("payload binding observation lookup does not equal binding")
    expected_target = LegalAddress(path=(("section", member_label),))
    binding = observation.binding
    query = observation.lookup.query
    if (
        binding.legal_target != expected_target
        or binding.payload_source_address != expected_target
        or binding.payload_expression_ref.address != expected_target
        or binding.binding_status.value != "PROVED"
        or binding.relation.value != "IDENTICAL_ADDRESS"
        or observation.lookup.lookup_status != "unique"
        or observation.lookup.body_lookup_status != "unique"
        or observation.lookup.payload_basis != "body_inventory"
        or type(query) is not FinlandMemberPayloadLookupQuery
        or query.unit_kind != "section"
        or query.label != member_label
        or member_reference is None
        or query.chapter != member_reference.chapter_scope.value
        or query.part != member_reference.part_scope.value
        or observation.lookup.candidate_unit_ids != (binding.payload_source_unit_id,)
        or not binding.proof_refs
        or binding.payload_subtree_digest != observation.payload_expression_digest
        or observation.native_source_digest.digest_algorithm != "sha256"
        or (
            f"sha256:{observation.native_source_digest.digest}"
            != population.formula_source_revision_id
        )
        or observation.payload_expression_digest.digest_algorithm != "sha256"
    ):
        raise ValueError("payload binding observation does not join its member")
    if (
        observation.formula_source_artifact_id
        != population.request.profile.source_artifact_id
        or observation.formula_source_revision_id
        != population.formula_source_revision_id
        or observation.formula_manifestation_id
        != population.formula_manifestation_id
        or observation.formula_occurrence_id != population.formula_occurrence_id
        or observation.binding.payload_expression_ref.expression.work
        != finland_sid_to_work_ref(population.request.profile.source_artifact_id)
    ):
        raise ValueError("payload binding observation does not join formula account")
    expected_observation_root = leaf_hash(
        _BINDING_OBSERVATION_DOMAIN,
        {
            "formula_source_artifact_id": observation.formula_source_artifact_id,
            "formula_source_revision_id": observation.formula_source_revision_id,
            "formula_manifestation_id": observation.formula_manifestation_id,
            "formula_occurrence_id": observation.formula_occurrence_id,
            "operation_address": _address_projection(observation.operation_address),
            "binding": _binding_projection(observation.binding),
            "lookup": _lookup_projection(observation.lookup),
            "native_source_digest": observation.native_source_digest.to_dict(),
            "payload_expression_digest": observation.payload_expression_digest.to_dict(),
        },
    )
    if observation.observation_root != expected_observation_root:
        raise ValueError("payload binding observation root is not reproducible")


def _check_lookup_attempt_variant(
    attempt: FinlandMemberPayloadLookupAttempt,
    *,
    expected_count: int,
) -> None:
    terminal = attempt.terminal
    if terminal is FinlandMemberPayloadLookupTerminal.MISSING:
        if attempt.member_reference is not None:
            raise ValueError("missing attempt cannot carry a produced member reference")
        if attempt.chapter_scope is not None or attempt.part_scope is not None:
            raise ValueError("missing attempt cannot carry produced member coordinates")
        if attempt.payload_binding_observation is not None:
            raise ValueError("missing attempt cannot carry binding evidence")
        if attempt.detached_payload is not None or attempt.payload_value_root is not None:
            raise ValueError("missing attempt cannot carry detached payload")
        if attempt.failure is None:
            raise ValueError("missing attempt must carry only typed failure evidence")
        if attempt.source_order >= expected_count:
            raise ValueError("missing attempt has the wrong positional role")
        return
    if terminal is FinlandMemberPayloadLookupTerminal.EXCESS:
        if attempt.source_order < expected_count:
            raise ValueError("excess attempt has the wrong positional role")
        if (
            attempt.member_reference is None
            or attempt.payload_binding_observation is None
            or attempt.failure is None
        ):
            raise ValueError(
                "excess attempt requires member, binding observation, and terminal evidence"
            )
        if attempt.detached_payload is not None or attempt.payload_value_root is not None:
            raise ValueError("excess attempt cannot carry detached payload ownership")
        return
    if attempt.source_order >= expected_count:
        raise ValueError("only excess occupies out-of-denominator positions")
    if terminal is FinlandMemberPayloadLookupTerminal.OBSERVED:
        if (
            attempt.member_reference is None
            or attempt.payload_binding_observation is None
            or attempt.detached_payload is None
            or attempt.payload_value_root is None
        ):
            raise ValueError(
                "observed attempt must carry member, binding observation, and detached payload"
            )
        if attempt.failure is not None:
            raise ValueError("observed attempt cannot carry failure evidence")
        if (
            attempt.detached_payload.kind is not IRNodeKind.SECTION
            or attempt.detached_payload.label != attempt.member_label
        ):
            raise ValueError("observed detached payload must be the exact section value")
        if attempt.payload_value_root != _payload_value_root(attempt.detached_payload):
            raise ValueError("observed payload value root is not reproducible")
        return
    if terminal in {
        FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
        FinlandMemberPayloadLookupTerminal.PAYLOAD_LOOKUP_FAILURE,
        FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
    }:
        if (
            attempt.payload_binding_observation is not None
            or attempt.detached_payload is not None
            or attempt.payload_value_root is not None
            or attempt.failure is None
        ):
            raise ValueError("failed attempt must carry only typed failure evidence")
        return
    raise ValueError("lookup attempt terminal is not closed")


def check_finland_amendment_member_effect_population(
    population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    """Raise if the detached population is not internally reconstructible."""

    if type(population) is not FinlandAmendmentMemberEffectPopulation:
        raise TypeError(
            "population must be exactly FinlandAmendmentMemberEffectPopulation"
        )
    validate_finland_source_formula_occurrence_request(population.request)
    if population.authorizes_mutation is not False:
        raise ValueError("member-effect population cannot authorize mutation")
    if type(population.invalid_input_commitments) is not tuple:
        raise ValueError("invalid input commitments are not a tuple")
    for commitment in population.invalid_input_commitments:
        if type(commitment) is not FinlandMemberInvalidInputCommitment:
            raise ValueError("invalid input commitment is not typed")
        if commitment.commitment_root != leaf_hash(
            "fi.amendment_member_invalid_input.v2",
            {
                "input_kind": commitment.input_kind.value,
                "failure_code": commitment.failure_code.value,
                "supplied_root": commitment.supplied_root,
                "recomputed_root": commitment.recomputed_root,
            },
        ):
            raise ValueError("invalid input commitment root is not reproducible")
    formula_commitments = _formula_invalid_commitments(population.invalid_input_commitments)
    if population.formula_account is None:
        if len(formula_commitments) != 1:
            raise ValueError(
                "absent formula account requires exactly one invalid formula projection"
            )
        if any(
            member.disposition is not FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
            for member in population.members
        ):
            raise ValueError("invalid formula projection requires integrity terminals")
        formula_account_join_root = _formula_join_root_from_invalid_commitment(
            formula_commitments[0]
        )
        if population.formula_account_root != formula_account_join_root:
            raise ValueError("population formula account root does not join account")
    else:
        if formula_commitments:
            raise ValueError(
                "valid formula account cannot coexist with an invalid formula projection"
            )
        validate_finland_source_formula_occurrence_account(
            population.formula_account,
            request=population.request,
        )
        formula_account_join_root = _recompute_formula_account_root(population.formula_account)
        if population.formula_account_root != formula_account_join_root:
            raise ValueError("population formula account root does not join account")
    if population.source_expression_observation_root is not None:
        _require_hash(
            population.source_expression_observation_root,
            "source_expression_observation_root",
        )
    if population.coordinate_observation_root is not None:
        _require_hash(
            population.coordinate_observation_root,
            "coordinate_observation_root",
        )
    if type(population.payload_lookup_account) is not FinlandMemberPayloadLookupAccount:
        raise ValueError("payload lookup account is not typed")
    account = population.payload_lookup_account
    expected_labels = population.request.source_expression_request.expected_labels
    expected_member_count = len(expected_labels)
    excess_count = max(0, account.supplied_count - account.expected_count)
    if (
        account.expected_count != expected_member_count
        or len(account.attempts) != account.expected_count + excess_count
    ):
        raise ValueError("payload lookup account count is not exact")
    for index, attempt in enumerate(account.attempts):
        if type(attempt) is not FinlandMemberPayloadLookupAttempt:
            raise ValueError("payload lookup account attempt is not typed")
        if attempt.source_order != index:
            raise ValueError("payload lookup account attempt order is not exact")
        _check_lookup_attempt_variant(attempt, expected_count=account.expected_count)
    expected_attempts = account.attempts[: account.expected_count]
    excess_attempts = account.attempts[account.expected_count :]
    missing_slots = sum(attempt.member_reference is None for attempt in expected_attempts)
    missing_terminals = tuple(
        attempt
        for attempt in expected_attempts
        if attempt.terminal is FinlandMemberPayloadLookupTerminal.MISSING
    )
    if account.missing_count != missing_slots:
        raise ValueError("payload lookup account missing rows are not conserved")
    if missing_terminals and account.missing_count < len(missing_terminals):
        raise ValueError("missing attempt requires exactly one missing unit")
    if account.missing_count == 0 and missing_terminals:
        raise ValueError("missing attempt requires exactly one missing unit")
    if any(
        attempt.terminal is FinlandMemberPayloadLookupTerminal.EXCESS
        for attempt in expected_attempts
    ):
        raise ValueError("excess attempt has the wrong positional role")
    if any(
        attempt.terminal is FinlandMemberPayloadLookupTerminal.MISSING
        for attempt in excess_attempts
    ):
        raise ValueError("missing attempt has the wrong positional role")
    if any(
        attempt.terminal is not FinlandMemberPayloadLookupTerminal.EXCESS
        for attempt in excess_attempts
    ):
        raise ValueError("out-of-denominator rows must be excess attempts")
    if excess_count != len(excess_attempts):
        raise ValueError("payload lookup account excess rows are not conserved")
    if excess_attempts and account.missing_count != 0:
        raise ValueError("excess is the sole out-of-denominator row and has zero missing count")
    if account.supplied_count != account.expected_count - account.missing_count + excess_count:
        raise ValueError("payload lookup account supplied count is not exact")
    for attempt in account.attempts:
        if attempt.payload_binding_observation is not None:
            _check_reconstructible_payload_binding_observation(
                attempt.payload_binding_observation,
                population=population,
                member_label=attempt.member_label,
                member_reference=attempt.member_reference,
            )
        member_root = (
            None
            if attempt.member_reference is None
            else _reconstruct_source_expression_member_root(attempt.member_reference)
        )
        expected_attempt_root = leaf_hash(
            _LOOKUP_ATTEMPT_DOMAIN,
            {
                "source_order": attempt.source_order,
                "member_label": attempt.member_label,
                "chapter_scope": attempt.chapter_scope,
                "part_scope": attempt.part_scope,
                "member_root": member_root,
                "payload_binding_observation_root": (
                    None
                    if attempt.payload_binding_observation is None
                    else attempt.payload_binding_observation.observation_root
                ),
                "payload_value_root": attempt.payload_value_root,
                "failure_root": (
                    None if attempt.failure is None else attempt.failure.failure_root
                ),
                "terminal": attempt.terminal.value,
            },
        )
        if attempt.attempt_root != expected_attempt_root:
            raise ValueError(
                "payload lookup attempt root is not reproducible; observation root may be stale"
            )
    expected_account_root = leaf_hash(
        "fi.amendment_member_payload_lookup_account.v2",
        {
            "expected_count": account.expected_count,
            "supplied_count": account.supplied_count,
            "missing_count": account.missing_count,
            "attempts": [
                {
                    "source_order": attempt.source_order,
                    "member_label": attempt.member_label,
                    "attempt_root": attempt.attempt_root,
                    "terminal": attempt.terminal.value,
                }
                for attempt in account.attempts
            ],
        },
    )
    if account.account_root != expected_account_root:
        raise ValueError("payload lookup account root is not reproducible")
    if tuple(member.label for member in population.members) != expected_labels:
        raise ValueError("checker requires request expected labels in source order")
    identities = [member.member_identity for member in population.members]
    if len(set(identities)) != len(expected_labels):
        raise ValueError("checker rejects collapsed member identities")
    owned = 0
    for index, member in enumerate(population.members):
        attempt = account.attempts[index]
        if (
            attempt.source_order != index
            or (
                attempt.member_label != member.label
                and member.disposition
                is not FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
            )
        ):
            raise ValueError("member effect does not join its ordered lookup attempt")
        if member.authorizes_mutation is not False:
            raise ValueError("member effect cannot authorize mutation")
        if member.source_expression_observation_root != population.source_expression_observation_root:
            raise ValueError("member source-expression root does not join population")
        if member.coordinate_observation_root != population.coordinate_observation_root:
            raise ValueError("member coordinate root does not join population")
        if member.member_reference is None:
            if member.source_expression_member_root is not None:
                raise ValueError("missing source-expression member has a leaf")
        else:
            expected_member_root = _reconstruct_source_expression_member_root(
                member.member_reference
            )
            if member.source_expression_member_root != expected_member_root:
                raise ValueError("source-expression member leaf is not reproducible")
            if member.member_reference.label != member.label:
                raise ValueError("source-expression member label does not match effect")
            if member.member_reference.source_order != index:
                raise ValueError("source-expression member order does not match population")
            if index >= len(expected_labels) or member.member_reference.label != expected_labels[index]:
                raise ValueError("source-expression member does not match request label")
        if member.coordinate_member is None:
            if member.coordinate_member_root is not None:
                raise ValueError("missing coordinate member has a leaf")
        else:
            expected_coordinate_root = _coordinate_member_root(member.coordinate_member)
            if member.coordinate_member_root != expected_coordinate_root:
                raise ValueError("coordinate member leaf is not reproducible")
            if member.coordinate_member.label != member.label:
                raise ValueError("coordinate member label does not match effect")
            if member.coordinate_member.source_byte_span.contiguous != member.source_byte_span:
                raise ValueError("member source span does not match coordinate member")
            if member.coordinate_member.quote_hash != member.quote_hash:
                raise ValueError("member quote hash does not match coordinate member")
        expected_identity = _member_identity(
            population=population,
            formula_account_join_root=formula_account_join_root,
            member_label=member.label,
            member_reference=member.member_reference,
            source_byte_span=member.source_byte_span,
            quote_hash=member.quote_hash,
            coordinate_member_root=member.coordinate_member_root,
        )
        if member.member_identity != expected_identity:
            raise ValueError("member identity is not reproducible")
        observation = member.payload_binding_observation
        if member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED:
            if (
                observation is None
                or member.payload is None
                or member.payload_value_root is None
                or member.replace_intent is None
            ):
                raise ValueError("accepted member is missing binding, payload, or Replace")
            if (
                attempt.terminal is not FinlandMemberPayloadLookupTerminal.OBSERVED
                or attempt.payload_binding_observation is None
                or attempt.payload_binding_observation.observation_root
                != observation.observation_root
                or attempt.detached_payload is None
                or attempt.payload_value_root != member.payload_value_root
                or not _payload_values_join(
                    attempt.detached_payload,
                    member.payload,
                    expected_root=member.payload_value_root,
                )
            ):
                raise ValueError("accepted member does not join its lookup attempt payload")
            _check_reconstructible_payload_binding_observation(
                observation,
                population=population,
                member_label=member.label,
                member_reference=member.member_reference,
            )
            if member.payload_value_root != _payload_value_root(member.payload):
                raise ValueError("accepted payload value root is not reproducible")
            if (
                member.payload.kind is not IRNodeKind.SECTION
                or member.payload.label != member.label
            ):
                raise ValueError("accepted payload must be the exact section IR value")
            intent = member.replace_intent
            if type(intent) is not Replace or intent.kind is not IntentKind.REPLACE:
                raise ValueError("accepted intent must be exactly Replace")
            if not _payload_values_join(
                intent.payload,
                member.payload,
                expected_root=member.payload_value_root,
            ):
                raise ValueError(
                    "Replace payload must equal the accepted payload value and root"
                )
            if type(intent.target) is not NodeTarget:
                raise TypeError("accepted Replace target must be NodeTarget")
            if intent.target.address != LegalAddress(path=(("section", member.label),)):
                raise ValueError("accepted Replace target must be the exact section")
            if intent.contract != _exact_section_replace_contract():
                raise ValueError("accepted Replace contract discriminators are wrong")
            expected_replace_root = _replace_action_root(
                intent=intent,
                payload_value_root=member.payload_value_root,
            )
            if member.replace_action_root != expected_replace_root:
                raise ValueError("accepted Replace action root is not reproducible")
            if member.source_expression_member_root is None:
                raise ValueError("accepted member lacks source-expression member witness")
            proposition = member.idempotence_proposition
            if type(proposition) is not FinlandExactReplaceIdempotenceProposition:
                raise ValueError("accepted member lacks typed idempotence proposition")
            expected_proposition = FinlandExactReplaceIdempotenceProposition(
                member_identity=member.member_identity,
                source_expression_member_root=member.source_expression_member_root,
                replace_action_root=expected_replace_root,
                payload_value_root=member.payload_value_root,
                intent_kind=intent.kind,
                target_kind=FinlandExactReplaceTargetKind.NODE_TARGET,
                target_path=intent.target.address.path,
                equality_rule=FinlandExactReplaceEqualityRule.PAYLOAD_EQUALS_SELECTED_PRESTATE,
            )
            if proposition != expected_proposition:
                raise ValueError("member idempotence proposition does not join action")
            owned += 1
        elif (
            member.disposition
            is FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED
        ):
            if observation is None:
                raise ValueError("uncomputed member requires a binding observation")
            if (
                member.payload is not None
                or member.payload_value_root is not None
                or member.replace_intent is not None
            ):
                raise ValueError("uncomputed member cannot carry a closed payload or Replace")
            if (
                attempt.terminal is not FinlandMemberPayloadLookupTerminal.OBSERVED
                or attempt.payload_binding_observation is None
                or attempt.payload_binding_observation.observation_root
                != observation.observation_root
            ):
                raise ValueError("member observation does not join its lookup attempt")
            _check_reconstructible_payload_binding_observation(
                observation,
                population=population,
                member_label=member.label,
                member_reference=member.member_reference,
            )
        else:
            if observation is not None:
                raise ValueError("residual member cannot carry a binding observation")
            if (
                member.payload is not None
                or member.payload_value_root is not None
                or member.replace_intent is not None
            ):
                raise ValueError("residual member cannot carry a closed payload or Replace")
            if attempt.terminal is FinlandMemberPayloadLookupTerminal.OBSERVED:
                if (
                    excess_count == 0
                    or member.disposition is not FinlandAmendmentMemberDisposition.CONTRADICTION
                ):
                    raise ValueError("unobserved member has an observed lookup attempt")
                retained = attempt.payload_binding_observation
                if retained is None:
                    raise ValueError("observed lookup attempt lacks retained observation")
                if retained.operation_address != LegalAddress(path=(("section", member.label),)):
                    raise ValueError("retained observed attempt does not join its member")
        recomputed = leaf_hash(
            _EFFECT_DOMAIN,
            {
                "label": member.label,
                "member_identity": member.member_identity,
                "source_byte_span": (
                    list(member.source_byte_span)
                    if member.source_byte_span is not None
                    else None
                ),
                "quote_hash": member.quote_hash,
                "source_expression_observation_root": member.source_expression_observation_root,
                "source_expression_member_root": member.source_expression_member_root,
                "coordinate_observation_root": member.coordinate_observation_root,
                "coordinate_member_root": member.coordinate_member_root,
                "payload_binding_observation_root": (
                    None
                    if member.payload_binding_observation is None
                    else member.payload_binding_observation.observation_root
                ),
                "payload_value_root": member.payload_value_root,
                "replace_action_root": member.replace_action_root,
                "idempotence_proposition_root": (
                    None
                    if member.idempotence_proposition is None
                    else member.idempotence_proposition.proposition_root
                ),
                "disposition": member.disposition.value,
                "detail": member.detail,
            },
        )
        if member.effect_root != recomputed:
            raise ValueError("member effect root is not reproducible")
    if owned != population.coverage_owned:
        raise ValueError("owned coverage does not match accepted members")
    if population.coverage_owned + population.coverage_residual != expected_member_count:
        raise ValueError("coverage does not partition the request members")
    if population.coverage_total != expected_member_count:
        raise ValueError("coverage total does not account for the request members")
    expected_root = leaf_hash(
        _POPULATION_DOMAIN,
        {
            "formula_account_evidence_root": (
                None
                if population.formula_account is None
                else population.formula_account.evidence_root
            ),
            "source_expression_observation_root": population.source_expression_observation_root,
            "coordinate_observation_root": population.coordinate_observation_root,
            "request_expected_action": population.request.source_expression_request.expected_action.value,
            "request_expected_labels": list(population.request.source_expression_request.expected_labels),
            "member_effect_roots": [member.effect_root for member in population.members],
            "coverage_total": population.coverage_total,
            "coverage_owned": population.coverage_owned,
            "coverage_residual": population.coverage_residual,
            "invalid_input_commitment_roots": [
                commitment.commitment_root
                for commitment in population.invalid_input_commitments
            ],
            "payload_lookup_account_root": population.payload_lookup_account.account_root,
        },
    )
    if population.population_root != expected_root:
        raise ValueError("population root is not reproducible")
