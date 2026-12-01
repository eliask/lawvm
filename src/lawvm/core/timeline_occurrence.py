"""Original occurrence coordinates, flat execution history and output custody.

Private binding/planning steps do not become retained account chains.
Mutation and admission stay at their existing semantic owners.
"""

import bisect
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
import contextvars
from functools import wraps
from dataclasses import InitVar, dataclass, field, replace as dc_replace
from enum import Enum, StrEnum
import json
from types import FunctionType, MappingProxyType, TracebackType
from typing import TYPE_CHECKING, ClassVar, Concatenate, Literal, NamedTuple, Never, TypeVar, final

if TYPE_CHECKING:
    from lawvm.core.timeline_results import TimelineCompilationInputAccount, TimelineCompleteHistoryInputAccount, TimelineParentCompilerInputRelation
    from lawvm.core.timeline_results import TimelineIssue
    from lawvm.core.timeline_results import TimelineIssueKind
    from lawvm.core.timeline_results import TimelineIssueSemanticDetail
    from lawvm.core.timeline_results import (
        TimelineCheckedTransitionHistoryInputAccount,
        TimelineCommittedContributionPrimaryOutputDerivation,
        TimelineCommittedContributionZeroOutputReceipt,
    )

from lawvm.substrate.canonical_json import (
    JsonValue,
    canonical_json_bytes,
)
from lawvm.contracts import WireValue
from lawvm.core.branch_authority import BranchContext, branch_context_from_source
from lawvm.core.ir import (
    COMMITTED_CONTRIBUTION_WRITE_ORIGIN_CODEC,
    CommittedContributionWriteOrigin,
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
    ScopePredicate,
    build_legal_operation_without_scope_confidence,
    operation_write_origin_or_none,
    require_exact_legal_address_projection,
)
from lawvm.core.ir_helpers import _kind_str, irnode_content_hash, kind_str
from lawvm.core.insert_order import InsertOrder
from lawvm.core.provenance import ExpiryOverride, MigrationEvent, OperationSource, SourceAnchor
from lawvm.core.semantic_types import (
    FacetKind,
    IRNodeKind,
    StructuralAction,
    is_text_patch_replace,
)
from lawvm.core.statute_tree_paths import STATUTE_SUPPLEMENTS_ROOT_LABEL
from lawvm.core.temporal import (
    ActivationRule,
    TemporalEvent,
    TemporalEventBindingMode,
    TemporalOperationSelector,
    TemporalScope,
)
from lawvm.core.timeline_selection import content_is_repeal_placeholder
from lawvm.core.timeline_frozen_detachment import (
    detach_timeline_frozen_provision_version,
)
from lawvm.core.timeline_identity import (
    TimelineIdentityProjectionError,
    require_exact_timeline_identity_projection,
    timeline_identity_hash,
    timeline_identity_projection_error,
)

from lawvm.core.timeline_addresses import (
    _iter_nodes_with_address,
    legal_address_identity_token,
)
from lawvm.core.timeline_plan import (
    IncumbentPrewritePlan,
    TimelinePlanEvent,
    TimelinePlanOperation,
)
from lawvm.core.operation_calculus import (
    OperationIdentityPopulationRow,
    OperationIdentityPopulationProjection,
    project_operation_producer_identity,
)
from lawvm.core.promotion_chain_carriers.execution_subject import (
    closed_address_projection,
    closed_source_anchor_projection,
)


class TimelineInputPopulationKind(StrEnum):
    """Which input-account population an occurrence belongs to."""

    OPERATION_ROW = "operation_row"
    TEMPORAL_EVENT = "temporal_event"
    MIGRATION_EVENT = "migration_event"


class TimelineHistoryOriginKind(StrEnum):
    """Closed vocabulary for the five accounted history-origin families.

    This is a distinct symbol from :class:`TimelineInputPopulationKind`
    because reusing the executable three-member enum for a non-executing
    population would make committed contributions look executable. It mirrors
    the complete declared-producer denominator without becoming producer or
    output identity. The current policy declares the ``MIGRATION_PRODUCED``
    and ``COMMITTED_CONTRIBUTION`` families but constructs them empty.
    """

    BASE_VERSION = "base_version"
    EXECUTED_OPERATION = "executed_operation"
    TEMPORAL_EVENT = "temporal_event"
    MIGRATION_PRODUCED = "migration_produced"
    COMMITTED_CONTRIBUTION = "committed_contribution"


_T = TypeVar("_T")

type _OwnedTimelineValue = ProvisionTimeline | tuple[ProvisionVersion, ...]


def _require_account_root(value: JsonValue) -> str:
    if type(value) is not str or not value.startswith("sha256:"):
        raise TypeError("input_account_root must be an exact sha256: root")
    digest = value.removeprefix("sha256:")
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError("input_account_root must be a lowercase sha256 root")
    return value


def _timeline_input_address_projection(
    address: LegalAddress | None,
    _validate_address: Callable[[LegalAddress], LegalAddress] = (
        require_exact_legal_address_projection
    ),
    _project_address: Callable[[LegalAddress | None], JsonValue] = (
        closed_address_projection
    ),
    _validate_projection: Callable[..., JsonValue] = (
        require_exact_timeline_identity_projection
    ),
    _projection_error_type: type[TimelineIdentityProjectionError] = (
        TimelineIdentityProjectionError
    ),
) -> JsonValue:
    """Use the checked closed address projection for timeline identity."""

    if address is not None:
        try:
            _validate_address(address)
        except TypeError as exc:
            raise _projection_error_type(
                f"core.timeline.identity_projection_scalar_shape.v1: {exc}"
            ) from exc
    projection = _project_address(address)
    return _validate_projection(
        projection,
        path="timeline.address",
    )


def _timeline_input_source_projection(
    source: OperationSource,
    _source_type: type[OperationSource] = OperationSource,
    _expiry_override_type: type[ExpiryOverride] = ExpiryOverride,
    _anchor_type: type[SourceAnchor] = SourceAnchor,
    _projection_error: Callable[..., Never] = timeline_identity_projection_error,
    _validate_projection: Callable[..., JsonValue] = (
        require_exact_timeline_identity_projection
    ),
    _project_anchor: Callable[[SourceAnchor], dict[str, JsonValue]] = (
        closed_source_anchor_projection
    ),
) -> JsonValue:
    """Project an operation source without reinterpreting its legal meaning."""

    if type(source) is not _source_type:
        _projection_error(
            path="OperationSource",
            expected="exactly OperationSource",
        )
    if type(source.expiry_chain) is not tuple:
        _projection_error(
            path="OperationSource.expiry_chain",
            expected="an exact tuple",
        )
    for index, override in enumerate(source.expiry_chain):
        if type(override) is not _expiry_override_type:
            _projection_error(
                path=f"OperationSource.expiry_chain[{index}]",
                expected="exactly ExpiryOverride",
            )
        if type(override.section_labels) is not frozenset:
            _projection_error(
                path=f"OperationSource.expiry_chain[{index}].section_labels",
                expected="an exact frozenset",
            )
        if any(type(label) is not str for label in override.section_labels):
            _projection_error(
                path=f"OperationSource.expiry_chain[{index}].section_labels",
                expected="exact strings",
            )
    expiry_chain: list[JsonValue] = [
        {
            "source_statute_id": override.source_statute_id,
            "source_title": override.source_title,
            "enacted": override.enacted,
            "effective": override.effective,
            "new_expires": override.new_expires,
            "section_labels": sorted(override.section_labels),
        }
        for override in source.expiry_chain
    ]
    anchor = source.source_anchor
    if anchor is not None and type(anchor) is not _anchor_type:
        _projection_error(
            path="OperationSource.source_anchor",
            expected="exactly SourceAnchor or None",
        )
    projection: JsonValue = {
        "statute_id": source.statute_id,
        "title": source.title,
        "enacted": source.enacted,
        "effective": source.effective,
        "expires": source.expires,
        "expires_original": source.expires_original,
        "expiry_chain": expiry_chain,
        "raw_text": source.raw_text,
        "source_anchor": _project_anchor(anchor) if anchor is not None else None,
        "corrected_by": source.corrected_by,
        "commencement_source": source.commencement_source,
        "commencement_title": source.commencement_title,
        "authority_layer": source.authority_layer,
        "legal_status": source.legal_status,
        "branch_id": source.branch_id,
        "scenario_id": source.scenario_id,
        "expected_apply_count": source.expected_apply_count,
    }
    return _validate_projection(
        projection,
        path="timeline.source",
    )


def _timeline_input_temporal_event_projection(
    event: TemporalEvent,
    _event_type: type[TemporalEvent] = TemporalEvent,
    _scope_type: type[TemporalScope] = TemporalScope,
    _binding_mode_type: type[TemporalEventBindingMode] = TemporalEventBindingMode,
    _predicate_type: type[ScopePredicate] = ScopePredicate,
    _activation_rule_type: type[ActivationRule] = ActivationRule,
    _selector_type: type[TemporalOperationSelector] = TemporalOperationSelector,
    _projection_error: Callable[..., Never] = timeline_identity_projection_error,
    _project_address: Callable[[LegalAddress | None], JsonValue] = (
        _timeline_input_address_projection
    ),
    _project_source: Callable[[OperationSource], JsonValue] = (
        _timeline_input_source_projection
    ),
    _validate_projection: Callable[..., JsonValue] = (
        require_exact_timeline_identity_projection
    ),
) -> JsonValue:
    """Project one temporal event's complete typed input shape."""

    if type(event) is not _event_type:
        _projection_error(
            path="TemporalEvent",
            expected="exactly TemporalEvent",
        )
    scope = event.scope
    if type(scope) is not _scope_type:
        _projection_error(
            path="TemporalEvent.scope",
            expected="exactly TemporalScope",
        )
    if type(scope.exact_addresses) is not tuple:
        _projection_error(
            path="TemporalEvent.scope.exact_addresses",
            expected="an exact tuple",
        )
    if type(scope.address_prefixes) is not tuple:
        _projection_error(
            path="TemporalEvent.scope.address_prefixes",
            expected="an exact tuple",
        )
    if type(scope.predicates) is not tuple:
        _projection_error(
            path="TemporalEvent.scope.predicates",
            expected="an exact tuple",
        )
    if type(event.binding_mode) is not _binding_mode_type:
        _projection_error(
            path="TemporalEvent.binding_mode",
            expected="exactly TemporalEventBindingMode",
        )
    if any(type(predicate) is not _predicate_type for predicate in scope.predicates):
        _projection_error(
            path="TemporalEvent.scope.predicates",
            expected="exact ScopePredicate values",
        )
    for index, predicate in enumerate(scope.predicates):
        if type(predicate.dimension) is not str or not predicate.dimension:
            _projection_error(
                path=f"TemporalEvent.scope.predicates[{index}].dimension",
                expected="a non-empty exact str",
            )
        if type(predicate.includes) is not frozenset or any(
            type(value) is not str or not value
            for value in predicate.includes
        ):
            _projection_error(
                path=f"TemporalEvent.scope.predicates[{index}].includes",
                expected=(
                    "an exact frozenset of exact strings, each non-empty"
                ),
            )
    activation_rule: JsonValue = None
    if event.activation_rule is not None:
        if type(event.activation_rule) is not _activation_rule_type:
            _projection_error(
                path="TemporalEvent.activation_rule",
                expected="exactly ActivationRule or None",
            )
        activation_rule = {
            "kind": event.activation_rule.kind,
            "effective_date": event.activation_rule.effective_date,
            "condition_ref": event.activation_rule.condition_ref,
            "raw_text": event.activation_rule.raw_text,
        }
    target_operation: JsonValue = None
    if event.target_operation is not None:
        if type(event.target_operation) is not _selector_type:
            _projection_error(
                path="TemporalEvent.target_operation",
                expected="exactly TemporalOperationSelector or None",
            )
        target_operation = {
            "source_statute": event.target_operation.source_statute,
            "operation_id": event.target_operation.operation_id,
            "supersedes_group_id": event.target_operation.supersedes_group_id,
        }
    projection: JsonValue = {
        "event_id": event.event_id,
        "kind": event.kind,
        "effective": event.effective,
        "expires": event.expires,
        "group_id": event.group_id,
        "derived_from_effect_intent": event.derived_from_effect_intent,
        "binding_mode": event.binding_mode.value,
        "activation_rule": activation_rule,
        "target_operation": target_operation,
        "scope": {
            "target_statute": scope.target_statute,
            "exact_addresses": [
                _project_address(address) for address in scope.exact_addresses
            ],
            "address_prefixes": [
                _project_address(address) for address in scope.address_prefixes
            ],
            "predicates": [
                {
                    "dimension": predicate.dimension,
                    "includes": sorted(predicate.includes),
                }
                for predicate in scope.predicates
            ],
            "include_future_descendants": scope.include_future_descendants,
        },
        "source": (
            _project_source(event.source) if event.source is not None else None
        ),
    }
    return _validate_projection(
        projection,
        path="timeline.temporal_event",
    )


def _timeline_intrinsic_temporal_event_projection(
    event: TemporalEvent,
    _project_event: Callable[[TemporalEvent], JsonValue] = (
        _timeline_input_temporal_event_projection
    ),
) -> JsonValue:
    """Project an event occurrence without its compatibility enumeration id."""

    projection = _project_event(event)
    if type(projection) is not dict or "event_id" not in projection:
        raise ValueError("temporal-event projection lost its legacy event id")
    return {
        name: value
        for name, value in projection.items()
        if name != "event_id"
    }


def timeline_temporal_event_occurrence_root(
    event: TemporalEvent,
    _project_event: Callable[[TemporalEvent], JsonValue] = (
        _timeline_intrinsic_temporal_event_projection
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    """Commit the exact intrinsic temporal-event occurrence."""

    return _identity_hash(
        {
            "schema": "timeline.temporal_event_occurrence.internal.v2",
            "event": _project_event(event),
        }
    )


def _timeline_input_rows_root(
    schema: str,
    rows: list[JsonValue],
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    """Commit an order-independent, complete row population root."""

    return _identity_hash(
        {
            "schema": schema,
            "rows": sorted(rows, key=_identity_hash),
        }
    )


TIMELINE_ORDERED_TEMPORAL_EVENT_ROOT_SCHEMA = (
    "lawvm.timeline_input.temporal_events.ordered.v1"
)


def _ordered_temporal_event_population_root(
    events: tuple[TemporalEvent, ...],
    _project_event: Callable[[TemporalEvent], JsonValue] = (
        _timeline_input_temporal_event_projection
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _event_type: type[TemporalEvent] = TemporalEvent,
    _projection_error_type: type[TimelineIdentityProjectionError] = (
        TimelineIdentityProjectionError
    ),
    _schema: str = TIMELINE_ORDERED_TEMPORAL_EVENT_ROOT_SCHEMA,
) -> str:
    """Compute the domain-separated, order-sensitive event-population root.

    The legacy ``TimelineCompilationInputAccount.temporal_event_root`` is a
    deliberately order-independent sorted-row commitment, retained solely as
    a byte-stable compatibility projection. Reordering two distinct events
    therefore leaves that legacy root unchanged. This root instead hashes the
    exact projection of each event in the caller's tuple order, so reversing
    two distinct events changes it even when the set of rows is identical.

    Both call sites invoke this with the identical ``temporal_events`` tuple
    they also pass to ``_build_timeline_compilation_input_account``, which
    independently projects each event and emits a
    ``TIMELINE_INPUT_TEMPORAL_EVENT_PROJECTION_UNAVAILABLE`` residual for any
    event that fails typed projection. This function does not duplicate that
    residual; it degrades to the identical byte-stable fallback row so the
    two roots stay mutually consistent for the same failure, and the
    diagnostic is owned once, by the paired legacy-account call.
    """

    rows: list[JsonValue] = []
    for event in events:
        try:
            rows.append(_project_event(event))
        except _projection_error_type:
            raise
        except (TypeError, ValueError):
            if type(event) is _event_type:
                rows.append(
                    {
                        "event_id": event.event_id,
                        "kind": event.kind,
                        "effective": event.effective,
                        "projection_status": "unavailable",
                    }
                )
            else:
                raise
    return _identity_hash(
        {
            "schema": _schema,
            "rows": rows,
        }
    )


def _iter_timeline_base_seed_nodes(
    base: IRStatute,
    _walk_nodes: Callable[
        ..., Iterable[tuple[LegalAddress, IRNode]]
    ] = _iter_nodes_with_address,
    _kind_string: Callable[[IRNodeKind | str], str] = _kind_str,
    _address_type: type[LegalAddress] = LegalAddress,
) -> tuple[tuple[LegalAddress, IRNode], ...]:
    """Return base-seed nodes with the compartment the base already owns.

    Body nodes stay on the default root. Each supplement node keeps the
    supplements compartment, plus any depth-zero ordinal that distinguishes
    a duplicate ``(kind, label)`` family. Path, ordinal, and node identity
    are otherwise unchanged.
    """

    seeded_nodes = list(_walk_nodes(base.body))
    supplement_keys = tuple(
        (_kind_string(supplement.kind), supplement.label or "")
        for supplement in base.supplements
    )
    supplement_key_counts = {
        key: supplement_keys.count(key) for key in set(supplement_keys)
    }
    seen_supplement_keys: dict[tuple[str, str], int] = {}
    for supplement in base.supplements:
        supplement_key = (_kind_string(supplement.kind), supplement.label or "")
        if supplement_key in seen_supplement_keys:
            seen_supplement_keys[supplement_key] += 1
        else:
            seen_supplement_keys[supplement_key] = 1
        top_ordinal = (
            seen_supplement_keys[supplement_key]
            if supplement_key_counts[supplement_key] > 1
            else None
        )
        supplement_ordinals = (
            ((0, top_ordinal),) if top_ordinal is not None else ()
        )
        for address, node in _walk_nodes(
            supplement,
            root=STATUTE_SUPPLEMENTS_ROOT_LABEL,
        ):
            if supplement_ordinals:
                existing_depths = {position for position, _ in address.ordinals}
                merged_ordinals = supplement_ordinals + tuple(
                    ordinal
                    for ordinal in address.ordinals
                    if ordinal[0] not in existing_depths
                )
                if merged_ordinals != address.ordinals:
                    address = _address_type(
                        path=address.path,
                        special=address.special,
                        ordinals=merged_ordinals,
                        root=address.root,
                    )
            seeded_nodes.append((address, node))
    return tuple(seeded_nodes)


_TIMELINE_BASE_SEED_IDENTITY_SCHEMA = (
    "timeline.base_seed_occurrence.internal.v2"
)


def _timeline_base_seed_identity_projection(
    address: LegalAddress,
    *,
    content_root: str,
    facet: str | None = None,
    _address_type: type[LegalAddress] = LegalAddress,
    _project_address: Callable[[LegalAddress | None], JsonValue] = (
        _timeline_input_address_projection
    ),
    _schema: str = _TIMELINE_BASE_SEED_IDENTITY_SCHEMA,
) -> JsonValue:
    """Project a base seed at its exact committed serving-map address.

    The canonical base walk supplies the same ``LegalAddress`` later installed
    as the serving-map key. Its sparse ordinal can therefore bind two surface
    occurrences whose flattened kind/label/content facts coincide but whose
    omitted parent context differs.
    This is a bounded location-key exception, not a claim that traversal
    position is intrinsic provision identity; no free row ordinal is admitted.
    """

    if type(address) is not _address_type:
        raise TypeError("base seed address must be an exact LegalAddress")
    if type(content_root) is not str or not content_root:
        raise TypeError("base seed content_root must be non-empty text")
    if facet is not None and (type(facet) is not str or not facet):
        raise TypeError("base seed facet must be non-empty text or None")
    return {
        "schema": _schema,
        "address_role": "serving_map_committed_legal_address",
        "address": _project_address(address),
        "content_root": content_root,
        "facet": facet,
    }


def _timeline_base_seed_rows(
    base: IRStatute,
    *,
    label_norm: Callable[[str], str] | None,
    _iter_seed_nodes: Callable[
        [IRStatute], tuple[tuple[LegalAddress, IRNode], ...]
    ] = _iter_timeline_base_seed_nodes,
    _project_seed: Callable[..., JsonValue] = (
        _timeline_base_seed_identity_projection
    ),
    _content_hash: Callable[[IRNode | None], str] = irnode_content_hash,
    _address_type: type[LegalAddress] = LegalAddress,
) -> list[JsonValue]:
    """Exact per-address base-seed row population in canonical traversal order.

    Used by :func:`_build_timeline_base_seed_account` for its optional
    ``include_plan`` observation. The serving freeze obtains its producer
    population directly from the workspace-owned base landing plan.
    """

    seeded_rows: list[JsonValue] = []
    for address, node in _iter_seed_nodes(base):
        if label_norm is not None:
            normalized_path = tuple(
                (kind, label_norm(label)) for kind, label in address.path
            )
            address = _address_type(
                path=normalized_path,
                special=address.special,
                ordinals=address.ordinals,
                root=address.root,
            )
        seeded_rows.append(
            _project_seed(
                address,
                content_root=_content_hash(node),
            )
        )
    return seeded_rows






@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineInputOccurrenceRef:
    """Exact input-account occurrence: root, population kind, coordinate.

    ``occurrence_coordinate`` is an input-account lookup coordinate.  It is
    not intrinsic legal identity and is excluded from producer, output-key,
    produced-row, and reconciliation root preimages.  Indistinguishable input
    occurrences therefore collide at the intrinsic producer boundary instead
    of acquiring positional identity.  ``replay_authorized`` is fixed false.
    """

    input_account_root: str
    population_kind: TimelineInputPopulationKind
    occurrence_coordinate: int
    replay_authorized: bool = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        _require_root(self.input_account_root)
        if type(self.population_kind) is not TimelineInputPopulationKind:
            raise TypeError("population_kind must be TimelineInputPopulationKind")
        if type(self.occurrence_coordinate) is not int or self.occurrence_coordinate < 0:
            raise ValueError("occurrence_coordinate must be a non-negative int")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineInputOccurrenceRef.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    def to_wire(self) -> dict[str, WireValue]:
        return {
            "input_account_root": self.input_account_root,
            "population_kind": self.population_kind.value,
            "occurrence_coordinate": self.occurrence_coordinate,
            "replay_authorized": False,
        }


def bind_timeline_input_occurrence(
    *,
    input_account_root: str,
    population_kind: TimelineInputPopulationKind,
    population: Sequence[_T],
    occurrence_coordinate: int,
    occurrence: _T,
) -> TimelineInputOccurrenceRef:
    """Bind one occurrence at an exact population coordinate.

    ``is`` is only a retained-object coordinate-integrity check.
    """

    if type(occurrence_coordinate) is not int or occurrence_coordinate < 0:
        raise ValueError("occurrence_coordinate must be a non-negative int")
    if occurrence_coordinate >= len(population):
        raise ValueError("occurrence_coordinate is outside the input population")
    if population[occurrence_coordinate] is not occurrence:
        raise ValueError("occurrence_coordinate does not identify this input occurrence")
    return TimelineInputOccurrenceRef(
        input_account_root=input_account_root,
        population_kind=population_kind,
        occurrence_coordinate=occurrence_coordinate,
    )


def assign_timeline_input_occurrence_refs(
    *,
    input_account_root: str,
    population_kind: TimelineInputPopulationKind,
    population: Sequence[_T],
    occurrences: Sequence[_T],
) -> tuple[TimelineInputOccurrenceRef, ...]:
    """Assign each occurrence the next unused exact population coordinate."""

    used: set[int] = set()
    refs: list[TimelineInputOccurrenceRef] = []
    for occurrence in occurrences:
        assigned: TimelineInputOccurrenceRef | None = None
        for coordinate, candidate in enumerate(population):
            if coordinate in used or candidate is not occurrence:
                continue
            assigned = bind_timeline_input_occurrence(
                input_account_root=input_account_root,
                population_kind=population_kind,
                population=population,
                occurrence_coordinate=coordinate,
                occurrence=occurrence,
            )
            used.add(coordinate)
            break
        if assigned is None:
            raise ValueError("occurrence is not an unused exact member of the input population")
        refs.append(assigned)
    return tuple(refs)


def unique_timeline_input_occurrence_ref(
    *,
    input_account_root: str,
    population_kind: TimelineInputPopulationKind,
    population: Sequence[_T],
    occurrence: _T,
) -> TimelineInputOccurrenceRef:
    """Bind an occurrence that must appear exactly once in the population."""

    matches = [coordinate for coordinate, candidate in enumerate(population) if candidate is occurrence]
    if len(matches) != 1:
        raise ValueError("occurrence is not a unique exact member of the input population")
    (occurrence_coordinate,) = matches
    return bind_timeline_input_occurrence(
        input_account_root=input_account_root,
        population_kind=population_kind,
        population=population,
        occurrence_coordinate=occurrence_coordinate,
        occurrence=occurrence,
    )


class TimelineTargetBindingMethod(StrEnum):
    """How a named source target met one owned timeline key."""

    EXACT = "exact"
    NORMALIZED = "normalized"
    ROOT_COMPATIBLE = "root_compatible"
    SCHEDULE_ROOT_ALIAS = "schedule_root_alias"
    NONE = "none"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineNamedTargetBinding:
    """One named source target bound to an owned timeline key, or unbound.

    This looks up already-owned timeline keys.  It does not search a live
    tree, seed versions, or authorize mutation.
    """

    named_source_target: LegalAddress
    bound_target: LegalAddress | None
    method: TimelineTargetBindingMethod
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.named_source_target) is not LegalAddress:
            raise TypeError("named_source_target must be LegalAddress")
        if self.bound_target is not None and type(self.bound_target) is not LegalAddress:
            raise TypeError("bound_target must be LegalAddress or None")
        if type(self.method) is not TimelineTargetBindingMethod:
            raise TypeError("method must be TimelineTargetBindingMethod")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineNamedTargetBinding.replay_authorized is fixed false")
        if self.method is TimelineTargetBindingMethod.NONE:
            if self.bound_target is not None:
                raise ValueError("unbound named target cannot carry a bound key")
            return
        if self.bound_target is None:
            raise ValueError("bound named target must carry the owned key")
        if (
            self.method is TimelineTargetBindingMethod.EXACT
            and self.bound_target != self.named_source_target
        ):
            raise ValueError("exact binding must reuse the named source target")

    def binds_targets(self) -> bool:
        return self.method is not TimelineTargetBindingMethod.NONE

    @property
    def authorizes_mutation(self) -> bool:
        return False

    def seeds_versions(self) -> bool:
        return False


def bind_timeline_named_source_target[T](
    named_source_target: LegalAddress,
    *,
    owned_addresses: Mapping[LegalAddress, T],
    normalize: Callable[[LegalAddress], LegalAddress] | None = None,
    schedule_root_alias: LegalAddress | None = None,
) -> TimelineNamedTargetBinding:
    """Bind one named source target to an owned timeline key."""

    if type(named_source_target) is not LegalAddress:
        raise TypeError("named_source_target must be LegalAddress")
    if named_source_target in owned_addresses:
        return TimelineNamedTargetBinding(
            named_source_target=named_source_target,
            bound_target=named_source_target,
            method=TimelineTargetBindingMethod.EXACT,
        )
    normalized = normalize(named_source_target) if normalize is not None else named_source_target
    if type(normalized) is not LegalAddress:
        raise TypeError("normalize must return LegalAddress")
    if normalized != named_source_target and normalized in owned_addresses:
        return TimelineNamedTargetBinding(
            named_source_target=named_source_target,
            bound_target=normalized,
            method=TimelineTargetBindingMethod.NORMALIZED,
        )
    if (
        normalized.root == STATUTE_SUPPLEMENTS_ROOT_LABEL
        and normalized.special is None
        and normalized.path
        and normalized.path[0][0].casefold() == "schedule"
    ):
        normalized_address: LegalAddress = normalized
        legacy_target = dc_replace(normalized_address, root=None)
        if legacy_target in owned_addresses:
            return TimelineNamedTargetBinding(
                named_source_target=named_source_target,
                bound_target=legacy_target,
                method=TimelineTargetBindingMethod.ROOT_COMPATIBLE,
            )
    if schedule_root_alias is not None:
        if type(schedule_root_alias) is not LegalAddress:
            raise TypeError("schedule_root_alias must be LegalAddress or None")
        if schedule_root_alias in owned_addresses:
            return TimelineNamedTargetBinding(
                named_source_target=named_source_target,
                bound_target=schedule_root_alias,
                method=TimelineTargetBindingMethod.SCHEDULE_ROOT_ALIAS,
            )
    return TimelineNamedTargetBinding(
        named_source_target=named_source_target,
        bound_target=None,
        method=TimelineTargetBindingMethod.NONE,
    )


def _timeline_versions_at(
    versions_by_address: Mapping[LegalAddress, _OwnedTimelineValue],
    address: LegalAddress,
) -> tuple[ProvisionVersion, ...]:
    if address not in versions_by_address:
        raise ValueError("bound target has no seeded timeline")
    value = versions_by_address[address]
    if type(value) is ProvisionTimeline:
        versions = tuple(value.versions)
    elif type(value) is tuple:
        versions = tuple(item for item in value if type(item) is ProvisionVersion)
        if len(versions) != len(value):
            raise TypeError("versions_by_address tuples must contain ProvisionVersion values")
    else:
        raise TypeError("versions_by_address must map to ProvisionTimeline or ProvisionVersion tuples")
    if not versions:
        raise ValueError("bound target timeline has no ProvisionVersion")
    return versions


_DETACHED_HORIZON_REPEAL_TAG = "lawvm:materialize_as_absent_under_detached_horizon"
_DETACHED_HORIZON_REPEAL_ATTR = "lawvm_materialize_as_absent_under_detached_horizon"
_VERSION_EXECUTION_ISSUE_KINDS = frozenset(
    {
        "unsupported_text_action",
        "missing_insert_payload",
        "missing_replace_payload",
    }
)


class TimelineVersionExecutionDisposition(StrEnum):
    """The actual returned outcome for one original input occurrence."""

    EXECUTED = "executed"
    SKIPPED_UNBOUND = "skipped_unbound"
    SKIPPED_WITHHELD = "skipped_withheld"
    SKIPPED_EXCLUDED = "skipped_excluded"
    SKIPPED_UNAVAILABLE = "skipped_unavailable"
    SKIPPED_NOT_REQUIRED = "skipped_not_required"
    SKIPPED_RENUMBER_FAMILY = "skipped_renumber_family"
    SKIPPED_PREWRITE = "skipped_prewrite"
    FAILED_MISSING_PAYLOAD = "failed_missing_payload"
    FAILED_UNSUPPORTED_ACTION = "failed_unsupported_action"


class TimelineVersionDescendantPolicy(StrEnum):
    """How compile may index payload descendants after applying a delta."""

    ALL = "all"
    REQUESTED = "requested"
    NONE = "none"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineVersionDelta:
    """One proposed ProvisionVersion at an exact bound address.

    This is a version-construction result.  It does not mutate timelines
    or authorize mutation.
    """

    address: LegalAddress
    version: ProvisionVersion
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.address) is not LegalAddress:
            raise TypeError("address must be LegalAddress")
        if type(self.version) is not ProvisionVersion:
            raise TypeError("version must be ProvisionVersion")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineVersionDelta.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineVersionExecutionIssue:
    """Write-family construction residual.  Not a mutation authority."""

    kind: str
    message: str
    address: LegalAddress | None = None
    source_statute: str = ""
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind not in _VERSION_EXECUTION_ISSUE_KINDS:
            raise ValueError("kind must be a write-family version-execution issue")
        if type(self.message) is not str or not self.message.strip():
            raise ValueError("message must be a non-empty string")
        if self.address is not None and type(self.address) is not LegalAddress:
            raise TypeError("address must be LegalAddress or None")
        if type(self.source_statute) is not str:
            raise TypeError("source_statute must be a string")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError(
                "TimelineVersionExecutionIssue.replay_authorized is fixed false"
            )

    @property
    def authorizes_mutation(self) -> bool:
        return False


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelinePrestatePrefix:
    """Exact boundary in one shared actual append-order target history.

    This is a compact observation, not an imported proof. Receiving binds the
    whole shared history to original base/own outputs once, then each boundary.
    Broader transformed histories retain their exact run-local timeline value.
    """

    history: ProvisionTimeline
    version_count: int

    def __post_init__(self) -> None:
        if type(self.history) is not ProvisionTimeline:
            raise TypeError("prestate prefix requires its shared target history")
        if type(self.version_count) is not int or not 0 <= self.version_count <= len(self.history.versions):
            raise ValueError("prestate prefix boundary is outside its shared target history")

    @property
    def address(self) -> LegalAddress:
        return self.history.address


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineVersionExecution:
    """Actual outcome against one original occurrence and immediate prestate.

    The plan witness is captured before execution. No procedural work/binding/
    seed account is retained. Prestate is run-local evidence until its original
    order and output trace have been independently qualified at receiving.
    """

    occurrence_ref: TimelineInputOccurrenceRef
    plan_occurrence: TimelinePlanOperation | TimelinePlanEvent | None
    named_binding: TimelineNamedTargetBinding | None
    prestate: ProvisionTimeline | TimelinePrestatePrefix | None
    disposition: TimelineVersionExecutionDisposition
    write_address: LegalAddress | None = None
    deltas: tuple[TimelineVersionDelta, ...] = ()
    descendant_policy: TimelineVersionDescendantPolicy = TimelineVersionDescendantPolicy.NONE
    issues: tuple[TimelineVersionExecutionIssue, ...] = ()
    fold_issues: tuple[TimelineIssue, ...] = ()
    event_application: StandaloneEventPlanApplied | None = None

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    binds_targets: ClassVar[bool] = False
    seeds_versions: ClassVar[bool] = False

    def __post_init__(self) -> None:
        from lawvm.core.timeline_results import TimelineIssue

        if type(self.occurrence_ref) is not TimelineInputOccurrenceRef:
            raise TypeError("execution requires its original occurrence reference")
        if self.plan_occurrence is not None:
            plan = self.plan_occurrence
            if type(plan) is TimelinePlanOperation:
                coordinate = plan.reference.occurrence_index
                kind = TimelineInputPopulationKind.OPERATION_ROW
            elif type(plan) is TimelinePlanEvent:
                coordinate = plan.occurrence_coordinate
                kind = TimelineInputPopulationKind.TEMPORAL_EVENT
            else:
                raise TypeError("execution requires an exact consumed plan occurrence")
            if (
                coordinate != self.occurrence_ref.occurrence_coordinate
                or kind is not self.occurrence_ref.population_kind
            ):
                raise ValueError("consumed plan occurrence differs from the original input reference")
        if self.named_binding is not None and type(self.named_binding) is not TimelineNamedTargetBinding:
            raise TypeError("execution named binding must be exact")
        if self.prestate is not None and type(self.prestate) not in (ProvisionTimeline, TimelinePrestatePrefix):
            raise TypeError("execution prestate must be an exact timeline or absence")
        if type(self.prestate) is TimelinePrestatePrefix:
            TimelinePrestatePrefix.__post_init__(self.prestate)
        if type(self.disposition) is not TimelineVersionExecutionDisposition:
            raise TypeError("execution requires a closed returned disposition")
        if self.write_address is not None and type(self.write_address) is not LegalAddress:
            raise TypeError("execution write address must be exact")
        if type(self.deltas) is not tuple or any(type(delta) is not TimelineVersionDelta for delta in self.deltas):
            raise TypeError("execution deltas must be exact")
        if any(type(delta.address) is not LegalAddress or type(delta.version) is not ProvisionVersion for delta in self.deltas):
            raise TypeError("execution deltas require exact address/version values")
        if type(self.issues) is not tuple or any(
            type(issue) is not TimelineVersionExecutionIssue for issue in self.issues
        ):
            raise TypeError("execution issues must be exact")
        if type(self.fold_issues) is not tuple or any(type(issue) is not TimelineIssue for issue in self.fold_issues):
            raise TypeError("execution must retain typed raw fold issue observations")
        if type(self.descendant_policy) is not TimelineVersionDescendantPolicy:
            raise TypeError("execution descendant policy must be closed")
        if self.event_application is not None and type(self.event_application) is not StandaloneEventPlanApplied:
            raise TypeError("event execution must retain the exact returned application")
        if self.disposition is TimelineVersionExecutionDisposition.EXECUTED:
            if (
                self.write_address is None
                or len(self.deltas) != 1
                or self.deltas[0].address != self.write_address
                or self.issues
            ):
                raise ValueError("successful execution requires one own delta and no construction failure")
        elif self.deltas or self.descendant_policy is not TimelineVersionDescendantPolicy.NONE:
            raise ValueError("non-executed outcome cannot carry output deltas")
        if self.disposition in {
            TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD,
            TimelineVersionExecutionDisposition.FAILED_UNSUPPORTED_ACTION,
        }:
            if not self.issues:
                raise ValueError("failed execution must retain its construction issue")
        elif self.issues:
            raise ValueError("nonfailed execution cannot carry a construction failure")

    def executes_versions(self) -> bool:
        return self.disposition is TimelineVersionExecutionDisposition.EXECUTED

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineVersionExecutionAccount:
    """One original population, actual consumed plan, and flat outcomes."""

    complete_history_input_account: TimelineCompleteHistoryInputAccount
    original_operations: tuple[LegalOperation, ...]
    original_temporal_events: tuple[TemporalEvent, ...]
    prewrite_plan: IncumbentPrewritePlan
    operation_executions: tuple[TimelineVersionExecution, ...]
    event_executions: tuple[TimelineVersionExecution, ...]

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    binds_targets: ClassVar[bool] = False
    seeds_versions: ClassVar[bool] = False
    executes_versions: ClassVar[bool] = True

    def input_account(self) -> TimelineCompilationInputAccount:
        return self.complete_history_input_account.legacy_input_account

    def input_account_root(self) -> str:
        return self.input_account().account_root

    def __post_init__(self) -> None:
        from lawvm.core.timeline_results import TimelineCompilationInputAccount, TimelineCompleteHistoryInputAccount

        if type(self.complete_history_input_account) is not TimelineCompleteHistoryInputAccount:
            raise TypeError("execution history requires its captured complete input account")
        if type(self.input_account()) is not TimelineCompilationInputAccount:
            raise TypeError("execution history requires the captured original input account")
        if (
            len(self.original_operations) != self.input_account().operation_count
            or len(self.original_temporal_events) != self.input_account().temporal_event_count
        ):
            raise ValueError(
                "execution history original population does not match its independently captured input account"
            )
        if type(self.prewrite_plan) is not IncumbentPrewritePlan:
            raise TypeError("execution history requires its actual consumed plan")
        IncumbentPrewritePlan.__post_init__(self.prewrite_plan)
        for member in self.prewrite_plan.operation_members:
            coordinate = member.info.reference.occurrence_index
            if coordinate >= len(self.original_operations):
                raise ValueError("incumbent member is outside the original operation population")
            if member.selection_row is not None and member.selection_row.operation is not self.original_operations[coordinate]:
                raise ValueError("incumbent member changed its captured original operation")
        input_root = self.input_account_root()
        if self.prewrite_plan.input_account_root != input_root:
            raise ValueError("execution history plan names another original input")
        if any(type(operation) is not LegalOperation for operation in self.original_operations) or any(
            type(event) is not TemporalEvent for event in self.original_temporal_events
        ):
            raise TypeError("execution history requires exact original operation/event values")
        for originals, outcomes, kind in (
            (self.original_operations, self.operation_executions, TimelineInputPopulationKind.OPERATION_ROW),
            (self.original_temporal_events, self.event_executions, TimelineInputPopulationKind.TEMPORAL_EVENT),
        ):
            if (
                type(originals) is not tuple
                or type(outcomes) is not tuple
                or any(type(row) is not TimelineVersionExecution for row in outcomes)
            ):
                raise TypeError("execution history requires exact original and outcome tuples")
            refs = tuple(row.occurrence_ref for row in outcomes)
            if (
                len(refs) != len(originals)
                or {ref.occurrence_coordinate for ref in refs} != set(range(len(originals)))
                or any(ref.input_account_root != input_root or ref.population_kind is not kind for ref in refs)
            ):
                raise ValueError("execution history does not conserve the original occurrence population")
        for outcome in (*self.operation_executions, *self.event_executions):
            TimelineVersionExecution.__post_init__(outcome)
            plan = outcome.plan_occurrence
            if type(plan) is TimelinePlanEvent:
                expected = (
                    TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED
                    if plan.excluded_authority_context
                    else TimelineVersionExecutionDisposition.SKIPPED_NOT_REQUIRED
                )
                if (
                    outcome.disposition is not expected
                    or outcome.named_binding is not None
                    or outcome.prestate is not None
                ):
                    raise ValueError("event outcome contradicts its consumed plan")
                if outcome.event_application is not None and (not plan.standalone or plan.excluded_authority_context):
                    raise ValueError("event application contradicts its consumed standalone plan")
            elif type(plan) is TimelinePlanOperation:
                if outcome.event_application is not None:
                    raise ValueError("operation outcome cannot carry an event application")
                excluded = TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED
                withheld = TimelineVersionExecutionDisposition.SKIPPED_WITHHELD
                expected = (
                    excluded
                    if plan.disposition == "excluded_authority_context"
                    else withheld
                    if plan.disposition == "withheld"
                    else None
                )
                if (expected is not None and outcome.disposition is not expected) or (
                    expected is None and outcome.disposition in {excluded, withheld}
                ):
                    raise ValueError("operation outcome contradicts its consumed plan")
            if outcome.occurrence_ref.population_kind is TimelineInputPopulationKind.OPERATION_ROW:
                operation = self.original_operations[outcome.occurrence_ref.occurrence_coordinate]
                if outcome.disposition is TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD:
                    verb = "insert" if operation.action is StructuralAction.INSERT else "replace"
                    source = operation.source.statute_id if operation.source else "?"
                    address = outcome.write_address
                    expected_issue = TimelineVersionExecutionIssue(
                        kind=f"missing_{verb}_payload",
                        message=f"compile_timelines: skipping op from {source} — {verb} payload is missing for target {address}",
                        address=address,
                        source_statute=source,
                    )
                    if (
                        operation.payload is not None
                        or not (
                            operation.action
                            in {StructuralAction.INSERT, StructuralAction.REPLACE, StructuralAction.HEADING_REPLACE}
                            or is_text_patch_replace(operation)
                        )
                        or outcome.issues != (expected_issue,)
                    ):
                        raise ValueError("construction failure differs from its original operation")
                if outcome.disposition is TimelineVersionExecutionDisposition.FAILED_UNSUPPORTED_ACTION:
                    source = operation.source.statute_id if operation.source else "?"
                    expected_issue = TimelineVersionExecutionIssue(
                        kind="unsupported_text_action",
                        message=f"compile_timelines: rejecting text-level op from {source} — action {operation.action!r} is not executable in the node timeline lane",
                        address=outcome.write_address,
                        source_statute=source,
                    )
                    if (
                        operation.action
                        in {
                            StructuralAction.INSERT,
                            StructuralAction.REPLACE,
                            StructuralAction.HEADING_REPLACE,
                            StructuralAction.REPEAL,
                            StructuralAction.RENUMBER,
                        }
                        or is_text_patch_replace(operation)
                        or outcome.issues != (expected_issue,)
                    ):
                        raise ValueError("unsupported-action failure differs from its original operation")
        operations = {row.reference.occurrence_index: row for row in self.prewrite_plan.operations()}
        events = {row.occurrence_coordinate: row for row in self.prewrite_plan.events}
        if len(operations) != len(self.prewrite_plan.operations()) or len(events) != len(self.prewrite_plan.events):
            raise ValueError("consumed plan repeats an original occurrence coordinate")
        if set(operations) != set(range(len(self.original_operations))) or set(events) != set(
            range(len(self.original_temporal_events))
        ):
            raise ValueError("consumed plan does not conserve the original input population")
        for outcome in (*self.operation_executions, *self.event_executions):
            population = (
                operations
                if outcome.occurrence_ref.population_kind is TimelineInputPopulationKind.OPERATION_ROW
                else events
            )
            if outcome.plan_occurrence is not population.get(outcome.occurrence_ref.occurrence_coordinate):
                raise ValueError("execution outcome changed its captured consumed plan occurrence")
        planned = tuple(
            row.occurrence_ref.occurrence_coordinate
            for row in self.operation_executions
            if type(row.plan_occurrence) is TimelinePlanOperation and row.plan_occurrence.disposition == "planned"
        )
        if planned != tuple(ref.occurrence_index for ref in self.prewrite_plan.selected_operation_order):
            raise ValueError("execution outcomes do not reuse the actual consumed plan order")

def skip_timeline_version_execution(
    execution: TimelineVersionExecution,
    *,
    disposition: TimelineVersionExecutionDisposition,
    write_address: LegalAddress | None = None,
) -> TimelineVersionExecution:
    """Return a closed nonexecuted outcome without losing its original facts."""
    if disposition is TimelineVersionExecutionDisposition.EXECUTED:
        raise ValueError("skip cannot use the executed disposition")
    return dc_replace(execution, disposition=disposition, write_address=write_address)

def execute_timeline_version(
    execution: TimelineVersionExecution,
    operation: LegalOperation,
    *,
    write_address: LegalAddress,
    effective: str,
    enacted: str,
    temporal_expires: str,
    temporal_applicability: Sequence[ScopePredicate],
    operation_applicability: Sequence[ScopePredicate],
    replay_origin: ProvisionWriteOrigin | None,
    inherited_expires: str = "",
) -> TimelineVersionExecution:
    """Construct one write-family ProvisionVersion delta without mutating state.

    The executor does not plan, bind aliases, interpret source text, or
    authorize mutation.  RENUMBER stays skipped so compile can keep that
    family on its existing write path.
    """

    if type(execution) is not TimelineVersionExecution:
        raise TypeError("execution must be an exact original-bound outcome")
    if type(operation) is not LegalOperation:
        raise TypeError("operation must be an exact LegalOperation")
    if type(write_address) is not LegalAddress:
        raise TypeError("write_address must be LegalAddress")
    if type(effective) is not str:
        raise TypeError("effective must be a string")
    if type(enacted) is not str:
        raise TypeError("enacted must be a string")
    if type(temporal_expires) is not str:
        raise TypeError("temporal_expires must be a string")
    if type(inherited_expires) is not str:
        raise TypeError("inherited_expires must be a string")
    if replay_origin is not None and type(replay_origin) is not ProvisionWriteOrigin:
        raise TypeError("replay_origin must be ProvisionWriteOrigin or None")
    if (
        execution.named_binding is not None
        and execution.named_binding.bound_target is not None
        and execution.named_binding.bound_target != write_address
    ):
        raise ValueError("bound execution address must be the write address")

    if operation.action is StructuralAction.RENUMBER:
        return skip_timeline_version_execution(
            execution,
            disposition=TimelineVersionExecutionDisposition.SKIPPED_RENUMBER_FAMILY,
            write_address=write_address,
        )

    source_statute = operation.source.statute_id if operation.source else "?"
    if operation.action in (
        StructuralAction.REPLACE,
        StructuralAction.INSERT,
        StructuralAction.HEADING_REPLACE,
    ):
        content = operation.payload
    elif is_text_patch_replace(operation):
        content = operation.payload
    elif operation.action is StructuralAction.REPEAL:
        if _DETACHED_HORIZON_REPEAL_TAG in operation.provenance_tags:
            kind, label = write_address.path[-1] if write_address.path else ("section", "")
            content = IRNode(
                kind=IRNodeKind(kind),
                label=label or None,
                attrs={
                    "lawvm_repeal_placeholder": "1",
                    _DETACHED_HORIZON_REPEAL_ATTR: "1",
                },
            )
        else:
            content = None
    else:
        return dc_replace(
            execution,
            disposition=TimelineVersionExecutionDisposition.FAILED_UNSUPPORTED_ACTION,
            write_address=write_address,
            issues=(
                TimelineVersionExecutionIssue(
                    kind="unsupported_text_action",
                    message=(
                        "compile_timelines: rejecting text-level op from "
                        f"{source_statute} — action {operation.action!r} is not "
                        "executable in the node timeline lane"
                    ),
                    address=write_address,
                    source_statute=source_statute,
                ),
            ),
        )

    if operation.action is StructuralAction.INSERT and content is None:
        return dc_replace(
            execution,
            disposition=TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD,
            write_address=write_address,
            issues=(
                TimelineVersionExecutionIssue(
                    kind="missing_insert_payload",
                    message=(
                        f"compile_timelines: skipping op from {source_statute} — "
                        f"insert payload is missing for target {write_address}"
                    ),
                    address=write_address,
                    source_statute=source_statute,
                ),
            ),
        )
    if (
        operation.action in (StructuralAction.REPLACE, StructuralAction.HEADING_REPLACE)
        or is_text_patch_replace(operation)
    ) and content is None:
        return dc_replace(
            execution,
            disposition=TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD,
            write_address=write_address,
            issues=(
                TimelineVersionExecutionIssue(
                    kind="missing_replace_payload",
                    message=(
                        f"compile_timelines: skipping op from {source_statute} — "
                        f"replace payload is missing for target {write_address}"
                    ),
                    address=write_address,
                    source_statute=source_statute,
                ),
            ),
        )

    expires = temporal_expires
    if operation.action is StructuralAction.REPEAL:
        expires = ""
    repeal_placeholder = content_is_repeal_placeholder(content)
    if (
        not expires
        and (
            operation.action in (StructuralAction.REPLACE, StructuralAction.INSERT) or is_text_patch_replace(operation)
        )
        and not repeal_placeholder
    ):
        expires = inherited_expires
    variant_kind = "temporary" if expires else "permanent"
    applicability = tuple(temporal_applicability) if temporal_applicability else tuple(operation_applicability)
    version = ProvisionVersion(
        effective=effective,
        enacted=enacted,
        expires=expires,
        variant_kind=variant_kind,
        content=content,
        source=operation.source,
        operation_sequence=operation.sequence,
        applicability=list(applicability),
        content_hash=irnode_content_hash(content),
        replay_origin=replay_origin,
        snapshot_ownership=name_timeline_snapshot_ownership(
            content=content,
            named_ownership=operation.snapshot_ownership,
        ).value,
    )
    if operation.action is StructuralAction.REPLACE:
        descendant_policy = TimelineVersionDescendantPolicy.ALL
    elif operation.action is StructuralAction.INSERT:
        descendant_policy = TimelineVersionDescendantPolicy.REQUESTED
    else:
        descendant_policy = TimelineVersionDescendantPolicy.NONE
    return dc_replace(
        execution,
        disposition=TimelineVersionExecutionDisposition.EXECUTED,
        write_address=write_address,
        deltas=(TimelineVersionDelta(address=write_address, version=version),),
        descendant_policy=descendant_policy,
    )

class TimelineSnapshotOwnership(StrEnum):
    """How one indexed version owns its descendant surface."""

    COMPLETE_SUBTREE = "complete_subtree"
    SPARSE_OVERLAY = "sparse_overlay"
    NODE_ONLY = "node_only"
    TOMBSTONE = "tombstone"
    UNRESOLVED = "unresolved"


def name_timeline_snapshot_ownership(
    *,
    content: IRNode | None,
    completeness_kind: str = "",
    tail_policy: str = "",
    named_ownership: str = "unresolved",
) -> TimelineSnapshotOwnership:
    """Name snapshot ownership from typed completeness, never from attrs."""

    if content is None or (
        type(content) is IRNode and content_is_repeal_placeholder(content)
    ):
        return TimelineSnapshotOwnership.TOMBSTONE
    if named_ownership in {
        TimelineSnapshotOwnership.COMPLETE_SUBTREE,
        TimelineSnapshotOwnership.SPARSE_OVERLAY,
        TimelineSnapshotOwnership.NODE_ONLY,
        TimelineSnapshotOwnership.TOMBSTONE,
    }:
        return TimelineSnapshotOwnership(named_ownership)
    if (
        completeness_kind == "complete"
        and tail_policy == "replace_if_target_scope_requires"
    ):
        return TimelineSnapshotOwnership.COMPLETE_SUBTREE
    if completeness_kind.startswith("sparse"):
        return TimelineSnapshotOwnership.SPARSE_OVERLAY
    return TimelineSnapshotOwnership.NODE_ONLY


def classify_timeline_snapshot_ownership(
    version: ProvisionVersion,
) -> TimelineSnapshotOwnership:
    """Name snapshot ownership from the version's typed field."""

    if type(version) is not ProvisionVersion:
        raise TypeError("version must be an exact ProvisionVersion")
    return name_timeline_snapshot_ownership(
        content=version.content,
        named_ownership=version.snapshot_ownership,
    )


class TimelineVersionIndexDisposition(StrEnum):
    """Whether one executed bound item was indexed at its landed address."""

    INDEXED = "indexed"
    SKIPPED_UNBOUND = "skipped_unbound"
    SKIPPED_WITHHELD = "skipped_withheld"
    SKIPPED_EXCLUDED = "skipped_excluded"
    SKIPPED_UNAVAILABLE = "skipped_unavailable"
    SKIPPED_NOT_REQUIRED = "skipped_not_required"
    SKIPPED_RENUMBER_FAMILY = "skipped_renumber_family"
    SKIPPED_PREWRITE = "skipped_prewrite"
    SKIPPED_FAILED = "skipped_failed"


_INDEX_DISPOSITION_BY_EXECUTION = {
    TimelineVersionExecutionDisposition.SKIPPED_UNBOUND: (
        TimelineVersionIndexDisposition.SKIPPED_UNBOUND
    ),
    TimelineVersionExecutionDisposition.SKIPPED_WITHHELD: (
        TimelineVersionIndexDisposition.SKIPPED_WITHHELD
    ),
    TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED: (
        TimelineVersionIndexDisposition.SKIPPED_EXCLUDED
    ),
    TimelineVersionExecutionDisposition.SKIPPED_UNAVAILABLE: (
        TimelineVersionIndexDisposition.SKIPPED_UNAVAILABLE
    ),
    TimelineVersionExecutionDisposition.SKIPPED_NOT_REQUIRED: (
        TimelineVersionIndexDisposition.SKIPPED_NOT_REQUIRED
    ),
    TimelineVersionExecutionDisposition.SKIPPED_RENUMBER_FAMILY: (
        TimelineVersionIndexDisposition.SKIPPED_RENUMBER_FAMILY
    ),
    TimelineVersionExecutionDisposition.SKIPPED_PREWRITE: (
        TimelineVersionIndexDisposition.SKIPPED_PREWRITE
    ),
    TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD: (
        TimelineVersionIndexDisposition.SKIPPED_FAILED
    ),
    TimelineVersionExecutionDisposition.FAILED_UNSUPPORTED_ACTION: (
        TimelineVersionIndexDisposition.SKIPPED_FAILED
    ),
}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineVersionIndexItem:
    """One executed item's landed ProvisionVersion at an owned address."""

    execution: TimelineVersionExecution
    disposition: TimelineVersionIndexDisposition
    address: LegalAddress | None = None
    version: ProvisionVersion | None = None
    snapshot_ownership: TimelineSnapshotOwnership | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.execution) is not TimelineVersionExecution:
            raise TypeError("execution must be an exact TimelineVersionExecution")
        if type(self.disposition) is not TimelineVersionIndexDisposition:
            raise TypeError("disposition must be TimelineVersionIndexDisposition")
        if self.address is not None and type(self.address) is not LegalAddress:
            raise TypeError("address must be LegalAddress or None")
        if self.version is not None and type(self.version) is not ProvisionVersion:
            raise TypeError("version must be ProvisionVersion or None")
        if (
            self.snapshot_ownership is not None
            and type(self.snapshot_ownership) is not TimelineSnapshotOwnership
        ):
            raise TypeError("snapshot_ownership must be TimelineSnapshotOwnership or None")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineVersionIndexItem.replay_authorized is fixed false")
        if self.disposition is TimelineVersionIndexDisposition.INDEXED:
            if self.address is None or self.version is None:
                raise ValueError("indexed item must carry an address and ProvisionVersion")
            if self.snapshot_ownership is None:
                raise ValueError("indexed item must name snapshot ownership")
            if self.snapshot_ownership is TimelineSnapshotOwnership.UNRESOLVED:
                raise ValueError("indexed item cannot leave snapshot ownership unresolved")
            if self.execution.disposition is not TimelineVersionExecutionDisposition.EXECUTED:
                raise ValueError("indexed item must reuse an executed version")
            if self.execution.write_address != self.address:
                raise ValueError("indexed address must reuse the executed write address")
            if self.execution.deltas[0].version is not self.version:
                raise ValueError("indexed version must reuse the executed delta")
        elif (
            self.address is not None
            or self.version is not None
            or self.snapshot_ownership is not None
        ):
            raise ValueError("non-indexed item cannot carry a version assignment")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    def binds_targets(self) -> bool:
        return False

    def seeds_versions(self) -> bool:
        return False

    def executes_versions(self) -> bool:
        return False

    def indexes_versions(self) -> bool:
        return self.disposition is TimelineVersionIndexDisposition.INDEXED


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineVersionIndexAccount:
    """Typed index of already-executed bound versions.

    EXECUTED items cite the landed ProvisionVersion at the write address.
    The account does not execute, seed, bind, or authorize mutation.
    """

    execution_account: TimelineVersionExecutionAccount
    input_account_root: str
    operation_items: tuple[TimelineVersionIndexItem, ...]
    event_items: tuple[TimelineVersionIndexItem, ...]
    replay_authorized: bool = False

    def __post_init__(
        self,
        _item_type: type[TimelineVersionIndexItem] = TimelineVersionIndexItem,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        if type(self.execution_account) is not TimelineVersionExecutionAccount:
            raise TypeError("execution_account must be an exact TimelineVersionExecutionAccount")
        _require_root(self.input_account_root)
        if self.input_account_root != self.execution_account.input_account_root():
            raise ValueError("version-index account must reuse the execution-account root")
        if type(self.operation_items) is not tuple or any(
            type(item) is not _item_type for item in self.operation_items
        ):
            raise TypeError("operation_items must contain exact TimelineVersionIndexItem values")
        if type(self.event_items) is not tuple or any(
            type(item) is not _item_type for item in self.event_items
        ):
            raise TypeError("event_items must contain exact TimelineVersionIndexItem values")
        if tuple(item.execution for item in self.operation_items) != self.execution_account.operation_executions:
            raise ValueError("operation index items must conserve executions in execution order")
        if tuple(item.execution for item in self.event_items) != self.execution_account.event_executions:
            raise ValueError("event index items must conserve executions in execution order")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineVersionIndexAccount.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    def binds_targets(self) -> bool:
        return False

    def seeds_versions(self) -> bool:
        return False

    def executes_versions(self) -> bool:
        return False

    def indexes_versions(self) -> bool:
        return True

    def names_snapshot_ownership(self) -> bool:
        return True


_PRODUCED_VERSION_ROW_IDENTITY_SCHEMA = (
    "timeline.produced_version_row_identity.internal.v4"
)
_OUTPUT_SUBJECT_IDENTITY_SCHEMA = "timeline.produced_version_output_subject.internal.v3"
_OUTPUT_KEY_SCHEMA = "timeline.output_key.internal.v2"
_INTRINSIC_FINAL_VERSION_SCHEMA = "timeline.intrinsic_final_version.internal.v2"
_PRODUCED_VERSION_ROW_SCHEMA = "timeline.produced_version_row.internal.v4"
_PRODUCED_VERSION_POPULATION_SCHEMA = (
    "timeline.produced_version_population.internal.v3"
)
_PRODUCTION_JOIN_SCHEMA = "timeline.version_production_join.internal.v3"
_ENRICHMENT_JOIN_SCHEMA = "timeline.version_enrichment_join.internal.v3"






_RECONCILIATION_RECEIPT_SCHEMA = (
    "timeline.version_reconciliation_receipt.internal.v3"
)
_FINAL_MAP_OCCURRENCE_SCHEMA = "timeline.final_output_occurrence.internal.v2"
_BASE_VERSION_PRODUCER_SCHEMA = "timeline.base_version_producer.internal.v3"
_OPERATION_VERSION_PRODUCER_SCHEMA = (
    "timeline.operation_version_producer.internal.v3"
)
_TEMPORAL_EVENT_VERSION_PRODUCER_SCHEMA = (
    "timeline.temporal_event_version_producer.internal.v3"
)
_MIGRATION_VERSION_PRODUCER_SCHEMA = (
    "timeline.migration_version_producer.internal.v1"
)
_COMMITTED_CONTRIBUTION_VERSION_PRODUCER_SCHEMA = (
    "timeline.committed_contribution_version_producer.internal.v1"
)
_DECLARED_PRODUCER_POPULATION_SCHEMA = (
    "timeline.declared_producer_population.internal.v3"
)
TIMELINE_VALUE_MAP_ROOT_SCHEMA = "timeline.value_map_root.internal.v1"
TIMELINE_VALUE_MAP_ROOT_PROFILE = (
    "timeline.value_map.canonical_address_final_version_commitments.v1"
)
TIMELINE_OCCURRENCE_MAPPING_ROOT_SCHEMA = (
    "timeline.occurrence_mapping_root.internal.v1"
)
TIMELINE_OCCURRENCE_MAPPING_ROOT_PROFILE = (
    "timeline.occurrence_mapping.coordinate_output_commitment.v1"
)
TIMELINE_OUTPUT_ACCOUNT_ROOT_SCHEMA = (
    "timeline.output_account_root.internal.v7"
)
TIMELINE_OUTPUT_ACCOUNT_ROOT_PROFILE = (
    "timeline.output_account.complete_declared_output_account.v7"
)
TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_SCHEMA = (
    "timeline.output_account_root.internal.v8"
)
TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_PROFILE = (
    "timeline.output_account.complete_declared_output_account.checked_history_zero_only.v8"
)
TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA = (
    "timeline.output_account_root.internal.v9"
)
TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE = (
    "timeline.output_account.complete_declared_output_account.checked_history_composition.v9"
)
TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA = (
    "timeline.output_account_root.internal.v10"
)
TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE = (
    "timeline.output_account.complete_declared_output_account.checked_history_composition.v10"
)
TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA = (
    "timeline.output_account_root.internal.v11"
)
TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE = (
    "timeline.output_account.complete_declared_output_account."
    "checked_history_zero_wave_influence.v11"
)
TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_SCHEMA = (
    "timeline.output_account_root.internal.v12"
)
TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_PROFILE = (
    "timeline.output_account.complete_declared_output_account."
    "ordinary_history_composition.v1"
)
TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_ROOT_SCHEMA = (
    "timeline.output_account_root.internal.v13"
)
TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_ROOT_PROFILE = (
    "timeline.output_account.complete_declared_output_account."
    "checked_history_single_wave_sibling_source_negative.v13"
)
TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_POPULATION_ROOT_SCHEMA = (
    "timeline.output_account_root.internal.v14"
)
TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_POPULATION_ROOT_PROFILE = (
    "timeline.output_account.complete_declared_output_account."
    "checked_history_zero_wave_influence_population.v14"
)
TIMELINE_CHECKED_HISTORY_ZERO_WAVE_RETAINED_INFLUENCE_SCHEMA = (
    "timeline.checked_history_zero_wave_retained_influence.internal.v1"
)
TIMELINE_CHECKED_HISTORY_ZERO_WAVE_RETAINED_INFLUENCE_ACCOUNT_SCHEMA = (
    "timeline.checked_history_zero_wave_retained_influence_account.internal.v1"
)
TIMELINE_CHECKED_HISTORY_ZERO_WAVE_RETAINED_INFLUENCE_POPULATION_SCHEMA = (
    "timeline.checked_history_zero_wave_retained_influence_population.internal.v1"
)
TIMELINE_CHECKED_HISTORY_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_SCHEMA = (
    "timeline.checked_history_single_wave_sibling_source_negative.internal.v1"
)
_TIMELINE_FROZEN_SERVING_VALUE_MAP_SCHEMA = (
    "timeline.frozen_serving_value_map.internal.v1"
)
_TIMELINE_FROZEN_DECLARED_POPULATION_SCHEMA = (
    "timeline.frozen_declared_producer_population.internal.v1"
)
_TIMELINE_FROZEN_PRODUCED_OUTPUT_SCHEMA = (
    "timeline.frozen_produced_output_ledger.internal.v2"
)
_TIMELINE_FROZEN_TRANSFORMATION_SCHEMA = (
    "timeline.frozen_transformation_population.internal.v2"
)
_TIMELINE_FROZEN_WRITER_RECEIPT_SCHEMA = (
    "timeline.frozen_writer_coordinate_receipt_population.internal.v3"
)
_TIMELINE_FROZEN_RECONCILIATION_SCHEMA = (
    "timeline.frozen_reconciliation_receipt_population.internal.v1"
)
_TIMELINE_FROZEN_STANDALONE_PLANNING_INPUT_SCHEMA = (
    "timeline.frozen_standalone_planning_input_population.internal.v2"
)
_TIMELINE_STANDALONE_PLANNING_INPUT_SCHEMA = (
    "timeline.standalone_event.planning_input.internal.v2"
)
_TIMELINE_FROZEN_APPLICATION_SCHEMA = (
    "timeline.frozen_standalone_event_terminal_population.internal.v5"
)
_TIMELINE_FROZEN_RESIDUAL_SCHEMA = (
    "timeline.frozen_output_residual_population.internal.v3"
)
_TIMELINE_FROZEN_COVERAGE_SCHEMA = (
    "timeline.frozen_output_account_coverage.internal.v1"
)
# V4 commits the total producer-identity join (status, residuals, and
# occurrence_id) instead of an optional occurrence_id alone. The carrier is
# internal and unpersisted, with no public consumer or durable schema freeze.
_PRODUCER_IDENTITY_PLAN_UNAVAILABLE_RESIDUAL = (
    "TIMELINE_HISTORY_PRODUCER_IDENTITY_PLAN_UNAVAILABLE"
)
_PRODUCER_IDENTITY_JOIN_MISSING_RESIDUAL = (
    "TIMELINE_HISTORY_PRODUCER_IDENTITY_JOIN_MISSING"
)






_CANDIDATE_ADDRESS_PROJECTION_FIELDS = frozenset(
    {"path", "special", "ordinals", "root", "identity_token"}
)
_CANDIDATE_SOURCE_ANCHOR_PROJECTION_FIELDS = frozenset(
    {
        "source_artifact_id",
        "span_unit",
        "byte_offset",
        "byte_len",
        "quote_hash",
    }
)














type _StructuralAddressProjectionValue = (
    str | None | list[list[str]] | list[list[int]]
)
type _StructuralAddressProjection = dict[str, _StructuralAddressProjectionValue]


def _address_structural_identity(
    address: LegalAddress | None,
    _validate_address: Callable[[LegalAddress], LegalAddress] = (
        require_exact_legal_address_projection
    ),
    _kind_string: Callable[[IRNodeKind | str], str] = kind_str,
    _identity_token: Callable[[LegalAddress], str] = (
        legal_address_identity_token
    ),
) -> _StructuralAddressProjection | None:
    """Return a lossless structural address projection retaining ordinals.

    ``LegalAddress.__str__`` omits sparse ordinals; candidate identity must
    retain every identity-bearing axis including ordinals and compartment
    root. ``identity_token`` is retained for committed compatibility but is
    non-injective for delimiter-bearing labels; the other fields are the
    checked structural identity axes.
    """

    if address is None:
        return None
    _validate_address(address)
    return {
        "path": [[_kind_string(kind), label] for kind, label in address.path],
        "special": address.special.value if address.special is not None else None,
        "ordinals": [list(pair) for pair in address.ordinals],
        "root": address.root,
        "identity_token": _identity_token(address),
    }


class _ReplayOriginProjection(NamedTuple):
    """Stable named projection of one replay-write origin."""

    op_id: str | None
    action: str | None
    original_target: _StructuralAddressProjection | None
    landed_target: _StructuralAddressProjection | None
    declared_destination: _StructuralAddressProjection | None
    resolved_effective: str | None


def _applicability_projection(
    predicates: Sequence[ScopePredicate],
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Project one ordered applicability sequence without dropping repeats."""

    rows: list[tuple[str, tuple[str, ...]]] = []
    for index, predicate in enumerate(predicates):
        if type(predicate) is not ScopePredicate:
            raise TypeError(
                "timeline applicability predicates must be exact "
                f"ScopePredicate values (index={index})"
            )
        if type(predicate.dimension) is not str or not predicate.dimension:
            raise TypeError(
                "timeline applicability dimension must be a non-empty exact str "
                f"(index={index})"
            )
        if type(predicate.includes) is not frozenset or any(
            type(value) is not str or not value
            for value in predicate.includes
        ):
            raise TypeError(
                "timeline applicability includes must be an exact frozenset "
                f"of exact strings, each non-empty (index={index})"
            )
        rows.append((predicate.dimension, tuple(sorted(predicate.includes))))
    return tuple(rows)


def _replay_origin_projection(
    replay_origin: ProvisionWriteOrigin | None,
    _project_address: Callable[
        [LegalAddress | None], _StructuralAddressProjection | None
    ] = _address_structural_identity,
    _origin_type: type[ProvisionWriteOrigin] = ProvisionWriteOrigin,
    _action_type: type[StructuralAction] = StructuralAction,
) -> _ReplayOriginProjection:
    if replay_origin is None:
        return _ReplayOriginProjection(
            op_id=None,
            action=None,
            original_target=None,
            landed_target=None,
            declared_destination=None,
            resolved_effective=None,
        )
    if type(replay_origin) is not _origin_type:
        raise TypeError("replay_origin must be exactly ProvisionWriteOrigin or None")
    if type(replay_origin.op_id) is not str:
        raise TypeError("ProvisionWriteOrigin.op_id must be an exact str")
    if type(replay_origin.action) is not _action_type:
        raise TypeError("ProvisionWriteOrigin.action must be exactly StructuralAction")
    if type(replay_origin.resolved_effective) is not str:
        raise TypeError(
            "ProvisionWriteOrigin.resolved_effective must be an exact str"
        )
    return _ReplayOriginProjection(
        op_id=replay_origin.op_id,
        action=replay_origin.action.value,
        original_target=_project_address(replay_origin.original_target),
        landed_target=_project_address(replay_origin.landed_target),
        declared_destination=_project_address(replay_origin.declared_destination),
        resolved_effective=replay_origin.resolved_effective or None,
    )












def _temporal_event_root_from_ordered_events(
    events: tuple[TemporalEvent, ...],
    _project_event: Callable[[TemporalEvent], JsonValue] = (
        _timeline_input_temporal_event_projection
    ),
    _rows_root: Callable[[str, list[JsonValue]], str] = (
        _timeline_input_rows_root
    ),
    _event_type: type[TemporalEvent] = TemporalEvent,
    _projection_error_type: type[TimelineIdentityProjectionError] = (
        TimelineIdentityProjectionError
    ),
) -> str:
    """Recompute the legacy, order-independent input-account temporal-event
    root from the exact event tuple (byte-stable compatibility projection).

    Uses the same sorted-row projection and population-root owner as
    ``_build_timeline_compilation_input_account``
    (``_timeline_input_rows_root``) so it stays byte-identical to
    ``TimelineCompilationInputAccount.temporal_event_root`` for any tuple
    carrying the same rows, regardless of order. This root is deliberately
    not order-sensitive: a same-count reordering of two distinct events
    retains it unchanged, so it cannot alone detect a reordered event. The
    order-sensitive join is :func:`_ordered_temporal_event_root_from_tuple`.
    """

    temporal_rows: list[JsonValue] = []
    for event in events:
        try:
            temporal_rows.append(_project_event(event))
        except _projection_error_type:
            raise
        except (TypeError, ValueError):
            if type(event) is _event_type:
                temporal_rows.append(
                    {
                        "event_id": event.event_id,
                        "kind": event.kind,
                        "effective": event.effective,
                        "projection_status": "unavailable",
                    }
                )
            else:
                raise
    return _rows_root(
        "lawvm.timeline_input.temporal_events.v1", temporal_rows
    )


def _ordered_temporal_event_root_from_tuple(
    events: tuple[TemporalEvent, ...],
    _population_root: Callable[[tuple[TemporalEvent, ...]], str] = (
        _ordered_temporal_event_population_root
    ),
) -> str:
    """Recompute the domain-separated, order-sensitive event root.

    Delegates to the one owner of this root
    (``TimelineCompleteHistoryInputAccount``'s
    ``_ordered_temporal_event_population_root``) so the population and the
    complete-history-input account can never diverge on how the root is
    computed.
    """

    return _population_root(events)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineHistoryEventOccurrencePopulation:
    """Typed temporal-event population joined to compile accounts.

    ``population_root`` is the domain-separated, order-sensitive root over
    the exact canonical event tuple: callers cannot supply a foreign
    same-count substitution or a same-set reordering while retaining a prior
    account root.
    ``legacy_population_root`` is retained solely as the byte-stable,
    order-independent compatibility projection joined against
    ``TimelineCompilationInputAccount.temporal_event_root``.
    """

    events: tuple[TemporalEvent, ...]
    row_count: int
    population_root: str
    legacy_population_root: str
    complete_history_input_root: str
    input_account_root: str

    def __post_init__(
        self,
        _ordered_root: Callable[[tuple[TemporalEvent, ...]], str] = (
            _ordered_temporal_event_root_from_tuple
        ),
        _legacy_root: Callable[[tuple[TemporalEvent, ...]], str] = (
            _temporal_event_root_from_ordered_events
        ),
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        if type(self.events) is not tuple or any(
            type(event) is not TemporalEvent for event in self.events
        ):
            raise TypeError(
                "TimelineHistoryEventOccurrencePopulation.events must be a "
                "tuple of TemporalEvent"
            )
        if type(self.row_count) is not int or self.row_count < 0:
            raise ValueError(
                "TimelineHistoryEventOccurrencePopulation.row_count must be a "
                "non-negative int"
            )
        if self.row_count != len(self.events):
            raise ValueError(
                "TimelineHistoryEventOccurrencePopulation.row_count must equal "
                "len(events)"
            )
        _require_root(self.population_root)
        _require_root(self.legacy_population_root)
        _require_root(self.complete_history_input_root)
        _require_root(self.input_account_root)
        expected_population_root = _ordered_root(self.events)
        if self.population_root != expected_population_root:
            raise ValueError(
                "TimelineHistoryEventOccurrencePopulation.population_root does "
                "not join its exact ordered event tuple"
            )
        expected_legacy_root = _legacy_root(self.events)
        if self.legacy_population_root != expected_legacy_root:
            raise ValueError(
                "TimelineHistoryEventOccurrencePopulation.legacy_population_root "
                "does not join its exact event tuple's byte-stable "
                "compatibility projection"
            )

    @classmethod
    def build(
        cls,
        *,
        events: tuple[TemporalEvent, ...],
        complete_history_input_root: str,
        input_account_root: str,
        _ordered_root: Callable[[tuple[TemporalEvent, ...]], str] = (
            _ordered_temporal_event_root_from_tuple
        ),
        _legacy_root: Callable[[tuple[TemporalEvent, ...]], str] = (
            _temporal_event_root_from_ordered_events
        ),
    ) -> TimelineHistoryEventOccurrencePopulation:
        return cls(
            events=events,
            row_count=len(events),
            population_root=_ordered_root(events),
            legacy_population_root=_legacy_root(events),
            complete_history_input_root=complete_history_input_root,
            input_account_root=input_account_root,
        )






class TimelineProducedVersionOutputRole(StrEnum):
    """Semantic write-lane for one compile-owned ``ProvisionVersion`` row."""

    BASE_STRUCTURAL_SEED = "base_structural_seed"
    BASE_TITLE_OR_FACET_SEED = "base_title_or_facet_seed"
    OPERATION_PRIMARY = "operation_primary"
    PAYLOAD_DESCENDANT = "payload_descendant"
    RENUMBER_SOURCE = "renumber_source"
    RENUMBER_DESTINATION = "renumber_destination"
    ANCESTOR_DERIVED_DESCENDANT = "ancestor_derived_descendant"
    TEMPORAL_EVENT_OUTPUT = "temporal_event_output"
    COMMITTED_CONTRIBUTION_PRIMARY = "committed_contribution_primary"


@final
class TimelineProducerIdentityCollisionError(ValueError):
    """Two declared input occurrences have one intrinsic producer identity."""

    def __init__(
        self,
        *,
        producer_root: str,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        self.producer_root = _require_root(producer_root)
        super().__init__(
            "declared producer population contains a duplicate producer root: "
            f"{producer_root}"
        )


@final
class TimelineOutputKeyCollisionError(ValueError):
    """Two produced occurrences claim the same intrinsic output key."""

    def __init__(
        self,
        *,
        output_key_root: str,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        self.output_key_root = _require_root(output_key_root)
        super().__init__(f"duplicate intrinsic OutputKey: {output_key_root}")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class BaseVersionProducer:
    input_occurrence_ref: TimelineInputOccurrenceRef
    base_occurrence_root: str
    terminal_receipt_root: str
    seed_kind: Literal["structural", "title_or_facet"]
    producer_root: str = field(
        init=False,
        repr=False,
        compare=False,
        hash=False,
    )

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _BASE_VERSION_PRODUCER_SCHEMA,
    ) -> None:
        if type(self.input_occurrence_ref) is not TimelineInputOccurrenceRef:
            raise TypeError("input_occurrence_ref must be TimelineInputOccurrenceRef")
        _require_root(self.base_occurrence_root)
        _require_root(self.terminal_receipt_root)
        if type(self.seed_kind) is not str:
            raise TypeError("seed_kind must be an exact str")
        if self.seed_kind not in {"structural", "title_or_facet"}:
            raise ValueError("seed_kind must be structural or title_or_facet")
        object.__setattr__(
            self,
            "producer_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "base_occurrence_root": self.base_occurrence_root,
                    "terminal_receipt_root": self.terminal_receipt_root,
                    "seed_kind": self.seed_kind,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationVersionProducer:
    input_occurrence_ref: TimelineInputOccurrenceRef
    operation_occurrence_root: str
    execution_terminal_receipt_root: str
    candidate_occurrence_root: str
    producer_root: str = field(
        init=False,
        repr=False,
        compare=False,
        hash=False,
    )

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _OPERATION_VERSION_PRODUCER_SCHEMA,
    ) -> None:
        if type(self.input_occurrence_ref) is not TimelineInputOccurrenceRef:
            raise TypeError("input_occurrence_ref must be TimelineInputOccurrenceRef")
        _require_root(self.operation_occurrence_root)
        _require_root(self.execution_terminal_receipt_root)
        _require_root(self.candidate_occurrence_root)
        if (
            self.input_occurrence_ref.population_kind
            is not TimelineInputPopulationKind.OPERATION_ROW
        ):
            raise ValueError(
                "OperationVersionProducer requires an operation-row occurrence ref"
            )
        object.__setattr__(
            self,
            "producer_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "operation_occurrence_root": self.operation_occurrence_root,
                    "execution_terminal_receipt_root": self.execution_terminal_receipt_root,
                    "candidate_occurrence_root": self.candidate_occurrence_root,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TemporalEventVersionProducer:
    event_occurrence_ref: TimelineInputOccurrenceRef
    event_occurrence_root: str
    producer_root: str = field(
        init=False,
        repr=False,
        compare=False,
        hash=False,
    )

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _TEMPORAL_EVENT_VERSION_PRODUCER_SCHEMA,
    ) -> None:
        if type(self.event_occurrence_ref) is not TimelineInputOccurrenceRef:
            raise TypeError("event_occurrence_ref must be TimelineInputOccurrenceRef")
        _require_root(self.event_occurrence_root)
        if (
            self.event_occurrence_ref.population_kind
            is not TimelineInputPopulationKind.TEMPORAL_EVENT
        ):
            raise ValueError(
                "TemporalEventVersionProducer requires a temporal-event occurrence ref"
            )
        object.__setattr__(
            self,
            "producer_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "event_occurrence_root": self.event_occurrence_root,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MigrationVersionProducer:
    """Declared-but-empty migration arm of the closed producer sum.

    The five-partition producer population names this arm structurally so the
    producer sum is closed, but the current profile requires its declared
    population to be exactly empty: no workspace writer path accepts it, and
    populating it belongs to the later migration family gate. The producer
    root is accounting identity only and grants no replay authority.
    """

    migration_occurrence_root: str
    producer_root: str = field(
        init=False,
        repr=False,
        compare=False,
        hash=False,
    )

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _MIGRATION_VERSION_PRODUCER_SCHEMA,
    ) -> None:
        _require_root(self.migration_occurrence_root)
        object.__setattr__(
            self,
            "producer_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "migration_occurrence_root": self.migration_occurrence_root,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CommittedContributionVersionProducer:
    """Committed-contribution arm of the closed producer sum.

    Structurally present so the producer sum is closed. Default compile still
    declares this partition empty. A CORE-1-agreed private opt-in may
    declare a nonempty population; declaration authorizes nothing.
    It deliberately does not carry a
    :class:`TimelineInputOccurrenceRef` because the executable input-population
    enum would make a committed contribution look executable. The producer
    root grants no replay authority.
    """

    contribution_occurrence_root: str
    producer_root: str = field(
        init=False,
        repr=False,
        compare=False,
        hash=False,
    )

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _COMMITTED_CONTRIBUTION_VERSION_PRODUCER_SCHEMA,
    ) -> None:
        _require_root(self.contribution_occurrence_root)
        object.__setattr__(
            self,
            "producer_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "contribution_occurrence_root": self.contribution_occurrence_root,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineDeclaredProducerPopulation:
    """Immutable five-partition producer denominator declared before writes.

    The workspace admits a produced-version write only for a member of this
    population, so the complete producer universe is fixed before the first
    map mutation. The migration partition is structurally present and must be
    exactly empty in the current profile: it has no callable writer path and
    no replay authority until its later family gate. The committed-contribution
    partition may be nonempty for the private checked-history landing path;
    declaring a producer authorizes nothing and only fixes the accounting
    denominator a write must already belong to.
    """

    base: tuple[BaseVersionProducer, ...]
    operation: tuple[OperationVersionProducer, ...]
    temporal_event: tuple[TemporalEventVersionProducer, ...]
    migration: tuple[MigrationVersionProducer, ...]
    committed_contribution: tuple[CommittedContributionVersionProducer, ...]
    population_root: str = field(
        init=False,
        repr=False,
        compare=False,
        hash=False,
    )

    def __post_init__(
        self,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _DECLARED_PRODUCER_POPULATION_SCHEMA,
    ) -> None:
        partitions = (
            ("base", self.base, BaseVersionProducer),
            ("operation", self.operation, OperationVersionProducer),
            ("temporal_event", self.temporal_event, TemporalEventVersionProducer),
            ("migration", self.migration, MigrationVersionProducer),
            (
                "committed_contribution",
                self.committed_contribution,
                CommittedContributionVersionProducer,
            ),
        )
        for name, members, expected in partitions:
            if type(members) is not tuple:
                raise TypeError(f"{name} partition must be a tuple")
            for member in members:
                if type(member) is not expected:
                    raise TypeError(
                        f"{name} partition must contain only {expected.__name__}"
                    )
        if self.migration:
            raise ValueError(
                "the migration partition is declared but must be exactly empty"
            )
        contribution_occurrence_roots = tuple(
            producer.contribution_occurrence_root
            for producer in self.committed_contribution
        )
        if len(contribution_occurrence_roots) != len(set(contribution_occurrence_roots)):
            raise ValueError(
                "declared producer population contains a duplicate contribution "
                "occurrence root"
            )
        roots = [
            producer.producer_root
            for producer in (
                *self.base,
                *self.operation,
                *self.temporal_event,
                *self.committed_contribution,
            )
        ]
        if len(roots) != len(set(roots)):
            duplicate_root = next(
                root for root in roots if roots.count(root) > 1
            )
            raise TimelineProducerIdentityCollisionError(
                producer_root=duplicate_root
            )
        operation_coordinates = tuple(
            producer.input_occurrence_ref.occurrence_coordinate
            for producer in self.operation
        )
        if len(operation_coordinates) != len(set(operation_coordinates)):
            raise ValueError(
                "declared producer population contains a duplicate operation "
                "occurrence coordinate"
            )
        temporal_event_refs = tuple(
            producer.event_occurrence_ref for producer in self.temporal_event
        )
        if len(temporal_event_refs) != len(set(temporal_event_refs)):
            raise ValueError(
                "declared producer population contains a duplicate temporal-event "
                "occurrence ref"
            )
        object.__setattr__(
            self,
            "population_root",
            _identity_hash(
                {
                    "schema": _schema,
                    "base": sorted(
                        producer.producer_root for producer in self.base
                    ),
                    "operation": sorted(
                        producer.producer_root for producer in self.operation
                    ),
                    "temporal_event": sorted(
                        producer.producer_root for producer in self.temporal_event
                    ),
                    "migration": sorted(
                        producer.producer_root for producer in self.migration
                    ),
                    "committed_contribution": sorted(
                        producer.producer_root
                        for producer in self.committed_contribution
                    ),
                }
            ),
        )

    def writable_members(
        self,
    ) -> tuple[
        BaseVersionProducer
        | OperationVersionProducer
        | TemporalEventVersionProducer
        | CommittedContributionVersionProducer,
        ...,
    ]:
        """Declared producers with a writer path, in declaration order."""
        return (
            *self.base,
            *self.operation,
            *self.temporal_event,
            *self.committed_contribution,
        )


def _closed_address_projection_value(
    address: LegalAddress,
    _validate_address: Callable[[LegalAddress], LegalAddress] = (
        require_exact_legal_address_projection
    ),
    _project_address: Callable[[LegalAddress | None], JsonValue] = (
        closed_address_projection
    ),
) -> JsonValue:
    """Project an exact-scalar address through the captured closed projector."""

    return _project_address(_validate_address(address))


def _canonical_address_projection_key(
    address: LegalAddress,
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> bytes:
    """Return the injective checked address projection as canonical bytes."""

    return _canonical_bytes(_project_address(address))


def _same_identity_address(
    left: LegalAddress,
    right: LegalAddress,
    _address_key: Callable[[LegalAddress], bytes] = (
        _canonical_address_projection_key
    ),
) -> bool:
    """Compare addresses by the canonical projection committed to identity."""

    return _address_key(left) == _address_key(right)


def _require_timeline_map_key_address_join(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    _address_key: Callable[[LegalAddress], bytes] = (
        _canonical_address_projection_key
    ),
) -> None:
    """Require each map key to name its timeline's canonical address."""

    if not isinstance(timelines, Mapping):
        raise TypeError("timelines must be a mapping")
    for address, timeline in timelines.items():
        if type(address) is not LegalAddress:
            raise TypeError("timeline map keys must be LegalAddress")
        if type(timeline) is not ProvisionTimeline:
            raise TypeError("timeline map values must be ProvisionTimeline")
        if _address_key(address) != _address_key(timeline.address):
            raise ValueError(
                "timeline mapping key must equal ProvisionTimeline.address "
                "by canonical projection bytes"
            )






def _output_subject_identity_root(
    *,
    output_role: TimelineProducedVersionOutputRole,
    address: LegalAddress,
    intrinsic_facts: dict[str, JsonValue],
    _role_type: type[TimelineProducedVersionOutputRole] = (
        TimelineProducedVersionOutputRole
    ),
    _address_type: type[LegalAddress] = LegalAddress,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _identity_schema: str = _OUTPUT_SUBJECT_IDENTITY_SCHEMA,
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
) -> str:
    if type(output_role) is not _role_type:
        raise TypeError("output_role must be TimelineProducedVersionOutputRole")
    if type(address) is not _address_type:
        raise TypeError("output subject address must be an exact LegalAddress")
    return _identity_hash(
        {
            "schema": _identity_schema,
            "output_role": output_role.value,
            "address": _project_address(address),
            "intrinsic_facts": intrinsic_facts,
        }
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineBaseStructuralSeedOutputSubject:
    address: LegalAddress
    base_occurrence_root: str
    terminal_receipt_root: str
    identity_root: str = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _compute_identity: Callable[..., str] = _output_subject_identity_root,
        _output_role: TimelineProducedVersionOutputRole = (
            TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED
        ),
    ) -> None:
        _require_root(self.base_occurrence_root)
        _require_root(self.terminal_receipt_root)
        object.__setattr__(
            self,
            "identity_root",
            _compute_identity(
                output_role=_output_role,
                address=self.address,
                intrinsic_facts={
                    "base_occurrence_root": self.base_occurrence_root,
                    "terminal_receipt_root": self.terminal_receipt_root,
                    "seed_kind": "structural",
                },
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineBaseTitleOrFacetSeedOutputSubject:
    address: LegalAddress
    base_occurrence_root: str
    terminal_receipt_root: str
    identity_root: str = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _compute_identity: Callable[..., str] = _output_subject_identity_root,
        _output_role: TimelineProducedVersionOutputRole = (
            TimelineProducedVersionOutputRole.BASE_TITLE_OR_FACET_SEED
        ),
    ) -> None:
        _require_root(self.base_occurrence_root)
        _require_root(self.terminal_receipt_root)
        object.__setattr__(
            self,
            "identity_root",
            _compute_identity(
                output_role=_output_role,
                address=self.address,
                intrinsic_facts={
                    "base_occurrence_root": self.base_occurrence_root,
                    "terminal_receipt_root": self.terminal_receipt_root,
                    "seed_kind": "title_or_facet",
                },
            ),
        )


def _operation_output_subject_identity_root(
    *,
    output_role: TimelineProducedVersionOutputRole,
    address: LegalAddress,
    operation_occurrence_root: str,
    execution_terminal_receipt_root: str,
    candidate_occurrence_root: str,
    _require_root: Callable[[JsonValue], str] = _require_account_root,
    _compute_identity: Callable[..., str] = _output_subject_identity_root,
) -> str:
    _require_root(operation_occurrence_root)
    _require_root(execution_terminal_receipt_root)
    _require_root(candidate_occurrence_root)
    return _compute_identity(
        output_role=output_role,
        address=address,
        intrinsic_facts={
            "operation_occurrence_root": operation_occurrence_root,
            "execution_terminal_receipt_root": execution_terminal_receipt_root,
            "candidate_occurrence_root": candidate_occurrence_root,
        },
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOperationPrimaryOutputSubject:
    address: LegalAddress
    operation_occurrence_root: str
    execution_terminal_receipt_root: str
    candidate_occurrence_root: str
    identity_root: str = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(
        self,
        _compute_identity: Callable[..., str] = (
            _operation_output_subject_identity_root
        ),
        _output_role: TimelineProducedVersionOutputRole = (
            TimelineProducedVersionOutputRole.OPERATION_PRIMARY
        ),
    ) -> None:
        object.__setattr__(
            self,
            "identity_root",
            _compute_identity(
                output_role=_output_role,
                address=self.address,
                operation_occurrence_root=self.operation_occurrence_root,
                execution_terminal_receipt_root=self.execution_terminal_receipt_root,
                candidate_occurrence_root=self.candidate_occurrence_root,
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelinePayloadDescendantOutputSubject:
    address: LegalAddress
    operation_occurrence_root: str
    execution_terminal_receipt_root: str
    candidate_occurrence_root: str
    identity_root: str = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(
        self,
        _compute_identity: Callable[..., str] = (
            _operation_output_subject_identity_root
        ),
        _output_role: TimelineProducedVersionOutputRole = (
            TimelineProducedVersionOutputRole.PAYLOAD_DESCENDANT
        ),
    ) -> None:
        object.__setattr__(
            self,
            "identity_root",
            _compute_identity(
                output_role=_output_role,
                address=self.address,
                operation_occurrence_root=self.operation_occurrence_root,
                execution_terminal_receipt_root=self.execution_terminal_receipt_root,
                candidate_occurrence_root=self.candidate_occurrence_root,
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineRenumberSourceOutputSubject:
    address: LegalAddress
    operation_occurrence_root: str
    execution_terminal_receipt_root: str
    candidate_occurrence_root: str
    identity_root: str = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(
        self,
        _compute_identity: Callable[..., str] = (
            _operation_output_subject_identity_root
        ),
        _output_role: TimelineProducedVersionOutputRole = (
            TimelineProducedVersionOutputRole.RENUMBER_SOURCE
        ),
    ) -> None:
        object.__setattr__(
            self,
            "identity_root",
            _compute_identity(
                output_role=_output_role,
                address=self.address,
                operation_occurrence_root=self.operation_occurrence_root,
                execution_terminal_receipt_root=self.execution_terminal_receipt_root,
                candidate_occurrence_root=self.candidate_occurrence_root,
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineRenumberDestinationOutputSubject:
    address: LegalAddress
    operation_occurrence_root: str
    execution_terminal_receipt_root: str
    candidate_occurrence_root: str
    identity_root: str = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(
        self,
        _compute_identity: Callable[..., str] = (
            _operation_output_subject_identity_root
        ),
        _output_role: TimelineProducedVersionOutputRole = (
            TimelineProducedVersionOutputRole.RENUMBER_DESTINATION
        ),
    ) -> None:
        object.__setattr__(
            self,
            "identity_root",
            _compute_identity(
                output_role=_output_role,
                address=self.address,
                operation_occurrence_root=self.operation_occurrence_root,
                execution_terminal_receipt_root=self.execution_terminal_receipt_root,
                candidate_occurrence_root=self.candidate_occurrence_root,
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineAncestorDerivedDescendantOutputSubject:
    address: LegalAddress
    operation_occurrence_root: str
    execution_terminal_receipt_root: str
    candidate_occurrence_root: str
    identity_root: str = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(
        self,
        _compute_identity: Callable[..., str] = (
            _operation_output_subject_identity_root
        ),
        _output_role: TimelineProducedVersionOutputRole = (
            TimelineProducedVersionOutputRole.ANCESTOR_DERIVED_DESCENDANT
        ),
    ) -> None:
        object.__setattr__(
            self,
            "identity_root",
            _compute_identity(
                output_role=_output_role,
                address=self.address,
                operation_occurrence_root=self.operation_occurrence_root,
                execution_terminal_receipt_root=self.execution_terminal_receipt_root,
                candidate_occurrence_root=self.candidate_occurrence_root,
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineTemporalEventOutputSubject:
    address: LegalAddress
    event_occurrence_root: str
    identity_root: str = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _compute_identity: Callable[..., str] = _output_subject_identity_root,
        _output_role: TimelineProducedVersionOutputRole = (
            TimelineProducedVersionOutputRole.TEMPORAL_EVENT_OUTPUT
        ),
    ) -> None:
        _require_root(self.event_occurrence_root)
        object.__setattr__(
            self,
            "identity_root",
            _compute_identity(
                output_role=_output_role,
                address=self.address,
                intrinsic_facts={
                    "event_occurrence_root": self.event_occurrence_root,
                },
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCommittedContributionPrimaryOutputSubject:
    """Primary output subject for one committed-contribution version row."""

    address: LegalAddress
    contribution_occurrence_root: str
    candidate_version_root: str
    identity_root: str = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _compute_identity: Callable[..., str] = _output_subject_identity_root,
        _output_role: TimelineProducedVersionOutputRole = (
            TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY
        ),
    ) -> None:
        _require_root(self.contribution_occurrence_root)
        _require_root(self.candidate_version_root)
        object.__setattr__(
            self,
            "identity_root",
            _compute_identity(
                output_role=_output_role,
                address=self.address,
                intrinsic_facts={
                    "contribution_occurrence_root": (
                        self.contribution_occurrence_root
                    ),
                    "candidate_version_root": self.candidate_version_root,
                },
            ),
        )


type TimelineProducedVersionOutputSubject = (
    TimelineBaseStructuralSeedOutputSubject
    | TimelineBaseTitleOrFacetSeedOutputSubject
    | TimelineOperationPrimaryOutputSubject
    | TimelinePayloadDescendantOutputSubject
    | TimelineRenumberSourceOutputSubject
    | TimelineRenumberDestinationOutputSubject
    | TimelineAncestorDerivedDescendantOutputSubject
    | TimelineTemporalEventOutputSubject
    | TimelineCommittedContributionPrimaryOutputSubject
)


def _closed_output_subject_for_producer(
    *,
    output_role: TimelineProducedVersionOutputRole,
    address: LegalAddress,
    producer: BaseVersionProducer
    | OperationVersionProducer
    | TemporalEventVersionProducer
    | CommittedContributionVersionProducer,
    candidate_version_root: str | None = None,
) -> TimelineProducedVersionOutputSubject:
    if output_role is TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED:
        if type(producer) is not BaseVersionProducer:
            raise TypeError("base structural output requires BaseVersionProducer")
        if producer.seed_kind != "structural":
            raise ValueError("base structural output requires structural seed_kind")
        return TimelineBaseStructuralSeedOutputSubject(
            address=address,
            base_occurrence_root=producer.base_occurrence_root,
            terminal_receipt_root=producer.terminal_receipt_root,
        )
    if output_role is TimelineProducedVersionOutputRole.BASE_TITLE_OR_FACET_SEED:
        if type(producer) is not BaseVersionProducer:
            raise TypeError("base title/facet output requires BaseVersionProducer")
        if producer.seed_kind != "title_or_facet":
            raise ValueError("base title/facet output requires title_or_facet seed_kind")
        return TimelineBaseTitleOrFacetSeedOutputSubject(
            address=address,
            base_occurrence_root=producer.base_occurrence_root,
            terminal_receipt_root=producer.terminal_receipt_root,
        )
    if output_role is TimelineProducedVersionOutputRole.TEMPORAL_EVENT_OUTPUT:
        if type(producer) is not TemporalEventVersionProducer:
            raise TypeError("temporal-event output requires TemporalEventVersionProducer")
        return TimelineTemporalEventOutputSubject(
            address=address,
            event_occurrence_root=producer.event_occurrence_root,
        )
    if output_role is TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY:
        if type(producer) is not CommittedContributionVersionProducer:
            raise TypeError(
                "committed-contribution primary output requires "
                "CommittedContributionVersionProducer"
            )
        if candidate_version_root is None:
            raise ValueError(
                "committed-contribution primary output requires candidate_version_root"
            )
        return TimelineCommittedContributionPrimaryOutputSubject(
            address=address,
            contribution_occurrence_root=producer.contribution_occurrence_root,
            candidate_version_root=candidate_version_root,
        )
    if type(producer) is not OperationVersionProducer:
        raise TypeError("operation output role requires OperationVersionProducer")
    if output_role is TimelineProducedVersionOutputRole.OPERATION_PRIMARY:
        return TimelineOperationPrimaryOutputSubject(
            address=address,
            operation_occurrence_root=producer.operation_occurrence_root,
            execution_terminal_receipt_root=(
                producer.execution_terminal_receipt_root
            ),
            candidate_occurrence_root=producer.candidate_occurrence_root,
        )
    if output_role is TimelineProducedVersionOutputRole.PAYLOAD_DESCENDANT:
        return TimelinePayloadDescendantOutputSubject(
            address=address,
            operation_occurrence_root=producer.operation_occurrence_root,
            execution_terminal_receipt_root=(
                producer.execution_terminal_receipt_root
            ),
            candidate_occurrence_root=producer.candidate_occurrence_root,
        )
    if output_role is TimelineProducedVersionOutputRole.RENUMBER_SOURCE:
        return TimelineRenumberSourceOutputSubject(
            address=address,
            operation_occurrence_root=producer.operation_occurrence_root,
            execution_terminal_receipt_root=(
                producer.execution_terminal_receipt_root
            ),
            candidate_occurrence_root=producer.candidate_occurrence_root,
        )
    if output_role is TimelineProducedVersionOutputRole.RENUMBER_DESTINATION:
        return TimelineRenumberDestinationOutputSubject(
            address=address,
            operation_occurrence_root=producer.operation_occurrence_root,
            execution_terminal_receipt_root=(
                producer.execution_terminal_receipt_root
            ),
            candidate_occurrence_root=producer.candidate_occurrence_root,
        )
    if output_role is TimelineProducedVersionOutputRole.ANCESTOR_DERIVED_DESCENDANT:
        return TimelineAncestorDerivedDescendantOutputSubject(
            address=address,
            operation_occurrence_root=producer.operation_occurrence_root,
            execution_terminal_receipt_root=(
                producer.execution_terminal_receipt_root
            ),
            candidate_occurrence_root=producer.candidate_occurrence_root,
        )
    raise ValueError("output_role is not a closed produced-version output role")


def _same_output_subject_identity(
    left: TimelineProducedVersionOutputSubject,
    right: TimelineProducedVersionOutputSubject,
) -> bool:
    """Compare output subjects by exact variant and committed identity root."""

    return type(left) is type(right) and left.identity_root == right.identity_root


def _validate_output_subject_for_producer_with_types(
    *,
    output_role: TimelineProducedVersionOutputRole,
    output_subject: TimelineProducedVersionOutputSubject,
    address: LegalAddress,
    producer: BaseVersionProducer
    | OperationVersionProducer
    | TemporalEventVersionProducer
    | CommittedContributionVersionProducer,
    _base_structural_type: type[TimelineBaseStructuralSeedOutputSubject] = (
        TimelineBaseStructuralSeedOutputSubject
    ),
    _base_title_type: type[TimelineBaseTitleOrFacetSeedOutputSubject] = (
        TimelineBaseTitleOrFacetSeedOutputSubject
    ),
    _operation_primary_type: type[TimelineOperationPrimaryOutputSubject] = (
        TimelineOperationPrimaryOutputSubject
    ),
    _payload_descendant_type: type[TimelinePayloadDescendantOutputSubject] = (
        TimelinePayloadDescendantOutputSubject
    ),
    _renumber_source_type: type[TimelineRenumberSourceOutputSubject] = (
        TimelineRenumberSourceOutputSubject
    ),
    _renumber_destination_type: type[TimelineRenumberDestinationOutputSubject] = (
        TimelineRenumberDestinationOutputSubject
    ),
    _ancestor_descendant_type: type[
        TimelineAncestorDerivedDescendantOutputSubject
    ] = TimelineAncestorDerivedDescendantOutputSubject,
    _temporal_event_type: type[TimelineTemporalEventOutputSubject] = (
        TimelineTemporalEventOutputSubject
    ),
    _contribution_primary_type: type[
        TimelineCommittedContributionPrimaryOutputSubject
    ] = TimelineCommittedContributionPrimaryOutputSubject,
    _role_type: type[TimelineProducedVersionOutputRole] = (
        TimelineProducedVersionOutputRole
    ),
    _address_type: type[LegalAddress] = LegalAddress,
    _base_producer_type: type[BaseVersionProducer] = BaseVersionProducer,
    _operation_producer_type: type[OperationVersionProducer] = (
        OperationVersionProducer
    ),
    _event_producer_type: type[TemporalEventVersionProducer] = (
        TemporalEventVersionProducer
    ),
    _contribution_producer_type: type[CommittedContributionVersionProducer] = (
        CommittedContributionVersionProducer
    ),
    _mapping_proxy_type: type[MappingProxyType] = MappingProxyType,
    _same_subject: Callable[
        [
            TimelineProducedVersionOutputSubject,
            TimelineProducedVersionOutputSubject,
        ],
        bool,
    ] = _same_output_subject_identity,
) -> None:
    if type(output_role) is not _role_type:
        raise TypeError("output_role must be TimelineProducedVersionOutputRole")
    if type(address) is not _address_type:
        raise TypeError("output subject address must be an exact LegalAddress")

    # This contract is constructed locally and frozen at the validation site.
    # In particular, it does not ask the rebindable construction helper which
    # type it expected: construction and admission are independent decisions.
    role_type_contract = _mapping_proxy_type(
        {
            _role_type.BASE_STRUCTURAL_SEED: (
                _base_structural_type
            ),
            _role_type.BASE_TITLE_OR_FACET_SEED: (
                _base_title_type
            ),
            _role_type.OPERATION_PRIMARY: (
                _operation_primary_type
            ),
            _role_type.PAYLOAD_DESCENDANT: (
                _payload_descendant_type
            ),
            _role_type.RENUMBER_SOURCE: (
                _renumber_source_type
            ),
            _role_type.RENUMBER_DESTINATION: (
                _renumber_destination_type
            ),
            _role_type.ANCESTOR_DERIVED_DESCENDANT: (
                _ancestor_descendant_type
            ),
            _role_type.TEMPORAL_EVENT_OUTPUT: (
                _temporal_event_type
            ),
            _role_type.COMMITTED_CONTRIBUTION_PRIMARY: (
                _contribution_primary_type
            ),
        }
    )
    expected_type = role_type_contract[output_role]
    if type(output_subject) is not expected_type:
        raise TypeError(
            "output_subject exact type does not match output_role and producer"
        )

    expected: TimelineProducedVersionOutputSubject
    if output_role is _role_type.BASE_STRUCTURAL_SEED:
        if type(producer) is not _base_producer_type:
            raise TypeError("base structural output requires BaseVersionProducer")
        if producer.seed_kind != "structural":
            raise ValueError("base structural output requires structural seed_kind")
        expected = _base_structural_type(
            address=address,
            base_occurrence_root=producer.base_occurrence_root,
            terminal_receipt_root=producer.terminal_receipt_root,
        )
    elif output_role is _role_type.BASE_TITLE_OR_FACET_SEED:
        if type(producer) is not _base_producer_type:
            raise TypeError("base title/facet output requires BaseVersionProducer")
        if producer.seed_kind != "title_or_facet":
            raise ValueError(
                "base title/facet output requires title_or_facet seed_kind"
            )
        expected = _base_title_type(
            address=address,
            base_occurrence_root=producer.base_occurrence_root,
            terminal_receipt_root=producer.terminal_receipt_root,
        )
    elif output_role is _role_type.TEMPORAL_EVENT_OUTPUT:
        if type(producer) is not _event_producer_type:
            raise TypeError(
                "temporal-event output requires TemporalEventVersionProducer"
            )
        expected = _temporal_event_type(
            address=address,
            event_occurrence_root=producer.event_occurrence_root,
        )
    elif output_role is _role_type.COMMITTED_CONTRIBUTION_PRIMARY:
        if type(producer) is not _contribution_producer_type:
            raise TypeError(
                "committed-contribution primary output requires "
                "CommittedContributionVersionProducer"
            )
        if type(output_subject) is not _contribution_primary_type:
            raise TypeError(
                "committed-contribution primary output requires "
                "TimelineCommittedContributionPrimaryOutputSubject"
            )
        expected = _contribution_primary_type(
            address=address,
            contribution_occurrence_root=producer.contribution_occurrence_root,
            candidate_version_root=output_subject.candidate_version_root,
        )
    else:
        if type(producer) is not _operation_producer_type:
            raise TypeError("operation output role requires OperationVersionProducer")
        if output_role is _role_type.OPERATION_PRIMARY:
            expected = _operation_primary_type(
                address=address,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
                candidate_occurrence_root=producer.candidate_occurrence_root,
            )
        elif output_role is _role_type.PAYLOAD_DESCENDANT:
            expected = _payload_descendant_type(
                address=address,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
                candidate_occurrence_root=producer.candidate_occurrence_root,
            )
        elif output_role is _role_type.RENUMBER_SOURCE:
            expected = _renumber_source_type(
                address=address,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
                candidate_occurrence_root=producer.candidate_occurrence_root,
            )
        elif output_role is _role_type.RENUMBER_DESTINATION:
            expected = _renumber_destination_type(
                address=address,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
                candidate_occurrence_root=producer.candidate_occurrence_root,
            )
        elif (
            output_role is _role_type.ANCESTOR_DERIVED_DESCENDANT
        ):
            expected = _ancestor_descendant_type(
                address=address,
                operation_occurrence_root=producer.operation_occurrence_root,
                execution_terminal_receipt_root=(
                    producer.execution_terminal_receipt_root
                ),
                candidate_occurrence_root=producer.candidate_occurrence_root,
            )
        else:
            raise ValueError(
                "output_role is not a closed produced-version output role"
            )
    if not _same_subject(output_subject, expected):
        raise ValueError(
            "output_subject intrinsic facts do not match its exact producer"
        )


def _build_output_subject_validator(
    validation_helper: Callable[..., None] = (
        _validate_output_subject_for_producer_with_types
    ),
) -> Callable[..., None]:
    """Capture the exact role classes and validator outside rebindable globals."""

    base_structural_type = TimelineBaseStructuralSeedOutputSubject
    base_title_type = TimelineBaseTitleOrFacetSeedOutputSubject
    operation_primary_type = TimelineOperationPrimaryOutputSubject
    payload_descendant_type = TimelinePayloadDescendantOutputSubject
    renumber_source_type = TimelineRenumberSourceOutputSubject
    renumber_destination_type = TimelineRenumberDestinationOutputSubject
    ancestor_descendant_type = TimelineAncestorDerivedDescendantOutputSubject
    temporal_event_type = TimelineTemporalEventOutputSubject
    contribution_primary_type = TimelineCommittedContributionPrimaryOutputSubject

    def validate(
        *,
        output_role: TimelineProducedVersionOutputRole,
        output_subject: TimelineProducedVersionOutputSubject,
        address: LegalAddress,
        producer: BaseVersionProducer
        | OperationVersionProducer
        | TemporalEventVersionProducer
        | CommittedContributionVersionProducer,
    ) -> None:
        validation_helper(
            output_role=output_role,
            output_subject=output_subject,
            address=address,
            producer=producer,
            _base_structural_type=base_structural_type,
            _base_title_type=base_title_type,
            _operation_primary_type=operation_primary_type,
            _payload_descendant_type=payload_descendant_type,
            _renumber_source_type=renumber_source_type,
            _renumber_destination_type=renumber_destination_type,
            _ancestor_descendant_type=ancestor_descendant_type,
            _temporal_event_type=temporal_event_type,
            _contribution_primary_type=contribution_primary_type,
        )

    return validate


_validate_output_subject_for_producer = _build_output_subject_validator()


def _intrinsic_version_source_occurrence_projection(
    source: OperationSource,
    _source_type: type[OperationSource] = OperationSource,
    _anchor_type: type[SourceAnchor] = SourceAnchor,
) -> JsonValue:
    """Project source facts that identify a final-version occurrence."""

    if type(source) is not _source_type:
        raise TypeError("source must be an exact OperationSource")
    anchor = source.source_anchor
    for field_name, value in (
        ("statute_id", source.statute_id),
        ("effective", source.effective),
        ("authority_layer", source.authority_layer),
        ("legal_status", source.legal_status),
        ("branch_id", source.branch_id),
        ("scenario_id", source.scenario_id),
    ):
        if type(value) is not str:
            raise TypeError(
                f"OperationSource.{field_name} must be an exact str for identity"
            )
    if anchor is not None:
        if type(anchor) is not _anchor_type:
            raise TypeError("OperationSource.source_anchor must be exact or None")
        for field_name, value in (
            ("source_artifact_id", anchor.source_artifact_id),
            ("quote_hash", anchor.quote_hash),
        ):
            if type(value) is not str:
                raise TypeError(
                    f"SourceAnchor.{field_name} must be an exact str for identity"
                )
        if type(anchor.byte_offset) is not int or type(anchor.byte_len) is not int:
            raise TypeError(
                "SourceAnchor byte_offset and byte_len must be exact ints for identity"
            )
    return {
        "statute_id": source.statute_id,
        "effective": source.effective,
        "source_anchor": (
            {
                "source_artifact_id": anchor.source_artifact_id,
                "byte_offset": anchor.byte_offset,
                "byte_len": anchor.byte_len,
                "quote_hash": anchor.quote_hash,
            }
            if anchor is not None
            else None
        ),
        "authority_layer": source.authority_layer,
        "legal_status": source.legal_status,
        "branch_id": source.branch_id,
        "scenario_id": source.scenario_id,
    }


def _refuse_contribution_origin_at_alien_writer(
    version: ProvisionVersion,
    *,
    _origin_type: type[CommittedContributionWriteOrigin] = (
        CommittedContributionWriteOrigin
    ),
) -> None:
    """Refuse contribution-shaped versions at non-contribution landing writers."""

    if type(version.replay_origin) is _origin_type:
        raise TypeError(
            "committed-contribution origins require "
            "land_committed_contribution_primary"
        )


def _require_operation_shaped_origin_for_frozen_projection(
    origin: ProvisionWriteOrigin | CommittedContributionWriteOrigin | None,
) -> ProvisionWriteOrigin | None:
    """Refuse contribution origins at operation-only frozen boundaries.

    The contribution-aware intrinsic and full version projections use
    :func:`_frozen_version_replay_origin_projection` instead.  This helper
    remains for boundaries that still serve only the operation-shaped
    projection and must not quietly erase a contribution.
    """

    if type(origin) is CommittedContributionWriteOrigin:
        raise TypeError(
            "committed-contribution origins are not representable in the "
            "current operation frozen-output projection"
        )
    return operation_write_origin_or_none(origin)


def _frozen_committed_contribution_origin_projection(
    origin: CommittedContributionWriteOrigin,
    _origin_type: type[CommittedContributionWriteOrigin] = (
        CommittedContributionWriteOrigin
    ),
    _codec: str = COMMITTED_CONTRIBUTION_WRITE_ORIGIN_CODEC,
) -> JsonValue:
    """Project the tagged committed-contribution origin for frozen output."""

    if type(origin) is not _origin_type:
        raise TypeError(
            "frozen contribution origin projection requires an exact "
            "CommittedContributionWriteOrigin"
        )
    return {
        "kind": "committed_contribution",
        "codec": _codec,
        "compiled_occurrence_root": origin.compiled_occurrence_root,
        "plan_value_root": origin.plan_value_root,
        "plan_member_ref": origin.plan_member_ref,
        "checked_transition_outcome_root": origin.checked_transition_outcome_root,
        "affecting_work_id": origin.affecting_work_id,
        "affected_work_id": origin.affected_work_id,
        "resolved_target_path": [
            [kind, label] for kind, label in origin.resolved_target_path
        ],
        "transition_instant": origin.transition_instant,
        "state_revision": origin.state_revision,
        "contribution_producer_root": origin.contribution_producer_root,
        "origin_root": origin.origin_root,
    }


def _frozen_version_replay_origin_projection(
    origin: ProvisionWriteOrigin | CommittedContributionWriteOrigin | None,
    _project_operation: Callable[
        [ProvisionWriteOrigin | None],
        _ReplayOriginProjection,
    ] = _replay_origin_projection,
    _project_contribution: Callable[
        [CommittedContributionWriteOrigin], JsonValue
    ] = _frozen_committed_contribution_origin_projection,
    _operation_type: type[ProvisionWriteOrigin] = ProvisionWriteOrigin,
    _contribution_type: type[CommittedContributionWriteOrigin] = (
        CommittedContributionWriteOrigin
    ),
) -> JsonValue:
    """Project ``replay_origin`` for frozen version identity without erasure.

    Operation and ``None`` keep the incumbent untagged object shape byte-for-
    byte.  A committed contribution emits the tagged codec object.  An unknown
    shape has no operation-decoder fallback.
    """

    if origin is None or type(origin) is _operation_type:
        (
            _legacy_origin_op_id,
            origin_action,
            origin_original,
            origin_landed,
            origin_destination,
            origin_effective,
        ) = _project_operation(origin if type(origin) is _operation_type else None)
        return {
            "action": origin_action,
            "original_target": origin_original,
            "landed_target": origin_landed,
            "declared_destination": origin_destination,
            "resolved_effective": origin_effective,
        }
    if type(origin) is _contribution_type:
        return _project_contribution(origin)
    raise TypeError(
        "frozen version replay_origin must be exactly ProvisionWriteOrigin, "
        "CommittedContributionWriteOrigin, or None"
    )


def _recorded_content_digest(
    version: ProvisionVersion,
    _content_hash: Callable[[IRNode | None], str] = irnode_content_hash,
) -> str:
    """Use a recorded 64-hex content digest instead of hashing the text again.

    Honest versions store ``irnode_content_hash(content)``. Validation still
    rejects a mismatch before publication, so the recorded digest and the
    recomputed digest are the same root. A carrier that never recorded a
    digest still hashes its content and keeps that historical root.
    """

    stored = version.content_hash
    if (
        type(stored) is str
        and (len(stored) == 64 or (version.content is None and stored == ""))
    ):
        return stored
    return _content_hash(version.content)


def _intrinsic_final_version_projection(
    version: ProvisionVersion,
    _version_type: type[ProvisionVersion] = ProvisionVersion,
    _project_applicability: Callable[
        [Sequence[ScopePredicate]], tuple[tuple[str, tuple[str, ...]], ...]
    ] = _applicability_projection,
    _content_hash: Callable[[IRNode | None], str] = irnode_content_hash,
    _project_content: Callable[[IRNode], dict[str, WireValue]] = (
        IRNode.to_jsonable_dict
    ),
    _project_source: Callable[[OperationSource], JsonValue] = (
        _intrinsic_version_source_occurrence_projection
    ),
    _project_replay_origin: Callable[
        [ProvisionWriteOrigin | CommittedContributionWriteOrigin | None],
        JsonValue,
    ] = _frozen_version_replay_origin_projection,
    _schema: str = _INTRINSIC_FINAL_VERSION_SCHEMA,
) -> JsonValue:
    """Project intrinsic final value while retaining applicability sequence."""

    if type(version) is not _version_type:
        raise TypeError("version must be an exact ProvisionVersion")
    for field_name, value in (
        ("effective", version.effective),
        ("enacted", version.enacted),
        ("expires", version.expires),
        ("variant_kind", version.variant_kind),
        ("snapshot_ownership", version.snapshot_ownership),
    ):
        if type(value) is not str:
            raise TypeError(
                f"ProvisionVersion.{field_name} must be an exact str for identity"
            )
    if type(version.applicability) is not tuple:
        raise TypeError("ProvisionVersion.applicability must be an exact tuple")
    content: JsonValue
    if version.content is None:
        content = None
    else:
        content = _project_content(version.content)
    source = version.source
    return {
        "schema": _schema,
        "effective": version.effective,
        "enacted": version.enacted,
        "expires": version.expires,
        "variant_kind": version.variant_kind,
        "applicability": [
            [dimension, list(includes)]
            for dimension, includes in _project_applicability(
                version.applicability
            )
        ],
        "content_root": _recorded_content_digest(
            version,
            _content_hash=_content_hash,
        ),
        "content": content,
        "source": _project_source(source) if source is not None else None,
        "snapshot_ownership": version.snapshot_ownership,
        "replay_origin": _project_replay_origin(version.replay_origin),
    }


def _require_recorded_content_digest(
    version: ProvisionVersion,
    _version_type: type[ProvisionVersion] = ProvisionVersion,
) -> None:
    """Require a recorded cache that the intrinsic codec emits verbatim."""
    if type(version) is not _version_type:
        raise TypeError("finished version must be an exact ProvisionVersion")
    recorded = version.content_hash
    if type(recorded) is not str:
        raise TypeError("finished version content_hash must be an exact recorded digest string")
    if len(recorded) != 64 and not (version.content is None and recorded == ""):
        raise ValueError("finished version must retain its recorded content digest")


def _recorded_intrinsic_final_version_projection(
    version: ProvisionVersion,
    _require_recorded: Callable[[ProvisionVersion], None] = _require_recorded_content_digest,
    _project_version: Callable[[ProvisionVersion], JsonValue] = _intrinsic_final_version_projection,
) -> JsonValue:
    """Bind the exact cache through the existing verified content projection.

    Lossless projection plus finish/frozen equality and independent verification
    bind the recorded string without hashing live content again. The generic
    intrinsic codec retains its historical missing-cache fallback.
    """
    _require_recorded(version)
    return _project_version(version)


@final
class _TimelineVersionRootScope:
    """One workspace computation's memo of version roots and carrier checks.

    ``ProvisionVersion`` and everything its intrinsic projection reads are
    frozen, so a version object's root and its content-hash check are fixed
    for the object's lifetime. Each entry retains the version, so an ``id``
    is never reused while its entry lives. Only the default projection, hash
    and content-hash callables read or write the memo. Workspace writer
    methods and finish enter it; finish drops it; receiving cuts and the
    independent verifier run outside it.
    """

    __slots__ = ("roots", "validated")

    def __init__(self) -> None:
        self.roots: dict[int, tuple[ProvisionVersion, str]] = {}
        self.validated: dict[int, ProvisionVersion] = {}


_VERSION_ROOT_SCOPE: contextvars.ContextVar[_TimelineVersionRootScope | None] = (
    contextvars.ContextVar("lawvm_timeline_version_root_scope", default=None)
)


class _EnteredVersionRootScope:
    """Install ``scope`` for one ``with`` block; ``None`` runs it unmemoized.

    ``__exit__`` restores the previous scope and never suppresses.
    """

    __slots__ = ("_scope", "_token")

    def __init__(self, scope: _TimelineVersionRootScope | None) -> None:
        self._scope = scope
        self._token: (
            contextvars.Token[_TimelineVersionRootScope | None] | None
        ) = None

    def __enter__(self) -> None:
        if self._token is not None:
            raise RuntimeError("version-root scope entered twice")
        self._token = _VERSION_ROOT_SCOPE.set(self._scope)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        token = self._token
        if token is None:
            raise RuntimeError("version-root scope exited before entry")
        self._token = None
        _VERSION_ROOT_SCOPE.reset(token)


def _provision_version_root(
    version: ProvisionVersion,
    _project_version: Callable[[ProvisionVersion], JsonValue] = (
        _intrinsic_final_version_projection
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    scope = _VERSION_ROOT_SCOPE.get()
    if (
        scope is None
        or _project_version is not _intrinsic_final_version_projection
        or _identity_hash is not timeline_identity_hash
    ):
        return _identity_hash(_project_version(version))
    entry = scope.roots.get(id(version))
    if entry is not None and entry[0] is version:
        return entry[1]
    root = _identity_hash(_project_version(version))
    scope.roots[id(version)] = (version, root)
    return root


def _validate_final_version_carrier(
    version: ProvisionVersion,
    _version_type: type[ProvisionVersion] = ProvisionVersion,
    _content_hash: Callable[[IRNode | None], str] = irnode_content_hash,
) -> None:
    if type(version) is not _version_type:
        raise TypeError("version must be an exact ProvisionVersion")
    scope = _VERSION_ROOT_SCOPE.get()
    if _version_type is not ProvisionVersion or _content_hash is not irnode_content_hash:
        scope = None
    if scope is not None and scope.validated.get(id(version)) is version:
        return
    recomputed = _content_hash(version.content)
    if version.content_hash != recomputed:
        raise ValueError(
            "ProvisionVersion.content_hash does not match recomputed content hash"
        )
    if scope is not None:
        scope.validated[id(version)] = version


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OutputKey:
    """Stable intrinsic join key for one produced output occurrence."""

    producer_root: str
    output_role: TimelineProducedVersionOutputRole
    output_subject_identity_root: str
    address: LegalAddress
    final_version_root: str
    key_root: str = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _role_type: type[TimelineProducedVersionOutputRole] = (
            TimelineProducedVersionOutputRole
        ),
        _address_type: type[LegalAddress] = LegalAddress,
        _project_address: Callable[[LegalAddress], JsonValue] = (
            _closed_address_projection_value
        ),
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _key_schema: str = _OUTPUT_KEY_SCHEMA,
    ) -> None:
        _require_root(self.producer_root)
        if type(self.output_role) is not _role_type:
            raise TypeError("OutputKey.output_role must be exact")
        _require_root(self.output_subject_identity_root)
        if type(self.address) is not _address_type:
            raise TypeError("OutputKey.address must be an exact LegalAddress")
        _require_root(self.final_version_root)
        object.__setattr__(
            self,
            "key_root",
            _identity_hash(
                {
                    "schema": _key_schema,
                    "producer_root": self.producer_root,
                    "output_role": self.output_role.value,
                    "output_subject_identity_root": (
                        self.output_subject_identity_root
                    ),
                    "address": _project_address(self.address),
                    "final_version_root": self.final_version_root,
                }
            ),
        )


def _same_output_key_identity(
    left: OutputKey,
    right: OutputKey,
    _key_type: type[OutputKey] = OutputKey,
) -> bool:
    """Compare output keys by the canonical root carried by each key."""

    if type(left) is not _key_type or type(right) is not _key_type:
        raise TypeError("output key comparison requires exact OutputKey values")
    return left.key_root == right.key_root


def _compute_output_key(
    *,
    producer: BaseVersionProducer
    | OperationVersionProducer
    | TemporalEventVersionProducer
    | CommittedContributionVersionProducer,
    output_role: TimelineProducedVersionOutputRole,
    output_subject: TimelineProducedVersionOutputSubject,
    address: LegalAddress,
    final_version: ProvisionVersion,
    _validate_output_subject: Callable[..., None] = (
        _validate_output_subject_for_producer
    ),
    _validate_version: Callable[[ProvisionVersion], None] = (
        _validate_final_version_carrier
    ),
    _key_type: type[OutputKey] = OutputKey,
    _version_root: Callable[[ProvisionVersion], str] = _provision_version_root,
    _contribution_producer_type: type[CommittedContributionVersionProducer] = (
        CommittedContributionVersionProducer
    ),
    _contribution_subject_type: type[
        TimelineCommittedContributionPrimaryOutputSubject
    ] = TimelineCommittedContributionPrimaryOutputSubject,
    _role_type: type[TimelineProducedVersionOutputRole] = (
        TimelineProducedVersionOutputRole
    ),
) -> OutputKey:
    _validate_output_subject(
        output_role=output_role,
        output_subject=output_subject,
        address=address,
        producer=producer,
    )
    _validate_version(final_version)
    if output_role is _role_type.COMMITTED_CONTRIBUTION_PRIMARY:
        if type(producer) is not _contribution_producer_type:
            raise TypeError(
                "committed-contribution primary output requires "
                "CommittedContributionVersionProducer"
            )
        if type(output_subject) is not _contribution_subject_type:
            raise TypeError(
                "committed-contribution primary output requires "
                "TimelineCommittedContributionPrimaryOutputSubject"
            )
        if output_subject.candidate_version_root != _version_root(final_version):
            raise ValueError(
                "committed-contribution primary subject candidate_version_root "
                "does not match final version"
            )
    return _key_type(
        producer_root=producer.producer_root,
        output_role=output_role,
        output_subject_identity_root=output_subject.identity_root,
        address=address,
        final_version_root=_version_root(final_version),
    )


def _validate_output_key_against_row_fields(
    *,
    output_key: OutputKey,
    producer: BaseVersionProducer
    | OperationVersionProducer
    | TemporalEventVersionProducer
    | CommittedContributionVersionProducer,
    output_role: TimelineProducedVersionOutputRole,
    output_subject: TimelineProducedVersionOutputSubject,
    address: LegalAddress,
    final_version: ProvisionVersion,
    _key_type: type[OutputKey] = OutputKey,
    _version_root: Callable[[ProvisionVersion], str] = _provision_version_root,
    _same_address: Callable[[LegalAddress, LegalAddress], bool] = (
        _same_identity_address
    ),
) -> None:
    """Cross-check every key fact against its exact row primitive."""

    if type(output_key) is not _key_type:
        raise TypeError("output_key must be an exact OutputKey")
    if output_key.producer_root != producer.producer_root:
        raise ValueError("output_key producer_root does not match row producer")
    if output_key.output_role is not output_role:
        raise ValueError("output_key output_role does not match row output role")
    if output_key.output_subject_identity_root != output_subject.identity_root:
        raise ValueError(
            "output_key subject root does not match row output subject"
        )
    if not _same_address(output_key.address, address):
        raise ValueError("output_key address does not match row address")
    if output_key.final_version_root != _version_root(final_version):
        raise ValueError("output_key version root does not match row final version")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _MapVersionSlot:
    """Construction-only slot; ``handle`` never enters a retained root."""

    handle: int
    output_key: OutputKey
    version: ProvisionVersion

    def __post_init__(
        self,
        _validate_version: Callable[[ProvisionVersion], None] = (
            _validate_final_version_carrier
        ),
        _version_root: Callable[[ProvisionVersion], str] = (
            _provision_version_root
        ),
    ) -> None:
        if type(self.handle) is not int or self.handle < 0:
            raise ValueError("map slot handle must be a non-negative int")
        if type(self.output_key) is not OutputKey:
            raise TypeError("map slot output_key must be an exact OutputKey")
        _validate_version(self.version)
        if self.output_key.final_version_root != _version_root(self.version):
            raise ValueError("map slot output_key does not commit its exact version")


def _compute_row_identity(
    *,
    output_key: OutputKey,
    _key_type: type[OutputKey] = OutputKey,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _row_identity_schema: str = _PRODUCED_VERSION_ROW_IDENTITY_SCHEMA,
) -> str:
    if type(output_key) is not _key_type:
        raise TypeError("output_key must be an exact OutputKey")
    return _identity_hash(
        {
            "schema": _row_identity_schema,
            "output_key_root": output_key.key_root,
        }
    )


def _producer_canonical_body(
    producer: BaseVersionProducer
    | OperationVersionProducer
    | TemporalEventVersionProducer
    | CommittedContributionVersionProducer,
    _base_producer_type: type[BaseVersionProducer] = BaseVersionProducer,
    _operation_producer_type: type[OperationVersionProducer] = (
        OperationVersionProducer
    ),
    _event_producer_type: type[TemporalEventVersionProducer] = (
        TemporalEventVersionProducer
    ),
    _contribution_producer_type: type[CommittedContributionVersionProducer] = (
        CommittedContributionVersionProducer
    ),
) -> JsonValue:
    if type(producer) is _base_producer_type:
        return {
            "kind": "base",
            "base_occurrence_root": producer.base_occurrence_root,
            "terminal_receipt_root": producer.terminal_receipt_root,
            "seed_kind": producer.seed_kind,
        }
    if type(producer) is _operation_producer_type:
        return {
            "kind": "operation",
            "operation_occurrence_root": producer.operation_occurrence_root,
            "execution_terminal_receipt_root": producer.execution_terminal_receipt_root,
            "candidate_occurrence_root": producer.candidate_occurrence_root,
        }
    if type(producer) is _event_producer_type:
        return {
            "kind": "temporal_event",
            "event_occurrence_root": producer.event_occurrence_root,
        }
    if type(producer) is _contribution_producer_type:
        return {
            "kind": "committed_contribution",
            "contribution_occurrence_root": producer.contribution_occurrence_root,
        }
    raise TypeError("producer must be a closed version producer variant")


def _compute_row_root(
    *,
    row_identity: str,
    output_key: OutputKey,
    producer: BaseVersionProducer
    | OperationVersionProducer
    | TemporalEventVersionProducer
    | CommittedContributionVersionProducer,
    output_role: TimelineProducedVersionOutputRole,
    output_subject: TimelineProducedVersionOutputSubject,
    address: LegalAddress,
    initial_version: ProvisionVersion,
    final_version: ProvisionVersion,
    enrichment_chain_root: str | None,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _row_schema: str = _PRODUCED_VERSION_ROW_SCHEMA,
    _project_producer: Callable[
        [
            BaseVersionProducer
            | OperationVersionProducer
            | TemporalEventVersionProducer
            | CommittedContributionVersionProducer
        ],
        JsonValue,
    ] = _producer_canonical_body,
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
    _project_version: Callable[[ProvisionVersion], JsonValue] = (
        _intrinsic_final_version_projection
    ),
    _version_root: Callable[[ProvisionVersion], str] = _provision_version_root,
) -> str:
    return _identity_hash(
        {
            "schema": _row_schema,
            "row_identity": row_identity,
            "output_key_root": output_key.key_root,
            "producer": _project_producer(producer),
            "output_role": output_role.value,
            "output_subject_identity_root": output_subject.identity_root,
            "address": _project_address(address),
            "initial_version_root": _version_root(initial_version),
            "final_version": _project_version(final_version),
            "enrichment_chain_root": enrichment_chain_root,
        }
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineProducedVersionRow:
    producer: (
        BaseVersionProducer
        | OperationVersionProducer
        | TemporalEventVersionProducer
        | CommittedContributionVersionProducer
    )
    output_role: TimelineProducedVersionOutputRole
    output_subject: TimelineProducedVersionOutputSubject
    output_key: OutputKey
    address: LegalAddress
    initial_version: ProvisionVersion
    final_version: ProvisionVersion
    row_identity: str
    row_root: str
    population_coordinate: int
    enrichment_chain_root: str | None = None
    version: ProvisionVersion = field(
        init=False,
        repr=False,
        compare=False,
        hash=False,
    )

    def __post_init__(
        self,
        _validate_output_subject: Callable[..., None] = (
            _validate_output_subject_for_producer
        ),
        _recompute_output_key: Callable[..., OutputKey] = _compute_output_key,
        _cross_check_output_key: Callable[..., None] = (
            _validate_output_key_against_row_fields
        ),
        _validate_version: Callable[[ProvisionVersion], None] = (
            _validate_final_version_carrier
        ),
        _recompute_row_identity: Callable[..., str] = _compute_row_identity,
        _recompute_row_root: Callable[..., str] = _compute_row_root,
        _base_producer_type: type[BaseVersionProducer] = BaseVersionProducer,
        _operation_producer_type: type[OperationVersionProducer] = (
            OperationVersionProducer
        ),
        _event_producer_type: type[TemporalEventVersionProducer] = (
            TemporalEventVersionProducer
        ),
        _contribution_producer_type: type[CommittedContributionVersionProducer] = (
            CommittedContributionVersionProducer
        ),
        _role_type: type[TimelineProducedVersionOutputRole] = (
            TimelineProducedVersionOutputRole
        ),
        _key_type: type[OutputKey] = OutputKey,
        _address_type: type[LegalAddress] = LegalAddress,
        _version_type: type[ProvisionVersion] = ProvisionVersion,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _same_output_key: Callable[[OutputKey, OutputKey], bool] = (
            _same_output_key_identity
        ),
        _version_root: Callable[[ProvisionVersion], str] = (
            _provision_version_root
        ),
    ) -> None:
        if type(self.producer) not in {
            _base_producer_type,
            _operation_producer_type,
            _event_producer_type,
            _contribution_producer_type,
        }:
            raise TypeError("producer must be an exact writable producer variant")
        if type(self.output_role) is not _role_type:
            raise TypeError("output_role must be TimelineProducedVersionOutputRole")
        _validate_output_subject(
            output_role=self.output_role,
            output_subject=self.output_subject,
            address=self.address,
            producer=self.producer,
        )
        if type(self.output_key) is not _key_type:
            raise TypeError("output_key must be an exact OutputKey")
        if type(self.address) is not _address_type:
            raise TypeError("address must be LegalAddress")
        if type(self.initial_version) is not _version_type:
            raise TypeError("initial_version must be ProvisionVersion")
        if type(self.final_version) is not _version_type:
            raise TypeError("final_version must be ProvisionVersion")
        _require_root(self.row_identity)
        _require_root(self.row_root)
        if type(self.population_coordinate) is not int or self.population_coordinate < 0:
            raise ValueError("population_coordinate must be a non-negative int")
        if self.enrichment_chain_root is not None:
            _require_root(self.enrichment_chain_root)
        _validate_version(self.initial_version)
        _validate_version(self.final_version)
        if (
            self.enrichment_chain_root is None
            and _version_root(self.initial_version)
            != _version_root(self.final_version)
        ):
            raise ValueError(
                "an unenriched produced row must retain its initial version"
            )
        _cross_check_output_key(
            output_key=self.output_key,
            producer=self.producer,
            output_role=self.output_role,
            output_subject=self.output_subject,
            address=self.address,
            final_version=self.final_version,
        )
        expected_output_key = _recompute_output_key(
            producer=self.producer,
            output_role=self.output_role,
            output_subject=self.output_subject,
            address=self.address,
            final_version=self.final_version,
        )
        if not _same_output_key(self.output_key, expected_output_key):
            raise ValueError("output_key does not recompute from row fields")
        expected_identity = _recompute_row_identity(output_key=self.output_key)
        if self.row_identity != expected_identity:
            raise ValueError("row_identity does not recompute from row fields")
        expected_root = _recompute_row_root(
            row_identity=self.row_identity,
            output_key=self.output_key,
            producer=self.producer,
            output_role=self.output_role,
            output_subject=self.output_subject,
            address=self.address,
            initial_version=self.initial_version,
            final_version=self.final_version,
            enrichment_chain_root=self.enrichment_chain_root,
        )
        if self.row_root != expected_root:
            raise ValueError("row_root does not recompute from row fields")
        object.__setattr__(self, "version", self.final_version)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineProducedVersionPopulation:
    rows: tuple[TimelineProducedVersionRow, ...]
    row_count: int
    population_root: str

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _PRODUCED_VERSION_POPULATION_SCHEMA,
    ) -> None:
        if type(self.rows) is not tuple or any(
            type(row) is not TimelineProducedVersionRow for row in self.rows
        ):
            raise TypeError("rows must be a tuple of TimelineProducedVersionRow")
        if type(self.row_count) is not int or self.row_count != len(self.rows):
            raise ValueError("row_count must equal len(rows)")
        _require_root(self.population_root)
        output_key_roots = [row.output_key.key_root for row in self.rows]
        if len(set(output_key_roots)) != len(output_key_roots):
            duplicate_root = next(
                root for root in output_key_roots if output_key_roots.count(root) > 1
            )
            raise TimelineOutputKeyCollisionError(output_key_root=duplicate_root)
        identities = [row.row_identity for row in self.rows]
        if len(set(identities)) != len(identities):
            raise ValueError("duplicate row_identity in produced-version population")
        if tuple(row.population_coordinate for row in self.rows) != tuple(
            range(len(self.rows))
        ):
            raise ValueError("population coordinates must be contiguous from zero")
        if tuple(row.row_root for row in self.rows) != tuple(
            sorted(row.row_root for row in self.rows)
        ):
            raise ValueError("produced-version rows must be in canonical root order")
        expected_root = _identity_hash(
            {
                "schema": _schema,
                "row_roots": sorted(row.row_root for row in self.rows),
            }
        )
        if self.population_root != expected_root:
            raise ValueError("population_root does not recompute from row roots")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineVersionEnrichmentJoin:
    temporal_event_producer_root: str
    creator_producer_root: str
    address: LegalAddress
    before_version: ProvisionVersion
    after_version: ProvisionVersion
    before_version_root: str
    after_version_root: str
    changed_fields: tuple[str, ...]
    enrichment_join_root: str

    def __post_init__(
        self,
        _validate_version: Callable[[ProvisionVersion], None] = (
            _validate_final_version_carrier
        ),
        _version_root: Callable[[ProvisionVersion], str] = (
            _provision_version_root
        ),
        _project_address: Callable[[LegalAddress], JsonValue] = (
            _closed_address_projection_value
        ),
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _ENRICHMENT_JOIN_SCHEMA,
    ) -> None:
        _require_root(self.temporal_event_producer_root)
        _require_root(self.creator_producer_root)
        if type(self.address) is not LegalAddress:
            raise TypeError("address must be LegalAddress")
        _validate_version(self.before_version)
        _validate_version(self.after_version)
        _require_root(self.before_version_root)
        _require_root(self.after_version_root)
        if type(self.changed_fields) is not tuple or any(
            type(field) is not str for field in self.changed_fields
        ):
            raise TypeError("changed_fields must be an exact tuple of exact strings")
        if not self.changed_fields:
            raise ValueError("changed_fields must be a nonempty subset")
        if any(
            field not in {"expires", "variant_kind"} for field in self.changed_fields
        ):
            raise ValueError(
                "changed_fields must be a subset of (expires, variant_kind)"
            )
        if len(self.changed_fields) != len(set(self.changed_fields)):
            raise ValueError("changed_fields must not repeat fields")
        canonical_changed_fields = tuple(
            field
            for field in ("expires", "variant_kind")
            if field in self.changed_fields
        )
        if self.changed_fields != canonical_changed_fields:
            raise ValueError(
                "changed_fields must use canonical enrichment-field order"
            )
        if self.before_version_root != _version_root(self.before_version):
            raise ValueError(
                "before_version_root does not recompute from before_version"
            )
        if self.after_version_root != _version_root(self.after_version):
            raise ValueError(
                "after_version_root does not recompute from after_version"
            )
        if self.before_version_root == self.after_version_root:
            raise ValueError("enrichment must change the version root")
        _require_root(self.enrichment_join_root)
        expected = _identity_hash(
            {
                "schema": _schema,
                "temporal_event_producer_root": self.temporal_event_producer_root,
                "creator_producer_root": self.creator_producer_root,
                "address": _project_address(self.address),
                "before_version_root": self.before_version_root,
                "after_version_root": self.after_version_root,
                "changed_fields": list(self.changed_fields),
            }
        )
        if self.enrichment_join_root != expected:
            raise ValueError("enrichment_join_root does not recompute")


def _production_join_root(
    *,
    producer_root: str,
    input_occurrence_root: str,
    terminal_receipt_root: str,
    produced_row_identities: tuple[str, ...],
    produced_row_roots: tuple[str, ...],
    enrichment_join_roots: tuple[str, ...],
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _schema: str = _PRODUCTION_JOIN_SCHEMA,
) -> str:
    if len(produced_row_identities) != len(produced_row_roots):
        raise ValueError("production join row identities and roots must align")
    produced_rows = list(
        zip(produced_row_identities, produced_row_roots, strict=True)
    )
    if any(
        produced_rows[index][0] > produced_rows[index + 1][0]
        for index in range(len(produced_rows) - 1)
    ):
        produced_rows.sort(key=lambda pair: pair[0])
    ordered_enrichment_roots = enrichment_join_roots
    if any(
        ordered_enrichment_roots[index] > ordered_enrichment_roots[index + 1]
        for index in range(len(ordered_enrichment_roots) - 1)
    ):
        ordered_enrichment_roots = tuple(sorted(enrichment_join_roots))
    return _identity_hash(
        {
            "schema": _schema,
            "producer_root": producer_root,
            "input_occurrence_root": input_occurrence_root,
            "terminal_receipt_root": terminal_receipt_root,
            "produced_row_identities": [identity for identity, _root in produced_rows],
            "produced_row_roots": [root for _identity, root in produced_rows],
            "enrichment_join_roots": list(ordered_enrichment_roots),
        }
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineVersionProductionJoin:
    producer: (
        BaseVersionProducer
        | OperationVersionProducer
        | TemporalEventVersionProducer
        | CommittedContributionVersionProducer
    )
    input_occurrence_root: str
    terminal_receipt_root: str
    produced_row_identities: tuple[str, ...]
    produced_row_roots: tuple[str, ...]
    enrichment_join_roots: tuple[str, ...]
    output_count: int
    enrichment_count: int
    join_root: str

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _join_root: Callable[..., str] = _production_join_root,
    ) -> None:
        if type(self.producer) not in {
            BaseVersionProducer,
            OperationVersionProducer,
            TemporalEventVersionProducer,
            CommittedContributionVersionProducer,
        }:
            raise TypeError("production join producer must be an exact variant")
        _require_root(self.input_occurrence_root)
        _require_root(self.terminal_receipt_root)
        if type(self.produced_row_identities) is not tuple:
            raise TypeError("produced_row_identities must be an exact tuple")
        if type(self.produced_row_roots) is not tuple:
            raise TypeError("produced_row_roots must be an exact tuple")
        if type(self.enrichment_join_roots) is not tuple:
            raise TypeError("enrichment_join_roots must be an exact tuple")
        for identity in self.produced_row_identities:
            _require_root(identity)
        for root in self.produced_row_roots:
            _require_root(root)
        for root in self.enrichment_join_roots:
            _require_root(root)
        if type(self.output_count) is not int or self.output_count < 0:
            raise TypeError("output_count must be a non-negative exact int")
        if type(self.enrichment_count) is not int or self.enrichment_count < 0:
            raise TypeError("enrichment_count must be a non-negative exact int")
        if len(self.produced_row_identities) != self.output_count:
            raise ValueError("produced_row_identities length must equal output_count")
        if len(self.produced_row_roots) != self.output_count:
            raise ValueError("produced_row_roots length must equal output_count")
        if len(self.enrichment_join_roots) != self.enrichment_count:
            raise ValueError("enrichment_join_roots length must equal enrichment_count")
        if len(set(self.produced_row_identities)) != len(self.produced_row_identities):
            raise ValueError("produced_row_identities must be unique within join")
        produced_pairs = tuple(
            zip(
                self.produced_row_identities,
                self.produced_row_roots,
                strict=True,
            )
        )
        if produced_pairs != tuple(sorted(produced_pairs, key=lambda pair: pair[0])):
            raise ValueError(
                "production join rows must be in canonical identity order"
            )
        if self.enrichment_join_roots != tuple(sorted(self.enrichment_join_roots)):
            raise ValueError(
                "production join enrichment roots must be in canonical order"
            )
        _require_root(self.join_root)
        expected_root = _join_root(
            producer_root=self.producer.producer_root,
            input_occurrence_root=self.input_occurrence_root,
            terminal_receipt_root=self.terminal_receipt_root,
            produced_row_identities=self.produced_row_identities,
            produced_row_roots=self.produced_row_roots,
            enrichment_join_roots=self.enrichment_join_roots,
        )
        if self.join_root != expected_root:
            raise ValueError("production join root does not recompute")


def _production_join_input_root_from_producer(
    producer: BaseVersionProducer
    | OperationVersionProducer
    | TemporalEventVersionProducer
    | CommittedContributionVersionProducer,
    _base_producer_type: type[BaseVersionProducer] = BaseVersionProducer,
    _operation_producer_type: type[OperationVersionProducer] = (
        OperationVersionProducer
    ),
    _event_producer_type: type[TemporalEventVersionProducer] = (
        TemporalEventVersionProducer
    ),
    _contribution_producer_type: type[CommittedContributionVersionProducer] = (
        CommittedContributionVersionProducer
    ),
) -> str:
    """Derive a production join's input claim from its retained producer."""

    if type(producer) is _base_producer_type:
        return producer.base_occurrence_root
    if type(producer) is _operation_producer_type:
        return producer.operation_occurrence_root
    if type(producer) is _event_producer_type:
        return producer.event_occurrence_root
    if type(producer) is _contribution_producer_type:
        return producer.contribution_occurrence_root
    raise TypeError("production join producer must be an exact writable variant")


def _production_join_terminal_root_from_producer(
    producer: BaseVersionProducer
    | OperationVersionProducer
    | TemporalEventVersionProducer
    | CommittedContributionVersionProducer,
    _base_producer_type: type[BaseVersionProducer] = BaseVersionProducer,
    _operation_producer_type: type[OperationVersionProducer] = (
        OperationVersionProducer
    ),
    _event_producer_type: type[TemporalEventVersionProducer] = (
        TemporalEventVersionProducer
    ),
    _contribution_producer_type: type[CommittedContributionVersionProducer] = (
        CommittedContributionVersionProducer
    ),
) -> str:
    """Derive a production join's terminal claim from its retained producer."""

    if type(producer) is _base_producer_type:
        return producer.terminal_receipt_root
    if type(producer) is _operation_producer_type:
        return producer.execution_terminal_receipt_root
    if type(producer) is _event_producer_type:
        return producer.event_occurrence_root
    if type(producer) is _contribution_producer_type:
        return producer.contribution_occurrence_root
    raise TypeError("production join producer must be an exact writable variant")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FinalOutputOccurrence:
    """Intrinsic final-map occurrence joined by its stable output key."""

    address: LegalAddress
    output_key: OutputKey
    final_version_root: str
    occurrence_root: str = field(init=False, repr=False, compare=False, hash=False)

    def __post_init__(
        self,
        _address_type: type[LegalAddress] = LegalAddress,
        _key_type: type[OutputKey] = OutputKey,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _same_address: Callable[[LegalAddress, LegalAddress], bool] = (
            _same_identity_address
        ),
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _occurrence_schema: str = _FINAL_MAP_OCCURRENCE_SCHEMA,
        _project_address: Callable[[LegalAddress], JsonValue] = (
            _closed_address_projection_value
        ),
    ) -> None:
        if type(self.address) is not _address_type:
            raise TypeError("address must be LegalAddress")
        if type(self.output_key) is not _key_type:
            raise TypeError("output_key must be an exact OutputKey")
        _require_root(self.final_version_root)
        if not _same_address(self.output_key.address, self.address):
            raise ValueError("final occurrence address does not match its output key")
        if self.output_key.final_version_root != self.final_version_root:
            raise ValueError(
                "final occurrence version root does not match its output key"
            )
        object.__setattr__(
            self,
            "occurrence_root",
            _identity_hash(
                {
                    "schema": _occurrence_schema,
                    "address": _project_address(self.address),
                    "output_key_root": self.output_key.key_root,
                    "final_version_root": self.final_version_root,
                }
            ),
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineVersionReconciliationReceipt:
    map_occurrence: FinalOutputOccurrence
    produced_row_identity: str
    produced_row_root: str
    receipt_root: str

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _schema: str = _RECONCILIATION_RECEIPT_SCHEMA,
    ) -> None:
        if type(self.map_occurrence) is not FinalOutputOccurrence:
            raise TypeError("map_occurrence must be FinalOutputOccurrence")
        _require_root(self.produced_row_identity)
        _require_root(self.produced_row_root)
        _require_root(self.receipt_root)
        expected = _identity_hash(
            {
                "schema": _schema,
                "map_occurrence_root": self.map_occurrence.occurrence_root,
                "produced_row_identity": self.produced_row_identity,
                "produced_row_root": self.produced_row_root,
            }
        )
        if self.receipt_root != expected:
            raise ValueError("receipt_root does not recompute")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineProducedVersionJoinPopulations:
    production_joins: tuple[TimelineVersionProductionJoin, ...]
    production_join_population_root: str
    enrichment_joins: tuple[TimelineVersionEnrichmentJoin, ...]
    enrichment_join_population_root: str
    reconciliation_receipts: tuple[TimelineVersionReconciliationReceipt, ...]
    reconciliation_receipt_population_root: str

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _production_schema: str = _PRODUCTION_JOIN_SCHEMA,
        _enrichment_schema: str = _ENRICHMENT_JOIN_SCHEMA,
        _reconciliation_schema: str = _RECONCILIATION_RECEIPT_SCHEMA,
    ) -> None:
        if type(self.production_joins) is not tuple or any(
            type(join) is not TimelineVersionProductionJoin
            for join in self.production_joins
        ):
            raise TypeError(
                "production_joins must contain exact TimelineVersionProductionJoin values"
            )
        if type(self.enrichment_joins) is not tuple or any(
            type(join) is not TimelineVersionEnrichmentJoin
            for join in self.enrichment_joins
        ):
            raise TypeError(
                "enrichment_joins must contain exact TimelineVersionEnrichmentJoin values"
            )
        if type(self.reconciliation_receipts) is not tuple or any(
            type(receipt) is not TimelineVersionReconciliationReceipt
            for receipt in self.reconciliation_receipts
        ):
            raise TypeError(
                "reconciliation_receipts must contain exact reconciliation values"
            )
        if tuple(join.join_root for join in self.production_joins) != tuple(
            sorted(join.join_root for join in self.production_joins)
        ):
            raise ValueError("production_joins must be in canonical root order")
        if tuple(
            join.enrichment_join_root for join in self.enrichment_joins
        ) != tuple(
            sorted(join.enrichment_join_root for join in self.enrichment_joins)
        ):
            raise ValueError("enrichment_joins must be in canonical root order")
        if tuple(
            receipt.receipt_root for receipt in self.reconciliation_receipts
        ) != tuple(
            sorted(
                receipt.receipt_root for receipt in self.reconciliation_receipts
            )
        ):
            raise ValueError(
                "reconciliation_receipts must be in canonical root order"
            )
        _require_root(self.production_join_population_root)
        _require_root(self.enrichment_join_population_root)
        _require_root(self.reconciliation_receipt_population_root)
        expected_production_root = _identity_hash(
            {
                "schema": _production_schema + ".population",
                "join_roots": [
                    join.join_root for join in self.production_joins
                ],
            }
        )
        if self.production_join_population_root != expected_production_root:
            raise ValueError(
                "production_join_population_root does not recompute from joins"
            )
        expected_enrichment_root = _identity_hash(
            {
                "schema": _enrichment_schema + ".population",
                "join_roots": [
                    join.enrichment_join_root for join in self.enrichment_joins
                ],
            }
        )
        if self.enrichment_join_population_root != expected_enrichment_root:
            raise ValueError(
                "enrichment_join_population_root does not recompute from joins"
            )
        expected_reconciliation_root = _identity_hash(
            {
                "schema": _reconciliation_schema + ".population",
                "receipt_roots": [
                    receipt.receipt_root
                    for receipt in self.reconciliation_receipts
                ],
            }
        )
        if (
            self.reconciliation_receipt_population_root
            != expected_reconciliation_root
        ):
            raise ValueError(
                "reconciliation_receipt_population_root does not recompute from receipts"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventPlanningInputPopulation:
    """Exact immutable compile inputs used by standalone-event preflight."""

    base_statute_id: str
    operations: tuple[LegalOperation, ...]
    operation_identity_population: OperationIdentityPopulationProjection
    temporal_event_population: TimelineHistoryEventOccurrencePopulation
    authority_selection_population: StandaloneEventAuthoritySelectionPopulation

    def __post_init__(
        self,
        _without_scope_confidence: Callable[[LegalOperation], LegalOperation] = (
            build_legal_operation_without_scope_confidence
        ),
    ) -> None:
        if type(self.base_statute_id) is not str or not self.base_statute_id:
            raise ValueError("base_statute_id must be a non-empty exact str")
        if type(self.operations) is not tuple or any(
            type(operation) is not LegalOperation for operation in self.operations
        ):
            raise TypeError("operations must contain exact LegalOperation values")
        if (
            type(self.operation_identity_population)
            is not OperationIdentityPopulationProjection
        ):
            raise TypeError(
                "operation_identity_population must be an exact "
                "OperationIdentityPopulationProjection"
            )
        if (
            type(self.temporal_event_population)
            is not TimelineHistoryEventOccurrencePopulation
        ):
            raise TypeError(
                "temporal_event_population must be an exact "
                "TimelineHistoryEventOccurrencePopulation"
            )
        if (
            type(self.authority_selection_population)
            is not StandaloneEventAuthoritySelectionPopulation
        ):
            raise TypeError(
                "authority_selection_population must be an exact "
                "StandaloneEventAuthoritySelectionPopulation"
            )
        authority_population = self.authority_selection_population
        if authority_population.temporal_event_population is not (
            self.temporal_event_population
        ):
            raise ValueError(
                "authority selections must retain the exact ordered event "
                "population carrier"
            )
        legacy_account = (
            authority_population.complete_history_input_account.legacy_input_account
        )
        if legacy_account.base_statute_id != self.base_statute_id:
            raise ValueError(
                "complete input account base statute does not match the "
                "standalone-event input population"
            )
        if legacy_account.operation_count != len(self.operations):
            raise ValueError(
                "complete input account operation count does not match the exact "
                "operation population"
            )
        projected_operations = tuple(
            _without_scope_confidence(operation) for operation in self.operations
        )
        if (
            self.operation_identity_population.input_operations
            != projected_operations
        ):
            raise ValueError(
                "operation identity population must bind the exact input operation "
                "coordinates"
            )
        for event, selection in zip(
            self.temporal_event_population.events,
            authority_population.selections,
            strict=True,
        ):
            operation_coordinate = (
                selection.selected_operation_occurrence_coordinate
            )
            if operation_coordinate is None:
                if selection.authority_source != event.source:
                    raise ValueError(
                        "operationless authority selection must retain the event's "
                        "exact authority source"
                    )
                continue
            operation = self.operations[operation_coordinate]
            if event.source is not None:
                raise ValueError(
                    "an event with its own authority source must be canonically "
                    "operationless"
                )
            if selection.authority_source != operation.source:
                raise ValueError(
                    "selected-operation authority must retain the selected "
                    "operation's exact source"
                )


def _full_provision_version_projection(
    version: ProvisionVersion,
    _version_type: type[ProvisionVersion] = ProvisionVersion,
    _project_applicability: Callable[
        [Sequence[ScopePredicate]], tuple[tuple[str, tuple[str, ...]], ...]
    ] = _applicability_projection,
    _project_origin: Callable[
        [ProvisionWriteOrigin | None], _ReplayOriginProjection
    ] = _replay_origin_projection,
    _content_hash: Callable[[IRNode | None], str] = irnode_content_hash,
    _project_source: Callable[[OperationSource], JsonValue] = (
        _timeline_input_source_projection
    ),
    _project_contribution: Callable[
        [CommittedContributionWriteOrigin], JsonValue
    ] = _frozen_committed_contribution_origin_projection,
    _operation_type: type[ProvisionWriteOrigin] = ProvisionWriteOrigin,
    _contribution_type: type[CommittedContributionWriteOrigin] = (
        CommittedContributionWriteOrigin
    ),
) -> JsonValue:
    """Incumbent complete serving-history carrier projection.

    This compatibility projection deliberately retains legacy enumeration
    fields and the text-only content hash. It is not an output-identity or
    finalized-map root preimage. Enrichment comparison adds canonical IR
    content through :func:`_enrichment_provision_version_projection`.

    Operation and ``None`` origins keep the incumbent untagged ``op_id``
    object.  Committed contributions emit the tagged codec object; there is
    no operation-decoder fallback.
    """

    if type(version) is not _version_type:
        raise TypeError("version must be an exact ProvisionVersion")
    for field_name, value in (
        ("effective", version.effective),
        ("enacted", version.enacted),
        ("expires", version.expires),
        ("variant_kind", version.variant_kind),
        ("snapshot_ownership", version.snapshot_ownership),
    ):
        if type(value) is not str:
            raise TypeError(
                f"ProvisionVersion.{field_name} must be an exact str for projection"
            )
    if type(version.operation_sequence) is not int:
        raise TypeError(
            "ProvisionVersion.operation_sequence must be an exact int for projection"
        )
    if type(version.applicability) is not tuple:
        raise TypeError("ProvisionVersion.applicability must be an exact tuple")

    source = version.source
    origin = version.replay_origin
    if origin is None or type(origin) is _operation_type:
        (
            origin_op_id,
            origin_action,
            origin_original,
            origin_landed,
            origin_destination,
            origin_effective,
        ) = _project_origin(origin if type(origin) is _operation_type else None)
        replay_origin: JsonValue = {
            "op_id": origin_op_id,
            "action": origin_action,
            "original_target": origin_original,
            "landed_target": origin_landed,
            "declared_destination": origin_destination,
            "resolved_effective": origin_effective,
        }
    elif type(origin) is _contribution_type:
        replay_origin = _project_contribution(origin)
    else:
        raise TypeError(
            "full version replay_origin must be exactly ProvisionWriteOrigin, "
            "CommittedContributionWriteOrigin, or None"
        )
    return {
        "effective": version.effective,
        "enacted": version.enacted,
        "expires": version.expires,
        "variant_kind": version.variant_kind,
        "operation_sequence": version.operation_sequence,
        "applicability": [
            [dimension, list(includes)]
            for dimension, includes in _project_applicability(
                version.applicability
            )
        ],
        "content_hash": _recorded_content_digest(
            version,
            _content_hash=_content_hash,
        ),
        "source": (
            _project_source(source) if source is not None else None
        ),
        "snapshot_ownership": version.snapshot_ownership or None,
        "replay_origin": replay_origin,
    }


def _enrichment_provision_version_projection(
    version: ProvisionVersion,
    _project_version: Callable[[ProvisionVersion], JsonValue] = (
        _full_provision_version_projection
    ),
    _project_content: Callable[[IRNode], dict[str, WireValue]] = (
        IRNode.to_jsonable_dict
    ),
) -> JsonValue:
    """Add canonical IR content for enrichment-only comparison."""

    projection = _project_version(version)
    projection["content"] = (
        _project_content(version.content)
        if version.content is not None
        else None
    )
    return projection


def _enrichment_changed_fields(
    before_version: ProvisionVersion,
    after_version: ProvisionVersion,
    _project_version: Callable[[ProvisionVersion], JsonValue] = (
        _enrichment_provision_version_projection
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> tuple[str, ...]:
    before_projection = _project_version(before_version)
    after_projection = _project_version(after_version)
    permitted = frozenset({"expires", "variant_kind"})
    before_fixed = {
        key: value
        for key, value in before_projection.items()
        if key not in permitted
    }
    after_fixed = {
        key: value
        for key, value in after_projection.items()
        if key not in permitted
    }
    if _canonical_bytes(before_fixed) != _canonical_bytes(after_fixed):
        raise ValueError("enrichment changed a field outside expires/variant_kind")
    changed: list[str] = []
    if _canonical_bytes(before_projection["expires"]) != _canonical_bytes(
        after_projection["expires"]
    ):
        changed.append("expires")
    if _canonical_bytes(before_projection["variant_kind"]) != _canonical_bytes(
        after_projection["variant_kind"]
    ):
        changed.append("variant_kind")
    if not changed:
        raise ValueError("enrichment requires a nonempty changed-field subset")
    return tuple(changed)


STANDALONE_EVENT_PLANNING_POLICY_ID = (
    "timeline.standalone_event.immutable_write_plan.v1"
)


class StandaloneEventBatchAtomicity(Enum):
    """Declared application rule for one standalone-event write batch."""

    ALL_WRITES = "all_writes"


class StandaloneEventPlanningReason(Enum):
    """Closed reasons for an address or event planning terminal."""

    NO_STATE_CHANGE = "no_state_change"
    NO_SUPPORTED_APPLICABILITY = "no_supported_applicability"
    ALREADY_ACTIVE = "already_active"
    SELECTION_CONFLICT = "selection_conflict"
    EMPTY_SAME_DAY_INTERVAL = "empty_same_day_interval"
    NO_MATCHING_ADDRESS = "no_matching_address"
    MISSING_EXECUTION_DATE = "missing_execution_date"
    NO_ACTIVE_CONTENT = "no_active_content"
    NO_PRIOR_SUBSTANTIVE_CONTENT = "no_prior_substantive_content"


class StandaloneEventPlanningContradictionKind(Enum):
    """Closed contradictions detected while constructing an immutable plan."""

    EVENT_OCCURRENCE = "event_occurrence"
    BINDING_MODE = "binding_mode"
    TARGET_STATUTE = "target_statute"
    AUTHORITY_SOURCE = "authority_source"
    SELECTED_OPERATION = "selected_operation"
    BRANCH_CONTEXT = "branch_context"
    POLICY = "policy"
    SNAPSHOT_COMMITMENT = "snapshot_commitment"


class StandaloneEventPlanPreflightContradictionKind(Enum):
    """Closed contradictions found by the workspace before publication."""

    PRODUCER_POPULATION = "producer_population"
    INPUT_POPULATION = "input_population"
    EVENT_OCCURRENCE = "event_occurrence"
    AUTHORITY_SELECTION = "authority_selection"
    EVENT_ALREADY_APPLIED = "event_already_applied"
    TARGET_STATUTE = "target_statute"
    SELECTED_OPERATION = "selected_operation"
    PLANNER_OUTCOME = "planner_outcome"
    SNAPSHOT_STALE = "snapshot_stale"
    WRITE_PREDECESSOR = "write_predecessor"
    WRITE_SUBJECT = "write_subject"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventOperationlessWriterSubject:
    """An event writer whose authority context is carried by the event itself."""

    event: TemporalEvent
    event_producer: TemporalEventVersionProducer
    target_statute: str
    authority_source: OperationSource | None
    branch_context: BranchContext
    planning_policy_id: str

    def __post_init__(self) -> None:
        if type(self.event) is not TemporalEvent:
            raise TypeError("event must be an exact TemporalEvent")
        if type(self.event_producer) is not TemporalEventVersionProducer:
            raise TypeError(
                "event_producer must be an exact TemporalEventVersionProducer"
            )
        if type(self.target_statute) is not str:
            raise TypeError("target_statute must be an exact str")
        if self.authority_source is not None and type(
            self.authority_source
        ) is not OperationSource:
            raise TypeError("authority_source must be an exact OperationSource or None")
        if type(self.branch_context) is not BranchContext:
            raise TypeError("branch_context must be an exact BranchContext")
        if type(self.planning_policy_id) is not str:
            raise TypeError("planning_policy_id must be an exact str")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventSelectedOperationWriterSubject:
    """An event writer bound to one exact selected operation occurrence."""

    event: TemporalEvent
    event_producer: TemporalEventVersionProducer
    target_statute: str
    authority_source: OperationSource
    branch_context: BranchContext
    planning_policy_id: str
    selected_operation: LegalOperation
    selected_operation_producer: OperationVersionProducer

    def __post_init__(self) -> None:
        if type(self.event) is not TemporalEvent:
            raise TypeError("event must be an exact TemporalEvent")
        if type(self.event_producer) is not TemporalEventVersionProducer:
            raise TypeError(
                "event_producer must be an exact TemporalEventVersionProducer"
            )
        if type(self.target_statute) is not str:
            raise TypeError("target_statute must be an exact str")
        if type(self.authority_source) is not OperationSource:
            raise TypeError("authority_source must be an exact OperationSource")
        if type(self.branch_context) is not BranchContext:
            raise TypeError("branch_context must be an exact BranchContext")
        if type(self.planning_policy_id) is not str:
            raise TypeError("planning_policy_id must be an exact str")
        if type(self.selected_operation) is not LegalOperation:
            raise TypeError("selected_operation must be an exact LegalOperation")
        if type(self.selected_operation_producer) is not OperationVersionProducer:
            raise TypeError(
                "selected_operation_producer must be an exact OperationVersionProducer"
            )


type StandaloneEventWriterSubject = (
    StandaloneEventOperationlessWriterSubject
    | StandaloneEventSelectedOperationWriterSubject
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventCurrentOutput:
    """One immutable output entry supplied to the standalone-event planner."""

    output_occurrence_id: str
    version_commitment: str
    output_role: TimelineProducedVersionOutputRole
    version: ProvisionVersion

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _validate_version: Callable[[ProvisionVersion], None] = (
            _validate_final_version_carrier
        ),
    ) -> None:
        _require_root(self.output_occurrence_id)
        _require_root(self.version_commitment)
        if type(self.output_role) is not TimelineProducedVersionOutputRole:
            raise TypeError("output_role must be an exact produced-version role")
        _validate_version(self.version)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventTimelineSnapshot:
    """One address and its complete ordered immutable output preimage."""

    address: LegalAddress
    outputs: tuple[StandaloneEventCurrentOutput, ...]

    def __post_init__(self) -> None:
        if type(self.address) is not LegalAddress:
            raise TypeError("snapshot address must be an exact LegalAddress")
        if type(self.outputs) is not tuple or any(
            type(output) is not StandaloneEventCurrentOutput
            for output in self.outputs
        ):
            raise TypeError(
                "snapshot outputs must be a tuple of exact current outputs"
            )
        output_ids = tuple(output.output_occurrence_id for output in self.outputs)
        if len(output_ids) != len(set(output_ids)):
            raise ValueError("snapshot output occurrence IDs must be unique")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventPlanningRequest:
    """Closed immutable input to standalone-event planning."""

    subject: StandaloneEventWriterSubject
    input_population: StandaloneEventPlanningInputPopulation
    timeline_snapshots: tuple[StandaloneEventTimelineSnapshot, ...]

    def __post_init__(self) -> None:
        if type(self.subject) not in {
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventSelectedOperationWriterSubject,
        }:
            raise TypeError("subject must be a closed standalone-event writer subject")
        if type(self.input_population) is not StandaloneEventPlanningInputPopulation:
            raise TypeError(
                "input_population must be an exact standalone-event input population"
            )
        if type(self.timeline_snapshots) is not tuple or any(
            type(snapshot) is not StandaloneEventTimelineSnapshot
            for snapshot in self.timeline_snapshots
        ):
            raise TypeError(
                "timeline_snapshots must be a tuple of exact snapshots"
            )
        addresses = tuple(snapshot.address for snapshot in self.timeline_snapshots)
        if len(addresses) != len(set(addresses)):
            raise ValueError("timeline snapshot addresses must be unique")
        output_ids = tuple(
            output.output_occurrence_id
            for snapshot in self.timeline_snapshots
            for output in snapshot.outputs
        )
        if len(output_ids) != len(set(output_ids)):
            raise ValueError(
                "planning request output occurrence IDs must be globally unique"
            )


def _standalone_event_snapshot_population_root(
    snapshots: tuple[StandaloneEventTimelineSnapshot, ...],
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
    _address_key: Callable[[LegalAddress], bytes] = (
        _canonical_address_projection_key
    ),
) -> str:
    """Commit the address-canonical planner preimage without a public root."""

    if type(snapshots) is not tuple or any(
        type(snapshot) is not StandaloneEventTimelineSnapshot
        for snapshot in snapshots
    ):
        raise TypeError("snapshots must contain exact timeline snapshots")
    return _identity_hash(
        {
            "schema": "timeline.standalone_event.snapshot_population.internal.v1",
            "timelines": [
                {
                    "address": _project_address(snapshot.address),
                    "outputs": [
                        {
                            "output_occurrence_id": output.output_occurrence_id,
                            "version_commitment": output.version_commitment,
                            "output_role": output.output_role.value,
                        }
                        for output in snapshot.outputs
                    ],
                }
                for snapshot in sorted(
                    snapshots,
                    key=lambda row: _address_key(row.address),
                )
            ],
        }
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventAddressWrites:
    address: LegalAddress
    write_count: int

    def __post_init__(self) -> None:
        if type(self.address) is not LegalAddress:
            raise TypeError("address must be an exact LegalAddress")
        if type(self.write_count) is not int or self.write_count <= 0:
            raise ValueError("write_count must be a positive exact int")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventAddressNoWrite:
    address: LegalAddress
    reason: StandaloneEventPlanningReason

    def __post_init__(self) -> None:
        if type(self.address) is not LegalAddress:
            raise TypeError("address must be an exact LegalAddress")
        if type(self.reason) is not StandaloneEventPlanningReason:
            raise TypeError("reason must be a standalone-event planning reason")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventAddressWithheld:
    address: LegalAddress
    reason: StandaloneEventPlanningReason

    def __post_init__(self) -> None:
        if type(self.address) is not LegalAddress:
            raise TypeError("address must be an exact LegalAddress")
        if type(self.reason) is not StandaloneEventPlanningReason:
            raise TypeError("reason must be a standalone-event planning reason")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventAddressUnavailable:
    address: LegalAddress
    reason: StandaloneEventPlanningReason

    def __post_init__(self) -> None:
        if type(self.address) is not LegalAddress:
            raise TypeError("address must be an exact LegalAddress")
        if type(self.reason) is not StandaloneEventPlanningReason:
            raise TypeError("reason must be a standalone-event planning reason")


type StandaloneEventAddressOutcome = (
    StandaloneEventAddressWrites
    | StandaloneEventAddressNoWrite
    | StandaloneEventAddressWithheld
    | StandaloneEventAddressUnavailable
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventAppendVersion:
    address: LegalAddress
    output_role: TimelineProducedVersionOutputRole
    successor_version: ProvisionVersion
    event_subject: StandaloneEventWriterSubject

    def __post_init__(
        self,
        _validate_version: Callable[[ProvisionVersion], None] = (
            _validate_final_version_carrier
        ),
    ) -> None:
        if type(self.address) is not LegalAddress:
            raise TypeError("append address must be an exact LegalAddress")
        if self.output_role is not TimelineProducedVersionOutputRole.TEMPORAL_EVENT_OUTPUT:
            raise ValueError("append writes must use the temporal-event output role")
        _validate_version(self.successor_version)
        if type(self.event_subject) not in {
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventSelectedOperationWriterSubject,
        }:
            raise TypeError("append event_subject must be a closed writer subject")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventReplaceVersion:
    address: LegalAddress
    expected_predecessor_output_id: str
    expected_predecessor_version_commitment: str
    output_role: TimelineProducedVersionOutputRole
    successor_version: ProvisionVersion
    event_subject: StandaloneEventWriterSubject

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _version_root: Callable[[ProvisionVersion], str] = _provision_version_root,
        _validate_version: Callable[[ProvisionVersion], None] = (
            _validate_final_version_carrier
        ),
    ) -> None:
        if type(self.address) is not LegalAddress:
            raise TypeError("replacement address must be an exact LegalAddress")
        _require_root(self.expected_predecessor_output_id)
        _require_root(self.expected_predecessor_version_commitment)
        if type(self.output_role) is not TimelineProducedVersionOutputRole:
            raise TypeError("replacement output_role must be an exact role")
        _validate_version(self.successor_version)
        if (
            self.expected_predecessor_version_commitment
            == _version_root(self.successor_version)
        ):
            raise ValueError("replacement successor must change the version commitment")
        if type(self.event_subject) not in {
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventSelectedOperationWriterSubject,
        }:
            raise TypeError(
                "replacement event_subject must be a closed writer subject"
            )


type StandaloneEventWrite = (
    StandaloneEventAppendVersion
    | StandaloneEventReplaceVersion
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventPlanningContradiction:
    kind: StandaloneEventPlanningContradictionKind
    expected: str
    observed: str

    def __post_init__(self) -> None:
        if type(self.kind) is not StandaloneEventPlanningContradictionKind:
            raise TypeError("kind must be a planning contradiction kind")
        if type(self.expected) is not str or type(self.observed) is not str:
            raise TypeError("contradiction values must be exact strings")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventWriteBatch:
    request: StandaloneEventPlanningRequest
    writes: tuple[StandaloneEventWrite, ...]
    address_outcomes: tuple[StandaloneEventAddressOutcome, ...]
    diagnostics: tuple["TimelineIssue", ...]
    atomicity: StandaloneEventBatchAtomicity

    def __post_init__(self) -> None:
        if type(self.request) is not StandaloneEventPlanningRequest:
            raise TypeError("request must be an exact planning request")
        if type(self.writes) is not tuple or not self.writes or any(
            type(write) not in {
                StandaloneEventAppendVersion,
                StandaloneEventReplaceVersion,
            }
            for write in self.writes
        ):
            raise TypeError("writes must be a non-empty tuple of closed write variants")
        if type(self.address_outcomes) is not tuple or any(
            type(outcome) not in {
                StandaloneEventAddressWrites,
                StandaloneEventAddressNoWrite,
                StandaloneEventAddressWithheld,
                StandaloneEventAddressUnavailable,
            }
            for outcome in self.address_outcomes
        ):
            raise TypeError("address_outcomes must contain closed address outcomes")
        if type(self.diagnostics) is not tuple:
            raise TypeError("diagnostics must be an exact tuple")
        if type(self.atomicity) is not StandaloneEventBatchAtomicity:
            raise TypeError("atomicity must be a standalone-event batch rule")
        if any(write.event_subject != self.request.subject for write in self.writes):
            raise ValueError("every write must retain the exact request subject")
        planned_count = sum(
            outcome.write_count
            for outcome in self.address_outcomes
            if type(outcome) is StandaloneEventAddressWrites
        )
        if planned_count != len(self.writes):
            raise ValueError("address write counts must account for every batch write")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventNoWrite:
    request: StandaloneEventPlanningRequest
    address_outcomes: tuple[StandaloneEventAddressOutcome, ...]
    diagnostics: tuple["TimelineIssue", ...]
    reason: StandaloneEventPlanningReason

    def __post_init__(self) -> None:
        if type(self.request) is not StandaloneEventPlanningRequest:
            raise TypeError("request must be an exact planning request")
        if type(self.address_outcomes) is not tuple or any(
            type(outcome) not in {
                StandaloneEventAddressNoWrite,
                StandaloneEventAddressWithheld,
                StandaloneEventAddressUnavailable,
            }
            for outcome in self.address_outcomes
        ):
            raise TypeError("no-write address outcomes contain an invalid variant")
        if type(self.diagnostics) is not tuple:
            raise TypeError("diagnostics must be an exact tuple")
        if type(self.reason) is not StandaloneEventPlanningReason:
            raise TypeError("reason must be a standalone-event planning reason")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventWithheld:
    request: StandaloneEventPlanningRequest
    address_outcomes: tuple[StandaloneEventAddressOutcome, ...]
    diagnostics: tuple["TimelineIssue", ...]
    reason: StandaloneEventPlanningReason

    def __post_init__(self) -> None:
        if type(self.request) is not StandaloneEventPlanningRequest:
            raise TypeError("request must be an exact planning request")
        if type(self.address_outcomes) is not tuple or any(
            type(outcome) not in {
                StandaloneEventAddressNoWrite,
                StandaloneEventAddressWithheld,
                StandaloneEventAddressUnavailable,
            }
            for outcome in self.address_outcomes
        ):
            raise TypeError("withheld address outcomes contain an invalid variant")
        if not any(
            type(outcome) is StandaloneEventAddressWithheld
            for outcome in self.address_outcomes
        ):
            raise ValueError("withheld outcome requires a withheld address")
        if type(self.diagnostics) is not tuple:
            raise TypeError("diagnostics must be an exact tuple")
        if type(self.reason) is not StandaloneEventPlanningReason:
            raise TypeError("reason must be a standalone-event planning reason")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventUnavailable:
    request: StandaloneEventPlanningRequest
    address_outcomes: tuple[StandaloneEventAddressOutcome, ...]
    diagnostics: tuple["TimelineIssue", ...]
    reason: StandaloneEventPlanningReason

    def __post_init__(self) -> None:
        if type(self.request) is not StandaloneEventPlanningRequest:
            raise TypeError("request must be an exact planning request")
        if type(self.address_outcomes) is not tuple or any(
            type(outcome) not in {
                StandaloneEventAddressNoWrite,
                StandaloneEventAddressWithheld,
                StandaloneEventAddressUnavailable,
            }
            for outcome in self.address_outcomes
        ):
            raise TypeError("unavailable address outcomes contain an invalid variant")
        if type(self.diagnostics) is not tuple:
            raise TypeError("diagnostics must be an exact tuple")
        if type(self.reason) is not StandaloneEventPlanningReason:
            raise TypeError("reason must be a standalone-event planning reason")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventContradicted:
    request: StandaloneEventPlanningRequest
    contradiction: StandaloneEventPlanningContradiction
    diagnostics: tuple["TimelineIssue", ...]

    def __post_init__(self) -> None:
        if type(self.request) is not StandaloneEventPlanningRequest:
            raise TypeError("request must be an exact planning request")
        if type(self.contradiction) is not StandaloneEventPlanningContradiction:
            raise TypeError("contradiction must be an exact planning contradiction")
        if type(self.diagnostics) is not tuple:
            raise TypeError("diagnostics must be an exact tuple")


type StandaloneEventPlanningOutcome = (
    StandaloneEventWriteBatch
    | StandaloneEventNoWrite
    | StandaloneEventWithheld
    | StandaloneEventUnavailable
    | StandaloneEventContradicted
)

type StandaloneEventPlanner = Callable[
    [StandaloneEventPlanningRequest], StandaloneEventPlanningOutcome
]


def _standalone_event_planning_outcome_projection(
    outcome: StandaloneEventPlanningOutcome,
    *,
    timeline_issue_type: type["TimelineIssue"],
    _version_root: Callable[[ProvisionVersion], str] = _provision_version_root,
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
    _address_key: Callable[[LegalAddress], bytes] = (
        _canonical_address_projection_key
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> JsonValue:
    """Project every planner-owned outcome field for exact preflight equality."""

    if type(outcome) not in {
        StandaloneEventWriteBatch,
        StandaloneEventNoWrite,
        StandaloneEventWithheld,
        StandaloneEventUnavailable,
        StandaloneEventContradicted,
    }:
        raise TypeError("outcome must be a closed standalone-event outcome")
    request = outcome.request
    subject = request.subject
    event_ref = subject.event_producer.event_occurrence_ref
    subject_projection: dict[str, JsonValue] = {
        "variant": type(subject).__name__,
        "event_id": subject.event.event_id,
        "event_producer_root": subject.event_producer.producer_root,
        "event_occurrence_root": subject.event_producer.event_occurrence_root,
        "event_input_account_root": event_ref.input_account_root,
        "event_occurrence_coordinate": event_ref.occurrence_coordinate,
        "target_statute": subject.target_statute,
        "planning_policy_id": subject.planning_policy_id,
        "branch_context": {
            "authority_layer": subject.branch_context.authority_layer,
            "legal_status": subject.branch_context.legal_status,
            "branch_id": subject.branch_context.branch_id,
            "scenario_id": subject.branch_context.scenario_id,
        },
    }
    if type(subject) is StandaloneEventSelectedOperationWriterSubject:
        operation_ref = subject.selected_operation_producer.input_occurrence_ref
        subject_projection["selected_operation"] = {
            "operation_occurrence_root": (
                subject.selected_operation_producer.operation_occurrence_root
            ),
            "candidate_occurrence_root": (
                subject.selected_operation_producer.candidate_occurrence_root
            ),
            "execution_terminal_receipt_root": (
                subject.selected_operation_producer.execution_terminal_receipt_root
            ),
            "input_account_root": operation_ref.input_account_root,
            "occurrence_coordinate": operation_ref.occurrence_coordinate,
        }
    input_population = request.input_population
    request_projection: JsonValue = {
        "subject": subject_projection,
        "base_statute_id": input_population.base_statute_id,
        "operation_identity_population_root": (
            input_population.operation_identity_population.account_root
        ),
        "temporal_event_population_root": (
            input_population.temporal_event_population.population_root
        ),
        "snapshot_population_root": _standalone_event_snapshot_population_root(
            request.timeline_snapshots
        ),
    }

    address_outcomes: list[JsonValue] = []
    outcome_address_rows = (
        ()
        if type(outcome) is StandaloneEventContradicted
        else outcome.address_outcomes
    )
    for address_outcome in sorted(
        outcome_address_rows,
        key=lambda row: _address_key(row.address),
    ):
        projected: dict[str, JsonValue] = {
            "variant": type(address_outcome).__name__,
            "address": _project_address(address_outcome.address),
        }
        if type(address_outcome) is StandaloneEventAddressWrites:
            projected["write_count"] = address_outcome.write_count
        else:
            projected["reason"] = address_outcome.reason.value
        address_outcomes.append(projected)

    diagnostics: list[JsonValue] = []
    for diagnostic in outcome.diagnostics:
        if type(diagnostic) is not timeline_issue_type:
            raise TypeError("planner diagnostics must contain exact TimelineIssue values")
        diagnostics.append(
            {
                "kind": diagnostic.kind,
                "message": diagnostic.message,
                "address": (
                    _project_address(diagnostic.address)
                    if diagnostic.address is not None
                    else None
                ),
                "source_statute": diagnostic.source_statute,
                "witness_event_ids": list(diagnostic.witness_event_ids),
                "witness_source_statutes": list(
                    diagnostic.witness_source_statutes
                ),
                "witness_execution_dates": list(
                    diagnostic.witness_execution_dates
                ),
            }
        )
    diagnostics.sort(key=_canonical_bytes)

    projection: dict[str, JsonValue] = {
        "variant": type(outcome).__name__,
        "request": request_projection,
        "address_outcomes": address_outcomes,
        "diagnostics": diagnostics,
    }
    if type(outcome) is StandaloneEventWriteBatch:
        writes: list[JsonValue] = []
        for write in outcome.writes:
            projected_write: dict[str, JsonValue] = {
                "variant": type(write).__name__,
                "address": _project_address(write.address),
                "output_role": write.output_role.value,
                "successor_version_commitment": _version_root(
                    write.successor_version
                ),
                "event_producer_root": write.event_subject.event_producer.producer_root,
            }
            if type(write) is StandaloneEventReplaceVersion:
                projected_write["expected_predecessor_output_id"] = (
                    write.expected_predecessor_output_id
                )
                projected_write["expected_predecessor_version_commitment"] = (
                    write.expected_predecessor_version_commitment
                )
            writes.append(projected_write)
        projection["writes"] = writes
        projection["atomicity"] = outcome.atomicity.value
    elif type(outcome) is StandaloneEventContradicted:
        projection["contradiction"] = {
            "kind": outcome.contradiction.kind.value,
            "expected": outcome.contradiction.expected,
            "observed": outcome.contradiction.observed,
        }
    else:
        projection["reason"] = outcome.reason.value
    return projection


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineChronologicalResealWriterSubject:
    declared_producer_population_root: str

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        _require_root(self.declared_producer_population_root)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineEnrichmentWriterSubject:
    """Exact event and creator subjects for a non-standalone enrichment."""

    temporal_event_producer: TemporalEventVersionProducer
    creator_producer_root: str

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        if type(self.temporal_event_producer) is not TemporalEventVersionProducer:
            raise TypeError(
                "temporal_event_producer must be an exact "
                "TemporalEventVersionProducer"
            )
        _require_root(self.creator_producer_root)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOriginInstallationTransformation:
    writer_subject: StandaloneEventWriterSubject
    preimage: StandaloneEventTimelineSnapshot
    address: LegalAddress
    successor_output_occurrence_id: str
    successor_version_commitment: str
    successor_version: ProvisionVersion

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _version_root: Callable[[ProvisionVersion], str] = _provision_version_root,
    ) -> None:
        if type(self.writer_subject) not in {
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventSelectedOperationWriterSubject,
        }:
            raise TypeError("writer_subject must be a standalone-event subject")
        if type(self.preimage) is not StandaloneEventTimelineSnapshot:
            raise TypeError("preimage must be an exact timeline snapshot")
        if type(self.address) is not LegalAddress:
            raise TypeError("address must be an exact LegalAddress")
        if self.preimage.address != self.address:
            raise ValueError("origin transformation preimage address must match")
        _require_root(self.successor_output_occurrence_id)
        _require_root(self.successor_version_commitment)
        if self.successor_version_commitment != _version_root(self.successor_version):
            raise ValueError("origin transformation successor commitment is stale")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineSuccessorReplacementTransformation:
    writer_subject: StandaloneEventWriterSubject
    address: LegalAddress
    predecessor_output_occurrence_id: str
    predecessor_version_commitment: str
    predecessor_version: ProvisionVersion
    successor_output_occurrence_id: str
    successor_version_commitment: str
    successor_version: ProvisionVersion

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _version_root: Callable[[ProvisionVersion], str] = _provision_version_root,
    ) -> None:
        if type(self.writer_subject) not in {
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventSelectedOperationWriterSubject,
        }:
            raise TypeError("writer_subject must be a standalone-event subject")
        if type(self.address) is not LegalAddress:
            raise TypeError("address must be an exact LegalAddress")
        for value in (
            self.predecessor_output_occurrence_id,
            self.predecessor_version_commitment,
            self.successor_output_occurrence_id,
            self.successor_version_commitment,
        ):
            _require_root(value)
        if self.predecessor_version_commitment != _version_root(
            self.predecessor_version
        ):
            raise ValueError("replacement predecessor commitment is stale")
        if self.successor_version_commitment != _version_root(self.successor_version):
            raise ValueError("replacement successor commitment is stale")
        if self.predecessor_version_commitment == self.successor_version_commitment:
            raise ValueError("replacement transformation must change the version")
        if self.predecessor_output_occurrence_id == self.successor_output_occurrence_id:
            raise ValueError("replacement must create a distinct successor output ID")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineSuccessorEnrichmentTransformation:
    """A successor whose permitted drift is an exact enrichment field set."""

    writer_subject: StandaloneEventWriterSubject | TimelineEnrichmentWriterSubject
    address: LegalAddress
    creator_producer_root: str
    predecessor_output_occurrence_id: str
    predecessor_version_commitment: str
    predecessor_version: ProvisionVersion
    successor_output_occurrence_id: str
    successor_version_commitment: str
    successor_version: ProvisionVersion
    changed_fields: tuple[str, ...]

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _version_root: Callable[[ProvisionVersion], str] = _provision_version_root,
        _derive_changed_fields: Callable[
            [ProvisionVersion, ProvisionVersion], tuple[str, ...]
        ] = _enrichment_changed_fields,
    ) -> None:
        if type(self.writer_subject) not in {
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventSelectedOperationWriterSubject,
            TimelineEnrichmentWriterSubject,
        }:
            raise TypeError("writer_subject must be a closed enrichment subject")
        if type(self.address) is not LegalAddress:
            raise TypeError("address must be an exact LegalAddress")
        for value in (
            self.creator_producer_root,
            self.predecessor_output_occurrence_id,
            self.predecessor_version_commitment,
            self.successor_output_occurrence_id,
            self.successor_version_commitment,
        ):
            _require_root(value)
        if type(self.writer_subject) is TimelineEnrichmentWriterSubject and (
            self.writer_subject.creator_producer_root
            != self.creator_producer_root
        ):
            raise ValueError(
                "enrichment writer subject does not match the creator producer"
            )
        if self.predecessor_version_commitment != _version_root(
            self.predecessor_version
        ):
            raise ValueError("enrichment predecessor commitment is stale")
        if self.successor_version_commitment != _version_root(self.successor_version):
            raise ValueError("enrichment successor commitment is stale")
        if self.predecessor_version_commitment == self.successor_version_commitment:
            raise ValueError("enrichment transformation must change the version")
        if self.predecessor_output_occurrence_id == self.successor_output_occurrence_id:
            raise ValueError("enrichment must create a distinct successor output ID")
        if type(self.changed_fields) is not tuple:
            raise TypeError("changed_fields must be an exact tuple")
        expected_changed_fields = _derive_changed_fields(
            self.predecessor_version,
            self.successor_version,
        )
        if self.changed_fields != expected_changed_fields:
            raise ValueError(
                "changed_fields must equal the exact enrichment projection drift"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineChronologicalResealingTransformation:
    writer_subject: TimelineChronologicalResealWriterSubject
    address: LegalAddress
    before_output_occurrence_ids: tuple[str, ...]
    before_version_commitments: tuple[str, ...]
    after_output_occurrence_ids: tuple[str, ...]
    after_version_commitments: tuple[str, ...]

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        if type(self.writer_subject) is not TimelineChronologicalResealWriterSubject:
            raise TypeError("writer_subject must be a chronological reseal subject")
        if type(self.address) is not LegalAddress:
            raise TypeError("address must be an exact LegalAddress")
        rows = (
            self.before_output_occurrence_ids,
            self.before_version_commitments,
            self.after_output_occurrence_ids,
            self.after_version_commitments,
        )
        if any(type(row) is not tuple for row in rows):
            raise TypeError("resealing commitments must be exact tuples")
        if len({len(row) for row in rows}) != 1:
            raise ValueError("resealing commitment tuples must align")
        for row in rows:
            for value in row:
                _require_root(value)
        if set(self.before_output_occurrence_ids) != set(
            self.after_output_occurrence_ids
        ):
            raise ValueError("resealing must conserve output occurrence IDs")
        if set(
            zip(
                self.before_output_occurrence_ids,
                self.before_version_commitments,
                strict=True,
            )
        ) != set(
            zip(
                self.after_output_occurrence_ids,
                self.after_version_commitments,
                strict=True,
            )
        ):
            raise ValueError("resealing must conserve output/value commitments")
        if self.before_output_occurrence_ids == self.after_output_occurrence_ids:
            raise ValueError("resealing transformation must change coordinate order")


type TimelineVersionTransformation = (
    TimelineOriginInstallationTransformation
    | TimelineSuccessorReplacementTransformation
    | TimelineSuccessorEnrichmentTransformation
    | TimelineChronologicalResealingTransformation
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineMapCoordinateReceipt:
    address: LegalAddress
    output_occurrence_id: str
    version_commitment: str
    before_coordinate: int | None
    after_coordinate: int | None

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        if type(self.address) is not LegalAddress:
            raise TypeError("address must be an exact LegalAddress")
        _require_root(self.output_occurrence_id)
        _require_root(self.version_commitment)
        for name, value in (
            ("before_coordinate", self.before_coordinate),
            ("after_coordinate", self.after_coordinate),
        ):
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError(f"{name} must be a non-negative exact int or None")
        if self.before_coordinate is None and self.after_coordinate is None:
            raise ValueError("a coordinate receipt must name a before or after position")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineTransformationWriterReceipt:
    transformation: TimelineVersionTransformation
    coordinate_receipts: tuple[TimelineMapCoordinateReceipt, ...]

    def __post_init__(self) -> None:
        if type(self.transformation) not in {
            TimelineOriginInstallationTransformation,
            TimelineSuccessorReplacementTransformation,
            TimelineSuccessorEnrichmentTransformation,
            TimelineChronologicalResealingTransformation,
        }:
            raise TypeError("transformation must be a closed transformation variant")
        if type(self.coordinate_receipts) is not tuple or any(
            type(receipt) is not TimelineMapCoordinateReceipt
            for receipt in self.coordinate_receipts
        ):
            raise TypeError("coordinate_receipts must contain exact receipts")
        if not self.coordinate_receipts:
            raise ValueError("a transformation receipt requires coordinate receipts")
        transformation = self.transformation
        if type(transformation) is TimelineOriginInstallationTransformation:
            if len(self.coordinate_receipts) != 1:
                raise ValueError(
                    "origin installation requires one exact successor coordinate receipt"
                )
            receipt = self.coordinate_receipts[0]
            if (
                receipt.address != transformation.address
                or receipt.output_occurrence_id
                != transformation.successor_output_occurrence_id
                or receipt.version_commitment
                != transformation.successor_version_commitment
                or receipt.before_coordinate is not None
                or receipt.after_coordinate != len(transformation.preimage.outputs)
            ):
                raise ValueError(
                    "origin coordinate receipt must describe the exact successor "
                    "installation"
                )
            return
        if isinstance(
            transformation,
            (
                TimelineSuccessorReplacementTransformation,
                TimelineSuccessorEnrichmentTransformation,
            ),
        ):
            if len(self.coordinate_receipts) != 2:
                raise ValueError(
                    "successor replacement requires predecessor and successor "
                    "coordinate receipts"
                )
            predecessor_receipts = tuple(
                receipt
                for receipt in self.coordinate_receipts
                if receipt.output_occurrence_id
                == transformation.predecessor_output_occurrence_id
            )
            successor_receipts = tuple(
                receipt
                for receipt in self.coordinate_receipts
                if receipt.output_occurrence_id
                == transformation.successor_output_occurrence_id
            )
            if len(predecessor_receipts) != 1 or len(successor_receipts) != 1:
                raise ValueError(
                    "replacement coordinate receipts must name each transformation "
                    "occurrence exactly once"
                )
            predecessor_receipt = predecessor_receipts[0]
            successor_receipt = successor_receipts[0]
            if (
                predecessor_receipt.address != transformation.address
                or predecessor_receipt.version_commitment
                != transformation.predecessor_version_commitment
                or predecessor_receipt.before_coordinate is None
                or predecessor_receipt.after_coordinate is not None
            ):
                raise ValueError(
                    "replacement predecessor receipt must record present before and "
                    "absent after"
                )
            if (
                successor_receipt.address != transformation.address
                or successor_receipt.version_commitment
                != transformation.successor_version_commitment
                or successor_receipt.before_coordinate is not None
                or successor_receipt.after_coordinate is None
            ):
                raise ValueError(
                    "replacement successor receipt must record absent before and "
                    "present after"
                )
            if (
                predecessor_receipt.before_coordinate
                != successor_receipt.after_coordinate
            ):
                raise ValueError(
                    "replacement predecessor and successor coordinates must join"
                )
            return
        if type(transformation) is TimelineChronologicalResealingTransformation:
            expected = tuple(
                sorted(
                    (
                        output_occurrence_id,
                        version_commitment,
                        before_coordinate,
                        transformation.after_output_occurrence_ids.index(
                            output_occurrence_id
                        ),
                    )
                    for before_coordinate, (
                        output_occurrence_id,
                        version_commitment,
                    ) in enumerate(
                        zip(
                            transformation.before_output_occurrence_ids,
                            transformation.before_version_commitments,
                            strict=True,
                        )
                    )
                )
            )
            observed = tuple(
                sorted(
                    (
                        receipt.output_occurrence_id,
                        receipt.version_commitment,
                        receipt.before_coordinate,
                        receipt.after_coordinate,
                    )
                    for receipt in self.coordinate_receipts
                    if receipt.address == transformation.address
                )
            )
            if len(observed) != len(self.coordinate_receipts) or observed != expected:
                raise ValueError(
                    "resealing coordinate receipts must reconcile every conserved "
                    "occurrence"
                )
            return
        raise TypeError("transformation receipt admitted an unsupported variant")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventPlanApplied:
    planning_outcome: StandaloneEventPlanningOutcome
    transformation_receipts: tuple[TimelineTransformationWriterReceipt, ...]

    def __post_init__(self) -> None:
        if type(self.planning_outcome) not in {
            StandaloneEventWriteBatch,
            StandaloneEventNoWrite,
            StandaloneEventWithheld,
            StandaloneEventUnavailable,
            StandaloneEventContradicted,
        }:
            raise TypeError("planning_outcome must be a closed planning outcome")
        if type(self.transformation_receipts) is not tuple or any(
            type(receipt) is not TimelineTransformationWriterReceipt
            for receipt in self.transformation_receipts
        ):
            raise TypeError("transformation_receipts must contain exact receipts")
        expected_count = (
            len(self.planning_outcome.writes)
            if type(self.planning_outcome) is StandaloneEventWriteBatch
            else 0
        )
        if len(self.transformation_receipts) != expected_count:
            raise ValueError("event transformations must account for every plan write")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventPlanPreflightContradiction:
    kind: StandaloneEventPlanPreflightContradictionKind
    expected: str
    observed: str

    def __post_init__(self) -> None:
        if type(self.kind) is not StandaloneEventPlanPreflightContradictionKind:
            raise TypeError("kind must be a preflight contradiction kind")
        if type(self.expected) is not str or type(self.observed) is not str:
            raise TypeError("preflight contradiction values must be exact strings")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventPlanApplicationContradicted:
    planning_outcome: StandaloneEventPlanningOutcome
    contradiction: StandaloneEventPlanPreflightContradiction

    def __post_init__(self) -> None:
        if type(self.planning_outcome) not in {
            StandaloneEventWriteBatch,
            StandaloneEventNoWrite,
            StandaloneEventWithheld,
            StandaloneEventUnavailable,
            StandaloneEventContradicted,
        }:
            raise TypeError("planning_outcome must be a closed planning outcome")
        if type(self.contradiction) is not StandaloneEventPlanPreflightContradiction:
            raise TypeError("contradiction must be an exact preflight contradiction")


type StandaloneEventPlanApplicationOutcome = (
    StandaloneEventPlanApplied | StandaloneEventPlanApplicationContradicted
)


class TimelineOutputRootDomain(StrEnum):
    """Three non-interchangeable timeline-output equality domains."""

    VALUE_MAP = "value_map"
    OCCURRENCE_MAPPING = "occurrence_mapping"
    OUTPUT_ACCOUNT = "output_account"


def _decode_timeline_canonical_preimage(
    preimage: bytes,
    _loads: Callable[[str], JsonValue] = json.loads,
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> JsonValue:
    """Decode one exact internal primitive and require canonical byte form."""

    if type(preimage) is not bytes:
        raise TypeError("timeline canonical primitive must be exact bytes")
    decoded = _loads(preimage.decode("utf-8"))
    if _canonical_bytes(decoded) != preimage:
        raise ValueError("timeline primitive must use canonical JSON bytes")
    return decoded


def _decoded_timeline_root_preimage(
    *,
    preimage: bytes,
    schema: str,
    profile: str,
    _decode: Callable[[bytes], JsonValue] = (
        _decode_timeline_canonical_preimage
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> tuple[dict[str, JsonValue], str]:
    """Decode one detached root preimage once and return it with its root."""

    if type(schema) is not str or type(profile) is not str:
        raise TypeError("timeline root schema and profile must be exact strings")
    decoded = _decode(preimage)
    if type(decoded) is not dict:
        raise TypeError("timeline root preimage must decode to an exact object")
    if "schema" not in decoded or decoded["schema"] != schema:
        raise ValueError("timeline root preimage schema does not match its inventory")
    if "profile" not in decoded or decoded["profile"] != profile:
        raise ValueError("timeline root preimage profile does not match its inventory")
    return decoded, _identity_hash(decoded)


def _timeline_root_from_canonical_preimage(
    *,
    preimage: bytes,
    schema: str,
    profile: str,
    _decoded_root: Callable[..., tuple[dict[str, JsonValue], str]] = (
        _decoded_timeline_root_preimage
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    """Hash one detached root preimage after exact domain validation."""

    _decoded, root = _decoded_root(
        preimage=preimage,
        schema=schema,
        profile=profile,
        _identity_hash=_identity_hash,
    )
    return root


def _timeline_value_map_root(
    preimage: bytes,
    _resolve_root: Callable[..., str] = _timeline_root_from_canonical_preimage,
    _schema: str = TIMELINE_VALUE_MAP_ROOT_SCHEMA,
    _profile: str = TIMELINE_VALUE_MAP_ROOT_PROFILE,
) -> str:
    """Recompute the serving value-map equality root."""

    return _resolve_root(
        preimage=preimage,
        schema=_schema,
        profile=_profile,
    )


def _timeline_occurrence_mapping_root(
    preimage: bytes,
    _resolve_root: Callable[..., str] = _timeline_root_from_canonical_preimage,
    _schema: str = TIMELINE_OCCURRENCE_MAPPING_ROOT_SCHEMA,
    _profile: str = TIMELINE_OCCURRENCE_MAPPING_ROOT_PROFILE,
) -> str:
    """Recompute the final-coordinate occurrence equality root."""

    return _resolve_root(
        preimage=preimage,
        schema=_schema,
        profile=_profile,
    )


def _timeline_output_account_root(
    preimage: bytes,
    _resolve_root: Callable[..., str] = _timeline_root_from_canonical_preimage,
    _schema: str = TIMELINE_OUTPUT_ACCOUNT_ROOT_SCHEMA,
    _profile: str = TIMELINE_OUTPUT_ACCOUNT_ROOT_PROFILE,
) -> str:
    """Recompute the complete output-account equality root."""

    return _resolve_root(
        preimage=preimage,
        schema=_schema,
        profile=_profile,
    )


def _timeline_output_account_zero_only_history_root(
    preimage: bytes,
    _resolve_root: Callable[..., str] = _timeline_root_from_canonical_preimage,
    _schema: str = TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_SCHEMA,
    _profile: str = TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_PROFILE,
) -> str:
    """Recompute the additive checked-history, zero-only account root."""

    return _resolve_root(
        preimage=preimage,
        schema=_schema,
        profile=_profile,
    )


def _timeline_output_account_composition_root(
    preimage: bytes,
    _resolve_root: Callable[..., str] = _timeline_root_from_canonical_preimage,
    _schema: str = TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA,
    _profile: str = TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE,
) -> str:
    """Recompute the checked-history composition output-account root."""

    return _resolve_root(
        preimage=preimage,
        schema=_schema,
        profile=_profile,
    )


def _timeline_output_account_single_wave_composition_root(
    preimage: bytes,
    _resolve_root: Callable[..., str] = _timeline_root_from_canonical_preimage,
    _schema: str = TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA,
    _profile: str = TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE,
) -> str:
    """Recompute the singleton checked-history composition account root."""

    return _resolve_root(
        preimage=preimage,
        schema=_schema,
        profile=_profile,
    )


def _timeline_output_account_ordinary_history_composition_root(
    preimage: bytes,
    _resolve_root: Callable[..., str] = _timeline_root_from_canonical_preimage,
    _schema: str = TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_SCHEMA,
    _profile: str = TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_PROFILE,
) -> str:
    """Recompute the multi-source ordinary-history composition account root."""

    return _resolve_root(preimage=preimage, schema=_schema, profile=_profile)


def _timeline_output_account_zero_wave_influence_composition_root(
    preimage: bytes,
    _resolve_root: Callable[..., str] = _timeline_root_from_canonical_preimage,
    _schema: str = TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA,
    _profile: str = TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE,
) -> str:
    """Recompute the zero-wave influence composition account root."""

    return _resolve_root(
        preimage=preimage,
        schema=_schema,
        profile=_profile,
    )


def _timeline_output_account_zero_wave_influence_population_root(
    preimage: bytes,
    _resolve_root: Callable[..., str] = _timeline_root_from_canonical_preimage,
    _schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_POPULATION_ROOT_SCHEMA
    ),
    _profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_POPULATION_ROOT_PROFILE
    ),
) -> str:
    """Recompute the plural zero-wave retained-influence composition root."""

    return _resolve_root(
        preimage=preimage,
        schema=_schema,
        profile=_profile,
    )


def _timeline_output_account_single_wave_sibling_source_negative_root(
    preimage: bytes,
    _resolve_root: Callable[..., str] = _timeline_root_from_canonical_preimage,
    _schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_ROOT_SCHEMA
    ),
    _profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_ROOT_PROFILE
    ),
) -> str:
    """Recompute the one-wave sibling source-negative composition account root."""

    return _resolve_root(
        preimage=preimage,
        schema=_schema,
        profile=_profile,
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOutputRootInventoryEntry:
    """One internal root schema/profile, detached preimage, and baseline root."""

    domain: TimelineOutputRootDomain
    schema: str
    profile: str
    canonical_preimage: bytes
    baseline_root: str

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        if type(self.domain) is not TimelineOutputRootDomain:
            raise TypeError("root inventory domain must be exact")
        if type(self.schema) is not str or type(self.profile) is not str:
            raise TypeError("root inventory schema and profile must be exact strings")
        if type(self.canonical_preimage) is not bytes:
            raise TypeError("root inventory preimage must be exact bytes")
        _require_root(self.baseline_root)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _DecodedTimelineOutputRootInventory:
    """The three root preimages of one checked inventory, each decoded once."""

    value_map: Mapping[str, JsonValue]
    occurrence_mapping: Mapping[str, JsonValue]
    output_account: Mapping[str, JsonValue]


def _decoded_timeline_output_root_inventory(
    inventory: TimelineOutputRootInventory,
    _entry_type: type[TimelineOutputRootInventoryEntry] = (
        TimelineOutputRootInventoryEntry
    ),
    _decoded_root: Callable[..., tuple[dict[str, JsonValue], str]] = (
        _decoded_timeline_root_preimage
    ),
    _value_domain: TimelineOutputRootDomain = TimelineOutputRootDomain.VALUE_MAP,
    _occurrence_domain: TimelineOutputRootDomain = (
        TimelineOutputRootDomain.OCCURRENCE_MAPPING
    ),
    _account_domain: TimelineOutputRootDomain = (
        TimelineOutputRootDomain.OUTPUT_ACCOUNT
    ),
    _value_schema: str = TIMELINE_VALUE_MAP_ROOT_SCHEMA,
    _value_profile: str = TIMELINE_VALUE_MAP_ROOT_PROFILE,
    _occurrence_schema: str = TIMELINE_OCCURRENCE_MAPPING_ROOT_SCHEMA,
    _occurrence_profile: str = TIMELINE_OCCURRENCE_MAPPING_ROOT_PROFILE,
    _account_schema: str = TIMELINE_OUTPUT_ACCOUNT_ROOT_SCHEMA,
    _account_profile: str = TIMELINE_OUTPUT_ACCOUNT_ROOT_PROFILE,
    _zero_only_history_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_SCHEMA
    ),
    _zero_only_history_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_PROFILE
    ),
    _composition_history_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA
    ),
    _composition_history_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE
    ),
    _single_wave_composition_history_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA
    ),
    _single_wave_composition_history_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE
    ),
    _zero_wave_influence_composition_history_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA
    ),
    _zero_wave_influence_composition_history_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE
    ),
    _zero_wave_influence_population_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_POPULATION_ROOT_SCHEMA
    ),
    _zero_wave_influence_population_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_POPULATION_ROOT_PROFILE
    ),
    _ordinary_history_composition_history_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_SCHEMA
    ),
    _ordinary_history_composition_history_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_PROFILE
    ),
    _single_wave_sibling_source_negative_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_ROOT_SCHEMA
    ),
    _single_wave_sibling_source_negative_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_ROOT_PROFILE
    ),
) -> _DecodedTimelineOutputRootInventory:
    """Require exact domains and roots; return each preimage decoded once."""

    if type(inventory) is not TimelineOutputRootInventory:
        raise TypeError("root inventory must be TimelineOutputRootInventory")
    entries = (
        (
            inventory.value_map,
            _value_domain,
            _value_schema,
            _value_profile,
        ),
        (
            inventory.occurrence_mapping,
            _occurrence_domain,
            _occurrence_schema,
            _occurrence_profile,
        ),
    )
    decoded_preimages: list[dict[str, JsonValue]] = []
    for entry, domain, schema, profile in entries:
        if type(entry) is not _entry_type:
            raise TypeError("root inventory entries must use the exact entry type")
        if (
            entry.domain is not domain
            or entry.schema != schema
            or entry.profile != profile
        ):
            raise ValueError("root inventory schema/profile identity is incorrect")
        decoded, root = _decoded_root(
            preimage=entry.canonical_preimage,
            schema=schema,
            profile=profile,
        )
        if root != entry.baseline_root:
            raise ValueError("root inventory baseline does not recompute")
        decoded_preimages.append(decoded)
    value_preimage, occurrence_preimage = decoded_preimages
    account_entry = inventory.output_account
    if type(account_entry) is not _entry_type:
        raise TypeError("root inventory entries must use the exact entry type")
    if (
        account_entry.domain is not _account_domain
        or account_entry.schema not in {
            _account_schema,
            _zero_only_history_account_schema,
            _composition_history_account_schema,
            _single_wave_composition_history_account_schema,
            _zero_wave_influence_composition_history_account_schema,
            _zero_wave_influence_population_account_schema,
            TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_SCHEMA,
            _single_wave_sibling_source_negative_account_schema,
        }
    ):
        raise ValueError("root inventory schema/profile identity is incorrect")
    if account_entry.schema == _account_schema:
        if account_entry.profile != _account_profile:
            raise ValueError("root inventory schema/profile identity is incorrect")
    elif account_entry.schema == _zero_only_history_account_schema:
        if account_entry.profile != _zero_only_history_account_profile:
            raise ValueError("root inventory schema/profile identity is incorrect")
    elif account_entry.schema == _composition_history_account_schema:
        if account_entry.profile != _composition_history_account_profile:
            raise ValueError("root inventory schema/profile identity is incorrect")
    elif account_entry.schema == _single_wave_composition_history_account_schema:
        if account_entry.profile != _single_wave_composition_history_account_profile:
            raise ValueError("root inventory schema/profile identity is incorrect")
    elif account_entry.schema == _zero_wave_influence_composition_history_account_schema:
        if account_entry.profile != (
            _zero_wave_influence_composition_history_account_profile
        ):
            raise ValueError("root inventory schema/profile identity is incorrect")
    elif account_entry.schema == _zero_wave_influence_population_account_schema:
        if account_entry.profile != _zero_wave_influence_population_account_profile:
            raise ValueError("root inventory schema/profile identity is incorrect")
    elif account_entry.schema == _ordinary_history_composition_history_account_schema:
        if account_entry.profile != _ordinary_history_composition_history_account_profile:
            raise ValueError("root inventory schema/profile identity is incorrect")
    elif account_entry.schema == _single_wave_sibling_source_negative_account_schema:
        if account_entry.profile != _single_wave_sibling_source_negative_account_profile:
            raise ValueError("root inventory schema/profile identity is incorrect")
    else:
        raise ValueError("root inventory schema/profile identity is incorrect")
    account_preimage, account_root = _decoded_root(
        preimage=account_entry.canonical_preimage,
        schema=account_entry.schema,
        profile=account_entry.profile,
    )
    if account_root != account_entry.baseline_root:
        raise ValueError("root inventory baseline does not recompute")
    for name, expected in (
        ("value_map_root", inventory.value_map.baseline_root),
        (
            "occurrence_mapping_root",
            inventory.occurrence_mapping.baseline_root,
        ),
    ):
        if name not in account_preimage or account_preimage[name] != expected:
            raise ValueError("output account must commit both preceding roots")
    return _DecodedTimelineOutputRootInventory(
        value_map=value_preimage,
        occurrence_mapping=occurrence_preimage,
        output_account=account_preimage,
    )


def _require_timeline_output_root_inventory(
    inventory: TimelineOutputRootInventory,
    _decoded_inventory: Callable[..., _DecodedTimelineOutputRootInventory] = (
        _decoded_timeline_output_root_inventory
    ),
) -> None:
    """Require exact domains and roots for a three-entry internal inventory."""

    _decoded_inventory(inventory)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOutputRootInventory:
    """Complete internal inventory for the three separate output roots."""

    value_map: TimelineOutputRootInventoryEntry
    occurrence_mapping: TimelineOutputRootInventoryEntry
    output_account: TimelineOutputRootInventoryEntry

    def __post_init__(
        self,
        _require_inventory: Callable[[TimelineOutputRootInventory], None] = (
            _require_timeline_output_root_inventory
        ),
    ) -> None:
        _require_inventory(self)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineFrozenOutputAccount:
    """Detached canonical sections of the complete produced-output account."""

    declared_population: bytes
    production_joins: bytes
    produced_outputs: bytes
    transformations: bytes
    writer_coordinate_receipts: bytes
    reconciliation_receipts: bytes
    standalone_planning_inputs: bytes
    standalone_event_terminals: bytes
    residual_commitments: bytes
    coverage: bytes
    canonical_preimage: bytes
    checked_history_input_expectation: bytes | None = None
    checked_history_composition_expectation: bytes | None = None
    ordinary_history_composition_expectation: bytes | None = None

    def __post_init__(
        self,
        _decode: Callable[[bytes], JsonValue] = (
            _decode_timeline_canonical_preimage
        ),
    ) -> None:
        for name, value in (
            ("declared_population", self.declared_population),
            ("production_joins", self.production_joins),
            ("produced_outputs", self.produced_outputs),
            ("transformations", self.transformations),
            ("writer_coordinate_receipts", self.writer_coordinate_receipts),
            ("reconciliation_receipts", self.reconciliation_receipts),
            ("standalone_planning_inputs", self.standalone_planning_inputs),
            ("standalone_event_terminals", self.standalone_event_terminals),
            ("residual_commitments", self.residual_commitments),
            ("coverage", self.coverage),
            ("canonical_preimage", self.canonical_preimage),
        ):
            if type(value) is not bytes:
                raise TypeError(f"TimelineFrozenOutputAccount.{name} must be bytes")
            _decode(value)
        expectation = self.checked_history_input_expectation
        if expectation is not None:
            if type(expectation) is not bytes:
                raise TypeError(
                    "TimelineFrozenOutputAccount.checked_history_input_expectation "
                    "must be exact bytes or None"
                )
            _decode(expectation)
        composition_expectation = self.checked_history_composition_expectation
        if composition_expectation is not None:
            if type(composition_expectation) is not bytes:
                raise TypeError(
                    "TimelineFrozenOutputAccount.checked_history_composition_expectation "
                    "must be exact bytes or None"
                )
            _decode(composition_expectation)
        ordinary_expectation = self.ordinary_history_composition_expectation
        if ordinary_expectation is not None:
            if type(ordinary_expectation) is not bytes:
                raise TypeError(
                    "TimelineFrozenOutputAccount.ordinary_history_composition_expectation "
                    "must be exact bytes or None"
                )
            _decode(ordinary_expectation)
        if composition_expectation is not None and ordinary_expectation is not None:
            raise ValueError(
                'output account cannot retain both checked and ordinary composition expectations'
            )


def _require_timeline_frozen_output_product(
    product: TimelineFrozenOutputProduct,
    _decoded_inventory: Callable[..., _DecodedTimelineOutputRootInventory] = (
        _decoded_timeline_output_root_inventory
    ),
    _decode: Callable[[bytes], JsonValue] = (
        _decode_timeline_canonical_preimage
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _require_root: Callable[[JsonValue], str] = _require_account_root,
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
    _serving_schema: str = _TIMELINE_FROZEN_SERVING_VALUE_MAP_SCHEMA,
    _intrinsic_version_schema: str = _INTRINSIC_FINAL_VERSION_SCHEMA,
    _zero_only_history_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_SCHEMA
    ),
    _zero_only_history_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_PROFILE
    ),
) -> None:
    """Validate one detached product and join serving values to both roots."""

    if type(product) is not TimelineFrozenOutputProduct:
        raise TypeError("frozen output product must use the exact carrier")
    if type(product.serving_value_map_projection) is not bytes:
        raise TypeError("serving value-map projection must be exact bytes")
    if type(product.placement_relation_projection) is not bytes:
        raise TypeError("placement relation projection must be exact bytes")
    if type(product.output_account) is not TimelineFrozenOutputAccount:
        raise TypeError("output_account must be TimelineFrozenOutputAccount")
    if type(product.root_inventory) is not TimelineOutputRootInventory:
        raise TypeError("root_inventory must be TimelineOutputRootInventory")
    decoded_inventory = _decoded_inventory(product.root_inventory)

    serving_projection = _decode(product.serving_value_map_projection)
    value_preimage = decoded_inventory.value_map
    occurrence_preimage = decoded_inventory.occurrence_mapping
    if (
        type(serving_projection) is not dict
        or set(serving_projection) != {"schema", "timelines"}
        or serving_projection["schema"] != _serving_schema
    ):
        raise ValueError("serving projection schema or fields are incorrect")
    if (
        type(value_preimage) is not dict
        or set(value_preimage) != {"schema", "profile", "timelines"}
    ):
        raise ValueError("value-map preimage fields are incorrect")
    if (
        type(occurrence_preimage) is not dict
        or set(occurrence_preimage) != {"schema", "profile", "placements"}
    ):
        raise ValueError("occurrence-mapping preimage fields are incorrect")
    serving_timelines = serving_projection["timelines"]
    value_timelines = value_preimage["timelines"]
    placements = occurrence_preimage["placements"]
    if type(serving_timelines) is not list:
        raise TypeError("serving timelines must be an exact list")
    if type(value_timelines) is not list:
        raise TypeError("value-map timelines must be an exact list")
    if type(placements) is not list:
        raise TypeError("occurrence placements must be an exact list")

    address_keys: list[bytes] = []
    address_key_population: set[bytes] = set()
    expected_value_timelines: list[JsonValue] = []
    expected_placement_join: list[JsonValue] = []
    for serving_row in serving_timelines:
        if type(serving_row) is not dict or set(serving_row) != {
            "address",
            "versions",
        }:
            raise ValueError("serving timeline row fields are incorrect")
        address = serving_row["address"]
        versions = serving_row["versions"]
        if type(address) is not dict:
            raise TypeError("serving timeline address must be an exact object")
        if type(versions) is not list:
            raise TypeError("serving timeline versions must be an exact list")
        address_key = _canonical_bytes(address)
        if address_key in address_key_population:
            raise ValueError("serving timeline addresses must be unique")
        address_keys.append(address_key)
        address_key_population.add(address_key)
        commitments: list[str] = []
        for coordinate, version_item in enumerate(versions):
            version: JsonValue = version_item
            if type(version) is not dict:
                raise ValueError(
                    "serving versions must use the intrinsic final-version schema"
                )
            if (
                "schema" not in version
                or version["schema"] != _intrinsic_version_schema
            ):
                raise ValueError(
                    "serving versions must use the intrinsic final-version schema"
                )
            commitment = _identity_hash(version)
            commitments.append(commitment)
            expected_placement_join.append(
                {
                    "address": address,
                    "coordinate": coordinate,
                    "final_version_commitment": commitment,
                }
            )
        expected_value_timelines.append(
            {
                "address": address,
                "final_version_commitments": commitments,
            }
        )
    if address_keys != sorted(address_keys):
        raise ValueError("serving timelines must use canonical address order")
    # Canonical bytes keep scalar species that Python ``!=`` merges (True == 1).
    if _canonical_bytes(value_timelines) != _canonical_bytes(expected_value_timelines):
        raise ValueError(
            "serving values do not join the value-map commitment preimage"
        )

    observed_placement_join: list[JsonValue] = []
    output_occurrence_ids: set[str] = set()
    for placement in placements:
        if type(placement) is not dict or set(placement) != {
            "address",
            "coordinate",
            "output_occurrence_id",
            "final_version_commitment",
        }:
            raise ValueError("occurrence placement row fields are incorrect")
        coordinate = placement["coordinate"]
        if type(coordinate) is not int or coordinate < 0:
            raise ValueError(
                "occurrence placement coordinate must be a non-negative exact int"
            )
        output_occurrence_id = _require_root(
            placement["output_occurrence_id"]
        )
        _require_root(placement["final_version_commitment"])
        if output_occurrence_id in output_occurrence_ids:
            raise ValueError(
                "occurrence placement output IDs must be unique"
            )
        output_occurrence_ids.add(output_occurrence_id)
        observed_placement_join.append(
            {
                "address": placement["address"],
                "coordinate": coordinate,
                "final_version_commitment": placement[
                    "final_version_commitment"
                ],
            }
        )
    if _canonical_bytes(observed_placement_join) != _canonical_bytes(
        expected_placement_join
    ):
        raise ValueError(
            "serving values do not join the occurrence-mapping address/coordinate preimage"
        )

    if (
        product.placement_relation_projection
        != product.root_inventory.occurrence_mapping.canonical_preimage
    ):
        raise ValueError(
            "placement projection must be the occurrence root preimage"
        )
    if (
        product.output_account.canonical_preimage
        != product.root_inventory.output_account.canonical_preimage
    ):
        raise ValueError("output account must retain its exact root preimage")
    account_preimage = decoded_inventory.output_account
    history_expectation = product.output_account.checked_history_input_expectation
    zero_only_history_profile = (
        product.root_inventory.output_account.schema
        == _zero_only_history_account_schema
        and product.root_inventory.output_account.profile
        == _zero_only_history_account_profile
    )
    if zero_only_history_profile:
        if type(history_expectation) is not bytes:
            raise ValueError(
                "zero-only checked-history output requires its product-carried history projection"
            )
        if "checked_history_input_expectation_root" not in account_preimage:
            raise ValueError(
                "zero-only checked-history output is missing its expected-input root"
            )
        expected_projection = _decode(history_expectation)
        if account_preimage["checked_history_input_expectation_root"] != _identity_hash(
            expected_projection
        ):
            raise ValueError(
                "zero-only checked-history projection root does not reconstruct"
            )
    elif history_expectation is not None or "checked_history_input_expectation_root" in account_preimage:
        raise ValueError(
            "product-carried zero-only history projection requires its additive profile"
        )
    account_sections = (
        ("declared_population", product.output_account.declared_population),
        ("production_joins", product.output_account.production_joins),
        ("produced_outputs", product.output_account.produced_outputs),
        ("transformations", product.output_account.transformations),
        (
            "writer_coordinate_receipts",
            product.output_account.writer_coordinate_receipts,
        ),
        (
            "reconciliation_receipts",
            product.output_account.reconciliation_receipts,
        ),
        (
            "standalone_planning_inputs",
            product.output_account.standalone_planning_inputs,
        ),
        (
            "standalone_event_terminals",
            product.output_account.standalone_event_terminals,
        ),
        (
            "residual_commitments",
            product.output_account.residual_commitments,
        ),
        ("coverage", product.output_account.coverage),
    )
    for section_name, section_bytes in account_sections:
        if section_name not in account_preimage:
            raise ValueError(
                "output account preimage is missing a frozen account section"
            )
        if type(section_bytes) is not bytes or section_bytes != _canonical_bytes(
            account_preimage[section_name]
        ):
            raise ValueError(
                "frozen account section does not match its root preimage"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineFrozenOutputProduct:
    """Detached immutable projections and three-domain root inventory."""

    serving_value_map_projection: bytes
    placement_relation_projection: bytes
    output_account: TimelineFrozenOutputAccount
    root_inventory: TimelineOutputRootInventory

    def __post_init__(
        self,
        _require_product: Callable[[TimelineFrozenOutputProduct], None] = (
            _require_timeline_frozen_output_product
        ),
    ) -> None:
        _require_product(self)


def _timeline_serving_value_map_primitive(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    _validate_map: Callable[
        [Mapping[LegalAddress, ProvisionTimeline]], None
    ] = _require_timeline_map_key_address_join,
    _address_key: Callable[[LegalAddress], bytes] = (
        _canonical_address_projection_key
    ),
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
    _project_version: Callable[[ProvisionVersion], JsonValue] = (
        _recorded_intrinsic_final_version_projection
    ),
    _schema: str = _TIMELINE_FROZEN_SERVING_VALUE_MAP_SCHEMA,
) -> JsonValue:
    """Project the sole serving-value primitive paired with output roots."""

    _validate_map(timelines)
    return {
        "schema": _schema,
        "timelines": [
            {
                "address": _project_address(address),
                "versions": [
                    _project_version(version)
                    for version in timelines[address].versions
                ],
            }
            for address in sorted(timelines, key=_address_key)
        ],
    }


def _require_constructed_frozen_output_product(
    product: TimelineFrozenOutputProduct,
) -> None:
    """Accept an exact product, which its own constructor fully validated."""

    if type(product) is not TimelineFrozenOutputProduct:
        raise TypeError("frozen_product must be TimelineFrozenOutputProduct")


def _require_timeline_finish_bundle_frozen_consistency(
    bundle: TimelineMapWorkspaceFinishBundle,
    _validate_timeline_map: Callable[
        [Mapping[LegalAddress, ProvisionTimeline]], None
    ] = _require_timeline_map_key_address_join,
    _project_serving: Callable[
        [Mapping[LegalAddress, ProvisionTimeline]], JsonValue
    ] = _timeline_serving_value_map_primitive,
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
    _require_product: Callable[[TimelineFrozenOutputProduct], None] = (
        _require_timeline_frozen_output_product
    ),
) -> None:
    """Re-run one finish bundle's serving/frozen equality."""

    _validate_timeline_map(bundle.timelines)
    if type(bundle.frozen_product) is not TimelineFrozenOutputProduct:
        raise TypeError("frozen_product must be TimelineFrozenOutputProduct")
    _require_product(bundle.frozen_product)
    if _canonical_bytes(_project_serving(bundle.timelines)) != (
        bundle.frozen_product.serving_value_map_projection
    ):
        raise ValueError(
            "finish-bundle serving map must equal the frozen serving primitive"
        )


# This module is definition-complete for every symbol imported by
# timeline_results at this point.  The staged module-level import lets both
# modules capture the exact complete-history carrier without a per-call import.
from lawvm.core.timeline_results import (  # noqa: E402
    TimelineCompilationInputAccount,
    TimelineCompleteHistoryInputAccount,
    TIMELINE_CHECKED_HISTORY_ZERO_OUTPUT_RECEIPTS_SCHEMA,
    TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ZERO_ONLY_FROZEN_SCHEMA,
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventAuthoritySelection:
    """Serving-selected authority source and operation coordinate for one event."""

    event_occurrence_coordinate: int
    authority_source: OperationSource | None
    selected_operation_occurrence_coordinate: int | None

    def __post_init__(self) -> None:
        if (
            type(self.event_occurrence_coordinate) is not int
            or self.event_occurrence_coordinate < 0
        ):
            raise ValueError(
                "event_occurrence_coordinate must be a non-negative exact int"
            )
        if self.authority_source is not None and type(
            self.authority_source
        ) is not OperationSource:
            raise TypeError("authority_source must be OperationSource or None")
        operation_coordinate = self.selected_operation_occurrence_coordinate
        if operation_coordinate is not None and (
            type(operation_coordinate) is not int or operation_coordinate < 0
        ):
            raise ValueError(
                "selected_operation_occurrence_coordinate must be a "
                "non-negative exact int or None"
            )
        if operation_coordinate is not None and self.authority_source is None:
            raise ValueError(
                "a selected operation occurrence requires an authority source"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class StandaloneEventAuthoritySelectionPopulation:
    """Exact per-event serving authority joined to the complete input account."""

    selections: tuple[StandaloneEventAuthoritySelection, ...]
    temporal_event_population: TimelineHistoryEventOccurrencePopulation
    complete_history_input_account: TimelineCompleteHistoryInputAccount

    def __post_init__(
        self,
        _complete_history_type: type[TimelineCompleteHistoryInputAccount] = (
            TimelineCompleteHistoryInputAccount
        ),
        _complete_account_root: Callable[
            [TimelineCompleteHistoryInputAccount], str
        ] = TimelineCompleteHistoryInputAccount.account_root.fget,
        _legacy_account_root: Callable[
            [TimelineCompilationInputAccount], str
        ] = TimelineCompilationInputAccount.account_root.fget,
    ) -> None:
        if type(self.selections) is not tuple or any(
            type(selection) is not StandaloneEventAuthoritySelection
            for selection in self.selections
        ):
            raise TypeError(
                "selections must contain exact StandaloneEventAuthoritySelection "
                "values"
            )
        if (
            type(self.temporal_event_population)
            is not TimelineHistoryEventOccurrencePopulation
        ):
            raise TypeError(
                "temporal_event_population must be an exact "
                "TimelineHistoryEventOccurrencePopulation"
            )
        if type(self.complete_history_input_account) is not _complete_history_type:
            raise TypeError(
                "complete_history_input_account must be an exact "
                "TimelineCompleteHistoryInputAccount"
            )
        event_population = self.temporal_event_population
        complete_account = self.complete_history_input_account
        legacy_account = complete_account.legacy_input_account
        if len(self.selections) != event_population.row_count:
            raise ValueError(
                "authority selections must account for every ordered event row"
            )
        for expected_coordinate, selection in enumerate(self.selections):
            if selection.event_occurrence_coordinate != expected_coordinate:
                raise ValueError(
                    "authority selections must retain exact ordered event "
                    "coordinates"
                )
            operation_coordinate = (
                selection.selected_operation_occurrence_coordinate
            )
            if (
                operation_coordinate is not None
                and operation_coordinate >= legacy_account.operation_count
            ):
                raise ValueError(
                    "authority selection operation coordinate is outside the "
                    "complete input account"
                )
        if legacy_account.temporal_event_count != event_population.row_count:
            raise ValueError(
                "complete input account temporal-event count does not join the "
                "ordered event population"
            )
        if (
            legacy_account.temporal_event_root
            != event_population.legacy_population_root
        ):
            raise ValueError(
                "complete input account temporal-event root does not join the "
                "ordered event population"
            )
        if (
            complete_account.ordered_temporal_event_root
            != event_population.population_root
        ):
            raise ValueError(
                "complete input account ordered-event root does not join the "
                "ordered event population"
            )
        if (
            _legacy_account_root(legacy_account)
            != event_population.input_account_root
        ):
            raise ValueError(
                "ordered event population does not retain the exact legacy "
                "input account"
            )
        if (
            _complete_account_root(complete_account)
            != event_population.complete_history_input_root
        ):
            raise ValueError(
                "ordered event population does not retain the exact complete "
                "history input account"
            )


def _timeline_input_occurrence_ref_primitive(
    occurrence_ref: TimelineInputOccurrenceRef,
    _ref_type: type[TimelineInputOccurrenceRef] = TimelineInputOccurrenceRef,
) -> JsonValue:
    """Detach the complete coordinate of one declared input occurrence."""

    if type(occurrence_ref) is not _ref_type:
        raise TypeError("occurrence_ref must be an exact TimelineInputOccurrenceRef")
    return {
        "input_account_root": occurrence_ref.input_account_root,
        "population_kind": occurrence_ref.population_kind.value,
        "occurrence_coordinate": occurrence_ref.occurrence_coordinate,
        "replay_authorized": occurrence_ref.replay_authorized,
    }


def _timeline_declared_producer_primitive(
    producer: BaseVersionProducer
    | OperationVersionProducer
    | TemporalEventVersionProducer
    | MigrationVersionProducer
    | CommittedContributionVersionProducer,
    _project_ref: Callable[[TimelineInputOccurrenceRef], JsonValue] = (
        _timeline_input_occurrence_ref_primitive
    ),
    _base_type: type[BaseVersionProducer] = BaseVersionProducer,
    _operation_type: type[OperationVersionProducer] = OperationVersionProducer,
    _event_type: type[TemporalEventVersionProducer] = TemporalEventVersionProducer,
    _migration_type: type[MigrationVersionProducer] = MigrationVersionProducer,
    _contribution_type: type[CommittedContributionVersionProducer] = (
        CommittedContributionVersionProducer
    ),
) -> JsonValue:
    """Detach one member of the closed declared-producer sum."""

    if type(producer) is _base_type:
        return {
            "variant": "base",
            "producer_root": producer.producer_root,
            "input_occurrence": _project_ref(producer.input_occurrence_ref),
            "base_occurrence_root": producer.base_occurrence_root,
            "terminal_receipt_root": producer.terminal_receipt_root,
            "seed_kind": producer.seed_kind,
        }
    if type(producer) is _operation_type:
        return {
            "variant": "operation",
            "producer_root": producer.producer_root,
            "input_occurrence": _project_ref(producer.input_occurrence_ref),
            "operation_occurrence_root": producer.operation_occurrence_root,
            "execution_terminal_receipt_root": (
                producer.execution_terminal_receipt_root
            ),
            "candidate_occurrence_root": producer.candidate_occurrence_root,
        }
    if type(producer) is _event_type:
        return {
            "variant": "temporal_event",
            "producer_root": producer.producer_root,
            "input_occurrence": _project_ref(producer.event_occurrence_ref),
            "event_occurrence_root": producer.event_occurrence_root,
        }
    if type(producer) is _migration_type:
        return {
            "variant": "migration",
            "producer_root": producer.producer_root,
            "migration_occurrence_root": producer.migration_occurrence_root,
        }
    if type(producer) is _contribution_type:
        return {
            "variant": "committed_contribution",
            "producer_root": producer.producer_root,
            "contribution_occurrence_root": (
                producer.contribution_occurrence_root
            ),
        }
    raise TypeError("producer must be a closed declared-producer variant")


def _timeline_declared_population_primitive(
    population: TimelineDeclaredProducerPopulation,
    _population_type: type[TimelineDeclaredProducerPopulation] = (
        TimelineDeclaredProducerPopulation
    ),
    _project_producer: Callable[..., JsonValue] = (
        _timeline_declared_producer_primitive
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
    _schema: str = _TIMELINE_FROZEN_DECLARED_POPULATION_SCHEMA,
) -> JsonValue:
    """Detach all five declared producer partitions in canonical order."""

    if type(population) is not _population_type:
        raise TypeError("population must be TimelineDeclaredProducerPopulation")

    def project_partition(
        members: tuple[
            BaseVersionProducer
            | OperationVersionProducer
            | TemporalEventVersionProducer
            | MigrationVersionProducer
            | CommittedContributionVersionProducer,
            ...,
        ],
    ) -> list[JsonValue]:
        rows = [_project_producer(member) for member in members]
        return sorted(rows, key=_canonical_bytes)

    return {
        "schema": _schema,
        "population_root": population.population_root,
        "partitions": {
            "base": project_partition(population.base),
            "operation": project_partition(population.operation),
            "temporal_event": project_partition(population.temporal_event),
            "migration": project_partition(population.migration),
            "committed_contribution": project_partition(
                population.committed_contribution
            ),
        },
    }


def _require_timeline_selected_operation_address(
    value: JsonValue,
    *,
    field_name: str,
) -> dict[str, JsonValue]:
    """Require the exact producer address projection species."""

    if type(value) is not dict or frozenset(value) != frozenset(
        {"path", "special", "ordinals", "root"}
    ):
        raise ValueError(
            f"selected operation {field_name} address projection is not exact"
        )
    path = value["path"]
    if type(path) is not list:
        raise TypeError(
            f"selected operation {field_name} address path must be a list"
        )
    for index, pair in enumerate(path):
        if (
            type(pair) is not list
            or len(pair) != 2
            or any(type(component) is not str for component in pair)
            or not pair[0]
        ):
            raise ValueError(
                f"selected operation {field_name} address path[{index}] "
                "is not an exact kind/label pair"
            )
    special = value["special"]
    if special is not None and (
        type(special) is not str
        or special not in {member.value for member in FacetKind}
    ):
        raise ValueError(
            f"selected operation {field_name} address facet is not closed"
        )
    ordinals = value["ordinals"]
    if type(ordinals) is not list:
        raise TypeError(
            f"selected operation {field_name} address ordinals must be a list"
        )
    seen_indices: set[int] = set()
    for index, pair in enumerate(ordinals):
        if type(pair) is not list or len(pair) != 2:
            raise ValueError(
                f"selected operation {field_name} address ordinal[{index}] "
                "is not an exact integer pair"
            )
        path_index = pair[0]
        ordinal = pair[1]
        if type(path_index) is not int or type(ordinal) is not int:
            raise ValueError(
                f"selected operation {field_name} address ordinal[{index}] "
                "is not an exact integer pair"
            )
        if (
            path_index < 0
            or path_index >= len(path)
            or ordinal < 1
            or path_index in seen_indices
        ):
            raise ValueError(
                f"selected operation {field_name} address ordinal[{index}] "
                "is outside the producer constraints"
            )
        seen_indices.add(path_index)
    root = value["root"]
    if root is not None and (type(root) is not str or not root):
        raise ValueError(
            f"selected operation {field_name} address root is not canonical"
        )
    return value


def _require_timeline_selected_operation_predecessor(
    value: JsonValue,
    _require_address: Callable[..., dict[str, JsonValue]] = (
        _require_timeline_selected_operation_address
    ),
) -> dict[str, JsonValue] | None:
    """Require the exact absent/present predecessor projection variant."""

    if value is None:
        return None
    if type(value) is not dict or frozenset(value) != frozenset(
        {"source_statute_id", "target", "rule_id", "source_span"}
    ):
        raise ValueError("selected operation predecessor projection is not exact")
    for name in ("source_statute_id", "rule_id"):
        identifier = value[name]
        if (
            type(identifier) is not str
            or not identifier.strip()
            or identifier != identifier.strip()
        ):
            raise ValueError(
                f"selected operation predecessor {name} is not canonical nonblank text"
            )
    _require_address(value["target"], field_name="predecessor target")
    span = value["source_span"]
    if (
        type(span) is not list
        or len(span) != 2
        or any(type(offset) is not int for offset in span)
        or span[0] < 0
        or span[1] <= span[0]
    ):
        raise ValueError(
            "selected operation predecessor source span must be an exact "
            "nonempty half-open integer pair"
        )
    return value


def _require_timeline_selected_operation_applicability_row(
    value: JsonValue,
    *,
    index: int,
) -> tuple[str, tuple[str, ...]]:
    """Require one selected-operation applicability row."""

    if type(value) is not dict:
        raise TypeError(
            f"selected operation applicability row {index} must be an exact object"
        )
    if frozenset(value) != frozenset({"dimension", "includes"}):
        raise ValueError(
            f"selected operation applicability row {index} is not exact"
        )
    dimension = value["dimension"]
    if type(dimension) is not str or not dimension:
        raise TypeError(
            "selected operation applicability dimension must be a "
            "non-empty exact string"
        )
    includes = value["includes"]
    if type(includes) is not list:
        raise TypeError(
            "selected operation applicability includes must be an exact "
            "list of exact strings"
        )
    include_values: list[str] = []
    for include in includes:
        if type(include) is not str or not include:
            raise TypeError(
                "selected operation applicability includes must be an exact "
                "list of exact strings, each non-empty"
            )
        include_values.append(include)
    includes_tuple = tuple(include_values)
    if includes_tuple != tuple(sorted(set(includes_tuple))):
        raise ValueError(
            "selected operation applicability includes must be sorted and unique"
        )
    return dimension, includes_tuple


def _require_timeline_selected_operation_effect_body(
    value: JsonValue,
    _require_root: Callable[[JsonValue], str] = _require_account_root,
    _require_address: Callable[..., dict[str, JsonValue]] = (
        _require_timeline_selected_operation_address
    ),
    _require_applicability_row: Callable[
        ..., tuple[str, tuple[str, ...]]
    ] = _require_timeline_selected_operation_applicability_row,
) -> dict[str, JsonValue]:
    """Require the action-discriminated optional-member projection sum."""

    if type(value) is not dict:
        raise TypeError("selected operation effect body must be an object")
    required_fields = frozenset(
        {
            "action",
            "target",
            "payload_digest",
            "anchor",
            "destination",
            "move_destination",
            "applicability",
            "effective",
            "enacted",
            "expires",
            "expires_original",
            "commencement_source",
            "authority_layer",
            "legal_status",
            "branch_id",
            "scenario_id",
            "text_patch_digest",
            "text_split_digest",
            "parameter_update_digest",
        }
    )
    optional_fields = frozenset({"insert_order", "range_migration_digest"})
    if (
        not required_fields.issubset(value)
        or not frozenset(value).issubset(required_fields | optional_fields)
    ):
        raise ValueError("selected operation effect body fields are not exact")
    action = value["action"]
    if type(action) is not str or action not in {
        member.value for member in StructuralAction
    }:
        raise ValueError("selected operation effect body action is not closed")
    _require_address(value["target"], field_name="effect target")
    for name in ("anchor", "destination", "move_destination"):
        address = value[name]
        if address is not None:
            _require_address(address, field_name=f"effect {name}")
    for name in ("text_patch_digest", "text_split_digest"):
        digest = value[name]
        if type(digest) is not str:
            raise TypeError(
                f"selected operation effect body {name} must be exact text"
            )
        if digest:
            _require_root(digest)
    insert_order_present = "insert_order" in value
    if insert_order_present:
        insert_order = value["insert_order"]
        if type(insert_order) is not str or insert_order not in {
            member.value for member in InsertOrder
        }:
            raise ValueError(
                "selected operation effect body insertion order is not closed"
            )
    range_migration_present = "range_migration_digest" in value
    if range_migration_present:
        _require_root(value["range_migration_digest"])

    applicability = value["applicability"]
    if type(applicability) is not list:
        raise TypeError("selected operation applicability must be an exact list")
    applicability_rows: list[tuple[str, tuple[str, ...]]] = []
    for index, row in enumerate(applicability):
        applicability_rows.append(_require_applicability_row(row, index=index))
    if tuple(applicability_rows) != tuple(sorted(applicability_rows)):
        raise ValueError(
            "selected operation applicability rows must use Python string/tuple order"
        )

    anchor_present = value["anchor"] is not None
    destination_present = value["destination"] is not None
    text_patch_present = value["text_patch_digest"] != ""
    text_split_present = value["text_split_digest"] != ""
    if action == StructuralAction.INSERT.value:
        relation_holds = (
            not destination_present
            and not text_patch_present
            and not text_split_present
            and not range_migration_present
        )
    elif action == StructuralAction.RENUMBER.value:
        relation_holds = (
            not anchor_present
            and not insert_order_present
            and not text_patch_present
            and (not range_migration_present or destination_present)
            and not (range_migration_present and text_split_present)
        )
    elif action == StructuralAction.MOVE.value:
        relation_holds = (
            not anchor_present
            and not insert_order_present
            and destination_present
            and not text_patch_present
            and not text_split_present
            and not range_migration_present
        )
    elif action in {
        StructuralAction.REPLACE.value,
        StructuralAction.TEXT_PATCH.value,
    }:
        relation_holds = (
            not anchor_present
            and not insert_order_present
            and not destination_present
            and not text_split_present
            and not range_migration_present
        )
    else:
        relation_holds = (
            not anchor_present
            and not insert_order_present
            and not destination_present
            and not text_patch_present
            and not text_split_present
            and not range_migration_present
        )
    if not relation_holds:
        raise ValueError(
            "selected operation effect body riders do not match its action variant"
        )
    return value


def _timeline_selected_operation_identity_primitive(
    row: OperationIdentityPopulationRow,
    _row_type: type[OperationIdentityPopulationRow] = (
        OperationIdentityPopulationRow
    ),
    _project_identity: Callable[[OperationIdentityPopulationRow], JsonValue] = (
        project_operation_producer_identity
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
    _decode: Callable[[bytes], JsonValue] = (
        _decode_timeline_canonical_preimage
    ),
    _require_predecessor: Callable[
        [JsonValue], dict[str, JsonValue] | None
    ] = _require_timeline_selected_operation_predecessor,
    _require_effect_body: Callable[
        [JsonValue], dict[str, JsonValue]
    ] = _require_timeline_selected_operation_effect_body,
) -> JsonValue:
    """Close one selected-operation occurrence preimage and its projections."""

    if type(row) is not _row_type:
        raise TypeError("selected operation identity row must be exact")
    identity = _decode(_canonical_bytes(_project_identity(row)))
    if type(identity) is not dict:
        raise TypeError("selected operation identity must detach as an object")
    if frozenset(identity) != frozenset(
        {
            "identity_schema",
            "effect_id",
            "occurrence_id",
            "occurrence_preimage",
            "residual_codes",
        }
    ):
        raise ValueError("selected operation identity projection is not exact")
    producer_preimage = identity["occurrence_preimage"]
    if type(producer_preimage) is not dict:
        raise TypeError("selected operation occurrence preimage must be an object")
    common_fields = frozenset(
        {
            "effect_id",
            "source_unit_id",
            "source_artifact_id",
            "source_span",
            "source_quote_hash",
            "effective",
            "atomic_group_id",
            "predecessor",
        }
    )
    optional_fields = frozenset({"effect_body", "derivation"})
    if (
        not common_fields.issubset(producer_preimage)
        or not frozenset(producer_preimage).issubset(
            common_fields | optional_fields
        )
    ):
        raise ValueError("selected operation occurrence preimage is not closed")
    occurrence_id = identity["occurrence_id"]
    residual_codes = identity["residual_codes"]
    if type(residual_codes) is not list:
        raise TypeError("selected operation residual codes must detach as a list")
    if occurrence_id is None:
        if not residual_codes:
            raise ValueError(
                "unresolved selected operation identity must retain a blocker"
            )
        variant = "unresolved"
    else:
        if type(occurrence_id) is not str or residual_codes:
            raise ValueError(
                "resolved selected operation identity must have one id and no blocker"
            )
        variant = "resolved"
    predecessor = _require_predecessor(
        producer_preimage["predecessor"]
    )
    effect_id = producer_preimage["effect_id"]
    effect_body = (
        _require_effect_body(producer_preimage["effect_body"])
        if "effect_body" in producer_preimage
        else None
    )
    if (effect_id == "") != (effect_body is not None):
        raise ValueError(
            "selected operation effect body must occur exactly when its effect id is missing"
        )
    occurrence_preimage: dict[str, JsonValue] = {
        "variant": variant,
        "effect_id": effect_id,
        "source_unit_id": producer_preimage["source_unit_id"],
        "source_artifact_id": producer_preimage["source_artifact_id"],
        "source_span": producer_preimage["source_span"],
        "source_quote_hash": producer_preimage["source_quote_hash"],
        "effective": producer_preimage["effective"],
        "atomic_group_id": producer_preimage["atomic_group_id"],
        "predecessor": predecessor,
        "derivation": (
            producer_preimage["derivation"]
            if "derivation" in producer_preimage
            else None
        ),
        "effect_body": effect_body,
    }
    return {
        "identity_schema": identity["identity_schema"],
        "occurrence_preimage": occurrence_preimage,
        # Diagnostic projections: the verifier derives both from the preimage.
        "occurrence_id": occurrence_id,
        "residual_codes": residual_codes,
    }


def _timeline_standalone_planning_input_primitive(
    request: StandaloneEventPlanningRequest,
    *,
    declared_population: TimelineDeclaredProducerPopulation,
    _request_type: type[StandaloneEventPlanningRequest] = (
        StandaloneEventPlanningRequest
    ),
    _operationless_type: type[StandaloneEventOperationlessWriterSubject] = (
        StandaloneEventOperationlessWriterSubject
    ),
    _selected_type: type[StandaloneEventSelectedOperationWriterSubject] = (
        StandaloneEventSelectedOperationWriterSubject
    ),
    _project_ref: Callable[[TimelineInputOccurrenceRef], JsonValue] = (
        _timeline_input_occurrence_ref_primitive
    ),
    _project_source: Callable[[OperationSource], JsonValue] = (
        _timeline_input_source_projection
    ),
    _project_operation_identity: Callable[
        [OperationIdentityPopulationRow], JsonValue
    ] = (
        _timeline_selected_operation_identity_primitive
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
    _decode: Callable[[bytes], JsonValue] = (
        _decode_timeline_canonical_preimage
    ),
    _event_root: Callable[[TemporalEvent], str] = (
        timeline_temporal_event_occurrence_root
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _schema: str = _TIMELINE_STANDALONE_PLANNING_INPUT_SCHEMA,
    _planning_policy: str = STANDALONE_EVENT_PLANNING_POLICY_ID,
) -> JsonValue:
    """Detach one canonical standalone planning input from its owner relations."""

    if type(request) is not _request_type:
        raise TypeError("request must be an exact StandaloneEventPlanningRequest")
    if type(declared_population) is not TimelineDeclaredProducerPopulation:
        raise TypeError("declared_population must be exact")
    subject = request.subject
    input_population = request.input_population
    event_population = input_population.temporal_event_population
    event_ref = subject.event_producer.event_occurrence_ref
    event_coordinate = event_ref.occurrence_coordinate
    if (
        event_ref.input_account_root != event_population.input_account_root
        or event_coordinate >= len(event_population.events)
        or event_population.events[event_coordinate] is not subject.event
    ):
        raise ValueError(
            "standalone planning input must retain its exact event occurrence"
        )
    declared_event_producers = tuple(
        producer
        for producer in declared_population.temporal_event
        if producer.event_occurrence_ref == event_ref
    )
    if declared_event_producers != (subject.event_producer,):
        raise ValueError(
            "standalone planning input must rejoin one declared event producer"
        )
    if subject.event_producer.event_occurrence_root != _event_root(subject.event):
        raise ValueError(
            "standalone planning input event occurrence root does not recompute"
        )
    if (
        subject.target_statute != input_population.base_statute_id
        or subject.event.scope.target_statute != input_population.base_statute_id
    ):
        raise ValueError(
            "standalone planning target must equal the input population statute"
        )
    if subject.planning_policy_id != _planning_policy:
        raise ValueError("standalone planning input policy is not canonical")

    authority_selection = (
        input_population.authority_selection_population.selections[
            event_coordinate
        ]
    )
    operation_coordinate = (
        authority_selection.selected_operation_occurrence_coordinate
    )
    authority_binding: JsonValue
    if operation_coordinate is None:
        if type(subject) is not _operationless_type:
            raise ValueError(
                "operationless authority selection requires its exact subject variant"
            )
        if (
            authority_selection.authority_source != subject.event.source
            or subject.authority_source != subject.event.source
            or subject.branch_context
            != branch_context_from_source(subject.event.source)
        ):
            raise ValueError(
                "operationless planning authority must derive from the event source"
            )
        authority_binding = {"variant": "operationless"}
    else:
        if type(subject) is not _selected_type:
            raise ValueError(
                "selected-operation authority requires its exact subject variant"
            )
        operation = input_population.operations[operation_coordinate]
        identity_row = input_population.operation_identity_population.row_at(
            operation_coordinate
        )
        operation_ref = subject.selected_operation_producer.input_occurrence_ref
        declared_operation_producers = tuple(
            producer
            for producer in declared_population.operation
            if producer.input_occurrence_ref == operation_ref
        )
        source = operation.source
        if (
            operation_ref.input_account_root != event_ref.input_account_root
            or operation_ref.occurrence_coordinate != operation_coordinate
            or subject.selected_operation is not operation
            or declared_operation_producers
            != (subject.selected_operation_producer,)
            or source is None
            or authority_selection.authority_source != source
            or subject.authority_source != source
            or subject.branch_context != branch_context_from_source(source)
            or subject.event.source is not None
        ):
            raise ValueError(
                "selected planning input does not rejoin its exact operation authority"
            )
        operation_identity = _project_operation_identity(identity_row)
        if type(operation_identity) is not dict:
            raise TypeError("selected operation identity must detach as an object")
        if (
            subject.selected_operation_producer.operation_occurrence_root
            != identity_row.producer_identity.producer_occurrence_root
        ):
            raise ValueError(
                "selected planning input operation occurrence does not rejoin identity"
            )
        selector = subject.event.target_operation
        if selector is not None:
            if (
                operation.op_id != selector.operation_id
                or source.statute_id != selector.source_statute
            ):
                raise ValueError(
                    "selected operation does not correspond to the event selector"
                )
            correspondence: JsonValue = {
                "variant": "selector",
                "source_statute": selector.source_statute,
                "operation_id": selector.operation_id,
                "supersedes_group_id": selector.supersedes_group_id,
            }
        else:
            if (
                not subject.event.group_id
                or operation.group_id != subject.event.group_id
            ):
                raise ValueError(
                    "selected operation does not correspond to the event group"
                )
            correspondence = {
                "variant": "group",
                "group_id": subject.event.group_id,
            }
        derived_context = branch_context_from_source(source)
        authority_binding = {
            "variant": "selected_operation",
            "selected_operation": {
                "input_occurrence": _project_ref(operation_ref),
                "producer_root": subject.selected_operation_producer.producer_root,
                "operation_occurrence_root": (
                    subject.selected_operation_producer.operation_occurrence_root
                ),
                "operation_identity": operation_identity,
                "op_id": operation.op_id,
                "group_id": operation.group_id,
                "source": _project_source(source),
                "selector_or_group": correspondence,
                "branch_context": {
                    "authority_layer": derived_context.authority_layer,
                    "legal_status": derived_context.legal_status,
                    "branch_id": derived_context.branch_id,
                    "scenario_id": derived_context.scenario_id,
                },
            },
        }

    body: dict[str, JsonValue] = {
        "schema": _schema,
        "event_occurrence_coordinate": event_coordinate,
        "event_producer_root": subject.event_producer.producer_root,
        "event_occurrence_root": subject.event_producer.event_occurrence_root,
        "temporal_event_population_root": event_population.population_root,
        "base_statute_id": input_population.base_statute_id,
        "target_statute": input_population.base_statute_id,
        "planning_policy_id": _planning_policy,
        "authority_binding": authority_binding,
    }
    return {
        "planning_input_root": _identity_hash(body),
        **body,
    }


def _timeline_standalone_planning_input_population_primitive(
    applications: tuple[StandaloneEventPlanApplied, ...],
    *,
    declared_population: TimelineDeclaredProducerPopulation,
    _application_type: type[StandaloneEventPlanApplied] = (
        StandaloneEventPlanApplied
    ),
    _project_event: Callable[[TemporalEvent], JsonValue] = (
        _timeline_input_temporal_event_projection
    ),
    _project_ref: Callable[[TimelineInputOccurrenceRef], JsonValue] = (
        _timeline_input_occurrence_ref_primitive
    ),
    _project_input: Callable[..., JsonValue] = (
        _timeline_standalone_planning_input_primitive
    ),
    _event_root: Callable[[TemporalEvent], str] = (
        timeline_temporal_event_occurrence_root
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _schema: str = _TIMELINE_FROZEN_STANDALONE_PLANNING_INPUT_SCHEMA,
    _input_schema: str = _TIMELINE_STANDALONE_PLANNING_INPUT_SCHEMA,
) -> JsonValue:
    """Own the event population and every standalone planning-input relation."""

    if type(applications) is not tuple or any(
        type(application) is not _application_type
        for application in applications
    ):
        raise TypeError("applications must contain exact applied terminals")
    if type(declared_population) is not TimelineDeclaredProducerPopulation:
        raise TypeError("declared_population must be exact")
    if not applications:
        planning_inputs: list[JsonValue] = []
        return {
            "schema": _schema,
            "temporal_event_population": None,
            "planning_inputs": planning_inputs,
            "population_root": _identity_hash(
                {
                    "schema": _input_schema + ".population",
                    "planning_input_roots": [],
                }
            ),
        }

    input_population = applications[0].planning_outcome.request.input_population
    if any(
        application.planning_outcome.request.input_population
        is not input_population
        for application in applications
    ):
        raise ValueError(
            "standalone terminals must retain one exact planning input population"
        )
    event_population = input_population.temporal_event_population
    declared_event_by_coordinate = {
        producer.event_occurrence_ref.occurrence_coordinate: producer
        for producer in declared_population.temporal_event
    }
    event_rows: list[JsonValue] = []
    for coordinate, event in enumerate(event_population.events):
        if coordinate not in declared_event_by_coordinate:
            raise ValueError(
                "ordered event population lacks its declared occurrence coordinate"
            )
        producer = declared_event_by_coordinate[coordinate]
        if (
            producer.event_occurrence_ref.input_account_root
            != event_population.input_account_root
            or producer.event_occurrence_root
            != _event_root(event)
        ):
            raise ValueError(
                "ordered event population does not rejoin its declared producer"
            )
        event_rows.append(
            {
                "input_occurrence": _project_ref(producer.event_occurrence_ref),
                "event_producer_root": producer.producer_root,
                "event_occurrence_root": producer.event_occurrence_root,
                "event": _project_event(event),
            }
        )
    if len(event_rows) != len(declared_population.temporal_event):
        raise ValueError(
            "declared temporal-event producers and ordered events must be bijective"
        )
    planning_inputs = sorted(
        (
            _project_input(
                application.planning_outcome.request,
                declared_population=declared_population,
            )
            for application in applications
        ),
        key=_canonical_bytes,
    )
    planning_roots: list[str] = []
    for row in planning_inputs:
        if type(row) is not dict:
            raise TypeError("standalone planning input must be an exact object")
        if "planning_input_root" not in row:
            raise ValueError("standalone planning input omits its root")
        root = row["planning_input_root"]
        if type(root) is not str:
            raise TypeError("standalone planning-input root must be an exact str")
        planning_roots.append(root)
    if len(planning_roots) != len(set(planning_roots)):
        raise ValueError("standalone planning-input roots must be unique")
    return {
        "schema": _schema,
        "temporal_event_population": {
            "population_root": event_population.population_root,
            "events": event_rows,
        },
        "planning_inputs": planning_inputs,
        "population_root": _identity_hash(
            {
                "schema": _input_schema + ".population",
                "planning_input_roots": sorted(planning_roots),
            }
        ),
    }


def _timeline_produced_output_primitive(
    row: TimelineProducedVersionRow,
    _row_type: type[TimelineProducedVersionRow] = TimelineProducedVersionRow,
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
    _version_root: Callable[[ProvisionVersion], str] = _provision_version_root,
    _project_version: Callable[[ProvisionVersion], JsonValue] = (
        _recorded_intrinsic_final_version_projection
    ),
    _require_recorded_initial: Callable[[ProvisionVersion], None] = _require_recorded_content_digest,
) -> JsonValue:
    """Detach one complete produced-output ledger row."""

    if type(row) is not _row_type:
        raise TypeError("row must be an exact TimelineProducedVersionRow")
    # Initial values have a commitment rather than a separate frozen content
    # projection. Make that commitment lossless for the consumer's cache too.
    _require_recorded_initial(row.initial_version)
    return {
        "row_identity": row.row_identity,
        "row_root": row.row_root,
        "producer_root": row.producer.producer_root,
        "output_role": row.output_role.value,
        "output_subject": {
            "variant": type(row.output_subject).__name__,
            "identity_root": row.output_subject.identity_root,
        },
        "output_occurrence_id": row.output_key.key_root,
        "address": _project_address(row.address),
        "initial_version_commitment": _version_root(row.initial_version),
        "final_version_commitment": _version_root(row.final_version),
        "final_version": _project_version(row.final_version),
        "enrichment_chain_root": row.enrichment_chain_root,
    }


def _timeline_production_join_primitive(
    join: TimelineVersionProductionJoin,
    _join_type: type[TimelineVersionProductionJoin] = (
        TimelineVersionProductionJoin
    ),
) -> JsonValue:
    """Detach one declared-producer terminal, including zero output."""

    if type(join) is not _join_type:
        raise TypeError("join must be an exact TimelineVersionProductionJoin")
    return {
        "producer_root": join.producer.producer_root,
        "input_occurrence_root": join.input_occurrence_root,
        "terminal_receipt_root": join.terminal_receipt_root,
        "produced_rows": [
            {"row_identity": identity, "row_root": root}
            for identity, root in zip(
                join.produced_row_identities,
                join.produced_row_roots,
                strict=True,
            )
        ],
        "enrichment_join_roots": list(join.enrichment_join_roots),
        "output_count": join.output_count,
        "enrichment_count": join.enrichment_count,
        "join_root": join.join_root,
    }


def _timeline_enrichment_join_primitive(
    join: TimelineVersionEnrichmentJoin,
    _join_type: type[TimelineVersionEnrichmentJoin] = (
        TimelineVersionEnrichmentJoin
    ),
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
) -> JsonValue:
    """Detach one enrichment predecessor/successor join."""

    if type(join) is not _join_type:
        raise TypeError("join must be an exact TimelineVersionEnrichmentJoin")
    return {
        "temporal_event_producer_root": join.temporal_event_producer_root,
        "creator_producer_root": join.creator_producer_root,
        "address": _project_address(join.address),
        "before_version_root": join.before_version_root,
        "after_version_root": join.after_version_root,
        "changed_fields": list(join.changed_fields),
        "enrichment_join_root": join.enrichment_join_root,
    }


def _timeline_reconciliation_receipt_primitive(
    receipt: TimelineVersionReconciliationReceipt,
    _receipt_type: type[TimelineVersionReconciliationReceipt] = (
        TimelineVersionReconciliationReceipt
    ),
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
) -> JsonValue:
    """Detach one final-map to produced-row reconciliation receipt."""

    if type(receipt) is not _receipt_type:
        raise TypeError(
            "receipt must be an exact TimelineVersionReconciliationReceipt"
        )
    occurrence = receipt.map_occurrence
    return {
        "address": _project_address(occurrence.address),
        "output_occurrence_id": occurrence.output_key.key_root,
        "final_version_commitment": occurrence.final_version_root,
        "map_occurrence_root": occurrence.occurrence_root,
        "produced_row_identity": receipt.produced_row_identity,
        "produced_row_root": receipt.produced_row_root,
        "receipt_root": receipt.receipt_root,
    }


def _require_timeline_finish_frozen_population_consistency(
    bundle: TimelineMapWorkspaceFinishBundle,
    _decode: Callable[[bytes], JsonValue] = _decode_timeline_canonical_preimage,
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
    _project_declared: Callable[[TimelineDeclaredProducerPopulation], JsonValue] = _timeline_declared_population_primitive,
    _project_output: Callable[[TimelineProducedVersionRow], JsonValue] = _timeline_produced_output_primitive,
    _project_join: Callable[[TimelineVersionProductionJoin], JsonValue] = _timeline_production_join_primitive,
    _project_enrichment: Callable[[TimelineVersionEnrichmentJoin], JsonValue] = _timeline_enrichment_join_primitive,
) -> None:
    """Bind typed populations to frozen sections; product verification is separate."""
    population = bundle.produced_version_population
    joins = bundle.join_populations
    producers = tuple(join.producer for join in joins.production_joins)
    declared = TimelineDeclaredProducerPopulation(
        base=tuple(producer for producer in producers if type(producer) is BaseVersionProducer),
        operation=tuple(producer for producer in producers if type(producer) is OperationVersionProducer),
        temporal_event=tuple(producer for producer in producers if type(producer) is TemporalEventVersionProducer),
        migration=(),
        committed_contribution=tuple(producer for producer in producers if type(producer) is CommittedContributionVersionProducer),
    )
    frozen = bundle.frozen_product.output_account
    if _canonical_bytes(_project_declared(declared)) != frozen.declared_population:
        raise ValueError("finish typed producer population differs from its frozen declaration")
    output = _decode(frozen.produced_outputs)
    if type(output) is not dict or "rows" not in output or "population_root" not in output:
        raise ValueError("finish frozen produced output section lacks its population")
    rows = sorted((_project_output(row) for row in population.rows), key=_canonical_bytes)
    if (
        population.row_count != len(population.rows)
        or population.population_root != output["population_root"]
        or _canonical_bytes(rows) != _canonical_bytes(output["rows"])
    ):
        raise ValueError("finish typed produced output population differs from its frozen section")
    production = _decode(frozen.production_joins)
    if type(production) is not dict or not {
        "joins", "population_root", "enrichment_joins", "enrichment_population_root"
    }.issubset(production):
        raise ValueError("finish frozen production section lacks its populations")
    projected_joins = sorted((_project_join(join) for join in joins.production_joins), key=_canonical_bytes)
    projected_enrichment = sorted((_project_enrichment(join) for join in joins.enrichment_joins), key=_canonical_bytes)
    if (
        joins.production_join_population_root != production["population_root"]
        or joins.enrichment_join_population_root != production["enrichment_population_root"]
        or _canonical_bytes(projected_joins) != _canonical_bytes(production["joins"])
        or _canonical_bytes(projected_enrichment) != _canonical_bytes(production["enrichment_joins"])
    ):
        raise ValueError("finish typed production/enrichment population differs from its frozen section")


def _timeline_coordinate_receipt_primitive(
    receipt: TimelineMapCoordinateReceipt,
    _receipt_type: type[TimelineMapCoordinateReceipt] = (
        TimelineMapCoordinateReceipt
    ),
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
) -> JsonValue:
    """Detach one writer-owned map coordinate transition."""

    if type(receipt) is not _receipt_type:
        raise TypeError("receipt must be an exact TimelineMapCoordinateReceipt")
    return {
        "address": _project_address(receipt.address),
        "output_occurrence_id": receipt.output_occurrence_id,
        "version_commitment": receipt.version_commitment,
        "before_coordinate": receipt.before_coordinate,
        "after_coordinate": receipt.after_coordinate,
    }


def _timeline_writer_subject_primitive(
    subject: StandaloneEventWriterSubject | TimelineEnrichmentWriterSubject,
    *,
    standalone_planning_input_roots: Mapping[str, str] | None = None,
    _operationless_type: type[StandaloneEventOperationlessWriterSubject] = (
        StandaloneEventOperationlessWriterSubject
    ),
    _selected_type: type[StandaloneEventSelectedOperationWriterSubject] = (
        StandaloneEventSelectedOperationWriterSubject
    ),
    _enrichment_type: type[TimelineEnrichmentWriterSubject] = (
        TimelineEnrichmentWriterSubject
    ),
    _require_root: Callable[[JsonValue], str] = _require_account_root,
) -> JsonValue:
    """Detach one writer coordinate, referencing standalone input by root."""

    if type(subject) is _enrichment_type:
        return {
            "variant": "non_standalone_enrichment",
            "temporal_event_producer_root": (
                subject.temporal_event_producer.producer_root
            ),
            "creator_producer_root": subject.creator_producer_root,
        }
    if type(subject) not in {_operationless_type, _selected_type}:
        raise TypeError("writer subject must be a closed writer-subject variant")
    if standalone_planning_input_roots is None:
        raise ValueError("standalone writer requires its planning-input root map")
    event_producer_root = subject.event_producer.producer_root
    if event_producer_root not in standalone_planning_input_roots:
        raise ValueError("standalone writer lacks its canonical planning-input root")
    planning_input_root = _require_root(
        standalone_planning_input_roots[event_producer_root]
    )
    return {
        "variant": "standalone_planning_input_reference",
        "planning_input_root": planning_input_root,
    }


def _timeline_snapshot_primitive(
    snapshot: StandaloneEventTimelineSnapshot,
    _snapshot_type: type[StandaloneEventTimelineSnapshot] = (
        StandaloneEventTimelineSnapshot
    ),
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
) -> JsonValue:
    """Detach one ordered writer preimage without retaining versions."""

    if type(snapshot) is not _snapshot_type:
        raise TypeError("snapshot must be an exact StandaloneEventTimelineSnapshot")
    return {
        "address": _project_address(snapshot.address),
        "outputs": [
            {
                "output_occurrence_id": output.output_occurrence_id,
                "version_commitment": output.version_commitment,
                "output_role": output.output_role.value,
            }
            for output in snapshot.outputs
        ],
    }


def _timeline_transformation_primitive(
    transformation: TimelineVersionTransformation,
    *,
    standalone_planning_input_roots: Mapping[str, str] | None = None,
    _origin_type: type[TimelineOriginInstallationTransformation] = (
        TimelineOriginInstallationTransformation
    ),
    _replacement_type: type[TimelineSuccessorReplacementTransformation] = (
        TimelineSuccessorReplacementTransformation
    ),
    _enrichment_type: type[TimelineSuccessorEnrichmentTransformation] = (
        TimelineSuccessorEnrichmentTransformation
    ),
    _reseal_type: type[TimelineChronologicalResealingTransformation] = (
        TimelineChronologicalResealingTransformation
    ),
    _project_subject: Callable[..., JsonValue] = (
        _timeline_writer_subject_primitive
    ),
    _project_snapshot: Callable[[StandaloneEventTimelineSnapshot], JsonValue] = (
        _timeline_snapshot_primitive
    ),
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
) -> JsonValue:
    """Detach one closed transformation variant and its endpoint commitments."""

    if type(transformation) is _origin_type:
        return {
            "variant": "origin_installation",
            "writer_subject": _project_subject(
                transformation.writer_subject,
                standalone_planning_input_roots=(
                    standalone_planning_input_roots
                ),
            ),
            "preimage": _project_snapshot(transformation.preimage),
            "address": _project_address(transformation.address),
            "successor_output_occurrence_id": (
                transformation.successor_output_occurrence_id
            ),
            "successor_version_commitment": (
                transformation.successor_version_commitment
            ),
        }
    if type(transformation) is _replacement_type:
        return {
            "variant": "successor_replacement",
            "writer_subject": _project_subject(
                transformation.writer_subject,
                standalone_planning_input_roots=(
                    standalone_planning_input_roots
                ),
            ),
            "address": _project_address(transformation.address),
            "predecessor_output_occurrence_id": (
                transformation.predecessor_output_occurrence_id
            ),
            "predecessor_version_commitment": (
                transformation.predecessor_version_commitment
            ),
            "successor_output_occurrence_id": (
                transformation.successor_output_occurrence_id
            ),
            "successor_version_commitment": (
                transformation.successor_version_commitment
            ),
        }
    if type(transformation) is _enrichment_type:
        return {
            "variant": "successor_enrichment",
            "writer_subject": _project_subject(
                transformation.writer_subject,
                standalone_planning_input_roots=(
                    standalone_planning_input_roots
                ),
            ),
            "address": _project_address(transformation.address),
            "creator_producer_root": transformation.creator_producer_root,
            "predecessor_output_occurrence_id": (
                transformation.predecessor_output_occurrence_id
            ),
            "predecessor_version_commitment": (
                transformation.predecessor_version_commitment
            ),
            "successor_output_occurrence_id": (
                transformation.successor_output_occurrence_id
            ),
            "successor_version_commitment": (
                transformation.successor_version_commitment
            ),
            "changed_fields": list(transformation.changed_fields),
        }
    if type(transformation) is _reseal_type:
        return {
            "variant": "chronological_resealing",
            "writer_subject": {
                "variant": "chronological_reseal",
                "declared_producer_population_root": (
                    transformation.writer_subject.declared_producer_population_root
                ),
            },
            "address": _project_address(transformation.address),
            "before_output_occurrence_ids": list(
                transformation.before_output_occurrence_ids
            ),
            "before_version_commitments": list(
                transformation.before_version_commitments
            ),
            "after_output_occurrence_ids": list(
                transformation.after_output_occurrence_ids
            ),
            "after_version_commitments": list(
                transformation.after_version_commitments
            ),
        }
    raise TypeError("transformation must be a closed transformation variant")


def _timeline_writer_receipt_primitive(
    receipt: TimelineTransformationWriterReceipt,
    *,
    standalone_planning_input_roots: Mapping[str, str] | None = None,
    _receipt_type: type[TimelineTransformationWriterReceipt] = (
        TimelineTransformationWriterReceipt
    ),
    _project_transformation: Callable[..., JsonValue] = (
        _timeline_transformation_primitive
    ),
    _project_coordinate: Callable[[TimelineMapCoordinateReceipt], JsonValue] = (
        _timeline_coordinate_receipt_primitive
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> JsonValue:
    """Detach a transformation together with every coordinate receipt."""

    if type(receipt) is not _receipt_type:
        raise TypeError("receipt must be an exact transformation writer receipt")
    return {
        "transformation": _project_transformation(
            receipt.transformation,
            standalone_planning_input_roots=standalone_planning_input_roots,
        ),
        "coordinate_receipts": sorted(
            (
                _project_coordinate(coordinate)
                for coordinate in receipt.coordinate_receipts
            ),
            key=_canonical_bytes,
        ),
    }


def _timeline_issue_semantic_detail_primitive(
    detail: TimelineIssueSemanticDetail | None,
) -> JsonValue:
    """Project one closed diagnostic fact without presentation wording."""

    from lawvm.core.timeline_results import (
        TimelineIssueCandidateSelectionSemanticDetail,
        TimelineIssueEventSemanticDetail,
        TimelineIssueExpectedObservedSemanticDetail,
    )

    if type(detail) is TimelineIssueEventSemanticDetail:
        return {
            "variant": "event_fact",
            "event_id": detail.event_id,
            "fact": detail.fact.value,
            "values": sorted(detail.values),
        }
    if type(detail) is TimelineIssueCandidateSelectionSemanticDetail:
        return {
            "variant": "candidate_selection_conflict",
            "event_id": detail.event_id,
            "conflict_kind": detail.conflict_kind.value,
            "candidate_count": detail.candidate_count,
            "source_statutes": sorted(detail.source_statutes),
            "operation_sequences": sorted(detail.operation_sequences),
            "effective": detail.effective,
            "enacted": detail.enacted,
            "variant_kind": detail.variant_kind,
            "candidate_states": [
                {
                    "source_statute": state.source_statute,
                    "source_commitment": state.source_commitment,
                    "content_commitment": state.content_commitment,
                    "operation_sequence": state.operation_sequence,
                    "expires": state.expires,
                    "applicability": [
                        [dimension, list(includes)]
                        for dimension, includes in state.applicability
                    ],
                    "replay_origin_commitment": (
                        state.replay_origin_commitment
                    ),
                    "effective": state.effective,
                    "enacted": state.enacted,
                    "variant_kind": state.variant_kind,
                    "state_commitment": state.state_commitment,
                }
                for state in sorted(
                    detail.candidate_states,
                    key=lambda candidate: candidate.state_commitment,
                )
            ],
        }
    if type(detail) is TimelineIssueExpectedObservedSemanticDetail:
        return {
            "variant": "expected_observed",
            "event_id": detail.event_id,
            "fact": detail.fact.value,
            "expected": detail.expected,
            "observed": detail.observed,
        }
    if detail is None:
        raise ValueError(
            "committed timeline diagnostics require typed semantic detail"
        )
    raise TypeError("diagnostic semantic detail must use a closed variant")


def _require_timeline_issue_semantic_detail_kind(
    kind: TimelineIssueKind,
    detail: TimelineIssueSemanticDetail | None,
) -> None:
    """Require each committed issue kind to use its supported detail family."""

    from lawvm.core.timeline_results import (
        TimelineIssueCandidateSelectionSemanticDetail,
        TimelineIssueEventFact,
        TimelineIssueEventSemanticDetail,
        TimelineIssueExpectedObservedSemanticDetail,
        TimelineIssueSelectionConflictKind,
    )

    if type(detail) is TimelineIssueCandidateSelectionSemanticDetail:
        expected_kind = (
            "equal_rank_same_source_selection_conflict"
            if detail.conflict_kind
            is TimelineIssueSelectionConflictKind.SAME_SOURCE_EQUAL_RANK
            else "cross_source_same_moment_selection_conflict"
        )
    elif type(detail) is TimelineIssueExpectedObservedSemanticDetail:
        expected_kind = "temporal_event_not_matched"
    elif type(detail) is TimelineIssueEventSemanticDetail:
        expected_kind_by_fact = {
            TimelineIssueEventFact.NO_MATCHING_ADDRESS: (
                "temporal_event_not_matched"
            ),
            TimelineIssueEventFact.MISSING_EXECUTION_DATE: (
                "missing_operation_date"
            ),
            TimelineIssueEventFact.UNSUPPORTED_APPLICABILITY_DIMENSION: (
                "unsupported_applicability_dimension"
            ),
            TimelineIssueEventFact.NO_ACTIVE_CONTENT: (
                "temporal_event_not_matched"
            ),
            TimelineIssueEventFact.EMPTY_SAME_DAY_INTERVAL: (
                "empty_same_day_interval"
            ),
            TimelineIssueEventFact.NO_PRIOR_SUBSTANTIVE_CONTENT: (
                "temporal_event_not_matched"
            ),
        }
        expected_kind = expected_kind_by_fact[detail.fact]
    elif detail is None:
        raise ValueError(
            "committed timeline diagnostics require typed semantic detail"
        )
    else:
        raise TypeError("diagnostic semantic detail must use a closed variant")
    if kind != expected_kind:
        raise ValueError(
            "timeline diagnostic kind does not match its semantic-detail family"
        )


def _timeline_diagnostic_primitive(
    diagnostic: TimelineIssue,
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
    _project_semantic_detail: Callable[
        ["TimelineIssueSemanticDetail | None"], JsonValue
    ] = (
        _timeline_issue_semantic_detail_primitive
    ),
    _require_detail_kind: Callable[
        ["TimelineIssueKind", "TimelineIssueSemanticDetail | None"], None
    ] = _require_timeline_issue_semantic_detail_kind,
) -> JsonValue:
    """Detach diagnostic identity while leaving presentation wording inert."""

    from lawvm.core.timeline_results import TimelineIssue

    if type(diagnostic) is not TimelineIssue:
        raise TypeError("diagnostic must be an exact TimelineIssue")
    _require_detail_kind(diagnostic.kind, diagnostic.semantic_detail)
    return {
        "kind": diagnostic.kind,
        "address": (
            _project_address(diagnostic.address)
            if diagnostic.address is not None
            else None
        ),
        "source_statute": diagnostic.source_statute,
        "witness_event_ids": list(diagnostic.witness_event_ids),
        "witness_source_statutes": list(diagnostic.witness_source_statutes),
        "witness_execution_dates": list(diagnostic.witness_execution_dates),
        "semantic_detail": _project_semantic_detail(
            diagnostic.semantic_detail
        ),
    }


def _timeline_standalone_application_primitive(
    application: StandaloneEventPlanApplied,
    *,
    standalone_planning_input_roots: Mapping[str, str] | None = None,
    _application_type: type[StandaloneEventPlanApplied] = (
        StandaloneEventPlanApplied
    ),
    _project_snapshot: Callable[[StandaloneEventTimelineSnapshot], JsonValue] = (
        _timeline_snapshot_primitive
    ),
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
    _version_root: Callable[[ProvisionVersion], str] = _provision_version_root,
    _project_diagnostic: Callable[..., JsonValue] = (
        _timeline_diagnostic_primitive
    ),
    _project_receipt: Callable[..., JsonValue] = (
        _timeline_writer_receipt_primitive
    ),
    _address_key: Callable[[LegalAddress], bytes] = (
        _canonical_address_projection_key
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
    _require_root: Callable[[JsonValue], str] = _require_account_root,
) -> JsonValue:
    """Detach one standalone-event terminal and its successful writes."""

    if type(application) is not _application_type:
        raise TypeError("application must be an exact StandaloneEventPlanApplied")
    outcome = application.planning_outcome
    if type(outcome) not in {
        StandaloneEventWriteBatch,
        StandaloneEventNoWrite,
        StandaloneEventWithheld,
        StandaloneEventUnavailable,
        StandaloneEventContradicted,
    }:
        raise TypeError("planning outcome must be a closed terminal variant")
    request = outcome.request
    event_producer_root = request.subject.event_producer.producer_root
    if standalone_planning_input_roots is None:
        raise ValueError("standalone terminal requires its planning-input root map")
    if event_producer_root not in standalone_planning_input_roots:
        raise ValueError("standalone terminal lacks its canonical planning-input root")
    planning_input_root = _require_root(
        standalone_planning_input_roots[event_producer_root]
    )
    projection: dict[str, JsonValue] = {
        "variant": type(outcome).__name__,
        "request": {
            "planning_input_root": planning_input_root,
            "timeline_snapshots": [
                _project_snapshot(snapshot)
                for snapshot in sorted(
                    request.timeline_snapshots,
                    key=lambda row: _address_key(row.address),
                )
            ],
        },
        "diagnostics": sorted(
            (
                _project_diagnostic(diagnostic)
                for diagnostic in outcome.diagnostics
            ),
            key=_canonical_bytes,
        ),
    }
    if type(outcome) is StandaloneEventContradicted:
        projection["address_outcomes"] = []
        projection["contradiction"] = {
            "kind": outcome.contradiction.kind.value,
            "expected": outcome.contradiction.expected,
            "observed": outcome.contradiction.observed,
        }
    else:
        projection["address_outcomes"] = [
            {
                "variant": type(address_outcome).__name__,
                "address": _project_address(address_outcome.address),
                **(
                    {"write_count": address_outcome.write_count}
                    if type(address_outcome) is StandaloneEventAddressWrites
                    else {"reason": address_outcome.reason.value}
                ),
            }
            for address_outcome in sorted(
                outcome.address_outcomes,
                key=lambda row: _address_key(row.address),
            )
        ]
        if type(outcome) is StandaloneEventWriteBatch:
            writes: list[JsonValue] = []
            for write in outcome.writes:
                projected_write: dict[str, JsonValue] = {
                    "variant": type(write).__name__,
                    "address": _project_address(write.address),
                    "output_role": write.output_role.value,
                    "successor_version_commitment": _version_root(
                        write.successor_version
                    ),
                    "planning_input_root": planning_input_root,
                }
                if type(write) is StandaloneEventReplaceVersion:
                    projected_write["expected_predecessor_output_id"] = (
                        write.expected_predecessor_output_id
                    )
                    projected_write[
                        "expected_predecessor_version_commitment"
                    ] = write.expected_predecessor_version_commitment
                writes.append(projected_write)
            projection["writes"] = writes
            projection["atomicity"] = outcome.atomicity.value
        else:
            projection["reason"] = outcome.reason.value
    return {
        "planning_outcome": projection,
        "transformation_receipts": [
            _project_receipt(
                receipt,
                standalone_planning_input_roots=(
                    standalone_planning_input_roots
                ),
            )
            for receipt in application.transformation_receipts
        ],
    }


def _detach_timeline_serving_map(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    _validate_map: Callable[[Mapping[LegalAddress, ProvisionTimeline]], None] = _require_timeline_map_key_address_join,
    _address_key: Callable[[LegalAddress], bytes] = (_canonical_address_projection_key),
    _detach_version: Callable[[ProvisionVersion], ProvisionVersion] = (detach_timeline_frozen_provision_version),
) -> Mapping[LegalAddress, ProvisionTimeline]:
    """Reconstruct every carrier graph served after workspace finish."""

    _validate_map(timelines)
    detached: dict[LegalAddress, ProvisionTimeline] = {}
    for address in sorted(timelines, key=_address_key):
        detached_address = LegalAddress(
            path=tuple((kind, label) for kind, label in address.path),
            special=address.special,
            ordinals=tuple(address.ordinals),
            root=address.root,
        )
        detached_versions_list = [_detach_version(version) for version in timelines[address].versions]
        detached[detached_address] = ProvisionTimeline(
            address=detached_address,
            versions=tuple(detached_versions_list),
        )
    return MappingProxyType(detached)


def _validate_zero_wave_retained_influence_wire(
    value: JsonValue,
    *,
    path: str,
    schema: str,
) -> None:
    if type(value) is not dict:
        raise ValueError(f"{path} must be an exact retained-influence object")
    required = frozenset(
        {
            "schema",
            "influence_account_root",
            "influence_count",
            "unresolved_terminals",
            "source_history_input_account_root",
            "profile_id",
            "affecting_work_id",
            "source_account_roots_root",
            "source_compilation_provenance_root",
        }
    )
    if frozenset(value) != required:
        raise ValueError(f"{path} retained-influence fields are incomplete")
    if value["schema"] != schema:
        raise ValueError(f"{path}.schema is incorrect")
    influence_count = value["influence_count"]
    if type(influence_count) is not int or influence_count < 1:
        raise ValueError(
            "zero-wave influence composition requires a positive retained influence count"
        )
    for field_name in (
        "influence_account_root",
        "source_history_input_account_root",
        "profile_id",
        "affecting_work_id",
    ):
        if type(value[field_name]) is not str or not value[field_name]:
            raise ValueError(f"{path}.{field_name} must be non-empty text")
    source_account_roots_root = value["source_account_roots_root"]
    source_compilation_provenance_root = value[
        "source_compilation_provenance_root"
    ]
    if source_account_roots_root is not None and (
        type(source_account_roots_root) is not str
        or not source_account_roots_root
    ):
        raise ValueError(f"{path}.source_account_roots_root must be text or null")
    if source_compilation_provenance_root is not None and (
        type(source_compilation_provenance_root) is not str
        or not source_compilation_provenance_root
    ):
        raise ValueError(
            f"{path}.source_compilation_provenance_root must be text or null"
        )
    if (
        source_account_roots_root is None
        and source_compilation_provenance_root is None
    ):
        raise ValueError(f"{path} requires source custody")
    terminals = value["unresolved_terminals"]
    if type(terminals) is not list or len(terminals) != influence_count:
        raise ValueError(
            f"{path}.unresolved_terminals must match the influence count"
        )


def _freeze_timeline_output_product(
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    slots: Mapping[LegalAddress, Sequence[_MapVersionSlot]],
    declared_population: TimelineDeclaredProducerPopulation,
    produced_population: TimelineProducedVersionPopulation,
    join_populations: TimelineProducedVersionJoinPopulations,
    standalone_event_applications: tuple[StandaloneEventPlanApplied, ...],
    transformation_receipts: tuple[TimelineTransformationWriterReceipt, ...],
    contribution_zero_output_receipts: tuple[
        "TimelineCommittedContributionZeroOutputReceipt", ...
    ] = (),
    contribution_history_input_projection: dict[str, JsonValue] | None = None,
    contribution_history_composition_projection: dict[str, JsonValue] | None = None,
    contribution_history_composition_expectation: bytes | None = None,
    _validate_map: Callable[
        [Mapping[LegalAddress, ProvisionTimeline]], None
    ] = _require_timeline_map_key_address_join,
    _address_key: Callable[[LegalAddress], bytes] = (
        _canonical_address_projection_key
    ),
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
    _project_serving: Callable[
        [Mapping[LegalAddress, ProvisionTimeline]], JsonValue
    ] = _timeline_serving_value_map_primitive,
    _version_root: Callable[[ProvisionVersion], str] = _provision_version_root,
    _project_declared: Callable[..., JsonValue] = (
        _timeline_declared_population_primitive
    ),
    _project_output: Callable[[TimelineProducedVersionRow], JsonValue] = (
        _timeline_produced_output_primitive
    ),
    _project_production_join: Callable[
        [TimelineVersionProductionJoin], JsonValue
    ] = _timeline_production_join_primitive,
    _project_enrichment_join: Callable[
        [TimelineVersionEnrichmentJoin], JsonValue
    ] = _timeline_enrichment_join_primitive,
    _project_writer_receipt: Callable[..., JsonValue] = (
        _timeline_writer_receipt_primitive
    ),
    _project_transformation: Callable[..., JsonValue] = (
        _timeline_transformation_primitive
    ),
    _project_reconciliation: Callable[
        [TimelineVersionReconciliationReceipt], JsonValue
    ] = _timeline_reconciliation_receipt_primitive,
    _project_planning_inputs: Callable[..., JsonValue] = (
        _timeline_standalone_planning_input_population_primitive
    ),
    _project_application: Callable[..., JsonValue] = (
        _timeline_standalone_application_primitive
    ),
    _project_diagnostic: Callable[..., JsonValue] = (
        _timeline_diagnostic_primitive
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _value_root: Callable[[bytes], str] = _timeline_value_map_root,
    _occurrence_root: Callable[[bytes], str] = (
        _timeline_occurrence_mapping_root
    ),
    _account_root: Callable[[bytes], str] = _timeline_output_account_root,
    _zero_only_history_account_root: Callable[[bytes], str] = (
        _timeline_output_account_zero_only_history_root
    ),
    _composition_history_account_root: Callable[[bytes], str] = (
        _timeline_output_account_composition_root
    ),
    _single_wave_composition_history_account_root: Callable[[bytes], str] = (
        _timeline_output_account_single_wave_composition_root
    ),
    _zero_wave_influence_composition_history_account_root: Callable[[bytes], str] = (
        _timeline_output_account_zero_wave_influence_composition_root
    ),
    _ordinary_history_composition_history_account_root: Callable[[bytes], str] = (
        _timeline_output_account_ordinary_history_composition_root
    ),
    _single_wave_sibling_source_negative_account_root: Callable[[bytes], str] = (
        _timeline_output_account_single_wave_sibling_source_negative_root
    ),
    _zero_wave_influence_population_account_root: Callable[[bytes], str] = (
        _timeline_output_account_zero_wave_influence_population_root
    ),
    _serving_schema: str = _TIMELINE_FROZEN_SERVING_VALUE_MAP_SCHEMA,
    _produced_schema: str = _TIMELINE_FROZEN_PRODUCED_OUTPUT_SCHEMA,
    _transformation_schema: str = _TIMELINE_FROZEN_TRANSFORMATION_SCHEMA,
    _writer_schema: str = _TIMELINE_FROZEN_WRITER_RECEIPT_SCHEMA,
    _reconciliation_schema: str = _TIMELINE_FROZEN_RECONCILIATION_SCHEMA,
    _planning_input_schema: str = (
        _TIMELINE_FROZEN_STANDALONE_PLANNING_INPUT_SCHEMA
    ),
    _application_schema: str = _TIMELINE_FROZEN_APPLICATION_SCHEMA,
    _residual_schema: str = _TIMELINE_FROZEN_RESIDUAL_SCHEMA,
    _coverage_schema: str = _TIMELINE_FROZEN_COVERAGE_SCHEMA,
    _production_account_schema: str = _PRODUCTION_JOIN_SCHEMA,
    _value_schema: str = TIMELINE_VALUE_MAP_ROOT_SCHEMA,
    _value_profile: str = TIMELINE_VALUE_MAP_ROOT_PROFILE,
    _occurrence_schema: str = TIMELINE_OCCURRENCE_MAPPING_ROOT_SCHEMA,
    _occurrence_profile: str = TIMELINE_OCCURRENCE_MAPPING_ROOT_PROFILE,
    _account_schema: str = TIMELINE_OUTPUT_ACCOUNT_ROOT_SCHEMA,
    _account_profile: str = TIMELINE_OUTPUT_ACCOUNT_ROOT_PROFILE,
    _zero_only_history_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_SCHEMA
    ),
    _zero_only_history_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_ONLY_HISTORY_ROOT_PROFILE
    ),
    _checked_history_input_zero_only_schema: str = (
        TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ZERO_ONLY_FROZEN_SCHEMA
    ),
    _checked_history_zero_output_receipts_schema: str = (
        TIMELINE_CHECKED_HISTORY_ZERO_OUTPUT_RECEIPTS_SCHEMA
    ),
    _composition_history_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_SCHEMA
    ),
    _composition_history_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_COMPOSITION_ROOT_PROFILE
    ),
    _single_wave_composition_history_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_SCHEMA
    ),
    _single_wave_composition_history_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_COMPOSITION_ROOT_PROFILE
    ),
    _zero_wave_influence_composition_history_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_SCHEMA
    ),
    _zero_wave_influence_composition_history_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_COMPOSITION_ROOT_PROFILE
    ),
    _zero_wave_influence_population_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_POPULATION_ROOT_SCHEMA
    ),
    _zero_wave_influence_population_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_ZERO_WAVE_INFLUENCE_POPULATION_ROOT_PROFILE
    ),
    _ordinary_history_composition_history_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_SCHEMA
    ),
    _ordinary_history_composition_history_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_ORDINARY_HISTORY_COMPOSITION_ROOT_PROFILE
    ),
    _single_wave_sibling_source_negative_account_schema: str = (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_ROOT_SCHEMA
    ),
    _single_wave_sibling_source_negative_account_profile: str = (
        TIMELINE_OUTPUT_ACCOUNT_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_ROOT_PROFILE
    ),
    _zero_wave_retained_influence_schema: str = (
        TIMELINE_CHECKED_HISTORY_ZERO_WAVE_RETAINED_INFLUENCE_SCHEMA
    ),
    _zero_wave_retained_influence_account_schema: str = (
        TIMELINE_CHECKED_HISTORY_ZERO_WAVE_RETAINED_INFLUENCE_ACCOUNT_SCHEMA
    ),
    _zero_wave_retained_influence_population_schema: str = (
        TIMELINE_CHECKED_HISTORY_ZERO_WAVE_RETAINED_INFLUENCE_POPULATION_SCHEMA
    ),
    _single_wave_sibling_source_negative_schema: str = (
        TIMELINE_CHECKED_HISTORY_SINGLE_WAVE_SIBLING_SOURCE_NEGATIVE_SCHEMA
    ),
) -> TimelineFrozenOutputProduct:
    """Detach the finished map and complete account into canonical bytes."""

    if type(declared_population) is not TimelineDeclaredProducerPopulation:
        raise TypeError("declared_population must be exact")
    if type(produced_population) is not TimelineProducedVersionPopulation:
        raise TypeError("produced_population must be exact")
    if type(join_populations) is not TimelineProducedVersionJoinPopulations:
        raise TypeError("join_populations must be exact")
    if type(standalone_event_applications) is not tuple:
        raise TypeError("standalone_event_applications must be an exact tuple")
    if type(transformation_receipts) is not tuple:
        raise TypeError("transformation_receipts must be an exact tuple")
    _validate_map(timelines)

    composition_history_profile = (
        contribution_history_composition_projection is not None
    )
    single_wave_composition_history_profile = False
    single_wave_sibling_source_negative_profile = False
    zero_wave_influence_composition_history_profile = False
    zero_wave_influence_population_profile = False
    ordinary_history_composition_history_profile = False
    projection_waves: list[JsonValue] | None = None
    if composition_history_profile:
        if type(contribution_history_composition_projection) is not dict:
            raise TypeError("history composition projection must be an exact dict")
        if (
            contribution_history_composition_projection.get('schema')
            == 'timeline.ordinary_history_composition_output.v1'
        ):
            ordinary_history_composition_history_profile = True
            composition_history_profile = False
        elif contribution_history_composition_projection.get("waves") is not None:
            projection_waves = contribution_history_composition_projection.get("waves")
            if type(projection_waves) is not list:
                raise TypeError("composition output waves must be an exact list")
        if not ordinary_history_composition_history_profile and projection_waves is not None and not projection_waves:
            retained_influence = contribution_history_composition_projection.get(
                "retained_unresolved_influence"
            )
            retained_influences = contribution_history_composition_projection.get(
                "retained_unresolved_influences"
            )
            if retained_influence is not None:
                _validate_zero_wave_retained_influence_wire(
                    retained_influence,
                    path="retained_unresolved_influence",
                    schema=_zero_wave_retained_influence_schema,
                )
                zero_wave_influence_composition_history_profile = True
            elif retained_influences is not None:
                if type(retained_influences) is not dict:
                    raise ValueError(
                        "zero-wave influence population must be an exact object"
                    )
                population_fields = frozenset(
                    {
                        "schema",
                        "population_root",
                        "union_influence_account_root",
                        "rows",
                    }
                )
                if frozenset(retained_influences) != population_fields:
                    raise ValueError(
                        "zero-wave influence population fields are incomplete"
                    )
                if (
                    retained_influences["schema"]
                    != _zero_wave_retained_influence_population_schema
                ):
                    raise ValueError(
                        "zero-wave influence population schema is incorrect"
                    )
                if type(retained_influences["population_root"]) is not str:
                    raise ValueError(
                        "zero-wave influence population root is incorrect"
                    )
                if (
                    type(retained_influences["union_influence_account_root"])
                    is not str
                ):
                    raise ValueError(
                        "zero-wave influence union account root is incorrect"
                    )
                population_rows = retained_influences["rows"]
                if type(population_rows) is not list or len(population_rows) < 2:
                    raise ValueError(
                        "zero-wave influence population requires at least two rows"
                    )
                for index, raw_row in enumerate(population_rows):
                    row_path = f"retained_unresolved_influences.rows[{index}]"
                    if not isinstance(raw_row, dict) or type(raw_row) is not dict:
                        raise ValueError(f"{row_path} must be an exact object")
                    wire_row = raw_row
                    if frozenset(wire_row) != frozenset(
                        {
                            "schema",
                            "source_work_id",
                            "source_slot_order",
                            "account_row_root",
                            "retained_unresolved_influence",
                        }
                    ):
                        raise ValueError(f"{row_path} fields are incomplete")
                    if (
                        wire_row["schema"]
                        != _zero_wave_retained_influence_account_schema
                    ):
                        raise ValueError(f"{row_path}.schema is incorrect")
                    if (
                        type(wire_row["source_work_id"]) is not str
                        or not wire_row["source_work_id"]
                    ):
                        raise ValueError(f"{row_path}.source_work_id is incorrect")
                    if (
                        type(wire_row["source_slot_order"]) is not int
                        or wire_row["source_slot_order"] < 0
                    ):
                        raise ValueError(f"{row_path}.source_slot_order is incorrect")
                    if type(wire_row["account_row_root"]) is not str:
                        raise ValueError(f"{row_path}.account_row_root is incorrect")
                    _validate_zero_wave_retained_influence_wire(
                        wire_row["retained_unresolved_influence"],
                        path=f"{row_path}.retained_unresolved_influence",
                        schema=_zero_wave_retained_influence_schema,
                    )
                zero_wave_influence_population_profile = True
            else:
                raise ValueError(
                    "zero-wave influence composition requires retained unresolved influence"
                )
        elif not ordinary_history_composition_history_profile:
            if projection_waves is None or type(projection_waves) is not list:
                raise TypeError("composition output waves must be an exact list")
            sibling_source_negative = (
                contribution_history_composition_projection.get(
                    "sibling_source_negative"
                )
            )
            if sibling_source_negative is not None:
                if (
                    type(sibling_source_negative) is not dict
                    or len(projection_waves) != 1
                ):
                    raise ValueError(
                        "single-wave sibling source-negative composition requires "
                        "exactly one wave and an exact sibling object"
                    )
                if (
                    "retained_unresolved_influence"
                    in contribution_history_composition_projection
                ):
                    raise ValueError(
                        "single-wave sibling source-negative composition refuses "
                        "zero-wave retained influence"
                    )
                sibling_fields = frozenset(sibling_source_negative)
                if sibling_fields != frozenset(
                    {
                        "schema",
                        "source_work_id",
                        "source_slot_order",
                        "retained_unresolved_influence",
                    }
                ):
                    raise ValueError(
                        "single-wave sibling source-negative fields are incomplete"
                    )
                if (
                    sibling_source_negative.get("schema")
                    != _single_wave_sibling_source_negative_schema
                ):
                    raise ValueError(
                        "single-wave sibling source-negative schema is incorrect"
                    )
                source_work_id = sibling_source_negative.get("source_work_id")
                source_slot_order = sibling_source_negative.get("source_slot_order")
                if type(source_work_id) is not str or not source_work_id:
                    raise ValueError(
                        "single-wave sibling source-negative requires its source work"
                    )
                if type(source_slot_order) is not int or source_slot_order < 0:
                    raise ValueError(
                        "single-wave sibling source-negative requires its source slot order"
                    )
                nested_influence = sibling_source_negative.get(
                    "retained_unresolved_influence"
                )
                if type(nested_influence) is not dict:
                    raise ValueError(
                        "single-wave sibling source-negative requires retained influence"
                    )
                if frozenset(nested_influence) != frozenset(
                    {
                        "schema",
                        "influence_account_root",
                        "influence_count",
                        "unresolved_terminals",
                        "source_history_input_account_root",
                        "profile_id",
                        "affecting_work_id",
                        "source_account_roots_root",
                        "source_compilation_provenance_root",
                    }
                ):
                    raise ValueError(
                        "single-wave sibling source-negative influence fields are incomplete"
                    )
                if nested_influence.get("schema") != _zero_wave_retained_influence_schema:
                    raise ValueError(
                        "single-wave sibling source-negative influence schema is incorrect"
                    )
                if nested_influence.get("source_account_roots_root") is not None:
                    raise ValueError(
                        "single-wave sibling source-negative refuses checked-stage "
                        "source account roots"
                    )
                if type(nested_influence.get("source_compilation_provenance_root")) is not str:
                    raise ValueError(
                        "single-wave sibling source-negative requires compilation provenance"
                    )
                if nested_influence.get("affecting_work_id") != source_work_id:
                    raise ValueError(
                        "single-wave sibling source-negative affecting work differs "
                        "from its source slot"
                    )
                nested_count = nested_influence.get("influence_count")
                nested_terminals = nested_influence.get("unresolved_terminals")
                if (
                    type(nested_count) is not int
                    or nested_count < 1
                    or type(nested_terminals) is not list
                    or len(nested_terminals) != nested_count
                ):
                    raise ValueError(
                        "single-wave sibling source-negative requires positive "
                        "retained unresolved influence"
                    )
                single_wave_sibling_source_negative_profile = True
            else:
                single_wave_composition_history_profile = len(projection_waves) == 1
    zero_only_history_profile = (
        not declared_population.committed_contribution
        and contribution_history_input_projection is not None
    )
    if composition_history_profile and (
        contribution_history_input_projection is not None
        or contribution_history_composition_expectation is None
    ):
        raise ValueError(
            "composition history output requires only its retained prewrite projection"
        )
    account_schema = (
        _ordinary_history_composition_history_account_schema
        if ordinary_history_composition_history_profile
        else _single_wave_sibling_source_negative_account_schema
        if single_wave_sibling_source_negative_profile
        else _zero_wave_influence_population_account_schema
        if zero_wave_influence_population_profile
        else _zero_wave_influence_composition_history_account_schema
        if zero_wave_influence_composition_history_profile
        else _single_wave_composition_history_account_schema
        if single_wave_composition_history_profile
        else _composition_history_account_schema
        if composition_history_profile
        else _zero_only_history_account_schema
        if zero_only_history_profile
        else _account_schema
    )
    account_profile = (
        _ordinary_history_composition_history_account_profile
        if ordinary_history_composition_history_profile
        else _single_wave_sibling_source_negative_account_profile
        if single_wave_sibling_source_negative_profile
        else _zero_wave_influence_population_account_profile
        if zero_wave_influence_population_profile
        else _zero_wave_influence_composition_history_account_profile
        if zero_wave_influence_composition_history_profile
        else _single_wave_composition_history_account_profile
        if single_wave_composition_history_profile
        else _composition_history_account_profile
        if composition_history_profile
        else _zero_only_history_account_profile
        if zero_only_history_profile
        else _account_profile
    )
    account_root = (
        _ordinary_history_composition_history_account_root
        if ordinary_history_composition_history_profile
        else _single_wave_sibling_source_negative_account_root
        if single_wave_sibling_source_negative_profile
        else _zero_wave_influence_population_account_root
        if zero_wave_influence_population_profile
        else _zero_wave_influence_composition_history_account_root
        if zero_wave_influence_composition_history_profile
        else _single_wave_composition_history_account_root
        if single_wave_composition_history_profile
        else _composition_history_account_root
        if composition_history_profile
        else _zero_only_history_account_root
        if zero_only_history_profile
        else _account_root
    )

    ordered_addresses = tuple(sorted(timelines, key=_address_key))
    if set(ordered_addresses) != set(slots):
        raise ValueError("timeline and placement address populations must match")
    value_rows: list[JsonValue] = []
    placement_rows: list[JsonValue] = []
    final_output_ids: set[str] = set()
    final_output_commitments: dict[str, str] = {}
    for address in ordered_addresses:
        timeline = timelines[address]
        address_slots = slots[address]
        if len(address_slots) != len(timeline.versions):
            raise ValueError("timeline versions and placement slots must align")
        version_commitments: list[str] = []
        for coordinate, (version, slot) in enumerate(
            zip(timeline.versions, address_slots, strict=True)
        ):
            version_commitment = _version_root(version)
            if slot.output_key.final_version_root != version_commitment:
                raise ValueError("placement slot carries a stale value commitment")
            if _version_root(slot.version) != version_commitment:
                raise ValueError("placement slot value does not match the serving map")
            output_occurrence_id = slot.output_key.key_root
            if output_occurrence_id in final_output_ids:
                raise ValueError("final placement output occurrence IDs must be unique")
            final_output_ids.add(output_occurrence_id)
            final_output_commitments[output_occurrence_id] = version_commitment
            version_commitments.append(version_commitment)
            placement_rows.append(
                {
                    "address": _project_address(address),
                    "coordinate": coordinate,
                    "output_occurrence_id": output_occurrence_id,
                    "final_version_commitment": version_commitment,
                }
            )
        value_rows.append(
            {
                "address": _project_address(address),
                "final_version_commitments": version_commitments,
            }
        )

    serving_value_map = _project_serving(timelines)
    if (
        type(serving_value_map) is not dict
        or "schema" not in serving_value_map
        or serving_value_map["schema"] != _serving_schema
    ):
        raise ValueError("serving primitive schema identity is incorrect")
    value_preimage = {
        "schema": _value_schema,
        "profile": _value_profile,
        "timelines": value_rows,
    }
    occurrence_preimage = {
        "schema": _occurrence_schema,
        "profile": _occurrence_profile,
        "placements": placement_rows,
    }
    serving_value_map_bytes = _canonical_bytes(serving_value_map)
    value_preimage_bytes = _canonical_bytes(value_preimage)
    occurrence_preimage_bytes = _canonical_bytes(occurrence_preimage)
    value_map_root = _value_root(value_preimage_bytes)
    occurrence_mapping_root = _occurrence_root(occurrence_preimage_bytes)

    declared_primitive = _project_declared(declared_population)
    planning_inputs_primitive = _project_planning_inputs(
        standalone_event_applications,
        declared_population=declared_population,
    )
    if (
        type(planning_inputs_primitive) is not dict
        or "schema" not in planning_inputs_primitive
        or planning_inputs_primitive["schema"] != _planning_input_schema
        or "planning_inputs" not in planning_inputs_primitive
        or type(planning_inputs_primitive["planning_inputs"]) is not list
    ):
        raise ValueError("standalone planning-input primitive is not canonical")
    standalone_planning_input_roots: dict[str, str] = {}
    planning_input_rows = planning_inputs_primitive["planning_inputs"]
    if type(planning_input_rows) is not list:
        raise TypeError("standalone planning-input rows must be an exact list")
    for planning_input in planning_input_rows:
        if type(planning_input) is not dict:
            raise TypeError("standalone planning input must be an exact object")
        if (
            "event_producer_root" not in planning_input
            or "planning_input_root" not in planning_input
        ):
            raise ValueError("standalone planning input omits its root join")
        event_producer_root = planning_input["event_producer_root"]
        planning_input_root = planning_input["planning_input_root"]
        if type(event_producer_root) is not str or type(planning_input_root) is not str:
            raise TypeError("standalone planning-input roots must be exact strings")
        if event_producer_root in standalone_planning_input_roots:
            raise ValueError("standalone planning inputs duplicate one event producer")
        standalone_planning_input_roots[event_producer_root] = planning_input_root
    production_join_rows = sorted(
        (
            _project_production_join(join)
            for join in join_populations.production_joins
        ),
        key=_canonical_bytes,
    )
    declared_writable_roots = {
        producer.producer_root
        for producer in declared_population.writable_members()
    }
    joined_producer_roots = {
        join.producer.producer_root
        for join in join_populations.production_joins
    }
    if declared_writable_roots != joined_producer_roots:
        raise ValueError("every declared writable producer must have one terminal")
    if len(production_join_rows) != len(declared_writable_roots):
        raise ValueError("declared producers and terminal joins must be bijective")
    production_joins_primitive = {
        "schema": _production_account_schema + ".frozen_account.v1",
        "population_root": (
            join_populations.production_join_population_root
        ),
        "joins": production_join_rows,
        "enrichment_population_root": (
            join_populations.enrichment_join_population_root
        ),
        "enrichment_joins": sorted(
            (
                _project_enrichment_join(join)
                for join in join_populations.enrichment_joins
            ),
            key=_canonical_bytes,
        ),
    }

    ledger_rows = sorted(
        (_project_output(row) for row in produced_population.rows),
        key=_canonical_bytes,
    )
    output_commitments = dict(final_output_commitments)
    successor_by_predecessor: dict[str, str] = {}

    def record_output(output_id: str, version_commitment: str) -> None:
        if output_id in output_commitments:
            if output_commitments[output_id] != version_commitment:
                raise ValueError(
                    "one output occurrence ID carries conflicting value commitments"
                )
            return
        output_commitments[output_id] = version_commitment

    for row in produced_population.rows:
        record_output(row.output_key.key_root, _version_root(row.final_version))
    for receipt in transformation_receipts:
        transformation = receipt.transformation
        if type(transformation) is TimelineOriginInstallationTransformation:
            for output in transformation.preimage.outputs:
                record_output(
                    output.output_occurrence_id,
                    output.version_commitment,
                )
            record_output(
                transformation.successor_output_occurrence_id,
                transformation.successor_version_commitment,
            )
        elif isinstance(
            transformation,
            (
                TimelineSuccessorReplacementTransformation,
                TimelineSuccessorEnrichmentTransformation,
            ),
        ):
            record_output(
                transformation.predecessor_output_occurrence_id,
                transformation.predecessor_version_commitment,
            )
            record_output(
                transformation.successor_output_occurrence_id,
                transformation.successor_version_commitment,
            )
            predecessor_id = transformation.predecessor_output_occurrence_id
            successor_id = transformation.successor_output_occurrence_id
            if (
                predecessor_id in successor_by_predecessor
                and successor_by_predecessor[predecessor_id] != successor_id
            ):
                raise ValueError("one output occurrence has conflicting successors")
            successor_by_predecessor[predecessor_id] = successor_id
        elif type(transformation) is TimelineChronologicalResealingTransformation:
            for output_id, commitment in zip(
                transformation.after_output_occurrence_ids,
                transformation.after_version_commitments,
                strict=True,
            ):
                record_output(output_id, commitment)
        else:
            raise TypeError("writer receipt contains an unsupported transformation")

    output_terminal_rows: list[JsonValue] = []
    final_terminal_ids: set[str] = set()
    for output_id in sorted(output_commitments):
        if output_id in final_output_ids:
            disposition: JsonValue = {"kind": "final_map_member"}
            final_terminal_ids.add(output_id)
        elif output_id in successor_by_predecessor:
            disposition = {
                "kind": "superseded_by",
                "successor_output_occurrence_id": (
                    successor_by_predecessor[output_id]
                ),
            }
        else:
            raise ValueError("a non-final output occurrence lacks a terminal receipt")
        output_terminal_rows.append(
            {
                "output_occurrence_id": output_id,
                "version_commitment": output_commitments[output_id],
                "terminal_disposition": disposition,
            }
        )
    if final_terminal_ids != final_output_ids:
        raise ValueError("final-map placements and terminal outputs must be bijective")

    produced_outputs_primitive = {
        "schema": _produced_schema,
        "population_root": produced_population.population_root,
        "rows": ledger_rows,
        "output_occurrence_terminals": output_terminal_rows,
    }
    transformation_rows = sorted(
        (
            _project_transformation(
                receipt.transformation,
                standalone_planning_input_roots=(
                    standalone_planning_input_roots
                ),
            )
            for receipt in transformation_receipts
        ),
        key=_canonical_bytes,
    )
    transformations_primitive = {
        "schema": _transformation_schema,
        "transformations": transformation_rows,
    }
    writer_rows = sorted(
        (
            _project_writer_receipt(
                receipt,
                standalone_planning_input_roots=(
                    standalone_planning_input_roots
                ),
            )
            for receipt in transformation_receipts
        ),
        key=_canonical_bytes,
    )
    writer_receipts_primitive = {
        "schema": _writer_schema,
        "receipts": writer_rows,
    }
    reconciliation_rows = sorted(
        (
            _project_reconciliation(receipt)
            for receipt in join_populations.reconciliation_receipts
        ),
        key=_canonical_bytes,
    )
    reconciliation_primitive = {
        "schema": _reconciliation_schema,
        "population_root": (
            join_populations.reconciliation_receipt_population_root
        ),
        "receipts": reconciliation_rows,
    }
    if len(reconciliation_rows) != len(placement_rows):
        raise ValueError("map placements and reconciliation receipts must be bijective")
    application_rows = sorted(
        (
            _project_application(
                application,
                standalone_planning_input_roots=(
                    standalone_planning_input_roots
                ),
            )
            for application in standalone_event_applications
        ),
        key=_canonical_bytes,
    )
    applications_primitive = {
        "schema": _application_schema,
        "terminals": application_rows,
    }
    residual_rows = sorted(
        (
            _project_diagnostic(diagnostic)
            for application in standalone_event_applications
            for diagnostic in application.planning_outcome.diagnostics
        ),
        key=_canonical_bytes,
    )
    residuals_primitive = {
        "schema": _residual_schema,
        "findings": residual_rows,
    }
    zero_output_count = sum(
        join.output_count == 0 for join in join_populations.production_joins
    )
    nonzero_output_count = len(join_populations.production_joins) - zero_output_count
    coverage_primitive = {
        "schema": _coverage_schema,
        "declared_partition_counts": {
            "base": len(declared_population.base),
            "operation": len(declared_population.operation),
            "temporal_event": len(declared_population.temporal_event),
            "migration": len(declared_population.migration),
            "committed_contribution": len(
                declared_population.committed_contribution
            ),
        },
        "declared_writable_producer_count": len(declared_writable_roots),
        "producer_terminal_count": len(production_join_rows),
        "zero_output_producer_terminal_count": zero_output_count,
        "nonzero_output_producer_terminal_count": nonzero_output_count,
        "produced_ledger_row_count": len(ledger_rows),
        "final_map_occurrence_count": len(placement_rows),
        "output_occurrence_terminal_count": len(output_terminal_rows),
        "transformation_count": len(transformation_rows),
        "writer_receipt_count": len(writer_rows),
        "reconciliation_receipt_count": len(reconciliation_rows),
        "standalone_event_terminal_count": len(application_rows),
        "residual_finding_count": len(residual_rows),
    }
    account_preimage = {
        "schema": account_schema,
        "profile": account_profile,
        "value_map_root": value_map_root,
        "occurrence_mapping_root": occurrence_mapping_root,
        "declared_population": declared_primitive,
        "production_joins": production_joins_primitive,
        "produced_outputs": produced_outputs_primitive,
        "transformations": transformations_primitive,
        "writer_coordinate_receipts": writer_receipts_primitive,
        "reconciliation_receipts": reconciliation_primitive,
        "standalone_planning_inputs": planning_inputs_primitive,
        "standalone_event_terminals": applications_primitive,
        "residual_commitments": residuals_primitive,
        "coverage": coverage_primitive,
    }
    history_expectation_bytes: bytes | None = None
    history_composition_expectation_bytes: bytes | None = None
    ordinary_history_composition_expectation_bytes: bytes | None = None
    if ordinary_history_composition_history_profile:
        if type(contribution_history_composition_projection) is not dict:
            raise TypeError("history composition projection must be an exact dict")
        ordinary_history_composition_expectation_bytes = _canonical_bytes(
            contribution_history_composition_projection
        )
        if (
            ordinary_history_composition_expectation_bytes
            != contribution_history_composition_expectation
        ):
            raise ValueError(
                "finished ordinary composition projection differs from the "
                "retained prewrite expectation"
            )
        account_preimage["ordinary_history_composition"] = (
            contribution_history_composition_projection
        )
        account_preimage["ordinary_history_composition_expectation_root"] = (
            _identity_hash(contribution_history_composition_projection)
        )
    elif composition_history_profile:
        if type(contribution_history_composition_projection) is not dict:
            raise TypeError("history composition projection must be an exact dict")
        if type(contribution_zero_output_receipts) is not tuple or contribution_zero_output_receipts:
            raise ValueError(
                "composition history receipts must remain nested by checked wave"
            )
        history_composition_expectation_bytes = _canonical_bytes(
            contribution_history_composition_projection
        )
        if history_composition_expectation_bytes != contribution_history_composition_expectation:
            raise ValueError(
                "finished composition projection differs from the retained prewrite expectation"
            )
        account_preimage["checked_transition_history_composition"] = (
            contribution_history_composition_projection
        )
        account_preimage["checked_history_composition_expectation_root"] = (
            _identity_hash(contribution_history_composition_projection)
        )
    if declared_population.committed_contribution:
        from lawvm.core.timeline_results import contribution_index_items

        account_preimage["contribution_version_index"] = {
            "schema": "timeline.contribution_version_index.internal.v1",
            "index_items": [
                {
                    "schema": (
                        "timeline.committed_contribution_version_index_item.internal.v1"
                    ),
                    "origin_root": item.origin_root,
                    "producer_root": item.producer_root,
                    "output_key_root": item.output_key_root,
                    "address_path": [
                        [kind, label] for kind, label in item.address.path
                    ],
                    "population_coordinate": item.population_coordinate,
                    "version_root": item.version_root,
                    "snapshot_ownership": item.snapshot_ownership,
                    "placement_row_root": item.placement_row_root,
                    "item_root": item.item_root,
                }
                for item in contribution_index_items(produced_population.rows)
            ],
        }
    if contribution_history_input_projection is not None:
        from lawvm.core.timeline_results import (
            TimelineCommittedContributionZeroOutputReceipt,
        )

        # Project private W1-3/W1-4 account sections here rather than calling
        # the results.py *projection helpers: those helpers sit past the
        # occurrence-import waist, so they cannot be Step-3 closed captures,
        # and excluded helpers may not be invoked from this closed freezer.
        if type(contribution_zero_output_receipts) is not tuple:
            raise TypeError(
                "contribution_zero_output_receipts must be an exact tuple"
            )
        typed_receipts: list[
            TimelineCommittedContributionZeroOutputReceipt
        ] = []
        for receipt in contribution_zero_output_receipts:
            if type(receipt) is not TimelineCommittedContributionZeroOutputReceipt:
                raise TypeError(
                    "contribution_zero_output_receipts must contain exact receipts"
                )
            typed_receipts.append(receipt)
        ordered_receipts = tuple(
            sorted(typed_receipts, key=lambda receipt: receipt.terminal_root)
        )
        if type(contribution_history_input_projection) is not dict:
            raise TypeError(
                "contribution history-input projection must be an exact dict"
            )
        history_schema = (
            _checked_history_input_zero_only_schema
            if zero_only_history_profile
            else "timeline.checked_transition_history_input.frozen.v4"
        )
        history_fields = frozenset(
            {
                "schema",
                "history_input_account_root",
                "profile_id",
                "affecting_work_id",
                "affected_work_id",
                "source_account_roots",
                "influence_account_root",
                "member_terminal_roots",
                "account_residual_terminal_roots",
                "contribution_occurrence_roots",
                "committed_terminals",
                "benign_terminals",
                "exclusion_terminals",
                "zero_output_terminals",
            }
        )
        if frozenset(contribution_history_input_projection) != history_fields:
            raise ValueError(
                "contribution history-input projection fields are not exact"
            )
        if contribution_history_input_projection["schema"] != history_schema:
            raise ValueError(
                "contribution history-input projection schema is incorrect"
            )
        history_occurrence_roots = contribution_history_input_projection[
            "contribution_occurrence_roots"
        ]
        history_committed = contribution_history_input_projection[
            "committed_terminals"
        ]
        history_benign = contribution_history_input_projection["benign_terminals"]
        history_exclusion = contribution_history_input_projection[
            "exclusion_terminals"
        ]
        history_zero_output = contribution_history_input_projection[
            "zero_output_terminals"
        ]
        history_member_roots = contribution_history_input_projection[
            "member_terminal_roots"
        ]
        history_residual_roots = contribution_history_input_projection[
            "account_residual_terminal_roots"
        ]
        history_source_roots = contribution_history_input_projection[
            "source_account_roots"
        ]
        if type(history_occurrence_roots) is not list:
            raise TypeError(
                "contribution history-input occurrence roots must be an exact list"
            )
        if type(history_committed) is not list:
            raise TypeError(
                "contribution history-input committed terminals must be an exact list"
            )
        if type(history_benign) is not list:
            raise TypeError(
                "contribution history-input benign terminals must be an exact list"
            )
        if type(history_exclusion) is not list:
            raise TypeError(
                "contribution history-input exclusion terminals must be an exact list"
            )
        if type(history_zero_output) is not list:
            raise TypeError(
                "contribution history-input zero-output terminals must be an exact list"
            )
        if type(history_member_roots) is not list:
            raise TypeError(
                "contribution history-input member terminal roots must be an exact list"
            )
        if type(history_residual_roots) is not list:
            raise TypeError(
                "contribution history-input residual terminal roots must be an exact list"
            )
        if type(history_source_roots) is not dict:
            raise TypeError(
                "contribution history-input source-account roots must be an exact dict"
            )
        if zero_only_history_profile and (history_committed or history_occurrence_roots):
            raise ValueError(
                "zero-only checked-history profile refuses committed terminals"
            )
        account_preimage["checked_transition_history_input"] = {
            "schema": history_schema,
            "history_input_account_root": contribution_history_input_projection[
                "history_input_account_root"
            ],
            "profile_id": contribution_history_input_projection["profile_id"],
            "affecting_work_id": contribution_history_input_projection[
                "affecting_work_id"
            ],
            "affected_work_id": contribution_history_input_projection[
                "affected_work_id"
            ],
            "source_account_roots": dict(history_source_roots),
            "influence_account_root": contribution_history_input_projection[
                "influence_account_root"
            ],
            "member_terminal_roots": list(history_member_roots),
            "account_residual_terminal_roots": list(history_residual_roots),
            "contribution_occurrence_roots": list(history_occurrence_roots),
            "committed_terminals": list(history_committed),
            "benign_terminals": list(history_benign),
            "exclusion_terminals": list(history_exclusion),
            "zero_output_terminals": list(history_zero_output),
        }
        if zero_only_history_profile:
            history_expectation_bytes = _canonical_bytes(
                contribution_history_input_projection
            )
            if (
                _canonical_bytes(
                    account_preimage["checked_transition_history_input"]
                )
                != history_expectation_bytes
            ):
                raise ValueError(
                    "zero-only checked-history projection differs from its product-carried projection"
                )
            account_preimage["checked_history_input_expectation_root"] = (
                _identity_hash(contribution_history_input_projection)
            )
        zero_output_schema = (
            _checked_history_zero_output_receipts_schema
            if zero_only_history_profile
            else "timeline.contribution_zero_output_receipts.internal.v1"
        )
        receipt_schema = (
            "timeline.committed_contribution_zero_output_receipt.internal.v1"
        )
        zero_output_relation = {
            "schema": zero_output_schema,
            "terminals": [
                {
                    "terminal_root": receipt.terminal_root,
                    "source_terminal_kind": receipt.source_terminal_kind.value,
                    "species": receipt.species,
                }
                for receipt in ordered_receipts
            ],
            "receipts": [
                {
                    "schema": receipt_schema,
                    "terminal_root": receipt.terminal_root,
                    "source_terminal_kind": receipt.source_terminal_kind.value,
                    "species": receipt.species,
                    "influence_count": receipt.influence_count,
                    "receipt_root": receipt.receipt_root,
                }
                for receipt in ordered_receipts
            ],
            "influence_count": sum(
                receipt.influence_count for receipt in ordered_receipts
            ),
        }
        zero_output_key = (
            "checked_history_zero_output_receipts"
            if zero_only_history_profile
            else "contribution_zero_output_receipts"
        )
        account_preimage[zero_output_key] = zero_output_relation
    account_preimage_bytes = _canonical_bytes(account_preimage)
    output_account_root = account_root(account_preimage_bytes)
    inventory = TimelineOutputRootInventory(
        value_map=TimelineOutputRootInventoryEntry(
            domain=TimelineOutputRootDomain.VALUE_MAP,
            schema=_value_schema,
            profile=_value_profile,
            canonical_preimage=value_preimage_bytes,
            baseline_root=value_map_root,
        ),
        occurrence_mapping=TimelineOutputRootInventoryEntry(
            domain=TimelineOutputRootDomain.OCCURRENCE_MAPPING,
            schema=_occurrence_schema,
            profile=_occurrence_profile,
            canonical_preimage=occurrence_preimage_bytes,
            baseline_root=occurrence_mapping_root,
        ),
        output_account=TimelineOutputRootInventoryEntry(
            domain=TimelineOutputRootDomain.OUTPUT_ACCOUNT,
            schema=account_schema,
            profile=account_profile,
            canonical_preimage=account_preimage_bytes,
            baseline_root=output_account_root,
        ),
    )
    frozen_account = TimelineFrozenOutputAccount(
        declared_population=_canonical_bytes(declared_primitive),
        production_joins=_canonical_bytes(production_joins_primitive),
        produced_outputs=_canonical_bytes(produced_outputs_primitive),
        transformations=_canonical_bytes(transformations_primitive),
        writer_coordinate_receipts=_canonical_bytes(writer_receipts_primitive),
        reconciliation_receipts=_canonical_bytes(reconciliation_primitive),
        standalone_planning_inputs=_canonical_bytes(planning_inputs_primitive),
        standalone_event_terminals=_canonical_bytes(applications_primitive),
        residual_commitments=_canonical_bytes(residuals_primitive),
        coverage=_canonical_bytes(coverage_primitive),
        canonical_preimage=account_preimage_bytes,
        checked_history_input_expectation=history_expectation_bytes,
        checked_history_composition_expectation=(
            history_composition_expectation_bytes
        ),
        ordinary_history_composition_expectation=(
            ordinary_history_composition_expectation_bytes
        ),
    )
    return TimelineFrozenOutputProduct(
        serving_value_map_projection=serving_value_map_bytes,
        placement_relation_projection=occurrence_preimage_bytes,
        output_account=frozen_account,
        root_inventory=inventory,
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineMapWorkspaceFinishBundle:
    """One finished workspace's serving map, accounts and frozen product.

    Only :meth:`TimelineMapWorkspace.finish` constructs a bundle, and the
    constructor is not a receiving cut. It trusts an exact frozen product to
    have validated itself when it was built, so a product forged past its own
    constructor (``object.__new__``, attribute mutation) is not refused here.
    Receiving cuts call :meth:`require_frozen_consistency`, which recomputes
    the product, inventory and roots (see
    ``tests/test_timeline_finish_work_counts.py::
    test_bundle_receiving_cut_recomputes_a_product_its_constructor_trusted``).
    """

    timelines: Mapping[LegalAddress, ProvisionTimeline]
    produced_version_population: TimelineProducedVersionPopulation
    join_populations: TimelineProducedVersionJoinPopulations
    frozen_product: TimelineFrozenOutputProduct
    standalone_event_applications: tuple[StandaloneEventPlanApplied, ...] = ()
    transformation_receipts: tuple[TimelineTransformationWriterReceipt, ...] = ()

    def require_frozen_consistency(
        self,
        _require_consistency: Callable[
            [TimelineMapWorkspaceFinishBundle], None
        ] = _require_timeline_finish_bundle_frozen_consistency,
    ) -> None:
        """Re-run the serving-map/frozen-product equality on demand.

        A receiving cut recomputes every version root and carrier check; it
        never reads a workspace memo, even when called from a writer.
        """

        with _EnteredVersionRootScope(None):
            _require_consistency(self)

    def require_frozen_population_consistency(
        self,
        _require_consistency: Callable[[TimelineMapWorkspaceFinishBundle], None] = (
            _require_timeline_finish_frozen_population_consistency
        ),
    ) -> None:
        """Join typed producer/output/enrichment populations to frozen sections."""

        with _EnteredVersionRootScope(None):
            _require_consistency(self)

    def __post_init__(
        self,
        _require_consistency: Callable[
            ..., None
        ] = _require_timeline_finish_bundle_frozen_consistency,
        _constructed_product: Callable[[TimelineFrozenOutputProduct], None] = (
            _require_constructed_frozen_output_product
        ),
    ) -> None:
        # The exact frozen product validated itself when it was constructed;
        # receiving cuts call ``require_frozen_consistency`` for the full
        # recomputation.
        _require_consistency(self, _require_product=_constructed_product)
        if type(self.standalone_event_applications) is not tuple or any(
            type(application) is not StandaloneEventPlanApplied
            for application in self.standalone_event_applications
        ):
            raise TypeError(
                "standalone_event_applications must contain exact applied outcomes"
            )
        if type(self.transformation_receipts) is not tuple or any(
            type(receipt) is not TimelineTransformationWriterReceipt
            for receipt in self.transformation_receipts
        ):
            raise TypeError(
                "transformation_receipts must contain exact writer receipts"
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _TimelineProducedRowDraft:
    """Immutable construction-local row facts with their derived roots.

    A draft is shared, never copied: an enrichment publishes a successor draft,
    and finish detaches only the containers that hold drafts. The stored key,
    identity and row root are derived once in ``__post_init__`` from the same
    fields; the finished row carrier recomputes all three independently.

    Equality is the generated field equality, which compares whole versions.
    Nothing on the landing path compares drafts with ``==``; the workspace
    indexes them by ``id`` and the index totality check compares identity.
    """

    producer: (
        BaseVersionProducer
        | OperationVersionProducer
        | TemporalEventVersionProducer
        | CommittedContributionVersionProducer
    )
    output_role: TimelineProducedVersionOutputRole
    output_subject: TimelineProducedVersionOutputSubject
    address: LegalAddress
    initial_version: ProvisionVersion
    final_version: ProvisionVersion
    occurrence_handle: int
    enrichment_chain_root: str | None = None
    output_key: OutputKey = field(init=False)
    row_identity: str = field(init=False)
    row_root: str = field(init=False)

    # Derivation seams, captured at definition time. ``staticmethod`` keeps
    # each default unbound when ``dataclasses.replace`` reads it back off the
    # instance, so a successor re-derives key, identity and root from its own
    # fields.
    _compute_key: InitVar[Callable[..., OutputKey]] = staticmethod(
        _compute_output_key
    )
    _cross_check_key: InitVar[Callable[..., None]] = staticmethod(
        _validate_output_key_against_row_fields
    )
    _validate_version: InitVar[Callable[[ProvisionVersion], None]] = staticmethod(
        _validate_final_version_carrier
    )
    _compute_identity: InitVar[Callable[..., str]] = staticmethod(
        _compute_row_identity
    )
    _row_root: InitVar[Callable[..., str]] = staticmethod(_compute_row_root)

    def __post_init__(
        self,
        _compute_key: Callable[..., OutputKey],
        _cross_check_key: Callable[..., None],
        _validate_version: Callable[[ProvisionVersion], None],
        _compute_identity: Callable[..., str],
        _row_root: Callable[..., str],
    ) -> None:
        _validate_version(self.initial_version)
        _validate_version(self.final_version)
        output_key = _compute_key(
            producer=self.producer,
            output_role=self.output_role,
            output_subject=self.output_subject,
            address=self.address,
            final_version=self.final_version,
        )
        _cross_check_key(
            output_key=output_key,
            producer=self.producer,
            output_role=self.output_role,
            output_subject=self.output_subject,
            address=self.address,
            final_version=self.final_version,
        )
        row_identity = _compute_identity(output_key=output_key)
        row_root = _row_root(
            row_identity=row_identity,
            output_key=output_key,
            producer=self.producer,
            output_role=self.output_role,
            output_subject=self.output_subject,
            address=self.address,
            initial_version=self.initial_version,
            final_version=self.final_version,
            enrichment_chain_root=self.enrichment_chain_root,
        )
        object.__setattr__(self, "output_key", output_key)
        object.__setattr__(self, "row_identity", row_identity)
        object.__setattr__(self, "row_root", row_root)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _PreparedMapVersionLanding:
    """Fully validated map values prepared before a landing mutates state."""

    slot: _MapVersionSlot
    slots: tuple[_MapVersionSlot, ...]
    timeline: ProvisionTimeline


def _prepare_map_version_landing(
    *,
    address: LegalAddress,
    version: ProvisionVersion,
    output_key: OutputKey,
    handle: int,
    prior_slots: tuple[_MapVersionSlot, ...],
    replace_prior_slots: bool,
    _same_address: Callable[[LegalAddress, LegalAddress], bool] = (
        _same_identity_address
    ),
) -> _PreparedMapVersionLanding:
    if not _same_address(output_key.address, address):
        raise ValueError("map slot address does not match its OutputKey")
    slot = _MapVersionSlot(
        handle=handle,
        output_key=output_key,
        version=version,
    )
    slots = (slot,) if replace_prior_slots else (*prior_slots, slot)
    return _PreparedMapVersionLanding(
        slot=slot,
        slots=slots,
        timeline=ProvisionTimeline(
            address=address,
            versions=tuple(item.version for item in slots),
        ),
    )


def _production_join_with_base_row(
    last: TimelineVersionProductionJoin,
    *,
    row_identity: str,
    row_root: str,
    _join_root: Callable[..., str] = _production_join_root,
) -> TimelineVersionProductionJoin:
    return TimelineVersionProductionJoin(
        producer=last.producer,
        input_occurrence_root=last.input_occurrence_root,
        terminal_receipt_root=last.terminal_receipt_root,
        produced_row_identities=(row_identity,),
        produced_row_roots=(row_root,),
        enrichment_join_roots=last.enrichment_join_roots,
        output_count=1,
        enrichment_count=last.enrichment_count,
        join_root=_join_root(
            producer_root=last.producer.producer_root,
            input_occurrence_root=last.input_occurrence_root,
            terminal_receipt_root=last.terminal_receipt_root,
            produced_row_identities=(row_identity,),
            produced_row_roots=(row_root,),
            enrichment_join_roots=last.enrichment_join_roots,
        ),
    )


def _production_join_with_output_row(
    last: TimelineVersionProductionJoin,
    *,
    row_identity: str,
    row_root: str,
    _join_root: Callable[..., str] = _production_join_root,
) -> TimelineVersionProductionJoin:
    # The retained join is already in canonical identity order.
    identity_index = bisect.bisect_right(last.produced_row_identities, row_identity)
    produced_identities = (
        *last.produced_row_identities[:identity_index],
        row_identity,
        *last.produced_row_identities[identity_index:],
    )
    produced_roots = (
        *last.produced_row_roots[:identity_index],
        row_root,
        *last.produced_row_roots[identity_index:],
    )
    return TimelineVersionProductionJoin(
        producer=last.producer,
        input_occurrence_root=last.input_occurrence_root,
        terminal_receipt_root=last.terminal_receipt_root,
        produced_row_identities=produced_identities,
        produced_row_roots=produced_roots,
        enrichment_join_roots=last.enrichment_join_roots,
        output_count=last.output_count + 1,
        enrichment_count=last.enrichment_count,
        join_root=_join_root(
            producer_root=last.producer.producer_root,
            input_occurrence_root=last.input_occurrence_root,
            terminal_receipt_root=last.terminal_receipt_root,
            produced_row_identities=produced_identities,
            produced_row_roots=produced_roots,
            enrichment_join_roots=last.enrichment_join_roots,
        ),
    )


def _production_join_replacing_output_row(
    last: TimelineVersionProductionJoin,
    *,
    old_row_identity: str,
    old_row_root: str,
    new_row_identity: str,
    new_row_root: str,
    _join_root: Callable[..., str] = _production_join_root,
) -> TimelineVersionProductionJoin:
    produced_pairs = list(
        zip(
            last.produced_row_identities,
            last.produced_row_roots,
            strict=True,
        )
    )
    old_pair = (old_row_identity, old_row_root)
    if produced_pairs.count(old_pair) != 1:
        raise ValueError(
            "production join must contain the enriched row exactly once"
        )
    del produced_pairs[produced_pairs.index(old_pair)]
    identity_index = bisect.bisect_right(
        produced_pairs,
        new_row_identity,
        key=lambda pair: pair[0],
    )
    produced_pairs.insert(identity_index, (new_row_identity, new_row_root))
    produced_identities = tuple(identity for identity, _root in produced_pairs)
    produced_roots = tuple(root for _identity, root in produced_pairs)
    return TimelineVersionProductionJoin(
        producer=last.producer,
        input_occurrence_root=last.input_occurrence_root,
        terminal_receipt_root=last.terminal_receipt_root,
        produced_row_identities=produced_identities,
        produced_row_roots=produced_roots,
        enrichment_join_roots=last.enrichment_join_roots,
        output_count=last.output_count,
        enrichment_count=last.enrichment_count,
        join_root=_join_root(
            producer_root=last.producer.producer_root,
            input_occurrence_root=last.input_occurrence_root,
            terminal_receipt_root=last.terminal_receipt_root,
            produced_row_identities=produced_identities,
            produced_row_roots=produced_roots,
            enrichment_join_roots=last.enrichment_join_roots,
        ),
    )


def _production_join_with_enrichment(
    last: TimelineVersionProductionJoin,
    *,
    enrichment_join_root: str,
    _join_root: Callable[..., str] = _production_join_root,
) -> TimelineVersionProductionJoin:
    if type(last.producer) is not TemporalEventVersionProducer:
        raise ValueError(
            "enrichment can only charge a temporal-event production join"
        )
    enrichment_index = bisect.bisect_right(
        last.enrichment_join_roots,
        enrichment_join_root,
    )
    enrichment_roots = (
        *last.enrichment_join_roots[:enrichment_index],
        enrichment_join_root,
        *last.enrichment_join_roots[enrichment_index:],
    )
    return TimelineVersionProductionJoin(
        producer=last.producer,
        input_occurrence_root=last.input_occurrence_root,
        terminal_receipt_root=last.terminal_receipt_root,
        produced_row_identities=last.produced_row_identities,
        produced_row_roots=last.produced_row_roots,
        enrichment_join_roots=enrichment_roots,
        output_count=last.output_count,
        enrichment_count=last.enrichment_count + 1,
        join_root=_join_root(
            producer_root=last.producer.producer_root,
            input_occurrence_root=last.input_occurrence_root,
            terminal_receipt_root=last.terminal_receipt_root,
            produced_row_identities=last.produced_row_identities,
            produced_row_roots=last.produced_row_roots,
            enrichment_join_roots=enrichment_roots,
        ),
    )


def _canonical_enrichment_version_projection_key(
    version: ProvisionVersion,
    _project_version: Callable[[ProvisionVersion], JsonValue] = (
        _enrichment_provision_version_projection
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> bytes:
    """Return the complete enrichment comparison projection as bytes."""

    return _canonical_bytes(_project_version(version))


def _same_enrichment_version_projection(
    left: ProvisionVersion,
    right: ProvisionVersion,
    _version_key: Callable[[ProvisionVersion], bytes] = (
        _canonical_enrichment_version_projection_key
    ),
) -> bool:
    """Compare complete version carriers by their canonical projection."""

    return _version_key(left) == _version_key(right)


def _build_reconciliation_receipts(
    slots: Mapping[LegalAddress, Sequence[_MapVersionSlot]],
    population: TimelineProducedVersionPopulation,
    _same_output_key: Callable[[OutputKey, OutputKey], bool] = (
        _same_output_key_identity
    ),
    _same_address: Callable[[LegalAddress, LegalAddress], bool] = (
        _same_identity_address
    ),
    _version_root: Callable[[ProvisionVersion], str] = (
        _provision_version_root
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _receipt_schema: str = _RECONCILIATION_RECEIPT_SCHEMA,
) -> tuple[TimelineVersionReconciliationReceipt, ...]:
    row_by_output_key = {row.output_key.key_root: row for row in population.rows}
    if len(row_by_output_key) != len(population.rows):
        output_key_roots = [row.output_key.key_root for row in population.rows]
        duplicate_root = next(
            root for root in output_key_roots if output_key_roots.count(root) > 1
        )
        raise TimelineOutputKeyCollisionError(output_key_root=duplicate_root)
    receipts: list[TimelineVersionReconciliationReceipt] = []
    seen_output_keys: set[str] = set()
    for address, address_slots in slots.items():
        for slot in address_slots:
            output_key_root = slot.output_key.key_root
            if output_key_root in seen_output_keys:
                raise TimelineOutputKeyCollisionError(
                    output_key_root=output_key_root
                )
            seen_output_keys.add(output_key_root)
            row = row_by_output_key.get(output_key_root)
            if row is None:
                raise ValueError(
                    "final-map occurrence does not biject to exactly one produced row"
                )
            if not _same_output_key(
                row.output_key,
                slot.output_key,
            ) or not _same_address(row.address, address):
                raise ValueError(
                    "final-map occurrence does not biject to exactly one produced row"
                )
            final_root = _version_root(slot.version)
            if _version_root(row.final_version) != final_root:
                raise ValueError(
                    "final-map occurrence does not biject to exactly one produced row"
                )
            occurrence = FinalOutputOccurrence(
                address=address,
                output_key=slot.output_key,
                final_version_root=final_root,
            )
            receipts.append(
                TimelineVersionReconciliationReceipt(
                    map_occurrence=occurrence,
                    produced_row_identity=row.row_identity,
                    produced_row_root=row.row_root,
                    receipt_root=_identity_hash(
                        {
                            "schema": _receipt_schema,
                            "map_occurrence_root": occurrence.occurrence_root,
                            "produced_row_identity": row.row_identity,
                            "produced_row_root": row.row_root,
                        }
                    ),
                )
            )
    if len(receipts) != len(population.rows):
        raise ValueError("produced rows and map occurrences are not bijective")
    return tuple(sorted(receipts, key=lambda receipt: receipt.receipt_root))


def _require_workspace_production_join_totality(
    *,
    declared_population: TimelineDeclaredProducerPopulation,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    slots: Mapping[LegalAddress, Sequence[_MapVersionSlot]],
    row_drafts: Sequence[_TimelineProducedRowDraft],
    production_joins: Sequence[TimelineVersionProductionJoin],
    enrichment_joins: Sequence[TimelineVersionEnrichmentJoin],
    draft_by_output_key_root: Mapping[str, _TimelineProducedRowDraft],
    next_handle: int,
    handle_by_version_id: Mapping[int, tuple[int, ...]],
    join_index_by_producer_root: Mapping[str, int],
    _input_root: Callable[
        [
            BaseVersionProducer
            | OperationVersionProducer
            | TemporalEventVersionProducer
            | CommittedContributionVersionProducer
        ],
        str,
    ] = _production_join_input_root_from_producer,
    _terminal_root: Callable[
        [
            BaseVersionProducer
            | OperationVersionProducer
            | TemporalEventVersionProducer
            | CommittedContributionVersionProducer
        ],
        str,
    ] = _production_join_terminal_root_from_producer,
    _same_output_key: Callable[
        [OutputKey, OutputKey], bool
    ] = _same_output_key_identity,
) -> None:
    """Require exact final accounting for every declared writable producer.

    Each draft's row root was derived once from its immutable fields; the
    finished row carrier recomputes it independently.
    """

    if type(declared_population) is not TimelineDeclaredProducerPopulation:
        raise TypeError("declared producer population must be exact")
    declared = declared_population.writable_members()
    declared_by_root = {
        producer.producer_root: producer for producer in declared
    }
    declared_roots = tuple(producer.producer_root for producer in declared)
    if len(declared_by_root) != len(declared):
        raise ValueError("declared writable producer roots must be unique")
    if len(production_joins) != len(declared):
        raise ValueError(
            "declared writable producers require exactly one production join"
        )
    if (
        set(join_index_by_producer_root) != set(declared_roots)
        or len(set(join_index_by_producer_root.values())) != len(declared)
        or set(join_index_by_producer_root.values()) != set(range(len(declared)))
    ):
        raise ValueError(
            "production join index does not match declared writable producers"
        )

    if set(timelines) != set(slots):
        raise ValueError("timeline map and private slot population must align")
    observed_slots = tuple(
        slot for address_slots in slots.values() for slot in address_slots
    )
    if any(type(slot) is not _MapVersionSlot for slot in observed_slots):
        raise TypeError("private slot population must contain exact map slots")
    for address, timeline in timelines.items():
        address_slots = tuple(slots[address])
        if len(address_slots) != len(timeline.versions) or any(
            slot.version is not timeline.versions[coordinate]
            for coordinate, slot in enumerate(address_slots)
        ):
            raise ValueError(
                "timeline map versions must retain exact private slot predecessors"
            )
    slot_handles = tuple(slot.handle for slot in observed_slots)
    if len(slot_handles) != len(set(slot_handles)):
        raise ValueError("private map occurrence handles must be unique")
    expected_handle_lists: dict[int, list[int]] = {}
    for slot in observed_slots:
        version_id = id(slot.version)
        if version_id not in expected_handle_lists:
            expected_handle_lists[version_id] = []
        expected_handle_lists[version_id].append(slot.handle)
    expected_handle_index = {
        version_id: tuple(sorted(handles))
        for version_id, handles in expected_handle_lists.items()
    }
    if dict(handle_by_version_id) != expected_handle_index:
        raise ValueError("active version handle index is stale")
    if type(next_handle) is not int or next_handle < 0 or (
        slot_handles and next_handle <= max(slot_handles)
    ):
        raise ValueError("next private map occurrence handle is stale")

    if any(type(draft) is not _TimelineProducedRowDraft for draft in row_drafts):
        raise TypeError("workspace row drafts must contain exact private drafts")
    draft_roots = tuple(draft.output_key.key_root for draft in row_drafts)
    if len(draft_roots) != len(set(draft_roots)):
        raise TimelineOutputKeyCollisionError(
            output_key_root=next(
                root for root in draft_roots if draft_roots.count(root) > 1
            )
        )
    expected_draft_index = {
        draft.output_key.key_root: draft for draft in row_drafts
    }
    if len(draft_by_output_key_root) != len(expected_draft_index) or any(
        draft_by_output_key_root.get(key_root) is not draft
        for key_root, draft in expected_draft_index.items()
    ):
        raise ValueError("workspace output-key draft index is stale")
    drafts_by_handle = {
        draft.occurrence_handle: draft for draft in row_drafts
    }
    if len(drafts_by_handle) != len(row_drafts):
        raise ValueError("workspace row drafts must have unique occurrence handles")
    if set(drafts_by_handle) != set(slot_handles):
        raise ValueError("workspace rows and map occurrences must be bijective")
    for slot in observed_slots:
        draft = drafts_by_handle[slot.handle]
        if (
            not _same_output_key(draft.output_key, slot.output_key)
            or draft.final_version is not slot.version
        ):
            raise ValueError(
                "workspace row does not match its exact active map occurrence"
            )
    drafts_by_producer_root: dict[str, list[_TimelineProducedRowDraft]] = {
        root: [] for root in declared_by_root
    }
    for draft in row_drafts:
        producer_root = draft.producer.producer_root
        if (
            producer_root not in declared_by_root
            or declared_by_root[producer_root] != draft.producer
        ):
            raise ValueError(
                "workspace row producer is outside the declared population"
            )
        drafts_by_producer_root[producer_root].append(draft)

    enrichment_roots = tuple(
        enrichment.enrichment_join_root for enrichment in enrichment_joins
    )
    if len(enrichment_roots) != len(set(enrichment_roots)):
        raise ValueError("workspace enrichment joins must be unique")
    enrichment_roots_by_event_root: dict[str, list[str]] = {
        root: [] for root in declared_by_root
    }
    for enrichment in enrichment_joins:
        if type(enrichment) is not TimelineVersionEnrichmentJoin:
            raise TypeError("workspace enrichment joins must be exact")
        event_root = enrichment.temporal_event_producer_root
        creator_root = enrichment.creator_producer_root
        if (
            event_root not in declared_by_root
            or type(declared_by_root[event_root])
            is not TemporalEventVersionProducer
        ):
            raise ValueError(
                "workspace enrichment producer is outside the declared event "
                "population"
            )
        if creator_root not in declared_by_root:
            raise ValueError(
                "workspace enrichment creator is outside the declared population"
            )
        enrichment_roots_by_event_root[event_root].append(
            enrichment.enrichment_join_root
        )

    for producer in declared:
        producer_root = producer.producer_root
        join_index = join_index_by_producer_root[producer_root]
        join = production_joins[join_index]
        if (
            type(join) is not TimelineVersionProductionJoin
            or join.producer != producer
            or join.producer.producer_root != producer_root
        ):
            raise ValueError(
                "production join does not match its exact declared producer"
            )
        if (
            join.input_occurrence_root != _input_root(producer)
            or join.terminal_receipt_root != _terminal_root(producer)
        ):
            raise ValueError(
                "production join predecessor roots do not match its producer"
            )
        produced_pairs = tuple(
            sorted(
                (
                    (draft.row_identity, draft.row_root)
                    for draft in drafts_by_producer_root[producer_root]
                ),
                key=lambda pair: pair[0],
            )
        )
        if (
            join.produced_row_identities
            != tuple(identity for identity, _root in produced_pairs)
            or join.produced_row_roots
            != tuple(root for _identity, root in produced_pairs)
            or join.output_count != len(produced_pairs)
        ):
            raise ValueError(
                "production join output account does not match workspace rows"
            )
        producer_enrichment_roots = tuple(
            sorted(enrichment_roots_by_event_root[producer_root])
        )
        if (
            join.enrichment_join_roots != producer_enrichment_roots
            or join.enrichment_count != len(producer_enrichment_roots)
        ):
            raise ValueError(
                "production join enrichment account does not match workspace "
                "enrichments"
            )


_MAP_WIDTH = 32
_MAP_MASK = 31
_MK = TypeVar("_MK")
_MV = TypeVar("_MV")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _PVecLeaf[T]:
    values: tuple[T, ...]


type _PVecNode[T] = _PVecLeaf[T] | tuple[_PVecNode[T], ...]


@final
class _PVec[T]:
    """Persistent order vector with distinct payload leaves and tuple branches."""

    __slots__ = ("count", "shift", "root", "tail")

    def __init__(self, count: int = 0, shift: int = 5, root: _PVecNode[T] = (), tail: tuple[T, ...] = ()) -> None:
        self.count = count
        self.shift = shift
        self.root = root
        self.tail = tail

    def _tail_offset(self) -> int:
        if self.count < _MAP_WIDTH:
            return 0
        return ((self.count - 1) >> 5) << 5

    def append(self, value: T) -> _PVec[T]:
        if self.count - self._tail_offset() < _MAP_WIDTH:
            return _PVec(self.count + 1, self.shift, self.root, self.tail + (value,))
        root, shift = _pvec_push_tail(self)
        return _PVec(self.count + 1, shift, root, (value,))

    def __getitem__(self, index: int) -> T:
        if index < 0 or index >= self.count:
            raise IndexError(index)
        if index >= self._tail_offset():
            return self.tail[index & _MAP_MASK]
        node = self.root
        level = self.shift
        while level > 0:
            if type(node) is not tuple:
                raise TypeError("timeline order node is not a branch")
            node = node[(index >> level) & _MAP_MASK]
            level -= 5
        if type(node) is not _PVecLeaf:
            raise TypeError("timeline order node is not a branch")
        return node.values[index & _MAP_MASK]


def _pvec_new_path[T](level: int, node: _PVecLeaf[T]) -> _PVecNode[T]:
    if level == 0:
        return node
    return (_pvec_new_path(level - 5, node),)


def _pvec_push_tail[T](vector: _PVec[T]) -> tuple[_PVecNode[T], int]:
    leaf = _PVecLeaf(values=vector.tail)
    if (vector.count >> 5) > (1 << vector.shift):
        return (vector.root, _pvec_new_path(vector.shift, leaf)), vector.shift + 5
    return _pvec_push_tail_node(vector.count, vector.root, vector.shift, leaf), vector.shift


def _pvec_push_tail_node[T](count: int, node: _PVecNode[T], shift: int, leaf: _PVecLeaf[T]) -> tuple[_PVecNode[T], ...]:
    if type(node) is not tuple:
        raise TypeError("timeline order node is not a branch")
    index = ((count - 1) >> shift) & _MAP_MASK
    if shift == 5:
        child: _PVecNode[T] = leaf
    elif index < len(node):
        child = _pvec_push_tail_node(count, node[index], shift - 5, leaf)
    else:
        child = _pvec_new_path(shift - 5, leaf)
    if index < len(node):
        return (*node[:index], child, *node[index + 1 :])
    if index != len(node):
        raise ValueError("timeline order push skipped an empty child")
    return (*node, child)


@final
class _PMapLeaf[K, V]:
    __slots__ = ("key_hash", "key", "value")

    def __init__(self, key_hash: int, key: K, value: V) -> None:
        self.key_hash = key_hash
        self.key = key
        self.value = value


@final
class _PMapCollision[K, V]:
    __slots__ = ("key_hash", "pairs")

    def __init__(
        self,
        key_hash: int,
        pairs: tuple[tuple[K, V], ...],
    ) -> None:
        self.key_hash = key_hash
        self.pairs = pairs


type _PMapNode[K, V] = (
    _PMapLeaf[K, V] | _PMapCollision[K, V] | tuple[_PMapNode[K, V], ...] | None
)


def _pmap_split[K, V](
    existing: _PMapLeaf[K, V],
    key_hash: int,
    key: K,
    value: V,
    shift: int,
) -> _PMapNode[K, V]:
    if existing.key_hash == key_hash or shift > 60:
        return _PMapCollision(
            existing.key_hash,
            ((existing.key, existing.value), (key, value)),
        )
    first_index = (existing.key_hash >> shift) & _MAP_MASK
    second_index = (key_hash >> shift) & _MAP_MASK
    children: list[_PMapNode[K, V]] = [None] * _MAP_WIDTH
    if first_index != second_index:
        children[first_index] = existing
        children[second_index] = _PMapLeaf(key_hash, key, value)
        return tuple(children)
    children[first_index] = _pmap_split(existing, key_hash, key, value, shift + 5)
    return tuple(children)


def _pmap_assoc[K, V](
    node: _PMapNode[K, V],
    key_hash: int,
    key: K,
    value: V,
    shift: int,
) -> tuple[_PMapNode[K, V], bool]:
    if node is None:
        return _PMapLeaf(key_hash, key, value), True
    if type(node) is _PMapLeaf:
        if node.key == key:
            if node.value is value:
                return node, False
            return _PMapLeaf(key_hash, key, value), False
        return _pmap_split(node, key_hash, key, value, shift), True
    if type(node) is _PMapCollision:
        pairs: list[tuple[K, V]] = []
        replaced = False
        for existing_key, existing_value in node.pairs:
            if existing_key == key:
                pairs.append((key, value))
                replaced = True
            else:
                pairs.append((existing_key, existing_value))
        if not replaced:
            pairs.append((key, value))
        return _PMapCollision(node.key_hash, tuple(pairs)), not replaced
    if type(node) is not tuple:
        raise TypeError("timeline map node is not a branch")
    index = (key_hash >> shift) & _MAP_MASK
    child = node[index]
    new_child, added = _pmap_assoc(child, key_hash, key, value, shift + 5)
    if new_child is child:
        return node, False
    return (*node[:index], new_child, *node[index + 1 :]), added


def _pmap_get[K, V](node: _PMapNode[K, V], key_hash: int, key: K, shift: int) -> V:
    while True:
        if node is None:
            raise KeyError(key)
        if type(node) is _PMapLeaf:
            if node.key == key:
                return node.value
            raise KeyError(key)
        if type(node) is _PMapCollision:
            for existing_key, existing_value in node.pairs:
                if existing_key == key:
                    return existing_value
            raise KeyError(key)
        if type(node) is not tuple:
            raise TypeError("timeline map node is not a branch")
        node = node[(key_hash >> shift) & _MAP_MASK]
        shift += 5


def _pmap_value_node[K, V](
    node: _PMapNode[K, V], key_hash: int, key: K, shift: int,
) -> _PMapLeaf[K, V] | _PMapCollision[K, V]:
    while True:
        if type(node) is _PMapLeaf or type(node) is _PMapCollision:
            return node
        if type(node) is not tuple:
            raise KeyError(key)
        node = node[(key_hash >> shift) & _MAP_MASK]
        shift += 5


class _SharedOrderMap(Mapping[_MK, _MV]):
    """Insertion-ordered map that shares untouched spines across detach.

    A landing writes one address. Detach keeps the previous wrapper, and the
    write path-copies only the hash spine and the order spine for that key.
    Slot lists stay shared until the caller stores a replacement list.
    """

    __slots__ = ("_root", "_order", "_len")

    def __init__(self) -> None:
        self._root: _PMapNode[_MK, _MV] = None
        self._order: _PVec[_MK] = _PVec()
        self._len = 0

    def detached(self) -> _SharedOrderMap[_MK, _MV]:
        clone = _SharedOrderMap.__new__(_SharedOrderMap)
        clone._root = self._root
        clone._order = self._order
        clone._len = self._len
        return clone

    def __len__(self) -> int:
        return self._len

    def __iter__(self) -> Iterator[_MK]:
        return _SharedOrderKeys(self)

    def __getitem__(self, key: _MK) -> _MV:
        return _pmap_get(self._root, hash(key), key, 0)

    def __setitem__(self, key: _MK, value: _MV) -> None:
        new_root, added = _pmap_assoc(self._root, hash(key), key, value, 0)
        if new_root is self._root and not added:
            return
        self._root = new_root
        if added:
            self._order = self._order.append(key)
            self._len += 1

    def clear(self) -> None:
        """Drop this wrapper's entries without mutating a detached parent."""

        self._root = None
        self._order = _PVec()
        self._len = 0

    def _value_node(self, key: _MK) -> _PMapLeaf[_MK, _MV] | _PMapCollision[_MK, _MV]:
        return _pmap_value_node(self._root, hash(key), key, 0)


@final
class _SharedOrderKeys[K, V](Iterator[K]):
    """Key order of one map generation, bound when iteration starts.

    A key insertion or ``clear`` on the map during iteration raises, as a
    ``dict`` does, instead of finishing over a stale or partial order.
    """

    __slots__ = ("_map", "_order", "_len", "_index")

    def __init__(self, owner: _SharedOrderMap[K, V]) -> None:
        self._map = owner
        self._order = owner._order
        self._len = owner._len
        self._index = 0

    def __iter__(self) -> _SharedOrderKeys[K, V]:
        return self

    def __next__(self) -> K:
        if self._map._order is not self._order or self._map._len != self._len:
            raise RuntimeError("timeline map changed size during iteration")
        index = self._index
        if index >= self._len:
            raise StopIteration
        self._index = index + 1
        return self._order[index]


@final
class _TimelineMapWorkspaceOwnership:
    """Unique identity proving which workspace may publish one private state."""

    __slots__ = ()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _PreparedChronologicalReseal:
    address: LegalAddress
    slots: tuple[_MapVersionSlot, ...]
    timeline: ProvisionTimeline
    receipt: TimelineTransformationWriterReceipt


@final
class _TimelineMapWorkspaceState:
    """Private mutable transaction state; only detached instances are staged."""

    __slots__ = (
        "owner",
        "timelines",
        "slots",
        "row_drafts",
        "row_draft_index_by_identity",
        "production_joins",
        "enrichment_joins",
        "draft_by_output_key_root",
        "next_handle",
        "handle_by_version_id",
        "declared_producers",
        "contribution_history_input_accounts",
        "history_composition_projection",
        "history_composition_expectation",
        "standalone_event_input_binding",
        "join_index_by_producer_root",
        "standalone_event_applications",
        "transformation_receipts",
    )

    def __init__(
        self,
        *,
        owner: _TimelineMapWorkspaceOwnership,
        timelines: _SharedOrderMap[LegalAddress, ProvisionTimeline],
        slots: _SharedOrderMap[LegalAddress, list[_MapVersionSlot]],
        row_drafts: list[_TimelineProducedRowDraft],
        row_draft_index_by_identity: dict[int, int],
        production_joins: list[TimelineVersionProductionJoin],
        enrichment_joins: list[TimelineVersionEnrichmentJoin],
        draft_by_output_key_root: dict[str, _TimelineProducedRowDraft],
        next_handle: int,
        handle_by_version_id: dict[int, tuple[int, ...]],
        declared_producers: TimelineDeclaredProducerPopulation | None,
        contribution_history_input_accounts: (  # pep649-forward-ref: TYPE_CHECKING import cycle with timeline_results
            tuple[TimelineCheckedTransitionHistoryInputAccount, ...] | None
        ),
        history_composition_projection: dict[str, JsonValue] | None,
        history_composition_expectation: bytes | None,
        standalone_event_input_binding: tuple[
            StandaloneEventPlanningInputPopulation,
            StandaloneEventPlanner,
        ]
        | None,
        join_index_by_producer_root: dict[str, int],
        standalone_event_applications: list[StandaloneEventPlanApplied],
        transformation_receipts: list[TimelineTransformationWriterReceipt],
    ) -> None:
        self.owner = owner
        self.timelines = timelines
        self.slots = slots
        self.row_drafts = row_drafts
        self.row_draft_index_by_identity = row_draft_index_by_identity
        self.production_joins = production_joins
        self.enrichment_joins = enrichment_joins
        self.draft_by_output_key_root = draft_by_output_key_root
        self.next_handle = next_handle
        self.handle_by_version_id = handle_by_version_id
        self.declared_producers = declared_producers
        self.contribution_history_input_accounts = (
            contribution_history_input_accounts
        )
        self.history_composition_projection = history_composition_projection
        self.history_composition_expectation = history_composition_expectation
        self.standalone_event_input_binding = standalone_event_input_binding
        self.join_index_by_producer_root = join_index_by_producer_root
        self.standalone_event_applications = standalone_event_applications
        self.transformation_receipts = transformation_receipts

    def _append_row_draft(self, draft: _TimelineProducedRowDraft) -> None:
        index = len(self.row_drafts)
        self.row_drafts.append(draft)
        self.row_draft_index_by_identity[id(draft)] = index

    def _replace_row_draft(
        self,
        old: _TimelineProducedRowDraft,
        new: _TimelineProducedRowDraft,
    ) -> None:
        index = self.row_draft_index_by_identity.get(id(old))
        if (
            type(index) is not int
            or index < 0
            or index >= len(self.row_drafts)
            or self.row_drafts[index] is not old
        ):
            raise ValueError(
                "timeline row draft identity index missed its draft"
            )
        del self.row_draft_index_by_identity[id(old)]
        self.row_drafts[index] = new
        self.row_draft_index_by_identity[id(new)] = index

    def detached(self) -> _TimelineMapWorkspaceState:
        """Return a successor owned by the same workspace.

        Untouched slot lists and untouched map spines are shared. A caller
        replaces one address list before mutating it, and publication is one
        assignment, so a fault before publication leaves this state unchanged.
        Finish callbacks use :meth:`detached_for_finish`, which copies every
        slot list.
        """

        if type(self.timelines) is not _SharedOrderMap:
            raise TypeError("timeline map is not the shared order map")
        if type(self.slots) is not _SharedOrderMap:
            raise TypeError("timeline slot map is not the shared order map")
        return _TimelineMapWorkspaceState(
            owner=self.owner,
            timelines=self.timelines.detached(),
            slots=self.slots.detached(),
            row_drafts=list(self.row_drafts),
            row_draft_index_by_identity=dict(self.row_draft_index_by_identity),
            production_joins=list(self.production_joins),
            enrichment_joins=list(self.enrichment_joins),
            draft_by_output_key_root=dict(self.draft_by_output_key_root),
            next_handle=self.next_handle,
            handle_by_version_id=dict(self.handle_by_version_id),
            declared_producers=self.declared_producers,
            contribution_history_input_accounts=(
                self.contribution_history_input_accounts
            ),
            history_composition_projection=self.history_composition_projection,
            history_composition_expectation=self.history_composition_expectation,
            standalone_event_input_binding=self.standalone_event_input_binding,
            join_index_by_producer_root=dict(
                self.join_index_by_producer_root
            ),
            standalone_event_applications=list(
                self.standalone_event_applications
            ),
            transformation_receipts=list(self.transformation_receipts),
        )

    def detached_for_finish(self) -> _TimelineMapWorkspaceState:
        """Detach every writable object reachable by a finish-stage callback."""

        candidate = self.detached()
        for address, address_slots in self.slots.items():
            candidate.slots[address] = list(address_slots)
        # Drafts are immutable and shared; their list and indexes are copied
        # by ``detached``. Finish totality checks the copied indexes against
        # the exact shared drafts.
        return candidate


def _within_version_root_scope[**P, R](
    method: Callable[Concatenate[TimelineMapWorkspace, P], R],
) -> Callable[Concatenate[TimelineMapWorkspace, P], R]:
    """Run one workspace writer call inside that workspace's version memo."""

    @wraps(method)
    def scoped(
        workspace: TimelineMapWorkspace,
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> R:
        with _EnteredVersionRootScope(workspace._version_roots):
            return method(workspace, *args, **kwargs)

    return scoped


@final
class TimelineMapWorkspace:
    """Private one-shot map workspace; freezes once via :meth:`finish`."""

    __slots__ = (
        "_owner",
        "_state",
        "_base_statute_id",
        "_input_account_root",
        "_finished",
        "_version_roots",
    )

    # Assigning None is the runtime pickling seal; a def would add lifecycle hooks the carrier ratchet forbids.
    __reduce__: None = None  # ty: ignore[invalid-attribute-override]
    __reduce_ex__: None = None  # ty: ignore[invalid-attribute-override]

    def __init_subclass__(cls, **kwargs: Never) -> None:
        del cls, kwargs
        raise TypeError("TimelineMapWorkspace is runtime-sealed")

    def __init__(
        self,
        *,
        base_statute_id: str = "",
        input_account_root: str = "",
    ) -> None:
        if type(base_statute_id) is not str:
            raise TypeError("base_statute_id must be an exact str")
        if type(input_account_root) is not str:
            raise TypeError("input_account_root must be an exact str")
        self._owner = _TimelineMapWorkspaceOwnership()
        self._state = _TimelineMapWorkspaceState(
            owner=self._owner,
            timelines=_SharedOrderMap(),
            slots=_SharedOrderMap(),
            row_drafts=[],
            row_draft_index_by_identity={},
            production_joins=[],
            enrichment_joins=[],
            draft_by_output_key_root={},
            next_handle=0,
            handle_by_version_id={},
            declared_producers=None,
            contribution_history_input_accounts=None,
            history_composition_projection=None,
            history_composition_expectation=None,
            standalone_event_input_binding=None,
            join_index_by_producer_root={},
            standalone_event_applications=[],
            transformation_receipts=[],
        )
        self._base_statute_id = base_statute_id
        self._input_account_root = input_account_root
        self._finished = False
        self._version_roots: _TimelineVersionRootScope | None = (
            _TimelineVersionRootScope()
        )

    def _writable_state(self) -> _TimelineMapWorkspaceState:
        if self._finished:
            raise RuntimeError(
                "TimelineMapWorkspace is finished and closed to writes"
            )
        state = self._state
        if state.owner is not self._owner:
            raise RuntimeError(
                "TimelineMapWorkspace does not own its current private state"
            )
        return state

    def _publish_candidate(
        self,
        *,
        expected_state: _TimelineMapWorkspaceState,
        candidate: _TimelineMapWorkspaceState,
    ) -> None:
        state = self._writable_state()
        if state is not expected_state:
            raise RuntimeError(
                "timeline transaction candidate has a stale predecessor state"
            )
        if candidate is state or candidate.owner is not self._owner:
            raise RuntimeError(
                "timeline transaction publication requires a detached owned state"
            )
        self._state = candidate

    def declare_producer_population(
        self,
        population: TimelineDeclaredProducerPopulation,
        _input_root: Callable[
            [
                BaseVersionProducer
                | OperationVersionProducer
                | TemporalEventVersionProducer
                | CommittedContributionVersionProducer
            ],
            str,
        ] = _production_join_input_root_from_producer,
        _terminal_root: Callable[
            [
                BaseVersionProducer
                | OperationVersionProducer
                | TemporalEventVersionProducer
                | CommittedContributionVersionProducer
            ],
            str,
        ] = _production_join_terminal_root_from_producer,
        _join_root: Callable[..., str] = _production_join_root,
    ) -> None:
        """Fix the five-partition producer denominator before the first write.

        One-shot. Every writable declared producer receives its zero-output
        production join here, in declaration order, so the join population is
        predeclared rather than discovered from writes. Declaration is
        accounting only; it authorizes nothing.
        """
        state = self._writable_state()
        if type(population) is not TimelineDeclaredProducerPopulation:
            raise TypeError(
                "population must be an exact TimelineDeclaredProducerPopulation"
            )
        if state.declared_producers is not None:
            raise ValueError("producer population is already declared")
        if (
            state.next_handle != 0
            or state.row_drafts
            or state.production_joins
            or state.enrichment_joins
            or state.standalone_event_applications
            or state.transformation_receipts
            or state.slots
            or state.timelines
        ):
            raise ValueError(
                "producer population must be declared before any timeline write"
            )
        candidate = state.detached()
        for producer in population.writable_members():
            input_root = _input_root(producer)
            terminal_root = _terminal_root(producer)
            join = TimelineVersionProductionJoin(
                producer=producer,
                input_occurrence_root=input_root,
                terminal_receipt_root=terminal_root,
                produced_row_identities=(),
                produced_row_roots=(),
                enrichment_join_roots=(),
                output_count=0,
                enrichment_count=0,
                join_root=_join_root(
                    producer_root=producer.producer_root,
                    input_occurrence_root=input_root,
                    terminal_receipt_root=terminal_root,
                    produced_row_identities=(),
                    produced_row_roots=(),
                    enrichment_join_roots=(),
                ),
            )
            candidate.join_index_by_producer_root[producer.producer_root] = len(
                candidate.production_joins
            )
            candidate.production_joins.append(join)
        candidate.declared_producers = population
        self._publish_candidate(expected_state=state, candidate=candidate)

    @property
    def declared_producer_population(
        self,
    ) -> TimelineDeclaredProducerPopulation | None:
        return self._state.declared_producers

    def declare_contribution_zero_output_terminals(
        self,
        account: TimelineCheckedTransitionHistoryInputAccount,
    ) -> None:
        """Join W1-4 rows to one already-accepted CORE-1 history account.

        Positive contribution producers join the account's occurrence roots.
        An empty producer partition admits only an account with no committed
        terminal, preserving the explicit zero-only history input without a
        synthetic producer. Finish derives every receipt from the checked
        account; a caller-supplied terminal tuple is not a substitute for it.
        """

        self.declare_contribution_zero_output_terminal_accounts((account,))

    def declare_contribution_zero_output_terminal_accounts(
        self,
        accounts: tuple["TimelineCheckedTransitionHistoryInputAccount", ...],
    ) -> None:
        """Join intact wave accounts to one predeclared contribution union.

        Each checked account remains separately retained. The producer
        denominator is the ordered union of their intrinsic occurrence roots;
        no combined history-input account is constructed.
        """

        from lawvm.core.timeline_results import (
            TimelineCheckedTransitionHistoryInputAccount,
            TimelineCompleteHistoryInputAgreement,
            check_timeline_complete_history_input_account,
            contribution_zero_output_terminals_from_account,
        )

        state = self._writable_state()
        declared = state.declared_producers
        if declared is None:
            raise ValueError(
                "contribution zero-output terminals require a declared producer population"
            )
        if state.contribution_history_input_accounts is not None:
            raise ValueError("contribution zero-output terminals are already declared")
        if type(accounts) is not tuple or not accounts:
            raise TypeError("contribution history accounts must be a nonempty exact tuple")
        if any(type(account) is not TimelineCheckedTransitionHistoryInputAccount for account in accounts):
            raise TypeError(
                "contribution history accounts must contain exact Core-neutral accounts"
            )
        account_roots_in_order: list[str] = []
        all_occurrence_roots: list[str] = []
        for index, account in enumerate(accounts):
            check_result = check_timeline_complete_history_input_account(account)
            if type(check_result) is not TimelineCompleteHistoryInputAgreement:
                raise ValueError(
                    "contribution zero-output terminals require CORE-1 agreement "
                    f"for wave {index}"
                )
            if (
                not declared.committed_contribution
                and account.committed_version_terminal_count != 0
            ):
                raise ValueError(
                    "zero-only checked-history input refuses committed terminals"
                )
            account_roots_in_order.append(account.history_input_account_root)
            all_occurrence_roots.extend(account.contribution_occurrence_roots)
            contribution_zero_output_terminals_from_account(account)
        if len(account_roots_in_order) != len(set(account_roots_in_order)):
            raise ValueError("composition waves must retain unique history accounts")
        if len(all_occurrence_roots) != len(set(all_occurrence_roots)):
            raise ValueError("composition waves duplicate a contribution occurrence")
        declared_roots = tuple(
            sorted(
                producer.contribution_occurrence_root
                for producer in declared.committed_contribution
            )
        )
        account_roots = tuple(sorted(all_occurrence_roots))
        if declared_roots != account_roots:
            raise ValueError(
                "contribution zero-output terminals must join declared "
                "contribution occurrence roots"
            )
        candidate = state.detached()
        candidate.contribution_history_input_accounts = accounts
        self._publish_candidate(expected_state=state, candidate=candidate)

    def bind_history_composition_projection(
        self,
        *,
        projection: dict[str, JsonValue],
        expectation: bytes,
    ) -> None:
        """Retain the prewrite composition projection for the one finish."""

        state = self._writable_state()
        if type(projection) is not dict or type(expectation) is not bytes:
            raise TypeError("history composition projection and expectation must be exact")
        if state.history_composition_projection is not None:
            raise ValueError("history composition projection is already bound")
        from lawvm.substrate.canonical_json import canonical_json_bytes

        if canonical_json_bytes(projection) != expectation:
            raise ValueError("history composition expectation differs from its prewrite projection")
        candidate = state.detached()
        candidate.history_composition_projection = projection
        candidate.history_composition_expectation = expectation
        self._publish_candidate(expected_state=state, candidate=candidate)

    def bind_ordinary_history_composition_projection(
        self,
        *,
        projection: dict[str, JsonValue],
        expectation: bytes,
    ) -> None:
        """Retain the v12 ordinary-history prewrite projection for the one finish."""

        if projection.get("schema") != "timeline.ordinary_history_composition_output.v1":
            raise ValueError(
                "ordinary-history composition projection requires the v12 ordinary schema"
            )
        self.bind_history_composition_projection(
            projection=projection,
            expectation=expectation,
        )

    def bind_standalone_event_input_population(
        self,
        population: StandaloneEventPlanningInputPopulation,
        *,
        planner: StandaloneEventPlanner,
    ) -> None:
        """Bind exact compile inputs and their definition-time planner once."""

        state = self._writable_state()
        if type(population) is not StandaloneEventPlanningInputPopulation:
            raise TypeError("population must be an exact StandaloneEventPlanningInputPopulation")
        if state.standalone_event_input_binding is not None:
            raise ValueError("standalone-event input population is already bound")
        if type(planner) is not FunctionType:
            raise TypeError("planner must be an exact Python function")
        if not self._base_statute_id:
            raise ValueError("standalone-event input population requires a workspace base statute")
        if population.base_statute_id != self._base_statute_id:
            raise ValueError("standalone-event input population does not match the workspace base statute")
        population_input_root = population.temporal_event_population.input_account_root
        if not self._input_account_root:
            raise ValueError("standalone-event input population requires the workspace's exact input account")
        if population_input_root != self._input_account_root:
            raise ValueError("standalone-event input population does not match the workspace input account")
        candidate = state.detached()
        candidate.standalone_event_input_binding = (population, planner)
        self._publish_candidate(expected_state=state, candidate=candidate)

    def _declared_join_index_for_producer(
        self,
        producer: BaseVersionProducer
        | OperationVersionProducer
        | TemporalEventVersionProducer
        | CommittedContributionVersionProducer,
        *,
        state: _TimelineMapWorkspaceState | None = None,
    ) -> int:
        current = self._state if state is None else state
        if current.declared_producers is None:
            raise ValueError(
                "timeline write requires a declared producer population"
            )
        if producer.producer_root not in current.join_index_by_producer_root:
            raise ValueError(
                "timeline write producer is not in the declared producer population"
            )
        join_index = current.join_index_by_producer_root[producer.producer_root]
        if join_index < 0 or join_index >= len(current.production_joins):
            raise ValueError(
                "timeline write producer has a stale declared production join index"
            )
        declared_join = current.production_joins[join_index]
        if (
            declared_join.producer.producer_root != producer.producer_root
            or declared_join.producer != producer
        ):
            raise ValueError(
                "timeline write producer does not match its exact declared "
                "production join"
            )
        return join_index

    def read_timelines(self) -> Mapping[LegalAddress, ProvisionTimeline]:
        """Keep the current immutable timeline values across later landings."""
        return MappingProxyType(self._state.timelines.detached())

    def contains_address(self, address: LegalAddress) -> bool:
        return address in self._state.timelines

    def bind_named_source_target(
        self,
        named: LegalAddress,
        *,
        normalize: Callable[[LegalAddress], LegalAddress] | None = None,
        schedule_root_alias: LegalAddress | None = None,
    ) -> TimelineNamedTargetBinding:
        """Read the actual immediate owned universe without copying its map."""
        state = self._writable_state()
        return bind_timeline_named_source_target(
            named, owned_addresses=state.timelines,
            normalize=normalize, schedule_root_alias=schedule_root_alias,
        )

    def get_timeline(self, address: LegalAddress) -> ProvisionTimeline | None:
        return self._state.timelines.get(address)

    def scope_payload_operation_producer(
        self, address: LegalAddress, version: ProvisionVersion,
    ) -> OperationVersionProducer | None:
        """Find the operation that landed this exact selected payload member."""
        state = self._state
        slots = state.slots.get(address)
        if slots is None:
            return None
        matching = [slot for slot in slots if slot.version is version]
        if len(matching) != 1:
            return None
        (slot,) = matching
        draft = state.draft_by_output_key_root[slot.output_key.key_root]
        if draft.address != address or draft.final_version is not version or draft.occurrence_handle != slot.handle:
            raise ValueError("active version slot lost its exact draft")
        if type(draft.producer) is OperationVersionProducer and draft.output_role in {
            TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
            TimelineProducedVersionOutputRole.PAYLOAD_DESCENDANT,
        }:
            return draft.producer
        return None

    def iter_timeline_items(
        self,
    ) -> tuple[tuple[LegalAddress, ProvisionTimeline], ...]:
        return tuple(self._state.timelines.items())

    def install_empty_timeline(self, address: LegalAddress) -> None:
        state = self._writable_state()
        require_exact_legal_address_projection(address)
        if address in state.timelines:
            if address not in state.slots:
                raise ValueError(
                    "empty timeline installation found no aligned slot population"
                )
            return
        if address in state.slots:
            raise ValueError(
                "empty timeline installation found detached existing slots"
            )
        timeline = ProvisionTimeline(address=address)
        candidate = state.detached()
        candidate.timelines[address] = timeline
        candidate.slots[address] = []
        self._publish_candidate(expected_state=state, candidate=candidate)


    @_within_version_root_scope
    def build_standalone_event_planning_request(
        self,
        subject: StandaloneEventWriterSubject,
        *,
        _version_root: Callable[[ProvisionVersion], str] = (
            _provision_version_root
        ),
        _address_key: Callable[[LegalAddress], bytes] = (
            _canonical_address_projection_key
        ),
    ) -> StandaloneEventPlanningRequest:
        """Snapshot the complete current map for a capability-free planner."""

        state = self._state
        if type(subject) not in {
            StandaloneEventOperationlessWriterSubject,
            StandaloneEventSelectedOperationWriterSubject,
        }:
            raise TypeError("subject must be a closed standalone-event subject")
        input_binding = state.standalone_event_input_binding
        if input_binding is None:
            raise ValueError(
                "standalone-event planning requires its exact input population"
            )
        input_population, _planner = input_binding
        snapshots: list[StandaloneEventTimelineSnapshot] = []
        for address in sorted(state.timelines, key=_address_key):
            timeline = state.timelines[address]
            slots = state.slots.get(address)
            if slots is None or len(slots) != len(timeline.versions):
                raise ValueError(
                    "timeline snapshot requires exact slot/version alignment"
                )
            outputs: list[StandaloneEventCurrentOutput] = []
            for coordinate, slot in enumerate(slots):
                if slot.version is not timeline.versions[coordinate]:
                    raise ValueError(
                        "timeline snapshot requires the exact slotted version"
                    )
                outputs.append(
                    StandaloneEventCurrentOutput(
                        output_occurrence_id=slot.output_key.key_root,
                        version_commitment=_version_root(slot.version),
                        output_role=slot.output_key.output_role,
                        version=slot.version,
                    )
                )
            snapshots.append(
                StandaloneEventTimelineSnapshot(
                    address=address,
                    outputs=tuple(outputs),
                )
            )
        return StandaloneEventPlanningRequest(
            subject=subject,
            input_population=input_population,
            timeline_snapshots=tuple(snapshots),
        )

    def _standalone_event_preflight_contradiction(
        self,
        outcome: StandaloneEventPlanningOutcome,
        *,
        kind: StandaloneEventPlanPreflightContradictionKind,
        expected: str,
        observed: str,
    ) -> StandaloneEventPlanApplicationContradicted:
        return StandaloneEventPlanApplicationContradicted(
            planning_outcome=outcome,
            contradiction=StandaloneEventPlanPreflightContradiction(
                kind=kind,
                expected=expected,
                observed=observed,
            ),
        )

    def _publish_standalone_event_workspace(
        self,
        *,
        expected_state: _TimelineMapWorkspaceState,
        candidate: _TimelineMapWorkspaceState,
        application: StandaloneEventPlanApplied,
        transformation_receipts: tuple[
            TimelineTransformationWriterReceipt, ...
        ],
    ) -> None:
        """Publish one fully detached event candidate through one assignment."""

        state = self._writable_state()
        if state is not expected_state:
            raise RuntimeError(
                "standalone-event publication candidate has a stale predecessor"
            )
        if candidate is state or candidate.owner is not self._owner:
            raise RuntimeError(
                "standalone-event publication requires a detached owned candidate"
            )
        if type(candidate.standalone_event_applications) is not list:
            raise TypeError("event application ledger must be an exact list")
        if type(candidate.transformation_receipts) is not list:
            raise TypeError("transformation receipt ledger must be an exact list")
        candidate.standalone_event_applications.append(application)
        candidate.transformation_receipts.extend(transformation_receipts)
        self._publish_candidate(expected_state=state, candidate=candidate)

    @_within_version_root_scope
    def apply_standalone_event_plan(
        self,
        outcome: StandaloneEventPlanningOutcome,
        *,
        _version_root: Callable[[ProvisionVersion], str] = (
            _provision_version_root
        ),
        _build_subject: Callable[..., TimelineProducedVersionOutputSubject] = (
            _closed_output_subject_for_producer
        ),
        _row_root: Callable[..., str] = _compute_row_root,
        _prepare_landing: Callable[..., _PreparedMapVersionLanding] = (
            _prepare_map_version_landing
        ),
        _add_output_row: Callable[..., TimelineVersionProductionJoin] = (
            _production_join_with_output_row
        ),
        _derive_changed_fields: Callable[
            [ProvisionVersion, ProvisionVersion], tuple[str, ...]
        ] = _enrichment_changed_fields,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _project_address: Callable[[LegalAddress], JsonValue] = (
            _closed_address_projection_value
        ),
        _replace_output_row: Callable[..., TimelineVersionProductionJoin] = (
            _production_join_replacing_output_row
        ),
        _add_enrichment: Callable[..., TimelineVersionProductionJoin] = (
            _production_join_with_enrichment
        ),
        _event_root: Callable[[TemporalEvent], str] = (
            timeline_temporal_event_occurrence_root
        ),
        _project_outcome: Callable[..., JsonValue] = (
            _standalone_event_planning_outcome_projection
        ),
        _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
    ) -> StandaloneEventPlanApplicationOutcome:
        """Preflight and atomically publish one complete standalone-event plan."""

        state = self._writable_state()
        if type(outcome) not in {
            StandaloneEventWriteBatch,
            StandaloneEventNoWrite,
            StandaloneEventWithheld,
            StandaloneEventUnavailable,
            StandaloneEventContradicted,
        }:
            raise TypeError("outcome must be a closed standalone-event outcome")
        request = outcome.request
        subject = request.subject
        event_producer = subject.event_producer
        input_binding = state.standalone_event_input_binding
        if input_binding is None:
            return self._standalone_event_preflight_contradiction(
                outcome,
                kind=StandaloneEventPlanPreflightContradictionKind.INPUT_POPULATION,
                expected="workspace-bound exact input population",
                observed="unbound",
            )
        bound_input_population, standalone_event_planner = input_binding
        if request.input_population is not bound_input_population:
            return self._standalone_event_preflight_contradiction(
                outcome,
                kind=StandaloneEventPlanPreflightContradictionKind.INPUT_POPULATION,
                expected="workspace-bound exact input population",
                observed="foreign population carrier",
            )
        if (
            subject.target_statute != self._base_statute_id
            or bound_input_population.base_statute_id != self._base_statute_id
        ):
            return self._standalone_event_preflight_contradiction(
                outcome,
                kind=StandaloneEventPlanPreflightContradictionKind.TARGET_STATUTE,
                expected=self._base_statute_id,
                observed=subject.target_statute,
            )
        event_ref = event_producer.event_occurrence_ref
        event_population = (
            bound_input_population.temporal_event_population
        )
        event_coordinate = event_ref.occurrence_coordinate
        if (
            event_ref.input_account_root != event_population.input_account_root
            or event_coordinate >= len(event_population.events)
            or event_population.events[event_coordinate] is not subject.event
            or event_producer.event_occurrence_root != _event_root(subject.event)
        ):
            return self._standalone_event_preflight_contradiction(
                outcome,
                kind=StandaloneEventPlanPreflightContradictionKind.EVENT_OCCURRENCE,
                expected=(
                    f"event population coordinate {event_coordinate} with its "
                    "committed occurrence root"
                ),
                observed=subject.event.event_id,
            )
        authority_selection = (
            bound_input_population.authority_selection_population.selections[
                event_coordinate
            ]
        )
        selected_authority_coordinate = (
            authority_selection.selected_operation_occurrence_coordinate
        )
        if type(subject) is StandaloneEventOperationlessWriterSubject and (
            selected_authority_coordinate is not None
            or subject.authority_source != authority_selection.authority_source
        ):
            return self._standalone_event_preflight_contradiction(
                outcome,
                kind=(
                    StandaloneEventPlanPreflightContradictionKind.AUTHORITY_SELECTION
                ),
                expected=(
                    "canonical operationless authority selection for event "
                    f"coordinate {event_coordinate}"
                ),
                observed=type(subject).__name__,
            )
        if state.declared_producers is None:
            return self._standalone_event_preflight_contradiction(
                outcome,
                kind=(
                    StandaloneEventPlanPreflightContradictionKind.PRODUCER_POPULATION
                ),
                expected=event_producer.producer_root,
                observed="undeclared",
            )
        if event_producer.producer_root not in state.join_index_by_producer_root:
            return self._standalone_event_preflight_contradiction(
                outcome,
                kind=(
                    StandaloneEventPlanPreflightContradictionKind.PRODUCER_POPULATION
                ),
                expected=event_producer.producer_root,
                observed="missing",
            )
        join_index = state.join_index_by_producer_root[
            event_producer.producer_root
        ]
        if join_index < 0 or join_index >= len(state.production_joins):
            return self._standalone_event_preflight_contradiction(
                outcome,
                kind=(
                    StandaloneEventPlanPreflightContradictionKind.PRODUCER_POPULATION
                ),
                expected=event_producer.producer_root,
                observed="stale join index",
            )
        declared_join = state.production_joins[join_index]
        if declared_join.producer != event_producer:
            return self._standalone_event_preflight_contradiction(
                outcome,
                kind=(
                    StandaloneEventPlanPreflightContradictionKind.PRODUCER_POPULATION
                ),
                expected=event_producer.producer_root,
                observed=declared_join.producer.producer_root,
            )
        if type(subject) is StandaloneEventSelectedOperationWriterSubject:
            selected_producer = subject.selected_operation_producer
            operation_ref = selected_producer.input_occurrence_ref
            operation_coordinate = operation_ref.occurrence_coordinate
            if (
                selected_authority_coordinate is None
                or operation_coordinate != selected_authority_coordinate
                or subject.authority_source
                != authority_selection.authority_source
            ):
                return self._standalone_event_preflight_contradiction(
                    outcome,
                    kind=(
                        StandaloneEventPlanPreflightContradictionKind.AUTHORITY_SELECTION
                    ),
                    expected=(
                        "selected operation coordinate "
                        f"{selected_authority_coordinate} for event coordinate "
                        f"{event_coordinate}"
                    ),
                    observed=str(operation_coordinate),
                )
            operations = bound_input_population.operations
            identity_population = (
                bound_input_population.operation_identity_population
            )
            if (
                operation_ref.input_account_root != event_ref.input_account_root
                or operation_coordinate >= len(operations)
                or operations[operation_coordinate] is not subject.selected_operation
            ):
                return self._standalone_event_preflight_contradiction(
                    outcome,
                    kind=(
                        StandaloneEventPlanPreflightContradictionKind.SELECTED_OPERATION
                    ),
                    expected=f"operation input coordinate {operation_coordinate}",
                    observed=subject.selected_operation.op_id,
                )
            identity_row = identity_population.row_at(operation_coordinate)
            operation_occurrence_root = (
                identity_row.producer_identity.producer_occurrence_root
            )
            expected_candidate_root = _identity_hash(
                {
                    "schema": "timeline.operation_candidate_occurrence.internal.v2",
                    "operation_occurrence_root": operation_occurrence_root,
                }
            )
            expected_terminal_root = _identity_hash(
                {
                    "schema": "timeline.operation_terminal.internal.v2",
                    "operation_occurrence_root": operation_occurrence_root,
                }
            )
            if (
                selected_producer.operation_occurrence_root
                != operation_occurrence_root
                or selected_producer.candidate_occurrence_root
                != expected_candidate_root
                or selected_producer.execution_terminal_receipt_root
                != expected_terminal_root
            ):
                return self._standalone_event_preflight_contradiction(
                    outcome,
                    kind=(
                        StandaloneEventPlanPreflightContradictionKind.SELECTED_OPERATION
                    ),
                    expected=operation_occurrence_root,
                    observed=selected_producer.operation_occurrence_root,
                )
            selected_producer_matches = tuple(
                producer
                for producer in state.declared_producers.operation
                if producer.input_occurrence_ref == operation_ref
            )
            if len(selected_producer_matches) == 1:
                (sole_selected_producer_match,) = selected_producer_matches
            else:
                sole_selected_producer_match = None
            if sole_selected_producer_match != selected_producer:
                return self._standalone_event_preflight_contradiction(
                    outcome,
                    kind=(
                        StandaloneEventPlanPreflightContradictionKind.SELECTED_OPERATION
                    ),
                    expected=selected_producer.producer_root,
                    observed=str(len(selected_producer_matches)),
                )
        already_applied = tuple(
            application
            for application in state.standalone_event_applications
            if (
                application.planning_outcome.request.subject.event_producer.event_occurrence_ref
                == event_ref
            )
        )
        if already_applied:
            return self._standalone_event_preflight_contradiction(
                outcome,
                kind=(
                    StandaloneEventPlanPreflightContradictionKind.EVENT_ALREADY_APPLIED
                ),
                expected="one applied terminal per event occurrence",
                observed=str(len(already_applied)),
            )
        current_request = self.build_standalone_event_planning_request(subject)
        if current_request.timeline_snapshots != request.timeline_snapshots:
            return self._standalone_event_preflight_contradiction(
                outcome,
                kind=StandaloneEventPlanPreflightContradictionKind.SNAPSHOT_STALE,
                expected=_standalone_event_snapshot_population_root(
                    request.timeline_snapshots
                ),
                observed=_standalone_event_snapshot_population_root(
                    current_request.timeline_snapshots
                ),
            )
        from lawvm.core.timeline_results import TimelineIssue
        if any(type(diagnostic) is not TimelineIssue for diagnostic in outcome.diagnostics):
            return self._standalone_event_preflight_contradiction(
                outcome,
                kind=StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME,
                expected="exact canonical TimelineIssue diagnostics",
                observed="non-canonical diagnostic carrier",
            )
        canonical_outcome = standalone_event_planner(request)
        canonical_projection = _project_outcome(
            canonical_outcome,
            timeline_issue_type=TimelineIssue,
        )
        supplied_projection = _project_outcome(
            outcome,
            timeline_issue_type=TimelineIssue,
        )
        if (
            canonical_outcome.request is not request
            or type(canonical_outcome) is not type(outcome)
            or _canonical_bytes(canonical_projection)
            != _canonical_bytes(supplied_projection)
            or canonical_outcome != outcome
        ):
            return self._standalone_event_preflight_contradiction(
                outcome,
                kind=StandaloneEventPlanPreflightContradictionKind.PLANNER_OUTCOME,
                expected=type(canonical_outcome).__name__,
                observed=type(outcome).__name__,
            )
        outcome = canonical_outcome
        if type(outcome) is not StandaloneEventWriteBatch:
            applied = StandaloneEventPlanApplied(
                planning_outcome=outcome,
                transformation_receipts=(),
            )
            self._publish_standalone_event_workspace(
                expected_state=state,
                candidate=state.detached(),
                application=applied,
                transformation_receipts=(),
            )
            return applied

        predecessor_ids: set[str] = set()
        for write in outcome.writes:
            if write.event_subject != subject:
                return self._standalone_event_preflight_contradiction(
                    outcome,
                    kind=StandaloneEventPlanPreflightContradictionKind.WRITE_SUBJECT,
                    expected=event_producer.producer_root,
                    observed=write.event_subject.event_producer.producer_root,
                )
            if type(write) is StandaloneEventAppendVersion:
                continue
            if write.expected_predecessor_output_id in predecessor_ids:
                return self._standalone_event_preflight_contradiction(
                    outcome,
                    kind=(
                        StandaloneEventPlanPreflightContradictionKind.WRITE_PREDECESSOR
                    ),
                    expected="one write per predecessor",
                    observed=write.expected_predecessor_output_id,
                )
            predecessor_ids.add(write.expected_predecessor_output_id)
            slots = (
                state.slots[write.address]
                if write.address in state.slots
                else ()
            )
            matches = tuple(
                slot
                for slot in slots
                if slot.output_key.key_root
                == write.expected_predecessor_output_id
            )
            if len(matches) != 1:
                return self._standalone_event_preflight_contradiction(
                    outcome,
                    kind=(
                        StandaloneEventPlanPreflightContradictionKind.WRITE_PREDECESSOR
                    ),
                    expected=write.expected_predecessor_output_id,
                    observed=str(len(matches)),
                )
            (matched_slot,) = matches
            if (
                _version_root(matched_slot.version)
                != write.expected_predecessor_version_commitment
                or matched_slot.output_key.output_role is not write.output_role
            ):
                return self._standalone_event_preflight_contradiction(
                    outcome,
                    kind=(
                        StandaloneEventPlanPreflightContradictionKind.WRITE_PREDECESSOR
                    ),
                    expected=write.expected_predecessor_version_commitment,
                    observed=_version_root(matched_slot.version),
                )

        candidate = state.detached()
        staged_receipts: list[TimelineTransformationWriterReceipt] = []
        snapshot_by_address = {
            snapshot.address: snapshot for snapshot in request.timeline_snapshots
        }

        for write in outcome.writes:
            if type(write) is StandaloneEventAppendVersion:
                output_subject = _build_subject(
                    output_role=write.output_role,
                    address=write.address,
                    producer=event_producer,
                )
                draft = _TimelineProducedRowDraft(
                    producer=event_producer,
                    output_role=write.output_role,
                    output_subject=output_subject,
                    address=write.address,
                    initial_version=write.successor_version,
                    final_version=write.successor_version,
                    occurrence_handle=candidate.next_handle,
                    _row_root=_row_root,
                )
                if draft.output_key.key_root in candidate.draft_by_output_key_root:
                    raise TimelineOutputKeyCollisionError(
                        output_key_root=draft.output_key.key_root
                    )
                row_root = draft.row_root
                if write.address in candidate.slots:
                    prior_slots = tuple(candidate.slots[write.address])
                else:
                    prior_slots = ()
                prepared = _prepare_landing(
                    address=write.address,
                    version=write.successor_version,
                    output_key=draft.output_key,
                    handle=candidate.next_handle,
                    prior_slots=prior_slots,
                    replace_prior_slots=False,
                )
                candidate.production_joins[join_index] = (
                    _add_output_row(
                        candidate.production_joins[join_index],
                        row_identity=draft.row_identity,
                        row_root=row_root,
                    )
                )
                successor_commitment = _version_root(
                    write.successor_version
                )
                transformation = TimelineOriginInstallationTransformation(
                    writer_subject=subject,
                    preimage=snapshot_by_address[write.address],
                    address=write.address,
                    successor_output_occurrence_id=draft.output_key.key_root,
                    successor_version_commitment=successor_commitment,
                    successor_version=write.successor_version,
                )
                coordinate = TimelineMapCoordinateReceipt(
                    address=write.address,
                    output_occurrence_id=draft.output_key.key_root,
                    version_commitment=successor_commitment,
                    before_coordinate=None,
                    after_coordinate=len(prior_slots),
                )
                staged_receipts.append(
                    TimelineTransformationWriterReceipt(
                        transformation=transformation,
                        coordinate_receipts=(coordinate,),
                    )
                )
                candidate.slots[write.address] = list(prepared.slots)
                candidate.timelines[write.address] = prepared.timeline
                candidate.draft_by_output_key_root[draft.output_key.key_root] = draft
                candidate._append_row_draft(draft)
                successor_version_id = id(write.successor_version)
                successor_handles = (
                    candidate.handle_by_version_id[successor_version_id]
                    if successor_version_id in candidate.handle_by_version_id
                    else ()
                )
                if draft.occurrence_handle in successor_handles:
                    raise ValueError(
                        "standalone-event append reused an occurrence handle"
                    )
                candidate.handle_by_version_id[successor_version_id] = tuple(
                    sorted((*successor_handles, draft.occurrence_handle))
                )
                candidate.next_handle += 1
                continue

            if type(write) is not StandaloneEventReplaceVersion:
                raise TypeError("preflight admitted an unsupported write variant")

            slots = candidate.slots[write.address]
            if slots is state.slots.get(write.address):
                slots = list(slots)
                candidate.slots[write.address] = slots
            matching_coordinates = tuple(
                coordinate
                for coordinate, slot in enumerate(slots)
                if slot.output_key.key_root
                == write.expected_predecessor_output_id
            )
            if len(matching_coordinates) != 1:
                raise ValueError(
                    "preflighted predecessor ceased to resolve during staging"
                )
            (coordinate,) = matching_coordinates
            predecessor_slot = slots[coordinate]
            predecessor_draft = candidate.draft_by_output_key_root[
                predecessor_slot.output_key.key_root
            ]
            changed_fields = _derive_changed_fields(
                predecessor_slot.version,
                write.successor_version,
            )
            predecessor_commitment = _version_root(
                predecessor_slot.version
            )
            successor_commitment = _version_root(
                write.successor_version
            )
            enrichment = TimelineVersionEnrichmentJoin(
                temporal_event_producer_root=event_producer.producer_root,
                creator_producer_root=predecessor_draft.producer.producer_root,
                address=write.address,
                before_version=predecessor_slot.version,
                after_version=write.successor_version,
                before_version_root=predecessor_commitment,
                after_version_root=successor_commitment,
                changed_fields=changed_fields,
                enrichment_join_root=_identity_hash(
                    {
                        "schema": _ENRICHMENT_JOIN_SCHEMA,
                        "temporal_event_producer_root": (
                            event_producer.producer_root
                        ),
                        "creator_producer_root": (
                            predecessor_draft.producer.producer_root
                        ),
                        "address": _project_address(
                            write.address
                        ),
                        "before_version_root": predecessor_commitment,
                        "after_version_root": successor_commitment,
                        "changed_fields": list(changed_fields),
                    }
                ),
            )
            updated_subject = _build_subject(
                output_role=predecessor_draft.output_role,
                address=write.address,
                producer=predecessor_draft.producer,
            )
            updated_draft = _TimelineProducedRowDraft(
                producer=predecessor_draft.producer,
                output_role=predecessor_draft.output_role,
                output_subject=updated_subject,
                address=write.address,
                initial_version=predecessor_draft.initial_version,
                final_version=write.successor_version,
                occurrence_handle=predecessor_slot.handle,
                enrichment_chain_root=enrichment.enrichment_join_root,
                _row_root=_row_root,
            )
            existing_collision = candidate.draft_by_output_key_root.get(
                updated_draft.output_key.key_root
            )
            if (
                existing_collision is not None
                and existing_collision is not predecessor_draft
            ):
                raise TimelineOutputKeyCollisionError(
                    output_key_root=updated_draft.output_key.key_root
                )
            old_row_root = predecessor_draft.row_root
            new_row_root = updated_draft.row_root
            creator_join_index = state.join_index_by_producer_root[
                predecessor_draft.producer.producer_root
            ]
            updated_creator_join = _replace_output_row(
                candidate.production_joins[creator_join_index],
                old_row_identity=predecessor_draft.row_identity,
                old_row_root=old_row_root,
                new_row_identity=updated_draft.row_identity,
                new_row_root=new_row_root,
            )
            temporal_join = (
                updated_creator_join
                if creator_join_index == join_index
                else candidate.production_joins[join_index]
            )
            updated_temporal_join = _add_enrichment(
                temporal_join,
                enrichment_join_root=enrichment.enrichment_join_root,
            )
            candidate.production_joins[creator_join_index] = updated_creator_join
            candidate.production_joins[join_index] = updated_temporal_join
            candidate._replace_row_draft(predecessor_draft, updated_draft)
            del candidate.draft_by_output_key_root[predecessor_draft.output_key.key_root]
            candidate.draft_by_output_key_root[updated_draft.output_key.key_root] = updated_draft
            predecessor_version_id = id(predecessor_slot.version)
            predecessor_handles = (
                candidate.handle_by_version_id[predecessor_version_id]
                if predecessor_version_id in candidate.handle_by_version_id
                else ()
            )
            if predecessor_handles.count(predecessor_slot.handle) != 1:
                raise ValueError(
                    "preflighted predecessor lost its exact occurrence handle"
                )
            successor_version_id = id(write.successor_version)
            remaining_predecessor_handles = tuple(
                handle
                for handle in predecessor_handles
                if handle != predecessor_slot.handle
            )
            if remaining_predecessor_handles:
                candidate.handle_by_version_id[predecessor_version_id] = (
                    remaining_predecessor_handles
                )
            else:
                del candidate.handle_by_version_id[predecessor_version_id]
            successor_handles = (
                candidate.handle_by_version_id[successor_version_id]
                if successor_version_id in candidate.handle_by_version_id
                else ()
            )
            if predecessor_slot.handle in successor_handles:
                raise ValueError(
                    "standalone-event replacement reused an occurrence handle"
                )
            candidate.handle_by_version_id[successor_version_id] = tuple(
                sorted((*successor_handles, predecessor_slot.handle))
            )
            slots[coordinate] = _MapVersionSlot(
                handle=predecessor_slot.handle,
                output_key=updated_draft.output_key,
                version=write.successor_version,
            )
            candidate.timelines[write.address] = ProvisionTimeline(
                address=write.address,
                versions=tuple(slot.version for slot in slots),
            )
            candidate.enrichment_joins.append(enrichment)
            transformation = TimelineSuccessorEnrichmentTransformation(
                writer_subject=subject,
                address=write.address,
                creator_producer_root=(
                    predecessor_draft.producer.producer_root
                ),
                predecessor_output_occurrence_id=(
                    predecessor_slot.output_key.key_root
                ),
                predecessor_version_commitment=predecessor_commitment,
                predecessor_version=predecessor_slot.version,
                successor_output_occurrence_id=updated_draft.output_key.key_root,
                successor_version_commitment=successor_commitment,
                successor_version=write.successor_version,
                changed_fields=changed_fields,
            )
            staged_receipts.append(
                TimelineTransformationWriterReceipt(
                    transformation=transformation,
                    coordinate_receipts=(
                        TimelineMapCoordinateReceipt(
                            address=write.address,
                            output_occurrence_id=(
                                predecessor_slot.output_key.key_root
                            ),
                            version_commitment=predecessor_commitment,
                            before_coordinate=coordinate,
                            after_coordinate=None,
                        ),
                        TimelineMapCoordinateReceipt(
                            address=write.address,
                            output_occurrence_id=updated_draft.output_key.key_root,
                            version_commitment=successor_commitment,
                            before_coordinate=None,
                            after_coordinate=coordinate,
                        ),
                    ),
                )
            )

        applied = StandaloneEventPlanApplied(
            planning_outcome=outcome,
            transformation_receipts=tuple(staged_receipts),
        )
        self._publish_standalone_event_workspace(
            expected_state=state,
            candidate=candidate,
            application=applied,
            transformation_receipts=tuple(staged_receipts),
        )
        return applied





    def _slot_for_handle(
        self,
        address: LegalAddress,
        handle: int,
        *,
        state: _TimelineMapWorkspaceState | None = None,
    ) -> _MapVersionSlot:
        current = self._state if state is None else state
        slots = current.slots.get(address)
        if slots is None:
            raise ValueError("map occurrence handle has no current address")
        matches = tuple(slot for slot in slots if slot.handle == handle)
        if len(matches) != 1:
            raise ValueError("map occurrence handle does not resolve exactly once")
        (resolved_slot,) = matches
        return resolved_slot

    def _aligned_prior_slots(
        self,
        state: _TimelineMapWorkspaceState,
        address: LegalAddress,
    ) -> tuple[_MapVersionSlot, ...]:
        has_timeline = address in state.timelines
        has_slots = address in state.slots
        if has_timeline != has_slots:
            raise ValueError(
                "timeline landing requires an aligned map and slot population"
            )
        if not has_timeline:
            return ()
        timeline = state.timelines[address]
        slots = tuple(state.slots[address])
        if len(slots) != len(timeline.versions) or any(
            slot.version is not timeline.versions[coordinate]
            for coordinate, slot in enumerate(slots)
        ):
            raise ValueError(
                "timeline landing requires exact slot/version predecessors"
            )
        return slots

    def _fresh_landing_handle(
        self,
        state: _TimelineMapWorkspaceState,
        version: ProvisionVersion,
        _validate_version: Callable[[ProvisionVersion], None] = (
            _validate_final_version_carrier
        ),
    ) -> int:
        # Only landings advance ``next_handle`` (always past the handle they
        # allocate), so it is fresh by construction; finish totality rechecks
        # handle uniqueness and that it exceeds every live slot handle.
        _validate_version(version)
        handle = state.next_handle
        if type(handle) is not int or handle < 0:
            raise ValueError("timeline landing requires a non-negative next handle")
        return handle

    def _seed_base_version(
        self,
        *,
        address: LegalAddress,
        version: ProvisionVersion,
        producer: BaseVersionProducer,
        seed_kind: str,
        output_role: TimelineProducedVersionOutputRole,
        _build_subject: Callable[..., TimelineProducedVersionOutputSubject] = (
            _closed_output_subject_for_producer
        ),
        _row_root: Callable[..., str] = _compute_row_root,
        _prepare_landing: Callable[..., _PreparedMapVersionLanding] = (
            _prepare_map_version_landing
        ),
        _add_base_row: Callable[..., TimelineVersionProductionJoin] = (
            _production_join_with_base_row
        ),
    ) -> None:
        state = self._writable_state()
        _refuse_contribution_origin_at_alien_writer(version)
        require_exact_legal_address_projection(address)
        if type(producer) is not BaseVersionProducer:
            raise TypeError("producer must be an exact BaseVersionProducer")
        if producer.seed_kind != seed_kind:
            raise ValueError(
                f"base seed producer must have seed_kind {seed_kind!r}"
            )
        join_index = self._declared_join_index_for_producer(
            producer,
            state=state,
        )
        if state.production_joins[join_index].output_count != 0:
            raise ValueError(
                "a declared base producer seeds exactly one timeline version"
            )
        prior_slots = self._aligned_prior_slots(state, address)
        if prior_slots:
            raise ValueError(
                "base landing requires an empty timeline predecessor"
            )
        occurrence_handle = self._fresh_landing_handle(state, version)
        subject = _build_subject(
            output_role=output_role,
            address=address,
            producer=producer,
        )
        draft = _TimelineProducedRowDraft(
            producer=producer,
            output_role=output_role,
            output_subject=subject,
            address=address,
            initial_version=version,
            final_version=version,
            occurrence_handle=occurrence_handle,
            _row_root=_row_root,
        )
        output_key_root = draft.output_key.key_root
        if output_key_root in state.draft_by_output_key_root:
            raise TimelineOutputKeyCollisionError(
                output_key_root=output_key_root
            )
        row_root = draft.row_root
        prepared = _prepare_landing(
            address=address,
            version=version,
            output_key=draft.output_key,
            handle=draft.occurrence_handle,
            prior_slots=prior_slots,
            replace_prior_slots=True,
        )
        updated_join = _add_base_row(
            state.production_joins[join_index],
            row_identity=draft.row_identity,
            row_root=row_root,
        )
        candidate = state.detached()
        candidate.next_handle = occurrence_handle + 1
        candidate.slots[address] = list(prepared.slots)
        version_id = id(version)
        version_handles = (
            candidate.handle_by_version_id[version_id]
            if version_id in candidate.handle_by_version_id
            else ()
        )
        candidate.handle_by_version_id[version_id] = tuple(
            sorted((*version_handles, prepared.slot.handle))
        )
        candidate.timelines[address] = prepared.timeline
        candidate.draft_by_output_key_root[output_key_root] = draft
        candidate._append_row_draft(draft)
        candidate.production_joins[join_index] = updated_join
        self._publish_candidate(expected_state=state, candidate=candidate)

    @_within_version_root_scope
    def seed_base_structural_version(
        self,
        *,
        address: LegalAddress,
        version: ProvisionVersion,
        producer: BaseVersionProducer,
    ) -> None:
        self._writable_state()
        self._seed_base_version(
            address=address,
            version=version,
            producer=producer,
            seed_kind="structural",
            output_role=TimelineProducedVersionOutputRole.BASE_STRUCTURAL_SEED,
        )

    @_within_version_root_scope
    def seed_base_title_or_facet_version(
        self,
        *,
        address: LegalAddress,
        version: ProvisionVersion,
        producer: BaseVersionProducer,
    ) -> None:
        self._writable_state()
        self._seed_base_version(
            address=address,
            version=version,
            producer=producer,
            seed_kind="title_or_facet",
            output_role=TimelineProducedVersionOutputRole.BASE_TITLE_OR_FACET_SEED,
        )

    def _operation_producer(
        self,
        *,
        occurrence_coordinate: int,
        candidate_occurrence_root: str,
        operation_occurrence_root: str,
        execution_terminal_receipt_root: str,
    ) -> OperationVersionProducer:
        return OperationVersionProducer(
            input_occurrence_ref=TimelineInputOccurrenceRef(
                input_account_root=self._input_account_root,
                population_kind=TimelineInputPopulationKind.OPERATION_ROW,
                occurrence_coordinate=occurrence_coordinate,
            ),
            operation_occurrence_root=operation_occurrence_root,
            execution_terminal_receipt_root=execution_terminal_receipt_root,
            candidate_occurrence_root=candidate_occurrence_root,
        )

    def _land_operation_role(
        self,
        *,
        address: LegalAddress,
        version: ProvisionVersion,
        occurrence_coordinate: int,
        candidate_occurrence_root: str,
        operation_occurrence_root: str,
        execution_terminal_receipt_root: str,
        output_role: TimelineProducedVersionOutputRole,
        _build_subject: Callable[..., TimelineProducedVersionOutputSubject] = (
            _closed_output_subject_for_producer
        ),
        _row_root: Callable[..., str] = _compute_row_root,
        _prepare_landing: Callable[..., _PreparedMapVersionLanding] = (
            _prepare_map_version_landing
        ),
        _add_output_row: Callable[..., TimelineVersionProductionJoin] = (
            _production_join_with_output_row
        ),
    ) -> None:
        state = self._writable_state()
        _refuse_contribution_origin_at_alien_writer(version)
        require_exact_legal_address_projection(address)
        if output_role not in {
            TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
            TimelineProducedVersionOutputRole.PAYLOAD_DESCENDANT,
            TimelineProducedVersionOutputRole.RENUMBER_SOURCE,
            TimelineProducedVersionOutputRole.RENUMBER_DESTINATION,
            TimelineProducedVersionOutputRole.ANCESTOR_DERIVED_DESCENDANT,
        }:
            raise ValueError("operation landing received a non-operation output role")
        producer = self._operation_producer(
            occurrence_coordinate=occurrence_coordinate,
            candidate_occurrence_root=candidate_occurrence_root,
            operation_occurrence_root=operation_occurrence_root,
            execution_terminal_receipt_root=execution_terminal_receipt_root,
        )
        join_index = self._declared_join_index_for_producer(
            producer,
            state=state,
        )
        prior_slots = self._aligned_prior_slots(state, address)
        occurrence_handle = self._fresh_landing_handle(state, version)
        subject = _build_subject(
            output_role=output_role,
            address=address,
            producer=producer,
        )
        draft = _TimelineProducedRowDraft(
            producer=producer,
            output_role=output_role,
            output_subject=subject,
            address=address,
            initial_version=version,
            final_version=version,
            occurrence_handle=occurrence_handle,
            _row_root=_row_root,
        )
        output_key_root = draft.output_key.key_root
        if output_key_root in state.draft_by_output_key_root:
            raise TimelineOutputKeyCollisionError(
                output_key_root=output_key_root
            )
        row_root = draft.row_root
        prepared = _prepare_landing(
            address=address,
            version=version,
            output_key=draft.output_key,
            handle=draft.occurrence_handle,
            prior_slots=prior_slots,
            replace_prior_slots=False,
        )
        updated_join = _add_output_row(
            state.production_joins[join_index],
            row_identity=draft.row_identity,
            row_root=row_root,
        )
        candidate = state.detached()
        candidate.next_handle = occurrence_handle + 1
        candidate.slots[address] = list(prepared.slots)
        version_id = id(version)
        version_handles = (
            candidate.handle_by_version_id[version_id]
            if version_id in candidate.handle_by_version_id
            else ()
        )
        candidate.handle_by_version_id[version_id] = tuple(
            sorted((*version_handles, prepared.slot.handle))
        )
        candidate.timelines[address] = prepared.timeline
        candidate.draft_by_output_key_root[output_key_root] = draft
        candidate._append_row_draft(draft)
        candidate.production_joins[join_index] = updated_join
        self._publish_candidate(expected_state=state, candidate=candidate)

    @_within_version_root_scope
    def land_operation_primary(
        self,
        *,
        address: LegalAddress,
        version: ProvisionVersion,
        occurrence_coordinate: int,
        candidate_occurrence_root: str,
        operation_occurrence_root: str,
        execution_terminal_receipt_root: str,
    ) -> None:
        self._writable_state()
        self._land_operation_role(
            address=address,
            version=version,
            occurrence_coordinate=occurrence_coordinate,
            candidate_occurrence_root=candidate_occurrence_root,
            operation_occurrence_root=operation_occurrence_root,
            execution_terminal_receipt_root=execution_terminal_receipt_root,
            output_role=TimelineProducedVersionOutputRole.OPERATION_PRIMARY,
        )

    @_within_version_root_scope
    def land_payload_descendant(
        self,
        *,
        address: LegalAddress,
        version: ProvisionVersion,
        occurrence_coordinate: int,
        candidate_occurrence_root: str,
        operation_occurrence_root: str,
        execution_terminal_receipt_root: str,
    ) -> None:
        self._writable_state()
        self._land_operation_role(
            address=address,
            version=version,
            occurrence_coordinate=occurrence_coordinate,
            candidate_occurrence_root=candidate_occurrence_root,
            operation_occurrence_root=operation_occurrence_root,
            execution_terminal_receipt_root=execution_terminal_receipt_root,
            output_role=TimelineProducedVersionOutputRole.PAYLOAD_DESCENDANT,
        )

    @_within_version_root_scope
    def land_renumber_source(
        self,
        *,
        address: LegalAddress,
        version: ProvisionVersion,
        occurrence_coordinate: int,
        candidate_occurrence_root: str,
        operation_occurrence_root: str,
        execution_terminal_receipt_root: str,
    ) -> None:
        self._writable_state()
        self._land_operation_role(
            address=address,
            version=version,
            occurrence_coordinate=occurrence_coordinate,
            candidate_occurrence_root=candidate_occurrence_root,
            operation_occurrence_root=operation_occurrence_root,
            execution_terminal_receipt_root=execution_terminal_receipt_root,
            output_role=TimelineProducedVersionOutputRole.RENUMBER_SOURCE,
        )

    @_within_version_root_scope
    def land_renumber_destination(
        self,
        *,
        address: LegalAddress,
        version: ProvisionVersion,
        occurrence_coordinate: int,
        candidate_occurrence_root: str,
        operation_occurrence_root: str,
        execution_terminal_receipt_root: str,
    ) -> None:
        self._writable_state()
        self._land_operation_role(
            address=address,
            version=version,
            occurrence_coordinate=occurrence_coordinate,
            candidate_occurrence_root=candidate_occurrence_root,
            operation_occurrence_root=operation_occurrence_root,
            execution_terminal_receipt_root=execution_terminal_receipt_root,
            output_role=TimelineProducedVersionOutputRole.RENUMBER_DESTINATION,
        )

    @_within_version_root_scope
    def land_ancestor_derived_descendant(
        self,
        *,
        address: LegalAddress,
        version: ProvisionVersion,
        occurrence_coordinate: int,
        candidate_occurrence_root: str,
        operation_occurrence_root: str,
        execution_terminal_receipt_root: str,
    ) -> None:
        self._writable_state()
        self._land_operation_role(
            address=address,
            version=version,
            occurrence_coordinate=occurrence_coordinate,
            candidate_occurrence_root=candidate_occurrence_root,
            operation_occurrence_root=operation_occurrence_root,
            execution_terminal_receipt_root=execution_terminal_receipt_root,
            output_role=TimelineProducedVersionOutputRole.ANCESTOR_DERIVED_DESCENDANT,
        )

    @_within_version_root_scope
    def land_committed_contribution_primary(
        self,
        *,
        qualified_output: TimelineCommittedContributionPrimaryOutputDerivation,
        address: LegalAddress,
        version: ProvisionVersion,
        producer: CommittedContributionVersionProducer,
        _row_root: Callable[..., str] = _compute_row_root,
        _prepare_landing: Callable[..., _PreparedMapVersionLanding] = (
            _prepare_map_version_landing
        ),
        _add_output_row: Callable[..., TimelineVersionProductionJoin] = (
            _production_join_with_output_row
        ),
        _version_root: Callable[[ProvisionVersion], str] = (
            _provision_version_root
        ),
        _same_address: Callable[[LegalAddress, LegalAddress], bool] = (
            _same_identity_address
        ),
        _same_subject: Callable[
            [
                TimelineProducedVersionOutputSubject,
                TimelineProducedVersionOutputSubject,
            ],
            bool,
        ] = _same_output_subject_identity,
        _same_key: Callable[[OutputKey, OutputKey], bool] = (
            _same_output_key_identity
        ),
        _contribution_producer_type: type[CommittedContributionVersionProducer] = (
            CommittedContributionVersionProducer
        ),
        _contribution_origin_type: type[CommittedContributionWriteOrigin] = (
            CommittedContributionWriteOrigin
        ),
        _contribution_subject_type: type[
            TimelineCommittedContributionPrimaryOutputSubject
        ] = TimelineCommittedContributionPrimaryOutputSubject,
        _role: TimelineProducedVersionOutputRole = (
            TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY
        ),
    ) -> None:
        from lawvm.core.timeline_results import (
            TimelineCommittedContributionPrimaryOutputDerivation,
        )

        state = self._writable_state()
        require_exact_legal_address_projection(address)
        if (
            type(qualified_output)
            is not TimelineCommittedContributionPrimaryOutputDerivation
        ):
            raise TypeError(
                "land_committed_contribution_primary requires an exact "
                "TimelineCommittedContributionPrimaryOutputDerivation"
            )
        if type(producer) is not _contribution_producer_type:
            raise TypeError(
                "land_committed_contribution_primary requires an exact "
                "CommittedContributionVersionProducer"
            )
        if type(version.replay_origin) is not _contribution_origin_type:
            raise TypeError(
                "committed-contribution landing requires an exact "
                "CommittedContributionWriteOrigin"
            )
        origin = version.replay_origin
        if producer.producer_root != qualified_output.producer_root:
            raise ValueError(
                "qualified contribution primary output producer root mismatch"
            )
        if origin.contribution_producer_root != producer.producer_root:
            raise ValueError(
                "committed-contribution origin producer root does not match "
                "the declared contribution producer"
            )
        if not _same_address(qualified_output.address, address):
            raise ValueError(
                "qualified contribution primary output address mismatch"
            )
        if address.path != origin.resolved_target_path:
            raise ValueError(
                "committed-contribution landing address must match "
                "origin.resolved_target_path"
            )
        if version.source is not None:
            raise ValueError(
                "committed-contribution landing requires version.source is None"
            )
        if version.snapshot_ownership != "complete_subtree":
            raise ValueError(
                "committed-contribution landing requires "
                "snapshot_ownership complete_subtree"
            )
        version_root = _version_root(version)
        if qualified_output.candidate_version_root != version_root:
            raise ValueError(
                "qualified contribution primary output candidate mismatch"
            )
        subject = qualified_output.output_subject
        if type(subject) is not _contribution_subject_type:
            raise TypeError(
                "qualified contribution primary output subject must be an exact "
                "TimelineCommittedContributionPrimaryOutputSubject"
            )
        if (
            not _same_address(subject.address, address)
            or subject.candidate_version_root != version_root
            or subject.contribution_occurrence_root
            != producer.contribution_occurrence_root
        ):
            raise ValueError(
                "qualified contribution primary output subject mismatch"
            )
        output_key = qualified_output.output_key
        if (
            output_key.producer_root != producer.producer_root
            or output_key.output_role is not _role
            or output_key.output_subject_identity_root != subject.identity_root
            or not _same_address(output_key.address, address)
            or output_key.final_version_root != version_root
        ):
            raise ValueError(
                "qualified contribution primary output key mismatch"
            )
        join_index = self._declared_join_index_for_producer(
            producer,
            state=state,
        )
        prior_slots = self._aligned_prior_slots(state, address)
        occurrence_handle = self._fresh_landing_handle(state, version)
        draft = _TimelineProducedRowDraft(
            producer=producer,
            output_role=_role,
            output_subject=subject,
            address=address,
            initial_version=version,
            final_version=version,
            occurrence_handle=occurrence_handle,
            _row_root=_row_root,
        )
        if not _same_subject(draft.output_subject, subject):
            raise ValueError(
                "qualified contribution primary output subject mismatch"
            )
        if not _same_key(draft.output_key, output_key):
            raise ValueError(
                "qualified contribution primary output key mismatch"
            )
        output_key_root = draft.output_key.key_root
        if output_key_root in state.draft_by_output_key_root:
            raise TimelineOutputKeyCollisionError(
                output_key_root=output_key_root
            )
        if state.production_joins[join_index].output_count != 0:
            raise ValueError(
                "a declared contribution producer lands exactly one primary output"
            )
        row_root = draft.row_root
        prepared = _prepare_landing(
            address=address,
            version=version,
            output_key=draft.output_key,
            handle=draft.occurrence_handle,
            prior_slots=prior_slots,
            replace_prior_slots=False,
        )
        updated_join = _add_output_row(
            state.production_joins[join_index],
            row_identity=draft.row_identity,
            row_root=row_root,
        )
        candidate = state.detached()
        candidate.next_handle = occurrence_handle + 1
        candidate.slots[address] = list(prepared.slots)
        version_id = id(version)
        version_handles = (
            candidate.handle_by_version_id[version_id]
            if version_id in candidate.handle_by_version_id
            else ()
        )
        candidate.handle_by_version_id[version_id] = tuple(
            sorted((*version_handles, prepared.slot.handle))
        )
        candidate.timelines[address] = prepared.timeline
        candidate.draft_by_output_key_root[output_key_root] = draft
        candidate._append_row_draft(draft)
        candidate.production_joins[join_index] = updated_join
        self._publish_candidate(expected_state=state, candidate=candidate)

    @_within_version_root_scope
    def land_temporal_event_output(
        self,
        *,
        address: LegalAddress,
        version: ProvisionVersion,
        event_occurrence_ref: TimelineInputOccurrenceRef,
        event_occurrence_root: str,
        _build_subject: Callable[..., TimelineProducedVersionOutputSubject] = (
            _closed_output_subject_for_producer
        ),
        _row_root: Callable[..., str] = _compute_row_root,
        _prepare_landing: Callable[..., _PreparedMapVersionLanding] = (
            _prepare_map_version_landing
        ),
        _add_output_row: Callable[..., TimelineVersionProductionJoin] = (
            _production_join_with_output_row
        ),
    ) -> None:
        state = self._writable_state()
        _refuse_contribution_origin_at_alien_writer(version)
        require_exact_legal_address_projection(address)
        if type(event_occurrence_ref) is not TimelineInputOccurrenceRef:
            raise TypeError("event_occurrence_ref must be TimelineInputOccurrenceRef")
        producer = TemporalEventVersionProducer(
            event_occurrence_ref=event_occurrence_ref,
            event_occurrence_root=event_occurrence_root,
        )
        join_index = self._declared_join_index_for_producer(
            producer,
            state=state,
        )
        prior_slots = self._aligned_prior_slots(state, address)
        occurrence_handle = self._fresh_landing_handle(state, version)
        subject = _build_subject(
            output_role=TimelineProducedVersionOutputRole.TEMPORAL_EVENT_OUTPUT,
            address=address,
            producer=producer,
        )
        draft = _TimelineProducedRowDraft(
            producer=producer,
            output_role=TimelineProducedVersionOutputRole.TEMPORAL_EVENT_OUTPUT,
            output_subject=subject,
            address=address,
            initial_version=version,
            final_version=version,
            occurrence_handle=occurrence_handle,
            _row_root=_row_root,
        )
        output_key_root = draft.output_key.key_root
        if output_key_root in state.draft_by_output_key_root:
            raise TimelineOutputKeyCollisionError(
                output_key_root=output_key_root
            )
        row_root = draft.row_root
        prepared = _prepare_landing(
            address=address,
            version=version,
            output_key=draft.output_key,
            handle=draft.occurrence_handle,
            prior_slots=prior_slots,
            replace_prior_slots=False,
        )
        updated_join = _add_output_row(
            state.production_joins[join_index],
            row_identity=draft.row_identity,
            row_root=row_root,
        )
        candidate = state.detached()
        candidate.next_handle = occurrence_handle + 1
        candidate.slots[address] = list(prepared.slots)
        version_id = id(version)
        version_handles = (
            candidate.handle_by_version_id[version_id]
            if version_id in candidate.handle_by_version_id
            else ()
        )
        candidate.handle_by_version_id[version_id] = tuple(
            sorted((*version_handles, prepared.slot.handle))
        )
        candidate.timelines[address] = prepared.timeline
        candidate.draft_by_output_key_root[output_key_root] = draft
        candidate._append_row_draft(draft)
        candidate.production_joins[join_index] = updated_join
        self._publish_candidate(expected_state=state, candidate=candidate)

    @_within_version_root_scope
    def enrich_landed_version(
        self,
        *,
        address: LegalAddress,
        occurrence_handle: int,
        before_version: ProvisionVersion,
        after_version: ProvisionVersion,
        temporal_event_producer: TemporalEventVersionProducer,
        creator_producer_root: str,
        _same_address: Callable[[LegalAddress, LegalAddress], bool] = (
            _same_identity_address
        ),
        _same_output_key: Callable[[OutputKey, OutputKey], bool] = (
            _same_output_key_identity
        ),
        _derive_changed_fields: Callable[
            [ProvisionVersion, ProvisionVersion], tuple[str, ...]
        ] = _enrichment_changed_fields,
        _version_root: Callable[[ProvisionVersion], str] = (
            _provision_version_root
        ),
        _validate_version: Callable[[ProvisionVersion], None] = (
            _validate_final_version_carrier
        ),
        _same_version: Callable[
            [ProvisionVersion, ProvisionVersion], bool
        ] = _same_enrichment_version_projection,
        _project_address: Callable[[LegalAddress], JsonValue] = (
            _closed_address_projection_value
        ),
        _enrichment_join_type: type[TimelineVersionEnrichmentJoin] = (
            TimelineVersionEnrichmentJoin
        ),
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _build_subject: Callable[..., TimelineProducedVersionOutputSubject] = (
            _closed_output_subject_for_producer
        ),
        _row_root: Callable[..., str] = _compute_row_root,
        _replace_output_row: Callable[..., TimelineVersionProductionJoin] = (
            _production_join_replacing_output_row
        ),
        _add_enrichment: Callable[..., TimelineVersionProductionJoin] = (
            _production_join_with_enrichment
        ),
        _enrichment_schema: str = _ENRICHMENT_JOIN_SCHEMA,
    ) -> None:
        state = self._writable_state()
        _refuse_contribution_origin_at_alien_writer(before_version)
        _refuse_contribution_origin_at_alien_writer(after_version)
        require_exact_legal_address_projection(address)
        if type(temporal_event_producer) is not TemporalEventVersionProducer:
            raise TypeError(
                "temporal enrichment requires an exact TemporalEventVersionProducer"
            )
        join_index = self._declared_join_index_for_producer(
            temporal_event_producer,
            state=state,
        )
        matching_drafts = tuple(
            existing
            for existing in state.row_drafts
            if existing.occurrence_handle == occurrence_handle
        )
        if len(matching_drafts) != 1:
            raise ValueError("enrichment requires an existing creator-owned draft")
        (draft,) = matching_drafts
        if not _same_address(draft.address, address):
            raise ValueError("enrichment address does not match its creator draft")
        _require_root(creator_producer_root)
        if draft.producer.producer_root != creator_producer_root:
            raise ValueError("enrichment creator root does not match its creator draft")
        current_slot = self._slot_for_handle(
            address,
            occurrence_handle,
            state=state,
        )
        if not _same_output_key(current_slot.output_key, draft.output_key):
            raise ValueError("enrichment current slot does not join its creator draft")
        _validate_version(before_version)
        _validate_version(after_version)
        if not _same_version(
            current_slot.version,
            before_version,
        ) or not _same_version(
            draft.final_version,
            before_version,
        ):
            raise ValueError(
                "enrichment before_version does not match the exact current slot "
                "version under canonical projection"
            )
        predecessor_version_id = id(current_slot.version)
        predecessor_handles = (
            state.handle_by_version_id[predecessor_version_id]
            if predecessor_version_id in state.handle_by_version_id
            else ()
        )
        if predecessor_handles.count(occurrence_handle) != 1:
            raise ValueError(
                "enrichment before_version has a stale occurrence handle"
            )
        successor_version_id = id(after_version)
        changed_fields = _derive_changed_fields(before_version, after_version)
        before_root = _version_root(before_version)
        enrichment = _enrichment_join_type(
            temporal_event_producer_root=temporal_event_producer.producer_root,
            creator_producer_root=creator_producer_root,
            address=address,
            before_version=before_version,
            after_version=after_version,
            before_version_root=before_root,
            after_version_root=_version_root(after_version),
            changed_fields=changed_fields,
            enrichment_join_root=_identity_hash(
                {
                    "schema": _enrichment_schema,
                    "temporal_event_producer_root": temporal_event_producer.producer_root,
                    "creator_producer_root": creator_producer_root,
                    "address": _project_address(address),
                    "before_version_root": before_root,
                    "after_version_root": _version_root(after_version),
                    "changed_fields": list(changed_fields),
                }
            ),
        )
        subject = _build_subject(
            output_role=draft.output_role,
            address=address,
            producer=draft.producer,
        )
        updated = _TimelineProducedRowDraft(
            producer=draft.producer,
            output_role=draft.output_role,
            output_subject=subject,
            address=address,
            initial_version=draft.initial_version,
            final_version=after_version,
            occurrence_handle=occurrence_handle,
            enrichment_chain_root=enrichment.enrichment_join_root,
            _row_root=_row_root,
        )
        updated_key_root = updated.output_key.key_root
        if updated_key_root in state.draft_by_output_key_root:
            existing = state.draft_by_output_key_root[updated_key_root]
            if existing is not draft:
                raise TimelineOutputKeyCollisionError(
                    output_key_root=updated_key_root
                )
        old_row_root = draft.row_root
        new_row_root = updated.row_root
        creator_join_index = self._declared_join_index_for_producer(
            draft.producer,
            state=state,
        )
        updated_creator_join = _replace_output_row(
            state.production_joins[creator_join_index],
            old_row_identity=draft.row_identity,
            old_row_root=old_row_root,
            new_row_identity=updated.row_identity,
            new_row_root=new_row_root,
        )
        temporal_join = (
            updated_creator_join
            if creator_join_index == join_index
            else state.production_joins[join_index]
        )
        updated_temporal_join = _add_enrichment(
            temporal_join,
            enrichment_join_root=enrichment.enrichment_join_root,
        )
        slot_coordinates = tuple(
            coordinate
            for coordinate, slot in enumerate(state.slots[address])
            if slot.handle == occurrence_handle
        )
        if len(slot_coordinates) != 1:
            raise ValueError(
                "enrichment occurrence handle does not resolve to one coordinate"
            )
        (slot_coordinate,) = slot_coordinates
        transformation_receipt = TimelineTransformationWriterReceipt(
            transformation=TimelineSuccessorEnrichmentTransformation(
                writer_subject=TimelineEnrichmentWriterSubject(
                    temporal_event_producer=temporal_event_producer,
                    creator_producer_root=creator_producer_root,
                ),
                address=address,
                creator_producer_root=creator_producer_root,
                predecessor_output_occurrence_id=draft.output_key.key_root,
                predecessor_version_commitment=before_root,
                predecessor_version=before_version,
                successor_output_occurrence_id=updated.output_key.key_root,
                successor_version_commitment=_version_root(after_version),
                successor_version=after_version,
                changed_fields=changed_fields,
            ),
            coordinate_receipts=(
                TimelineMapCoordinateReceipt(
                    address=address,
                    output_occurrence_id=draft.output_key.key_root,
                    version_commitment=before_root,
                    before_coordinate=slot_coordinate,
                    after_coordinate=None,
                ),
                TimelineMapCoordinateReceipt(
                    address=address,
                    output_occurrence_id=updated.output_key.key_root,
                    version_commitment=_version_root(after_version),
                    before_coordinate=None,
                    after_coordinate=slot_coordinate,
                ),
            ),
        )
        replacement_slot = _MapVersionSlot(
            handle=occurrence_handle,
            output_key=updated.output_key,
            version=after_version,
        )
        replacement_slots = list(state.slots[address])
        replacement_slots[slot_coordinate] = replacement_slot
        replacement_timeline = ProvisionTimeline(
            address=address,
            versions=tuple(slot.version for slot in replacement_slots),
        )
        candidate = state.detached()
        candidate.slots[address] = replacement_slots
        remaining_predecessor_handles = tuple(
            handle for handle in predecessor_handles if handle != occurrence_handle
        )
        if remaining_predecessor_handles:
            candidate.handle_by_version_id[predecessor_version_id] = (
                remaining_predecessor_handles
            )
        else:
            del candidate.handle_by_version_id[predecessor_version_id]
        successor_handles = (
            candidate.handle_by_version_id[successor_version_id]
            if successor_version_id in candidate.handle_by_version_id
            else ()
        )
        if occurrence_handle in successor_handles:
            raise ValueError(
                "enrichment successor reused the current occurrence handle"
            )
        candidate.handle_by_version_id[successor_version_id] = tuple(
            sorted((*successor_handles, occurrence_handle))
        )
        candidate.timelines[address] = replacement_timeline
        candidate.enrichment_joins.append(enrichment)
        del candidate.draft_by_output_key_root[draft.output_key.key_root]
        candidate.draft_by_output_key_root[updated_key_root] = updated
        candidate._replace_row_draft(draft, updated)
        candidate.production_joins[creator_join_index] = updated_creator_join
        candidate.production_joins[join_index] = updated_temporal_join
        candidate.transformation_receipts.append(transformation_receipt)
        self._publish_candidate(expected_state=state, candidate=candidate)


    def _prepare_chronological_reseal(
        self,
        state: _TimelineMapWorkspaceState,
        address: LegalAddress,
        *,
        version_root: Callable[[ProvisionVersion], str],
    ) -> _PreparedChronologicalReseal | None:
        timeline = state.timelines.get(address)
        if timeline is None:
            return None
        if state.declared_producers is None:
            raise ValueError("chronological resealing requires a declared producer population")
        slots = self._aligned_prior_slots(state, address)
        reordered = tuple(
            sorted(
                slots,
                key=lambda slot: (
                    slot.version.effective,
                    slot.version.enacted,
                ),
            )
        )
        resealed = ProvisionTimeline(
            address=timeline.address,
            versions=tuple(slot.version for slot in reordered),
        )
        before_output_ids = tuple(slot.output_key.key_root for slot in slots)
        after_output_ids = tuple(slot.output_key.key_root for slot in reordered)
        if before_output_ids == after_output_ids:
            return None
        before_commitments = tuple(version_root(slot.version) for slot in slots)
        after_commitments = tuple(version_root(slot.version) for slot in reordered)
        before_coordinate_by_output = {slot.output_key.key_root: coordinate for coordinate, slot in enumerate(slots)}
        transformation = TimelineChronologicalResealingTransformation(
            writer_subject=TimelineChronologicalResealWriterSubject(
                declared_producer_population_root=(state.declared_producers.population_root)
            ),
            address=address,
            before_output_occurrence_ids=before_output_ids,
            before_version_commitments=before_commitments,
            after_output_occurrence_ids=after_output_ids,
            after_version_commitments=after_commitments,
        )
        receipt = TimelineTransformationWriterReceipt(
            transformation=transformation,
            coordinate_receipts=tuple(
                TimelineMapCoordinateReceipt(
                    address=address,
                    output_occurrence_id=slot.output_key.key_root,
                    version_commitment=version_root(slot.version),
                    before_coordinate=before_coordinate_by_output[slot.output_key.key_root],
                    after_coordinate=coordinate,
                )
                for coordinate, slot in enumerate(reordered)
            ),
        )
        return _PreparedChronologicalReseal(
            address=address,
            slots=reordered,
            timeline=resealed,
            receipt=receipt,
        )

    @_within_version_root_scope
    def reseal_chronological_order(
        self,
        address: LegalAddress,
        *,
        _version_root: Callable[[ProvisionVersion], str] = (
            _provision_version_root
        ),
    ) -> None:
        state = self._writable_state()
        require_exact_legal_address_projection(address)
        prepared = self._prepare_chronological_reseal(
            state,
            address,
            version_root=_version_root,
        )
        if prepared is None:
            return
        candidate = state.detached()
        candidate.slots[address] = list(prepared.slots)
        candidate.timelines[address] = prepared.timeline
        candidate.transformation_receipts.append(prepared.receipt)
        self._publish_candidate(expected_state=state, candidate=candidate)

    @_within_version_root_scope
    def reseal_all_chronological_orders(
        self,
        _version_root: Callable[[ProvisionVersion], str] = (
            _provision_version_root
        ),
    ) -> None:
        state = self._writable_state()
        prepared_rows = tuple(
            prepared
            for address in tuple(state.timelines)
            if (
                prepared := self._prepare_chronological_reseal(
                    state,
                    address,
                    version_root=_version_root,
                )
            )
            is not None
        )
        if not prepared_rows:
            return
        candidate = state.detached()
        for prepared in prepared_rows:
            candidate.slots[prepared.address] = list(prepared.slots)
            candidate.timelines[prepared.address] = prepared.timeline
            candidate.transformation_receipts.append(prepared.receipt)
        self._publish_candidate(expected_state=state, candidate=candidate)

    @_within_version_root_scope
    def finish(
        self,
        _validate_timeline_map: Callable[
            [Mapping[LegalAddress, ProvisionTimeline]], None
        ] = _require_timeline_map_key_address_join,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _reconcile: Callable[..., tuple[TimelineVersionReconciliationReceipt, ...]] = (
            _build_reconciliation_receipts
        ),
        _require_totality: Callable[..., None] = (
            _require_workspace_production_join_totality
        ),
        _freeze_product: Callable[..., TimelineFrozenOutputProduct] = (
            _freeze_timeline_output_product
        ),
        _detach_serving: Callable[
            [Mapping[LegalAddress, ProvisionTimeline]],
            Mapping[LegalAddress, ProvisionTimeline],
        ] = _detach_timeline_serving_map,
        _produced_population_schema: str = _PRODUCED_VERSION_POPULATION_SCHEMA,
        _production_schema: str = _PRODUCTION_JOIN_SCHEMA,
        _enrichment_schema: str = _ENRICHMENT_JOIN_SCHEMA,
        _reconciliation_schema: str = _RECONCILIATION_RECEIPT_SCHEMA,
        _checked_history_input_zero_only_schema: str = (
            TIMELINE_CHECKED_TRANSITION_HISTORY_INPUT_ZERO_ONLY_FROZEN_SCHEMA
        ),
    ) -> TimelineMapWorkspaceFinishBundle:
        if self._finished:
            raise RuntimeError("TimelineMapWorkspace.finish is one-shot")
        state = self._writable_state()
        declared_producers = state.declared_producers
        if declared_producers is None:
            raise ValueError(
                "TimelineMapWorkspace.finish requires a declared producer population"
            )
        candidate = state.detached_for_finish()
        validation_state = candidate.detached()
        _validate_timeline_map(validation_state.timelines)
        totality_state = candidate.detached_for_finish()
        _require_totality(
            declared_population=declared_producers,
            timelines=totality_state.timelines,
            slots=totality_state.slots,
            row_drafts=totality_state.row_drafts,
            production_joins=totality_state.production_joins,
            enrichment_joins=totality_state.enrichment_joins,
            draft_by_output_key_root=(
                totality_state.draft_by_output_key_root
            ),
            next_handle=totality_state.next_handle,
            handle_by_version_id=totality_state.handle_by_version_id,
            join_index_by_producer_root=(
                totality_state.join_index_by_producer_root
            ),
        )
        canonical_drafts = tuple(
            sorted(candidate.row_drafts, key=lambda draft: draft.row_root)
        )
        rows: list[TimelineProducedVersionRow] = []
        for coordinate, draft in enumerate(canonical_drafts):
            row = TimelineProducedVersionRow(
                producer=draft.producer,
                output_role=draft.output_role,
                output_subject=draft.output_subject,
                output_key=draft.output_key,
                address=draft.address,
                initial_version=draft.initial_version,
                final_version=draft.final_version,
                row_identity=draft.row_identity,
                row_root=draft.row_root,
                population_coordinate=coordinate,
                enrichment_chain_root=draft.enrichment_chain_root,
            )
            rows.append(row)
        population = TimelineProducedVersionPopulation(
            rows=tuple(rows),
            row_count=len(rows),
            population_root=_identity_hash(
                {
                    "schema": _produced_population_schema,
                    "row_roots": sorted(row.row_root for row in rows),
                }
            ),
        )
        reconciliation_slots = {
            address: list(address_slots)
            for address, address_slots in candidate.slots.items()
        }
        reconciliation = _reconcile(reconciliation_slots, population)
        production_joins = tuple(
            sorted(candidate.production_joins, key=lambda join: join.join_root)
        )
        enrichment_joins = tuple(
            sorted(
                candidate.enrichment_joins,
                key=lambda join: join.enrichment_join_root,
            )
        )
        production_root = _identity_hash(
            {
                "schema": _production_schema + ".population",
                "join_roots": [join.join_root for join in production_joins],
            }
        )
        enrichment_root = _identity_hash(
            {
                "schema": _enrichment_schema + ".population",
                "join_roots": [
                    join.enrichment_join_root for join in enrichment_joins
                ],
            }
        )
        joins = TimelineProducedVersionJoinPopulations(
            production_joins=production_joins,
            production_join_population_root=production_root,
            enrichment_joins=enrichment_joins,
            enrichment_join_population_root=enrichment_root,
            reconciliation_receipts=reconciliation,
            reconciliation_receipt_population_root=_identity_hash(
                {
                    "schema": _reconciliation_schema + ".population",
                    "receipt_roots": [
                        receipt.receipt_root for receipt in reconciliation
                    ],
                }
            ),
        )
        serving_timelines = _detach_serving(candidate.timelines)
        zero_output_receipts: tuple[
            "TimelineCommittedContributionZeroOutputReceipt", ...
        ] = ()
        history_input_projection: dict[str, JsonValue] | None = None
        history_accounts = candidate.contribution_history_input_accounts
        history_composition_projection = candidate.history_composition_projection
        history_composition_expectation = candidate.history_composition_expectation
        zero_wave_influence_composition = False
        ordinary_history_composition = False
        if history_composition_projection is not None:
            expected_waves_probe = history_composition_projection.get("waves")
            if history_composition_projection.get('schema') == (
                'timeline.ordinary_history_composition_output.v1'
            ):
                ordinary_history_composition = True
            elif (
                type(expected_waves_probe) is list
                and len(expected_waves_probe) == 0
                and (
                    type(
                        history_composition_projection.get(
                            "retained_unresolved_influence"
                        )
                    )
                    is dict
                    or type(
                        history_composition_projection.get(
                            "retained_unresolved_influences"
                        )
                    )
                    is dict
                )
            ):
                zero_wave_influence_composition = True
        if ordinary_history_composition:
            if (
                type(history_composition_projection) is not dict
                or type(history_composition_expectation) is not bytes
            ):
                raise TypeError(
                    'ordinary-history composition finish requires its retained prewrite projection'
                )
            if declared_producers.committed_contribution:
                raise ValueError(
                    'ordinary-history composition refuses committed contribution producers'
                )
            if history_accounts is not None and (
                type(history_accounts) is not tuple or history_accounts
            ):
                raise ValueError(
                    'ordinary-history composition refuses retained wave accounts'
                )
        elif zero_wave_influence_composition:
            if (
                type(history_composition_projection) is not dict
                or type(history_composition_expectation) is not bytes
            ):
                raise TypeError(
                    "zero-wave influence composition finish requires its retained prewrite projection"
                )
            if declared_producers.committed_contribution:
                raise ValueError(
                    "zero-wave influence composition refuses committed contribution producers"
                )
            if history_accounts is not None and (
                type(history_accounts) is not tuple or history_accounts
            ):
                raise ValueError(
                    "zero-wave influence composition refuses retained wave accounts"
                )
        elif declared_producers.committed_contribution or history_accounts is not None:
            from lawvm.core.timeline_results import (
                TimelineCheckedTransitionHistoryInputAccount,
                contribution_checked_transition_history_input_projection,
                contribution_zero_output_receipts_projection,
                contribution_zero_output_receipts_from_terminals,
                contribution_zero_output_terminals_from_account,
            )

            if history_accounts is None or type(history_accounts) is not tuple or not history_accounts:
                raise ValueError(
                    "checked-history output requires retained Core-neutral wave accounts"
                )
            if any(
                type(account) is not TimelineCheckedTransitionHistoryInputAccount
                for account in history_accounts
            ):
                raise TypeError("checked-history waves require exact Core-neutral accounts")
            if history_composition_projection is not None:
                if (
                    type(history_composition_projection) is not dict
                    or type(history_composition_expectation) is not bytes
                ):
                    raise TypeError("composition finish requires its retained prewrite projection")
                expected_waves = history_composition_projection.get("waves")
                if type(expected_waves) is not list or len(expected_waves) != len(history_accounts):
                    raise ValueError("composition output wave count differs from retained accounts")
                for index, (account, expected_wave) in enumerate(
                    zip(history_accounts, expected_waves, strict=True)
                ):
                    if account.committed_version_terminal_count and not declared_producers.committed_contribution:
                        raise ValueError("zero-only composition refuses committed terminals")
                    history_projection = contribution_checked_transition_history_input_projection(
                        account,
                        _schema="timeline.checked_transition_history_input.frozen.v4",
                    )
                    receipts = contribution_zero_output_receipts_from_terminals(
                        contribution_zero_output_terminals_from_account(account)
                    )
                    receipts_projection = contribution_zero_output_receipts_projection(
                        receipts
                    )
                    if (
                        type(expected_wave) is not dict
                    ):
                        raise ValueError(
                            "finished per-wave history differs from its prewrite expectation "
                            f"at waves[{index}]"
                        )
                    if (
                        dict.get(expected_wave, "history_input")
                        != history_projection
                        or dict.get(expected_wave, "zero_output_receipts")
                        != receipts_projection
                        or dict.get(expected_wave, "history_input_account_root")
                        != account.history_input_account_root
                    ):
                        raise ValueError(
                            "finished per-wave history differs from its prewrite expectation "
                            f"at waves[{index}]"
                        )
            elif len(history_accounts) == 1:
                history_account = history_accounts[0]
                if (
                    not declared_producers.committed_contribution
                    and history_account.committed_version_terminal_count != 0
                ):
                    raise ValueError(
                        "zero-only checked-history output refuses committed terminals"
                    )
                zero_output_receipts = contribution_zero_output_receipts_from_terminals(
                    contribution_zero_output_terminals_from_account(history_account)
                )
                history_schema = (
                    _checked_history_input_zero_only_schema
                    if not declared_producers.committed_contribution
                    else "timeline.checked_transition_history_input.frozen.v4"
                )
                history_input_projection = contribution_checked_transition_history_input_projection(
                    history_account,
                    _schema=history_schema,
                )
            else:
                raise ValueError("multiple history accounts require a checked composition")
        elif history_composition_projection is not None:
            raise ValueError("history composition requires retained wave accounts")
        frozen_product = _freeze_product(
            timelines=serving_timelines,
            slots=candidate.slots,
            declared_population=declared_producers,
            produced_population=population,
            join_populations=joins,
            standalone_event_applications=tuple(
                candidate.standalone_event_applications
            ),
            transformation_receipts=tuple(candidate.transformation_receipts),
            contribution_zero_output_receipts=zero_output_receipts,
            contribution_history_input_projection=history_input_projection,
            contribution_history_composition_projection=(
                history_composition_projection
            ),
            contribution_history_composition_expectation=(
                history_composition_expectation
            ),
        )
        bundle = TimelineMapWorkspaceFinishBundle(
            timelines=serving_timelines,
            produced_version_population=population,
            join_populations=joins,
            frozen_product=frozen_product,
            standalone_event_applications=tuple(
                candidate.standalone_event_applications
            ),
            transformation_receipts=tuple(candidate.transformation_receipts),
        )
        self._publish_candidate(expected_state=state, candidate=candidate)
        self._finished = True
        self._version_roots = None
        return bundle


def _indexed_version_joins_enrichment_chain(
    indexed_version: ProvisionVersion,
    timeline_versions: Sequence[ProvisionVersion],
    enrichment_joins: Sequence[TimelineVersionEnrichmentJoin],
    _version_root: Callable[[ProvisionVersion], str] = (
        _provision_version_root
    ),
) -> bool:
    indexed_root = _version_root(indexed_version)
    timeline_roots = {
        _version_root(version) for version in timeline_versions
    }
    if indexed_root in timeline_roots:
        return True
    return any(
        join.before_version_root == indexed_root
        and join.after_version_root in timeline_roots
        for join in enrichment_joins
    )


def assemble_timeline_version_index(
    execution_account: TimelineVersionExecutionAccount,
    *,
    versions_by_address: Mapping[LegalAddress, _OwnedTimelineValue],
    enrichment_joins: Sequence[TimelineVersionEnrichmentJoin] = (),
    _joins_enrichment_chain: Callable[
        [
            ProvisionVersion,
            Sequence[ProvisionVersion],
            Sequence[TimelineVersionEnrichmentJoin],
        ],
        bool,
    ] = _indexed_version_joins_enrichment_chain,
    _versions_at: Callable[
        [Mapping[LegalAddress, _OwnedTimelineValue], LegalAddress],
        tuple[ProvisionVersion, ...],
    ] = _timeline_versions_at,
    _item_type: type[TimelineVersionIndexItem] = TimelineVersionIndexItem,
    _snapshot_ownership: Callable[
        [ProvisionVersion], TimelineSnapshotOwnership
    ] = classify_timeline_snapshot_ownership,
    _account_type: type[TimelineVersionIndexAccount] = TimelineVersionIndexAccount,
    _index_disposition_by_execution: Mapping[
        TimelineVersionExecutionDisposition, TimelineVersionIndexDisposition
    ] = _INDEX_DISPOSITION_BY_EXECUTION,
) -> TimelineVersionIndexAccount:
    """Index each executed bound version against the completed address map."""

    if type(execution_account) is not TimelineVersionExecutionAccount:
        raise TypeError(
            "execution_account must be an exact TimelineVersionExecutionAccount"
        )

    def _index_item(execution: TimelineVersionExecution) -> TimelineVersionIndexItem:
        if execution.disposition is TimelineVersionExecutionDisposition.EXECUTED:
            write_address = execution.write_address
            if write_address is None:
                raise ValueError("executed item must name the write address")
            landed = execution.deltas[0].version
            versions = _versions_at(versions_by_address, write_address)
            if not _joins_enrichment_chain(
                landed,
                versions,
                enrichment_joins,
            ):
                raise ValueError(
                    "executed version is not present at the write address"
                )
            return _item_type(
                execution=execution,
                disposition=TimelineVersionIndexDisposition.INDEXED,
                address=write_address,
                version=landed,
                snapshot_ownership=_snapshot_ownership(landed),
            )
        return _item_type(
            execution=execution,
            disposition=_index_disposition_by_execution[execution.disposition],
        )

    return _account_type(
        execution_account=execution_account,
        input_account_root=execution_account.input_account_root(),
        operation_items=tuple(
            _index_item(execution)
            for execution in execution_account.operation_executions
        ),
        event_items=tuple(
            _index_item(execution)
            for execution in execution_account.event_executions
        ),
    )

















# Exact existing lookup-key fields; this remains the same plain tuple and
# does not introduce a new retained snapshot/identity representation.
type _TimelineSnapshotOwnershipKey = tuple[
    tuple[tuple[str, str], ...],
    tuple[tuple[int, int], ...],
    str, str, str, str, str,
    Literal["permanent", "temporary"],
    int, str,
    tuple[tuple[str, tuple[str, ...]], ...],
]


def timeline_snapshot_ownership_key(
    address: LegalAddress,
    version: ProvisionVersion,
) -> _TimelineSnapshotOwnershipKey:
    """Stable selected-version key for snapshot-ownership lookup."""

    if type(address) is not LegalAddress:
        raise TypeError("address must be an exact LegalAddress")
    if type(version) is not ProvisionVersion:
        raise TypeError("version must be an exact ProvisionVersion")
    special = "" if address.special is None else address.special.value
    applicability = tuple(
        (predicate.dimension, tuple(sorted(predicate.includes)))
        for predicate in version.applicability
    )
    # The stored content hash is a cached projection of the owned content. A
    # carrier built without it must not collapse two different contents onto
    # one ownership key; fall back to the same canonical hash source the
    # compile path uses.
    content_hash = version.content_hash or irnode_content_hash(version.content)
    return (
        address.path,
        address.ordinals,
        special,
        address.root or "",
        version.effective,
        version.enacted,
        version.expires,
        version.variant_kind,
        version.operation_sequence,
        content_hash,
        applicability,
    )


def selected_timeline_snapshot_ownership(
    active_versions: Mapping[LegalAddress, ProvisionVersion],
    *,
    version_index_account: TimelineVersionIndexAccount | None = None,
    version_deltas: tuple[TimelineVersionDelta, ...] | None = None,
    timelines: Mapping[LegalAddress, ProvisionTimeline] | None = None,
    explicit: Mapping[LegalAddress, TimelineSnapshotOwnership] | None = None,
    _index_account_type: type[TimelineVersionIndexAccount] = (
        TimelineVersionIndexAccount
    ),
    _snapshot_key: Callable[
        [LegalAddress, ProvisionVersion], _TimelineSnapshotOwnershipKey
    ] = timeline_snapshot_ownership_key,
    _classify_snapshot: Callable[
        [ProvisionVersion], TimelineSnapshotOwnership
    ]
    | None = None,
) -> dict[LegalAddress, TimelineSnapshotOwnership]:
    """Resolve selected-address ownership from retained facts, then unclassified keys.

    A retained indexed or explicit fact is selected without calling the
    classifier for that key, including when a timeline also carries the
    version. Two retained facts that disagree for one key stay unresolved
    and are not replaced by a fresh class. Keys with no retained fact may
    still be classified from timeline versions; that path does not delete a
    retained fact. Materialization consumes this map.
    """

    if version_index_account is not None and version_deltas is not None:
        raise ValueError("snapshot ownership accepts either version_index_account or version_deltas, not both")
    if version_deltas is not None and type(version_deltas) is not tuple:
        raise TypeError("version_deltas must be an exact tuple")
    classify_snapshot = (
        classify_timeline_snapshot_ownership
        if _classify_snapshot is None
        else _classify_snapshot
    )
    facts: dict[_TimelineSnapshotOwnershipKey, TimelineSnapshotOwnership] = {}
    collisions: set[_TimelineSnapshotOwnershipKey] = set()
    retained = set()

    def _remember(
        key: _TimelineSnapshotOwnershipKey,
        ownership: TimelineSnapshotOwnership,
        *,
        retain: bool,
    ) -> None:
        if key in collisions:
            return
        current = facts.get(key)
        if current is None:
            facts[key] = ownership
            if retain:
                retained.add(key)
            return
        if current != ownership:
            facts.pop(key, None)
            retained.discard(key)
            collisions.add(key)

    if version_index_account is not None:
        if type(version_index_account) is not _index_account_type:
            raise TypeError(
                "version_index_account must be an exact TimelineVersionIndexAccount"
            )
        for item in (
            *version_index_account.operation_items,
            *version_index_account.event_items,
        ):
            if (
                type(item) is TimelineVersionIndexItem
                and item.disposition is not TimelineVersionIndexDisposition.INDEXED
            ):
                continue
            if (
                item.address is not None
                and item.version is not None
                and item.snapshot_ownership is not None
            ):
                _remember(
                    _snapshot_key(item.address, item.version),
                    item.snapshot_ownership,
                    retain=True,
                )
    if version_deltas is not None:
        for delta in version_deltas:
            if type(delta) is not TimelineVersionDelta:
                raise TypeError("version_deltas must contain exact TimelineVersionDelta values")
            if type(delta.address) is not LegalAddress or type(delta.version) is not ProvisionVersion:
                raise TypeError("version delta requires its exact address/version")
            # Name the retained fact from the actual landed version, using the
            # same codec as the former index. The injected fallback below must
            # not replace this fact with a class inferred from a final copy.
            _remember(
                _snapshot_key(delta.address, delta.version),
                classify_timeline_snapshot_ownership(delta.version),
                retain=True,
            )
    if explicit is not None:
        for address, ownership in explicit.items():
            if type(address) is not LegalAddress:
                raise TypeError("explicit ownership keys must be LegalAddress")
            if type(ownership) is not TimelineSnapshotOwnership:
                raise TypeError("explicit ownership values must be TimelineSnapshotOwnership")
            version = active_versions.get(address)
            if version is None:
                continue
            _remember(_snapshot_key(address, version), ownership, retain=True)
    if timelines is not None:
        for address, timeline in timelines.items():
            if type(timeline) is not ProvisionTimeline:
                raise TypeError("timelines must contain exact ProvisionTimeline values")
            for version in timeline.versions:
                key = _snapshot_key(address, version)
                if key in retained or key in collisions:
                    continue
                _remember(key, classify_snapshot(version), retain=False)
    selected: dict[LegalAddress, TimelineSnapshotOwnership] = {}
    if explicit is not None:
        for address, ownership in explicit.items():
            if address in active_versions:
                continue
            selected[address] = ownership
    for address, version in active_versions.items():
        if address in selected:
            continue
        key = _snapshot_key(address, version)
        # A retained fact is the selection. A collision of retained facts is
        # not reclassified into whichever class the selected version names.
        if key in collisions:
            selected[address] = TimelineSnapshotOwnership.UNRESOLVED
        elif key in facts:
            selected[address] = facts[key]
        else:
            selected[address] = classify_snapshot(version)
    return selected


def original_append_only_timeline_order(
    base: IRStatute,
    operations: tuple[LegalOperation, ...],
    events: tuple[TemporalEvent, ...],
    *,
    base_date: str,
    migrations: tuple[MigrationEvent, ...],
    authority_context: BranchContext,
    label_norm: Callable[[str], str] | None,
) -> tuple[int, ...] | None:
    """Admit the whole original append-only family before inspecting a candidate."""
    from lawvm.core.branch_authority import DEFAULT_ENACTED_CONTEXT
    from lawvm.core.temporal import FIXED_DATE_KIND, TemporalEventBindingMode
    from lawvm.core.timeline_addresses import _iter_nodes_with_address

    if not operations or base.supplements or migrations or authority_context != DEFAULT_ENACTED_CONTEXT:
        return None
    addresses = _iter_nodes_with_address(base.body)
    if label_norm is not None and any(
        label_norm(label) != label for address, _node in addresses for _kind, label in address.path
    ):
        return None
    if label_norm is not None and any(
        label_norm(label) != label for operation in operations for _kind, label in operation.target.path
    ):
        return None
    base_addresses = {address for address, _node in addresses}
    insert_targets = {operation.target for operation in operations if operation.action is StructuralAction.INSERT}
    operation_keys = []
    for operation in operations:
        source = operation.source
        if (
            source is None
            or not source.statute_id
            or not operation.group_id
            or branch_context_from_source(source) != DEFAULT_ENACTED_CONTEXT
            or operation.target.special is not None
            or operation.target.root is not None
            or any(kind == "schedule" for kind, _label in operation.target.path)
            or operation.applicability
            or operation.target_version_dependency is not None
            or operation.range_migration is not None
            or operation.destination is not None
            or _DETACHED_HORIZON_REPEAL_TAG in operation.provenance_tags
            or operation.action
            not in {
                StructuralAction.REPLACE,
                StructuralAction.INSERT,
                StructuralAction.REPEAL,
                StructuralAction.HEADING_REPLACE,
            }
            or (
                operation.action is not StructuralAction.INSERT
                and operation.target not in base_addresses
                and operation.target not in insert_targets
            )
            or (operation.payload is not None and len(_iter_nodes_with_address(operation.payload)) > 1)
        ):
            return None
        operation_keys.append((source.statute_id, operation.group_id))
    if (
        len(set(operation_keys)) != len(operation_keys)
        or len(events) != len(operations)
        or len({event.event_id for event in events}) != len(events)
    ):
        return None
    operation_key_set = set(operation_keys)
    event_by_key = {}
    for coordinate, event in enumerate(events):
        source = event.source
        activation = event.activation_rule
        scope = event.scope
        if (
            source is None
            or not event.event_id
            or branch_context_from_source(source) != DEFAULT_ENACTED_CONTEXT
            or event.binding_mode is not TemporalEventBindingMode.OPERATION_GROUP
            or event.kind != "commence"
            or not event.effective
            or event.expires
            or event.target_operation is not None
            or event.derived_from_effect_intent is not None
            or activation is None
            or activation.kind != FIXED_DATE_KIND
            or activation.effective_date != event.effective
            or activation.condition_ref
            or scope.target_statute != base.statute_id
            or scope.exact_addresses
            or scope.address_prefixes
            or scope.predicates
            or scope.include_future_descendants
        ):
            return None
        key = (source.statute_id, event.group_id)
        if key not in operation_key_set or key in event_by_key:
            return None
        event_by_key[key] = (coordinate, event)
    if len({event.effective for _coordinate, event in event_by_key.values()}) != len(operations):
        return None
    expected_order = tuple(
        sorted(range(len(operations)), key=lambda coordinate: event_by_key[operation_keys[coordinate]][1].effective)
    )
    if (base_date or "0000-00-00") >= min(event.effective for event in events):
        return None
    return expected_order


def check_original_append_only_timeline_prestates(
    history: TimelineVersionExecutionAccount,
    finish: TimelineMapWorkspaceFinishBundle,
    original: TimelineParentCompilerInputRelation,
    *,
    base: IRStatute,
    label_norm: Callable[[str], str] | None,
) -> tuple[str, ...] | None:
    """Check the bounded original-to-plan/prefix relation; None is unsupported.

    Family admission reads originals before candidate plan/output inspection.
    It does not call the temporal selector, order producer, executor or PIT.
    Broader histories retain run-local prestates, with no imported proof claim.
    """
    from lawvm.core.ir import (
        IRNode,
        ProvisionVersion,
        ProvisionWriteOrigin,
        build_legal_operation_without_scope_confidence,
    )
    from lawvm.core.ir_helpers import irnode_content_hash
    from lawvm.core.operation_calculus import project_operation_identity_population
    from lawvm.core.semantic_types import IRNodeKind, StructuralAction
    from lawvm.core.statute_facets import statute_title_address
    from lawvm.core.temporal import TemporalEventBindingMode
    from lawvm.core.timeline_addresses import _iter_nodes_with_address
    from lawvm.core.timeline_plan import (
        TimelinePlanDependency,
        TimelinePlanEvent,
        TimelinePlanOperation,
        TimelinePlanOperationIdentity,
        TimelinePlanOperationRef,
    )

    prepared = original
    operations = prepared.prepared_operations
    events = prepared.prepared_temporal_events
    expected_order = original_append_only_timeline_order(
        base,
        operations,
        events,
        base_date=prepared.base_date,
        migrations=prepared.prepared_migrations,
        authority_context=prepared.authority_context,
        label_norm=label_norm,
    )
    if expected_order is None:
        return None
    addresses = _iter_nodes_with_address(base.body)
    operation_keys = [
        (operation.source.statute_id if operation.source is not None else "", operation.group_id)
        for operation in operations
    ]
    event_by_key = {
        (event.source.statute_id if event.source is not None else "", event.group_id): (coordinate, event)
        for coordinate, event in enumerate(events)
    }
    plan = history.prewrite_plan
    errors: list[str] = []
    if history.original_operations != operations or history.original_temporal_events != events:
        errors.append("original_execution_population")
    if plan.standalone_event_ids():
        errors.append("original_consumed_plan")
    if tuple(ref.occurrence_index for ref in plan.selected_operation_order) != expected_order:
        errors.append("original_consumed_order")
    identities = project_operation_identity_population(
        tuple(build_legal_operation_without_scope_confidence(operation) for operation in operations)
    )
    expected_plan_operations = {}
    for coordinate, operation in enumerate(operations):
        identity = identities.row_at(coordinate).identity
        projected_identity = TimelinePlanOperationIdentity(
            effect_id=identity.effect_id,
            occurrence_id=identity.occurrence_id,
            identity_status="resolved"
            if identity.effect_id and identity.occurrence_id
            else "partial"
            if identity.effect_id
            else "unresolved",
            residual_codes=tuple(sorted(str(residual.code) for residual in identity.residuals)),
        )
        event = event_by_key[operation_keys[coordinate]][1]
        expected_plan_operations[coordinate] = TimelinePlanOperation(
            reference=TimelinePlanOperationRef(
                source_statute=operation_keys[coordinate][0],
                operation_id=operation.op_id,
                sequence=operation.sequence,
                target=operation.target,
                occurrence_index=coordinate,
                identity=projected_identity,
            ),
            action=operation.action.value,
            effective=event.effective,
            disposition="planned",
            selected_event_ids=(event.event_id,),
            claimed_event_ids=(event.event_id,),
        )
    if (
        len(plan.operations()) != len(operations)
        or {row.reference.occurrence_index: row for row in plan.operations()} != expected_plan_operations
        or tuple(plan.selected_operation_order)
        != tuple(expected_plan_operations[coordinate].reference for coordinate in expected_order)
    ):
        errors.append("original_plan_operation_witness")
    expected_dependencies = {
        coordinate: TimelinePlanDependency(
            dependent=row.reference,
            disposition="none",
            source_statute=operation_keys[coordinate][0],
            effective=row.effective,
        )
        for coordinate, row in expected_plan_operations.items()
    }
    if (
        len(plan.dependencies()) != len(operations)
        or {row.dependent.occurrence_index: row for row in plan.dependencies()} != expected_dependencies
    ):
        errors.append("original_plan_dependency_witness")
    expected_plan_events = {
        coordinate: TimelinePlanEvent(
            event_id=event.event_id,
            kind=event.kind,
            effective=event.effective,
            expires=event.expires,
            source_statute=event.source.statute_id if event.source else "",
            binding_mode=TemporalEventBindingMode.OPERATION_GROUP.value,
            selected=True,
            standalone=False,
            excluded_authority_context=False,
            occurrence_coordinate=coordinate,
        )
        for coordinate, event in enumerate(events)
    }
    if (
        len(plan.events) != len(events)
        or {row.occurrence_coordinate: row for row in plan.events} != expected_plan_events
    ):
        errors.append("original_plan_event_witness")
    outcomes = {row.occurrence_ref.occurrence_coordinate: row for row in history.operation_executions}
    if (
        len(outcomes) != len(operations)
        or tuple(row.occurrence_ref.occurrence_coordinate for row in history.operation_executions) != expected_order
    ):
        errors.append("actual_execution_order")
    for row in history.event_executions:
        if (
            row.plan_occurrence != expected_plan_events.get(row.occurrence_ref.occurrence_coordinate)
            or row.disposition is not TimelineVersionExecutionDisposition.SKIPPED_NOT_REQUIRED
            or row.event_application is not None
        ):
            errors.append("original_event_outcome")
    if finish.join_populations.enrichment_joins or finish.transformation_receipts:
        errors.append("unexpected_append_only_transform")
    for join in finish.join_populations.production_joins:
        producer = join.producer
        if type(producer) is OperationVersionProducer:
            coordinate = producer.input_occurrence_ref.occurrence_coordinate
            if (
                coordinate >= len(operations)
                or producer.operation_occurrence_root
                != identities.row_at(coordinate).producer_identity.producer_occurrence_root
            ):
                errors.append("original_operation_producer")
    base_versions = {
        address: ProvisionVersion(
            effective=prepared.base_date or "0000-00-00",
            enacted=prepared.base_enacted_date or prepared.base_date or "0000-00-00",
            content=node,
            content_hash=irnode_content_hash(node),
        )
        for address, node in addresses
    }
    title_node = IRNode(kind=IRNodeKind.CONTENT, text=base.title, attrs={"facet": "statute_title"})
    base_versions[statute_title_address()] = ProvisionVersion(
        effective=prepared.base_date or "0000-00-00",
        enacted=prepared.base_enacted_date or prepared.base_date or "0000-00-00",
        content=title_node,
        content_hash=irnode_content_hash(title_node),
    )
    reconstructed = {address: [version] for address, version in base_versions.items()}
    # A checked parent may carry a non-executable contribution wave before
    # this ordinary append-only operation population.  Its output rows are
    # not executable operations, so the original prefix checker must seed
    # them by their typed version facts rather than classify them as an
    # unexpected append-only output.  The enclosing receiving owner performs
    # the independent contribution-origin/composition check; this local
    # relation only accounts for their effect on ordinary operation prestates.
    contribution_rows_by_address: dict[
        LegalAddress, list[tuple[str, int, ProvisionVersion]]
    ] = {}
    shared_histories: dict[LegalAddress, ProvisionTimeline] = {}
    primary = {}
    base_rows = {}
    for row in finish.produced_version_population.rows:
        if type(row.producer) is BaseVersionProducer:
            if row.address in base_rows:
                errors.append("original_base_multiplicity")
            base_rows[row.address] = row
        elif type(row.producer) is OperationVersionProducer and row.output_role.value == "operation_primary":
            coordinate = row.producer.input_occurrence_ref.occurrence_coordinate
            if coordinate in primary:
                errors.append("own_primary_multiplicity")
            primary[coordinate] = row
        elif (
            type(row.producer) is CommittedContributionVersionProducer
            and row.output_role is TimelineProducedVersionOutputRole.COMMITTED_CONTRIBUTION_PRIMARY
        ):
            contribution_rows_by_address.setdefault(row.address, []).append(
                (row.initial_version.effective, row.population_coordinate, row.initial_version)
            )
        else:
            errors.append("unexpected_append_only_output")
    for rows in contribution_rows_by_address.values():
        rows.sort(key=lambda item: (item[0], item[1]))
    contribution_cursor = {address: 0 for address in contribution_rows_by_address}

    def admit_contributions_through(effective: str) -> None:
        """Seed checked non-executable rows whose source date has arrived."""

        for address, rows in contribution_rows_by_address.items():
            cursor = contribution_cursor[address]
            while cursor < len(rows) and rows[cursor][0] <= effective:
                reconstructed.setdefault(address, []).append(rows[cursor][2])
                cursor += 1
            contribution_cursor[address] = cursor
    for address, row in base_rows.items():
        if address not in base_versions or type(row.producer) is not BaseVersionProducer:
            continue
        expected_root = timeline_identity_hash(
            {
                "schema": "timeline.base_seed_occurrence.internal.v2",
                "address_role": "serving_map_committed_legal_address",
                "address": closed_address_projection(address),
                "content_root": base_versions[address].content_hash,
                "facet": "statute_title" if address == statute_title_address() else None,
            }
        )
        if row.producer.base_occurrence_root != expected_root:
            errors.append("original_base_producer")
    if set(base_rows) != set(base_versions) or any(
        row.initial_version != base_versions[address] or row.final_version != base_versions[address]
        for address, row in base_rows.items()
        if address in base_versions
    ):
        errors.append("original_base_prefix")

    def same_version(left: ProvisionVersion, right: ProvisionVersion) -> bool:
        if left != right:
            return False
        left_origin, right_origin = left.replay_origin, right.replay_origin
        if type(left_origin) is ProvisionWriteOrigin and type(right_origin) is ProvisionWriteOrigin:
            return (
                left_origin.compile_context_root() == right_origin.compile_context_root()
                and left_origin.accepted_operation_root() == right_origin.accepted_operation_root()
                and left_origin._seal == right_origin._seal
            )
        return type(left_origin) is type(right_origin)

    def selected_original_version(address: LegalAddress, effective: str) -> ProvisionVersion | None:
        # The admitted operations are permanent and have distinct dates.
        # Earlier checked contributions may have a specified end.
        versions = reconstructed.get(address)
        if versions is None:
            return None
        return next((
            version for version in reversed(versions)
            if not version.expires or effective < version.expires
        ), None)

    def has_original_replace_input(address: LegalAddress, effective: str) -> bool:
        selected = selected_original_version(address, effective)
        if selected is None or selected.content is None:
            return False
        parent = address.parent()
        while parent is not None:
            enclosure = selected_original_version(parent, effective)
            if enclosure is not None:
                if enclosure.content is None or content_is_repeal_placeholder(enclosure.content):
                    return False
                if enclosure.snapshot_ownership == TimelineSnapshotOwnership.COMPLETE_SUBTREE and not any(
                    local.path[1:] == address.path[len(parent.path):]
                    for local, _node in _iter_nodes_with_address(enclosure.content)
                ):
                    return False
            parent = parent.parent()
        return True

    for coordinate in expected_order:
        if coordinate not in outcomes:
            continue
        outcome = outcomes[coordinate]
        operation = operations[coordinate]
        effective = event_by_key[operation_keys[coordinate]][1].effective
        admit_contributions_through(effective)
        address = operation.target
        before = reconstructed.get(address)
        observed = outcome.prestate
        if before is None:
            if observed is not None:
                errors.append("immediate_prestate")
        elif type(observed) is TimelinePrestatePrefix:
            if observed.address != address or observed.version_count != len(before):
                errors.append("immediate_prestate")
            previous_history = shared_histories.setdefault(address, observed.history)
            if previous_history is not observed.history:
                errors.append("immediate_prestate_history")
        elif type(observed) is ProvisionTimeline:
            # The executor may return the exact full prestate timeline rather
            # than the prefix wrapper.  It is equivalent only when its
            # address and every version are the independently reconstructed
            # prefix; accepting the shape alone would admit a future/foreign
            # history.
            if (
                observed.address != address
                or len(observed.versions) != len(before)
                or any(
                    not same_version(left, right)
                    for left, right in zip(observed.versions, before, strict=True)
                )
            ):
                errors.append("immediate_prestate")
        else:
            errors.append("immediate_prestate")
        binding = outcome.named_binding
        if (
            binding is None
            or binding.named_source_target != address
            or binding.bound_target != (address if before is not None else None)
            or binding.method
            is not (TimelineTargetBindingMethod.EXACT if before is not None else TimelineTargetBindingMethod.NONE)
        ):
            errors.append("original_target_binding")
        if outcome.plan_occurrence != expected_plan_operations[coordinate]:
            errors.append("consumed_operation_witness")
        if operation.action in {StructuralAction.REPLACE, StructuralAction.HEADING_REPLACE} and not has_original_replace_input(
            address, effective,
        ):
            if (
                outcome.disposition is not TimelineVersionExecutionDisposition.SKIPPED_PREWRITE
                or coordinate in primary
                or not any(
                    issue.kind == "missing_replace_target" and issue.address == address
                    and issue.source_statute == operation_keys[coordinate][0] and issue.blocking
                    for issue in outcome.fold_issues
                )
            ):
                errors.append("actual_unbound_outcome")
            continue
        if (
            operation.action in {StructuralAction.REPLACE, StructuralAction.HEADING_REPLACE, StructuralAction.INSERT}
            and operation.payload is None
        ):
            source_statute = operation.source.statute_id if operation.source else "?"
            verb = "insert" if operation.action is StructuralAction.INSERT else "replace"
            expected_issue = TimelineVersionExecutionIssue(
                kind=f"missing_{verb}_payload",
                message=f"compile_timelines: skipping op from {source_statute} — {verb} payload is missing for target {address}",
                address=address,
                source_statute=source_statute,
            )
            if (
                outcome.disposition is not TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD
                or outcome.issues != (expected_issue,)
                or coordinate in primary
            ):
                errors.append("actual_failed_outcome")
            continue
        if outcome.disposition is not TimelineVersionExecutionDisposition.EXECUTED or coordinate not in primary:
            errors.append("actual_primary_outcome")
            continue
        row = primary[coordinate]
        if (
            row.address != address
            or type(row.producer) is not OperationVersionProducer
            or row.producer.input_occurrence_ref != outcome.occurrence_ref
            or len(outcome.deltas) != 1
            or not same_version(outcome.deltas[0].version, row.initial_version)
            or not same_version(row.initial_version, row.final_version)
        ):
            errors.append("own_primary_prefix")
            continue
        expected_content = None if operation.action is StructuralAction.REPEAL else operation.payload
        if row.initial_version.content != expected_content:
            errors.append("original_primary_content")
        expected_ownership = name_timeline_snapshot_ownership(
            content=expected_content,
            named_ownership=operation.snapshot_ownership,
        )
        if row.initial_version.snapshot_ownership != expected_ownership.value:
            errors.append("original_primary_snapshot_ownership")
        original_event = event_by_key[operation_keys[coordinate]][1]
        if (
            row.initial_version.effective != original_event.effective
            or row.initial_version.enacted != (operation.source.enacted if operation.source is not None else "")
            or row.initial_version.expires
            or row.initial_version.variant_kind != "permanent"
            or row.initial_version.applicability
        ):
            errors.append("original_primary_temporal")
        reconstructed.setdefault(address, []).append(row.initial_version)
    for address, rows in contribution_rows_by_address.items():
        cursor = contribution_cursor[address]
        while cursor < len(rows):
            reconstructed.setdefault(address, []).append(rows[cursor][2])
            cursor += 1
        contribution_cursor[address] = cursor
    for address, shared in shared_histories.items():
        # A shared history is recorded only for an address with a
        # reconstructed prefix; an unreconstructed address cannot match it.
        if address not in reconstructed:
            errors.append("immediate_prestate_history")
            continue
        expected = reconstructed[address]
        if len(shared.versions) != len(expected) or any(
            not same_version(left, right) for left, right in zip(shared.versions, expected, strict=True)
        ):
            errors.append("immediate_prestate_history")
    if set(reconstructed) != set(finish.timelines) or any(
        address not in finish.timelines
        or len(versions) != len(finish.timelines[address].versions)
        or any(
            not same_version(left, right)
            for left, right in zip(versions, finish.timelines[address].versions, strict=True)
        )
        for address, versions in reconstructed.items()
    ):
        errors.append("final_prefix_population")
    return tuple(sorted(set(errors)))
