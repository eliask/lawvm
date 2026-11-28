"""Isolated tests for the address-occupancy legal-state value."""

from typing import Literal

import pytest

from lawvm.core.address_closed_legal_state import (
    AddressClosedClosureProduced,
    AddressClosedForestInput,
    AddressClosedLegalStateValue,
    AttachmentCompleteness,
    LegalStateScope,
    LegalTitleText,
    close_address_closed_legal_state,
)
from lawvm.core.address_occupancy_legal_state import (
    AddressOccupancyRefusalCodeV1,
    AddressVacancyReasonV1,
    AddressVacancyV1,
    address_occupancy_legal_state_value_root,
    check_address_occupancy_legal_state_value,
    construct_address_occupancy_legal_state_value,
)
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    OperationSource,
    ProvisionVersion,
    ProvisionWriteOrigin,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.timeline_results import TimelineAbsenceWriteBinding


_TITLE = LegalTitleText(text="Laki kokeesta")
_ROOT_A = "sha256:" + "a" * 64
_ROOT_B = "sha256:" + "b" * 64
_ROOT_C = "sha256:" + "c" * 64


def _address(label: str) -> LegalAddress:
    return LegalAddress(path=(("section", label),))


def _section(label: str, text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        attrs={"eId": f"sec_{label}"},
        children=(IRNode(kind=IRNodeKind.CONTENT, text=text),),
    )


def _positive(*sections: IRNode) -> AddressClosedLegalStateValue:
    outcome = close_address_closed_legal_state(
        AddressClosedForestInput(
            work_reference="2099/1",
            expression_reference="2099/1@fin",
            scope=LegalStateScope.FULL_WORK,
            title=_TITLE,
            body=IRNode(kind=IRNodeKind.BODY, children=sections),
            attachments=(),
            attachment_completeness=AttachmentCompleteness.COMPLETE,
            documentary=(),
        )
    )
    assert type(outcome) is AddressClosedClosureProduced
    return outcome.value


def _binding(
    address: LegalAddress,
    *,
    action: StructuralAction = StructuralAction.REPEAL,
    original_target: LegalAddress | None = None,
    landed_target: LegalAddress | None = None,
    op_id: str = "op-1",
    source_statute: str = "2099/2",
    effective: str = "2030-01-01",
    declared_destination: LegalAddress | None = None,
) -> TimelineAbsenceWriteBinding:
    return TimelineAbsenceWriteBinding(
        address=address,
        op_id=op_id,
        action=action,
        original_target=original_target or address,
        landed_target=landed_target or address,
        declared_destination=declared_destination,
        effective=effective,
        operation_sequence=1,
        source_statute=source_statute,
        content_hash="content",
        version_state_root=_ROOT_C,
        compile_context_root=_ROOT_A,
        accepted_operation_root=_ROOT_B,
    )


def _vacancy(
    address: LegalAddress,
    *,
    binding: TimelineAbsenceWriteBinding | None = None,
    effective: str | None = None,
    variant_kind: Literal["permanent", "temporary"] = "permanent",
    expires: str = "",
) -> AddressVacancyV1:
    selected_binding = binding or _binding(address)
    return AddressVacancyV1(
        address=address,
        binding=selected_binding,
        reason=AddressVacancyReasonV1.EXACT_PERMANENT_WHOLE_NODE_REPEAL,
        effective=effective if effective is not None else selected_binding.effective,
        variant_kind=variant_kind,
        expires=expires,
    )


def test_constructs_one_sorted_vacancy_over_unchanged_v1_positive() -> None:
    positive = _positive(_section("1", "Yksi"), _section("3", "Kolme"))
    second = _vacancy(_address("b"))
    first = _vacancy(_address("a"))
    value = construct_address_occupancy_legal_state_value(
        positive=positive,
        vacant=(second, first),
    )
    assert value.positive is positive
    assert value.positive.value_root == positive.value_root
    assert value.vacant == (first, second)
    assert tuple(vacancy.address for vacancy in value.vacant) == (
        _address("a"),
        _address("b"),
    )
    assert value.value_root == address_occupancy_legal_state_value_root(
        positive=positive,
        vacant=(first, second),
    )
    assert check_address_occupancy_legal_state_value(value) == ()
    assert value.value_root != positive.value_root


def test_vacancy_evidence_changes_the_v2_root() -> None:
    positive = _positive(_section("1", "Yksi"))
    first = _vacancy(_address("2"), binding=_binding(_address("2"), op_id="op-1"))
    second = _vacancy(_address("2"), binding=_binding(_address("2"), op_id="op-2"))
    assert (
        construct_address_occupancy_legal_state_value(
            positive=positive,
            vacant=(first,),
        ).value_root
        != construct_address_occupancy_legal_state_value(
            positive=positive,
            vacant=(second,),
        ).value_root
    )


def test_replace_is_not_a_vacancy() -> None:
    with pytest.raises(ValueError, match="vacancy_action"):
        _vacancy(
            _address("2"),
            binding=_binding(_address("2"), action=StructuralAction.REPLACE),
        )


def test_unsourced_binding_is_refused() -> None:
    with pytest.raises(ValueError, match="vacancy_source"):
        _vacancy(
            _address("2"),
            binding=_binding(_address("2"), source_statute=""),
        )


def test_unsealed_origin_is_refused() -> None:
    address = _address("2")
    source = OperationSource(statute_id="2099/2", effective="2030-01-01")
    operation = LegalOperation(
        op_id="op-1",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=address,
        source=source,
    )
    version = ProvisionVersion(
        effective="2030-01-01",
        content=None,
        source=source,
        operation_sequence=1,
        replay_origin=ProvisionWriteOrigin.from_operation(operation, address),
    )
    with pytest.raises(ValueError, match="compile-sealed"):
        AddressVacancyV1.from_permanent_repeal_version(address=address, version=version)


def test_mismatched_binding_targets_are_refused() -> None:
    address = _address("2")
    with pytest.raises(ValueError, match="vacancy_target"):
        _vacancy(
            address,
            binding=_binding(
                address,
                original_target=_address("3"),
                landed_target=address,
            ),
        )
    with pytest.raises(ValueError, match="vacancy_target"):
        _vacancy(
            address,
            binding=_binding(
                address,
                original_target=address,
                landed_target=_address("3"),
            ),
        )


def test_temporary_or_wrong_effective_evidence_is_refused() -> None:
    address = _address("2")
    binding = _binding(address)
    with pytest.raises(ValueError, match="vacancy_permanence"):
        _vacancy(address, binding=binding, variant_kind="temporary")
    with pytest.raises(ValueError, match="vacancy_permanence"):
        _vacancy(address, binding=binding, expires="2031-01-01")
    with pytest.raises(ValueError, match="vacancy_effective"):
        _vacancy(address, binding=binding, effective="2030-01-02")


@pytest.mark.parametrize("expires", [0, False, None])
def test_checker_rejects_non_string_permanence_expiry(expires: object) -> None:
    positive = _positive(_section("1", "Yksi"))
    value = construct_address_occupancy_legal_state_value(
        positive=positive,
        vacant=(_vacancy(_address("2")),),
    )
    object.__setattr__(value.vacant[0], "expires", expires)
    object.__setattr__(
        value,
        "value_root",
        address_occupancy_legal_state_value_root(
            positive=value.positive,
            vacant=value.vacant,
        ),
    )
    assert check_address_occupancy_legal_state_value(value) == (
        AddressOccupancyRefusalCodeV1.VACANCY_PERMANENCE,
    )


def test_checker_rejects_a_forged_binding_root() -> None:
    positive = _positive(_section("1", "Yksi"))
    value = construct_address_occupancy_legal_state_value(
        positive=positive,
        vacant=(_vacancy(_address("2")),),
    )
    object.__setattr__(value.vacant[0].binding, "compile_context_root", "not-a-root")
    object.__setattr__(
        value,
        "value_root",
        address_occupancy_legal_state_value_root(
            positive=value.positive,
            vacant=value.vacant,
        ),
    )
    assert check_address_occupancy_legal_state_value(value) == (
        AddressOccupancyRefusalCodeV1.VACANCY_BINDING,
    )


def test_duplicate_vacancy_address_is_refused() -> None:
    positive = _positive(_section("1", "Yksi"))
    address = _address("2")
    with pytest.raises(ValueError, match="duplicate_vacancy"):
        construct_address_occupancy_legal_state_value(
            positive=positive,
            vacant=(
                _vacancy(address, binding=_binding(address, op_id="op-1")),
                _vacancy(address, binding=_binding(address, op_id="op-2")),
            ),
        )


def test_nested_vacancies_are_refused() -> None:
    positive = _positive(_section("1", "Yksi"))
    parent = _address("2")
    child = LegalAddress(path=(("section", "2"), ("subsection", "1")))
    with pytest.raises(ValueError, match="nested_vacancy"):
        construct_address_occupancy_legal_state_value(
            positive=positive,
            vacant=(_vacancy(parent), _vacancy(child)),
        )


def test_positive_address_under_a_vacancy_is_refused() -> None:
    positive = _positive(_section("1", "Yksi"), _section("2", "Kaksi"))
    with pytest.raises(ValueError, match="vacancy_positive_overlap"):
        construct_address_occupancy_legal_state_value(
            positive=positive,
            vacant=(_vacancy(_address("2")),),
        )


def test_checker_recomputes_the_root_without_assembly() -> None:
    positive = _positive(_section("1", "Yksi"))
    value = construct_address_occupancy_legal_state_value(
        positive=positive,
        vacant=(_vacancy(_address("2")),),
    )
    object.__setattr__(value, "value_root", "sha256:" + "0" * 64)
    assert check_address_occupancy_legal_state_value(value) == (AddressOccupancyRefusalCodeV1.VALUE_ROOT,)


def test_a_positive_ancestor_may_survive_a_vacant_descendant() -> None:
    positive = _positive(
        IRNode(
            kind=IRNodeKind.SECTION,
            label="1",
            children=(IRNode(kind=IRNodeKind.SUBSECTION, label="2", text="Jäljelle jäävä"),),
        )
    )
    vacancy = _vacancy(LegalAddress(path=(("section", "1"), ("subsection", "1"))))
    value = construct_address_occupancy_legal_state_value(
        positive=positive,
        vacant=(vacancy,),
    )
    assert check_address_occupancy_legal_state_value(value) == ()
