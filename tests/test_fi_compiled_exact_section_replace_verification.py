"""Positive and root-domain controls for the independent W2A checker."""

import copy
import dataclasses
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from itertools import combinations, product as cartesian_product
from typing import Callable

import pytest

import lawvm.finland.amendment_member_effect as member_effect_owner
import lawvm.finland.compiled_exact_section_replace as compiled_owner
import lawvm.finland.compiled_exact_section_replace_verification as checker_owner
from lawvm.core.semantic_types import FacetKind
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
    FinlandAmendmentMemberEffectPopulation,
    FinlandMemberInvalidInputCode,
    FinlandMemberInvalidInputCommitment,
    FinlandMemberInvalidInputKind,
    FinlandMemberPayloadLookupAccount,
    FinlandMemberPayloadLookupAttempt,
    FinlandMemberPayloadLookupFailure,
    FinlandMemberPayloadLookupPhase,
    FinlandMemberPayloadLookupTerminal,
    build_finland_amendment_member_effect_population,
)
from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.compiled_exact_section_replace import (
    COMPILED_EXACT_SECTION_POSITIVE_RELATION_NAMES,
    CompiledExactSectionReplace,
    FinlandCompiledExactSectionReplaceAccount,
    FinlandCompiledMemberSourceRelation,
    NonPositiveMember,
    adapt_finland_amendment_member_effect_population,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FINLAND_COMPILED_EXACT_SECTION_REPLACE_CHECKER_BOUNDARY,
    FINLAND_COMPILED_POSITIVE_RELATION_NAMES,
    FinlandCompiledExactSectionReplaceDisagreementCode,
    FinlandCompiledPositiveRelation,
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    FinlandCompiledExactSectionReplaceVerificationDisagreement,
    verify_finland_compiled_exact_section_replace,
)
from lawvm.finland.johtolause import parse_clause
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionScope,
    SourceExpressionScopeKind,
    SourceExpressionSubReference,
    source_expression_member_root,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
)
from lawvm.substrate.roots import leaf_hash
from tests.test_fi_compiled_exact_section_replace import _real_components
from tests.test_fi_second_eligible_shape import _run_second_shape
from tests.test_fi_compiled_exact_section_replace_determinism import _synthetic_population


def _root(fill: str) -> str:
    return "sha256:" + fill * 64


@pytest.fixture(scope="module")
def primary_product() -> tuple[
    FinlandAmendmentMemberEffectPopulation,
    FinlandCompiledExactSectionReplaceAccount,
]:
    population = _real_components()[4]
    return population, adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )


@pytest.fixture(scope="module")
def replication_product() -> tuple[
    FinlandAmendmentMemberEffectPopulation,
    FinlandCompiledExactSectionReplaceAccount,
]:
    population = _run_second_shape()[1]
    return population, adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )


def _verify_mutant(
    population: FinlandAmendmentMemberEffectPopulation,
    product: FinlandCompiledExactSectionReplaceAccount,
) -> FinlandCompiledExactSectionReplaceVerificationDisagreement:
    result = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=product,
    )
    assert type(result) is FinlandCompiledExactSectionReplaceVerificationDisagreement
    return result


def _first_positive(
    product: FinlandCompiledExactSectionReplaceAccount,
) -> CompiledExactSectionReplace:
    terminal = product.member_terminals[0]
    assert type(terminal) is CompiledExactSectionReplace
    return terminal


def test_real_primary_reconstructs_all_four_commitment_domains(
    primary_product: tuple[
        FinlandAmendmentMemberEffectPopulation,
        FinlandCompiledExactSectionReplaceAccount,
    ],
) -> None:
    population, product = primary_product

    result = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=product,
    )

    assert type(result) is FinlandCompiledExactSectionReplaceVerificationAgreement
    assert result.boundary == FINLAND_COMPILED_EXACT_SECTION_REPLACE_CHECKER_BOUNDARY
    assert result.checked_population_root == population.population_root
    assert result.successful_population_root == product.successful_population_root
    assert result.account_root == product.account_root
    assert len(result.occurrence_ids) == 2
    assert len(result.replace_action_roots) == 2
    assert not hasattr(result, "authorizes_mutation")


def test_real_replication_reconstructs_exact_subject(
    replication_product: tuple[
        FinlandAmendmentMemberEffectPopulation,
        FinlandCompiledExactSectionReplaceAccount,
    ],
) -> None:
    population, product = replication_product

    result = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=product,
    )

    assert type(result) is FinlandCompiledExactSectionReplaceVerificationAgreement
    assert result.checked_population_root == population.population_root
    assert result.positive_terminal_total == 1
    assert result.non_positive_terminal_total == 0


def test_stale_intrinsic_occurrence_root_is_rejected(
    primary_product: tuple[
        FinlandAmendmentMemberEffectPopulation,
        FinlandCompiledExactSectionReplaceAccount,
    ],
) -> None:
    population, product = primary_product
    first = _first_positive(product)
    occurrence = copy.copy(first.occurrence)
    object.__setattr__(occurrence, "occurrence_id", _root("9"))
    terminal = copy.copy(first)
    object.__setattr__(terminal, "occurrence", occurrence)
    mutant = copy.copy(product)
    object.__setattr__(
        mutant,
        "member_terminals",
        (terminal, *product.member_terminals[1:]),
    )

    disagreement = _verify_mutant(population, mutant)

    assert disagreement.code is FinlandCompiledExactSectionReplaceDisagreementCode.ROOT_MISMATCH


def test_stale_action_root_is_rejected(
    primary_product: tuple[
        FinlandAmendmentMemberEffectPopulation,
        FinlandCompiledExactSectionReplaceAccount,
    ],
) -> None:
    population, product = primary_product
    first = _first_positive(product)
    construction = copy.copy(first.occurrence.construction)
    object.__setattr__(construction, "replace_action_root", _root("9"))
    occurrence = copy.copy(first.occurrence)
    object.__setattr__(occurrence, "construction", construction)
    terminal = copy.copy(first)
    object.__setattr__(terminal, "occurrence", occurrence)
    mutant = copy.copy(product)
    object.__setattr__(
        mutant,
        "member_terminals",
        (terminal, *product.member_terminals[1:]),
    )

    disagreement = _verify_mutant(population, mutant)

    assert disagreement.code is FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN


def test_stale_complete_account_root_is_rejected(
    primary_product: tuple[
        FinlandAmendmentMemberEffectPopulation,
        FinlandCompiledExactSectionReplaceAccount,
    ],
) -> None:
    population, product = primary_product
    mutant = copy.copy(product)
    object.__setattr__(mutant, "account_root", _root("9"))

    disagreement = _verify_mutant(population, mutant)

    assert disagreement.code is FinlandCompiledExactSectionReplaceDisagreementCode.ROOT_MISMATCH


def test_intrinsic_collision_guard_is_live_through_public_entry(
    primary_product: tuple[
        FinlandAmendmentMemberEffectPopulation,
        FinlandCompiledExactSectionReplaceAccount,
    ],
) -> None:
    population, product = primary_product
    first = _first_positive(product)
    second = product.member_terminals[1]
    assert type(second) is CompiledExactSectionReplace
    occurrence = copy.copy(second.occurrence)
    object.__setattr__(occurrence, "occurrence_id", first.occurrence.occurrence_id)
    terminal = copy.copy(second)
    object.__setattr__(terminal, "occurrence", occurrence)
    mutant = copy.copy(product)
    object.__setattr__(mutant, "member_terminals", (first, terminal))

    disagreement = _verify_mutant(population, mutant)

    assert disagreement.code is FinlandCompiledExactSectionReplaceDisagreementCode.INTRINSIC_COLLISION


def test_source_nonclaim_is_checked(
    primary_product: tuple[
        FinlandAmendmentMemberEffectPopulation,
        FinlandCompiledExactSectionReplaceAccount,
    ],
) -> None:
    population, product = primary_product
    first = _first_positive(product)
    claims = copy.copy(first.occurrence.source_claims)
    object.__setattr__(claims, "temporal", "TemporalChanged")
    occurrence = copy.copy(first.occurrence)
    object.__setattr__(occurrence, "source_claims", claims)
    terminal = copy.copy(first)
    object.__setattr__(terminal, "occurrence", occurrence)
    mutant = copy.copy(product)
    object.__setattr__(
        mutant,
        "member_terminals",
        (terminal, *product.member_terminals[1:]),
    )

    disagreement = _verify_mutant(population, mutant)

    assert disagreement.code is FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_CLAIMS


def test_malformed_root_primitive_is_a_typed_disagreement(
    primary_product: tuple[
        FinlandAmendmentMemberEffectPopulation,
        FinlandCompiledExactSectionReplaceAccount,
    ],
) -> None:
    population, product = primary_product
    first = _first_positive(product)
    occurrence = copy.copy(first.occurrence)
    object.__setattr__(occurrence, "occurrence_id", object())
    terminal = copy.copy(first)
    object.__setattr__(terminal, "occurrence", occurrence)
    mutant = copy.copy(product)
    object.__setattr__(
        mutant,
        "member_terminals",
        (terminal, *product.member_terminals[1:]),
    )

    disagreement = _verify_mutant(population, mutant)

    assert disagreement.code is FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE


@dataclass(frozen=True, slots=True)
class _FeasibleStateScenario:
    """One upstream-feasible terminal-selection state for the matrix."""

    name: str
    # ``conditions`` is the realized vector.  ``advertised_conditions`` is
    # retained so a carrier combination that normalizes to a different
    # vector cannot disappear behind the corrected row.
    conditions: tuple[str, ...]
    advertised_conditions: tuple[str, ...]
    realized_conditions: tuple[str, ...]
    realized_relation_violations: tuple[FinlandCompiledPositiveRelation, ...]
    mismatch_reason: str | None
    witness: str | None
    expected_dispositions: tuple[FinlandAmendmentMemberDisposition, ...]
    expected_packet_citations: tuple[str, ...]
    expected_residual_total: int
    build_population: Callable[[], FinlandAmendmentMemberEffectPopulation]


@dataclass(frozen=True, slots=True)
class _FeasibleStateAlias:
    """One advertised candidate that realizes an already retained vector."""

    advertised_conditions: tuple[str, ...]
    realized_conditions: tuple[str, ...]
    reason: str


@dataclass(frozen=True, slots=True)
class _UnrealizableStateCombination:
    """One candidate refused by a genuine carrier constraint."""

    conditions: tuple[str, ...]
    justification: str
    realized_conditions: tuple[str, ...] = ()


def _checked_matrix_population(
    population: FinlandAmendmentMemberEffectPopulation,
) -> FinlandAmendmentMemberEffectPopulation:
    """Run every matrix fixture through the upstream population checker."""

    check_finland_amendment_member_effect_population(population)
    return population


def _matrix_formula_absent() -> FinlandAmendmentMemberEffectPopulation:
    seed = _synthetic_population(labels=("7",))
    population = build_finland_amendment_member_effect_population(
        request=seed.request,
        formula_account=None,  # ty: ignore[invalid-argument-type]
        source_expression_population=None,
        coordinate_observation=None,
    )
    return _checked_matrix_population(population)


def _matrix_invalid_input(*, with_excess: bool = False) -> FinlandAmendmentMemberEffectPopulation:
    commitment = FinlandMemberInvalidInputCommitment(
        input_kind=FinlandMemberInvalidInputKind.SOURCE_EXPRESSION_POPULATION,
        failure_code=FinlandMemberInvalidInputCode.SOURCE_EXPRESSION_POPULATION_INVALID,
        supplied_root="sha256:" + "1" * 64,
        recomputed_root="sha256:" + "2" * 64,
    )
    return _checked_matrix_population(
        _synthetic_population(
            labels=("7",),
            with_excess=with_excess,
            invalid_input_commitments=(commitment,),
        )
    )


def _matrix_source_expression_root_absent(
    *,
    with_excess: bool = False,
) -> FinlandAmendmentMemberEffectPopulation:
    seed = _synthetic_population(labels=("7",))
    formula_account = seed.formula_account
    assert formula_account is not None
    population = build_finland_amendment_member_effect_population(
        request=seed.request,
        formula_account=formula_account,
        source_expression_population=None,
        coordinate_observation=None,
        payload_lookup_account=(_with_excess_lookup(seed.payload_lookup_account) if with_excess else None),
    )
    return _checked_matrix_population(population)


def _matrix_coordinate_root_absent(
    *,
    with_excess: bool = False,
) -> FinlandAmendmentMemberEffectPopulation:
    seed = _synthetic_population(labels=("7",))
    formula_account = seed.formula_account
    assert formula_account is not None
    parsed = parse_clause(
        "muutetaan asetuksen (11/2098) 7 § seuraavasti:",
        statute_id=seed.request.affecting_work_id,
        source_expression_request=seed.request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    population = build_finland_amendment_member_effect_population(
        request=seed.request,
        formula_account=formula_account,
        source_expression_population=source_population,
        coordinate_observation=None,
        payload_lookup_account=(_with_excess_lookup(seed.payload_lookup_account) if with_excess else None),
    )
    return _checked_matrix_population(population)


def _matrix_non_verified_formula(
    *,
    with_excess: bool = False,
) -> FinlandAmendmentMemberEffectPopulation:
    seed = _synthetic_population(labels=("7",))
    formula_account = seed.formula_account
    assert formula_account is not None
    occurrence = formula_account.occurrence
    assert occurrence is not None
    non_verified = dataclasses.replace(
        formula_account,
        occurrence=dataclasses.replace(
            occurrence,
            disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
            detail="matrix formula occurrence is withheld",
        ),
        disposition=FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
        coverage=dataclasses.replace(formula_account.coverage, owned=0, residual=1),
        detail="matrix formula account is not verified",
    )
    if not with_excess:
        population = build_finland_amendment_member_effect_population(
            request=seed.request,
            formula_account=non_verified,
            source_expression_population=None,
            coordinate_observation=None,
        )
        return _checked_matrix_population(population)
    parsed = parse_clause(
        "muutetaan asetuksen (11/2098) 7 § seuraavasti:",
        statute_id=seed.request.affecting_work_id,
        source_expression_request=seed.request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    lookup_account = _with_excess_lookup(seed.payload_lookup_account)
    lookup_account = dataclasses.replace(
        lookup_account,
        attempts=(
            *(_matrix_failed_attempt(attempt) for attempt in lookup_account.attempts[: lookup_account.expected_count]),
            *lookup_account.attempts[lookup_account.expected_count :],
        ),
    )
    population = build_finland_amendment_member_effect_population(
        request=seed.request,
        formula_account=non_verified,
        source_expression_population=source_population,
        coordinate_observation=None,
        payload_lookup_account=lookup_account,
    )
    return _checked_matrix_population(population)


def _matrix_local_member(
    *,
    disposition: FinlandAmendmentMemberDisposition,
    member_reference_present: bool = True,
    coordinate_member_present: bool = True,
    attempt_terminal: FinlandMemberPayloadLookupTerminal = FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
    attempt_reference_present: bool = True,
    failure_exception_type: str = "MatrixMemberFailure",
    with_excess: bool = False,
) -> FinlandAmendmentMemberEffectPopulation:
    seed = _synthetic_population(labels=("7",))
    formula_account = seed.formula_account
    assert formula_account is not None
    seed_member = seed.members[0]
    member_reference = seed_member.member_reference if member_reference_present else None
    coordinate_member = seed_member.coordinate_member if coordinate_member_present else None
    member = member_effect_owner._terminal_member(
        request=seed.request,
        label=seed_member.label,
        formula_account_root=formula_account.evidence_root,
        disposition=disposition,
        detail="matrix member terminal",
        member_reference=member_reference,
        coordinate_member=coordinate_member,
        source_expression_observation_root=seed.source_expression_observation_root,
        coordinate_observation_root=seed.coordinate_observation_root,
    )
    attempt_reference = seed_member.member_reference if attempt_reference_present else None
    failure = FinlandMemberPayloadLookupFailure(
        phase=(
            FinlandMemberPayloadLookupPhase.MISSING
            if attempt_terminal is FinlandMemberPayloadLookupTerminal.MISSING
            else FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP
        ),
        exception_type=failure_exception_type,
        detail="matrix lookup failure remains typed evidence",
    )
    attempt = FinlandMemberPayloadLookupAttempt(
        source_order=0,
        member_label=seed_member.label,
        chapter_scope=(None if attempt_reference is None else attempt_reference.chapter_scope.value),
        part_scope=(None if attempt_reference is None else attempt_reference.part_scope.value),
        member_reference=attempt_reference,
        payload_binding_observation=None,
        detached_payload=None,
        payload_value_root=None,
        failure=failure,
        terminal=attempt_terminal,
    )
    lookup_account = FinlandMemberPayloadLookupAccount(
        expected_count=1,
        supplied_count=(0 if attempt_terminal is FinlandMemberPayloadLookupTerminal.MISSING else 1),
        missing_count=(1 if attempt_terminal is FinlandMemberPayloadLookupTerminal.MISSING else 0),
        attempts=(attempt,),
    )
    population = FinlandAmendmentMemberEffectPopulation(
        request=seed.request,
        formula_account=formula_account,
        source_expression_observation_root=seed.source_expression_observation_root,
        coordinate_observation_root=seed.coordinate_observation_root,
        members=(member,),
        coverage_total=1,
        coverage_owned=0,
        coverage_residual=1,
        payload_lookup_account=lookup_account,
    )
    if with_excess:
        population = _matrix_population_with_excess(population)
    return _checked_matrix_population(population)


def _matrix_failed_attempt(
    attempt: FinlandMemberPayloadLookupAttempt,
) -> FinlandMemberPayloadLookupAttempt:
    """Turn one expected attempt into a checker-valid binding failure."""

    return dataclasses.replace(
        attempt,
        payload_binding_observation=None,
        detached_payload=None,
        payload_value_root=None,
        failure=FinlandMemberPayloadLookupFailure(
            phase=FinlandMemberPayloadLookupPhase.BINDING,
            exception_type="MatrixBindingFailure",
            detail="matrix binding failure remains typed evidence",
        ),
        terminal=FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
    )


def _with_excess_lookup(
    account: FinlandMemberPayloadLookupAccount,
) -> FinlandMemberPayloadLookupAccount:
    first = account.attempts[0]
    member_reference = first.member_reference
    assert member_reference is not None
    excess_reference = dataclasses.replace(
        member_reference,
        source_order=account.expected_count,
    )
    excess = dataclasses.replace(
        first,
        source_order=account.expected_count,
        member_label=excess_reference.label,
        chapter_scope=excess_reference.chapter_scope.value,
        part_scope=excess_reference.part_scope.value,
        member_reference=excess_reference,
        detached_payload=None,
        payload_value_root=None,
        failure=FinlandMemberPayloadLookupFailure(
            phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
            exception_type="MatrixExcessLookup",
            detail="matrix excess lookup remains conserved",
        ),
        terminal=FinlandMemberPayloadLookupTerminal.EXCESS,
    )
    return FinlandMemberPayloadLookupAccount(
        expected_count=account.expected_count,
        supplied_count=account.expected_count + 1,
        missing_count=0,
        attempts=(*account.attempts, excess),
    )


def _matrix_population_with_excess(
    population: FinlandAmendmentMemberEffectPopulation,
) -> FinlandAmendmentMemberEffectPopulation:
    """Add one conserved excess attempt without changing an expected slot."""

    template = _with_excess_lookup(
        _synthetic_population(labels=(population.members[0].label,)).payload_lookup_account
    ).attempts[-1]
    lookup = population.payload_lookup_account
    return dataclasses.replace(
        population,
        payload_lookup_account=FinlandMemberPayloadLookupAccount(
            expected_count=lookup.expected_count,
            supplied_count=lookup.expected_count + 1,
            missing_count=lookup.missing_count,
            attempts=(*lookup.attempts, template),
        ),
    )


def _matrix_positive_with_excess() -> FinlandAmendmentMemberEffectPopulation:
    seed = _synthetic_population(labels=("7", "8"))
    population = dataclasses.replace(
        seed,
        payload_lookup_account=_with_excess_lookup(seed.payload_lookup_account),
    )
    return _checked_matrix_population(population)


def _matrix_uncomputed_payload() -> FinlandAmendmentMemberEffectPopulation:
    seed = _synthetic_population(labels=("7",))
    members = tuple(
        dataclasses.replace(
            member,
            payload=None,
            payload_value_root=None,
            replace_intent=None,
            disposition=FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED,
            detail="matrix payload value is not computed",
            idempotence_proposition=None,
        )
        for member in seed.members
    )
    return _checked_matrix_population(
        dataclasses.replace(
            seed,
            members=members,
            coverage_owned=0,
            coverage_residual=len(members),
        )
    )


def _matrix_source_shape(
    *,
    shape: str,
    with_excess: bool = False,
) -> FinlandAmendmentMemberEffectPopulation:
    seed = _synthetic_population(labels=("7", "8"))
    formula_account = seed.formula_account
    assert formula_account is not None
    members: list[FinlandAmendmentMemberEffect] = []
    attempts: list[FinlandMemberPayloadLookupAttempt] = []
    for member, attempt in zip(
        seed.members,
        seed.payload_lookup_account.attempts,
        strict=True,
    ):
        reference = member.member_reference
        assert reference is not None
        if shape == "descendant":
            changed_reference = dataclasses.replace(
                reference,
                subreferences=(SourceExpressionSubReference(item="1"),),
            )
        elif shape == "facet":
            changed_reference = dataclasses.replace(
                reference,
                subreferences=(SourceExpressionSubReference(facet=FacetKind.HEADING),),
            )
        elif shape == "specified_scope":
            changed_reference = dataclasses.replace(
                reference,
                chapter_scope=SourceExpressionScope(
                    SourceExpressionScopeKind.EXPLICIT,
                    "matrix-chapter",
                ),
            )
        elif shape == "descendant_specified_scope":
            changed_reference = dataclasses.replace(
                reference,
                chapter_scope=SourceExpressionScope(
                    SourceExpressionScopeKind.EXPLICIT,
                    "matrix-chapter",
                ),
                subreferences=(SourceExpressionSubReference(item="1"),),
            )
        else:
            raise AssertionError(f"unknown matrix source shape: {shape}")
        changed_observation = member.payload_binding_observation
        assert changed_observation is not None
        if shape in {"specified_scope", "descendant_specified_scope"}:
            changed_query = dataclasses.replace(
                changed_observation.lookup.query,
                chapter=changed_reference.chapter_scope.value,
            )
            changed_observation = dataclasses.replace(
                changed_observation,
                lookup=dataclasses.replace(
                    changed_observation.lookup,
                    query=changed_query,
                ),
            )
        changed_identity = member_effect_owner._member_identity_digest(
            request=seed.request,
            label=member.label,
            byte_span=member.source_byte_span,
            quote_hash=member.quote_hash,
            formula_account_root=formula_account.evidence_root,
            member_reference=changed_reference,
            source_expression_observation_root=member.source_expression_observation_root,
            coordinate_observation_root=member.coordinate_observation_root,
            coordinate_member_root=member.coordinate_member_root,
        )
        proposition = member.idempotence_proposition
        assert proposition is not None
        members.append(
            dataclasses.replace(
                member,
                member_reference=changed_reference,
                member_identity=changed_identity,
                payload_binding_observation=changed_observation,
                detail=f"matrix checked {shape} source shape",
                idempotence_proposition=dataclasses.replace(
                    proposition,
                    member_identity=changed_identity,
                    source_expression_member_root=source_expression_member_root(changed_reference),
                ),
            )
        )
        attempts.append(
            dataclasses.replace(
                attempt,
                chapter_scope=changed_reference.chapter_scope.value,
                part_scope=changed_reference.part_scope.value,
                member_reference=changed_reference,
                payload_binding_observation=changed_observation,
            )
        )
    lookup_account = dataclasses.replace(
        seed.payload_lookup_account,
        attempts=tuple(attempts),
    )
    population = dataclasses.replace(
        seed,
        members=tuple(members),
        payload_lookup_account=lookup_account,
    )
    if with_excess:
        population = dataclasses.replace(
            population,
            payload_lookup_account=_with_excess_lookup(population.payload_lookup_account),
        )
    return _checked_matrix_population(population)


class _MatrixGlobalState(StrEnum):
    NORMAL = "normal"
    FORMULA_ABSENT = "formula_absent"
    INVALID_INPUT = "invalid_input"
    FORMULA_NON_VERIFIED = "formula_non_verified"
    SOURCE_EXPRESSION_ROOT_ABSENT = "source_expression_root_absent"
    COORDINATE_ROOT_ABSENT = "coordinate_root_absent"


@dataclass(frozen=True, slots=True)
class _RelationWitness:
    relation: FinlandCompiledPositiveRelation
    packet_disposition: FinlandAmendmentMemberDisposition
    build_population: Callable[[], FinlandAmendmentMemberEffectPopulation]
    mutate_terminal: Callable[[CompiledExactSectionReplace], CompiledExactSectionReplace] | None
    disagreement_code: FinlandCompiledExactSectionReplaceDisagreementCode


@dataclass(frozen=True, slots=True)
class _MatrixCandidate:
    global_state: _MatrixGlobalState
    member_disposition: FinlandAmendmentMemberDisposition
    with_excess: bool
    relation_violations: tuple[FinlandCompiledPositiveRelation, ...]


@dataclass(frozen=True, slots=True)
class _PrecedenceWitness:
    """One packet-ordered co-failure with a terminal-changing outcome."""

    name: str
    earlier: FinlandCompiledPositiveRelation
    later: FinlandCompiledPositiveRelation
    candidate: _MatrixCandidate
    expected_disposition: FinlandAmendmentMemberDisposition
    expected_packet_citation: str


def _matrix_attempt_reference_mismatch() -> FinlandAmendmentMemberEffectPopulation:
    """P2-F1: retain an independently valid, unequal attempt reference."""

    seed = _synthetic_population(labels=("7",))
    member_reference = seed.members[0].member_reference
    assert member_reference is not None
    attempt_reference = dataclasses.replace(
        member_reference,
        subreferences=(SourceExpressionSubReference(item="1"),),
    )
    attempt = dataclasses.replace(
        seed.payload_lookup_account.attempts[0],
        member_reference=attempt_reference,
        chapter_scope=attempt_reference.chapter_scope.value,
        part_scope=attempt_reference.part_scope.value,
    )
    population = dataclasses.replace(
        seed,
        payload_lookup_account=FinlandMemberPayloadLookupAccount(
            expected_count=1,
            supplied_count=1,
            missing_count=0,
            attempts=(attempt,),
        ),
    )
    return _checked_matrix_population(population)


def _with_changed_occurrence_source(
    terminal: CompiledExactSectionReplace,
    source: compiled_owner.FinlandCompiledExactSectionReplaceSource,
) -> CompiledExactSectionReplace:
    occurrence = copy.copy(terminal.occurrence)
    object.__setattr__(occurrence, "source", source)
    object.__setattr__(
        occurrence,
        "occurrence_id",
        leaf_hash(
            compiled_owner._OCCURRENCE_DOMAIN,
            compiled_owner._occurrence_preimage(source=source),
        ),
    )
    changed = copy.copy(terminal)
    object.__setattr__(changed, "occurrence", occurrence)
    return changed


def _mutate_formula_source(
    terminal: CompiledExactSectionReplace,
) -> CompiledExactSectionReplace:
    alternate = _synthetic_population(labels=("8",)).formula_account
    assert alternate is not None
    source = copy.copy(terminal.occurrence.source)
    object.__setattr__(source, "formula_account", alternate)
    return _with_changed_occurrence_source(terminal, source)


def _mutate_member_coordinate(
    terminal: CompiledExactSectionReplace,
) -> CompiledExactSectionReplace:
    coordinate = copy.copy(terminal.occurrence.source.coordinate)
    object.__setattr__(coordinate, "quote_hash", _root("8"))
    source = copy.copy(terminal.occurrence.source)
    object.__setattr__(source, "coordinate", coordinate)
    return _with_changed_occurrence_source(terminal, source)


def _mutate_payload_binding(
    terminal: CompiledExactSectionReplace,
) -> CompiledExactSectionReplace:
    observation = copy.copy(terminal.occurrence.source.payload_binding_observation)
    object.__setattr__(observation, "formula_occurrence_id", _root("8"))
    source = copy.copy(terminal.occurrence.source)
    object.__setattr__(source, "payload_binding_observation", observation)
    return _with_changed_occurrence_source(terminal, source)


def _mutate_payload_value(
    terminal: CompiledExactSectionReplace,
) -> CompiledExactSectionReplace:
    construction = copy.copy(terminal.occurrence.construction)
    object.__setattr__(construction, "payload_value_root", _root("8"))
    occurrence = copy.copy(terminal.occurrence)
    object.__setattr__(occurrence, "construction", construction)
    changed = copy.copy(terminal)
    object.__setattr__(changed, "occurrence", occurrence)
    return changed


def _mutate_replace_action(
    terminal: CompiledExactSectionReplace,
) -> CompiledExactSectionReplace:
    construction = copy.copy(terminal.occurrence.construction)
    object.__setattr__(construction, "affected_work_id", "matrix/other-work")
    occurrence = copy.copy(terminal.occurrence)
    object.__setattr__(occurrence, "construction", construction)
    changed = copy.copy(terminal)
    object.__setattr__(changed, "occurrence", occurrence)
    return changed


def _mutate_source_claims(
    terminal: CompiledExactSectionReplace,
) -> CompiledExactSectionReplace:
    claims = copy.copy(terminal.occurrence.source_claims)
    object.__setattr__(claims, "temporal", "matrix_changed")
    occurrence = copy.copy(terminal.occurrence)
    object.__setattr__(occurrence, "source_claims", claims)
    changed = copy.copy(terminal)
    object.__setattr__(changed, "occurrence", occurrence)
    return changed


_RELATION_WITNESSES = (
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.FORMULA_ACCOUNT,
        packet_disposition=FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
        build_population=_matrix_invalid_input,
        mutate_terminal=None,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_SELECTION,
    ),
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.POPULATION_SOURCE_ROOTS,
        packet_disposition=FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
        build_population=_matrix_source_expression_root_absent,
        mutate_terminal=None,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_SELECTION,
    ),
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.MEMBER_IDENTITY,
        packet_disposition=FinlandAmendmentMemberDisposition.UNACCOUNTED,
        build_population=lambda: _matrix_local_member(disposition=FinlandAmendmentMemberDisposition.UNACCOUNTED),
        mutate_terminal=None,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_SELECTION,
    ),
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.LOOKUP_CARDINALITY,
        packet_disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
        build_population=_matrix_positive_with_excess,
        mutate_terminal=None,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_SELECTION,
    ),
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.MEMBER_ACCEPTED,
        packet_disposition=FinlandAmendmentMemberDisposition.REJECTED,
        build_population=lambda: _matrix_local_member(disposition=FinlandAmendmentMemberDisposition.REJECTED),
        mutate_terminal=None,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_SELECTION,
    ),
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE,
        packet_disposition=FinlandAmendmentMemberDisposition.UNSUPPORTED,
        build_population=lambda: _matrix_source_shape(shape="descendant"),
        mutate_terminal=None,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_SELECTION,
    ),
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.MEMBER_SCOPE,
        packet_disposition=FinlandAmendmentMemberDisposition.AMBIGUOUS,
        build_population=lambda: _matrix_source_shape(shape="specified_scope"),
        mutate_terminal=None,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_SELECTION,
    ),
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.FORMULA_SOURCE,
        packet_disposition=FinlandAmendmentMemberDisposition.ACCEPTED,
        build_population=lambda: _checked_matrix_population(_synthetic_population(labels=("7",))),
        mutate_terminal=_mutate_formula_source,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
    ),
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.MEMBER_COORDINATE,
        packet_disposition=FinlandAmendmentMemberDisposition.ACCEPTED,
        build_population=lambda: _checked_matrix_population(_synthetic_population(labels=("7",))),
        mutate_terminal=_mutate_member_coordinate,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN,
    ),
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.MEMBER_ATTEMPT,
        packet_disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
        build_population=_matrix_attempt_reference_mismatch,
        mutate_terminal=None,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_SELECTION,
    ),
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.PAYLOAD_BINDING,
        packet_disposition=FinlandAmendmentMemberDisposition.ACCEPTED,
        build_population=lambda: _checked_matrix_population(_synthetic_population(labels=("7",))),
        mutate_terminal=_mutate_payload_binding,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
    ),
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.PAYLOAD_VALUE,
        packet_disposition=FinlandAmendmentMemberDisposition.ACCEPTED,
        build_population=lambda: _checked_matrix_population(_synthetic_population(labels=("7",))),
        mutate_terminal=_mutate_payload_value,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
    ),
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.REPLACE_ACTION,
        packet_disposition=FinlandAmendmentMemberDisposition.ACCEPTED,
        build_population=lambda: _checked_matrix_population(_synthetic_population(labels=("7",))),
        mutate_terminal=_mutate_replace_action,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.ACTION_JOIN,
    ),
    _RelationWitness(
        relation=FinlandCompiledPositiveRelation.SOURCE_CLAIMS,
        packet_disposition=FinlandAmendmentMemberDisposition.ACCEPTED,
        build_population=lambda: _checked_matrix_population(_synthetic_population(labels=("7",))),
        mutate_terminal=_mutate_source_claims,
        disagreement_code=FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_CLAIMS,
    ),
)
_RELATION_WITNESS_BY_NAME = {witness.relation: witness for witness in _RELATION_WITNESSES}


class _MatrixConstructionError(ValueError):
    """Named test-fixture boundary failure, retained as an infeasible row."""


# These are the relations whose truth is owned by the checked population
# itself.  The first four are supplied by the global/lookup carrier axes;
# source shape/scope/attempt are the independently composable mutation axis.
# The remaining six relations join a positive compiled terminal; their
# independent negative cases stay in ``_RELATION_WITNESSES`` and are not
# claimed by this population-only matrix.
_MATRIX_POPULATION_RELATIONS = (
    FinlandCompiledPositiveRelation.FORMULA_ACCOUNT,
    FinlandCompiledPositiveRelation.POPULATION_SOURCE_ROOTS,
    FinlandCompiledPositiveRelation.MEMBER_IDENTITY,
    FinlandCompiledPositiveRelation.LOOKUP_CARDINALITY,
    FinlandCompiledPositiveRelation.MEMBER_ACCEPTED,
    FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE,
    FinlandCompiledPositiveRelation.MEMBER_SCOPE,
    FinlandCompiledPositiveRelation.MEMBER_ATTEMPT,
)
_MATRIX_RELATION_MUTATIONS = (
    FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE,
    FinlandCompiledPositiveRelation.MEMBER_SCOPE,
    FinlandCompiledPositiveRelation.MEMBER_ATTEMPT,
)
_MATRIX_RELATION_AXIS = (
    (),
    *((relation,) for relation in _MATRIX_RELATION_MUTATIONS),
    *combinations(_MATRIX_RELATION_MUTATIONS, 2),
    *combinations(_MATRIX_RELATION_MUTATIONS, 3),
)

# Verbatim witnesses from ``sol_review_w2a_step2_pass3_OUT.md``.  Keeping the
# source wording here makes these rows directly assertable by the matrix and
# by the hand-off report; it also prevents a later shortening from losing the
# exact witness that motivated the correction.
P3_F1_FEASIBLE_COMBINATIONS = (
    "normal / accepted / excess / `LOOKUP_CARDINALITY`",
    "normal / accepted / excess / `MEMBER_REFERENCE_SHAPE`",
    "normal / accepted / excess / `MEMBER_SCOPE`",
    "normal / accepted / excess / `MEMBER_ATTEMPT`",
    "invalid input / accepted / excess / `FORMULA_ACCOUNT`",
    "source-expression root absent / source-integrity member / excess / `POPULATION_SOURCE_ROOTS`",
    "coordinate root absent / source-integrity member / excess / `POPULATION_SOURCE_ROOTS`",
    "non-verified formula / unavailable member / excess / `FORMULA_ACCOUNT`",
    "normal / rejected / excess / `MEMBER_ACCEPTED`",
    "normal / unaccounted / excess / `MEMBER_IDENTITY`",
    "normal / payload-not-computed / excess / `MEMBER_ACCEPTED`",
)
P3_F1_REJECTED_MEMBER_COMBINATIONS = (
    "a rejected member with a non-verified formula",
    "a rejected member with an absent source-expression root",
    "a rejected member with an absent coordinate root",
    "a rejected member with a source-expression invalid-input commitment",
)


@dataclass(frozen=True, slots=True)
class _RealizedMatrixConditions:
    """Truth vector read back from one checked population."""

    global_state: _MatrixGlobalState
    member_disposition: FinlandAmendmentMemberDisposition
    excess_count: int
    relation_violations: tuple[FinlandCompiledPositiveRelation, ...]

    @property
    def conditions(self) -> tuple[str, ...]:
        relation = "+".join(item.value for item in self.relation_violations) or "none"
        return (
            f"global={self.global_state.value}",
            f"member_disposition={self.member_disposition.value}",
            f"lookup={'excess' if self.excess_count else 'exact'}",
            f"relation={relation}",
        )


@dataclass(frozen=True, slots=True)
class _PacketOracleResult:
    """One packet-derived terminal and the exact row that controls it."""

    disposition: FinlandAmendmentMemberDisposition
    citation: str


_PACKET_EXISTING_MEMBER_ROW = '::Existing member dispositions'
_PACKET_OBSERVED_ATTEMPT_ROW = (
    '::Lookup and integrity rows — Expected-position OBSERVED attempt'
)
_PACKET_BINDING_FAILURE_ROW = (
    '::Lookup and integrity rows — BINDING_FAILURE, PAYLOAD_LOOKUP_FAILURE, and MISSING'
)
_PACKET_PAYLOAD_FAILURE_ROW = (
    '::Lookup and integrity rows — OBSERVATION_FAILURE with PayloadValueUnavailable or PayloadValueClosureResidual'
)
_PACKET_OTHER_OBSERVATION_FAILURE_ROW = (
    '::Lookup and integrity rows — Any other expected-position OBSERVATION_FAILURE'
)
_PACKET_EXCESS_ROW = '::Lookup and integrity rows — EXCESS attempt'
_PACKET_INVALID_INPUT_ROW = (
    '::Lookup and integrity rows — FORMULA_ACCOUNT_INVALID and SOURCE_EXPRESSION_POPULATION_INVALID'
)
_PACKET_COORDINATE_INTEGRITY_ROW = (
    '::Lookup and integrity rows — Coordinate observation absent or invalid'
)
_PACKET_NON_VERIFIED_FORMULA_ROW = (
    '::Lookup and integrity rows — Valid but non-VERIFIED formula account'
)

_PACKET_STATIC_RELATION_RESULTS = {
    "population_source_roots": _PacketOracleResult(
        FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
        _PACKET_COORDINATE_INTEGRITY_ROW,
    ),
    "lookup_cardinality": _PacketOracleResult(
        FinlandAmendmentMemberDisposition.CONTRADICTION,
        _PACKET_EXCESS_ROW,
    ),
    "member_reference_shape": _PacketOracleResult(
        FinlandAmendmentMemberDisposition.UNSUPPORTED,
        _PACKET_EXISTING_MEMBER_ROW,
    ),
    "member_scope": _PacketOracleResult(
        FinlandAmendmentMemberDisposition.AMBIGUOUS,
        _PACKET_EXISTING_MEMBER_ROW,
    ),
}

# The packet's precedence is a test-oracle fact, independent of either
# producer/checker enum's iteration order.  The enum order is mirrored by a
# separate assertion below.
_PACKET_PRECEDENCE = (
    "formula_account",
    "population_source_roots",
    "member_identity",
    "lookup_cardinality",
    "member_accepted",
    "member_reference_shape",
    "member_scope",
    "formula_source",
    "member_coordinate",
    "member_attempt",
    "payload_binding",
    "payload_value",
    "replace_action",
    "source_claims",
)


def _packet_oracle(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
    attempt: FinlandMemberPayloadLookupAttempt,
    realized: _RealizedMatrixConditions,
) -> _PacketOracleResult:
    """Select one terminal solely from packet rows in packet order."""

    violating_relation_names = frozenset(
        relation.value for relation in realized.relation_violations
    )
    relation_name = next(
        (
            candidate
            for candidate in _PACKET_PRECEDENCE
            if candidate in violating_relation_names
        ),
        None,
    )
    if relation_name is None:
        return _PacketOracleResult(
            FinlandAmendmentMemberDisposition.ACCEPTED,
            _PACKET_OBSERVED_ATTEMPT_ROW,
        )
    if relation_name == "formula_account":
        if population.formula_account is None or population.invalid_input_commitments:
            return _PacketOracleResult(
                FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
                _PACKET_INVALID_INPUT_ROW,
            )
        return _PacketOracleResult(
            FinlandAmendmentMemberDisposition.UNAVAILABLE,
            _PACKET_NON_VERIFIED_FORMULA_ROW,
        )
    if relation_name == "member_identity":
        if member.disposition in {
            FinlandAmendmentMemberDisposition.UNACCOUNTED,
            FinlandAmendmentMemberDisposition.CONTRADICTION,
        }:
            return _PacketOracleResult(
                member.disposition,
                _PACKET_EXISTING_MEMBER_ROW,
            )
        if member.member_reference is None:
            return _PacketOracleResult(
                FinlandAmendmentMemberDisposition.UNACCOUNTED,
                _PACKET_EXISTING_MEMBER_ROW,
            )
        return _PacketOracleResult(
            FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
            _PACKET_COORDINATE_INTEGRITY_ROW,
        )
    if relation_name == "member_accepted":
        return _PacketOracleResult(
            member.disposition,
            _PACKET_EXISTING_MEMBER_ROW,
        )
    if relation_name == "member_attempt":
        if attempt.terminal in {
            FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
            FinlandMemberPayloadLookupTerminal.PAYLOAD_LOOKUP_FAILURE,
            FinlandMemberPayloadLookupTerminal.MISSING,
        }:
            return _PacketOracleResult(
                FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
                _PACKET_BINDING_FAILURE_ROW,
            )
        if attempt.terminal is FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE:
            failure = attempt.failure
            if failure is not None and failure.exception_type in {
                "PayloadValueUnavailable",
                "PayloadValueClosureResidual",
            }:
                return _PacketOracleResult(
                    FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_UNAVAILABLE,
                    _PACKET_PAYLOAD_FAILURE_ROW,
                )
            return _PacketOracleResult(
                FinlandAmendmentMemberDisposition.CONTRADICTION,
                _PACKET_OTHER_OBSERVATION_FAILURE_ROW,
            )
        return _PacketOracleResult(
            FinlandAmendmentMemberDisposition.CONTRADICTION,
            _PACKET_OBSERVED_ATTEMPT_ROW,
        )
    static_result = _PACKET_STATIC_RELATION_RESULTS.get(relation_name)
    if static_result is None:
        raise AssertionError(f"matrix packet oracle lacks relation row: {relation_name}")
    return static_result


def _matrix_relation_conditions(
    relation_violations: tuple[FinlandCompiledPositiveRelation, ...],
) -> str:
    return "+".join(relation.value for relation in relation_violations) or "none"


def _matrix_advertised_conditions(
    candidate: _MatrixCandidate,
) -> tuple[str, ...]:
    return (
        f"global={candidate.global_state.value}",
        f"member_disposition={candidate.member_disposition.value}",
        f"lookup={'excess' if candidate.with_excess else 'exact'}",
        f"relation={_matrix_relation_conditions(candidate.relation_violations)}",
    )


def _matrix_global_state_for(
    population: FinlandAmendmentMemberEffectPopulation,
) -> _MatrixGlobalState:
    if population.formula_account is None:
        return _MatrixGlobalState.FORMULA_ABSENT
    if population.invalid_input_commitments:
        return _MatrixGlobalState.INVALID_INPUT
    if population.formula_account.disposition is not FinlandPhysicalOccurrenceDisposition.VERIFIED:
        return _MatrixGlobalState.FORMULA_NON_VERIFIED
    if population.source_expression_observation_root is None:
        return _MatrixGlobalState.SOURCE_EXPRESSION_ROOT_ABSENT
    if population.coordinate_observation_root is None:
        return _MatrixGlobalState.COORDINATE_ROOT_ABSENT
    return _MatrixGlobalState.NORMAL


def _matrix_realized_conditions(
    population: FinlandAmendmentMemberEffectPopulation,
) -> _RealizedMatrixConditions:
    """Read all relation predicates independently from the checked carriers."""

    member = population.members[0]
    attempt = population.payload_lookup_account.attempts[0]
    checker_violations = tuple(
        relation
        for relation in FinlandCompiledPositiveRelation
        if not checker_owner._positive_relation_holds(
            relation,
            population=population,
            member=member,
            attempt=attempt,
            terminal=None,
        )
    )
    producer_violations = tuple(
        relation
        for relation in FinlandCompiledPositiveRelation
        if not compiled_owner._compiled_positive_relation_holds(
            compiled_owner._CompiledPositiveRelation(relation.value),
            population=population,
            member=member,
            attempt=attempt,
            terminal=None,
        )
    )
    if producer_violations != checker_violations:
        raise _MatrixConstructionError(
            "producer_checker_relation_readback_disagreement: "
            f"producer={producer_violations}; checker={checker_violations}"
        )
    excess_count = max(
        0,
        population.payload_lookup_account.supplied_count - population.payload_lookup_account.expected_count,
    )
    return _RealizedMatrixConditions(
        global_state=_matrix_global_state_for(population),
        member_disposition=member.disposition,
        excess_count=excess_count,
        relation_violations=checker_violations,
    )


def _matrix_constraint(candidate: _MatrixCandidate) -> str | None:
    """Return only a genuine carrier impossibility, never a blanket exclusion."""

    if candidate.global_state is _MatrixGlobalState.FORMULA_ABSENT and (
        candidate.with_excess or FinlandCompiledPositiveRelation.LOOKUP_CARDINALITY in candidate.relation_violations
    ):
        return "absent_formula_builder_has_no_independent_lookup_population"
    return None


def _matrix_global_population(
    *,
    global_state: _MatrixGlobalState,
    with_excess: bool,
) -> FinlandAmendmentMemberEffectPopulation:
    if global_state is _MatrixGlobalState.FORMULA_ABSENT:
        if with_excess:
            raise _MatrixConstructionError("absent_formula_builder_has_no_independent_lookup_population")
        return _matrix_formula_absent()
    if global_state is _MatrixGlobalState.INVALID_INPUT:
        return _matrix_invalid_input(with_excess=with_excess)
    if global_state is _MatrixGlobalState.FORMULA_NON_VERIFIED:
        return _matrix_non_verified_formula(with_excess=with_excess)
    if global_state is _MatrixGlobalState.SOURCE_EXPRESSION_ROOT_ABSENT:
        return _matrix_source_expression_root_absent(with_excess=with_excess)
    if global_state is _MatrixGlobalState.COORDINATE_ROOT_ABSENT:
        return _matrix_coordinate_root_absent(with_excess=with_excess)
    return _checked_matrix_population(_synthetic_population(labels=("7",), with_excess=with_excess))


def _matrix_member_identity_for(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    member: FinlandAmendmentMemberEffect,
) -> str:
    coordinate = member.coordinate_member
    return member_effect_owner._member_identity_digest(
        request=population.request,
        label=member.label,
        byte_span=(None if coordinate is None else coordinate.source_byte_span.contiguous),
        quote_hash=(None if coordinate is None else coordinate.quote_hash),
        formula_account_root=population.formula_account_root,
        member_reference=member.member_reference,
        source_expression_observation_root=population.source_expression_observation_root,
        coordinate_observation_root=population.coordinate_observation_root,
        coordinate_member_root=member.coordinate_member_root,
    )


def _matrix_positive_member_for(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    index: int,
) -> FinlandAmendmentMemberEffect:
    labels = tuple(member.label for member in population.members)
    seed = _synthetic_population(labels=labels)
    if index >= len(seed.members):
        raise _MatrixConstructionError("member_axis_index_is_outside_checked_denominator")
    source = seed.members[index]
    member_identity = _matrix_member_identity_for(
        population=population,
        member=source,
    )
    proposition = source.idempotence_proposition
    if proposition is None:
        raise _MatrixConstructionError("positive_member_has_no_idempotence_proposition")
    return dataclasses.replace(
        source,
        member_identity=member_identity,
        source_expression_observation_root=population.source_expression_observation_root,
        coordinate_observation_root=population.coordinate_observation_root,
        idempotence_proposition=dataclasses.replace(
            proposition,
            member_identity=member_identity,
        ),
    )


def _matrix_member_for_disposition(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    disposition: FinlandAmendmentMemberDisposition,
    index: int = 0,
) -> FinlandAmendmentMemberEffect:
    current = population.members[index]
    if disposition is FinlandAmendmentMemberDisposition.ACCEPTED:
        return _matrix_positive_member_for(population=population, index=index)
    if disposition is FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED:
        positive = _matrix_positive_member_for(population=population, index=index)
        return dataclasses.replace(
            positive,
            payload=None,
            payload_value_root=None,
            replace_intent=None,
            disposition=disposition,
            detail="matrix payload value is not computed",
            idempotence_proposition=None,
        )
    return member_effect_owner._terminal_member(
        request=population.request,
        label=current.label,
        formula_account_root=population.formula_account_root,
        disposition=disposition,
        detail="matrix carrier disposition",
        member_reference=current.member_reference,
        coordinate_member=current.coordinate_member,
        source_expression_observation_root=population.source_expression_observation_root,
        coordinate_observation_root=population.coordinate_observation_root,
    )


def _matrix_apply_member_axis(
    *,
    population: FinlandAmendmentMemberEffectPopulation,
    disposition: FinlandAmendmentMemberDisposition,
) -> FinlandAmendmentMemberEffectPopulation:
    members = list(population.members)
    members[0] = _matrix_member_for_disposition(
        population=population,
        disposition=disposition,
    )
    attempts = list(population.payload_lookup_account.attempts)
    if disposition in {
        FinlandAmendmentMemberDisposition.ACCEPTED,
        FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED,
    }:
        seed = _synthetic_population(labels=tuple(member.label for member in members))
        attempts[0] = seed.payload_lookup_account.attempts[0]
    elif attempts[0].terminal is FinlandMemberPayloadLookupTerminal.OBSERVED:
        attempts[0] = _matrix_failed_attempt(attempts[0])
    owned = sum(member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED for member in members)
    lookup = dataclasses.replace(
        population.payload_lookup_account,
        attempts=tuple(attempts),
        supplied_count=(
            population.payload_lookup_account.expected_count
            + len(attempts[population.payload_lookup_account.expected_count :])
            if disposition
            in {
                FinlandAmendmentMemberDisposition.ACCEPTED,
                FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED,
            }
            else population.payload_lookup_account.supplied_count
        ),
        missing_count=(
            0
            if disposition
            in {
                FinlandAmendmentMemberDisposition.ACCEPTED,
                FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED,
            }
            else population.payload_lookup_account.missing_count
        ),
    )
    return _checked_matrix_population(
        dataclasses.replace(
            population,
            members=tuple(members),
            coverage_owned=owned,
            coverage_residual=len(members) - owned,
            payload_lookup_account=lookup,
        )
    )


def _matrix_mutate_source_shape(
    population: FinlandAmendmentMemberEffectPopulation,
    *,
    shape: str,
) -> FinlandAmendmentMemberEffectPopulation:
    member = population.members[0]
    reference = member.member_reference
    if reference is None:
        return population
    if shape == "descendant":
        changed_reference = dataclasses.replace(
            reference,
            subreferences=(
                *reference.subreferences,
                SourceExpressionSubReference(item="1"),
            ),
        )
    elif shape == "specified_scope":
        changed_reference = dataclasses.replace(
            reference,
            chapter_scope=SourceExpressionScope(
                SourceExpressionScopeKind.EXPLICIT,
                "matrix-chapter",
            ),
        )
    else:
        raise _MatrixConstructionError(f"unknown_matrix_source_shape:{shape}")
    observation = member.payload_binding_observation
    if observation is not None and shape == "specified_scope":
        changed_observation = dataclasses.replace(
            observation,
            lookup=dataclasses.replace(
                observation.lookup,
                query=dataclasses.replace(
                    observation.lookup.query,
                    chapter=changed_reference.chapter_scope.value,
                ),
            ),
        )
    else:
        changed_observation = observation
    changed_identity = member_effect_owner._member_identity_digest(
        request=population.request,
        label=member.label,
        byte_span=member.source_byte_span,
        quote_hash=member.quote_hash,
        formula_account_root=population.formula_account_root,
        member_reference=changed_reference,
        source_expression_observation_root=population.source_expression_observation_root,
        coordinate_observation_root=population.coordinate_observation_root,
        coordinate_member_root=member.coordinate_member_root,
    )
    proposition = member.idempotence_proposition
    changed_proposition = (
        None
        if proposition is None
        else dataclasses.replace(
            proposition,
            member_identity=changed_identity,
            source_expression_member_root=source_expression_member_root(changed_reference),
        )
    )
    changed_member = dataclasses.replace(
        member,
        member_reference=changed_reference,
        member_identity=changed_identity,
        payload_binding_observation=changed_observation,
        detail=f"matrix checked {shape} source shape",
        idempotence_proposition=changed_proposition,
    )
    attempts = list(population.payload_lookup_account.attempts)
    first = attempts[0]
    if first.member_reference == reference:
        attempts[0] = dataclasses.replace(
            first,
            chapter_scope=changed_reference.chapter_scope.value,
            part_scope=changed_reference.part_scope.value,
            member_reference=changed_reference,
            payload_binding_observation=changed_observation,
        )
    members = list(population.members)
    members[0] = changed_member
    return _checked_matrix_population(
        dataclasses.replace(
            population,
            members=tuple(members),
            payload_lookup_account=dataclasses.replace(
                population.payload_lookup_account,
                attempts=tuple(attempts),
            ),
        )
    )


def _matrix_mutate_attempt(
    population: FinlandAmendmentMemberEffectPopulation,
) -> FinlandAmendmentMemberEffectPopulation:
    member = population.members[0]
    attempt = population.payload_lookup_account.attempts[0]
    reference = member.member_reference or attempt.member_reference
    if reference is None or attempt.terminal is not FinlandMemberPayloadLookupTerminal.OBSERVED:
        return population
    changed_reference = dataclasses.replace(
        reference,
        subreferences=(
            *reference.subreferences,
            SourceExpressionSubReference(facet=FacetKind.HEADING),
        ),
    )
    changed_attempt = dataclasses.replace(
        attempt,
        chapter_scope=changed_reference.chapter_scope.value,
        part_scope=changed_reference.part_scope.value,
        member_reference=changed_reference,
    )
    attempts = list(population.payload_lookup_account.attempts)
    attempts[0] = changed_attempt
    return _checked_matrix_population(
        dataclasses.replace(
            population,
            payload_lookup_account=dataclasses.replace(
                population.payload_lookup_account,
                attempts=tuple(attempts),
            ),
        )
    )


def _matrix_population_for(
    candidate: _MatrixCandidate,
) -> FinlandAmendmentMemberEffectPopulation:
    relation_violations = set(candidate.relation_violations)
    population = _matrix_global_population(
        global_state=candidate.global_state,
        with_excess=candidate.with_excess,
    )
    population = _matrix_apply_member_axis(
        population=population,
        disposition=candidate.member_disposition,
    )
    if FinlandCompiledPositiveRelation.MEMBER_IDENTITY in relation_violations:
        population = _matrix_apply_member_axis(
            population=population,
            disposition=FinlandAmendmentMemberDisposition.UNACCOUNTED,
        )
    if FinlandCompiledPositiveRelation.MEMBER_ACCEPTED in relation_violations:
        population = _matrix_apply_member_axis(
            population=population,
            disposition=FinlandAmendmentMemberDisposition.REJECTED,
        )
    if FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE in relation_violations:
        population = _matrix_mutate_source_shape(population, shape="descendant")
    if FinlandCompiledPositiveRelation.MEMBER_SCOPE in relation_violations:
        population = _matrix_mutate_source_shape(population, shape="specified_scope")
    if FinlandCompiledPositiveRelation.MEMBER_ATTEMPT in relation_violations:
        population = _matrix_mutate_attempt(population)
    return _checked_matrix_population(population)


def _matrix_mismatch_reason(
    *,
    candidate: _MatrixCandidate,
    advertised: tuple[str, ...],
    realized: _RealizedMatrixConditions,
) -> str | None:
    differences = []
    if candidate.global_state is not realized.global_state:
        differences.append("global_state")
    if candidate.member_disposition is not realized.member_disposition:
        differences.append("member_disposition")
    if candidate.with_excess != bool(realized.excess_count):
        differences.append("lookup_cardinality")
    if set(candidate.relation_violations) != set(realized.relation_violations):
        differences.append("relation_violations")
    if not differences:
        return None
    return (
        "advertised_vs_realized_mismatch: "
        + ",".join(differences)
        + f"; advertised={advertised}; realized={realized.conditions}"
    )


def _matrix_witness_label(candidate: _MatrixCandidate) -> str | None:
    """Name the pass-3 rows and rejected-member examples in the matrix."""

    if not candidate.relation_violations and candidate.with_excess:
        if (
            candidate.global_state is _MatrixGlobalState.NORMAL
            and candidate.member_disposition is FinlandAmendmentMemberDisposition.ACCEPTED
        ):
            return P3_F1_FEASIBLE_COMBINATIONS[0]
        if (
            candidate.global_state is _MatrixGlobalState.INVALID_INPUT
            and candidate.member_disposition is FinlandAmendmentMemberDisposition.ACCEPTED
        ):
            return P3_F1_FEASIBLE_COMBINATIONS[4]
        if (
            candidate.global_state is _MatrixGlobalState.SOURCE_EXPRESSION_ROOT_ABSENT
            and candidate.member_disposition is FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        ):
            return P3_F1_FEASIBLE_COMBINATIONS[5]
        if (
            candidate.global_state is _MatrixGlobalState.COORDINATE_ROOT_ABSENT
            and candidate.member_disposition is FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY
        ):
            return P3_F1_FEASIBLE_COMBINATIONS[6]
        if (
            candidate.global_state is _MatrixGlobalState.FORMULA_NON_VERIFIED
            and candidate.member_disposition is FinlandAmendmentMemberDisposition.UNAVAILABLE
        ):
            return P3_F1_FEASIBLE_COMBINATIONS[7]
        if (
            candidate.global_state is _MatrixGlobalState.NORMAL
            and candidate.member_disposition is FinlandAmendmentMemberDisposition.REJECTED
        ):
            return P3_F1_FEASIBLE_COMBINATIONS[8]
        if (
            candidate.global_state is _MatrixGlobalState.NORMAL
            and candidate.member_disposition is FinlandAmendmentMemberDisposition.UNACCOUNTED
        ):
            return P3_F1_FEASIBLE_COMBINATIONS[9]
        if (
            candidate.global_state is _MatrixGlobalState.NORMAL
            and candidate.member_disposition is FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED
        ):
            return P3_F1_FEASIBLE_COMBINATIONS[10]
    if (
        candidate.with_excess
        and candidate.global_state is _MatrixGlobalState.NORMAL
        and candidate.member_disposition is FinlandAmendmentMemberDisposition.ACCEPTED
        and len(candidate.relation_violations) == 1
    ):
        relation = candidate.relation_violations[0]
        relation_index = {
            FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE: 1,
            FinlandCompiledPositiveRelation.MEMBER_SCOPE: 2,
            FinlandCompiledPositiveRelation.MEMBER_ATTEMPT: 3,
        }.get(relation)
        if relation_index is not None:
            return P3_F1_FEASIBLE_COMBINATIONS[relation_index]
    if not candidate.relation_violations and not candidate.with_excess:
        rejected_labels = {
            _MatrixGlobalState.FORMULA_NON_VERIFIED: P3_F1_REJECTED_MEMBER_COMBINATIONS[0],
            _MatrixGlobalState.SOURCE_EXPRESSION_ROOT_ABSENT: P3_F1_REJECTED_MEMBER_COMBINATIONS[1],
            _MatrixGlobalState.COORDINATE_ROOT_ABSENT: P3_F1_REJECTED_MEMBER_COMBINATIONS[2],
            _MatrixGlobalState.INVALID_INPUT: P3_F1_REJECTED_MEMBER_COMBINATIONS[3],
        }
        if candidate.member_disposition is FinlandAmendmentMemberDisposition.REJECTED:
            return rejected_labels.get(candidate.global_state)
    return None


def _matrix_residual_total(
    population: FinlandAmendmentMemberEffectPopulation,
) -> int:
    return len(population.invalid_input_commitments) + sum(
        attempt.terminal is FinlandMemberPayloadLookupTerminal.EXCESS
        for attempt in population.payload_lookup_account.attempts
    )


def _derive_state_matrix() -> tuple[
    tuple[_FeasibleStateScenario, ...],
    tuple[_FeasibleStateAlias, ...],
    tuple[_UnrealizableStateCombination, ...],
]:
    feasible: list[_FeasibleStateScenario] = []
    aliases: list[_FeasibleStateAlias] = []
    unrealizable: list[_UnrealizableStateCombination] = []
    seen_realized: set[_RealizedMatrixConditions] = set()
    candidates = cartesian_product(
        tuple(_MatrixGlobalState),
        tuple(FinlandAmendmentMemberDisposition),
        (False, True),
        _MATRIX_RELATION_AXIS,
    )
    for global_state, member_disposition, with_excess, relation_violations in candidates:
        candidate = _MatrixCandidate(
            global_state=global_state,
            member_disposition=member_disposition,
            with_excess=with_excess,
            relation_violations=tuple(relation_violations),
        )
        advertised = _matrix_advertised_conditions(candidate)
        constraint = _matrix_constraint(candidate)
        if constraint is not None:
            unrealizable.append(
                _UnrealizableStateCombination(
                    conditions=advertised,
                    justification=constraint,
                )
            )
            continue
        try:
            population = _matrix_population_for(candidate)
        except (AssertionError, TypeError, ValueError) as error:
            detail = str(error)[:320] or type(error).__name__
            unrealizable.append(
                _UnrealizableStateCombination(
                    conditions=advertised,
                    justification=(f"upstream_checked_boundary_rejected: {type(error).__name__}: {detail}"),
                )
            )
            continue
        realized = _matrix_realized_conditions(population)
        if not set(candidate.relation_violations).issubset(set(realized.relation_violations)):
            unrealizable.append(
                _UnrealizableStateCombination(
                    conditions=advertised,
                    justification=(
                        f"advertised_relation_not_realized_at_population_boundary; realized={realized.conditions}"
                    ),
                    realized_conditions=realized.conditions,
                )
            )
            continue
        if realized in seen_realized:
            aliases.append(
                _FeasibleStateAlias(
                    advertised_conditions=advertised,
                    realized_conditions=realized.conditions,
                    reason="canonical realized condition vector already retained",
                )
            )
            continue
        seen_realized.add(realized)
        mismatch_reason = _matrix_mismatch_reason(
            candidate=candidate,
            advertised=advertised,
            realized=realized,
        )
        packet_results = tuple(
            _packet_oracle(
                population=population,
                member=member,
                attempt=attempt,
                realized=realized,
            )
            for member, attempt in zip(
                population.members,
                population.payload_lookup_account.attempts[: len(population.members)],
                strict=True,
            )
        )
        realized_conditions = realized.conditions
        feasible.append(
            _FeasibleStateScenario(
                name="__".join(condition.split("=", 1)[1] for condition in realized_conditions),
                conditions=realized_conditions,
                advertised_conditions=advertised,
                realized_conditions=realized_conditions,
                realized_relation_violations=realized.relation_violations,
                mismatch_reason=mismatch_reason,
                witness=_matrix_witness_label(candidate),
                expected_dispositions=tuple(result.disposition for result in packet_results),
                expected_packet_citations=tuple(result.citation for result in packet_results),
                expected_residual_total=_matrix_residual_total(population),
                build_population=lambda candidate=candidate: _matrix_population_for(candidate),
            )
        )
    return tuple(feasible), tuple(aliases), tuple(unrealizable)


(
    _FEASIBLE_STATE_MATRIX,
    _FEASIBLE_STATE_ALIASES,
    _UNREALIZABLE_STATE_COMBINATIONS,
) = _derive_state_matrix()

_RELATION_PRECEDENCE_INDEX = {relation: index for index, relation in enumerate(FinlandCompiledPositiveRelation)}
_REALIZED_COFAILING_PAIRS = tuple(
    sorted(
        {
            pair
            for scenario in _FEASIBLE_STATE_MATRIX
            for pair in combinations(scenario.realized_relation_violations, 2)
        },
        key=lambda pair: (
            _RELATION_PRECEDENCE_INDEX[pair[0]],
            _RELATION_PRECEDENCE_INDEX[pair[1]],
        ),
    )
)
_PRECEDENCE_WITNESSES = (
    _PrecedenceWitness(
        name="lookup_before_reference_shape",
        earlier=FinlandCompiledPositiveRelation.LOOKUP_CARDINALITY,
        later=FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE,
        candidate=_MatrixCandidate(
            _MatrixGlobalState.NORMAL,
            FinlandAmendmentMemberDisposition.ACCEPTED,
            True,
            (FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE,),
        ),
        expected_disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
        expected_packet_citation=_PACKET_EXCESS_ROW,
    ),
    _PrecedenceWitness(
        name="lookup_before_scope",
        earlier=FinlandCompiledPositiveRelation.LOOKUP_CARDINALITY,
        later=FinlandCompiledPositiveRelation.MEMBER_SCOPE,
        candidate=_MatrixCandidate(
            _MatrixGlobalState.NORMAL,
            FinlandAmendmentMemberDisposition.ACCEPTED,
            True,
            (FinlandCompiledPositiveRelation.MEMBER_SCOPE,),
        ),
        expected_disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
        expected_packet_citation=_PACKET_EXCESS_ROW,
    ),
    _PrecedenceWitness(
        name="reference_shape_before_scope",
        earlier=FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE,
        later=FinlandCompiledPositiveRelation.MEMBER_SCOPE,
        candidate=_MatrixCandidate(
            _MatrixGlobalState.NORMAL,
            FinlandAmendmentMemberDisposition.ACCEPTED,
            False,
            (
                FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE,
                FinlandCompiledPositiveRelation.MEMBER_SCOPE,
            ),
        ),
        expected_disposition=FinlandAmendmentMemberDisposition.UNSUPPORTED,
        expected_packet_citation=_PACKET_EXISTING_MEMBER_ROW,
    ),
    _PrecedenceWitness(
        name="member_accepted_before_reference_shape",
        earlier=FinlandCompiledPositiveRelation.MEMBER_ACCEPTED,
        later=FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE,
        candidate=_MatrixCandidate(
            _MatrixGlobalState.NORMAL,
            FinlandAmendmentMemberDisposition.REJECTED,
            False,
            (FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE,),
        ),
        expected_disposition=FinlandAmendmentMemberDisposition.REJECTED,
        expected_packet_citation=_PACKET_EXISTING_MEMBER_ROW,
    ),
    _PrecedenceWitness(
        name="member_accepted_before_scope",
        earlier=FinlandCompiledPositiveRelation.MEMBER_ACCEPTED,
        later=FinlandCompiledPositiveRelation.MEMBER_SCOPE,
        candidate=_MatrixCandidate(
            _MatrixGlobalState.NORMAL,
            FinlandAmendmentMemberDisposition.REJECTED,
            False,
            (FinlandCompiledPositiveRelation.MEMBER_SCOPE,),
        ),
        expected_disposition=FinlandAmendmentMemberDisposition.REJECTED,
        expected_packet_citation=_PACKET_EXISTING_MEMBER_ROW,
    ),
    _PrecedenceWitness(
        name="reference_shape_before_attempt",
        earlier=FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE,
        later=FinlandCompiledPositiveRelation.MEMBER_ATTEMPT,
        candidate=_MatrixCandidate(
            _MatrixGlobalState.NORMAL,
            FinlandAmendmentMemberDisposition.ACCEPTED,
            False,
            (
                FinlandCompiledPositiveRelation.MEMBER_REFERENCE_SHAPE,
                FinlandCompiledPositiveRelation.MEMBER_ATTEMPT,
            ),
        ),
        expected_disposition=FinlandAmendmentMemberDisposition.UNSUPPORTED,
        expected_packet_citation=_PACKET_EXISTING_MEMBER_ROW,
    ),
    _PrecedenceWitness(
        name="scope_before_attempt",
        earlier=FinlandCompiledPositiveRelation.MEMBER_SCOPE,
        later=FinlandCompiledPositiveRelation.MEMBER_ATTEMPT,
        candidate=_MatrixCandidate(
            _MatrixGlobalState.NORMAL,
            FinlandAmendmentMemberDisposition.ACCEPTED,
            False,
            (
                FinlandCompiledPositiveRelation.MEMBER_SCOPE,
                FinlandCompiledPositiveRelation.MEMBER_ATTEMPT,
            ),
        ),
        expected_disposition=FinlandAmendmentMemberDisposition.AMBIGUOUS,
        expected_packet_citation=_PACKET_EXISTING_MEMBER_ROW,
    ),
)


def _terminal_disposition(
    terminal: CompiledExactSectionReplace | NonPositiveMember,
) -> FinlandAmendmentMemberDisposition:
    if type(terminal) is CompiledExactSectionReplace:
        return FinlandAmendmentMemberDisposition.ACCEPTED
    return terminal.disposition


def _producer_dispositions(
    account: FinlandCompiledExactSectionReplaceAccount,
) -> tuple[FinlandAmendmentMemberDisposition, ...]:
    return tuple(_terminal_disposition(terminal) for terminal in account.member_terminals)


def _reroot_forged_account(
    product: FinlandCompiledExactSectionReplaceAccount,
    terminals: tuple[CompiledExactSectionReplace | NonPositiveMember, ...],
) -> FinlandCompiledExactSectionReplaceAccount:
    success_pairs = compiled_owner._success_pairs(terminals)
    successful_population_root = leaf_hash(
        compiled_owner._SUCCESS_POPULATION_DOMAIN,
        {
            "schema": "lawvm.fi.compiled_exact_section_replace_success_population.v1",
            "profile": compiled_owner._COMPILED_PROFILE_ID,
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
    coverage = dataclasses.replace(
        product.coverage,
        positive_terminal_total=len(success_pairs),
        non_positive_terminal_total=len(terminals) - len(success_pairs),
    )
    mutant = copy.copy(product)
    object.__setattr__(mutant, "member_terminals", terminals)
    object.__setattr__(mutant, "coverage", coverage)
    object.__setattr__(
        mutant,
        "successful_population_root",
        successful_population_root,
    )
    ordered_terminals = sorted(terminals, key=compiled_owner._terminal_source_order)
    ordered_residuals = sorted(
        product.upstream_residuals,
        key=compiled_owner._residual_sort_key,
    )
    population = product.source_population
    account_root = leaf_hash(
        compiled_owner._ACCOUNT_DOMAIN,
        {
            "schema": "lawvm.fi.compiled_exact_section_replace_account.v1",
            "profile": compiled_owner._COMPILED_PROFILE_ID,
            "producer": compiled_owner._PRODUCER_ID,
            "source_population_root": population.population_root,
            "formula_account_root": population.formula_account_root,
            "source_expression_observation_root": (population.source_expression_observation_root),
            "coordinate_observation_root": population.coordinate_observation_root,
            "payload_lookup_account_root": population.payload_lookup_account.account_root,
            "successful_population_root": successful_population_root,
            "member_terminals": [compiled_owner._terminal_projection(terminal) for terminal in ordered_terminals],
            "lookup_attempts": [
                compiled_owner._lookup_attempt_projection(attempt)
                for attempt in population.payload_lookup_account.attempts
            ],
            "invalid_input_commitments": [
                compiled_owner._invalid_input_projection(commitment)
                for commitment in sorted(
                    population.invalid_input_commitments,
                    key=compiled_owner._invalid_input_sort_key,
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
            "coverage": compiled_owner._coverage_projection(coverage),
        },
    )
    object.__setattr__(mutant, "account_root", account_root)
    return mutant


def _forged_positive_for(
    witness: _RelationWitness,
    population: FinlandAmendmentMemberEffectPopulation,
    honest: FinlandCompiledExactSectionReplaceAccount,
) -> tuple[
    CompiledExactSectionReplace,
    FinlandCompiledExactSectionReplaceAccount,
]:
    if witness.mutate_terminal is not None:
        positive = _first_positive(honest)
        forged = witness.mutate_terminal(positive)
    else:
        seed_product = adapt_finland_amendment_member_effect_population(
            checked_population=_synthetic_population(labels=("7",))
        )
        forged = copy.copy(_first_positive(seed_product))
        relation = FinlandCompiledMemberSourceRelation(
            source_order=0,
            member_effect=population.members[0],
            lookup_attempt=population.payload_lookup_account.attempts[0],
            invalid_input_commitments=population.invalid_input_commitments,
        )
        object.__setattr__(forged, "source_relation", relation)
    terminals = (forged, *honest.member_terminals[1:])
    return forged, _reroot_forged_account(honest, terminals)


@pytest.mark.parametrize(
    "scenario",
    _FEASIBLE_STATE_MATRIX,
    ids=lambda scenario: scenario.name,
)
def test_feasible_state_matrix_reconciles_packet_producer_and_checker(
    scenario: _FeasibleStateScenario,
) -> None:
    population = scenario.build_population()
    realized = _matrix_realized_conditions(population)
    packet_results = tuple(
        _packet_oracle(
            population=population,
            member=member,
            attempt=attempt,
            realized=realized,
        )
        for member, attempt in zip(
            population.members,
            population.payload_lookup_account.attempts[: len(population.members)],
            strict=True,
        )
    )
    packet_dispositions = tuple(result.disposition for result in packet_results)
    packet_citations = tuple(result.citation for result in packet_results)
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    checker_expectations = tuple(
        checker_owner._expected_non_positive_disposition(
            population=population,
            member=member,
            attempt=attempt,
        )
        or FinlandAmendmentMemberDisposition.ACCEPTED
        for member, attempt in zip(
            population.members,
            population.payload_lookup_account.attempts[: len(population.members)],
            strict=True,
        )
    )
    result = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=product,
    )

    assert realized.conditions == scenario.conditions
    assert realized.conditions == scenario.realized_conditions
    assert packet_dispositions == scenario.expected_dispositions
    assert packet_citations == scenario.expected_packet_citations
    assert packet_dispositions == _producer_dispositions(product)
    assert packet_dispositions == checker_expectations
    assert Counter(_producer_dispositions(product)) == Counter(scenario.expected_dispositions)
    assert type(result) is FinlandCompiledExactSectionReplaceVerificationAgreement
    assert result.upstream_residual_terminal_total == scenario.expected_residual_total
    assert result.upstream_residual_terminal_total == len(product.upstream_residuals)


def test_feasible_state_matrix_is_derived_from_all_axes() -> None:
    candidate_total = len(_MatrixGlobalState) * len(FinlandAmendmentMemberDisposition) * 2 * len(_MATRIX_RELATION_AXIS)
    assert candidate_total == 1_056
    assert (
        len(_FEASIBLE_STATE_MATRIX) + len(_FEASIBLE_STATE_ALIASES) + len(_UNREALIZABLE_STATE_COMBINATIONS)
        == candidate_total
    )
    assert len(_FEASIBLE_STATE_MATRIX) == 440
    assert len(_FEASIBLE_STATE_ALIASES) == 448
    assert len(_UNREALIZABLE_STATE_COMBINATIONS) == 168
    assert len({scenario.conditions for scenario in _FEASIBLE_STATE_MATRIX}) == 440
    assert all(
        alias.advertised_conditions and alias.realized_conditions and alias.reason for alias in _FEASIBLE_STATE_ALIASES
    )
    assert all(combination.conditions and combination.justification for combination in _UNREALIZABLE_STATE_COMBINATIONS)
    assert Counter(combination.justification.split(":", 1)[0] for combination in _UNREALIZABLE_STATE_COMBINATIONS) == {
        "absent_formula_builder_has_no_independent_lookup_population": 88,
        "upstream_checked_boundary_rejected": 80,
    }
    assert sum(len(scenario.realized_relation_violations) > 1 for scenario in _FEASIBLE_STATE_MATRIX) == 432


def test_absent_formula_rejects_independent_excess_binding_at_checked_join() -> None:
    absent_formula = _matrix_formula_absent()
    seed = _synthetic_population(labels=("7",))
    expected_attempt = _matrix_failed_attempt(seed.payload_lookup_account.attempts[0])
    excess_attempt = _with_excess_lookup(seed.payload_lookup_account).attempts[-1]
    lookup_account = FinlandMemberPayloadLookupAccount(
        expected_count=1,
        supplied_count=2,
        missing_count=0,
        attempts=(expected_attempt, excess_attempt),
    )
    candidate = dataclasses.replace(
        absent_formula,
        payload_lookup_account=lookup_account,
    )

    assert candidate.formula_account is None
    assert candidate.payload_lookup_account.attempts[-1].terminal is FinlandMemberPayloadLookupTerminal.EXCESS
    assert candidate.payload_lookup_account.attempts[-1].payload_binding_observation is not None
    with pytest.raises(
        ValueError,
        match=r"^payload binding observation does not join its member$",
    ):
        check_finland_amendment_member_effect_population(candidate)


def test_p3_f1_examples_are_verbatim_unique_realized_witnesses() -> None:
    witnessed = Counter(scenario.witness for scenario in _FEASIBLE_STATE_MATRIX if scenario.witness)
    expected = {
        *P3_F1_FEASIBLE_COMBINATIONS,
        *P3_F1_REJECTED_MEMBER_COMBINATIONS,
    }

    assert len(P3_F1_FEASIBLE_COMBINATIONS) == 11
    assert len(P3_F1_REJECTED_MEMBER_COMBINATIONS) == 4
    assert set(witnessed) == expected
    assert set(witnessed.values()) == {1}


def test_non_verified_formula_precedes_carried_source_integrity() -> None:
    candidate = _MatrixCandidate(
        global_state=_MatrixGlobalState.FORMULA_NON_VERIFIED,
        member_disposition=FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,
        with_excess=False,
        relation_violations=(),
    )
    population = _matrix_population_for(candidate)
    realized = _matrix_realized_conditions(population)
    packet_result = _packet_oracle(
        population=population,
        member=population.members[0],
        attempt=population.payload_lookup_account.attempts[0],
        realized=realized,
    )
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    checker_expected = checker_owner._expected_non_positive_disposition(
        population=population,
        member=population.members[0],
        attempt=population.payload_lookup_account.attempts[0],
    )

    assert realized.relation_violations[0] is FinlandCompiledPositiveRelation.FORMULA_ACCOUNT
    assert packet_result.disposition is FinlandAmendmentMemberDisposition.UNAVAILABLE
    assert packet_result.citation == _PACKET_NON_VERIFIED_FORMULA_ROW
    assert _producer_dispositions(product) == (FinlandAmendmentMemberDisposition.UNAVAILABLE,)
    assert checker_expected is FinlandAmendmentMemberDisposition.UNAVAILABLE
    assert (
        type(
            verify_finland_compiled_exact_section_replace(
                checked_population=population,
                product=product,
            )
        )
        is FinlandCompiledExactSectionReplaceVerificationAgreement
    )


@pytest.mark.parametrize(
    "witness",
    _PRECEDENCE_WITNESSES,
    ids=lambda witness: witness.name,
)
def test_seven_terminal_changing_precedence_pairs(
    witness: _PrecedenceWitness,
) -> None:
    population = _matrix_population_for(witness.candidate)
    realized = _matrix_realized_conditions(population)
    packet_result = _packet_oracle(
        population=population,
        member=population.members[0],
        attempt=population.payload_lookup_account.attempts[0],
        realized=realized,
    )
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    checker_expected = checker_owner._expected_non_positive_disposition(
        population=population,
        member=population.members[0],
        attempt=population.payload_lookup_account.attempts[0],
    )

    assert witness.earlier in realized.relation_violations
    assert witness.later in realized.relation_violations
    assert realized.relation_violations.index(witness.earlier) < (realized.relation_violations.index(witness.later))
    assert realized.relation_violations[0] is witness.earlier
    assert packet_result.disposition is witness.expected_disposition
    assert packet_result.citation == witness.expected_packet_citation
    assert _producer_dispositions(product) == (witness.expected_disposition,)
    assert checker_expected is witness.expected_disposition


def test_packet_oracle_uses_literal_precedence_for_unordered_readback() -> None:
    witness = _PRECEDENCE_WITNESSES[0]
    population = _matrix_population_for(witness.candidate)
    realized = _matrix_realized_conditions(population)
    unordered_readback = dataclasses.replace(
        realized,
        relation_violations=tuple(reversed(realized.relation_violations)),
    )

    packet_result = _packet_oracle(
        population=population,
        member=population.members[0],
        attempt=population.payload_lookup_account.attempts[0],
        realized=unordered_readback,
    )

    assert packet_result.disposition is witness.expected_disposition
    assert packet_result.citation == witness.expected_packet_citation


@pytest.mark.parametrize(
    "pair",
    _REALIZED_COFAILING_PAIRS,
    ids=lambda pair: f"{pair[0].value}_before_{pair[1].value}",
)
def test_every_realized_cofailing_pair_is_packet_ordered(
    pair: tuple[FinlandCompiledPositiveRelation, FinlandCompiledPositiveRelation],
) -> None:
    earlier, later = pair
    scenarios = tuple(
        scenario
        for scenario in _FEASIBLE_STATE_MATRIX
        if earlier in scenario.realized_relation_violations and later in scenario.realized_relation_violations
    )

    assert len(_REALIZED_COFAILING_PAIRS) == 77
    assert _RELATION_PRECEDENCE_INDEX[earlier] < _RELATION_PRECEDENCE_INDEX[later]
    assert scenarios
    assert all(
        scenario.realized_relation_violations.index(earlier) < scenario.realized_relation_violations.index(later)
        for scenario in scenarios
    )
    scenario = scenarios[0]
    population = scenario.build_population()
    realized = _matrix_realized_conditions(population)
    packet_result = _packet_oracle(
        population=population,
        member=population.members[0],
        attempt=population.payload_lookup_account.attempts[0],
        realized=realized,
    )
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    checker_expected = checker_owner._expected_non_positive_disposition(
        population=population,
        member=population.members[0],
        attempt=population.payload_lookup_account.attempts[0],
    )

    assert realized.relation_violations == scenario.realized_relation_violations
    assert packet_result.disposition is scenario.expected_dispositions[0]
    assert packet_result.citation == scenario.expected_packet_citations[0]
    assert _producer_dispositions(product) == scenario.expected_dispositions
    assert checker_expected is scenario.expected_dispositions[0]


def test_rejected_member_is_a_direct_feasible_matrix_row() -> None:
    scenario = next(
        candidate
        for candidate in _FEASIBLE_STATE_MATRIX
        if candidate.advertised_conditions
        == (
            "global=normal",
            "member_disposition=rejected",
            "lookup=exact",
            "relation=none",
        )
    )
    population = scenario.build_population()
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    terminal = product.member_terminals[0]
    assert type(terminal) is NonPositiveMember
    assert terminal.disposition is FinlandAmendmentMemberDisposition.REJECTED
    assert (
        type(
            verify_finland_compiled_exact_section_replace(
                checked_population=population,
                product=product,
            )
        )
        is FinlandCompiledExactSectionReplaceVerificationAgreement
    )


@pytest.mark.parametrize(
    "witness",
    _RELATION_WITNESSES,
    ids=lambda witness: witness.relation.value,
)
def test_each_positive_relation_has_negative_and_forged_witnesses(
    witness: _RelationWitness,
) -> None:
    population = witness.build_population()
    honest = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    producer_disposition = _terminal_disposition(honest.member_terminals[0])
    checker_expected = checker_owner._expected_non_positive_disposition(
        population=population,
        member=population.members[0],
        attempt=population.payload_lookup_account.attempts[0],
    )
    checker_disposition = FinlandAmendmentMemberDisposition.ACCEPTED if checker_expected is None else checker_expected
    honest_result = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=honest,
    )

    assert producer_disposition is witness.packet_disposition
    assert checker_disposition is witness.packet_disposition
    assert type(honest_result) is FinlandCompiledExactSectionReplaceVerificationAgreement

    producer_population_results = compiled_owner._accepted_row_positive_relation_results(
        population=population,
        member=population.members[0],
        attempt=population.payload_lookup_account.attempts[0],
    )
    checker_population_results = checker_owner._positive_relation_results(
        population=population,
        member=population.members[0],
        attempt=population.payload_lookup_account.attempts[0],
    )
    assert compiled_owner._accepted_row_has_closed_positive_shape(
        population=population,
        member=population.members[0],
        attempt=population.payload_lookup_account.attempts[0],
    ) is all(result.holds for result in checker_population_results)
    assert [result.holds for result in producer_population_results] == [
        result.holds for result in checker_population_results
    ]

    forged_terminal, forged_product = _forged_positive_for(
        witness,
        population,
        honest,
    )
    relation_terminal = forged_terminal if witness.mutate_terminal is not None else None
    producer_results = compiled_owner._accepted_row_positive_relation_results(
        population=population,
        member=population.members[0],
        attempt=population.payload_lookup_account.attempts[0],
        terminal=relation_terminal,
    )
    checker_results = checker_owner._positive_relation_results(
        population=population,
        member=population.members[0],
        attempt=population.payload_lookup_account.attempts[0],
        terminal=relation_terminal,
    )

    assert [result.relation.value for result in producer_results] == [
        result.relation.value for result in checker_results
    ]
    assert [result.holds for result in producer_results] == [result.holds for result in checker_results]
    assert [result.relation.value for result in checker_results if not result.holds] == [witness.relation.value]

    disagreement = _verify_mutant(population, forged_product)

    assert disagreement.code is witness.disagreement_code


def test_positive_relation_inventory_is_closed_and_reconciled_by_name() -> None:
    assert FINLAND_COMPILED_POSITIVE_RELATION_NAMES == (COMPILED_EXACT_SECTION_POSITIVE_RELATION_NAMES)
    assert FINLAND_COMPILED_POSITIVE_RELATION_NAMES == tuple(
        relation.value for relation in FinlandCompiledPositiveRelation
    )
    assert tuple(relation.value for relation in FinlandCompiledPositiveRelation) == _PACKET_PRECEDENCE
    assert len(_RELATION_WITNESSES) == len(FinlandCompiledPositiveRelation)
    assert set(_RELATION_WITNESS_BY_NAME) == set(FinlandCompiledPositiveRelation)


def test_member_attempt_reference_join_closes_p2_f1() -> None:
    population = _matrix_attempt_reference_mismatch()
    member = population.members[0]
    attempt = population.payload_lookup_account.attempts[0]
    assert member.member_reference is not None
    assert attempt.member_reference is not None
    assert attempt.member_reference != member.member_reference

    honest = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    terminal = honest.member_terminals[0]
    assert type(terminal) is NonPositiveMember
    assert terminal.disposition is FinlandAmendmentMemberDisposition.CONTRADICTION
    assert (
        type(
            verify_finland_compiled_exact_section_replace(
                checked_population=population,
                product=honest,
            )
        )
        is FinlandCompiledExactSectionReplaceVerificationAgreement
    )

    witness = _RELATION_WITNESS_BY_NAME[FinlandCompiledPositiveRelation.MEMBER_ATTEMPT]
    _forged, forged_product = _forged_positive_for(witness, population, honest)
    disagreement = _verify_mutant(population, forged_product)
    assert disagreement.code is (FinlandCompiledExactSectionReplaceDisagreementCode.TERMINAL_SELECTION)
