"""Independent-checker and relation-freedom tests for FI eligibility."""

from collections.abc import Callable, Generator
import contextlib
import copy
import dataclasses
import importlib
from typing import Any, cast

import pytest

from lawvm.finland import parser_denominator_eligibility as producer
from lawvm.finland import parser_denominator_eligibility_check as checker
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAccount,
    SourceExpressionDenominatorOverflow,
    SourceExpressionOverflowCategory,
)
from lawvm.finland.parser_denominator_eligibility import (
    EligibleExactWholeSectionReplace,
    ExactWholeSectionReplaceEligibilityContradicted,
    ExactWholeSectionReplaceEligibilityInvalid,
    ExactWholeSectionReplaceEligibilityUnavailable,
    FinlandEligibilityUnitKind,
    FinlandExactWholeSectionReplaceEligibilityAccount,
    FinlandExactWholeSectionReplaceOutsideReason,
    FinlandExactWholeSectionReplaceProfile,
    FinlandExactWholeSectionReplaceUnavailableReason,
    OutsideExactWholeSectionReplaceFamily,
    classify_finland_parser_denominator_eligibility,
)
from lawvm.finland.parser_denominator_eligibility_check import (
    FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_CHECKER_ID,
    FinlandParserDenominatorEligibilityAgreement,
    FinlandParserDenominatorEligibilityDisagreement,
    FinlandParserDenominatorEligibilityDisagreementCode,
    check_finland_parser_denominator_eligibility,
)
from lawvm.finland.parser_denominator_receiving import (
    FinlandParserDenominatorSelectionDisposition,
)


Code = FinlandParserDenominatorEligibilityDisagreementCode
_RELATION_ROOT = "sha256:" + "1" * 64


@dataclasses.dataclass(frozen=True, slots=True)
class _Fixture:
    denominator: SourceExpressionDenominatorAccount
    account: FinlandExactWholeSectionReplaceEligibilityAccount
    check_arguments: dict[str, Any]


def _fixture(
    text: str = "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:",
    *,
    affecting_work_id: str = "2026/87",
    affected_work_id: str = "2023/127",
    selection_disposition: FinlandParserDenominatorSelectionDisposition = (
        FinlandParserDenominatorSelectionDisposition.SELECTED
    ),
) -> _Fixture:
    parsed = parse_clause(text)
    denominator = parsed.source_expression_denominator
    assert type(denominator) is SourceExpressionDenominatorAccount
    arguments = {
        "receiving_relation_root": _RELATION_ROOT,
        "selection_disposition": selection_disposition,
        "affecting_work_id": affecting_work_id,
        "affected_work_id": affected_work_id,
    }
    account = classify_finland_parser_denominator_eligibility(
        denominator,
        **arguments,
    )
    return _Fixture(
        denominator=denominator,
        account=account,
        check_arguments=arguments,
    )


def _check(
    fixture: _Fixture,
):
    return check_finland_parser_denominator_eligibility(
        fixture.account,
        denominator=fixture.denominator,
        **fixture.check_arguments,
    )


def _codes(result: object) -> tuple[Code, ...]:
    assert type(result) is FinlandParserDenominatorEligibilityDisagreement
    return tuple(finding.code for finding in result.findings)


def test_checker_agrees_from_detached_denominator_and_receiving_facts() -> None:
    fixture = _fixture()
    result = _check(fixture)
    assert type(result) is FinlandParserDenominatorEligibilityAgreement
    assert result.checker_id == FINLAND_PARSER_DENOMINATOR_ELIGIBILITY_CHECKER_ID
    assert result.guard_count == checker._GUARD_COUNT
    assert result.account is fixture.account
    assert result.account_root == fixture.account.account_root
    assert result.denominator_unit_count == fixture.denominator.unit_count
    assert result.subject_count == 1
    assert type(result).authorizes_mutation is False
    assert type(result).replay_authorized is False


def _forge_input(fixture: _Fixture) -> _Fixture:
    wrong_arguments = dict(fixture.check_arguments)
    wrong_arguments["affected_work_id"] = "wrong-affected/999"
    wrong_account = classify_finland_parser_denominator_eligibility(
        fixture.denominator,
        **wrong_arguments,
    )
    return dataclasses.replace(fixture, account=wrong_account)


def _forge_terminal(fixture: _Fixture) -> _Fixture:
    terminal = fixture.account.terminals[0]
    assert type(terminal) is EligibleExactWholeSectionReplace
    substituted = ExactWholeSectionReplaceEligibilityUnavailable(
        source_unit_root=terminal.source_unit_root,
        unit_kind=FinlandEligibilityUnitKind.EXPRESSION,
        source_order=terminal.source_order,
        unit_count=1,
        reason=(
            FinlandExactWholeSectionReplaceUnavailableReason
            .MEMBER_LABELS_UNAVAILABLE
        ),
    )
    return dataclasses.replace(
        fixture,
        account=dataclasses.replace(
            fixture.account,
            terminals=(substituted,),
        ),
    )


def _forge_subject(fixture: _Fixture) -> _Fixture:
    terminal = fixture.account.terminals[0]
    assert type(terminal) is EligibleExactWholeSectionReplace
    wrong_profile = FinlandExactWholeSectionReplaceProfile(
        target_labels=("8", "9"),
        last_separator_is_conjunction=True,
    )
    wrong_subject = dataclasses.replace(
        terminal.subject,
        profile=wrong_profile,
    )
    wrong_terminal = dataclasses.replace(terminal, subject=wrong_subject)
    return dataclasses.replace(
        fixture,
        account=dataclasses.replace(
            fixture.account,
            terminals=(wrong_terminal,),
        ),
    )


def _forge_conservation(fixture: _Fixture) -> _Fixture:
    wrong_account = copy.copy(fixture.account)
    object.__setattr__(wrong_account, "account_root", "sha256:" + "0" * 64)
    return dataclasses.replace(fixture, account=wrong_account)


_GUARD_FORGERIES = (
    ("_guard_input_binding", _forge_input, Code.INPUT_BINDING),
    (
        "_guard_terminal_correspondence",
        _forge_terminal,
        Code.TERMINAL_POPULATION,
    ),
    ("_guard_source_subjects", _forge_subject, Code.SOURCE_SUBJECT),
    ("_guard_conservation", _forge_conservation, Code.CONSERVATION),
)


@pytest.mark.parametrize(
    ("guard_name", "forge", "expected_code"),
    _GUARD_FORGERIES,
    ids=[row[0] for row in _GUARD_FORGERIES],
)
def test_removing_each_relation_guard_admits_its_isolating_forgery(
    guard_name: str,
    forge: Callable[[_Fixture], _Fixture],
    expected_code: Code,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    forged = forge(_fixture())
    assert _codes(_check(forged)) == (expected_code,)
    monkeypatch.setattr(checker, guard_name, lambda *args, **kwargs: ())
    assert type(_check(forged)) is FinlandParserDenominatorEligibilityAgreement


def test_authority_and_fallback_guard_is_load_bearing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _fixture()
    monkeypatch.setattr(
        FinlandExactWholeSectionReplaceEligibilityAccount,
        "authorizes_mutation",
        True,
    )
    assert _codes(_check(fixture)) == (Code.AUTHORITY_CONSTANT,)
    monkeypatch.setattr(checker, "_guard_authority", lambda *_args: ())
    assert type(_check(fixture)) is FinlandParserDenominatorEligibilityAgreement


# Only the outside-family terminal declares ordinary-route freedom.  Each row
# installs the OPPOSITE of the declared value, so the table pins the
# declaration and the rejection together.
_FALLBACK_OWNERS = (
    (EligibleExactWholeSectionReplace, True),
    (OutsideExactWholeSectionReplaceFamily, False),
    (ExactWholeSectionReplaceEligibilityUnavailable, True),
    (ExactWholeSectionReplaceEligibilityContradicted, True),
    (ExactWholeSectionReplaceEligibilityInvalid, True),
)


@pytest.mark.parametrize(
    ("owner", "opposite"),
    _FALLBACK_OWNERS,
    ids=[owner.__name__ for owner, _ in _FALLBACK_OWNERS],
)
def test_each_fallback_constant_is_rejected_at_its_opposite_value(
    owner: type[object],
    opposite: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _fixture()
    monkeypatch.setattr(owner, "legacy_fallback_allowed", opposite)
    assert _codes(_check(fixture)) == (Code.AUTHORITY_CONSTANT,)


def test_a_population_fault_returns_its_finding_instead_of_an_exception() -> (
    None
):
    # The subject guard joins candidates to expected rows positionally, so a
    # missing or surplus population once reached its strict zip and lost the
    # population finding to a ValueError.  Both cardinalities are normally
    # constructible exact carriers, not forged object layouts.
    fixture = _fixture()
    for terminals in ((), fixture.account.terminals * 2):
        candidate = dataclasses.replace(fixture.account, terminals=terminals)
        result = _check(dataclasses.replace(fixture, account=candidate))
        assert Code.TERMINAL_POPULATION in _codes(result)


def test_detached_facts_outside_their_exact_carriers_are_a_species_finding() -> (
    None
):
    fixture = _fixture()
    result = check_finland_parser_denominator_eligibility(
        fixture.account,
        denominator=object(),  # ty: ignore[invalid-argument-type]
        **fixture.check_arguments,
    )
    assert _codes(result) == (Code.ACCOUNT_SPECIES,)
    # The selection disposition is refused on the same exact-carrier policy.
    arguments = dict(fixture.check_arguments)
    arguments["selection_disposition"] = "selected"
    selection_result = check_finland_parser_denominator_eligibility(
        fixture.account,
        denominator=fixture.denominator,
        **arguments,
    )
    assert _codes(selection_result) == (Code.ACCOUNT_SPECIES,)


def test_candidate_terminals_are_read_back_as_named_semantic_fields() -> None:
    fixture = _fixture()
    descriptor = checker._actual_descriptor(fixture.account.terminals[0])
    assert type(descriptor) is checker._ActualTerminal
    assert dataclasses.is_dataclass(descriptor)
    parameters = checker._ActualTerminal.__dataclass_params__
    assert parameters.frozen is True
    assert getattr(checker._ActualTerminal, "__slots__", None) is not None
    assert descriptor.disposition == "eligible"
    assert descriptor.unit_count == 1


def _outside_terminal(
    *,
    source_unit_root: str,
    reason: FinlandExactWholeSectionReplaceOutsideReason,
    source_order: int,
    unit_kind: FinlandEligibilityUnitKind = (
        FinlandEligibilityUnitKind.EXPRESSION
    ),
    unit_count: int = 1,
) -> OutsideExactWholeSectionReplaceFamily:
    return OutsideExactWholeSectionReplaceFamily(
        source_unit_root=source_unit_root,
        unit_kind=unit_kind,
        source_order=source_order,
        unit_count=unit_count,
        reason=reason,
    )


def test_descriptor_fields_below_species_are_separately_load_bearing() -> None:
    # A candidate that differs in exactly ONE named field must still be
    # rejected, so a comparison that ignored any of them cannot pass.  The
    # disposition field is not varied here because it follows from the
    # terminal species; ``_forge_terminal`` above is its witness.
    fixture = _fixture("kumotaan 5 §")
    terminal = fixture.account.terminals[0]
    assert type(terminal) is OutsideExactWholeSectionReplaceFamily
    source_order = terminal.source_order
    assert type(source_order) is int
    changed_root = _outside_terminal(
        source_unit_root="sha256:" + "3" * 64,
        reason=terminal.reason,
        source_order=source_order,
    )
    changed_reason = _outside_terminal(
        source_unit_root=terminal.source_unit_root,
        reason=(
            FinlandExactWholeSectionReplaceOutsideReason
            .FORM_OUTSIDE_SUFFIX_SECTION
        ),
        source_order=source_order,
    )
    changed_order = _outside_terminal(
        source_unit_root=terminal.source_unit_root,
        reason=terminal.reason,
        source_order=source_order + 1,
    )
    changed_kind = _outside_terminal(
        source_unit_root=terminal.source_unit_root,
        reason=terminal.reason,
        source_order=source_order,
        unit_kind=FinlandEligibilityUnitKind.RESIDUAL,
    )
    changed_count = _outside_terminal(
        source_unit_root=terminal.source_unit_root,
        reason=terminal.reason,
        source_order=source_order,
        unit_count=2,
    )
    for candidate_terminal in (
        changed_root,
        changed_reason,
        changed_order,
        changed_kind,
        changed_count,
    ):
        candidate = dataclasses.replace(
            fixture.account,
            terminals=(candidate_terminal,),
        )
        result = _check(dataclasses.replace(fixture, account=candidate))
        assert Code.TERMINAL_POPULATION in _codes(result)


def test_action_overflow_metadata_does_not_suppress_a_subject_finding() -> None:
    # Action overflow is separate account metadata; a mismatch there says
    # nothing about the terminal correspondence, so it must not swallow an
    # independently applicable source-subject diagnostic.
    fixture = _fixture()
    terminal = fixture.account.terminals[0]
    assert type(terminal) is EligibleExactWholeSectionReplace
    wrong_subject = dataclasses.replace(
        terminal.subject,
        profile=FinlandExactWholeSectionReplaceProfile(
            target_labels=("8", "9"),
            last_separator_is_conjunction=True,
        ),
    )
    candidate = dataclasses.replace(
        fixture.account,
        terminals=(dataclasses.replace(terminal, subject=wrong_subject),),
        source_action_overflows=(
            SourceExpressionDenominatorOverflow(
                source_hash=fixture.denominator.source_hash,
                category=SourceExpressionOverflowCategory.ACTIONS,
                omitted_count=2,
                omitted_digest="sha256:" + "8" * 64,
            ),
        ),
    )
    codes = _codes(_check(dataclasses.replace(fixture, account=candidate)))
    assert Code.TERMINAL_POPULATION in codes
    assert Code.SOURCE_SUBJECT in codes


def test_closed_checker_vocabulary_has_an_isolating_species_witness() -> None:
    fixture = _fixture()
    covered = {
        Code.AUTHORITY_CONSTANT,
        *(row[2] for row in _GUARD_FORGERIES),
        Code.ACCOUNT_SPECIES,
    }
    assert covered == set(Code)
    result = check_finland_parser_denominator_eligibility(
        object(),  # ty: ignore[invalid-argument-type]
        denominator=fixture.denominator,
        **fixture.check_arguments,
    )
    assert _codes(result) == (Code.ACCOUNT_SPECIES,)


def test_input_values_vary_while_the_same_relations_still_check() -> None:
    first = _fixture(
        affecting_work_id="synthetic-affecting/1",
        affected_work_id="synthetic-affected/1",
    )
    second = _fixture(
        affecting_work_id="synthetic-affecting/2",
        affected_work_id="synthetic-affected/2",
    )
    assert type(_check(first)) is FinlandParserDenominatorEligibilityAgreement
    assert type(_check(second)) is FinlandParserDenominatorEligibilityAgreement
    first_terminal = first.account.terminals[0]
    second_terminal = second.account.terminals[0]
    assert type(first_terminal) is EligibleExactWholeSectionReplace
    assert type(second_terminal) is EligibleExactWholeSectionReplace
    assert first_terminal.subject.subject_root != second_terminal.subject.subject_root
    assert first.account.account_root != second.account.account_root


@pytest.mark.parametrize(
    "text",
    (
        "muutetaan 3 §",
        "muutetaan 3 ja 4 §",
        "kumotaan 8 §",
        "lisätään uusi 9 §",
        "muutetaan 3–5 §",
        "muutetaan 3 luvun 4 §",
        "muutetaan otsikko",
    ),
)
def test_construction_and_residual_freedoms_remain_total(text: str) -> None:
    fixture = _fixture(text)
    result = _check(fixture)
    assert type(result) is FinlandParserDenominatorEligibilityAgreement
    assert result.denominator_unit_count == fixture.denominator.unit_count
    assert sum(
        terminal.unit_count for terminal in result.account.terminals
    ) == fixture.denominator.unit_count


def test_nonidentity_population_order_can_vary_without_changing_result() -> None:
    fixture = _fixture("kumotaan 5 § ja muutetaan 3 §")
    assert len(fixture.denominator.expressions) == 2
    permuted_denominator = dataclasses.replace(
        fixture.denominator,
        expressions=tuple(reversed(fixture.denominator.expressions)),
    )
    assert permuted_denominator.account_root == fixture.denominator.account_root
    arguments = fixture.check_arguments
    permuted_account = classify_finland_parser_denominator_eligibility(
        permuted_denominator,
        **arguments,
    )
    result = check_finland_parser_denominator_eligibility(
        permuted_account,
        denominator=permuted_denominator,
        **arguments,
    )
    assert type(result) is FinlandParserDenominatorEligibilityAgreement
    assert permuted_account.account_root == fixture.account.account_root


_TRIPWIRE_BINDINGS = (
    (
        "lawvm.finland.parser_denominator_eligibility",
        "classify_finland_parser_denominator_eligibility",
    ),
    ("lawvm.finland.johtolause.api", "parse_clause"),
    (
        "lawvm.finland.parser_denominator_receiving_check",
        "check_finland_parser_denominator_receiving",
    ),
    ("lawvm.finland.process_pipeline", "process_muutoslaki_resolved"),
)


@contextlib.contextmanager
def _producer_reentry_tripwires() -> Generator[list[str]]:
    """Observe listed bindings only; this is not independence evidence.

    Captured aliases, existing bound methods, unlisted entry points,
    unexercised branches, and module re-execution remain outside this finite
    observation.  Independent source and dependency review carries the
    prerequisite.
    """

    fired: list[str] = []
    saved: list[tuple[object, str, object]] = []
    try:
        for module_name, attribute in _TRIPWIRE_BINDINGS:
            module = importlib.import_module(module_name)
            original = getattr(module, attribute)

            def tripwire(
                *arguments: object,
                _owner: str = f"{module_name}::{attribute}",
                **keywords: object,
            ) -> object:
                fired.append(_owner)
                raise AssertionError(f"checker re-entered {_owner}")

            saved.append((module, attribute, original))
            setattr(module, attribute, tripwire)
        yield fired
    finally:
        for module, attribute, original in reversed(saved):
            setattr(module, attribute, original)


def test_checker_does_not_reenter_a_listed_binding_on_exercised_routes() -> None:
    fixtures = (
        _fixture(),
        _fixture("kumotaan 5 §"),
        _fixture("muutetaan otsikko"),
        _forge_terminal(_fixture()),
        _forge_subject(_fixture()),
    )
    with _producer_reentry_tripwires() as fired:
        results = tuple(_check(fixture) for fixture in fixtures)
    assert fired == []
    assert type(results[0]) is FinlandParserDenominatorEligibilityAgreement
    assert type(results[1]) is FinlandParserDenominatorEligibilityAgreement
    assert type(results[2]) is FinlandParserDenominatorEligibilityAgreement
    assert Code.TERMINAL_POPULATION in _codes(results[3])
    assert Code.SOURCE_SUBJECT in _codes(results[4])


def test_tripwire_observation_fires_and_restores_its_listed_binding() -> None:
    module = importlib.import_module(
        "lawvm.finland.parser_denominator_eligibility"
    )
    original = module.classify_finland_parser_denominator_eligibility
    with _producer_reentry_tripwires() as fired:
        with pytest.raises(AssertionError):
            cast(
                Callable[..., object],
                module.classify_finland_parser_denominator_eligibility,
            )()
    assert fired == [
        "lawvm.finland.parser_denominator_eligibility::"
        "classify_finland_parser_denominator_eligibility"
    ]
    assert module.classify_finland_parser_denominator_eligibility is original


def test_tripwire_limit_for_a_previously_captured_leaf_is_executable() -> None:
    """A captured producer call is real and invisible to this observation."""

    captured = producer.classify_finland_parser_denominator_eligibility
    fixture = _fixture()
    with _producer_reentry_tripwires() as fired:
        produced = captured(
            fixture.denominator,
            **fixture.check_arguments,
        )
    assert type(produced) is FinlandExactWholeSectionReplaceEligibilityAccount
    assert fired == []
