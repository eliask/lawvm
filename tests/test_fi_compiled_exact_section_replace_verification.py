"""Positive and root-domain controls for the independent W2A checker."""

import copy
import dataclasses
from dataclasses import dataclass
from typing import Callable

import pytest

import lawvm.finland.amendment_member_effect as member_effect_owner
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
    CompiledExactSectionReplace,
    FinlandCompiledExactSectionReplaceAccount,
    adapt_finland_amendment_member_effect_population,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FINLAND_COMPILED_EXACT_SECTION_REPLACE_CHECKER_BOUNDARY,
    FinlandCompiledExactSectionReplaceDisagreementCode,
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
    conditions: tuple[str, ...]
    expected_dispositions: tuple[FinlandAmendmentMemberDisposition, ...]
    expected_residual_total: int
    build_population: Callable[[], FinlandAmendmentMemberEffectPopulation]


@dataclass(frozen=True, slots=True)
class _InfeasibleStateCombination:
    """One combination excluded by an upstream carrier invariant."""

    conditions: tuple[str, ...]
    justification: str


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
            labels=("7", "8"),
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
        payload_lookup_account=(
            _with_excess_lookup(seed.payload_lookup_account) if with_excess else None
        ),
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
        payload_lookup_account=(
            _with_excess_lookup(seed.payload_lookup_account) if with_excess else None
        ),
    )
    return _checked_matrix_population(population)


def _matrix_non_verified_formula(
    *,
    with_excess: bool = False,
) -> FinlandAmendmentMemberEffectPopulation:
    seed = _synthetic_population(labels=("7", "8"))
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
        "muutetaan asetuksen (11/2098) 7 ja 8 § seuraavasti:",
        statute_id=seed.request.affecting_work_id,
        source_expression_request=seed.request.source_expression_request,
    )
    source_population = parsed.source_expression_population
    assert source_population is not None
    lookup_account = _with_excess_lookup(seed.payload_lookup_account)
    lookup_account = dataclasses.replace(
        lookup_account,
        attempts=(
            *(
                _matrix_failed_attempt(attempt)
                for attempt in lookup_account.attempts[: lookup_account.expected_count]
            ),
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
        chapter_scope=(
            None if attempt_reference is None else attempt_reference.chapter_scope.value
        ),
        part_scope=(
            None if attempt_reference is None else attempt_reference.part_scope.value
        ),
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
    seed = _synthetic_population(labels=("7", "8"))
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


_FEASIBLE_STATE_MATRIX = (
    _FeasibleStateScenario(
        name="otherwise_positive",
        conditions=("otherwise positive",),
        expected_dispositions=(FinlandAmendmentMemberDisposition.ACCEPTED,),
        expected_residual_total=0,
        build_population=lambda: _checked_matrix_population(_synthetic_population(labels=("7",))),
    ),
    _FeasibleStateScenario(
        name="formula_absent",
        conditions=("formula absent", "invalid-input population"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,),
        expected_residual_total=1,
        build_population=_matrix_formula_absent,
    ),
    _FeasibleStateScenario(
        name="invalid_input_with_positive_seed",
        conditions=("invalid-input population", "otherwise positive"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,) * 2,
        expected_residual_total=1,
        build_population=_matrix_invalid_input,
    ),
    _FeasibleStateScenario(
        name="invalid_input_with_excess",
        conditions=("invalid-input population", "excess lookup"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,) * 2,
        expected_residual_total=2,
        build_population=lambda: _matrix_invalid_input(with_excess=True),
    ),
    _FeasibleStateScenario(
        name="formula_non_verified",
        conditions=("formula non-verified",),
        expected_dispositions=(FinlandAmendmentMemberDisposition.UNAVAILABLE,) * 2,
        expected_residual_total=0,
        build_population=_matrix_non_verified_formula,
    ),
    _FeasibleStateScenario(
        name="formula_non_verified_with_excess",
        conditions=("formula non-verified", "excess lookup"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.UNAVAILABLE,) * 2,
        expected_residual_total=1,
        build_population=lambda: _matrix_non_verified_formula(with_excess=True),
    ),
    _FeasibleStateScenario(
        name="source_expression_root_absent",
        conditions=("source-expression root absent",),
        expected_dispositions=(FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,),
        expected_residual_total=0,
        build_population=_matrix_source_expression_root_absent,
    ),
    _FeasibleStateScenario(
        name="source_expression_root_absent_with_excess",
        conditions=("source-expression root absent", "excess lookup"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,),
        expected_residual_total=1,
        build_population=lambda: _matrix_source_expression_root_absent(with_excess=True),
    ),
    _FeasibleStateScenario(
        name="coordinate_root_absent",
        conditions=("coordinate root absent",),
        expected_dispositions=(FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,),
        expected_residual_total=0,
        build_population=_matrix_coordinate_root_absent,
    ),
    _FeasibleStateScenario(
        name="coordinate_root_absent_with_excess",
        conditions=("coordinate root absent", "excess lookup"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,),
        expected_residual_total=1,
        build_population=lambda: _matrix_coordinate_root_absent(with_excess=True),
    ),
    _FeasibleStateScenario(
        name="member_unaccounted",
        conditions=("member unaccounted",),
        expected_dispositions=(FinlandAmendmentMemberDisposition.UNACCOUNTED,),
        expected_residual_total=0,
        build_population=lambda: _matrix_local_member(
            disposition=FinlandAmendmentMemberDisposition.UNACCOUNTED,
        ),
    ),
    _FeasibleStateScenario(
        name="member_unaccounted_with_excess",
        conditions=("member unaccounted", "excess lookup"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.UNACCOUNTED,),
        expected_residual_total=1,
        build_population=lambda: _matrix_local_member(
            disposition=FinlandAmendmentMemberDisposition.UNACCOUNTED,
            with_excess=True,
        ),
    ),
    _FeasibleStateScenario(
        name="member_contradiction",
        conditions=("member contradiction",),
        expected_dispositions=(FinlandAmendmentMemberDisposition.CONTRADICTION,),
        expected_residual_total=0,
        build_population=lambda: _matrix_local_member(
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
        ),
    ),
    _FeasibleStateScenario(
        name="member_contradiction_with_excess",
        conditions=("member contradiction", "excess lookup"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.CONTRADICTION,),
        expected_residual_total=1,
        build_population=lambda: _matrix_local_member(
            disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
            with_excess=True,
        ),
    ),
    _FeasibleStateScenario(
        name="member_reference_absent",
        conditions=("member reference absent",),
        expected_dispositions=(FinlandAmendmentMemberDisposition.UNACCOUNTED,),
        expected_residual_total=0,
        build_population=lambda: _matrix_local_member(
            disposition=FinlandAmendmentMemberDisposition.REJECTED,
            member_reference_present=False,
            attempt_reference_present=False,
            attempt_terminal=FinlandMemberPayloadLookupTerminal.MISSING,
        ),
    ),
    _FeasibleStateScenario(
        name="member_reference_absent_with_excess",
        conditions=("member reference absent", "excess lookup"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.UNACCOUNTED,),
        expected_residual_total=1,
        build_population=lambda: _matrix_local_member(
            disposition=FinlandAmendmentMemberDisposition.REJECTED,
            member_reference_present=False,
            with_excess=True,
        ),
    ),
    _FeasibleStateScenario(
        name="coordinate_member_absent",
        conditions=("coordinate member absent",),
        expected_dispositions=(FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,),
        expected_residual_total=0,
        build_population=lambda: _matrix_local_member(
            disposition=FinlandAmendmentMemberDisposition.REJECTED,
            coordinate_member_present=False,
        ),
    ),
    _FeasibleStateScenario(
        name="coordinate_member_absent_with_excess",
        conditions=("coordinate member absent", "excess lookup"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.SOURCE_ACCOUNT_INTEGRITY,),
        expected_residual_total=1,
        build_population=lambda: _matrix_local_member(
            disposition=FinlandAmendmentMemberDisposition.REJECTED,
            coordinate_member_present=False,
            with_excess=True,
        ),
    ),
    _FeasibleStateScenario(
        name="excess_lookup",
        conditions=("excess lookup", "otherwise positive"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.CONTRADICTION,) * 2,
        expected_residual_total=1,
        build_population=_matrix_positive_with_excess,
    ),
    _FeasibleStateScenario(
        name="ordinary_non_positive_with_excess",
        conditions=("ordinary non-positive", "excess lookup"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.CONTRADICTION,),
        expected_residual_total=1,
        build_population=lambda: _matrix_local_member(
            disposition=FinlandAmendmentMemberDisposition.REJECTED,
            with_excess=True,
        ),
    ),
    _FeasibleStateScenario(
        name="descendant_source_shape",
        conditions=("unsupported descendant/facet", "otherwise positive"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.UNSUPPORTED,) * 2,
        expected_residual_total=0,
        build_population=lambda: _matrix_source_shape(shape="descendant"),
    ),
    _FeasibleStateScenario(
        name="facet_source_shape",
        conditions=("unsupported descendant/facet", "otherwise positive"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.UNSUPPORTED,) * 2,
        expected_residual_total=0,
        build_population=lambda: _matrix_source_shape(shape="facet"),
    ),
    _FeasibleStateScenario(
        name="specified_scope",
        conditions=("specified scope", "otherwise positive"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.AMBIGUOUS,) * 2,
        expected_residual_total=0,
        build_population=lambda: _matrix_source_shape(shape="specified_scope"),
    ),
    _FeasibleStateScenario(
        name="descendant_precedes_specified_scope",
        conditions=("unsupported descendant", "specified scope"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.UNSUPPORTED,) * 2,
        expected_residual_total=0,
        build_population=lambda: _matrix_source_shape(
            shape="descendant_specified_scope"
        ),
    ),
    _FeasibleStateScenario(
        name="lookup_binding_failure",
        conditions=("lookup failure",),
        expected_dispositions=(FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,),
        expected_residual_total=0,
        build_population=lambda: _matrix_local_member(
            disposition=FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
            attempt_terminal=FinlandMemberPayloadLookupTerminal.BINDING_FAILURE,
        ),
    ),
    _FeasibleStateScenario(
        name="lookup_payload_failure",
        conditions=("lookup failure",),
        expected_dispositions=(FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,),
        expected_residual_total=0,
        build_population=lambda: _matrix_local_member(
            disposition=FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
            attempt_terminal=FinlandMemberPayloadLookupTerminal.PAYLOAD_LOOKUP_FAILURE,
        ),
    ),
    _FeasibleStateScenario(
        name="lookup_missing",
        conditions=("lookup failure",),
        expected_dispositions=(FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,),
        expected_residual_total=0,
        build_population=lambda: _matrix_local_member(
            disposition=FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_BINDING_UNAVAILABLE,
            attempt_terminal=FinlandMemberPayloadLookupTerminal.MISSING,
            attempt_reference_present=False,
        ),
    ),
    _FeasibleStateScenario(
        name="unavailable_payload",
        conditions=("unavailable payload",),
        expected_dispositions=(FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_UNAVAILABLE,),
        expected_residual_total=0,
        build_population=lambda: _matrix_local_member(
            disposition=FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_UNAVAILABLE,
            failure_exception_type="PayloadValueUnavailable",
        ),
    ),
    _FeasibleStateScenario(
        name="payload_not_computed",
        conditions=("unavailable payload",),
        expected_dispositions=(FinlandAmendmentMemberDisposition.MEMBER_PAYLOAD_VALUE_NOT_COMPUTED,) * 2,
        expected_residual_total=0,
        build_population=_matrix_uncomputed_payload,
    ),
    _FeasibleStateScenario(
        name="descendant_with_excess",
        conditions=("unsupported descendant/facet", "excess lookup"),
        expected_dispositions=(FinlandAmendmentMemberDisposition.CONTRADICTION,) * 2,
        expected_residual_total=1,
        build_population=lambda: _matrix_source_shape(shape="descendant", with_excess=True),
    ),
)


_INFEASIBLE_STATE_COMBINATIONS = (
    _InfeasibleStateCombination(
        conditions=("formula absent", "formula non-verified"),
        justification="the formula account is either absent with an invalid projection or present and non-verified",
    ),
    _InfeasibleStateCombination(
        conditions=("formula absent", "otherwise positive"),
        justification="an absent formula account requires source-account-integrity terminals",
    ),
    _InfeasibleStateCombination(
        conditions=("source-expression root absent", "otherwise positive"),
        justification="a verified formula with no source-expression root enters aggregate integrity",
    ),
    _InfeasibleStateCombination(
        conditions=("coordinate root absent", "otherwise positive"),
        justification="a verified formula with no coordinate root enters aggregate integrity",
    ),
    _InfeasibleStateCombination(
        conditions=("excess lookup", "missing lookup"),
        justification="the lookup-account carrier permits excess rows only with zero missing count",
    ),
    _InfeasibleStateCombination(
        conditions=("otherwise positive", "lookup failure"),
        justification="an accepted member requires an observed attempt with binding, payload, and Replace closure",
    ),
    _InfeasibleStateCombination(
        conditions=("otherwise positive", "unavailable payload"),
        justification="payload-unavailable observations are represented by a non-positive member terminal",
    ),
    _InfeasibleStateCombination(
        conditions=("member unaccounted", "member contradiction"),
        justification="one member effect has exactly one disposition",
    ),
    _InfeasibleStateCombination(
        conditions=("coordinate root absent", "coordinate member present"),
        justification="the population carrier requires every member coordinate root to join the population root",
    ),
    _InfeasibleStateCombination(
        conditions=("accepted member", "member reference absent"),
        justification="the accepted-member carrier requires a typed source-expression member",
    ),
    _InfeasibleStateCombination(
        conditions=("accepted member", "coordinate member absent"),
        justification="the accepted-member carrier requires a typed source coordinate",
    ),
)


def _producer_dispositions(
    account: FinlandCompiledExactSectionReplaceAccount,
) -> tuple[FinlandAmendmentMemberDisposition, ...]:
    dispositions: list[FinlandAmendmentMemberDisposition] = []
    for terminal in account.member_terminals:
        if type(terminal) is CompiledExactSectionReplace:
            dispositions.append(FinlandAmendmentMemberDisposition.ACCEPTED)
        else:
            assert terminal.disposition is not None
            dispositions.append(terminal.disposition)
    return tuple(dispositions)


@pytest.mark.parametrize(
    "scenario",
    _FEASIBLE_STATE_MATRIX,
    ids=lambda scenario: scenario.name,
)
def test_feasible_state_matrix_reconciles_packet_producer_and_checker(
    scenario: _FeasibleStateScenario,
) -> None:
    population = scenario.build_population()
    check_finland_amendment_member_effect_population(population)
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    producer_dispositions = _producer_dispositions(product)
    result = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=product,
    )

    assert producer_dispositions == scenario.expected_dispositions
    assert type(result) is FinlandCompiledExactSectionReplaceVerificationAgreement
    expected_positive_total = scenario.expected_dispositions.count(
        FinlandAmendmentMemberDisposition.ACCEPTED
    )
    assert result.positive_terminal_total == expected_positive_total
    assert result.non_positive_terminal_total == (
        len(scenario.expected_dispositions) - expected_positive_total
    )
    assert result.upstream_residual_terminal_total == scenario.expected_residual_total
    assert product.coverage.upstream_residual_terminal_total == scenario.expected_residual_total


def test_feasible_state_matrix_records_its_infeasible_combinations() -> None:
    assert _INFEASIBLE_STATE_COMBINATIONS
    assert all(
        combination.conditions and combination.justification
        for combination in _INFEASIBLE_STATE_COMBINATIONS
    )
