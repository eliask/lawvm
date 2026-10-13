"""Finland-local exact whole-section REPLACE member-effect population.

This owner fans one producer-validated formula account into the request's
expected source members (family-generic cardinality), detaches one
attrs-inclusive immutable IR payload per accepted member, and assembles
existing Core ``CanonicalIntent.Replace``. The population remains
observation-only / non-authorizing.
"""

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, cast

from lawvm.core.canonical_intent import (
    CoverageMode,
    ExecutionContract,
    IntentKind,
    NodeTarget,
    Replace,
    _IRNodeLike,
)
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.occupancy import OccupancyPolicy
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    IRStateSnapshotError,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.source_witness import DigestWitness
from lawvm.substrate.canonical_json import JsonValue
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionMemberReference,
    SourceExpressionPopulation,
    source_expression_member_root,
    validate_source_expression_population,
)
from lawvm.finland.source_coordinate_provenance import (
    FinlandSourceCoordinateMember,
    FinlandSourceCoordinateObservation,
    FinlandSourceCoordinateProvenance,
    FinlandSourceCoordinateStatus,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceResult,
    FINLAND_SOURCE_FORMULA_LABELS,
    FinlandSourceFormulaOccurrenceRequest,
    _source_formula_result_from_checked_subject,
    validate_finland_source_formula_occurrence_account,
    validate_finland_source_formula_occurrence_request,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    FinlandSourceFormulaOccurrenceAccount,
)
from lawvm.finland.body_pairing import ObservedBodyUnit
from lawvm.finland.source_model import (
    AmendmentSourceModel,
    SourceBodyUnitQuery,
    SourcePayloadLookupResult,
)
from lawvm.finland.payload_realization_binding import (
    PayloadRealizationBinding,
    PayloadRealizationBindingStatus,
    PayloadRealizationRelation,
)
from lawvm.finland.exact_replace_idempotence import (
    FinlandExactReplaceEqualityRule,
    FinlandExactReplaceIdempotenceProposition,
    FinlandExactReplaceTargetKind,
)
from lawvm.substrate.roots import leaf_hash

if TYPE_CHECKING:
    from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
    from lawvm.finland.johtolause.api import (
        ClauseParseResult,
        ClauseParserEvidenceTape,
    )
    from lawvm.finland.metadata import FinlandOperativeClauseSelection
    from lawvm.finland.parser_denominator_eligibility import (
        EligibleExactWholeSectionReplace,
    )
    from lawvm.finland.parser_denominator_eligibility_check import (
        FinlandParserDenominatorEligibilityAgreement,
    )
    from lawvm.finland.parser_denominator_receiving_check import (
        FinlandParserDenominatorReceivingAgreement,
    )
    from lawvm.finland.process_acquisition import ProcessAcquisitionResult

# Primary-witness label coordinates only (regression factory). Runtime
# populations seed from the request's expected_labels.
SEEDED_MEMBER_LABELS = FINLAND_SOURCE_FORMULA_LABELS
_MAX_MEMBER_LABELS = 64


def _request_member_labels(
    request: FinlandSourceFormulaOccurrenceRequest,
) -> tuple[str, ...]:
    labels = request.source_expression_request.expected_labels
    if type(labels) is not tuple or not labels:
        raise ValueError("request expected_labels must be a non-empty tuple")
    if len(labels) > _MAX_MEMBER_LABELS:
        raise ValueError("request expected_labels exceed the bounded member count")
    if any(type(label) is not str or not label or not label.strip() for label in labels):
        raise ValueError("request expected_labels must be non-empty text")
    if len(set(labels)) != len(labels):
        raise ValueError("request expected_labels must be identity-distinct")
    return labels


@dataclass(frozen=True, slots=True)
class FinlandMemberEffectCompileInputs:
    """Detached inputs for proposing the member-effect population at lowering."""

    request: FinlandSourceFormulaOccurrenceRequest
    formula_account: FinlandSourceFormulaOccurrenceAccount
    source_expression_population: SourceExpressionPopulation | None
    coordinate_observation: FinlandSourceCoordinateObservation | None


class FinlandMemberPayloadLookupPhase(StrEnum):
    """Named producer boundary at which one lookup attempt failed."""

    BINDING = "binding"
    PAYLOAD_LOOKUP = "payload_lookup"
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class FinlandMemberPayloadLookupFailure:
    """Bounded exception evidence for one ordered lookup attempt."""

    phase: FinlandMemberPayloadLookupPhase
    exception_type: str
    detail: str

    def __post_init__(self) -> None:
        if type(self.phase) is not FinlandMemberPayloadLookupPhase:
            raise TypeError("lookup failure phase must be exactly typed")
        if (
            type(self.exception_type) is not str
            or not self.exception_type
            or len(self.exception_type) > 80
        ):
            raise TypeError("lookup failure exception type must be non-empty text")
        if type(self.detail) is not str or not self.detail or len(self.detail) > 200:
            raise ValueError("lookup failure detail must be bounded non-empty text")
    @property
    def failure_root(self) -> str:
        """Derive the failure commitment from its exact live terminal facts."""

        return leaf_hash(
            "fi.amendment_member_payload_lookup_failure.v1",
            {
                "phase": self.phase.value,
                "exception_type": self.exception_type,
                "detail": self.detail,
            },
        )


class FinlandMemberPayloadLookupTerminal(StrEnum):
    """Closed terminal vocabulary for one detached lookup attempt."""

    OBSERVED = "observed"
    BINDING_FAILURE = "binding_failure"
    PAYLOAD_LOOKUP_FAILURE = "payload_lookup_failure"
    OBSERVATION_FAILURE = "observation_failure"
    MISSING = "missing"
    EXCESS = "excess"


def _safe_exception_detail(error: Exception, fallback: str) -> str:
    """Project hostile ordinary exceptions without invoking unsafe repr/str."""

    try:
        detail = str(error)
    # callers receive bounded typed failure detail or the supplied fallback.
    # lawvm-failloud: hostile exception stringification is intentionally contained.
    except Exception:
        detail = ""
    return detail[:200] or fallback


def _safe_exception_type(error: Exception) -> str:
    error_type = type(error)
    return f"{error_type.__module__}.{error_type.__qualname__}"[:80]


def build_finland_member_payload_lookup_account(
    *,
    member_effect_inputs: FinlandMemberEffectCompileInputs,
    source_model: AmendmentSourceModel,
) -> "FinlandMemberPayloadLookupAccount":
    """Build detached ordered attempts from one producer-owned source model.

    Callers provide compile inputs and the producer, never a reconstructed
    binding/lookup pair.  Each source-model result is projected immediately;
    no payload IR or source tree crosses this seam.
    """

    expected_labels = _request_member_labels(member_effect_inputs.request)
    expected_count = len(expected_labels)
    population = member_effect_inputs.source_expression_population
    observed_members: tuple[SourceExpressionMemberReference, ...] = ()
    if (
        type(population) is SourceExpressionPopulation
        and type(population.expressions) is tuple
        and len(population.expressions) == 1
        and type(population.expressions[0].members) is tuple
        and all(
            type(member) is SourceExpressionMemberReference
            for member in population.expressions[0].members
        )
    ):
        observed_members = population.expressions[0].members
    attempts: list[FinlandMemberPayloadLookupAttempt] = []
    for order, member in enumerate(observed_members):
        if member.source_order != order:
            attempts.append(
                _detached_lookup_attempt(
                    order=order,
                    member=member,
                    expected_labels=expected_labels,
                    terminal=FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
                    failure=FinlandMemberPayloadLookupFailure(
                        phase=FinlandMemberPayloadLookupPhase.MISSING,
                        exception_type="InvalidSourceOrder",
                        detail="source member order is not contiguous",
                    ),
                )
            )
            continue
        try:
            binding = source_model.payload_realization_binding(
                "section",
                member.label,
                target_chapter=member.chapter_scope.value,
                target_part=member.part_scope.value,
            )
        except Exception as error:
            attempts.append(
                _detached_lookup_attempt(
                    order=order,
                    member=member,
                    expected_labels=expected_labels,
                    terminal=FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
                    failure=FinlandMemberPayloadLookupFailure(
                        phase=FinlandMemberPayloadLookupPhase.BINDING,
                        exception_type=_safe_exception_type(error),
                        detail=_safe_exception_detail(error, "binding lookup failed"),
                    ),
                )
            )
            continue
        try:
            lookup = source_model.lookup_payload_ir_for_binding(binding)
        except Exception as error:
            attempts.append(
                _detached_lookup_attempt(
                    order=order,
                    member=member,
                    expected_labels=expected_labels,
                    terminal=FinlandMemberPayloadLookupTerminal.PAYLOAD_LOOKUP_FAILURE,
                    failure=FinlandMemberPayloadLookupFailure(
                        phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
                        exception_type=_safe_exception_type(error),
                        detail=_safe_exception_detail(error, "payload lookup failed"),
                    ),
                )
            )
            continue
        binding_result = prove_finland_member_payload_binding(
            request=member_effect_inputs.request,
            formula_account=member_effect_inputs.formula_account,
            member_reference=member,
            binding=binding,
            payload_lookup=lookup,
            payload_expression_digest=binding.payload_subtree_digest,
            native_source_digest=source_model.source_digest,
        )
        if binding_result.observation is None:
            attempts.append(
                _detached_lookup_attempt(
                    order=order,
                    member=member,
                    expected_labels=expected_labels,
                    terminal=FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
                    failure=FinlandMemberPayloadLookupFailure(
                        phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
                        exception_type="BindingObservationResidual",
                        detail=binding_result.detail[:200]
                        or "binding observation residual",
                    ),
                )
            )
            continue
        if order >= expected_count:
            attempts.append(
                _detached_lookup_attempt(
                    order=order,
                    member=member,
                    expected_labels=expected_labels,
                    terminal=FinlandMemberPayloadLookupTerminal.EXCESS,
                    payload_binding_observation=binding_result.observation,
                    failure=FinlandMemberPayloadLookupFailure(
                        phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
                        exception_type="ExcessSourceMember",
                        detail="source member exceeds the formula denominator",
                    ),
                )
            )
            continue
        if type(lookup.payload_ir) is not IRNode:
            attempts.append(
                _detached_lookup_attempt(
                    order=order,
                    member=member,
                    expected_labels=expected_labels,
                    terminal=FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
                    failure=FinlandMemberPayloadLookupFailure(
                        phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
                        exception_type="PayloadValueUnavailable",
                        detail="proved binding has no attrs-inclusive payload IR",
                    ),
                )
            )
            continue
        detached_payload, payload_value_root, detach_detail = (
            _detach_attrs_inclusive_payload(lookup.payload_ir)
        )
        # Release the live lookup IR alias immediately after detachment.
        lookup = None
        if detached_payload is None or payload_value_root is None:
            attempts.append(
                _detached_lookup_attempt(
                    order=order,
                    member=member,
                    expected_labels=expected_labels,
                    terminal=FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
                    failure=FinlandMemberPayloadLookupFailure(
                        phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
                        exception_type="PayloadValueClosureResidual",
                        detail=detach_detail[:200] or "payload value closure residual",
                    ),
                )
            )
            continue
        attempts.append(
            _detached_lookup_attempt(
                order=order,
                member=member,
                    expected_labels=expected_labels,
                terminal=FinlandMemberPayloadLookupTerminal.OBSERVED,
                payload_binding_observation=binding_result.observation,
                detached_payload=detached_payload,
                payload_value_root=payload_value_root,
            )
        )
    for order in range(len(attempts), expected_count):
        attempts.append(
            _detached_lookup_attempt(
                order=order,
                member=None,
                expected_labels=expected_labels,
                terminal=FinlandMemberPayloadLookupTerminal.MISSING,
                failure=FinlandMemberPayloadLookupFailure(
                    phase=FinlandMemberPayloadLookupPhase.MISSING,
                    exception_type="MissingSourceMember",
                    detail="expected source-expression member is unavailable",
                ),
            )
        )
    return FinlandMemberPayloadLookupAccount(
        expected_count=expected_count,
        supplied_count=len(observed_members),
        missing_count=max(0, expected_count - len(observed_members)),
        attempts=tuple(attempts),
    )


def member_effect_compile_inputs_from_formula_products(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    formula_account: FinlandSourceFormulaOccurrenceAccount,
    source_expression_population: SourceExpressionPopulation | None,
    raw_bytes: bytes | None,
    source_witness: "SourceWitnessRecord | None",
    selection: "FinlandOperativeClauseSelection | None",
    parser_evidence: "ClauseParserEvidenceTape | None",
) -> FinlandMemberEffectCompileInputs:
    """Rebuild the coordinate observation from source-owned formula products."""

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


def _member_effect_compile_inputs_from_checked_subject(
    *,
    amendment_id: str,
    parent_id: str,
    acquisition: "ProcessAcquisitionResult",
    parse_result: "ClauseParseResult",
    receiving_agreement: "FinlandParserDenominatorReceivingAgreement",
    eligibility_agreement: "FinlandParserDenominatorEligibilityAgreement",
    selected_terminal: "EligibleExactWholeSectionReplace",
) -> FinlandMemberEffectCompileInputs:
    """Private subject-indexed member inputs from original checked products.

    Calls the formula checked-subject construction, then the existing
    formula-product compile-input builder. Accepts no caller-supplied formula
    proof and no checker injection.
    """

    from lawvm.finland.johtolause.api import ClauseParserEvidenceTape
    from lawvm.finland.metadata import FinlandOperativeClauseSelection
    from lawvm.finland.process_acquisition import ProcessAcquisitionResult

    if type(acquisition) is not ProcessAcquisitionResult:
        raise TypeError(
            "checked-subject member inputs require exact ProcessAcquisitionResult"
        )
    formula_result = _source_formula_result_from_checked_subject(
        amendment_id=amendment_id,
        parent_id=parent_id,
        acquisition=acquisition,
        parse_result=parse_result,
        receiving_agreement=receiving_agreement,
        eligibility_agreement=eligibility_agreement,
        selected_terminal=selected_terminal,
    )
    if type(formula_result) is not FinlandSourceFormulaOccurrenceResult:
        raise TypeError(
            "checked-subject formula builder must return exactly FinlandSourceFormulaOccurrenceResult"
        )
    selection = acquisition.operative_clause_selection
    return member_effect_compile_inputs_from_formula_products(
        request=formula_result.request,
        formula_account=formula_result.account,
        source_expression_population=parse_result.source_expression_population,
        raw_bytes=acquisition.source_model.source_bytes
        if type(acquisition.source_model.source_bytes) is bytes
        else None,
        source_witness=acquisition.source_witness_projection.record,
        selection=(
            selection
            if type(selection) is FinlandOperativeClauseSelection
            else None
        ),
        parser_evidence=(
            parse_result.parser_evidence
            if type(parse_result.parser_evidence) is ClauseParserEvidenceTape
            else None
        ),
    )


_IDENTITY_DOMAIN = "fi.amendment_member_identity.v2"
_BINDING_OBSERVATION_DOMAIN = "fi.amendment_member_payload_binding_observation.v1"
_PAYLOAD_VALUE_DOMAIN = "fi.amendment_member_payload_value.v1"
_REPLACE_ACTION_DOMAIN = "fi.amendment_member_replace_action.v1"
_EFFECT_DOMAIN = "fi.amendment_member_effect.v4"
_POPULATION_DOMAIN = "fi.amendment_member_effect_population.v4"
_COORDINATE_MEMBER_DOMAIN = "fi.amendment_member_coordinate_member.v1"
_INVALID_INPUT_DOMAIN = "fi.amendment_member_invalid_input.v2"
_LOOKUP_ATTEMPT_DOMAIN = "fi.amendment_member_payload_lookup_attempt.v3"


class FinlandAmendmentMemberDisposition(StrEnum):
    """One terminal for one seeded amendment member."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"
    UNSUPPORTED = "unsupported"
    AMBIGUOUS = "ambiguous"
    UNAVAILABLE = "unavailable"
    UNACCOUNTED = "unaccounted"
    CONTRADICTION = "contradiction"
    SOURCE_ACCOUNT_INTEGRITY = "source_account_integrity"
    MEMBER_PAYLOAD_BINDING_UNAVAILABLE = "member_payload_binding_unavailable"
    MEMBER_PAYLOAD_VALUE_UNAVAILABLE = "member_payload_value_unavailable"
    MEMBER_PAYLOAD_VALUE_NOT_COMPUTED = "member_payload_value_not_computed"


class FinlandMemberInvalidInputCode(StrEnum):
    """Stable integrity code for a malformed producer-owned input."""

    FORMULA_ACCOUNT_INVALID = "formula_account_invalid"
    SOURCE_EXPRESSION_POPULATION_INVALID = "source_expression_population_invalid"


class FinlandMemberInvalidInputKind(StrEnum):
    """Producer input family retained by an integrity commitment."""

    FORMULA_ACCOUNT = "formula_account"
    SOURCE_EXPRESSION_POPULATION = "source_expression_population"


@dataclass(frozen=True, slots=True)
class FinlandMemberInvalidInputCommitment:
    """Bounded evidence for an invalid input, never a replacement root."""

    input_kind: FinlandMemberInvalidInputKind
    failure_code: FinlandMemberInvalidInputCode
    supplied_root: str | None
    recomputed_root: str | None
    commitment_root: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.input_kind) is not FinlandMemberInvalidInputKind:
            raise TypeError("invalid input kind must be FinlandMemberInvalidInputKind")
        if type(self.failure_code) is not FinlandMemberInvalidInputCode:
            raise TypeError("invalid input code must be FinlandMemberInvalidInputCode")
        for name in ("supplied_root", "recomputed_root"):
            value = getattr(self, name)
            if value is not None:
                _require_hash(value, name)
        object.__setattr__(
            self,
            "commitment_root",
            leaf_hash(
                _INVALID_INPUT_DOMAIN,
                {
                    "input_kind": self.input_kind.value,
                    "failure_code": self.failure_code.value,
                    "supplied_root": self.supplied_root,
                    "recomputed_root": self.recomputed_root,
                },
            ),
        )


def _invalid_input_commitment(
    *,
    input_kind: FinlandMemberInvalidInputKind,
    failure_code: FinlandMemberInvalidInputCode,
    supplied_root: str | None,
    recomputed_root: str | None,
) -> FinlandMemberInvalidInputCommitment:
    return FinlandMemberInvalidInputCommitment(
        input_kind=input_kind,
        failure_code=failure_code,
        supplied_root=supplied_root,
        recomputed_root=recomputed_root,
    )


def _require_hash(value: str, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _optional_hash(value: str | None, field_name: str) -> str | None:
    """Validate an optional detached commitment without inventing a value."""
    if value is None:
        return None
    return _require_hash(value, field_name)


def _payload_value_root(payload: IRNode) -> str:
    """Commit one attrs-inclusive IR payload value without using state-snapshot ownership."""

    if type(payload) is not IRNode:
        raise TypeError("payload value must be exactly IRNode")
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
    """Compare two detached payload carriers by exact canonical value and root."""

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
        raise TypeError("occupancy policy must be exactly OccupancyPolicy")
    return {
        "primary_expected_from": sorted(
            occupancy.value for occupancy in policy.primary_expected_from
        ),
        "allowed_from": sorted(occupancy.value for occupancy in policy.allowed_from),
        "result": policy.result.value,
    }


def _execution_contract_projection(contract: ExecutionContract) -> dict[str, JsonValue]:
    if type(contract) is not ExecutionContract:
        raise TypeError("execution contract must be exactly ExecutionContract")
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
        raise TypeError("replace intent must be exactly Replace")
    _require_hash(payload_value_root, "payload_value_root")
    if type(intent.target) is not NodeTarget:
        raise TypeError("replace target must be exactly NodeTarget")
    return leaf_hash(
        _REPLACE_ACTION_DOMAIN,
        {
            "kind": intent.kind.value,
            "target": _address_projection(intent.target.address),
            "payload_value_root": payload_value_root,
            "contract": _execution_contract_projection(intent.contract),
        },
    )


def _assemble_exact_section_replace(*, label: str, payload: IRNode) -> Replace:
    if type(payload) is not IRNode:
        raise TypeError("replace payload must be exactly IRNode")
    if payload.kind is not IRNodeKind.SECTION:
        raise ValueError("exact whole-section replace requires a SECTION payload")
    if payload.label != label:
        raise ValueError("replace payload label does not match member label")
    return Replace(
        kind=IntentKind.REPLACE,
        target=NodeTarget(LegalAddress(path=(("section", label),))),
        payload=cast(_IRNodeLike, payload),
        contract=_exact_section_replace_contract(),
    )


def _detach_attrs_inclusive_payload(
    payload_ir: IRNode,
) -> tuple[IRNode | None, str | None, str]:
    """Deeply detach one attrs-inclusive payload via Core capture/reconstruct.

    ``ImmutableIRStateSnapshot`` is used only as a transient bounded capture
    engine.  The retained owner is the reconstructed ``IRNode`` plus a
    Finland-local payload-value root — never the snapshot carrier.
    """

    if type(payload_ir) is not IRNode:
        return None, None, "payload IR has the wrong type"
    try:
        snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=payload_ir)
        detached = snapshot.to_ir_node()
    except (IRStateSnapshotError, TypeError, ValueError) as error:
        detail = _safe_exception_detail(error, "attrs-inclusive payload closure failed")
        return None, None, detail
    if detached is payload_ir:
        return None, None, "payload detachment retained the live lookup alias"
    try:
        root = _payload_value_root(detached)
    except (TypeError, ValueError) as error:
        detail = _safe_exception_detail(error, "payload value root failed")
        return None, None, detail
    return detached, root, "attrs-inclusive payload value detached"


def _coordinate_member_root(member: FinlandSourceCoordinateMember) -> str:
    """Commit every field of one formula-coordinate member observation."""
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


def _digest_or_none(value: str | None) -> str | None:
    """Retain a valid supplied digest as evidence, never coerce bad input."""
    if value is None or type(value) is not str:
        return None
    try:
        return _require_hash(value, "detached evidence root")
    except ValueError:
        return None


def _member_identity_digest(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    label: str,
    byte_span: tuple[int, int] | None,
    quote_hash: str | None,
    formula_account_root: str,
    member_reference: SourceExpressionMemberReference | None,
    source_expression_observation_root: str | None,
    coordinate_observation_root: str | None,
    coordinate_member_root: str | None,
) -> str:
    return leaf_hash(
        _IDENTITY_DOMAIN,
        {
            "affecting_work_id": request.affecting_work_id,
            "affected_work_id": request.affected_work_id,
            "label": label,
            "byte_span": list(byte_span) if byte_span is not None else None,
            "quote_hash": quote_hash,
            "formula_account_evidence_root": formula_account_root,
            "source_expression_observation_root": source_expression_observation_root,
            "source_expression_member_root": (
                None
                if member_reference is None
                else source_expression_member_root(member_reference)
            ),
            "coordinate_observation_root": coordinate_observation_root,
            "coordinate_member_root": coordinate_member_root,
            "request_expected_action": request.source_expression_request.expected_action.value,
            "request_expected_labels": list(request.source_expression_request.expected_labels),
            "member_label": (
                None if member_reference is None else member_reference.label
            ),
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


def _address_projection(address: LegalAddress) -> dict[str, JsonValue]:
    if type(address) is not LegalAddress:
        raise TypeError("payload binding address must be exactly LegalAddress")
    return {
        "root": address.root,
        "path": [list(step) for step in address.path],
        "ordinals": [list(pair) for pair in address.ordinals],
        "special": address.special.value if address.special is not None else None,
    }


def _binding_projection(binding: PayloadRealizationBinding) -> dict[str, JsonValue]:
    if type(binding) is not PayloadRealizationBinding:
        raise TypeError("payload binding must be exactly PayloadRealizationBinding")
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
            None
            if digest is None
            else {
                "digest_algorithm": digest.digest_algorithm,
                "digest": digest.digest,
            }
        ),
        "proof_refs": list(binding.proof_refs),
        "blocking_residual": binding.blocking_residual,
        "validator_rule_id": binding.validator_rule_id,
    }


def _raw_lookup_projection(lookup: SourcePayloadLookupResult) -> dict[str, JsonValue]:
    if type(lookup) is not SourcePayloadLookupResult:
        raise TypeError("payload lookup must be exactly SourcePayloadLookupResult")
    return {
        "lookup_status": lookup.lookup_status,
        "body_lookup_status": lookup.body_lookup_status,
        "query": {
            "unit_kind": lookup.query.unit_kind,
            "label": lookup.query.label,
            "chapter": lookup.query.chapter,
            "part": lookup.query.part,
        },
        "candidate_unit_ids": [candidate.unit_id for candidate in lookup.body_candidates],
        "payload_basis": lookup.payload_basis,
        "payload_binding": (
            None
            if lookup.payload_binding is None
            else _binding_projection(lookup.payload_binding)
        ),
    }


@dataclass(frozen=True, slots=True)
class FinlandMemberPayloadLookupQuery:
    """Detached query fields retained by a member binding observation."""

    unit_kind: str
    label: str
    chapter: str | None = None
    part: str | None = None

    def __post_init__(self) -> None:
        if type(self.unit_kind) is not str or not self.unit_kind:
            raise TypeError("lookup query unit_kind must be non-empty text")
        if type(self.label) is not str or not self.label:
            raise TypeError("lookup query label must be non-empty text")
        for name in ("chapter", "part"):
            value = getattr(self, name)
            if value is not None and (type(value) is not str or not value):
                raise TypeError(f"lookup query {name} must be text or None")


@dataclass(frozen=True, slots=True)
class FinlandMemberPayloadLookupObservation:
    """Detached lookup verdict with no payload IR or source tree retention."""

    lookup_status: str
    body_lookup_status: str
    query: FinlandMemberPayloadLookupQuery
    candidate_unit_ids: tuple[str, ...]
    payload_basis: str
    binding: PayloadRealizationBinding

    def __post_init__(self) -> None:
        if self.lookup_status not in {"unique", "missing", "ambiguous"}:
            raise ValueError("lookup observation has an unknown lookup status")
        if self.body_lookup_status not in {"unique", "missing", "ambiguous"}:
            raise ValueError("lookup observation has an unknown body status")
        if type(self.query) is not FinlandMemberPayloadLookupQuery:
            raise TypeError("lookup observation query must be exactly typed")
        if type(self.candidate_unit_ids) is not tuple or any(
            type(value) is not str or not value for value in self.candidate_unit_ids
        ):
            raise TypeError("lookup observation candidate ids must be non-empty strings")
        if type(self.payload_basis) is not str or not self.payload_basis:
            raise TypeError("lookup observation payload basis must be non-empty text")
        if type(self.binding) is not PayloadRealizationBinding:
            raise TypeError("lookup observation binding must be exactly typed")


def _lookup_projection(lookup: FinlandMemberPayloadLookupObservation) -> dict[str, JsonValue]:
    if type(lookup) is not FinlandMemberPayloadLookupObservation:
        raise TypeError("payload lookup observation must be exactly typed")
    query = lookup.query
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


@dataclass(frozen=True, slots=True)
class FinlandMemberPayloadBindingObservation:
    """Exact source binding and lookup value, without a payload value owner."""

    formula_source_artifact_id: str
    formula_source_revision_id: str
    formula_manifestation_id: str
    formula_occurrence_id: str
    operation_address: LegalAddress
    binding: PayloadRealizationBinding
    lookup: FinlandMemberPayloadLookupObservation
    native_source_digest: DigestWitness
    payload_expression_digest: DigestWitness
    observation_root: str = field(init=False)

    def __post_init__(self) -> None:
        for name in (
            "formula_source_artifact_id",
            "formula_source_revision_id",
            "formula_manifestation_id",
            "formula_occurrence_id",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value:
                raise TypeError(f"{name} must be non-empty text")
        _require_hash(self.formula_source_revision_id, "formula_source_revision_id")
        if type(self.operation_address) is not LegalAddress:
            raise TypeError("operation_address must be exactly LegalAddress")
        if type(self.binding) is not PayloadRealizationBinding:
            raise TypeError("binding must be exactly PayloadRealizationBinding")
        if type(self.lookup) is not FinlandMemberPayloadLookupObservation:
            raise TypeError("lookup must be exactly FinlandMemberPayloadLookupObservation")
        if type(self.native_source_digest) is not DigestWitness:
            raise TypeError("native_source_digest must be exactly DigestWitness")
        if type(self.payload_expression_digest) is not DigestWitness:
            raise TypeError("payload_expression_digest must be exactly DigestWitness")
        if self.lookup.binding != self.binding:
            raise ValueError("lookup payload binding does not equal its binding projection")
        if (
            len(self.binding.legal_target.path) != 1
            or self.binding.legal_target.path[0][0] != "section"
            or type(self.binding.legal_target.path[0][1]) is not str
        ):
            raise ValueError("binding address must identify one section")
        expected = LegalAddress(path=(("section", self.binding.legal_target.path[0][1]),))
        if self.operation_address != expected or self.binding.legal_target != expected:
            raise ValueError("operation and binding addresses must be the exact section target")
        object.__setattr__(
            self,
            "observation_root",
            leaf_hash(
                _BINDING_OBSERVATION_DOMAIN,
                {
                    "formula_source_artifact_id": self.formula_source_artifact_id,
                    "formula_source_revision_id": self.formula_source_revision_id,
                    "formula_manifestation_id": self.formula_manifestation_id,
                    "formula_occurrence_id": self.formula_occurrence_id,
                    "operation_address": _address_projection(self.operation_address),
                    "binding": _binding_projection(self.binding),
                    "lookup": _lookup_projection(self.lookup),
                    "native_source_digest": self.native_source_digest.to_dict(),
                    "payload_expression_digest": self.payload_expression_digest.to_dict(),
                },
            ),
        )

@dataclass(frozen=True, slots=True)
class FinlandMemberPayloadLookupAttempt:
    """Complete detached terminal for one ordered member lookup."""

    source_order: int
    member_label: str
    chapter_scope: str | None
    part_scope: str | None
    member_reference: SourceExpressionMemberReference | None
    payload_binding_observation: FinlandMemberPayloadBindingObservation | None
    detached_payload: IRNode | None
    payload_value_root: str | None
    failure: FinlandMemberPayloadLookupFailure | None
    terminal: FinlandMemberPayloadLookupTerminal
    attempt_root: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.source_order) is not int or self.source_order < 0:
            raise ValueError("lookup attempt order must be non-negative")
        if type(self.member_label) is not str or not self.member_label:
            raise TypeError("lookup attempt member label must be non-empty text")
        for name in ("chapter_scope", "part_scope"):
            value = getattr(self, name)
            if value is not None and (type(value) is not str or not value):
                raise TypeError(f"lookup attempt {name} must be text or None")
        if self.member_reference is not None:
            if type(self.member_reference) is not SourceExpressionMemberReference:
                raise TypeError("lookup attempt member reference must be exactly typed")
            if (
                self.member_reference.label != self.member_label
                or self.member_reference.chapter_scope.value != self.chapter_scope
                or self.member_reference.part_scope.value != self.part_scope
            ):
                raise ValueError("lookup attempt member coordinate does not join reference")
            if (
                self.member_reference.source_order != self.source_order
                and self.terminal is not FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE
            ):
                raise ValueError("lookup attempt member order does not join terminal")
        if self.payload_binding_observation is not None and type(
            self.payload_binding_observation
        ) is not FinlandMemberPayloadBindingObservation:
            raise TypeError("lookup attempt binding observation must be exactly typed")
        if self.detached_payload is not None and type(self.detached_payload) is not IRNode:
            raise TypeError("lookup attempt detached payload must be exactly IRNode")
        if self.payload_value_root is not None:
            _require_hash(self.payload_value_root, "payload_value_root")
        if (self.detached_payload is None) != (self.payload_value_root is None):
            raise ValueError("detached payload and payload value root must be co-present")
        if (
            self.detached_payload is not None
            and self.payload_value_root is not None
            and self.payload_value_root != _payload_value_root(self.detached_payload)
        ):
            raise ValueError("detached payload value root is not reproducible")
        if self.failure is not None and type(self.failure) is not FinlandMemberPayloadLookupFailure:
            raise TypeError("lookup attempt failure must be exactly typed")
        if type(self.terminal) is not FinlandMemberPayloadLookupTerminal:
            raise TypeError("lookup attempt terminal must be exactly typed")
        if self.terminal is FinlandMemberPayloadLookupTerminal.OBSERVED:
            if (
                self.member_reference is None
                or self.payload_binding_observation is None
                or self.detached_payload is None
                or self.payload_value_root is None
            ):
                raise ValueError(
                    "observed attempt must carry member, binding observation, and "
                    "detached payload value"
                )
            if self.failure is not None:
                raise ValueError("observed attempt cannot carry failure evidence")
            if (
                self.detached_payload.kind is not IRNodeKind.SECTION
                or self.detached_payload.label != self.member_label
            ):
                raise ValueError("observed detached payload must be the exact section value")
        elif self.terminal is FinlandMemberPayloadLookupTerminal.MISSING:
            if self.member_reference is not None:
                raise ValueError("missing attempt cannot carry a produced member reference")
            if self.chapter_scope is not None or self.part_scope is not None:
                raise ValueError("missing attempt cannot carry produced member coordinates")
            if self.payload_binding_observation is not None:
                raise ValueError("missing attempt cannot carry binding evidence")
            if self.detached_payload is not None or self.payload_value_root is not None:
                raise ValueError("missing attempt cannot carry detached payload")
            if self.failure is None:
                raise ValueError("missing attempt must carry only typed failure evidence")
        elif self.terminal in {
            FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
            FinlandMemberPayloadLookupTerminal.PAYLOAD_LOOKUP_FAILURE,
            FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
        }:
            if (
                self.payload_binding_observation is not None
                or self.detached_payload is not None
                or self.payload_value_root is not None
                or self.failure is None
            ):
                raise ValueError("failed attempt must carry only typed failure evidence")
        elif self.terminal is FinlandMemberPayloadLookupTerminal.EXCESS:
            if (
                self.member_reference is None
                or self.payload_binding_observation is None
                or self.failure is None
            ):
                raise ValueError(
                    "excess attempt requires member, binding observation, and terminal evidence"
                )
            if self.detached_payload is not None or self.payload_value_root is not None:
                raise ValueError("excess attempt cannot carry detached payload ownership")
        object.__setattr__(
            self,
            "attempt_root",
            leaf_hash(
                _LOOKUP_ATTEMPT_DOMAIN,
                {
                    "source_order": self.source_order,
                    "member_label": self.member_label,
                    "chapter_scope": self.chapter_scope,
                    "part_scope": self.part_scope,
                    "member_root": (
                        None
                        if self.member_reference is None
                        else source_expression_member_root(self.member_reference)
                    ),
                    "payload_binding_observation_root": (
                        None
                        if self.payload_binding_observation is None
                        else self.payload_binding_observation.observation_root
                    ),
                    "payload_value_root": self.payload_value_root,
                    "failure_root": (
                        None if self.failure is None else self.failure.failure_root
                    ),
                    "terminal": self.terminal.value,
                },
            ),
        )


def _detached_binding(binding: PayloadRealizationBinding) -> PayloadRealizationBinding:
    if type(binding) is not PayloadRealizationBinding:
        raise TypeError("binding must be exactly PayloadRealizationBinding")
    return PayloadRealizationBinding(
        effect_occurrence_id=binding.effect_occurrence_id,
        legal_target=binding.legal_target,
        payload_expression_ref=binding.payload_expression_ref,
        payload_source_address=binding.payload_source_address,
        payload_source_unit_id=binding.payload_source_unit_id,
        relation=binding.relation,
        binding_status=binding.binding_status,
        payload_subtree_digest=binding.payload_subtree_digest,
        proof_refs=tuple(binding.proof_refs),
        blocking_residual=binding.blocking_residual,
        validator_rule_id=binding.validator_rule_id,
    )


def _detached_lookup_observation(
    *, binding: PayloadRealizationBinding, lookup: SourcePayloadLookupResult
) -> FinlandMemberPayloadLookupObservation:
    if type(lookup) is not SourcePayloadLookupResult:
        raise TypeError("lookup must be exactly SourcePayloadLookupResult")
    detached_binding = _detached_binding(binding)
    if lookup.payload_binding != binding:
        raise ValueError("payload lookup does not carry the producer binding")
    query = lookup.query
    return FinlandMemberPayloadLookupObservation(
        lookup_status=lookup.lookup_status,
        body_lookup_status=lookup.body_lookup_status,
        query=FinlandMemberPayloadLookupQuery(
            unit_kind=query.unit_kind,
            label=query.label,
            chapter=query.chapter,
            part=query.part,
        ),
        candidate_unit_ids=tuple(candidate.unit_id for candidate in lookup.body_candidates),
        payload_basis=lookup.payload_basis,
        binding=detached_binding,
    )


def _detached_binding_observation(
    observation: FinlandMemberPayloadBindingObservation,
) -> FinlandMemberPayloadBindingObservation:
    if type(observation) is not FinlandMemberPayloadBindingObservation:
        raise TypeError("binding observation must be exactly typed")
    binding = _detached_binding(observation.binding)
    lookup = observation.lookup
    detached_lookup = FinlandMemberPayloadLookupObservation(
        lookup_status=lookup.lookup_status,
        body_lookup_status=lookup.body_lookup_status,
        query=lookup.query,
        candidate_unit_ids=tuple(lookup.candidate_unit_ids),
        payload_basis=lookup.payload_basis,
        binding=binding,
    )
    return FinlandMemberPayloadBindingObservation(
        formula_source_artifact_id=observation.formula_source_artifact_id,
        formula_source_revision_id=observation.formula_source_revision_id,
        formula_manifestation_id=observation.formula_manifestation_id,
        formula_occurrence_id=observation.formula_occurrence_id,
        operation_address=observation.operation_address,
        binding=binding,
        lookup=detached_lookup,
        native_source_digest=observation.native_source_digest,
        payload_expression_digest=observation.payload_expression_digest,
    )


@dataclass(frozen=True, slots=True)
class FinlandMemberPayloadLookupAccount:
    """Complete exact-order account of expected and excess attempts."""

    expected_count: int
    supplied_count: int
    missing_count: int
    attempts: tuple[FinlandMemberPayloadLookupAttempt, ...]
    account_root: str = field(init=False)

    def __post_init__(self) -> None:
        if (
            type(self.expected_count) is not int
            or self.expected_count < 1
            or self.expected_count > _MAX_MEMBER_LABELS
        ):
            raise ValueError("lookup account expected count must be a bounded positive int")
        if type(self.supplied_count) is not int or self.supplied_count < 0:
            raise ValueError("lookup account supplied count must be non-negative")
        if type(self.missing_count) is not int or self.missing_count < 0:
            raise ValueError("lookup account missing count must be non-negative")
        if type(self.attempts) is not tuple:
            raise TypeError("lookup account attempts must be a tuple")
        excess_count = max(0, self.supplied_count - self.expected_count)
        if len(self.attempts) != self.expected_count + excess_count:
            raise ValueError("lookup account must retain expected and excess attempts")
        if any(type(attempt) is not FinlandMemberPayloadLookupAttempt for attempt in self.attempts):
            raise TypeError("lookup account attempts must be exactly typed")
        if tuple(attempt.source_order for attempt in self.attempts) != tuple(
            range(len(self.attempts))
        ):
            raise ValueError("lookup account attempt order is not exact")
        expected_attempts = self.attempts[: self.expected_count]
        excess_attempts = self.attempts[self.expected_count :]
        missing_slots = sum(
            attempt.member_reference is None for attempt in expected_attempts
        )
        missing_terminals = tuple(
            attempt
            for attempt in expected_attempts
            if attempt.terminal is FinlandMemberPayloadLookupTerminal.MISSING
        )
        if self.missing_count != missing_slots:
            raise ValueError("lookup account missing rows are not conserved")
        if missing_terminals and self.missing_count < len(missing_terminals):
            raise ValueError("missing attempt requires exactly one missing unit")
        if self.missing_count == 0 and missing_terminals:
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
            raise ValueError("lookup account excess rows are not conserved")
        if excess_attempts and self.missing_count != 0:
            raise ValueError("excess is the sole out-of-denominator row and has zero missing count")
        if self.supplied_count != self.expected_count - self.missing_count + excess_count:
            raise ValueError("lookup account count does not match attempts")
        object.__setattr__(
            self,
            "account_root",
            leaf_hash(
                "fi.amendment_member_payload_lookup_account.v2",
                {
                    "expected_count": self.expected_count,
                    "supplied_count": self.supplied_count,
                    "missing_count": self.missing_count,
                    "attempts": [
                        {
                            "source_order": attempt.source_order,
                            "member_label": attempt.member_label,
                            "attempt_root": attempt.attempt_root,
                            "terminal": attempt.terminal.value,
                        }
                        for attempt in self.attempts
                    ],
                },
            ),
        )

def _detached_lookup_attempt(
    *,
    order: int,
    member: SourceExpressionMemberReference | None,
    expected_labels: tuple[str, ...],
    terminal: FinlandMemberPayloadLookupTerminal,
    payload_binding_observation: FinlandMemberPayloadBindingObservation | None = None,
    detached_payload: IRNode | None = None,
    payload_value_root: str | None = None,
    failure: FinlandMemberPayloadLookupFailure | None = None,
) -> FinlandMemberPayloadLookupAttempt:
    if type(expected_labels) is not tuple or not expected_labels:
        raise ValueError("detached lookup requires non-empty expected_labels")
    if member is None:
        label = expected_labels[order] if order < len(expected_labels) else "excess"
        chapter = None
        part = None
    else:
        label = member.label
        chapter = member.chapter_scope.value
        part = member.part_scope.value
    if payload_binding_observation is not None:
        payload_binding_observation = _detached_binding_observation(
            payload_binding_observation
        )
    return FinlandMemberPayloadLookupAttempt(
        source_order=order,
        member_label=label,
        chapter_scope=chapter,
        part_scope=part,
        member_reference=member,
        payload_binding_observation=payload_binding_observation,
        detached_payload=detached_payload,
        payload_value_root=payload_value_root,
        failure=failure,
        terminal=terminal,
    )


def _residualize_lookup_account(
    account: FinlandMemberPayloadLookupAccount,
    detail: str,
) -> FinlandMemberPayloadLookupAccount:
    """Turn observed rows into typed residuals after an upstream join failure."""

    attempts = tuple(
        replace(
            attempt,
            payload_binding_observation=None,
            detached_payload=None,
            payload_value_root=None,
            failure=FinlandMemberPayloadLookupFailure(
                phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
                exception_type="SourceAccountIntegrity",
                detail=detail[:200] or "source account integrity failed",
            ),
            terminal=FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
        )
        if attempt.terminal is FinlandMemberPayloadLookupTerminal.OBSERVED
        else attempt
        for attempt in account.attempts
    )
    return FinlandMemberPayloadLookupAccount(
        expected_count=account.expected_count,
        supplied_count=account.supplied_count,
        missing_count=account.missing_count,
        attempts=attempts,
    )


@dataclass(frozen=True, slots=True)
class FinlandAmendmentMemberEffect:
    """One seeded member's identity, closed Replace value, and terminal."""

    label: str
    member_identity: str
    source_byte_span: tuple[int, int] | None
    quote_hash: str | None
    member_reference: SourceExpressionMemberReference | None
    source_expression_observation_root: str | None
    coordinate_observation_root: str | None
    coordinate_member: FinlandSourceCoordinateMember | None
    payload_binding_observation: FinlandMemberPayloadBindingObservation | None
    payload: IRNode | None
    payload_value_root: str | None
    replace_intent: Replace | None
    disposition: FinlandAmendmentMemberDisposition
    detail: str
    idempotence_proposition: FinlandExactReplaceIdempotenceProposition | None = None
    source_expression_member_root: str | None = field(init=False)
    coordinate_member_root: str | None = field(init=False)
    replace_action_root: str | None = field(init=False)
    effect_root: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.label) is not str or not self.label or not self.label.strip() or len(self.label) > 80:
            raise ValueError("member label must be non-empty bounded text")
        _require_hash(self.member_identity, "member_identity")
        _optional_hash(
            self.source_expression_observation_root,
            "source_expression_observation_root",
        )
        _optional_hash(self.coordinate_observation_root, "coordinate_observation_root")
        if self.member_reference is not None:
            if type(self.member_reference) is not SourceExpressionMemberReference:
                raise TypeError("member_reference must be exactly SourceExpressionMemberReference")
            if self.member_reference.label != self.label:
                raise ValueError("member reference label does not match member label")
            computed_member_root = source_expression_member_root(self.member_reference)
        else:
            computed_member_root = None
        if self.coordinate_member is not None:
            if type(self.coordinate_member) is not FinlandSourceCoordinateMember:
                raise TypeError(
                    "coordinate_member must be exactly FinlandSourceCoordinateMember"
                )
            if self.coordinate_member.label != self.label:
                raise ValueError("coordinate member label does not match member label")
            computed_coordinate_root = _coordinate_member_root(self.coordinate_member)
            if self.coordinate_member.source_byte_span.contiguous != self.source_byte_span:
                raise ValueError("member source span disagrees with coordinate member")
            if self.coordinate_member.quote_hash != self.quote_hash:
                raise ValueError("member quote hash disagrees with coordinate member")
        else:
            computed_coordinate_root = None
            if self.source_byte_span is not None or self.quote_hash is not None:
                raise ValueError("detached source coordinates require a coordinate member")
        object.__setattr__(self, "source_expression_member_root", computed_member_root)
        object.__setattr__(self, "coordinate_member_root", computed_coordinate_root)
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("member detail must be non-empty text of at most 400 characters")
        if self.payload is not None and type(self.payload) is not IRNode:
            raise TypeError("member payload must be exactly IRNode")
        if self.payload_value_root is not None:
            _require_hash(self.payload_value_root, "payload_value_root")
        if (self.payload is None) != (self.payload_value_root is None):
            raise ValueError("member payload and payload value root must be co-present")
        if self.replace_intent is not None and type(self.replace_intent) is not Replace:
            raise TypeError("member replace_intent must be exactly Replace")
        if (
            self.idempotence_proposition is not None
            and type(self.idempotence_proposition)
            is not FinlandExactReplaceIdempotenceProposition
        ):
            raise TypeError("member idempotence proposition must be exactly typed")
        if self.disposition is FinlandAmendmentMemberDisposition.ACCEPTED:
            if (
                self.payload_binding_observation is None
                or self.payload is None
                or self.payload_value_root is None
                or self.replace_intent is None
            ):
                raise ValueError("an accepted member requires binding, payload, and Replace")
            if self.payload_value_root != _payload_value_root(self.payload):
                raise ValueError("accepted payload value root is not reproducible")
            if not _payload_values_join(
                self.replace_intent.payload,
                self.payload,
                expected_root=self.payload_value_root,
            ):
                raise ValueError(
                    "Replace payload must equal the accepted member payload value and root"
                )
            if type(self.replace_intent.target) is not NodeTarget:
                raise TypeError("accepted Replace target must be NodeTarget")
            expected_target = LegalAddress(path=(("section", self.label),))
            if self.replace_intent.target.address != expected_target:
                raise ValueError("accepted Replace target must be the exact section NodeTarget")
            if self.replace_intent.kind is not IntentKind.REPLACE:
                raise ValueError("accepted intent must be exactly REPLACE")
            if self.replace_intent.contract != _exact_section_replace_contract():
                raise ValueError("accepted Replace contract is not the exact section contract")
            if (
                self.payload.kind is not IRNodeKind.SECTION
                or self.payload.label != self.label
            ):
                raise ValueError("accepted payload must be the exact section IR value")
            computed_replace_root = _replace_action_root(
                intent=self.replace_intent,
                payload_value_root=self.payload_value_root,
            )
            if self.source_expression_member_root is None:
                raise ValueError(
                    "accepted member requires a source-expression member witness"
                )
            if self.idempotence_proposition is None:
                raise ValueError(
                    "accepted member requires its source-owned idempotence proposition"
                )
            expected_proposition = FinlandExactReplaceIdempotenceProposition(
                member_identity=self.member_identity,
                source_expression_member_root=self.source_expression_member_root,
                replace_action_root=computed_replace_root,
                payload_value_root=self.payload_value_root,
                intent_kind=self.replace_intent.kind,
                target_kind=FinlandExactReplaceTargetKind.NODE_TARGET,
                target_path=self.replace_intent.target.address.path,
                equality_rule=FinlandExactReplaceEqualityRule.PAYLOAD_EQUALS_SELECTED_PRESTATE,
            )
            if self.idempotence_proposition != expected_proposition:
                raise ValueError(
                    "accepted member idempotence proposition does not join its action"
                )
        elif self.disposition is FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED:
            if self.payload_binding_observation is None:
                raise ValueError("an uncomputed member requires a binding observation")
            if (
                self.payload is not None
                or self.payload_value_root is not None
                or self.replace_intent is not None
            ):
                raise ValueError("an uncomputed member cannot carry a closed payload or Replace")
            if self.idempotence_proposition is not None:
                raise ValueError("an uncomputed member cannot carry idempotence proof")
            computed_replace_root = None
        else:
            if self.payload_binding_observation is not None:
                raise ValueError("only accepted/uncomputed members may carry a binding observation")
            if (
                self.payload is not None
                or self.payload_value_root is not None
                or self.replace_intent is not None
            ):
                raise ValueError("residual members cannot carry a closed payload or Replace")
            if self.idempotence_proposition is not None:
                raise ValueError("residual members cannot carry idempotence proof")
            computed_replace_root = None
        object.__setattr__(self, "replace_action_root", computed_replace_root)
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
                    "source_expression_observation_root": self.source_expression_observation_root,
                    "source_expression_member_root": self.source_expression_member_root,
                    "coordinate_observation_root": self.coordinate_observation_root,
                    "coordinate_member_root": self.coordinate_member_root,
                    "payload_binding_observation_root": (
                        None
                        if self.payload_binding_observation is None
                        else self.payload_binding_observation.observation_root
                    ),
                    "payload_value_root": self.payload_value_root,
                    "replace_action_root": self.replace_action_root,
                    "idempotence_proposition_root": (
                        None
                        if self.idempotence_proposition is None
                        else self.idempotence_proposition.proposition_root
                    ),
                    "disposition": self.disposition.value,
                    "detail": self.detail,
                },
            ),
        )

    @property
    def authorizes_mutation(self) -> bool:
        return False


def _formula_account_invalid_commitments(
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


@dataclass(frozen=True, slots=True)
class FinlandAmendmentMemberEffectPopulation:
    """Total two-member account for one opted-in formula."""

    request: FinlandSourceFormulaOccurrenceRequest
    formula_account: FinlandSourceFormulaOccurrenceAccount | None
    source_expression_observation_root: str | None
    coordinate_observation_root: str | None
    members: tuple[FinlandAmendmentMemberEffect, ...]
    coverage_total: int
    coverage_owned: int
    coverage_residual: int
    payload_lookup_account: FinlandMemberPayloadLookupAccount
    invalid_input_commitments: tuple[FinlandMemberInvalidInputCommitment, ...] = ()
    population_root: str = field(init=False)

    @property
    def formula_account_root(self) -> str:
        if self.formula_account is not None:
            return self.formula_account.evidence_root
        formula_commitments = _formula_account_invalid_commitments(
            self.invalid_input_commitments
        )
        if len(formula_commitments) != 1:
            raise ValueError("absent formula account is missing its invalid projection")
        return _formula_join_root_from_invalid_commitment(formula_commitments[0])

    @property
    def formula_source_revision_id(self) -> str | None:
        if self.formula_account is None:
            return None
        occurrence = self.formula_account.occurrence
        return None if occurrence is None else occurrence.source_revision_id

    @property
    def formula_manifestation_id(self) -> str | None:
        if self.formula_account is None:
            return None
        occurrence = self.formula_account.occurrence
        return None if occurrence is None else occurrence.manifestation_id

    @property
    def formula_occurrence_id(self) -> str | None:
        if self.formula_account is None:
            return None
        occurrence = self.formula_account.occurrence
        return None if occurrence is None else occurrence.physical_occurrence_id

    def __post_init__(self) -> None:
        validate_finland_source_formula_occurrence_request(self.request)
        if type(self.invalid_input_commitments) is not tuple:
            raise TypeError("invalid_input_commitments must be exactly tuple")
        if any(
            type(commitment) is not FinlandMemberInvalidInputCommitment
            for commitment in self.invalid_input_commitments
        ):
            raise TypeError("invalid input commitments must be typed carriers")
        formula_commitments = _formula_account_invalid_commitments(
            self.invalid_input_commitments
        )
        if self.formula_account is None:
            if len(formula_commitments) != 1:
                raise ValueError(
                    "absent formula account requires exactly one invalid formula projection"
                )
        else:
            if type(self.formula_account) is not FinlandSourceFormulaOccurrenceAccount:
                raise TypeError("formula_account must be exactly typed")
            if formula_commitments:
                raise ValueError(
                    "valid formula account cannot coexist with an invalid formula projection"
                )
            _require_hash(self.formula_account.evidence_root, "formula_account_root")
        _optional_hash(
            self.source_expression_observation_root,
            "source_expression_observation_root",
        )
        _optional_hash(self.coordinate_observation_root, "coordinate_observation_root")
        if type(self.payload_lookup_account) is not FinlandMemberPayloadLookupAccount:
            raise TypeError("payload_lookup_account must be exactly typed")
        expected_labels = _request_member_labels(self.request)
        if type(self.members) is not tuple or len(self.members) != len(expected_labels):
            raise ValueError("population must account for every request expected label")
        if self.formula_account is None and any(
            member.disposition is not FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
            for member in self.members
        ):
            raise ValueError("invalid formula projection requires integrity terminals")
        labels = tuple(member.label for member in self.members)
        if labels != expected_labels:
            raise ValueError("population members must be the request labels in source order")
        identities = tuple(member.member_identity for member in self.members)
        if len(set(identities)) != len(expected_labels):
            raise ValueError("seeded members must remain identity-distinct")
        if any(
            member.source_expression_observation_root
            != self.source_expression_observation_root
            for member in self.members
        ):
            raise ValueError("members must join one source-expression observation root")
        if any(
            member.coordinate_observation_root != self.coordinate_observation_root
            for member in self.members
        ):
            raise ValueError("members must join one coordinate observation root")
        if self.coverage_total != len(expected_labels):
            raise ValueError("population coverage total must equal request member count")
        if self.coverage_owned + self.coverage_residual != len(expected_labels):
            raise ValueError("population coverage must partition the request members")
        owned_from_terminals = sum(
            1
            for member in self.members
            if member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED
        )
        if self.coverage_owned != owned_from_terminals:
            raise ValueError("coverage_owned must equal accepted member count")
        object.__setattr__(
            self,
            "population_root",
            leaf_hash(
                _POPULATION_DOMAIN,
                {
                    "formula_account_evidence_root": (
                        None
                        if self.formula_account is None
                        else self.formula_account.evidence_root
                    ),
                    "source_expression_observation_root": self.source_expression_observation_root,
                    "coordinate_observation_root": self.coordinate_observation_root,
                    "request_expected_action": self.request.source_expression_request.expected_action.value,
                    "request_expected_labels": list(self.request.source_expression_request.expected_labels),
                    "member_effect_roots": [member.effect_root for member in self.members],
                    "coverage_total": self.coverage_total,
                    "coverage_owned": self.coverage_owned,
                    "coverage_residual": self.coverage_residual,
                    "payload_lookup_account_root": self.payload_lookup_account.account_root,
                    "invalid_input_commitment_roots": [
                        commitment.commitment_root
                        for commitment in self.invalid_input_commitments
                    ],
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
    source_expression_observation_root: str | None = None,
    coordinate_observation_root: str | None = None,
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
            source_expression_observation_root=source_expression_observation_root,
            coordinate_observation_root=coordinate_observation_root,
            coordinate_member_root=(
                None
                if coordinate_member is None
                else _coordinate_member_root(coordinate_member)
            ),
        ),
        source_byte_span=byte_span,
        quote_hash=quote_hash,
        member_reference=member_reference,
        source_expression_observation_root=source_expression_observation_root,
        coordinate_observation_root=coordinate_observation_root,
        coordinate_member=coordinate_member,
        payload_binding_observation=None,
        payload=None,
        payload_value_root=None,
        replace_intent=None,
        disposition=disposition,
        detail=detail[:400],
    )


def _observed_expression_members(
    population: SourceExpressionPopulation | None,
) -> tuple[SourceExpressionMemberReference, ...]:
    if population is None or not population.expressions:
        return ()
    expression = population.expressions[0]
    return expression.members


def _observed_coordinate_members(
    observation: FinlandSourceCoordinateObservation | None,
) -> tuple[FinlandSourceCoordinateMember, ...]:
    if (
        observation is None
        or observation.observation_status is not FinlandSourceCoordinateStatus.VERIFIED
        or observation.provenance is None
    ):
        return ()
    provenance = observation.provenance
    if type(provenance) is not FinlandSourceCoordinateProvenance:
        return ()
    members = provenance.members
    if type(members) is not tuple or any(
        type(member) is not FinlandSourceCoordinateMember for member in members
    ):
        return ()
    return members


def _hash_digest(value: str) -> str:
    candidate = value if value.startswith("sha256:") else f"sha256:{value}"
    return _require_hash(candidate, "semantic_ir_hash")


def _bounded_integrity_detail(causes: list[str]) -> str:
    """Retain all observed source-account causes in one typed member terminal."""
    if not causes:
        return "source-account integrity failed"
    return ("source-account integrity failed: " + "; ".join(causes))[:400]


def _validate_source_expression_input(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    population: SourceExpressionPopulation | None,
) -> tuple[
    str | None,
    tuple[SourceExpressionMemberReference, ...],
    list[str],
    tuple[FinlandMemberInvalidInputCommitment, ...],
]:
    """Validate the parser account before deriving member binding observations."""
    if population is None:
        return None, (), [], ()
    if type(population) is not SourceExpressionPopulation:
        commitment = _invalid_input_commitment(
            input_kind=FinlandMemberInvalidInputKind.SOURCE_EXPRESSION_POPULATION,
            failure_code=FinlandMemberInvalidInputCode.SOURCE_EXPRESSION_POPULATION_INVALID,
            supplied_root=None,
            recomputed_root=None,
        )
        return (
            commitment.commitment_root,
            (),
            ["source-expression population has the wrong type"],
            (commitment,),
        )
    supplied_root = _digest_or_none(population.observation_root)
    recomputed_root: str | None = None
    try:
        validate_source_expression_population(population)
    except (AttributeError, TypeError, ValueError) as error:
        try:
            recomputed_root = _digest_or_none(population.recompute_observation_root())
        except (AttributeError, TypeError, ValueError):
            recomputed_root = None
        commitment = _invalid_input_commitment(
            input_kind=FinlandMemberInvalidInputKind.SOURCE_EXPRESSION_POPULATION,
            failure_code=FinlandMemberInvalidInputCode.SOURCE_EXPRESSION_POPULATION_INVALID,
            supplied_root=supplied_root,
            recomputed_root=recomputed_root,
        )
        return (
            supplied_root or recomputed_root or commitment.commitment_root,
            (),
            [f"source-expression account validation failed: {error}"],
            (commitment,),
        )
    observation_root = population.observation_root
    causes: list[str] = []
    def _source_expression_commitment() -> FinlandMemberInvalidInputCommitment:
        return _invalid_input_commitment(
            input_kind=FinlandMemberInvalidInputKind.SOURCE_EXPRESSION_POPULATION,
            failure_code=FinlandMemberInvalidInputCode.SOURCE_EXPRESSION_POPULATION_INVALID,
            supplied_root=observation_root,
            recomputed_root=observation_root,
        )

    if population.request != request.source_expression_request:
        causes.append("source-expression request differs from formula request")
    members = _observed_expression_members(population)
    expression = population.expressions[0] if population.expressions else None
    if expression is None:
        causes.append("source-expression account has no retained expression")
    elif expression.action is not request.source_expression_request.expected_action:
        causes.append("source-expression action is not the requested MUUTTAA")
    elif expression.subreferences or any(member.subreferences for member in members):
        causes.append("source-expression whole-section member has subreferences")
    if len(members) != len(request.source_expression_request.expected_labels):
        causes.append("source-expression member cardinality differs from formula request")
        return observation_root, (), causes, (_source_expression_commitment(),)
    expected = request.source_expression_request.expected_labels
    for index, (member, expected_label) in enumerate(zip(members, expected, strict=True)):
        if member.source_order != index:
            causes.append(
                f"source-expression member order {member.source_order} is not {index}"
            )
        if member.label != expected_label:
            causes.append(
                f"source-expression member label {member.label!r} is not {expected_label!r}"
            )
    if causes:
        return observation_root, (), causes, (_source_expression_commitment(),)
    return observation_root, members, [], ()


def _validate_formula_account_input(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    account: FinlandSourceFormulaOccurrenceAccount,
) -> tuple[str, list[str], bool, tuple[FinlandMemberInvalidInputCommitment, ...]]:
    """Validate the carried formula account before reading its disposition."""
    if type(account) is not FinlandSourceFormulaOccurrenceAccount:
        commitment = _invalid_input_commitment(
            input_kind=FinlandMemberInvalidInputKind.FORMULA_ACCOUNT,
            failure_code=FinlandMemberInvalidInputCode.FORMULA_ACCOUNT_INVALID,
            supplied_root=None,
            recomputed_root=None,
        )
        return commitment.commitment_root, ["formula account has the wrong type"], False, (commitment,)
    supplied_root = _digest_or_none(account.evidence_root)
    recomputed_root: str | None = None
    try:
        validate_finland_source_formula_occurrence_account(account, request=request)
    except (AttributeError, TypeError, ValueError) as error:
        try:
            recomputed_root = _digest_or_none(account.recompute_evidence_root())
        except (AttributeError, TypeError, ValueError):
            recomputed_root = None
        commitment = _invalid_input_commitment(
            input_kind=FinlandMemberInvalidInputKind.FORMULA_ACCOUNT,
            failure_code=FinlandMemberInvalidInputCode.FORMULA_ACCOUNT_INVALID,
            supplied_root=supplied_root,
            recomputed_root=recomputed_root,
        )
        return (
            supplied_root or recomputed_root or commitment.commitment_root,
            [f"formula account validation failed: {error}"],
            False,
            (commitment,),
        )
    return account.evidence_root, [], True, ()


def _validate_coordinate_input(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    account: FinlandSourceFormulaOccurrenceAccount,
    source_expression_members: tuple[SourceExpressionMemberReference, ...],
    source_expression_observation_root: str | None,
    observation: FinlandSourceCoordinateObservation | None,
    formula_account_valid: bool,
) -> tuple[
    str | None,
    tuple[FinlandSourceCoordinateMember, ...],
    list[str],
]:
    """Validate coordinate evidence and its exact formula-account join."""
    if observation is None:
        return None, (), []
    if type(observation) is not FinlandSourceCoordinateObservation:
        return None, (), ["coordinate observation has the wrong type"]
    observation_root = _digest_or_none(observation.evidence_root)
    coordinate_members = _observed_coordinate_members(observation)
    causes: list[str] = []
    try:
        if observation.evidence_root != observation.recompute_evidence_root():
            causes.append("coordinate observation root is stale or tampered")
    except (AttributeError, TypeError, ValueError) as error:
        causes.append(f"coordinate observation validation failed: {error}")
    if (
        observation.observation_status is not FinlandSourceCoordinateStatus.VERIFIED
        or observation.provenance is None
    ):
        causes.append("coordinate observation is not verified")
        return observation_root, (), causes
    provenance = observation.provenance
    if type(provenance) is not FinlandSourceCoordinateProvenance:
        causes.append("coordinate provenance has the wrong type")
        return observation_root, (), causes
    member_join_causes = False
    if formula_account_valid:
        if account.coordinate_observation_root != observation_root:
            causes.append("coordinate root does not join the formula account")
        occurrence = account.occurrence
        if occurrence is None:
            causes.append("verified formula account has no physical occurrence")
        else:
            if provenance.source_revision_id != occurrence.source_revision_id:
                causes.append("coordinate source revision differs from formula occurrence")
            if provenance.manifestation_id != occurrence.manifestation_id:
                causes.append("coordinate manifestation differs from formula occurrence")
            if occurrence.source_anchor is None:
                causes.append("formula occurrence has no source-artifact anchor")
            elif provenance.source_artifact_id != occurrence.source_anchor.source_artifact_id:
                causes.append("coordinate source artifact differs from formula anchor")
    if provenance.source_artifact_id != request.profile.source_artifact_id:
        causes.append("coordinate source artifact differs from formula request")
    if (
        source_expression_observation_root is not None
        and observation.source_expression_observation_root
        != source_expression_observation_root
    ):
        causes.append(
            "coordinate source-expression root differs from source population"
        )
    if len(coordinate_members) != len(source_expression_members):
        causes.append("coordinate member cardinality differs from source expression")
    else:
        for index, (coordinate_member, expression_member) in enumerate(
            zip(coordinate_members, source_expression_members, strict=True)
        ):
            if coordinate_member.source_order != expression_member.source_order:
                causes.append(f"coordinate member {index} order differs from source expression")
                member_join_causes = True
            if coordinate_member.label != expression_member.label:
                causes.append(f"coordinate member {index} label differs from source expression")
                member_join_causes = True
            try:
                _coordinate_member_root(coordinate_member)
            except (TypeError, ValueError, AttributeError) as error:
                causes.append(f"coordinate member {index} failed validation: {error}")
                member_join_causes = True
    if member_join_causes:
        # Do not attach a malformed or misjoined leaf to a terminal.  The
        # aggregate cause remains visible, while only structurally safe
        # coordinate rows cross into the member-effect carrier.
        coordinate_members = ()
    if causes:
        return observation_root, coordinate_members, causes
    return observation_root, coordinate_members, []


@dataclass(frozen=True, slots=True)
class FinlandMemberPayloadBindingResult:
    """Named result for one member binding proof.

    Exactly one of ``observation`` and ``disposition`` is present: a proved
    binding carries the observation, while every residual carries its terminal
    disposition. The channels cannot be accidentally swapped by tuple order.
    """

    observation: FinlandMemberPayloadBindingObservation | None
    disposition: FinlandAmendmentMemberDisposition | None
    detail: str

    def __post_init__(self) -> None:
        if self.observation is not None and type(self.observation) is not FinlandMemberPayloadBindingObservation:
            raise TypeError("binding result observation must be exactly typed")
        if self.disposition is not None and type(self.disposition) is not FinlandAmendmentMemberDisposition:
            raise TypeError("binding result disposition must be exactly typed")
        if (self.observation is None) == (self.disposition is None):
            raise ValueError(
                "binding result must carry exactly one of observation/disposition"
            )
        if type(self.detail) is not str or not self.detail:
            raise ValueError("binding result detail must be non-empty text")


def prove_finland_member_payload_binding(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    formula_account: FinlandSourceFormulaOccurrenceAccount,
    member_reference: SourceExpressionMemberReference,
    binding: PayloadRealizationBinding,
    payload_lookup: SourcePayloadLookupResult,
    payload_expression_digest: DigestWitness | None = None,
    native_source_digest: DigestWitness | None = None,
) -> FinlandMemberPayloadBindingResult:

    """Prove one observed member against one typed payload lookup.

    Every fact used here is carried by the observed source member, lookup, or
    its already-validated binding.  This seam deliberately does not rescan
    source bytes/XML and does not recover a missing binding from a label.

    On proved-binding success the disposition channel is ``None``: binding is
    proved, and attrs-inclusive payload / ``Replace`` assembly is the builder's
    next stage.  ``MEMBER_PAYLOAD_VALUE_NOT_COMPUTED`` is reserved for
    hand-built residual carriers, not for this success return.
    """

    if type(member_reference) is not SourceExpressionMemberReference:
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "payload lookup member relation has the wrong type"
            ),
        )
    if type(binding) is not PayloadRealizationBinding:
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "payload lookup binding has the wrong type"
            ),
        )
    if type(payload_lookup) is not SourcePayloadLookupResult:
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "payload lookup has the wrong type"
            ),
        )
    label = member_reference.label
    query = payload_lookup.query
    if type(query) is not SourceBodyUnitQuery:
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "payload lookup query is not typed"
            ),
        )
    valid_lookup_statuses = {"unique", "missing", "ambiguous"}
    if (
        payload_lookup.lookup_status not in valid_lookup_statuses
        or payload_lookup.body_lookup_status not in valid_lookup_statuses
    ):
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "payload lookup carries an unknown uniqueness status"
            ),
        )
    expected_chapter = (
        member_reference.chapter_scope.value
        if member_reference.chapter_scope.value is not None
        else None
    )
    expected_part = (
        member_reference.part_scope.value
        if member_reference.part_scope.value is not None
        else None
    )
    if payload_lookup.payload_binding != binding:
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "payload lookup binding differs from supplied producer binding"
            ),
        )
    if payload_lookup.lookup_status != "unique" or payload_lookup.body_lookup_status != "unique":
        disposition = (
            FinlandAmendmentMemberDisposition.AMBIGUOUS
            if "ambiguous" in {payload_lookup.lookup_status, payload_lookup.body_lookup_status}
            else FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
        )
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=disposition,
            detail=(
            "payload lookup is "
            f"{payload_lookup.lookup_status}/{payload_lookup.body_lookup_status}"
            ),
        )
    if binding.binding_status is not PayloadRealizationBindingStatus.PROVED:
        disposition = (
            FinlandAmendmentMemberDisposition.AMBIGUOUS
            if binding.binding_status is PayloadRealizationBindingStatus.AMBIGUOUS
            else FinlandAmendmentMemberDisposition.CONTRADICTION
            if binding.binding_status is PayloadRealizationBindingStatus.CONTRADICTION
            else FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
        )
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=disposition,
            detail=(
            "payload realization binding is " f"{binding.binding_status.value}"
            ),
        )
    if (
        query.unit_kind != "section"
        or query.label != label
        or query.chapter != expected_chapter
        or query.part != expected_part
    ):
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "payload lookup query does not exactly join observed member "
            "label, kind, or scope"
            ),
        )
    candidates = payload_lookup.body_candidates
    if type(candidates) is not tuple or any(
        type(candidate) is not ObservedBodyUnit for candidate in candidates
    ):
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "payload lookup body candidates are not a typed tuple"
            ),
        )
    if len(candidates) != 1:
        disposition = (
            FinlandAmendmentMemberDisposition.AMBIGUOUS
            if candidates
            else FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
        )
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=disposition,
            detail="payload lookup does not have one body candidate",
        )
    candidate = candidates[0]
    if (
        candidate.kind != query.unit_kind
        or candidate.label != query.label
        or (candidate.chapter_label or None) != query.chapter
        or (candidate.part_label or None) != query.part
    ):
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "payload body candidate does not exactly join lookup query"
            ),
        )
    if payload_lookup.payload_basis != "body_inventory":
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
            detail=(
            "payload lookup has unsupported payload basis "
            f"{payload_lookup.payload_basis!r}"
            ),
        )
    if binding.payload_subtree_digest is None or not binding.proof_refs:
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
            detail=(
            "proved payload binding is missing digest or proof references"
            ),
        )
    expected_target = LegalAddress(path=(("section", label),))
    if (
        binding.legal_target != expected_target
        or binding.payload_source_address != expected_target
        or binding.payload_expression_ref.address != expected_target
        or binding.relation is not PayloadRealizationRelation.IDENTICAL_ADDRESS
        or binding.payload_source_unit_id != candidate.unit_id
    ):
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "proved payload binding does not exactly join target, source unit, "
            "address, or relation"
            ),
        )
    occurrence = formula_account.occurrence
    if occurrence is None or not occurrence.source_revision_id:
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
            detail=(
            "formula occurrence does not bind a source revision"
            ),
        )
    from lawvm.finland.language import finland_sid_to_work_ref

    try:
        expected_expression_work = finland_sid_to_work_ref(
            request.profile.source_artifact_id
        )
    except (TypeError, ValueError) as error:
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            f"source artifact cannot bind payload expression: {error}"
            ),
        )
    if binding.payload_expression_ref.expression.work != expected_expression_work:
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "payload binding expression does not match source artifact"
            ),
        )
    if payload_lookup.lookup_status != "unique" or payload_lookup.body_lookup_status != "unique":
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "proved payload binding requires unique payload and body lookups"
            ),
        )
    if payload_lookup.payload_basis != "body_inventory":
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "proved payload binding has an unexpected payload basis"
            ),
        )
    if type(native_source_digest) is not DigestWitness:
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
            detail=(
            "native source digest is unavailable at the binding seam"
            ),
        )
    if (
        native_source_digest.digest_algorithm != "sha256"
        or f"sha256:{native_source_digest.digest}" != occurrence.source_revision_id
    ):
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "native source digest does not equal the formula source revision"
            ),
        )
    if type(payload_expression_digest) is not DigestWitness:
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
            detail=(
            "paired payload-expression digest is unavailable at the binding seam"
            ),
        )
    if payload_expression_digest != binding.payload_subtree_digest:
        return FinlandMemberPayloadBindingResult(
            observation=None,
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            detail=(
            "paired payload-expression digest differs from the producer binding"
            ),
        )
    lookup_observation = FinlandMemberPayloadLookupObservation(
        lookup_status=payload_lookup.lookup_status,
        body_lookup_status=payload_lookup.body_lookup_status,
        query=FinlandMemberPayloadLookupQuery(
            unit_kind=payload_lookup.query.unit_kind,
            label=payload_lookup.query.label,
            chapter=payload_lookup.query.chapter,
            part=payload_lookup.query.part,
        ),
        candidate_unit_ids=tuple(candidate.unit_id for candidate in candidates),
        payload_basis=payload_lookup.payload_basis,
        binding=binding,
    )
    observation = FinlandMemberPayloadBindingObservation(
        formula_source_artifact_id=request.profile.source_artifact_id,
        formula_source_revision_id=occurrence.source_revision_id,
        formula_manifestation_id=occurrence.manifestation_id,
        formula_occurrence_id=occurrence.physical_occurrence_id,
        operation_address=expected_target,
        binding=binding,
        lookup=lookup_observation,
        native_source_digest=native_source_digest,
        payload_expression_digest=payload_expression_digest,
    )
    return FinlandMemberPayloadBindingResult(
        observation=observation,
        disposition=None,
        detail="payload binding proved; payload/Replace is the builder's next stage",
    )


def _build_finland_amendment_member_effect_population_impl(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    formula_account: FinlandSourceFormulaOccurrenceAccount,
    source_expression_population: SourceExpressionPopulation | None,
    coordinate_observation: FinlandSourceCoordinateObservation | None,
    payload_lookup_account: FinlandMemberPayloadLookupAccount | None = None,
) -> FinlandAmendmentMemberEffectPopulation:
    """Propose the request-driven effect population from a detached lookup account."""

    validate_finland_source_formula_occurrence_request(request)
    expected_labels = _request_member_labels(request)
    member_count = len(expected_labels)
    if payload_lookup_account is None:
        payload_lookup_account = _fallback_lookup_account(
            FinlandMemberEffectCompileInputs(
                request=request,
                formula_account=formula_account,
                source_expression_population=source_expression_population,
                coordinate_observation=coordinate_observation,
            ),
            "payload lookup account was not supplied",
        )
    (
        source_expression_root,
        source_expression_members,
        expression_causes,
        expression_commitments,
    ) = (
        _validate_source_expression_input(
            request=request,
            population=source_expression_population,
        )
    )
    formula_root, formula_causes, formula_account_valid, formula_commitments = (
        _validate_formula_account_input(
            request=request,
            account=formula_account,
        )
    )
    coordinate_root, coordinate_members, coordinate_causes = _validate_coordinate_input(
        request=request,
        account=formula_account,
        source_expression_members=source_expression_members,
        source_expression_observation_root=source_expression_root,
        observation=coordinate_observation,
        formula_account_valid=formula_account_valid,
    )
    integrity_causes = [*formula_causes, *expression_causes, *coordinate_causes]
    invalid_input_commitments = (*formula_commitments, *expression_commitments)
    retained_formula_account = formula_account if formula_account_valid else None
    if (
        formula_account_valid
        and formula_account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
        and source_expression_population is None
    ):
        integrity_causes.append("source-expression population is unavailable")
    if (
        formula_account_valid
        and formula_account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
        and coordinate_observation is None
    ):
        integrity_causes.append("coordinate observation is unavailable")
    # A malformed nested source carrier is not safe to retain as a member leaf.
    if expression_causes:
        source_expression_members = ()
    if coordinate_causes and coordinate_root is None:
        coordinate_members = ()
    if integrity_causes:
        payload_lookup_account = _residualize_lookup_account(
            payload_lookup_account,
            _bounded_integrity_detail(integrity_causes),
        )
    if type(payload_lookup_account) is not FinlandMemberPayloadLookupAccount:
        raise TypeError("payload_lookup_account must be exactly typed")
    members: list[FinlandAmendmentMemberEffect] = []

    if integrity_causes:
        detail = _bounded_integrity_detail(integrity_causes)
        for index, label in enumerate(expected_labels):
            member_reference = (
                source_expression_members[index]
                if index < len(source_expression_members)
                else None
            )
            coordinate_member = (
                coordinate_members[index] if index < len(coordinate_members) else None
            )
            members.append(
                _terminal_member(
                    request=request,
                    label=label,
                    formula_account_root=formula_root,
                    disposition=FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
                    detail=detail,
                    member_reference=member_reference,
                    coordinate_member=coordinate_member,
                    source_expression_observation_root=source_expression_root,
                    coordinate_observation_root=coordinate_root,
                )
            )
        return FinlandAmendmentMemberEffectPopulation(
            request=request,
            formula_account=retained_formula_account,
            source_expression_observation_root=source_expression_root,
            coordinate_observation_root=coordinate_root,
            members=tuple(members),
            coverage_total=member_count,
            coverage_owned=0,
            coverage_residual=member_count,
            payload_lookup_account=payload_lookup_account,
            invalid_input_commitments=invalid_input_commitments,
        )

    if formula_account.disposition is not FinlandPhysicalOccurrenceDisposition.VERIFIED:
        detail = (
            "upstream formula account is not verified; members are unavailable"
        )
        for index, label in enumerate(expected_labels):
            members.append(
                _terminal_member(
                    request=request,
                    label=label,
                    formula_account_root=formula_root,
                    disposition=FinlandAmendmentMemberDisposition.UNAVAILABLE,
                    detail=detail,
                    member_reference=(
                        source_expression_members[index]
                        if index < len(source_expression_members)
                        else None
                    ),
                    coordinate_member=(
                        coordinate_members[index] if index < len(coordinate_members) else None
                    ),
                    source_expression_observation_root=source_expression_root,
                    coordinate_observation_root=coordinate_root,
                )
            )
        return FinlandAmendmentMemberEffectPopulation(
            request=request,
            formula_account=retained_formula_account,
            source_expression_observation_root=source_expression_root,
            coordinate_observation_root=coordinate_root,
            members=tuple(members),
            coverage_total=member_count,
            coverage_owned=0,
            coverage_residual=member_count,
            payload_lookup_account=payload_lookup_account,
            invalid_input_commitments=invalid_input_commitments,
        )

    identity_seen: dict[str, str] = {}
    for index, label in enumerate(expected_labels):
        # The expected label is only a denominator coordinate.  A binding
        # observation is retained only after the ordered source and coordinate
        # rows have joined it at the same source order.
        member_reference = (
            source_expression_members[index]
            if index < len(source_expression_members)
            else None
        )
        coordinate_member = (
            coordinate_members[index] if index < len(coordinate_members) else None
        )
        if (
            member_reference is None
            or member_reference.source_order != index
            or member_reference.label != label
            or coordinate_member is None
            or coordinate_member.source_order != index
            or coordinate_member.label != label
        ):
            members.append(
                _terminal_member(
                    request=request,
                    label=label,
                    formula_account_root=formula_root,
                    disposition=FinlandAmendmentMemberDisposition.UNACCOUNTED,
                    detail=(
                        "seeded member lacks an exact ordered source-expression "
                        "and coordinate join"
                    ),
                    member_reference=member_reference,
                    coordinate_member=coordinate_member,
                    source_expression_observation_root=source_expression_root,
                    coordinate_observation_root=coordinate_root,
                )
            )
            continue
        coordinate_root_for_member = _coordinate_member_root(coordinate_member)
        identity = _member_identity_digest(
            request=request,
            label=label,
            byte_span=coordinate_member.source_byte_span.contiguous,
            quote_hash=coordinate_member.quote_hash,
            formula_account_root=formula_root,
            member_reference=member_reference,
            source_expression_observation_root=source_expression_root,
            coordinate_observation_root=coordinate_root,
            coordinate_member_root=coordinate_root_for_member,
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
                    source_expression_observation_root=source_expression_root,
                    coordinate_observation_root=coordinate_root,
                )
            )
            continue
        identity_seen[identity] = label
        lookup_attempt = (
            payload_lookup_account.attempts[index]
            if index < len(payload_lookup_account.attempts)
            else None
        )
        closed_payload: IRNode | None = None
        closed_payload_root: str | None = None
        if payload_lookup_account.supplied_count > member_count:
            binding_observation = None
            residual = FinlandAmendmentMemberDisposition.CONTRADICTION
            residual_detail = (
                "ordered payload lookup input has exact excess count "
                f"{payload_lookup_account.supplied_count - member_count}"
            )
        elif (
            lookup_attempt is None
            or member_reference is None
        ):
            binding_observation = None
            residual = FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
            residual_detail = (
                "observed member has no exact ordered payload lookup input"
            )
        elif (
            lookup_attempt.member_reference is not None
            and lookup_attempt.member_reference != member_reference
        ):
            binding_observation = None
            residual = FinlandAmendmentMemberDisposition.CONTRADICTION
            residual_detail = "payload lookup member does not join its observed coordinate"
        elif lookup_attempt.terminal is not FinlandMemberPayloadLookupTerminal.OBSERVED:
            binding_observation = None
            if lookup_attempt.terminal in {
                FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
                FinlandMemberPayloadLookupTerminal.PAYLOAD_LOOKUP_FAILURE,
                FinlandMemberPayloadLookupTerminal.MISSING,
            }:
                residual = FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
            elif (
                lookup_attempt.terminal
                is FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE
                and lookup_attempt.failure is not None
                and lookup_attempt.failure.exception_type
                in {"PayloadValueUnavailable", "PayloadValueClosureResidual"}
            ):
                residual = FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_UNAVAILABLE
            else:
                residual = FinlandAmendmentMemberDisposition.CONTRADICTION
            residual_detail = (
                f"payload lookup terminal {lookup_attempt.terminal.value}: "
                + (
                    ""
                    if lookup_attempt.failure is None
                    else f"{lookup_attempt.failure.exception_type}: "
                    f"{lookup_attempt.failure.detail}"
                )
            )
        elif lookup_attempt.payload_binding_observation is None:
            binding_observation = None
            residual = FinlandAmendmentMemberDisposition.CONTRADICTION
            residual_detail = "payload lookup attempt lacks its detached observation"
        elif (
            lookup_attempt.detached_payload is None
            or lookup_attempt.payload_value_root is None
        ):
            binding_observation = None
            residual = FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_UNAVAILABLE
            residual_detail = (
                "payload binding proved; attrs-inclusive payload value is unavailable"
            )
        else:
            binding_observation = lookup_attempt.payload_binding_observation
            residual = FinlandAmendmentMemberDisposition.ACCEPTED
            residual_detail = (
                "exact whole-section Replace closed with attrs-inclusive payload"
            )
            closed_payload = lookup_attempt.detached_payload
            closed_payload_root = lookup_attempt.payload_value_root
        if (
            binding_observation is None
            or residual is not FinlandAmendmentMemberDisposition.ACCEPTED
            or closed_payload is None
            or closed_payload_root is None
        ):
            members.append(
                _terminal_member(
                    request=request,
                    label=label,
                    formula_account_root=formula_root,
                    disposition=(
                        residual
                        or FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE
                    ),
                    detail=residual_detail,
                    member_reference=member_reference,
                    coordinate_member=coordinate_member,
                    source_expression_observation_root=source_expression_root,
                    coordinate_observation_root=coordinate_root,
                )
            )
            continue
        try:
            replace_intent = _assemble_exact_section_replace(
                label=label,
                payload=closed_payload,
            )
        except (TypeError, ValueError) as error:
            members.append(
                _terminal_member(
                    request=request,
                    label=label,
                    formula_account_root=formula_root,
                    disposition=FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_UNAVAILABLE,
                    detail=_safe_exception_detail(
                        error, "exact section Replace assembly failed"
                    ),
                    member_reference=member_reference,
                    coordinate_member=coordinate_member,
                    source_expression_observation_root=source_expression_root,
                    coordinate_observation_root=coordinate_root,
                )
            )
            continue
        idempotence_proposition = FinlandExactReplaceIdempotenceProposition(
            member_identity=identity,
            source_expression_member_root=source_expression_member_root(member_reference),
            replace_action_root=_replace_action_root(
                intent=replace_intent,
                payload_value_root=closed_payload_root,
            ),
            payload_value_root=closed_payload_root,
            intent_kind=replace_intent.kind,
            target_kind=FinlandExactReplaceTargetKind.NODE_TARGET,
            target_path=cast(NodeTarget, replace_intent.target).address.path,
            equality_rule=FinlandExactReplaceEqualityRule.PAYLOAD_EQUALS_SELECTED_PRESTATE,
        )
        members.append(
            FinlandAmendmentMemberEffect(
                label=label,
                member_identity=identity,
                source_byte_span=coordinate_member.source_byte_span.contiguous,
                quote_hash=coordinate_member.quote_hash,
                member_reference=member_reference,
                source_expression_observation_root=source_expression_root,
                coordinate_observation_root=coordinate_root,
                coordinate_member=coordinate_member,
                payload_binding_observation=binding_observation,
                payload=closed_payload,
                payload_value_root=closed_payload_root,
                replace_intent=replace_intent,
                disposition=FinlandAmendmentMemberDisposition.ACCEPTED,
                detail="exact whole-section Replace closed with attrs-inclusive payload",
                idempotence_proposition=idempotence_proposition,
            )
        )

    owned = sum(
        1
        for member in members
        if member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED
    )
    return FinlandAmendmentMemberEffectPopulation(
        request=request,
        formula_account=retained_formula_account,
        source_expression_observation_root=source_expression_root,
        coordinate_observation_root=coordinate_root,
        members=tuple(members),
        coverage_total=member_count,
        coverage_owned=owned,
        coverage_residual=member_count - owned,
        payload_lookup_account=payload_lookup_account,
        invalid_input_commitments=invalid_input_commitments,
    )


def build_finland_amendment_member_effect_population(
    *,
    request: FinlandSourceFormulaOccurrenceRequest,
    formula_account: FinlandSourceFormulaOccurrenceAccount,
    source_expression_population: SourceExpressionPopulation | None,
    coordinate_observation: FinlandSourceCoordinateObservation | None,
    payload_lookup_account: FinlandMemberPayloadLookupAccount | None = None,
) -> FinlandAmendmentMemberEffectPopulation:
    """Build one detached evidence population from a producer-owned account."""

    return _build_finland_amendment_member_effect_population_impl(
        request=request,
        formula_account=formula_account,
        source_expression_population=source_expression_population,
        coordinate_observation=coordinate_observation,
        payload_lookup_account=payload_lookup_account,
    )


def _fallback_lookup_account(
    member_effect_inputs: FinlandMemberEffectCompileInputs,
    detail: str,
) -> FinlandMemberPayloadLookupAccount:
    expected_labels = _request_member_labels(member_effect_inputs.request)
    attempts = tuple(
        _detached_lookup_attempt(
            order=index,
            member=None,
            expected_labels=expected_labels,
            terminal=FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
            failure=FinlandMemberPayloadLookupFailure(
                phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
                exception_type="MemberEffectObserverFailure",
                detail=detail,
            ),
        )
        for index in range(len(expected_labels))
    )
    return FinlandMemberPayloadLookupAccount(
        expected_count=len(expected_labels),
        supplied_count=0,
        missing_count=len(expected_labels),
        attempts=attempts,
    )


def observe_finland_member_effect_population(
    *,
    member_effect_inputs: FinlandMemberEffectCompileInputs,
    source_model: AmendmentSourceModel,
) -> FinlandAmendmentMemberEffectPopulation:
    """Observe the member population behind one named exception boundary."""

    try:
        lookup_account = build_finland_member_payload_lookup_account(
            member_effect_inputs=member_effect_inputs,
            source_model=source_model,
        )
        return build_finland_amendment_member_effect_population(
            request=member_effect_inputs.request,
            formula_account=member_effect_inputs.formula_account,
            source_expression_population=member_effect_inputs.source_expression_population,
            coordinate_observation=member_effect_inputs.coordinate_observation,
            payload_lookup_account=lookup_account,
        )
    # the observer boundary projects unexpected failures into a
    # FinlandMemberPayloadLookupFailure via the typed fallback account below.
    # lawvm-failloud: unexpected observer failures remain typed, not dropped.
    except Exception as error:
        detail = _safe_exception_detail(error, "member-effect observer failed")
        fallback_account = _fallback_lookup_account(member_effect_inputs, detail)
        return _build_finland_amendment_member_effect_population_impl(
            request=member_effect_inputs.request,
            formula_account=member_effect_inputs.formula_account,
            source_expression_population=member_effect_inputs.source_expression_population,
            coordinate_observation=member_effect_inputs.coordinate_observation,
            payload_lookup_account=fallback_account,
        )
