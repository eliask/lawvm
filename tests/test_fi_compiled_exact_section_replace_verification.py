"""Positive and root-domain controls for the independent W2A checker."""

import copy

import pytest

from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberEffectPopulation,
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
from tests.test_fi_compiled_exact_section_replace import _real_components
from tests.test_fi_second_eligible_shape import _run_second_shape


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


def test_source_nonclaim_and_topology_spelling_are_checked(
    primary_product: tuple[
        FinlandAmendmentMemberEffectPopulation,
        FinlandCompiledExactSectionReplaceAccount,
    ],
) -> None:
    population, product = primary_product
    first = _first_positive(product)
    claims = copy.copy(first.occurrence.source_claims)
    object.__setattr__(claims, "expected_topology", "TopologyChanged")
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
