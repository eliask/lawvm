"""Address-occupancy legal-state value V1 with explicit vacant addresses.

The V1 address-closed value represents only a positive forest. A locus outside
that forest is neither present nor proved absent. This profile adds an explicit
negative side while embedding the unchanged V1 positive value: each vacancy is
an exact permanent whole-node repeal backed by one compile-owned
``TimelineAbsenceWriteBinding``.

Occupancy is keyed by the stable ``LegalAddress``. A vacancy removes the whole
node at that address; it does not close an incarnation, entity, or identity.
The positive forest must already omit every vacated subtree. A surviving
positive ancestor is permitted, but no positive address may sit at or below a
vacancy.

This module constructs and checks one value. It does not select a cut, assemble
an IR tree, consume history, or serve a legal result.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, final

from lawvm.core.address_closed_legal_state import AddressClosedLegalStateValue
from lawvm.core.certificate_hashing import leaf_hash
from lawvm.core.ir import IRNode, LegalAddress, ProvisionVersion
from lawvm.core.promotion_chain_carriers.execution_subject import (
    closed_address_projection,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.statute_facets import statute_title_address
from lawvm.core.statute_tree_paths import STATUTE_SUPPLEMENTS_ROOT_LABEL
from lawvm.core.timeline_addresses import iter_flattened_addressed_descendants
from lawvm.core.timeline_results import TimelineAbsenceWriteBinding
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes

ADDRESS_OCCUPANCY_LEGAL_STATE_VALUE_PROFILE_V1 = "address-occupancy-legal-state-value-profile-v1"
ADDRESS_OCCUPANCY_LEGAL_STATE_VALUE_ROOT_DOMAIN_V1 = "address-occupancy-legal-state-value-root-v1"
ADDRESS_OCCUPANCY_IDENTITY_OUTSIDE_PROFILE = "identity-outside-profile"


@final
class AddressVacancyReasonV1(StrEnum):
    """The only negative-state relation this value profile admits."""

    EXACT_PERMANENT_WHOLE_NODE_REPEAL = "exact_permanent_whole_node_repeal"


@final
class AddressOccupancyRefusalCodeV1(StrEnum):
    """Stable issue codes returned by the independent value checker."""

    VALUE_TYPE = "value_type"
    POSITIVE_TYPE = "positive_type"
    VACANT_SHAPE = "vacant_shape"
    VACANCY_TYPE = "vacancy_type"
    VACANCY_ADDRESS = "vacancy_address"
    VACANCY_BINDING = "vacancy_binding"
    VACANCY_ACTION = "vacancy_action"
    VACANCY_TARGET = "vacancy_target"
    VACANCY_SOURCE = "vacancy_source"
    VACANCY_PERMANENCE = "vacancy_permanence"
    VACANCY_EFFECTIVE = "vacancy_effective"
    DUPLICATE_VACANCY = "duplicate_vacancy"
    NESTED_VACANCY = "nested_vacancy"
    VACANCY_POSITIVE_OVERLAP = "vacancy_positive_overlap"
    VACANT_ORDER = "vacant_order"
    VALUE_ROOT = "value_root"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressVacancyV1:
    """One exact permanent whole-node repeal of ``address``.

    ``variant_kind``, ``expires`` and ``effective`` are retained as typed
    permanence evidence. The exact write identity is the embedded binding.
    """

    address: LegalAddress
    binding: TimelineAbsenceWriteBinding
    reason: AddressVacancyReasonV1
    effective: str
    variant_kind: Literal["permanent", "temporary"]
    expires: str

    def __post_init__(self) -> None:
        issues = _vacancy_issues(self)
        if issues:
            raise ValueError("address vacancy violates: " + ", ".join(issue.value for issue in issues))

    @classmethod
    def from_permanent_repeal_version(
        cls,
        *,
        address: LegalAddress,
        version: ProvisionVersion,
    ) -> AddressVacancyV1:
        """Derive a vacancy from one exact permanent repeal version.

        This retains the compile-owned binding. The receiving materialization
        checker still requires its exact membership in the verified history;
        constructing the value alone establishes no admission.
        """

        if type(address) is not LegalAddress:
            raise TypeError("address must be an exact LegalAddress")
        if type(version) is not ProvisionVersion:
            raise TypeError("version must be an exact ProvisionVersion")
        if version.content is not None:
            raise ValueError("a vacancy requires a repeal version with no content")
        if version.variant_kind != "permanent" or version.expires:
            raise ValueError("a vacancy requires a permanent, non-expiring version")
        if version.applicability:
            raise ValueError("a vacancy requires an unscoped permanent repeal")
        if version.source is None:
            raise ValueError("a vacancy requires a sourced repeal version")
        binding = TimelineAbsenceWriteBinding.from_version(address, version)
        if binding is None:
            raise ValueError("a vacancy requires a compile-sealed write binding")
        return cls(
            address=address,
            binding=binding,
            reason=AddressVacancyReasonV1.EXACT_PERMANENT_WHOLE_NODE_REPEAL,
            effective=version.effective,
            variant_kind=version.variant_kind,
            expires=version.expires,
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressOccupancyLegalStateValueV1:
    """An unchanged V1 positive value plus sorted, disjoint vacancy rows."""

    positive: AddressClosedLegalStateValue
    vacant: tuple[AddressVacancyV1, ...]
    value_root: str

    def __post_init__(self) -> None:
        if type(self.positive) is not AddressClosedLegalStateValue:
            raise TypeError("positive must be an exact AddressClosedLegalStateValue")
        if type(self.vacant) is not tuple or any(type(vacancy) is not AddressVacancyV1 for vacancy in self.vacant):
            raise TypeError("vacant must be a tuple of exact AddressVacancyV1 values")
        if type(self.value_root) is not str:
            raise TypeError("value_root must be a str")
        issues = _value_issues(self)
        if issues:
            raise ValueError("address occupancy value violates: " + ", ".join(issue.value for issue in issues))

    @property
    def vacant_addresses(self) -> tuple[LegalAddress, ...]:
        return tuple(vacancy.address for vacancy in self.vacant)


def construct_address_occupancy_legal_state_value(
    *,
    positive: AddressClosedLegalStateValue,
    vacant: tuple[AddressVacancyV1, ...],
) -> AddressOccupancyLegalStateValueV1:
    """Construct one value and recompute its root from the supplied evidence."""

    if type(positive) is not AddressClosedLegalStateValue:
        raise TypeError("positive must be an exact AddressClosedLegalStateValue")
    if type(vacant) is not tuple or any(type(vacancy) is not AddressVacancyV1 for vacancy in vacant):
        raise TypeError("vacant must be a tuple of exact AddressVacancyV1 values")
    ordered = tuple(sorted(vacant, key=_vacancy_sort_key))
    return AddressOccupancyLegalStateValueV1(
        positive=positive,
        vacant=ordered,
        value_root=_occupancy_value_root(positive.value_root, ordered),
    )


def address_occupancy_legal_state_value_root(
    *,
    positive: AddressClosedLegalStateValue,
    vacant: tuple[AddressVacancyV1, ...],
) -> str:
    """Return the V1 occupancy root without constructing or assembling a value."""

    if type(positive) is not AddressClosedLegalStateValue:
        raise TypeError("positive must be an exact AddressClosedLegalStateValue")
    if type(vacant) is not tuple or any(type(vacancy) is not AddressVacancyV1 for vacancy in vacant):
        raise TypeError("vacant must be a tuple of exact AddressVacancyV1 values")
    ordered = tuple(sorted(vacant, key=_vacancy_sort_key))
    _raise_on_duplicate_vacancies(ordered)
    return _occupancy_value_root(positive.value_root, ordered)


def check_address_occupancy_legal_state_value(
    value: AddressOccupancyLegalStateValueV1,
) -> tuple[AddressOccupancyRefusalCodeV1, ...]:
    """Independently recompute and check one occupancy value.

    The checker reads only the value, the V1 positive root, and the vacancy
    evidence. It does not call the value constructor or any assembly owner.
    """

    if type(value) is not AddressOccupancyLegalStateValueV1:
        return (AddressOccupancyRefusalCodeV1.VALUE_TYPE,)
    return _value_issues(value)


def _vacancy_issues(
    vacancy: AddressVacancyV1,
) -> tuple[AddressOccupancyRefusalCodeV1, ...]:
    issues: list[AddressOccupancyRefusalCodeV1] = []
    if type(vacancy.address) is not LegalAddress:
        issues.append(AddressOccupancyRefusalCodeV1.VACANCY_ADDRESS)
    if type(vacancy.binding) is not TimelineAbsenceWriteBinding:
        issues.append(AddressOccupancyRefusalCodeV1.VACANCY_BINDING)
        return tuple(issues)
    try:
        vacancy.binding.__post_init__()
    except (TypeError, ValueError):
        issues.append(AddressOccupancyRefusalCodeV1.VACANCY_BINDING)
    if type(vacancy.address) is LegalAddress and vacancy.binding.address != vacancy.address:
        issues.append(AddressOccupancyRefusalCodeV1.VACANCY_ADDRESS)
    if vacancy.binding.action is not StructuralAction.REPEAL:
        issues.append(AddressOccupancyRefusalCodeV1.VACANCY_ACTION)
    if type(vacancy.address) is LegalAddress and (
        vacancy.binding.original_target != vacancy.address
        or vacancy.binding.landed_target != vacancy.address
        or vacancy.binding.declared_destination is not None
    ):
        issues.append(AddressOccupancyRefusalCodeV1.VACANCY_TARGET)
    if not vacancy.binding.op_id or not vacancy.binding.source_statute:
        issues.append(AddressOccupancyRefusalCodeV1.VACANCY_SOURCE)
    if (
        vacancy.reason is not AddressVacancyReasonV1.EXACT_PERMANENT_WHOLE_NODE_REPEAL
        or type(vacancy.variant_kind) is not str
        or vacancy.variant_kind != "permanent"
        or type(vacancy.expires) is not str
        or vacancy.expires
    ):
        issues.append(AddressOccupancyRefusalCodeV1.VACANCY_PERMANENCE)
    if (
        type(vacancy.effective) is not str
        or not vacancy.effective
        or vacancy.effective != vacancy.binding.effective
    ):
        issues.append(AddressOccupancyRefusalCodeV1.VACANCY_EFFECTIVE)
    if type(vacancy.address) is LegalAddress and not vacancy.address.path and vacancy.address.special is None:
        issues.append(AddressOccupancyRefusalCodeV1.VACANCY_ADDRESS)
    return tuple(dict.fromkeys(issues))


def _value_issues(
    value: AddressOccupancyLegalStateValueV1,
) -> tuple[AddressOccupancyRefusalCodeV1, ...]:
    issues: list[AddressOccupancyRefusalCodeV1] = []
    if type(value.positive) is not AddressClosedLegalStateValue:
        issues.append(AddressOccupancyRefusalCodeV1.POSITIVE_TYPE)
    if type(value.vacant) is not tuple:
        issues.append(AddressOccupancyRefusalCodeV1.VACANT_SHAPE)
        return tuple(issues)
    if any(type(vacancy) is not AddressVacancyV1 for vacancy in value.vacant):
        issues.append(AddressOccupancyRefusalCodeV1.VACANCY_TYPE)
        return tuple(issues)
    for vacancy in value.vacant:
        issues.extend(_vacancy_issues(vacancy))
    ordered = tuple(sorted(value.vacant, key=_vacancy_sort_key))
    if value.vacant != ordered:
        issues.append(AddressOccupancyRefusalCodeV1.VACANT_ORDER)
    if _has_duplicate_vacancies(ordered):
        issues.append(AddressOccupancyRefusalCodeV1.DUPLICATE_VACANCY)
    if _has_nested_vacancies(ordered):
        issues.append(AddressOccupancyRefusalCodeV1.NESTED_VACANCY)
    if type(value.positive) is AddressClosedLegalStateValue:
        positive_addresses = _positive_address_population(value.positive)
        if any(
            _address_is_at_or_below(positive_address, vacancy.address)
            for vacancy in value.vacant
            for positive_address in positive_addresses
        ):
            issues.append(AddressOccupancyRefusalCodeV1.VACANCY_POSITIVE_OVERLAP)
        expected = _occupancy_value_root(value.positive.value_root, ordered)
        if value.value_root != expected:
            issues.append(AddressOccupancyRefusalCodeV1.VALUE_ROOT)
    return tuple(dict.fromkeys(issues))


def _positive_address_population(
    positive: AddressClosedLegalStateValue,
) -> tuple[LegalAddress, ...]:
    addresses: list[LegalAddress] = []
    if positive.title is not None:
        addresses.append(statute_title_address())
    addresses.extend(
        address
        for address, _node in iter_flattened_addressed_descendants(
            positive.body,
            LegalAddress(path=()),
        )
    )
    if positive.attachments:
        attachments = IRNode(kind=IRNodeKind.BODY, children=positive.attachments)
        addresses.extend(
            address
            for address, _node in iter_flattened_addressed_descendants(
                attachments,
                LegalAddress(path=(), root=STATUTE_SUPPLEMENTS_ROOT_LABEL),
            )
        )
    return tuple(addresses)


def _has_duplicate_vacancies(vacant: tuple[AddressVacancyV1, ...]) -> bool:
    keys = [canonical_json_bytes(closed_address_projection(v.address)) for v in vacant]
    return len(keys) != len(set(keys))


def _raise_on_duplicate_vacancies(vacant: tuple[AddressVacancyV1, ...]) -> None:
    if _has_duplicate_vacancies(vacant):
        raise ValueError("address occupancy value violates: " + AddressOccupancyRefusalCodeV1.DUPLICATE_VACANCY.value)


def _has_nested_vacancies(vacant: tuple[AddressVacancyV1, ...]) -> bool:
    for index, left in enumerate(vacant):
        for right in vacant[index + 1 :]:
            if _address_is_at_or_below(left.address, right.address) or _address_is_at_or_below(
                right.address, left.address
            ):
                return True
    return False


def _address_is_at_or_below(
    address: LegalAddress,
    ancestor: LegalAddress,
) -> bool:
    return address == ancestor or address.has_prefix(ancestor)


def _vacancy_sort_key(vacancy: AddressVacancyV1) -> bytes:
    return canonical_json_bytes(closed_address_projection(vacancy.address))


def _occupancy_value_root(
    positive_value_root: str,
    vacant: tuple[AddressVacancyV1, ...],
) -> str:
    body: dict[str, JsonValue] = {
        "identity": ADDRESS_OCCUPANCY_IDENTITY_OUTSIDE_PROFILE,
        "positive_value_root": positive_value_root,
        "profile": ADDRESS_OCCUPANCY_LEGAL_STATE_VALUE_PROFILE_V1,
        "vacant": [_vacancy_row(vacancy) for vacancy in vacant],
    }
    return leaf_hash(ADDRESS_OCCUPANCY_LEGAL_STATE_VALUE_ROOT_DOMAIN_V1, body)


def _vacancy_row(vacancy: AddressVacancyV1) -> dict[str, JsonValue]:
    binding = vacancy.binding
    return {
        "address": closed_address_projection(vacancy.address),
        "binding": {
            "accepted_operation_root": binding.accepted_operation_root,
            "action": binding.action.value,
            "address": closed_address_projection(binding.address),
            "compile_context_root": binding.compile_context_root,
            "content_hash": binding.content_hash,
            "declared_destination": closed_address_projection(binding.declared_destination),
            "effective": binding.effective,
            "landed_target": closed_address_projection(binding.landed_target),
            "op_id": binding.op_id,
            "operation_sequence": binding.operation_sequence,
            "original_target": closed_address_projection(binding.original_target),
            "source_statute": binding.source_statute,
            "version_state_root": binding.version_state_root,
        },
        "effective": vacancy.effective,
        "expires": vacancy.expires,
        "reason": vacancy.reason.value,
        "variant_kind": vacancy.variant_kind,
    }
