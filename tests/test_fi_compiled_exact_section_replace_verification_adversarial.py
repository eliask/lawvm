"""Hostile production-entry checks for the Finland W2A verifier.

These tests deliberately bypass immutable-carrier constructors only after a
valid adapter product exists.  Every hostile value is then sent through the
public verifier entry.  The mutations model account corruption, relationship
severing, and source-observation failures; no test calls a verifier helper.
"""

import copy
import dataclasses
import os
from pathlib import Path
import subprocess
import sys

import pytest

from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffectPopulation,
    FinlandMemberInvalidInputCode,
    FinlandMemberInvalidInputCommitment,
    FinlandMemberInvalidInputKind,
    FinlandMemberPayloadLookupAccount,
    FinlandMemberPayloadLookupFailure,
    FinlandMemberPayloadLookupPhase,
    FinlandMemberPayloadLookupTerminal,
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
    FinlandCompiledExactSectionReplaceDisagreementCode,
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    FinlandCompiledExactSectionReplaceVerificationDisagreement,
    verify_finland_compiled_exact_section_replace,
)
from tests.test_fi_compiled_exact_section_replace import _all_unavailable_population
from tests.test_fi_compiled_exact_section_replace_determinism import (
    _synthetic_population,
)


_REPOSITORY = Path(__file__).resolve().parents[1]


def _root(fill: str) -> str:
    return "sha256:" + fill * 64


def _primary() -> tuple[
    FinlandAmendmentMemberEffectPopulation,
    FinlandCompiledExactSectionReplaceAccount,
]:
    population = _synthetic_population(labels=("7", "8"))
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    return population, product


def _assert_disagreement(
    population: FinlandAmendmentMemberEffectPopulation,
    product: FinlandCompiledExactSectionReplaceAccount,
) -> FinlandCompiledExactSectionReplaceVerificationDisagreement:
    result = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=product,
    )
    assert type(result) is FinlandCompiledExactSectionReplaceVerificationDisagreement
    assert result.code
    assert result.path
    assert result.detail
    assert result.checker_id
    return result


def _mutated_account(
    product: FinlandCompiledExactSectionReplaceAccount,
    *,
    member_terminals: tuple[object, ...] | None = None,
    coverage: object | None = None,
    successful_population_root: str | None = None,
    source_population: object | None = None,
) -> FinlandCompiledExactSectionReplaceAccount:
    mutant = copy.copy(product)
    if member_terminals is not None:
        object.__setattr__(mutant, "member_terminals", member_terminals)
    if coverage is not None:
        object.__setattr__(mutant, "coverage", coverage)
    if successful_population_root is not None:
        object.__setattr__(mutant, "successful_population_root", successful_population_root)
    if source_population is not None:
        object.__setattr__(mutant, "source_population", source_population)
    return mutant


def _mutated_terminal(
    terminal: CompiledExactSectionReplace,
    *,
    occurrence: object | None = None,
    source_relation: object | None = None,
) -> CompiledExactSectionReplace:
    mutant = copy.copy(terminal)
    if occurrence is not None:
        object.__setattr__(mutant, "occurrence", occurrence)
    if source_relation is not None:
        object.__setattr__(mutant, "source_relation", source_relation)
    return mutant


def _observer_failure_population(
    population: FinlandAmendmentMemberEffectPopulation,
) -> FinlandAmendmentMemberEffectPopulation:
    """Build a valid account whose second member ended in observation failure."""

    failed_member = dataclasses.replace(
        population.members[1],
        disposition=FinlandAmendmentMemberDisposition.CONTRADICTION,
        payload_binding_observation=None,
        payload=None,
        payload_value_root=None,
        replace_intent=None,
        idempotence_proposition=None,
    )
    failed_attempt = dataclasses.replace(
        population.payload_lookup_account.attempts[1],
        payload_binding_observation=None,
        detached_payload=None,
        payload_value_root=None,
        failure=FinlandMemberPayloadLookupFailure(
            phase=FinlandMemberPayloadLookupPhase.PAYLOAD_LOOKUP,
            exception_type="SyntheticObserverFailure",
            detail="synthetic observer failure remains a typed residual",
        ),
        terminal=FinlandMemberPayloadLookupTerminal.OBSERVATION_FAILURE,
    )
    lookup_account = FinlandMemberPayloadLookupAccount(
        expected_count=2,
        supplied_count=2,
        missing_count=0,
        attempts=(population.payload_lookup_account.attempts[0], failed_attempt),
    )
    return FinlandAmendmentMemberEffectPopulation(
        request=population.request,
        formula_account=population.formula_account,
        source_expression_observation_root=population.source_expression_observation_root,
        coordinate_observation_root=population.coordinate_observation_root,
        members=(population.members[0], failed_member),
        coverage_total=2,
        coverage_owned=1,
        coverage_residual=1,
        payload_lookup_account=lookup_account,
    )


def test_valid_primary_enters_public_checker_and_agrees() -> None:
    population, product = _primary()

    result = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=product,
    )

    assert type(result) is FinlandCompiledExactSectionReplaceVerificationAgreement
    assert result.checker_id


def test_valid_replication_enters_public_checker_and_agrees() -> None:
    population = _synthetic_population(
        labels=("1",),
        affecting_work_id="2026/100",
        affected_work_id="2024/716",
    )
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )

    result = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=product,
    )

    assert type(result) is FinlandCompiledExactSectionReplaceVerificationAgreement


def test_valid_mixed_terminal_enters_public_checker_and_agrees() -> None:
    population, _unused_product = _primary()
    mixed_population = _observer_failure_population(population)
    product = adapt_finland_amendment_member_effect_population(
        checked_population=mixed_population,
    )

    result = verify_finland_compiled_exact_section_replace(
        checked_population=mixed_population,
        product=product,
    )

    assert type(result) is FinlandCompiledExactSectionReplaceVerificationAgreement


def test_valid_all_non_positive_product_enters_public_checker_and_agrees() -> None:
    population = _all_unavailable_population()
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )

    result = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=product,
    )

    assert type(result) is FinlandCompiledExactSectionReplaceVerificationAgreement


def test_f2_same_payload_object_enters_all_production_entries() -> None:
    population = _synthetic_population(labels=("7",))
    member = population.members[0]
    attempt = population.payload_lookup_account.attempts[0]
    assert member.payload is not None
    assert attempt.detached_payload is member.payload

    check_finland_amendment_member_effect_population(population)
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    terminal = product.member_terminals[0]
    assert type(terminal) is CompiledExactSectionReplace
    assert terminal.occurrence.construction.payload is member.payload

    result = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=product,
    )

    assert type(result) is FinlandCompiledExactSectionReplaceVerificationAgreement


def test_f2_detached_equal_payload_enters_all_production_entries() -> None:
    population = _synthetic_population(labels=("7",))
    member = population.members[0]
    attempt = population.payload_lookup_account.attempts[0]
    assert member.payload is not None
    assert attempt.detached_payload is not None
    detached_payload = copy.deepcopy(attempt.detached_payload)
    assert detached_payload is not attempt.detached_payload
    assert detached_payload is not member.payload
    assert detached_payload.to_jsonable_dict() == member.payload.to_jsonable_dict()
    assert attempt.payload_value_root == member.payload_value_root
    assert member.replace_action_root is not None

    object.__setattr__(attempt, "detached_payload", detached_payload)

    check_finland_amendment_member_effect_population(population)
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    terminal = product.member_terminals[0]
    assert type(terminal) is CompiledExactSectionReplace
    assert terminal.source_relation.lookup_attempt.detached_payload is detached_payload
    assert terminal.occurrence.construction.payload_value_root == member.payload_value_root
    assert (
        terminal.occurrence.construction.replace_action_root
        == member.replace_action_root
    )

    result = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=product,
    )

    assert type(result) is FinlandCompiledExactSectionReplaceVerificationAgreement


def test_f2_different_payload_with_forged_old_root_is_upstream_refusal() -> None:
    population = _synthetic_population(labels=("7",))
    check_finland_amendment_member_effect_population(population)
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    member = population.members[0]
    attempt = population.payload_lookup_account.attempts[0]
    assert member.payload is not None
    assert attempt.detached_payload is not None
    forged_payload = copy.deepcopy(attempt.detached_payload)
    object.__setattr__(forged_payload, "text", forged_payload.text + " forged")
    assert forged_payload.to_jsonable_dict() != member.payload.to_jsonable_dict()
    assert attempt.payload_value_root == member.payload_value_root
    object.__setattr__(attempt, "detached_payload", forged_payload)

    expected_error = "observed payload value root is not reproducible"
    with pytest.raises(ValueError, match=expected_error):
        check_finland_amendment_member_effect_population(population)
    with pytest.raises(ValueError, match=expected_error):
        adapt_finland_amendment_member_effect_population(
            checked_population=population,
        )
    with pytest.raises(ValueError, match=expected_error):
        verify_finland_compiled_exact_section_replace(
            checked_population=population,
            product=product,
        )


def test_f2_shared_payload_mutation_with_stale_roots_is_upstream_refusal() -> None:
    population = _synthetic_population(labels=("7",))
    check_finland_amendment_member_effect_population(population)
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    member = population.members[0]
    attempt = population.payload_lookup_account.attempts[0]
    assert member.payload is not None
    assert attempt.detached_payload is member.payload
    assert member.replace_intent is not None
    assert member.replace_intent.payload is member.payload
    original_payload_root = member.payload_value_root
    object.__setattr__(member.payload, "text", member.payload.text + " stale")
    assert member.payload_value_root == original_payload_root

    expected_error = "observed payload value root is not reproducible"
    with pytest.raises(ValueError, match=expected_error):
        check_finland_amendment_member_effect_population(population)
    with pytest.raises(ValueError, match=expected_error):
        adapt_finland_amendment_member_effect_population(
            checked_population=population,
        )
    with pytest.raises(ValueError, match=expected_error):
        verify_finland_compiled_exact_section_replace(
            checked_population=population,
            product=product,
        )


def test_f1_forged_integrity_commitment_is_a_public_checker_disagreement() -> None:
    checked_commitment = FinlandMemberInvalidInputCommitment(
        input_kind=FinlandMemberInvalidInputKind.SOURCE_EXPRESSION_POPULATION,
        failure_code=FinlandMemberInvalidInputCode.SOURCE_EXPRESSION_POPULATION_INVALID,
        supplied_root=_root("1"),
        recomputed_root=_root("2"),
    )
    population = _synthetic_population(
        labels=("7",),
        invalid_input_commitments=(checked_commitment,),
    )
    product = adapt_finland_amendment_member_effect_population(
        checked_population=population,
    )
    forged_commitment = FinlandMemberInvalidInputCommitment(
        input_kind=FinlandMemberInvalidInputKind.SOURCE_EXPRESSION_POPULATION,
        failure_code=FinlandMemberInvalidInputCode.SOURCE_EXPRESSION_POPULATION_INVALID,
        supplied_root=_root("3"),
        recomputed_root=_root("4"),
    )
    object.__setattr__(
        forged_commitment,
        "commitment_root",
        checked_commitment.commitment_root,
    )
    terminal = copy.copy(product.member_terminals[0])
    relation = copy.copy(terminal.source_relation)
    object.__setattr__(
        relation,
        "invalid_input_commitments",
        (forged_commitment,),
    )
    object.__setattr__(terminal, "source_relation", relation)
    mutant = _mutated_account(product, member_terminals=(terminal,))

    disagreement = _assert_disagreement(population, mutant)

    assert disagreement.code is FinlandCompiledExactSectionReplaceDisagreementCode.SOURCE_JOIN


def test_f3_malformed_payload_projection_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    first = product.member_terminals[0]
    assert type(first) is CompiledExactSectionReplace
    construction = copy.copy(first.occurrence.construction)
    malformed_payload = copy.deepcopy(construction.payload)
    object.__setattr__(malformed_payload, "children", object())
    replace_value = copy.copy(construction.replace_value)
    object.__setattr__(replace_value, "payload", malformed_payload)
    object.__setattr__(construction, "payload", malformed_payload)
    object.__setattr__(construction, "replace_value", replace_value)
    occurrence = copy.copy(first.occurrence)
    object.__setattr__(occurrence, "construction", construction)
    mutant = _mutated_account(
        product,
        member_terminals=(
            _mutated_terminal(first, occurrence=occurrence),
            product.member_terminals[1],
        ),
    )

    disagreement = _assert_disagreement(population, mutant)

    assert disagreement.code in {
        FinlandCompiledExactSectionReplaceDisagreementCode.MALFORMED_PRIMITIVE,
        FinlandCompiledExactSectionReplaceDisagreementCode.PAYLOAD_JOIN,
    }


def test_missing_member_terminal_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    mutant = _mutated_account(product, member_terminals=product.member_terminals[:-1])

    _assert_disagreement(population, mutant)


def test_extra_member_terminal_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    mutant = _mutated_account(
        product,
        member_terminals=product.member_terminals + (product.member_terminals[0],),
    )

    _assert_disagreement(population, mutant)


def test_duplicate_member_terminal_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    mutant = _mutated_account(
        product,
        member_terminals=(product.member_terminals[0], product.member_terminals[0]),
    )

    _assert_disagreement(population, mutant)


def test_reordered_source_relation_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    first = product.member_terminals[0]
    second = product.member_terminals[1]
    assert type(first) is CompiledExactSectionReplace
    assert type(second) is CompiledExactSectionReplace
    relation = copy.copy(first.source_relation)
    object.__setattr__(relation, "source_order", 1)
    mutant_first = _mutated_terminal(first, source_relation=relation)
    mutant = _mutated_account(
        product,
        member_terminals=(mutant_first, second),
    )

    _assert_disagreement(population, mutant)


def test_pure_member_terminal_reordering_is_still_an_agreement() -> None:
    population, product = _primary()
    mutant = _mutated_account(
        product,
        member_terminals=tuple(reversed(product.member_terminals)),
    )

    result = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=mutant,
    )

    assert type(result) is FinlandCompiledExactSectionReplaceVerificationAgreement


def test_cross_member_payload_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    first = product.member_terminals[0]
    second = product.member_terminals[1]
    assert type(first) is CompiledExactSectionReplace
    assert type(second) is CompiledExactSectionReplace
    construction = copy.copy(first.occurrence.construction)
    object.__setattr__(construction, "payload", second.occurrence.construction.payload)
    occurrence = copy.copy(first.occurrence)
    object.__setattr__(occurrence, "construction", construction)
    mutant_first = _mutated_terminal(first, occurrence=occurrence)
    mutant = _mutated_account(
        product,
        member_terminals=(mutant_first, second),
    )

    _assert_disagreement(population, mutant)


def test_cross_formula_member_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    alternate_population = _synthetic_population(
        labels=("9", "8"),
        affecting_work_id="2099/18",
        affected_work_id="2098/11",
    )
    first = product.member_terminals[0]
    assert type(first) is CompiledExactSectionReplace
    source = copy.copy(first.occurrence.source)
    assert alternate_population.formula_account is not None
    object.__setattr__(source, "formula_account", alternate_population.formula_account)
    occurrence = copy.copy(first.occurrence)
    object.__setattr__(occurrence, "source", source)
    mutant_first = _mutated_terminal(first, occurrence=occurrence)
    mutant = _mutated_account(
        product,
        member_terminals=(mutant_first, product.member_terminals[1]),
    )

    _assert_disagreement(population, mutant)


def test_wrong_affected_work_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    first = product.member_terminals[0]
    assert type(first) is CompiledExactSectionReplace
    construction = copy.copy(first.occurrence.construction)
    object.__setattr__(construction, "affected_work_id", "2098/12")
    occurrence = copy.copy(first.occurrence)
    object.__setattr__(occurrence, "construction", construction)
    mutant = _mutated_account(
        product,
        member_terminals=(
            _mutated_terminal(first, occurrence=occurrence),
            product.member_terminals[1],
        ),
    )

    _assert_disagreement(population, mutant)


def test_changed_source_revision_with_equal_rendered_text_is_a_disagreement() -> None:
    population, product = _primary()
    first = product.member_terminals[0]
    assert type(first) is CompiledExactSectionReplace
    original_text = first.occurrence.construction.payload.text
    source = copy.copy(first.occurrence.source)
    formula_account = copy.copy(source.formula_account)
    assert formula_account.occurrence is not None
    formula_occurrence = copy.copy(formula_account.occurrence)
    object.__setattr__(formula_occurrence, "source_revision_id", _root("9"))
    object.__setattr__(formula_account, "occurrence", formula_occurrence)
    object.__setattr__(source, "formula_account", formula_account)
    occurrence = copy.copy(first.occurrence)
    object.__setattr__(occurrence, "source", source)
    assert occurrence.construction.payload.text == original_text
    mutant = _mutated_account(
        product,
        member_terminals=(
            _mutated_terminal(first, occurrence=occurrence),
            product.member_terminals[1],
        ),
    )

    _assert_disagreement(population, mutant)


def test_forged_action_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    first = product.member_terminals[0]
    second = product.member_terminals[1]
    assert type(first) is CompiledExactSectionReplace
    assert type(second) is CompiledExactSectionReplace
    construction = copy.copy(first.occurrence.construction)
    object.__setattr__(
        construction,
        "replace_value",
        second.occurrence.construction.replace_value,
    )
    occurrence = copy.copy(first.occurrence)
    object.__setattr__(occurrence, "construction", construction)
    mutant = _mutated_account(
        product,
        member_terminals=(_mutated_terminal(first, occurrence=occurrence), second),
    )

    _assert_disagreement(population, mutant)


def test_coherently_rehashed_wrong_account_is_a_public_checker_disagreement() -> None:
    population, _product = _primary()
    wrong_population = _synthetic_population(
        labels=("7", "8"),
        source_byte_offset=700,
        quote_fill="e",
    )
    wrong_product = adapt_finland_amendment_member_effect_population(
        checked_population=wrong_population,
    )

    _assert_disagreement(population, wrong_product)


def test_stale_successful_population_root_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    mutant = _mutated_account(
        product,
        successful_population_root=_root("0"),
    )

    _assert_disagreement(population, mutant)


def test_intrinsic_occurrence_collision_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    first = product.member_terminals[0]
    second = product.member_terminals[1]
    assert type(first) is CompiledExactSectionReplace
    assert type(second) is CompiledExactSectionReplace
    second_occurrence = copy.copy(second.occurrence)
    object.__setattr__(second_occurrence, "occurrence_id", first.occurrence.occurrence_id)
    mutant = _mutated_account(
        product,
        member_terminals=(
            first,
            _mutated_terminal(second, occurrence=second_occurrence),
        ),
    )

    _assert_disagreement(population, mutant)


def test_unknown_terminal_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    mutant = _mutated_account(
        product,
        member_terminals=(object(), product.member_terminals[1]),
    )

    _assert_disagreement(population, mutant)


def test_malformed_coverage_primitive_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    mutant = _mutated_account(product, coverage=object())

    _assert_disagreement(population, mutant)


def test_observer_failure_product_is_a_public_checker_disagreement() -> None:
    population, _product = _primary()
    failed_population = _observer_failure_population(population)
    failed_product = adapt_finland_amendment_member_effect_population(
        checked_population=failed_population,
    )

    _assert_disagreement(population, failed_product)


def test_python_object_alias_across_member_rows_is_a_public_checker_disagreement() -> None:
    population, product = _primary()
    first = product.member_terminals[0]
    second = product.member_terminals[1]
    assert type(first) is CompiledExactSectionReplace
    assert type(second) is CompiledExactSectionReplace
    aliased_relation = copy.copy(second.source_relation)
    object.__setattr__(aliased_relation, "member_effect", first.source_relation.member_effect)
    object.__setattr__(aliased_relation, "lookup_attempt", first.source_relation.lookup_attempt)
    aliased_second = _mutated_terminal(second, source_relation=aliased_relation)
    mutant = _mutated_account(
        product,
        member_terminals=(first, aliased_second),
    )

    _assert_disagreement(population, mutant)


def test_dictionary_order_is_not_a_public_checker_disagreement() -> None:
    first_population = _synthetic_population(
        labels=("7",),
        payload_attrs={"a": "1", "b": "2"},
    )
    second_population = _synthetic_population(
        labels=("7",),
        payload_attrs={"b": "2", "a": "1"},
    )
    first_product = adapt_finland_amendment_member_effect_population(
        checked_population=first_population,
    )
    second_product = adapt_finland_amendment_member_effect_population(
        checked_population=second_population,
    )

    first_result = verify_finland_compiled_exact_section_replace(
        checked_population=first_population,
        product=first_product,
    )
    second_result = verify_finland_compiled_exact_section_replace(
        checked_population=second_population,
        product=second_product,
    )

    assert type(first_result) is FinlandCompiledExactSectionReplaceVerificationAgreement
    assert type(second_result) is FinlandCompiledExactSectionReplaceVerificationAgreement
    assert first_product.account_root == second_product.account_root
    assert first_result == second_result


def test_multiple_hash_seeds_reconstruct_the_same_public_agreement() -> None:
    script = """
from lawvm.finland.compiled_exact_section_replace import adapt_finland_amendment_member_effect_population
from lawvm.finland.compiled_exact_section_replace_verification import verify_finland_compiled_exact_section_replace
from tests.test_fi_compiled_exact_section_replace_determinism import _synthetic_population

population = _synthetic_population(labels=("7", "8"), payload_attrs={"b": "2", "a": "1"})
product = adapt_finland_amendment_member_effect_population(checked_population=population)
result = verify_finland_compiled_exact_section_replace(checked_population=population, product=product)
print(type(result).__name__)
print(product.account_root)
print(product.successful_population_root)
"""
    outputs: list[str] = []
    for seed in ("1", "17", "random"):
        environment = dict(os.environ)
        environment["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=_REPOSITORY,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )
        outputs.append(completed.stdout)

    assert outputs[0] == outputs[1] == outputs[2]


def test_unexpected_checker_errors_remain_loud(monkeypatch: pytest.MonkeyPatch) -> None:
    population, product = _primary()

    def raise_observer_failure(_product: FinlandCompiledExactSectionReplaceAccount) -> tuple[object, ...]:
        raise RuntimeError("synthetic verifier observer failure")

    monkeypatch.setattr(
        FinlandCompiledExactSectionReplaceAccount,
        "member_terminals",
        property(raise_observer_failure),
    )

    with pytest.raises(RuntimeError, match="synthetic verifier observer failure"):
        verify_finland_compiled_exact_section_replace(
            checked_population=population,
            product=product,
        )
