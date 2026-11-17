"""Versioned selected-cut materialization with address-only vacancies.

This module leaves the V1 selected-cut path unchanged. It consumes the same
checked base, verified history, cut, and snapshot relations, but admits a
``LocusOutcome.VACANT`` only when the cut's exact repeal version has one
matching compile-owned ``TimelineAbsenceWriteBinding``.

The positive forest is assembled first, then the vacant base subtrees are
removed. The result is one ``AddressOccupancyLegalStateValueV1``: an unchanged
V1 positive value plus explicit vacant addresses. A vacancy is not an
incarnation or entity closure.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import final

from lawvm.core.address_closed_legal_state import (
    ATTACHMENTS_COMPARTMENT,
    BODY_COMPARTMENT,
    AddressClosedClosureProduced,
    AddressClosedForestInput,
    AddressClosedLegalStateValue,
    AttachmentCompleteness,
    TitleNotEstablished,
    close_address_closed_legal_state,
)
from lawvm.core.address_occupancy_legal_state import (
    AddressOccupancyLegalStateValueV1,
    AddressVacancyV1,
    check_address_occupancy_legal_state_value,
    construct_address_occupancy_legal_state_value,
)
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, ProvisionVersion
from lawvm.core.selected_legal_state_cut import (
    CheckedBaseLegalState,
    LocusOutcome,
    SelectedLegalStateCut,
    SelectedLegalStatePrerequisite,
    SelectedLegalStateRequest,
    SnapshotRelationKind,
    SnapshotRelation,
    SnapshotRelationSet,
    _Subject,
    _chosen,
    _check_locus,
    _check_nested,
    _exact_source_backed_permanent_repeal,
    _expected_value_root,
    _install,
    _is_descendant,
    _locus_path,
    _relate,
    _relation_root,
    _select_locus,
    _subject,
    _selected_legal_state_prerequisites_bound,
    admit_verified_parent_receiving_request,
    assembled_snapshot_loci,
    selected_legal_state_cut,
    selected_legal_state_prerequisites,
    selected_legal_state_request_root,
)
from lawvm.core.timeline_results import (
    TimelineAbsenceWriteBinding,
    TimelineParentCompositionReceivingInput,
    VerifiedTimelineCompilation,
)
from lawvm.core.tree_ops import with_children


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressOccupancyMaterializationCompleted:
    """The V2 outcome that exposes a positive value plus vacancies."""

    cut: SelectedLegalStateCut
    relations: SnapshotRelationSet
    value: AddressOccupancyLegalStateValueV1


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressOccupancyMaterializationWithheld:
    """The cut exists, but no checked occupancy value may be exposed."""

    cut: SelectedLegalStateCut
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.reasons:
            raise ValueError("a withheld occupancy outcome names at least one reason")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AddressOccupancyMaterializationUnavailable:
    """A prerequisite is absent before any occupancy value can exist."""

    prerequisites: tuple[SelectedLegalStatePrerequisite, ...]
    cut: SelectedLegalStateCut | None

    def __post_init__(self) -> None:
        if not self.prerequisites:
            raise ValueError("an unavailable occupancy outcome names a prerequisite")


AddressOccupancyMaterializationOutcome = (
    AddressOccupancyMaterializationCompleted
    | AddressOccupancyMaterializationWithheld
    | AddressOccupancyMaterializationUnavailable
)


def _compute_address_occupancy_legal_state_admitted(
    request: SelectedLegalStateRequest,
) -> AddressOccupancyMaterializationOutcome:
    """Compute the V2 value from one checked base and verified history."""
    if type(request) is not SelectedLegalStateRequest:
        raise TypeError(
            "occupancy materialization requires a SelectedLegalStateRequest"
        )
    missing = _selected_legal_state_prerequisites_bound(request)
    base, history = request.base, request.history
    if (
        missing
        or type(base) is not CheckedBaseLegalState
        or type(history) is not VerifiedTimelineCompilation
    ):
        return AddressOccupancyMaterializationUnavailable(
            prerequisites=missing
            or (SelectedLegalStatePrerequisite.HISTORY_NOT_COMPILED,),
            cut=None,
        )
    subject = _subject(request, base, history)
    cut = selected_legal_state_cut(
        request_root=selected_legal_state_request_root(request),
        base_value_root=base.value.value_root,
        loci=tuple(_select_locus(row, request.instant) for row in subject.loci),
        active_influence_roots=subject.active_influence_roots,
    )
    if any(row.outcome is LocusOutcome.UNAVAILABLE for row in cut.loci):
        return AddressOccupancyMaterializationUnavailable(
            prerequisites=(SelectedLegalStatePrerequisite.LOCUS_UNAVAILABLE,),
            cut=cut,
        )
    if cut.active_influence_roots or any(
        row.outcome is LocusOutcome.WITHHELD_AMBIGUOUS for row in cut.loci
    ):
        return AddressOccupancyMaterializationWithheld(
            cut=cut, reasons=("ambiguous_frontier",)
        )
    relations = _relate(cut, subject)
    if any(
        row.kind is SnapshotRelationKind.CONFLICT_WITHHELD
        for row in relations.relations
    ):
        return AddressOccupancyMaterializationWithheld(
            cut=cut, reasons=("snapshot_relation_conflict",)
        )
    if _vacancy_under_selected_snapshot(cut, subject, relations):
        return AddressOccupancyMaterializationWithheld(
            cut=cut, reasons=("vacancy_under_selected_snapshot",)
        )
    if _selected_descendant_under_vacancy(cut):
        return AddressOccupancyMaterializationWithheld(
            cut=cut, reasons=("selected_descendant_under_vacancy",)
        )
    vacancies, reason = _vacancies_for_cut(cut, subject, history)
    if reason is not None:
        return AddressOccupancyMaterializationWithheld(
            cut=cut, reasons=(reason,)
        )
    positive = _assemble_positive(base.value, cut, relations, subject, vacancies)
    if positive is None:
        return AddressOccupancyMaterializationWithheld(
            cut=cut, reasons=("positive_forest_not_closed",)
        )
    value = construct_address_occupancy_legal_state_value(
        positive=positive.value,
        vacant=vacancies,
    )
    return AddressOccupancyMaterializationCompleted(
        cut=cut,
        relations=relations,
        value=value,
    )


def compute_address_occupancy_legal_state(
    request: SelectedLegalStateRequest,
) -> AddressOccupancyMaterializationOutcome:
    """Compute occupancy only from a non-parent or already non-serving request.

    A caller-held parent receiving subject is not an admission. The actual
    parent route uses ``compute_address_occupancy_legal_state_at_receiving_boundary``
    with the retained original and full base.
    """

    if type(request) is not SelectedLegalStateRequest:
        raise TypeError(
            "occupancy materialization requires a SelectedLegalStateRequest"
        )
    if type(request.history) is VerifiedTimelineCompilation and request.history.parent_output_binding is not None:
        missing = selected_legal_state_prerequisites(request)
        return AddressOccupancyMaterializationUnavailable(
            prerequisites=missing or (
                SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,
            ),
            cut=None,
        )
    return _compute_address_occupancy_legal_state_admitted(request)


def compute_address_occupancy_legal_state_at_receiving_boundary(
    request: SelectedLegalStateRequest,
    *,
    receiving_original: TimelineParentCompositionReceivingInput,
    receiving_base: IRStatute,
    label_norm: Callable[[str], str] | None = None,
) -> AddressOccupancyMaterializationOutcome:
    """Admit one parent attempt, then compute occupancy from its snapshot."""

    admitted = admit_verified_parent_receiving_request(
        request,
        receiving_original=receiving_original,
        receiving_base=receiving_base,
        label_norm=label_norm,
    )
    if admitted is None:
        return AddressOccupancyMaterializationUnavailable(
            prerequisites=(SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,),
            cut=None,
        )
    return _compute_address_occupancy_legal_state_admitted(admitted)


def _check_address_occupancy_legal_state_admitted(
    request: SelectedLegalStateRequest,
    outcome: AddressOccupancyMaterializationOutcome,
) -> tuple[str, ...]:
    """Check decisions and roots independently of selection and IR assembly."""
    if type(request) is not SelectedLegalStateRequest:
        return ("request",)
    if type(outcome) is not AddressOccupancyMaterializationCompleted:
        return ("outcome",)
    if (
        type(outcome.cut) is not SelectedLegalStateCut
        or type(outcome.relations) is not SnapshotRelationSet
        or type(outcome.value) is not AddressOccupancyLegalStateValueV1
        or type(outcome.value.positive) is not AddressClosedLegalStateValue
        or type(outcome.value.vacant) is not tuple
    ):
        return ("outcome_shape",)
    missing = _selected_legal_state_prerequisites_bound(request)
    base, history = request.base, request.history
    if (
        missing
        or type(base) is not CheckedBaseLegalState
        or type(history) is not VerifiedTimelineCompilation
    ):
        return ("prerequisite",)
    subject = _subject(request, base, history)
    cut = selected_legal_state_cut(
        request_root=selected_legal_state_request_root(request),
        base_value_root=base.value.value_root,
        loci=tuple(_check_locus(row, request.instant) for row in subject.loci),
        active_influence_roots=subject.active_influence_roots,
    )
    errors: list[str] = []
    if outcome.cut != cut:
        errors.append("cut")
    if cut.active_influence_roots or any(
        row.outcome in (LocusOutcome.UNAVAILABLE, LocusOutcome.WITHHELD_AMBIGUOUS)
        for row in cut.loci
    ):
        errors.append("incomplete_cut")
    relations = _checked_relations(cut, subject)
    if outcome.relations != relations:
        errors.append("relations")
    if _vacancy_under_selected_snapshot(cut, subject, relations):
        errors.append("vacancy_under_selected_snapshot")
        return tuple(errors)
    if _selected_descendant_under_vacancy(cut):
        errors.append("selected_descendant_under_vacancy")
        return tuple(errors)
    vacancies, reason = _vacancies_for_cut(cut, subject, history)
    if reason is not None:
        errors.append(reason)
        return tuple(errors)
    if outcome.value.vacant != vacancies:
        errors.append("vacant")
    installed = {
        row.state_locus: _chosen(row, source).version.content
        for row, source in zip(cut.loci, subject.loci, strict=True)
        if row.state_locus is not None
        and row.state_locus in assembled_snapshot_loci(relations)
        and row.outcome is LocusOutcome.SELECTED_VERSION
    }
    removed = frozenset(
        row.state_locus for row in cut.loci
        if row.outcome is LocusOutcome.VACANT and row.state_locus is not None
    )
    expected_positive_root = _expected_value_root(base.value, installed, removed=removed)
    if outcome.value.positive.value_root != expected_positive_root:
        errors.append("positive_value")
    try:
        AddressClosedLegalStateValue.__post_init__(outcome.value.positive)
    except (TypeError, ValueError):
        errors.append("positive_forest")
    if check_address_occupancy_legal_state_value(outcome.value):
        errors.append("value")
    return tuple(errors)


def check_address_occupancy_legal_state(
    request: SelectedLegalStateRequest,
    outcome: AddressOccupancyMaterializationOutcome,
) -> tuple[str, ...]:
    """Check a non-parent occupancy request; parent carriers need admission."""

    if type(request) is not SelectedLegalStateRequest:
        return ("request",)
    if type(request.history) is VerifiedTimelineCompilation and request.history.parent_output_binding is not None:
        missing = selected_legal_state_prerequisites(request)
        expected = missing or (
            SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,
        )
        if (
            type(outcome) is not AddressOccupancyMaterializationUnavailable
            or outcome.prerequisites != expected
            or outcome.cut is not None
        ):
            return ("prerequisite",)
        return ()
    return _check_address_occupancy_legal_state_admitted(request, outcome)


def check_address_occupancy_legal_state_at_receiving_boundary(
    request: SelectedLegalStateRequest,
    outcome: AddressOccupancyMaterializationOutcome,
    *,
    receiving_original: TimelineParentCompositionReceivingInput,
    receiving_base: IRStatute,
    label_norm: Callable[[str], str] | None = None,
) -> tuple[str, ...]:
    """Admit one parent attempt, then check occupancy from that snapshot."""

    admitted = admit_verified_parent_receiving_request(
        request,
        receiving_original=receiving_original,
        receiving_base=receiving_base,
        label_norm=label_norm,
    )
    if admitted is None:
        expected = AddressOccupancyMaterializationUnavailable(
            prerequisites=(SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,),
            cut=None,
        )
        return () if outcome == expected else ("prerequisite",)
    return _check_address_occupancy_legal_state_admitted(admitted, outcome)


def _checked_relations(
    cut: SelectedLegalStateCut,
    subject: _Subject,
) -> SnapshotRelationSet:
    """Restate snapshot precedence independently of the producer's relation pass."""
    governing: dict[str, ProvisionVersion] = {}
    selected: set[str] = set()
    for row, source in zip(cut.loci, subject.loci, strict=True):
        if row.state_locus is None or row.outcome not in (
            LocusOutcome.SELECTED_VERSION, LocusOutcome.RETAIN_BASE_STATE,
        ):
            continue
        governing[row.state_locus] = _chosen(row, source).version
        if row.outcome is LocusOutcome.SELECTED_VERSION:
            selected.add(row.state_locus)
    rows: list[SnapshotRelation] = []
    for ancestor in sorted(selected):
        for descendant, version in sorted(governing.items()):
            if descendant == ancestor or not _check_nested(descendant, ancestor):
                continue
            masks = version.effective < governing[ancestor].effective or (
                descendant not in selected
                and version.effective == governing[ancestor].effective
            )
            rows.append(SnapshotRelation(
                ancestor_locus=ancestor,
                descendant_locus=descendant,
                kind=(SnapshotRelationKind.COMPLETE_ANCESTOR_MASKS_DESCENDANT
                      if masks else SnapshotRelationKind.CONFLICT_WITHHELD),
            ))
    selected_loci, relations = tuple(sorted(selected)), tuple(rows)
    return SnapshotRelationSet(
        selected_loci=selected_loci,
        relations=relations,
        relation_root=_relation_root(selected_loci=selected_loci, relations=relations),
    )


def _vacancy_under_selected_snapshot(
    cut: SelectedLegalStateCut,
    subject: _Subject,
    relations: SnapshotRelationSet,
) -> bool:
    """Whether a vacancy's base locus lies under a selected ancestor snapshot."""

    assembled = assembled_snapshot_loci(relations)
    if not assembled:
        return False
    return any(
        row.outcome is LocusOutcome.VACANT
        and row.state_locus is not None
        and any(
            _is_descendant(row.state_locus, ancestor)
            for ancestor in assembled
        )
        for row, _source in zip(cut.loci, subject.loci, strict=True)
    )


def _selected_descendant_under_vacancy(cut: SelectedLegalStateCut) -> bool:
    """Whether a selected child would be erased by a vacant whole-node parent."""

    vacant_loci = tuple(
        row.state_locus
        for row in cut.loci
        if row.outcome is LocusOutcome.VACANT and row.state_locus is not None
    )
    selected_loci = tuple(
        row.state_locus
        for row in cut.loci
        if row.outcome is LocusOutcome.SELECTED_VERSION
        and row.state_locus is not None
    )
    return any(
        _is_descendant(selected, vacancy)
        for vacancy in vacant_loci
        for selected in selected_loci
    )


def _vacancies_for_cut(
    cut: SelectedLegalStateCut,
    subject: _Subject,
    history: VerifiedTimelineCompilation,
) -> tuple[tuple[AddressVacancyV1, ...], str | None]:
    vacancies: list[AddressVacancyV1] = []
    for row, source in zip(cut.loci, subject.loci, strict=True):
        if row.outcome is not LocusOutcome.VACANT:
            continue
        if row.state_locus is None:
            return (), "vacant_locus_has_no_base_state"
        if not _vacancy_locus_is_removable(row.state_locus):
            return (), "vacant_locus_outside_supported_forest"
        selected = _chosen(row, source)
        if not _exact_source_backed_permanent_repeal(
            selected.version, row.address
        ):
            return (), "vacancy_not_exact_permanent_repeal"
        binding = TimelineAbsenceWriteBinding.from_version(
            row.address, selected.version
        )
        if binding is None:
            return (), "vacancy_binding_missing"
        matches = tuple(
            row
            for row in history.absence_admission_context.write_bindings
            if row == binding
        )
        if not matches:
            return (), "vacancy_binding_missing"
        if len(matches) != 1:
            return (), "vacancy_binding_not_unique"
        vacancy = AddressVacancyV1.from_permanent_repeal_version(
            address=row.address,
            version=selected.version,
        )
        if vacancy.binding != matches[0]:
            return (), "vacancy_binding_mismatch"
        vacancies.append(vacancy)
    ordered = tuple(sorted(vacancies, key=_vacancy_sort_key))
    population_conflict = _vacancy_population_conflict(ordered)
    if population_conflict is not None:
        return (), population_conflict
    return ordered, None


def _vacancy_locus_is_removable(state_locus: str) -> bool:
    """Whether V2 assembly can remove this locus without touching a forest root."""

    compartment, _, tail = state_locus.partition(":")
    steps = tuple(step for step in tail.split("/") if step)
    if compartment == BODY_COMPARTMENT:
        return bool(steps)
    if compartment == ATTACHMENTS_COMPARTMENT:
        return len(steps) >= 2
    return False


def _vacancy_population_conflict(
    vacancies: tuple[AddressVacancyV1, ...],
) -> str | None:
    for index, left in enumerate(vacancies):
        for right in vacancies[index + 1 :]:
            if left.address == right.address:
                return "duplicate_vacancy"
            if left.address.has_prefix(right.address) or right.address.has_prefix(
                left.address
            ):
                return "nested_vacancy"
    return None


def _vacancy_sort_key(vacancy: AddressVacancyV1) -> bytes:
    return _address_key(vacancy.address)


def _assemble_positive(
    base: AddressClosedLegalStateValue,
    cut: SelectedLegalStateCut,
    relations: SnapshotRelationSet,
    subject: _Subject,
    vacancies: tuple[AddressVacancyV1, ...],
) -> AddressClosedClosureProduced | None:
    content = {
        row.state_locus: _chosen(row, source).version.content
        for row, source in zip(cut.loci, subject.loci, strict=True)
        if row.outcome is LocusOutcome.SELECTED_VERSION
        and row.state_locus is not None
    }
    body = base.body
    attachments = list(base.attachments)
    for locus in assembled_snapshot_loci(relations):
        snapshot = content[locus]
        if snapshot is None:
            return None
        place = _locus_path(locus)
        if place.compartment == BODY_COMPARTMENT:
            body = _install(body, place.path, snapshot)
        elif place.compartment == ATTACHMENTS_COMPARTMENT:
            attachments[place.root_index] = _install(
                attachments[place.root_index], place.path, snapshot
            )
        else:
            return None
    state_locus = {
        _address_key(row.address): row.state_locus
        for row in cut.loci
        if row.outcome is LocusOutcome.VACANT and row.state_locus is not None
    }
    body_removals: list[tuple[int, ...]] = []
    attachment_removals: list[tuple[int, ...]] = []
    for vacancy in vacancies:
        locus = state_locus.get(_address_key(vacancy.address))
        if locus is None:
            return None
        place = _locus_path(locus)
        if place.compartment == BODY_COMPARTMENT:
            body_removals.append(place.path)
        elif place.compartment == ATTACHMENTS_COMPARTMENT:
            attachment_removals.append((place.root_index, *place.path))
        else:
            return None
    for path in sorted(body_removals, reverse=True):
        body = _remove(body, path)
    for path in sorted(attachment_removals, reverse=True):
        root_index, *tail = path
        attachments[root_index] = _remove(attachments[root_index], tuple(tail))
    outcome = close_address_closed_legal_state(
        AddressClosedForestInput(
            work_reference=base.state.work_reference,
            expression_reference=base.state.expression_reference,
            scope=base.scope,
            title=(
                base.title
                if base.title is not None
                else TitleNotEstablished(reason="body fragment")
            ),
            body=body,
            attachments=tuple(attachments),
            attachment_completeness=AttachmentCompleteness.COMPLETE,
            documentary=(),
        )
    )
    return outcome if type(outcome) is AddressClosedClosureProduced else None


def _remove(root: IRNode, path: tuple[int, ...]) -> IRNode:
    if not path:
        raise ValueError("cannot remove the forest root")
    children = list(root.children)
    index = path[0]
    if index >= len(children):
        raise ValueError("vacancy path is outside the positive forest")
    if len(path) == 1:
        del children[index]
    else:
        children[index] = _remove(children[index], path[1:])
    return with_children(root, children)


def _address_key(address: LegalAddress) -> bytes:
    from lawvm.core.promotion_chain_carriers.execution_subject import (
        closed_address_projection,
    )
    from lawvm.substrate.canonical_json import canonical_json_bytes

    return canonical_json_bytes(closed_address_projection(address))
