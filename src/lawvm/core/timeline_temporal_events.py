"""Private temporal-event helper cluster for timeline compilation.

This module owns the matching, override, and standalone-event execution
helpers that feed ``compile_timelines()``. The public issue/result surfaces
remain in ``timeline.py``; callers provide selection and issue-recording
callbacks so this module stays cycle-free.
"""

from dataclasses import dataclass, field, replace as dc_replace
from enum import StrEnum
from collections.abc import Callable
from typing import NamedTuple

from lawvm.core.branch_authority import BranchContext, branch_context_from_source
from lawvm.core.ir import (
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
    ProvisionVersion,
    ScopePredicate,
    require_exact_legal_address_projection,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.provenance import OperationSource
from lawvm.core.temporal import (
    FIXED_DATE_KIND,
    IMMEDIATE_KIND,
    PENDING_CONDITION_KIND,
    PENDING_DECREE_KIND,
    TemporalEvent,
    TemporalEventBindingMode,
    TemporalEventKind,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.core.timeline_results import TimelineIssue
from lawvm.core.timeline_selection import VersionSelectionResult
from lawvm.core.promotion_chain_carriers.execution_subject import (
    closed_address_projection,
)
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes

@dataclass(frozen=True, slots=True, match_args=False)
class TemporalOpOverrides:
    matched: bool = False
    effective: str = ""
    expires: str = ""
    applicability: tuple[ScopePredicate, ...] = ()
    unsupported_applicability_dimensions: tuple[str, ...] = ()
    has_contingent: bool = False


class TemporalSourceStampField(StrEnum):
    EFFECTIVE = "effective"
    EXPIRES = "expires"


class TemporalAuthorityField(StrEnum):
    """Resolved legal-state field owned by one temporal event family."""

    EFFECTIVE = "effective"
    EXPIRES = "expires"
    APPLICABILITY = "applicability"


class TemporalSourceStampAgreementDisposition(StrEnum):
    AGREES = "agrees"
    MISMATCH = "mismatch"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalSourceStamp:
    """Source timing/provenance carried for comparison, never execution authority."""

    statute_id: str
    enacted: str
    effective: str
    expires: str
    branch_context: BranchContext

    def __post_init__(self) -> None:
        if not isinstance(self.branch_context, BranchContext):
            raise TypeError(
                "TemporalSourceStamp.branch_context must be BranchContext"
            )


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalSelectedEventSource:
    event_id: str
    source_stamp: TemporalSourceStamp | None

    def __post_init__(self) -> None:
        if not self.event_id:
            raise ValueError(
                "TemporalSelectedEventSource.event_id must be non-empty"
            )
        if self.source_stamp is not None and not isinstance(
            self.source_stamp,
            TemporalSourceStamp,
        ):
            raise TypeError(
                "TemporalSelectedEventSource.source_stamp must be "
                "TemporalSourceStamp or None"
            )


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalSourceStampAgreement:
    """Compare the op's source timing stamp to the selected event resolution.

    This is evidence only; the selected typed-event resolution owns execution
    time even when the source stamp happens to agree.
    """

    disposition: TemporalSourceStampAgreementDisposition
    compared_fields: tuple[TemporalSourceStampField, ...] = ()
    mismatched_fields: tuple[TemporalSourceStampField, ...] = ()

    def __post_init__(self) -> None:
        compared = tuple(self.compared_fields)
        mismatched = tuple(self.mismatched_fields)
        object.__setattr__(self, "compared_fields", compared)
        object.__setattr__(self, "mismatched_fields", mismatched)
        if any(field not in compared for field in mismatched):
            raise ValueError(
                "TemporalSourceStampAgreement.mismatched_fields must be "
                "a subset of compared_fields"
            )
        if (
            self.disposition is TemporalSourceStampAgreementDisposition.MISMATCH
        ) != bool(mismatched):
            raise ValueError(
                "TemporalSourceStampAgreement mismatch disposition must agree "
                "with mismatched_fields"
            )
        if (
            self.disposition is TemporalSourceStampAgreementDisposition.AGREES
            and not compared
        ):
            raise ValueError(
                "TemporalSourceStampAgreement AGREES requires a compared field"
            )


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalOperationSelectorKey:
    source_statute: str
    operation_id: str


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalOperationIdentity:
    selector_key: TemporalOperationSelectorKey
    sequence: int
    target: LegalAddress


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalOperationSelectionInput:
    """One operation plus migration-aware touched addresses resolved by its caller."""

    operation: LegalOperation
    touched_addresses: tuple[LegalAddress, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.operation, LegalOperation):
            raise TypeError(
                "TemporalOperationSelectionInput.operation must be LegalOperation"
            )
        object.__setattr__(self, "touched_addresses", tuple(self.touched_addresses))
        if not self.touched_addresses:
            raise ValueError(
                "TemporalOperationSelectionInput.touched_addresses must be non-empty"
            )
        if any(
            not isinstance(address, LegalAddress)
            for address in self.touched_addresses
        ):
            raise TypeError(
                "TemporalOperationSelectionInput.touched_addresses must contain "
                "LegalAddress records"
            )


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalEventSupersession:
    """One exact event's witnessed displacement of grouped authority."""

    authority_field: TemporalAuthorityField
    exact_event_id: str
    superseded_group_event_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "superseded_group_event_ids",
            tuple(sorted(self.superseded_group_event_ids)),
        )
        if not self.exact_event_id:
            raise ValueError(
                "TemporalEventSupersession.exact_event_id must be non-empty"
            )
        if not self.superseded_group_event_ids:
            raise ValueError(
                "TemporalEventSupersession requires superseded group events"
            )


class _TemporalEventSupersessionSortKey(NamedTuple):
    """Named deterministic ordering key for supersession rows."""

    authority_field: str
    exact_event_id: str
    superseded_group_event_ids: tuple[str, ...]


def _temporal_event_supersession_sort_key(
    supersession: TemporalEventSupersession,
) -> _TemporalEventSupersessionSortKey:
    return _TemporalEventSupersessionSortKey(
        authority_field=supersession.authority_field.value,
        exact_event_id=supersession.exact_event_id,
        superseded_group_event_ids=supersession.superseded_group_event_ids,
    )


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalOperationSelectionRow:
    """Total temporal-event selection account for one executable operation."""

    selection_input: TemporalOperationSelectionInput
    identity: TemporalOperationIdentity
    selected_events: tuple[TemporalEvent, ...]
    claimed_event_ids: tuple[str, ...]
    invalid_event_ids: tuple[str, ...]
    superseded_event_ids: tuple[str, ...]
    supersessions: tuple[TemporalEventSupersession, ...]
    conflicting_fields: tuple[TemporalAuthorityField, ...]
    conflicting_kinds: tuple[TemporalEventKind, ...]
    resolution: TemporalOpOverrides
    operation_source_stamp: TemporalSourceStamp | None
    selected_event_sources: tuple[TemporalSelectedEventSource, ...]
    source_stamp_agreement: TemporalSourceStampAgreement

    def __post_init__(self) -> None:
        selected_event_ids = self.selected_event_ids
        claimed_event_ids = tuple(self.claimed_event_ids)
        invalid_event_ids = tuple(self.invalid_event_ids)
        superseded_event_ids = tuple(self.superseded_event_ids)
        for field_name, values in (
            ("selected_event_ids", selected_event_ids),
            ("claimed_event_ids", claimed_event_ids),
            ("invalid_event_ids", invalid_event_ids),
            ("superseded_event_ids", superseded_event_ids),
        ):
            if len(values) != len(set(values)):
                raise ValueError(
                    "TemporalOperationSelectionRow "
                    f"{field_name} must not contain duplicate event IDs"
                )
        if tuple(
            source.event_id for source in self.selected_event_sources
        ) != selected_event_ids:
            raise ValueError(
                "TemporalOperationSelectionRow selected_event_sources must "
                "provide exactly one source witness for each selected event "
                "in selected-event order"
            )
        selected_ids = set(selected_event_ids)
        claimed_ids = set(claimed_event_ids)
        conflicted_ids = set(invalid_event_ids)
        superseded_ids = set(superseded_event_ids)
        dispositions = (selected_ids, conflicted_ids, superseded_ids)
        if any(
            left.intersection(right)
            for index, left in enumerate(dispositions)
            for right in dispositions[index + 1 :]
        ):
            raise ValueError(
                "TemporalOperationSelectionRow claim dispositions must be disjoint"
            )
        if selected_ids | conflicted_ids | superseded_ids != claimed_ids:
            raise ValueError(
                "TemporalOperationSelectionRow claim dispositions must account "
                "for every claimed event"
            )
        witnessed_superseded_ids = {
            event_id
            for supersession in self.supersessions
            for event_id in supersession.superseded_group_event_ids
        }
        witnessed_superseded_sequence = tuple(
            event_id
            for supersession in self.supersessions
            for event_id in supersession.superseded_group_event_ids
        )
        exact_event_sequence = tuple(
            supersession.exact_event_id for supersession in self.supersessions
        )
        if len(witnessed_superseded_sequence) != len(
            set(witnessed_superseded_sequence)
        ):
            raise ValueError(
                "TemporalOperationSelectionRow supersession witnesses must "
                "not cite one superseded event more than once"
            )
        if len(exact_event_sequence) != len(set(exact_event_sequence)):
            raise ValueError(
                "TemporalOperationSelectionRow supersessions must not cite "
                "one exact event more than once"
            )
        if witnessed_superseded_ids != superseded_ids:
            raise ValueError(
                "TemporalOperationSelectionRow supersession witnesses must "
                "account for every superseded event"
            )
        if any(
            supersession.exact_event_id not in claimed_ids
            or supersession.exact_event_id in superseded_ids
            for supersession in self.supersessions
        ):
            raise ValueError(
                "TemporalOperationSelectionRow supersession witness must cite "
                "a non-superseded claimed exact event"
            )
        if bool(self.conflicting_fields) != bool(self.conflicting_kinds):
            raise ValueError(
                "TemporalOperationSelectionRow conflict fields and kinds must "
                "both be empty or both be populated"
            )

    @property
    def operation(self) -> LegalOperation:
        return self.selection_input.operation

    @property
    def touched_addresses(self) -> tuple[LegalAddress, ...]:
        return self.selection_input.touched_addresses

    @property
    def selected_event_ids(self) -> tuple[str, ...]:
        return tuple(event.event_id for event in self.selected_events)


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalStandaloneEvent:
    execution_date: str
    event_id: str
    event: TemporalEvent = field(compare=False)


def _temporal_standalone_event_sort_key(
    standalone: TemporalStandaloneEvent,
) -> tuple[str, str]:
    return (standalone.execution_date, standalone.event_id)


@dataclass(frozen=True, slots=True, match_args=False)
class TemporalEventSelectionAccount:
    """Closed selection account consumed by timeline compilation and admissions."""

    operation_inputs: tuple[TemporalOperationSelectionInput, ...]
    input_events: tuple[TemporalEvent, ...]
    unique_events: tuple[TemporalEvent, ...]
    operation_rows: tuple[TemporalOperationSelectionRow, ...]
    standalone_events: tuple[TemporalStandaloneEvent, ...]
    identity_diagnostics: tuple[TimelineIssue, ...]
    selection_diagnostics: tuple[TimelineIssue, ...]
    duplicate_event_ids: tuple[str, ...]
    duplicate_operation_selector_keys: tuple[
        TemporalOperationSelectorKey,
        ...,
    ]
    unaddressable_operation_identities: tuple[
        TemporalOperationIdentity,
        ...,
    ]
    selected_event_ids: tuple[str, ...]
    claimed_event_ids: tuple[str, ...]
    invalid_event_ids: tuple[str, ...]

    @property
    def diagnostics(self) -> tuple[TimelineIssue, ...]:
        return (*self.identity_diagnostics, *self.selection_diagnostics)

    def __post_init__(self) -> None:
        # Account-level invalid IDs are globally unusable (duplicate identity,
        # invalid selector, or unmatched operation-group binding). A temporal
        # event can conflict for one operation while remaining valid for
        # another operation selected by the same broad group; those claims
        # live only on TemporalOperationSelectionRow.invalid_event_ids.
        unmatched_rows = list(self.operation_rows)
        for operation_input in self.operation_inputs:
            for index, row in enumerate(unmatched_rows):
                if row.selection_input == operation_input:
                    unmatched_rows.pop(index)
                    break
            else:
                raise ValueError(
                    "TemporalEventSelectionAccount must contain exactly one "
                    "row for every operation input"
                )
        if unmatched_rows:
            raise ValueError(
                "TemporalEventSelectionAccount contains a row without an "
                "operation input"
            )
        if any(
            row.identity != _operation_identity(row.operation)
            for row in self.operation_rows
        ):
            raise ValueError(
                "TemporalEventSelectionAccount row identity must be derived "
                "from its operation"
            )
        selector_key_counts: dict[TemporalOperationSelectorKey, int] = {}
        for operation_input in self.operation_inputs:
            selector_key = _operation_selector_key(operation_input.operation)
            if selector_key in selector_key_counts:
                selector_key_counts[selector_key] += 1
            else:
                selector_key_counts[selector_key] = 1
        expected_duplicate_keys = tuple(
            sorted(
                (
                    key
                    for key, count in selector_key_counts.items()
                    if count > 1
                ),
                key=lambda key: (key.source_statute, key.operation_id),
            )
        )
        if self.duplicate_operation_selector_keys != expected_duplicate_keys:
            raise ValueError(
                "TemporalEventSelectionAccount duplicate operation selector "
                "keys do not match its operation inputs"
            )
        expected_unaddressable = tuple(
            sorted(
                (
                    _operation_identity(operation_input.operation)
                    for operation_input in self.operation_inputs
                    if not _operation_selector_key(
                        operation_input.operation
                    ).source_statute.strip()
                    or not _operation_selector_key(
                        operation_input.operation
                    ).operation_id.strip()
                ),
                key=lambda identity: (
                    identity.selector_key.source_statute,
                    identity.selector_key.operation_id,
                    identity.sequence,
                    legal_address_identity_token(identity.target),
                ),
            )
        )
        if self.unaddressable_operation_identities != expected_unaddressable:
            raise ValueError(
                "TemporalEventSelectionAccount unaddressable operation "
                "identities do not match its operation inputs"
            )
        input_event_id_counts: dict[str, int] = {}
        for event in self.input_events:
            input_event_id_counts[event.event_id] = (
                (input_event_id_counts[event.event_id]
                 if event.event_id in input_event_id_counts else 0)
                + 1
            )
        expected_duplicate_event_ids = tuple(
            sorted(
                event_id
                for event_id, count in input_event_id_counts.items()
                if count > 1
            )
        )
        if self.duplicate_event_ids != expected_duplicate_event_ids:
            raise ValueError(
                "TemporalEventSelectionAccount duplicate event IDs do not "
                "match its input events"
            )
        unique_event_ids = tuple(event.event_id for event in self.unique_events)
        if len(unique_event_ids) != len(set(unique_event_ids)):
            raise ValueError(
                "TemporalEventSelectionAccount unique_events must contain "
                "each event identity at most once"
            )
        expected_unique_event_ids = {
            event_id
            for event_id, count in input_event_id_counts.items()
            if count == 1
        }
        if set(unique_event_ids) != expected_unique_event_ids:
            raise ValueError(
                "TemporalEventSelectionAccount unique_events must contain "
                "exactly the non-duplicate input event identities"
            )
        expected_unique_events = {
            event.event_id: event
            for event in self.input_events
            if input_event_id_counts[event.event_id] == 1
        }
        actual_unique_events = {
            event.event_id: event for event in self.unique_events
        }
        if actual_unique_events != expected_unique_events:
            raise ValueError(
                "TemporalEventSelectionAccount unique_events must preserve "
                "the exact non-duplicate input event records"
            )
        for field_name, values in (
            ("selected_event_ids", self.selected_event_ids),
            ("claimed_event_ids", self.claimed_event_ids),
            ("invalid_event_ids", self.invalid_event_ids),
        ):
            if len(values) != len(set(values)):
                raise ValueError(
                    "TemporalEventSelectionAccount "
                    f"{field_name} must not contain duplicate event IDs"
                )
        selected_ids = set(self.selected_event_ids)
        claimed_ids = set(self.claimed_event_ids)
        invalid_ids = set(self.invalid_event_ids)
        standalone_ids = {
            standalone.event_id for standalone in self.standalone_events
        }
        if not selected_ids.issubset(claimed_ids):
            raise ValueError(
                "TemporalEventSelectionAccount selected events must be claimed"
            )
        if selected_ids.intersection(invalid_ids):
            raise ValueError(
                "TemporalEventSelectionAccount event cannot be selected and invalid"
            )
        if claimed_ids.intersection(invalid_ids):
            raise ValueError(
                "TemporalEventSelectionAccount event cannot be claimed and "
                "globally invalid"
            )
        unique_event_by_id = {
            event.event_id: event for event in self.unique_events
        }
        if any(
            standalone.event_id != standalone.event.event_id
            or standalone.event_id not in unique_event_by_id
            or unique_event_by_id[standalone.event_id] != standalone.event
            for standalone in self.standalone_events
        ):
            raise ValueError(
                "TemporalEventSelectionAccount standalone events must cite "
                "their matching unique input event"
            )
        if standalone_ids.intersection(
            selected_ids | claimed_ids | invalid_ids
        ):
            raise ValueError(
                "TemporalEventSelectionAccount standalone events must be disjoint "
                "from selected, claimed, and invalid events"
            )
        accounted_ids = selected_ids | claimed_ids | invalid_ids | standalone_ids
        input_ids = {event.event_id for event in self.input_events}
        if accounted_ids != input_ids:
            raise ValueError(
                "TemporalEventSelectionAccount must account for every input event ID"
            )


class _TemporalDuplicateWitnessSortKey(NamedTuple):
    source_statute: str
    kind: str
    execution_date: str
    group_id: str
    target_statute: str
    exact_addresses: tuple[str, ...]
    address_prefixes: tuple[str, ...]


class _TemporalConflictWitnessSortKey(NamedTuple):
    event_id: str
    source_statute: str
    kind: str
    execution_date: str


IssueRecorder = Callable[..., None]
LatestEligibleVersionPicker = Callable[[ProvisionTimeline, str], VersionSelectionResult]
LatestSubstantiveVersionPicker = Callable[[ProvisionTimeline, str], VersionSelectionResult]


def matches_prefix(address: LegalAddress, prefix: LegalAddress) -> bool:
    return address.has_prefix(prefix)


def matches_scope_addresses(
    scope: TemporalScope,
    addresses: tuple[LegalAddress, ...],
    _validate_address: Callable[[LegalAddress], LegalAddress] = (
        require_exact_legal_address_projection
    ),
    _project_address: Callable[[LegalAddress | None], JsonValue] = (
        closed_address_projection
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> bool:
    scope_addresses = scope.exact_addresses + scope.address_prefixes
    for address in scope_addresses + addresses:
        _validate_address(address)
    address_roots = {
        _canonical_bytes(_project_address(address)) for address in addresses
    }
    if scope.exact_addresses:
        if any(
            _canonical_bytes(_project_address(address)) in address_roots
            for address in scope.exact_addresses
        ):
            pass
        elif scope.include_future_descendants and any(
            matches_prefix(address, exact)
            for address in addresses
            for exact in scope.exact_addresses
        ):
            pass
        else:
            return False
    if scope.address_prefixes and not any(
        matches_prefix(address, prefix)
        for address in addresses
        for prefix in scope.address_prefixes
    ):
        return False
    return True


def matches_temporal_scope(
    scope: TemporalScope,
    *,
    target_statute: str,
    addresses: tuple[LegalAddress, ...],
) -> bool:
    if target_statute and scope.target_statute and scope.target_statute != target_statute:
        return False
    return matches_scope_addresses(scope, addresses)


def matching_temporal_events_for_op(
    op: LegalOperation,
    temporal_events: tuple[TemporalEvent, ...],
    *,
    target_statute: str = "",
    touched_addresses: tuple[LegalAddress, ...] | None = None,
) -> tuple[TemporalEvent, ...]:
    if not temporal_events:
        return ()
    if touched_addresses is None:
        touched = [op.target]
        if op.destination is not None and op.destination not in touched:
            touched.append(op.destination)
        touched_addresses = tuple(touched)
    return tuple(
        event
        for event in temporal_events
        if _temporal_event_selects_operation(event, op)
        and matches_temporal_scope(
            event.scope,
            target_statute=target_statute,
            addresses=touched_addresses,
        )
    )


def _temporal_event_selects_operation(
    event: TemporalEvent,
    op: LegalOperation,
) -> bool:
    if event.binding_mode is TemporalEventBindingMode.EXACT_OPERATION:
        selector = event.target_operation
        if selector is None:
            raise ValueError(
                "exact-operation TemporalEvent lost its target_operation"
            )
        return _operation_matches_selector(op, selector)
    if event.binding_mode is TemporalEventBindingMode.OPERATION_GROUP:
        return bool(op.group_id and event.group_id == op.group_id)
    return False


def _operation_matches_selector(
    op: LegalOperation,
    selector: TemporalOperationSelector,
) -> bool:
    source_statute = op.source.statute_id if op.source is not None else ""
    return (
        op.op_id == selector.operation_id
        and source_statute == selector.source_statute
    )


def temporal_overrides_for_op(
    op: LegalOperation,
    temporal_events: tuple[TemporalEvent, ...],
    *,
    target_statute: str = "",
    touched_addresses: tuple[LegalAddress, ...] | None = None,
) -> TemporalOpOverrides:
    """Derive additive temporal overrides for one op from matching TemporalEvents."""
    matches = matching_temporal_events_for_op(
        op,
        temporal_events,
        target_statute=target_statute,
        touched_addresses=touched_addresses,
    )
    return _temporal_overrides_from_matches(matches)


def _temporal_overrides_from_matches(
    matches: tuple[TemporalEvent, ...],
) -> TemporalOpOverrides:
    if not matches:
        return TemporalOpOverrides()

    effective_candidates: list[str] = []
    expiry_candidates: list[str] = []
    contingent = False
    applicability_preds: list[ScopePredicate] = []
    unsupported_applicability_dimensions: set[str] = set()
    for event in matches:
        rule = event.activation_rule
        if event.kind in {"commence", "revive"}:
            if event.effective:
                effective_candidates.append(event.effective)
                continue
            if rule is not None:
                if rule.kind == FIXED_DATE_KIND and rule.effective_date:
                    effective_candidates.append(rule.effective_date)
                elif rule.kind == IMMEDIATE_KIND and rule.effective_date:
                    effective_candidates.append(rule.effective_date)
                elif rule.kind in {PENDING_DECREE_KIND, PENDING_CONDITION_KIND}:
                    contingent = True
            continue
        if event.kind in {"expire", "suspend"} and event.expires:
            expiry_candidates.append(event.expires)
            continue
        if rule is not None and rule.kind in {PENDING_DECREE_KIND, PENDING_CONDITION_KIND}:
            contingent = True
        if event.kind == "set_applicability" and event.scope.predicates:
            for predicate in event.scope.predicates:
                if predicate.dimension == "territory":
                    applicability_preds.append(predicate)
                else:
                    unsupported_applicability_dimensions.add(predicate.dimension)
    return TemporalOpOverrides(
        matched=True,
        effective=min(effective_candidates) if effective_candidates else "",
        expires=min(expiry_candidates) if expiry_candidates else "",
        applicability=tuple(applicability_preds),
        unsupported_applicability_dimensions=tuple(sorted(unsupported_applicability_dimensions)),
        has_contingent=contingent,
    )


def op_sort_date(
    op: LegalOperation,
    temporal_events: tuple[TemporalEvent, ...],
    *,
    target_statute: str = "",
    touched_addresses: tuple[LegalAddress, ...] | None = None,
) -> str:
    """Best chronological key for one op using explicit temporal carriers."""
    overrides = temporal_overrides_for_op(
        op,
        temporal_events,
        target_statute=target_statute,
        touched_addresses=touched_addresses,
    )
    return overrides.effective


def temporal_event_execution_date(event: TemporalEvent) -> str:
    if event.kind in {"expire", "suspend"}:
        return event.expires
    if event.effective:
        return event.effective
    if event.activation_rule is not None and event.activation_rule.kind == FIXED_DATE_KIND:
        return event.activation_rule.effective_date
    return ""


def _temporal_authority_field(
    event: TemporalEvent,
) -> TemporalAuthorityField:
    if event.kind in {"commence", "revive"}:
        return TemporalAuthorityField.EFFECTIVE
    if event.kind in {"expire", "suspend"}:
        return TemporalAuthorityField.EXPIRES
    return TemporalAuthorityField.APPLICABILITY


def _operation_selector_key(
    operation: LegalOperation,
) -> TemporalOperationSelectorKey:
    return TemporalOperationSelectorKey(
        source_statute=(
            operation.source.statute_id if operation.source is not None else ""
        ),
        operation_id=operation.op_id,
    )


def _operation_identity(
    operation: LegalOperation,
) -> TemporalOperationIdentity:
    return TemporalOperationIdentity(
        selector_key=_operation_selector_key(operation),
        sequence=operation.sequence,
        target=operation.target,
    )


def _source_stamp(source: OperationSource | None) -> TemporalSourceStamp | None:
    if source is None:
        return None
    return TemporalSourceStamp(
        statute_id=source.statute_id,
        enacted=source.enacted,
        effective=source.effective,
        expires=source.expires,
        branch_context=branch_context_from_source(source),
    )


def _source_stamp_agreement(
    source_stamp: TemporalSourceStamp | None,
    resolution: TemporalOpOverrides,
    selected_events: tuple[TemporalEvent, ...],
) -> TemporalSourceStampAgreement:
    if source_stamp is None or not resolution.matched:
        return TemporalSourceStampAgreement(
            disposition=TemporalSourceStampAgreementDisposition.INSUFFICIENT,
        )

    compared_fields: list[TemporalSourceStampField] = []
    mismatched_fields: list[TemporalSourceStampField] = []
    selected_authority_fields = {
        _temporal_authority_field(event) for event in selected_events
    }
    if TemporalAuthorityField.EFFECTIVE in selected_authority_fields:
        compared_fields.append(TemporalSourceStampField.EFFECTIVE)
        if source_stamp.effective != resolution.effective:
            mismatched_fields.append(TemporalSourceStampField.EFFECTIVE)
    if TemporalAuthorityField.EXPIRES in selected_authority_fields:
        compared_fields.append(TemporalSourceStampField.EXPIRES)
        if source_stamp.expires != resolution.expires:
            mismatched_fields.append(TemporalSourceStampField.EXPIRES)

    if mismatched_fields:
        disposition = TemporalSourceStampAgreementDisposition.MISMATCH
    elif compared_fields:
        disposition = TemporalSourceStampAgreementDisposition.AGREES
    else:
        disposition = TemporalSourceStampAgreementDisposition.INSUFFICIENT
    return TemporalSourceStampAgreement(
        disposition=disposition,
        compared_fields=tuple(compared_fields),
        mismatched_fields=tuple(mismatched_fields),
    )


def _duplicate_witness_sort_key(
    event: TemporalEvent,
) -> _TemporalDuplicateWitnessSortKey:
    return _TemporalDuplicateWitnessSortKey(
        source_statute=event.source.statute_id if event.source is not None else "",
        kind=event.kind,
        execution_date=temporal_event_execution_date(event),
        group_id=event.group_id or "",
        target_statute=event.scope.target_statute,
        exact_addresses=tuple(
            legal_address_identity_token(address)
            for address in event.scope.exact_addresses
        ),
        address_prefixes=tuple(
            legal_address_identity_token(address)
            for address in event.scope.address_prefixes
        ),
    )


def _conflict_witness_sort_key(
    event: TemporalEvent,
) -> _TemporalConflictWitnessSortKey:
    return _TemporalConflictWitnessSortKey(
        event_id=event.event_id,
        source_statute=event.source.statute_id if event.source is not None else "",
        kind=event.kind,
        execution_date=temporal_event_execution_date(event),
    )


def _dedupe_events_by_id(
    events: tuple[TemporalEvent, ...],
) -> tuple[TemporalEvent, ...]:
    unique: list[TemporalEvent] = []
    seen_ids: set[str] = set()
    for event in events:
        if event.event_id in seen_ids:
            continue
        seen_ids.add(event.event_id)
        unique.append(event)
    return tuple(sorted(unique, key=_conflict_witness_sort_key))


def build_temporal_event_selection_account(
    operation_inputs: tuple[TemporalOperationSelectionInput, ...],
    temporal_events: tuple[TemporalEvent, ...],
    *,
    target_statute: str,
) -> TemporalEventSelectionAccount:
    """Select typed temporal events once and account for every operation/event.

    The caller supplies already-resolved touched addresses, keeping migration-
    aware address resolution in ``compile_timelines``. Source-stamp comparison
    is evidence only: ``TemporalOpOverrides`` derived from selected typed events
    remains the sole execution-time result.
    """

    operation_inputs = tuple(operation_inputs)
    temporal_events = tuple(temporal_events)
    if any(
        not isinstance(item, TemporalOperationSelectionInput)
        for item in operation_inputs
    ):
        raise TypeError(
            "build_temporal_event_selection_account.operation_inputs must contain "
            "TemporalOperationSelectionInput records"
        )
    if any(not isinstance(event, TemporalEvent) for event in temporal_events):
        raise TypeError(
            "build_temporal_event_selection_account.temporal_events must contain "
            "TemporalEvent records"
        )

    event_id_counts: dict[str, int] = {}
    for event in temporal_events:
        event_id_counts[event.event_id] = (event_id_counts[event.event_id] if event.event_id in event_id_counts else 0) + 1
    duplicate_event_ids = tuple(
        sorted(
            event_id
            for event_id, count in event_id_counts.items()
            if count > 1
        )
    )
    duplicate_event_id_set = set(duplicate_event_ids)
    operation_selector_key_counts: dict[
        TemporalOperationSelectorKey,
        int,
    ] = {}
    for operation_input in operation_inputs:
        selector_key = _operation_selector_key(operation_input.operation)
        if selector_key in operation_selector_key_counts:
            operation_selector_key_counts[selector_key] += 1
        else:
            operation_selector_key_counts[selector_key] = 1
    duplicate_operation_selector_keys = tuple(
        sorted(
            (
                key
                for key, count in operation_selector_key_counts.items()
                if count > 1
            ),
            key=lambda key: (key.source_statute, key.operation_id),
        )
    )
    unaddressable_operation_identities = tuple(
        sorted(
            (
                _operation_identity(operation_input.operation)
                for operation_input in operation_inputs
                if not _operation_selector_key(
                    operation_input.operation
                ).source_statute.strip()
                or not _operation_selector_key(
                    operation_input.operation
                ).operation_id.strip()
            ),
            key=lambda identity: (
                identity.selector_key.source_statute,
                identity.selector_key.operation_id,
                identity.sequence,
                legal_address_identity_token(identity.target),
            ),
        )
    )
    identity_diagnostics: list[TimelineIssue] = []
    for event_id in duplicate_event_ids:
        witnesses = tuple(
            sorted(
                (
                    event
                    for event in temporal_events
                    if event.event_id == event_id
                ),
                key=_duplicate_witness_sort_key,
            )
        )
        witness_source_statutes = tuple(
            sorted(
                {
                    event.source.statute_id
                    for event in witnesses
                    if event.source is not None and event.source.statute_id
                }
            )
        )
        identity_diagnostics.append(
            TimelineIssue(
                kind="temporal_event_id_duplicate",
                message=(
                    "compile_timelines: temporal event identity was not unique "
                    f"(event_id={event_id!r}, count={len(witnesses)}); "
                    f"source_statutes={witness_source_statutes!r}; "
                    "all events with that identity were withheld"
                ),
                source_statute=(
                    witness_source_statutes[0]
                    if len(witness_source_statutes) == 1
                    else ""
                ),
                witness_event_ids=tuple(event.event_id for event in witnesses),
                witness_source_statutes=witness_source_statutes,
                witness_execution_dates=tuple(
                    temporal_event_execution_date(event) for event in witnesses
                ),
            )
        )

    for selector_key in duplicate_operation_selector_keys:
        witnesses = tuple(
            sorted(
                (
                    _operation_identity(operation_input.operation)
                    for operation_input in operation_inputs
                    if _operation_selector_key(operation_input.operation)
                    == selector_key
                ),
                key=lambda identity: (
                    identity.sequence,
                    legal_address_identity_token(identity.target),
                ),
            )
        )
        identity_diagnostics.append(
            TimelineIssue(
                kind="temporal_operation_identity_duplicate",
                message=(
                    "compile_timelines: temporal operation selector identity "
                    "was not unique "
                    f"(source_statute={selector_key.source_statute!r}, "
                    f"operation_id={selector_key.operation_id!r}, "
                    f"count={len(witnesses)}, "
                    "witnesses="
                    f"{tuple((item.sequence, legal_address_identity_token(item.target)) for item in witnesses)!r}); "
                    "exact temporal selectors for this identity are ambiguous "
                    "and will be withheld"
                ),
                source_statute=selector_key.source_statute,
            )
        )
    for identity in unaddressable_operation_identities:
        missing_fields = tuple(
            field_name
            for field_name, value in (
                (
                    "source_statute",
                    identity.selector_key.source_statute,
                ),
                ("operation_id", identity.selector_key.operation_id),
            )
            if not value.strip()
        )
        identity_diagnostics.append(
            TimelineIssue(
                kind="temporal_operation_identity_unaddressable",
                message=(
                    "compile_timelines: operation cannot be addressed by an "
                    "exact temporal selector "
                    f"(missing_fields={missing_fields!r}, "
                    "source_statute="
                    f"{identity.selector_key.source_statute!r}, "
                    f"operation_id={identity.selector_key.operation_id!r}, "
                    f"sequence={identity.sequence}, "
                    f"target={legal_address_identity_token(identity.target)!r}); "
                    "group-bound authority remains independently auditable"
                ),
                address=identity.target,
                source_statute=identity.selector_key.source_statute,
            )
        )

    unique_events = tuple(
        event
        for event in temporal_events
        if event.event_id not in duplicate_event_id_set
    )
    grouped_events: dict[str, list[TemporalEvent]] = {}
    operation_events: dict[
        TemporalOperationSelectorKey,
        list[TemporalEvent],
    ] = {}
    standalone_candidates: list[TemporalEvent] = []
    invalid_event_ids: set[str] = set(duplicate_event_ids)
    claimed_event_ids: set[str] = set()
    selection_diagnostics: list[TimelineIssue] = []

    for event in unique_events:
        if event.binding_mode is TemporalEventBindingMode.SCOPE_STANDALONE:
            standalone_candidates.append(event)
            continue
        if event.binding_mode is TemporalEventBindingMode.OPERATION_GROUP:
            if not event.group_id:
                raise ValueError(
                    "operation-group TemporalEvent lost its group_id"
                )
            grouped_events.setdefault(event.group_id, []).append(event)
            continue
        selector = event.target_operation
        if selector is None:
            raise ValueError(
                "exact-operation TemporalEvent lost its target_operation"
            )

        selector_key = TemporalOperationSelectorKey(
            source_statute=selector.source_statute,
            operation_id=selector.operation_id,
        )
        matching_inputs = tuple(
            item
            for item in operation_inputs
            if _operation_selector_key(item.operation) == selector_key
        )
        if len(matching_inputs) != 1:
            invalid_event_ids.add(event.event_id)
            issue_kind = (
                "temporal_operation_selector_unmatched"
                if not matching_inputs
                else "temporal_operation_selector_ambiguous"
            )
            selection_diagnostics.append(
                TimelineIssue(
                    kind=issue_kind,
                    message=(
                        "compile_timelines: exact temporal operation selector "
                        f"matched {len(matching_inputs)} operations "
                        f"(event_id={event.event_id!r}, "
                        f"source_statute={selector.source_statute!r}, "
                        f"operation_id={selector.operation_id!r}); "
                        "the temporal rewrite was withheld"
                    ),
                    source_statute=(
                        event.source.statute_id
                        if event.source is not None
                        else ""
                    ),
                )
            )
            continue

        selected_input = matching_inputs[0]
        selected_op = selected_input.operation
        if not matches_temporal_scope(
            event.scope,
            target_statute=target_statute,
            addresses=selected_input.touched_addresses,
        ):
            invalid_event_ids.add(event.event_id)
            selection_diagnostics.append(
                TimelineIssue(
                    kind="temporal_operation_selector_scope_mismatch",
                    message=(
                        "compile_timelines: exact temporal operation selector "
                        "matched one operation but its temporal scope excluded "
                        "that operation's touched addresses "
                        f"(event_id={event.event_id!r}, "
                        f"source_statute={selector.source_statute!r}, "
                        f"operation_id={selector.operation_id!r}); "
                        "the temporal rewrite was withheld"
                    ),
                    source_statute=selector.source_statute,
                )
            )
            continue
        if (
            selector.supersedes_group_id
            and selected_op.group_id != selector.supersedes_group_id
        ):
            invalid_event_ids.add(event.event_id)
            selection_diagnostics.append(
                TimelineIssue(
                    kind="temporal_operation_selector_supersession_mismatch",
                    message=(
                        "compile_timelines: exact temporal operation selector "
                        "claimed a grouped-event supersession that did not match "
                        "the selected operation "
                        f"(event_id={event.event_id!r}, "
                        f"claimed_group_id={selector.supersedes_group_id!r}, "
                        f"operation_group_id={selected_op.group_id!r}); "
                        "the temporal rewrite was withheld"
                    ),
                    source_statute=selector.source_statute,
                )
            )
            continue
        operation_events.setdefault(selector_key, []).append(event)

    operation_rows: list[TemporalOperationSelectionRow] = []
    selected_event_ids: set[str] = set()
    for selection_input in operation_inputs:
        selected_op = selection_input.operation
        selector_key = _operation_selector_key(selected_op)
        exact_events = tuple(
            operation_events[selector_key]
            if selector_key in operation_events
            else ()
        )
        grouped_for_op = tuple(
            event
            for event in (
                grouped_events[selected_op.group_id or ""]
                if (selected_op.group_id or "") in grouped_events
                else ()
            )
            if matches_temporal_scope(
                event.scope,
                target_statute=target_statute,
                addresses=selection_input.touched_addresses,
            )
        )
        row_claimed_ids = {
            event.event_id for event in (*grouped_for_op, *exact_events)
        }
        claimed_event_ids.update(row_claimed_ids)

        superseding_exact_events = tuple(
            event
            for event in exact_events
            if (
                event.target_operation is not None
                and event.target_operation.supersedes_group_id
                == selected_op.group_id
            )
        )
        explicitly_superseded_fields = {
            _temporal_authority_field(event)
            for event in superseding_exact_events
        }
        superseded_grouped = tuple(
            event
            for event in grouped_for_op
            if _temporal_authority_field(event)
            in explicitly_superseded_fields
        )
        superseded_event_ids = {
            event.event_id for event in superseded_grouped
        }
        supersessions = tuple(
            sorted(
                (
                    TemporalEventSupersession(
                        authority_field=_temporal_authority_field(exact_event),
                        exact_event_id=exact_event.event_id,
                        superseded_group_event_ids=tuple(
                            event.event_id
                            for event in superseded_grouped
                            if _temporal_authority_field(event)
                            is _temporal_authority_field(exact_event)
                        ),
                    )
                    for exact_event in superseding_exact_events
                    if any(
                        _temporal_authority_field(event)
                        is _temporal_authority_field(exact_event)
                        for event in superseded_grouped
                    )
                ),
                key=_temporal_event_supersession_sort_key,
            )
        )
        unsuperseded_grouped = tuple(
            event
            for event in grouped_for_op
            if event.event_id not in superseded_event_ids
        )
        candidates = (*unsuperseded_grouped, *exact_events)
        conflicting_fields = {
            authority_field
            for authority_field in {
                _temporal_authority_field(event) for event in candidates
            }
            if len(
                {
                    temporal_event_execution_date(event)
                    for event in candidates
                    if _temporal_authority_field(event) is authority_field
                }
            )
            > 1
        }
        conflicting_events = tuple(
            sorted(
                (
                    event
                    for event in candidates
                    if _temporal_authority_field(event) in conflicting_fields
                ),
                key=_conflict_witness_sort_key,
            )
        )
        conflicting_kinds = {event.kind for event in conflicting_events}
        row_invalid_event_ids = {
            event.event_id for event in conflicting_events
        }
        if conflicting_fields:
            issue_kind = (
                "temporal_operation_selector_conflict"
                if any(
                    event.binding_mode
                    is TemporalEventBindingMode.EXACT_OPERATION
                    for event in conflicting_events
                )
                else "temporal_group_event_conflict"
            )
            selection_diagnostics.append(
                TimelineIssue(
                    kind=issue_kind,
                    message=(
                        "compile_timelines: temporal events for one operation "
                        "carried incompatible execution dates for one "
                        "temporal authority field "
                        f"(source_statute={selector_key.source_statute!r}, "
                        f"operation_id={selector_key.operation_id!r}, "
                        f"target={legal_address_identity_token(selected_op.target)!r}, "
                        "event_ids="
                        f"{tuple(event.event_id for event in conflicting_events)!r}, "
                        "fields="
                        f"{tuple(sorted(conflicting_fields))!r}, "
                        f"kinds={tuple(sorted(conflicting_kinds))!r}); "
                        "all conflicting temporal rewrites were withheld"
                    ),
                    source_statute=selector_key.source_statute,
                    witness_event_ids=tuple(
                        event.event_id for event in conflicting_events
                    ),
                    witness_source_statutes=tuple(
                        event.source.statute_id
                        for event in conflicting_events
                        if event.source is not None and event.source.statute_id
                    ),
                    witness_execution_dates=tuple(
                        temporal_event_execution_date(event)
                        for event in conflicting_events
                    ),
                )
            )

        selected_events = _dedupe_events_by_id(
            tuple(
                event
                for event in candidates
                if _temporal_authority_field(event)
                not in conflicting_fields
            )
        )
        selected_event_ids.update(
            event.event_id for event in selected_events
        )
        resolution = _temporal_overrides_from_matches(selected_events)
        operation_source_stamp = _source_stamp(selected_op.source)
        selected_event_sources = tuple(
            TemporalSelectedEventSource(
                event_id=event.event_id,
                source_stamp=_source_stamp(event.source),
            )
            for event in selected_events
        )
        operation_rows.append(
            TemporalOperationSelectionRow(
                selection_input=selection_input,
                identity=_operation_identity(selected_op),
                selected_events=selected_events,
                claimed_event_ids=tuple(sorted(row_claimed_ids)),
                invalid_event_ids=tuple(sorted(row_invalid_event_ids)),
                superseded_event_ids=tuple(sorted(superseded_event_ids)),
                supersessions=supersessions,
                conflicting_fields=tuple(sorted(conflicting_fields)),
                conflicting_kinds=tuple(sorted(conflicting_kinds)),
                resolution=resolution,
                operation_source_stamp=operation_source_stamp,
                selected_event_sources=selected_event_sources,
                source_stamp_agreement=_source_stamp_agreement(
                    operation_source_stamp,
                    resolution,
                    selected_events,
                ),
            )
        )

    for event in sorted(
        (
            event
            for events in grouped_events.values()
            for event in events
            if event.event_id not in claimed_event_ids
        ),
        key=_conflict_witness_sort_key,
    ):
        invalid_event_ids.add(event.event_id)
        selection_diagnostics.append(
            TimelineIssue(
                kind="temporal_group_event_unmatched",
                message=(
                    "compile_timelines: operation-group temporal event matched "
                    "no operation within its declared scope "
                    f"(event_id={event.event_id!r}, "
                    f"group_id={event.group_id!r}, "
                    f"target_statute={event.scope.target_statute!r}); "
                    "the temporal event was withheld and was not widened to "
                    "scope-standalone execution"
                ),
                source_statute=(
                    event.source.statute_id
                    if event.source is not None
                    else ""
                ),
                witness_event_ids=(event.event_id,),
                witness_source_statutes=(
                    (event.source.statute_id,)
                    if event.source is not None and event.source.statute_id
                    else ()
                ),
                witness_execution_dates=(
                    temporal_event_execution_date(event),
                ),
            )
        )

    standalone_events = tuple(
        sorted(
            (
                TemporalStandaloneEvent(
                    execution_date=temporal_event_execution_date(event),
                    event_id=event.event_id,
                    event=event,
                )
                for event in standalone_candidates
            ),
            key=_temporal_standalone_event_sort_key,
        )
    )
    return TemporalEventSelectionAccount(
        operation_inputs=operation_inputs,
        input_events=temporal_events,
        unique_events=unique_events,
        operation_rows=tuple(operation_rows),
        standalone_events=standalone_events,
        identity_diagnostics=tuple(identity_diagnostics),
        selection_diagnostics=tuple(selection_diagnostics),
        duplicate_event_ids=duplicate_event_ids,
        duplicate_operation_selector_keys=duplicate_operation_selector_keys,
        unaddressable_operation_identities=(
            unaddressable_operation_identities
        ),
        selected_event_ids=tuple(sorted(selected_event_ids)),
        claimed_event_ids=tuple(sorted(claimed_event_ids)),
        invalid_event_ids=tuple(sorted(invalid_event_ids)),
    )


def scope_target_addresses_for_event(
    event: TemporalEvent,
    *,
    target_statute: str,
    timelines: dict[LegalAddress, ProvisionTimeline],
) -> tuple[LegalAddress, ...]:
    if target_statute and event.scope.target_statute and event.scope.target_statute != target_statute:
        return ()
    if not event.scope.exact_addresses and not event.scope.address_prefixes:
        return tuple(timelines.keys())
    return tuple(
        address
        for address in timelines
        if matches_scope_addresses(event.scope, (address,))
    )


def _cap_substantive_versions_at(
    timeline: ProvisionTimeline,
    event_date: str,
) -> tuple[ProvisionTimeline, int]:
    """End a scoped legal unit without allowing older background text to revive.

    Returns the (possibly new) timeline with the matching versions capped via
    ``dataclasses.replace`` along with the count of capped versions. When no
    version needed capping, the input timeline is returned unchanged so the
    caller may bind ``timelines[address]`` unconditionally.
    """
    capped = 0
    new_versions: list[ProvisionVersion] = []
    for version in timeline.versions:
        if version.content is None or version.effective > event_date:
            new_versions.append(version)
            continue
        if version.expires and version.expires <= event_date:
            new_versions.append(version)
            continue
        capped_version: ProvisionVersion = version
        new_versions.append(
            dc_replace(
                capped_version, expires=event_date, variant_kind="temporary"
            )
        )
        capped += 1
    if capped == 0:
        return timeline, 0
    capped_timeline: ProvisionTimeline = timeline
    return dc_replace(capped_timeline, versions=tuple(new_versions)), capped


def _record_standalone_selection_conflicts(
    selection: VersionSelectionResult,
    *,
    event: TemporalEvent,
    address: LegalAddress,
    issue_sink: list[TimelineIssue] | None,
    emit_warnings: bool,
    record_issue: IssueRecorder,
) -> bool:
    """Record and withhold a standalone event whose source state is ambiguous."""
    if not selection.precedence_conflicts:
        return False
    for conflict in selection.precedence_conflicts:
        if conflict.conflict_kind == "same_source_equal_rank":
            issue_kind = "equal_rank_same_source_selection_conflict"
            conflict_summary = "same-source equal-rank"
            source_statute = conflict.source_statutes[0]
        else:
            issue_kind = "cross_source_same_moment_selection_conflict"
            conflict_summary = "cross-source same-moment"
            source_statute = ""
        record_issue(
            issue_sink,
            kind=issue_kind,
            message=(
                f"compile_timelines: withholding standalone temporal event "
                f"{event.event_id!r} at {address}; its source state has "
                f"{conflict.candidate_count} {conflict_summary} candidates from "
                f"{conflict.source_statutes!r} at sequences "
                f"{conflict.operation_sequences!r}, with no precedence proof"
            ),
            address=address,
            source_statute=source_statute,
            witness_event_ids=(event.event_id,),
            witness_source_statutes=conflict.source_statutes,
            witness_execution_dates=(conflict.effective, conflict.enacted),
            emit_warnings=emit_warnings,
        )
    return True


def apply_standalone_temporal_event(
    event: TemporalEvent,
    timelines: dict[LegalAddress, ProvisionTimeline],
    *,
    target_statute: str,
    issue_sink: list[TimelineIssue] | None,
    emit_warnings: bool,
    record_issue: IssueRecorder,
    latest_eligible_version_without_scope: LatestEligibleVersionPicker,
    latest_substantive_version_at_or_before: LatestSubstantiveVersionPicker,
) -> None:
    event_date = temporal_event_execution_date(event)
    target_addresses = scope_target_addresses_for_event(
        event,
        target_statute=target_statute,
        timelines=timelines,
    )
    if not target_addresses:
        record_issue(
            issue_sink,
            kind="temporal_event_not_matched",
            message=(
                "compile_timelines: standalone TemporalEvent did not match any "
                f"timeline address (event_id={event.event_id!r}, kind={event.kind!r})"
            ),
            source_statute=event.source.statute_id if event.source else "",
            emit_warnings=emit_warnings,
        )
        return
    if event.kind == "set_applicability":
        if not event_date:
            record_issue(
                issue_sink,
                kind="missing_operation_date",
                message=(
                    "compile_timelines: skipping standalone set_applicability "
                    f"event {event.event_id!r} — no explicit effective date available"
                ),
                source_statute=event.source.statute_id if event.source else "",
                emit_warnings=emit_warnings,
            )
            return
        supported_preds = tuple(pred for pred in event.scope.predicates if pred.dimension == "territory")
        unsupported_dims = tuple(
            sorted({pred.dimension for pred in event.scope.predicates if pred.dimension != "territory"})
        )
        if unsupported_dims:
            record_issue(
                issue_sink,
                kind="unsupported_applicability_dimension",
                message=(
                    "compile_timelines: ignoring unsupported standalone applicability "
                    f"predicates {unsupported_dims!r} for event_id={event.event_id!r}; "
                    "only territory applicability is executable in core"
                ),
                source_statute=event.source.statute_id if event.source else "",
                emit_warnings=emit_warnings,
            )
        if not supported_preds:
            return
        for address in target_addresses:
            timeline = timelines[address]
            active_selection = latest_eligible_version_without_scope(timeline, event_date)
            if _record_standalone_selection_conflicts(
                active_selection,
                event=event,
                address=address,
                issue_sink=issue_sink,
                emit_warnings=emit_warnings,
                record_issue=record_issue,
            ):
                continue
            active = active_selection.version
            if active is None or active.content is None:
                record_issue(
                    issue_sink,
                    kind="temporal_event_not_matched",
                    message=(
                        "compile_timelines: standalone set_applicability event "
                        f"{event.event_id!r} found no active content for {address}"
                    ),
                    address=address,
                    source_statute=event.source.statute_id if event.source else "",
                    emit_warnings=emit_warnings,
                )
                continue
            if active.expires and active.expires == event_date:
                record_issue(
                    issue_sink,
                    kind="empty_same_day_interval",
                    message=(
                        "compile_timelines: standalone set_applicability event would "
                        f"carry an empty same-day interval at {event_date}"
                    ),
                    address=address,
                    source_statute=event.source.statute_id if event.source else "",
                    emit_warnings=emit_warnings,
                )
            appended_version = ProvisionVersion(
                effective=event_date,
                enacted=active.enacted,
                expires=active.expires,
                variant_kind=active.variant_kind,
                content=active.content,
                source=event.source,
                applicability=list(supported_preds),
                content_hash=irnode_content_hash(active.content),
            )
            event_timeline: ProvisionTimeline = timeline
            timelines[address] = dc_replace(
                event_timeline,
                versions=(*event_timeline.versions, appended_version),
            )
        return
    if not event_date:
        record_issue(
            issue_sink,
            kind="missing_operation_date",
            message=(
                "compile_timelines: skipping standalone TemporalEvent "
                f"{event.event_id!r} — no explicit executable date available"
            ),
            source_statute=event.source.statute_id if event.source else "",
            emit_warnings=emit_warnings,
        )
        return
    for address in target_addresses:
        timeline = timelines[address]
        if event.kind in {"expire", "suspend"}:
            active_selection = latest_eligible_version_without_scope(timeline, event_date)
            if _record_standalone_selection_conflicts(
                active_selection,
                event=event,
                address=address,
                issue_sink=issue_sink,
                emit_warnings=emit_warnings,
                record_issue=record_issue,
            ):
                continue
            active = active_selection.version
            if active is None or active.content is None:
                record_issue(
                    issue_sink,
                    kind="temporal_event_not_matched",
                    message=(
                        "compile_timelines: standalone temporal end event "
                        f"{event.event_id!r} found no active content for {address}"
                    ),
                    address=address,
                    source_statute=event.source.statute_id if event.source else "",
                    emit_warnings=emit_warnings,
                )
                continue
            if active.effective == event_date:
                record_issue(
                    issue_sink,
                    kind="empty_same_day_interval",
                    message=(
                        "compile_timelines: standalone temporal end event creates "
                        f"an empty same-day interval at {event_date}"
                    ),
                    address=address,
                    source_statute=event.source.statute_id if event.source else "",
                    emit_warnings=emit_warnings,
                )
            timelines[address], _capped = _cap_substantive_versions_at(timeline, event_date)
            continue
        if event.kind in {"commence", "revive"}:
            active_selection = latest_eligible_version_without_scope(timeline, event_date)
            if _record_standalone_selection_conflicts(
                active_selection,
                event=event,
                address=address,
                issue_sink=issue_sink,
                emit_warnings=emit_warnings,
                record_issue=record_issue,
            ):
                continue
            active = active_selection.version
            if active is not None and active.content is not None:
                continue
            if event.kind == "commence" and any(
                version.content is not None
                and version.effective < event_date
                and version.expires == event_date
                for version in timeline.versions
            ):
                record_issue(
                    issue_sink,
                    kind="empty_same_day_interval",
                    message=(
                        "compile_timelines: standalone temporal commence event "
                        f"{event.event_id!r} would revive content ended at the same "
                        f"boundary {event_date}"
                    ),
                    address=address,
                    source_statute=event.source.statute_id if event.source else "",
                    emit_warnings=emit_warnings,
                )
                continue
            source_selection = latest_substantive_version_at_or_before(timeline, event_date)
            if _record_standalone_selection_conflicts(
                source_selection,
                event=event,
                address=address,
                issue_sink=issue_sink,
                emit_warnings=emit_warnings,
                record_issue=record_issue,
            ):
                continue
            source_version = source_selection.version
            if source_version is None or source_version.content is None:
                record_issue(
                    issue_sink,
                    kind="temporal_event_not_matched",
                    message=(
                        "compile_timelines: standalone temporal start event "
                        f"{event.event_id!r} found no prior substantive content for {address}"
                    ),
                    address=address,
                    source_statute=event.source.statute_id if event.source else "",
                    emit_warnings=emit_warnings,
                )
                continue
            appended_version = ProvisionVersion(
                effective=event_date,
                enacted=event.source.enacted if event.source and event.source.enacted else source_version.enacted,
                content=source_version.content,
                source=event.source,
                applicability=list(source_version.applicability),
                content_hash=irnode_content_hash(source_version.content),
            )
            event_timeline: ProvisionTimeline = timeline
            timelines[address] = dc_replace(
                event_timeline,
                versions=(*event_timeline.versions, appended_version),
            )
