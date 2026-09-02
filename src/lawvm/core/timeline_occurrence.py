"""Immutable occurrence coordinates and the binding-work consumer over them.

``TimelineInputOccurrenceRef`` names one input-account occurrence.
``TimelineBindingSeedInput`` names the pre-write plan and occurrence
populations the binding-work consumer must read.  The work-account
consumer names every occurrence's binding work from that seed.
``bind_timeline_binding_work_account`` binds those named source targets
to already-owned timeline keys.  ``seed_timeline_target_binding_account``
seeds the current ProvisionVersion at each accepted bound address.
``execute_timeline_bound_version_seed`` constructs write-family
ProvisionVersion deltas from a seeded bound item, planned row, and
typed operation.  ``assemble_timeline_version_index`` indexes those
already-executed bound versions against the completed address map
and names each indexed version's snapshot ownership.  Authorizing
mutation remains forbidden.
"""

from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace as dc_replace
from enum import Enum, StrEnum
import json
from types import FunctionType, MappingProxyType
from typing import TYPE_CHECKING, Literal, NamedTuple, Never, TypeVar, final

if TYPE_CHECKING:
    from lawvm.core.timeline_results import TimelineCompleteHistoryInputAccount
    from lawvm.core.timeline_results import TimelineIssue
    from lawvm.core.timeline_results import TimelineIssueKind
    from lawvm.core.timeline_results import TimelineIssueSemanticDetail

from lawvm.substrate.canonical_json import (
    JsonValue,
    canonical_json_bytes,
)
from lawvm.contracts import WireValue
from lawvm.core.branch_authority import BranchContext, branch_context_from_source
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    ProvisionTimeline,
    ProvisionVersion,
    ProvisionWriteOrigin,
    ScopePredicate,
    build_legal_operation_without_scope_confidence,
    require_exact_legal_address_projection,
)
from lawvm.core.ir_helpers import _kind_str, irnode_content_hash, kind_str
from lawvm.core.insert_order import InsertOrder
from lawvm.core.provenance import ExpiryOverride, OperationSource, SourceAnchor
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
    TimelineCompilationPlan,
    TimelinePlanEvent,
    TimelinePlanOperation,
    TimelinePlanOperationIdentity,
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
    """Closed discriminator over populations received by the version index.

    This is a distinct symbol from :class:`TimelineInputPopulationKind`
    because reusing the executable three-member enum for a non-executing
    population would make committed contributions look executable. The
    complete index owner assigns each member from the known accounting
    context at construction; it never infers the population later from an
    immutable :class:`~lawvm.core.ir.ProvisionVersion` and never stores this
    tag on that carrier. The current complete-history policy declares the
    ``MIGRATION_PRODUCED`` and ``COMMITTED_CONTRIBUTION`` populations but
    constructs them empty.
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
    """Return base-seed nodes with duplicate supplement ordinals at depth zero.

    Top-level supplements are walked in isolation by
    ``_iter_statute_nodes_with_address``, so duplicate ``(kind, label)`` families
    need explicit depth-zero ordinals before base population joins the finalized
    map.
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
        for address, node in _walk_nodes(supplement, root=None):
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
    as the serving-map key and rejoined by
    :func:`_joined_base_occurrence_roots_from_base_timelines`. Its sparse
    ordinal can therefore bind two surface occurrences whose flattened
    kind/label/content facts coincide but whose omitted parent context differs.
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

    Shared by :func:`_build_timeline_base_seed_account` (the optional
    ``include_plan`` account) and :func:`_timeline_base_seed_occurrence_roots`
    (the always-live complete version-index owner), so both compute the
    identical population from one walk shape.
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


def _timeline_base_seed_occurrence_roots(
    base: IRStatute,
    *,
    label_norm: Callable[[str], str] | None,
    _seed_rows: Callable[..., list[JsonValue]] = _timeline_base_seed_rows,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> tuple[str, ...]:
    """Base-seed identity root population, independent of ``include_plan``.

    The complete version-index owner runs for every compilation, independent
    of whether the caller also requests the full optional
    :class:`TimelineBaseSeedAccount`
    observation.  This computes only the roots that owner needs, from the
    same row shape :func:`_build_timeline_base_seed_account` uses.
    """

    return tuple(
        _identity_hash(row)
        for row in _seed_rows(base, label_norm=label_norm)
    )


def _joined_base_occurrence_roots_from_base_timelines(
    base: IRStatute,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    *,
    label_norm: Callable[[str], str] | None,
    _iter_seed_nodes: Callable[
        [IRStatute], tuple[tuple[LegalAddress, IRNode], ...]
    ] = _iter_timeline_base_seed_nodes,
    _project_seed: Callable[..., JsonValue] = (
        _timeline_base_seed_identity_projection
    ),
    _content_hash: Callable[[IRNode | None], str] = irnode_content_hash,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _address_type: type[LegalAddress] = LegalAddress,
) -> tuple[str, ...]:
    """Rebuild base-seed occurrence roots in base-walk order and join timelines.

    The canonical population is the statute traversal, not every timeline map
    entry whose first version happens to carry ``operation_sequence == 0``.
    Orphan base-shaped rows introduced only by replay/migration therefore do
    not expand the expected population; each walked address must still name a
    matching base-seed version in the finalized map.
    """

    roots: list[str] = []
    for address, node in _iter_seed_nodes(base):
        if address.special is not None:
            continue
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
        row_root = _identity_hash(
            _project_seed(
                address,
                content_root=_content_hash(node),
            )
        )
        timeline = timelines.get(address)
        if timeline is None:
            raise ValueError(
                "base population address does not join the finalized timelines "
                f"map: {address!r}"
            )
        base_version = None
        for version in timeline.versions:
            if version.operation_sequence == 0 and version.replay_origin is None:
                base_version = version
                break
        if base_version is None:
            raise ValueError(
                "base population address does not name a base-seed version in "
                f"the finalized timelines map: {address!r}"
            )
        timeline_root = _identity_hash(
            _project_seed(
                address,
                content_root=base_version.content_hash,
            )
        )
        if row_root != timeline_root:
            raise ValueError(
                "base population occurrence root does not join the timeline "
                f"map base-seed version at {address!r}"
            )
        roots.append(row_root)
    return tuple(roots)


@dataclass(frozen=True, slots=True, match_args=False)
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


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineBindingSeedInput:
    """Input to the typed binding-work consumer over one pre-write plan.

    This carrier names the plan and occurrence populations the consumer must
    read.  It does not bind targets, seed versions, execute writes, or
    authorize mutation.
    """

    prewrite_plan: TimelineCompilationPlan
    input_account_root: str
    accepted_operation_refs: tuple[TimelineInputOccurrenceRef, ...]
    withheld_operation_refs: tuple[TimelineInputOccurrenceRef, ...]
    excluded_operation_refs: tuple[TimelineInputOccurrenceRef, ...]
    executable_event_refs: tuple[TimelineInputOccurrenceRef, ...]
    excluded_event_refs: tuple[TimelineInputOccurrenceRef, ...]
    replay_authorized: bool = False

    def __post_init__(
        self,
        _plan_type: type[TimelineCompilationPlan] = TimelineCompilationPlan,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        if type(self.prewrite_plan) is not _plan_type:
            raise TypeError("prewrite_plan must be an exact TimelineCompilationPlan")
        _require_root(self.input_account_root)
        if (
            self.prewrite_plan.input_account_root
            and self.prewrite_plan.input_account_root.startswith("sha256:")
            and self.prewrite_plan.input_account_root != self.input_account_root
        ):
            raise ValueError("binding-seed input must reuse the pre-write plan account root")
        operation_partitions = (
            (
                "accepted_operation_refs",
                self.accepted_operation_refs,
                TimelineInputPopulationKind.OPERATION_ROW,
            ),
            (
                "withheld_operation_refs",
                self.withheld_operation_refs,
                TimelineInputPopulationKind.OPERATION_ROW,
            ),
            (
                "excluded_operation_refs",
                self.excluded_operation_refs,
                TimelineInputPopulationKind.OPERATION_ROW,
            ),
        )
        event_partitions = (
            (
                "executable_event_refs",
                self.executable_event_refs,
                TimelineInputPopulationKind.TEMPORAL_EVENT,
            ),
            (
                "excluded_event_refs",
                self.excluded_event_refs,
                TimelineInputPopulationKind.TEMPORAL_EVENT,
            ),
        )
        seen_operation_coordinates: set[int] = set()
        seen_event_coordinates: set[int] = set()
        for name, refs, expected_kind in (*operation_partitions, *event_partitions):
            if type(refs) is not tuple or any(type(ref) is not TimelineInputOccurrenceRef for ref in refs):
                raise TypeError(f"{name} must contain exact TimelineInputOccurrenceRef values")
            if any(ref.input_account_root != self.input_account_root for ref in refs):
                raise ValueError(f"{name} must bind this input account")
            if any(ref.population_kind is not expected_kind for ref in refs):
                raise ValueError(f"{name} must use {expected_kind.value} occurrence refs")
            coordinates = tuple(ref.occurrence_coordinate for ref in refs)
            if len(coordinates) != len(set(coordinates)):
                raise ValueError(f"{name} must not repeat an occurrence coordinate")
            seen = (
                seen_operation_coordinates
                if expected_kind is TimelineInputPopulationKind.OPERATION_ROW
                else seen_event_coordinates
            )
            overlap = seen.intersection(coordinates)
            if overlap:
                raise ValueError("binding-seed partitions must be disjoint")
            seen.update(coordinates)
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineBindingSeedInput.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False


class TimelineBindingWorkDisposition(StrEnum):
    """Named binding work for one seed occurrence.  Not a live binding."""

    REQUIRES_BINDING = "requires_binding"
    WITHHELD = "withheld"
    EXCLUDED = "excluded"
    PLAN_UNAVAILABLE = "plan_unavailable"


_PLAN_OPERATION_DISPOSITION_BY_SEED_LANE = {
    "accepted": "planned",
    "withheld": "withheld",
    "excluded": "excluded_authority_context",
}


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineBindingWorkItem:
    """One named binding obligation.  It does not bind a live target.

    ``matched_plan_event`` commits, at binding time, the exact
    :class:`~lawvm.core.timeline_plan.TimelinePlanEvent` this
    temporal-event occurrence joined against -- before any later
    reconstruction of the surrounding execution/seed/binding accounts could
    substitute a different plan. It is the frozen witness the finalizer
    joins a freshly re-read plan event against, so a plan swapped in after
    binding (same coordinate, altered ``selected``/``standalone``/
    ``excluded_authority_context``/``authority_context`` facts) cannot seal
    a receipt by drifting only the plan while leaving this witness behind.
    """

    occurrence_ref: TimelineInputOccurrenceRef
    disposition: TimelineBindingWorkDisposition
    named_source_target: LegalAddress | None = None
    matched_plan_event: TimelinePlanEvent | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.occurrence_ref) is not TimelineInputOccurrenceRef:
            raise TypeError("occurrence_ref must be an exact TimelineInputOccurrenceRef")
        if type(self.disposition) is not TimelineBindingWorkDisposition:
            raise TypeError("disposition must be TimelineBindingWorkDisposition")
        if self.named_source_target is not None and type(self.named_source_target) is not LegalAddress:
            raise TypeError("named_source_target must be LegalAddress or None")
        if (
            self.matched_plan_event is not None
            and type(self.matched_plan_event) is not TimelinePlanEvent
        ):
            raise TypeError("matched_plan_event must be TimelinePlanEvent or None")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineBindingWorkItem.replay_authorized is fixed false")
        if self.disposition is TimelineBindingWorkDisposition.PLAN_UNAVAILABLE and self.named_source_target is not None:
            raise ValueError("unavailable plan cannot name a source target")
        if (
            self.occurrence_ref.population_kind is TimelineInputPopulationKind.TEMPORAL_EVENT
            and self.named_source_target is not None
        ):
            raise ValueError("event binding work cannot name a source target")
        if (
            self.disposition is TimelineBindingWorkDisposition.REQUIRES_BINDING
            and self.occurrence_ref.population_kind is TimelineInputPopulationKind.OPERATION_ROW
            and self.named_source_target is None
        ):
            raise ValueError("accepted operation binding work must name the planned source target")
        if (
            self.matched_plan_event is not None
            and self.occurrence_ref.population_kind is not TimelineInputPopulationKind.TEMPORAL_EVENT
        ):
            raise ValueError("only event binding work may carry a matched plan event")
        if (
            self.matched_plan_event is not None
            and self.matched_plan_event.occurrence_coordinate
            != self.occurrence_ref.occurrence_coordinate
        ):
            raise ValueError(
                "matched plan event must share this occurrence's coordinate"
            )
        if (
            self.occurrence_ref.population_kind is TimelineInputPopulationKind.TEMPORAL_EVENT
            and self.disposition is TimelineBindingWorkDisposition.REQUIRES_BINDING
            and self.matched_plan_event is None
        ):
            # `REQUIRES_BINDING` is reachable only when the plan is
            # available (an unavailable plan produces PLAN_UNAVAILABLE
            # instead, per ``_event_item``), so this disposition alone
            # unambiguously requires the witness. ``EXCLUDED`` is reachable
            # from *either* an available plan's own exclusion *or* an
            # unavailable plan (`_event_item`'s ``excluded`` branch covers
            # both), so it cannot carry the same unconditional requirement
            # at this type-local boundary without misclassifying the
            # unavailable-plan case; the join at `_plan_event_by_coordinate`
            # independently guards the available-plan path per occurrence.
            raise ValueError(
                "available-plan event binding work must carry its matched "
                "plan event"
            )

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineBindingWorkAccount:
    """Typed consumer of ``TimelineBindingSeedInput``.

    Names every occurrence's binding work from the pre-write plan.  It does
    not resolve live targets, seed versions, or authorize mutation.
    """

    seed_input: TimelineBindingSeedInput
    input_account_root: str
    operation_items: tuple[TimelineBindingWorkItem, ...]
    event_items: tuple[TimelineBindingWorkItem, ...]
    replay_authorized: bool = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        if type(self.seed_input) is not TimelineBindingSeedInput:
            raise TypeError("seed_input must be an exact TimelineBindingSeedInput")
        _require_root(self.input_account_root)
        if self.input_account_root != self.seed_input.input_account_root:
            raise ValueError("work account must reuse the seed input account root")
        if type(self.operation_items) is not tuple or any(
            type(item) is not TimelineBindingWorkItem for item in self.operation_items
        ):
            raise TypeError("operation_items must contain exact TimelineBindingWorkItem values")
        if type(self.event_items) is not tuple or any(
            type(item) is not TimelineBindingWorkItem for item in self.event_items
        ):
            raise TypeError("event_items must contain exact TimelineBindingWorkItem values")
        expected_operation_refs = (
            self.seed_input.accepted_operation_refs
            + self.seed_input.withheld_operation_refs
            + self.seed_input.excluded_operation_refs
        )
        if tuple(item.occurrence_ref for item in self.operation_items) != expected_operation_refs:
            raise ValueError("operation items must conserve the seed operation refs in seed order")
        expected_event_refs = self.seed_input.executable_event_refs + self.seed_input.excluded_event_refs
        if tuple(item.occurrence_ref for item in self.event_items) != expected_event_refs:
            raise ValueError("event items must conserve the seed event refs in seed order")
        accepted_count = len(self.seed_input.accepted_operation_refs)
        withheld_count = len(self.seed_input.withheld_operation_refs)
        accepted_dispositions = {
            TimelineBindingWorkDisposition.REQUIRES_BINDING,
            TimelineBindingWorkDisposition.PLAN_UNAVAILABLE,
        }
        for item in self.operation_items[:accepted_count]:
            if item.disposition not in accepted_dispositions:
                raise ValueError("accepted operation work must require binding or record plan unavailability")
        for item in self.operation_items[accepted_count : accepted_count + withheld_count]:
            if item.disposition is not TimelineBindingWorkDisposition.WITHHELD:
                raise ValueError("withheld operation work must stay withheld")
        for item in self.operation_items[accepted_count + withheld_count :]:
            if item.disposition is not TimelineBindingWorkDisposition.EXCLUDED:
                raise ValueError("excluded operation work must stay excluded")
        executable_count = len(self.seed_input.executable_event_refs)
        for item in self.event_items[:executable_count]:
            if item.disposition not in accepted_dispositions:
                raise ValueError("executable event work must require binding or record plan unavailability")
        for item in self.event_items[executable_count:]:
            if item.disposition is not TimelineBindingWorkDisposition.EXCLUDED:
                raise ValueError("excluded event work must stay excluded")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineBindingWorkAccount.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False


def consume_timeline_binding_seed_input(
    seed_input: TimelineBindingSeedInput,
) -> TimelineBindingWorkAccount:
    """Name every seed occurrence's binding work without binding it."""

    if type(seed_input) is not TimelineBindingSeedInput:
        raise TypeError("seed_input must be an exact TimelineBindingSeedInput")
    plan_available = seed_input.prewrite_plan.observation_status != "unavailable"
    plan_operations = {
        operation.reference.occurrence_index: operation for operation in seed_input.prewrite_plan.operations
    }
    if len(plan_operations) != len(seed_input.prewrite_plan.operations):
        raise ValueError("pre-write plan has duplicate operation occurrence coordinates")
    plan_events_by_coordinate = {
        event.occurrence_coordinate: event for event in seed_input.prewrite_plan.events
    }
    if len(plan_events_by_coordinate) != len(seed_input.prewrite_plan.events):
        raise ValueError("pre-write plan has duplicate event occurrence coordinates")

    def _operation_item(
        ref: TimelineInputOccurrenceRef,
        seed_lane: str,
    ) -> TimelineBindingWorkItem:
        if not plan_available:
            disposition = {
                "accepted": TimelineBindingWorkDisposition.PLAN_UNAVAILABLE,
                "withheld": TimelineBindingWorkDisposition.WITHHELD,
                "excluded": TimelineBindingWorkDisposition.EXCLUDED,
            }[seed_lane]
            return TimelineBindingWorkItem(
                occurrence_ref=ref,
                disposition=disposition,
            )
        operation = plan_operations.get(ref.occurrence_coordinate)
        if operation is None:
            raise ValueError("pre-write plan is missing this operation occurrence")
        expected_plan = _PLAN_OPERATION_DISPOSITION_BY_SEED_LANE[seed_lane]
        if operation.disposition != expected_plan:
            raise ValueError("pre-write plan disposition does not match the seed partition")
        disposition = {
            "accepted": TimelineBindingWorkDisposition.REQUIRES_BINDING,
            "withheld": TimelineBindingWorkDisposition.WITHHELD,
            "excluded": TimelineBindingWorkDisposition.EXCLUDED,
        }[seed_lane]
        return TimelineBindingWorkItem(
            occurrence_ref=ref,
            disposition=disposition,
            named_source_target=operation.reference.target,
        )

    def _event_item(
        ref: TimelineInputOccurrenceRef,
        *,
        excluded: bool,
    ) -> TimelineBindingWorkItem:
        # TimelinePlanEvent carries its own occurrence coordinate, so event
        # work is joined to the exact plan row at that coordinate, mirroring
        # _operation_item, instead of trusting the seed partition alone.
        if not plan_available:
            return TimelineBindingWorkItem(
                occurrence_ref=ref,
                disposition=(
                    TimelineBindingWorkDisposition.EXCLUDED
                    if excluded
                    else TimelineBindingWorkDisposition.PLAN_UNAVAILABLE
                ),
            )
        matched = plan_events_by_coordinate.get(ref.occurrence_coordinate)
        if matched is None:
            raise ValueError(
                "pre-write plan is missing this event occurrence"
            )
        if matched.excluded_authority_context != excluded:
            raise ValueError(
                "pre-write plan event disposition does not match the seed "
                "partition"
            )
        return TimelineBindingWorkItem(
            occurrence_ref=ref,
            disposition=(
                TimelineBindingWorkDisposition.EXCLUDED if excluded else TimelineBindingWorkDisposition.REQUIRES_BINDING
            ),
            matched_plan_event=matched,
        )

    operation_items = (
        tuple(_operation_item(ref, "accepted") for ref in seed_input.accepted_operation_refs)
        + tuple(_operation_item(ref, "withheld") for ref in seed_input.withheld_operation_refs)
        + tuple(_operation_item(ref, "excluded") for ref in seed_input.excluded_operation_refs)
    )
    event_items = tuple(_event_item(ref, excluded=False) for ref in seed_input.executable_event_refs) + tuple(
        _event_item(ref, excluded=True) for ref in seed_input.excluded_event_refs
    )
    if plan_available:
        seed_operation_coordinates = {
            ref.occurrence_coordinate
            for ref in (
                seed_input.accepted_operation_refs
                + seed_input.withheld_operation_refs
                + seed_input.excluded_operation_refs
            )
        }
        if seed_operation_coordinates != set(plan_operations):
            raise ValueError("binding work must conserve every pre-write plan operation occurrence")
        seed_event_coordinates = {
            ref.occurrence_coordinate
            for ref in (seed_input.executable_event_refs + seed_input.excluded_event_refs)
        }
        if seed_event_coordinates != set(plan_events_by_coordinate):
            # An equal count on both sides is insufficient: a same-size but
            # disjoint coordinate set must also be rejected. Every seed event
            # occurrence coordinate must match the plan's declared event
            # coordinate set.
            raise ValueError(
                "binding work must conserve the exact pre-write plan event "
                "occurrence-coordinate set"
            )
        selected_coordinates = tuple(
            reference.occurrence_index for reference in seed_input.prewrite_plan.selected_operation_order
        )
        accepted_coordinates = tuple(ref.occurrence_coordinate for ref in seed_input.accepted_operation_refs)
        if selected_coordinates != accepted_coordinates:
            raise ValueError("accepted operation refs must reuse the pre-write selected order")
    return TimelineBindingWorkAccount(
        seed_input=seed_input,
        input_account_root=seed_input.input_account_root,
        operation_items=operation_items,
        event_items=event_items,
    )


class TimelineTargetBindingMethod(StrEnum):
    """How a named source target met one owned timeline key."""

    EXACT = "exact"
    NORMALIZED = "normalized"
    ROOT_COMPATIBLE = "root_compatible"
    SCHEDULE_ROOT_ALIAS = "schedule_root_alias"
    NONE = "none"


class TimelineTargetBindingDisposition(StrEnum):
    """Live-binding outcome for one work item."""

    BOUND = "bound"
    UNBOUND = "unbound"
    WITHHELD = "withheld"
    EXCLUDED = "excluded"
    PLAN_UNAVAILABLE = "plan_unavailable"
    NOT_REQUIRED = "not_required"


@dataclass(frozen=True, slots=True, match_args=False)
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

    @property
    def binds_targets(self) -> bool:
        return self.method is not TimelineTargetBindingMethod.NONE

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineWorkTargetBinding:
    """Live-binding outcome conserved from one work item."""

    work_item: TimelineBindingWorkItem
    disposition: TimelineTargetBindingDisposition
    named_binding: TimelineNamedTargetBinding | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.work_item) is not TimelineBindingWorkItem:
            raise TypeError("work_item must be an exact TimelineBindingWorkItem")
        if type(self.disposition) is not TimelineTargetBindingDisposition:
            raise TypeError("disposition must be TimelineTargetBindingDisposition")
        if self.named_binding is not None and type(self.named_binding) is not TimelineNamedTargetBinding:
            raise TypeError("named_binding must be TimelineNamedTargetBinding or None")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineWorkTargetBinding.replay_authorized is fixed false")
        if self.disposition is TimelineTargetBindingDisposition.BOUND:
            if self.named_binding is None or not self.named_binding.binds_targets:
                raise ValueError("bound work must carry a live named-target binding")
        elif self.disposition is TimelineTargetBindingDisposition.UNBOUND:
            if self.named_binding is None or self.named_binding.binds_targets:
                raise ValueError("unbound work must carry a failed named-target lookup")
        elif self.named_binding is not None:
            raise ValueError("non-live work cannot carry a named-target binding")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return self.disposition is TimelineTargetBindingDisposition.BOUND

    @property
    def seeds_versions(self) -> bool:
        return False


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineTargetBindingAccount:
    """Live consumer of ``TimelineBindingWorkAccount``.

    Binds each named source target to an owned timeline key.  It does not
    seed versions or authorize mutation.
    """

    work_account: TimelineBindingWorkAccount
    input_account_root: str
    operation_bindings: tuple[TimelineWorkTargetBinding, ...]
    event_bindings: tuple[TimelineWorkTargetBinding, ...]
    replay_authorized: bool = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        if type(self.work_account) is not TimelineBindingWorkAccount:
            raise TypeError("work_account must be an exact TimelineBindingWorkAccount")
        _require_root(self.input_account_root)
        if self.input_account_root != self.work_account.input_account_root:
            raise ValueError("target-binding account must reuse the work-account root")
        if type(self.operation_bindings) is not tuple or any(
            type(item) is not TimelineWorkTargetBinding for item in self.operation_bindings
        ):
            raise TypeError("operation_bindings must contain exact TimelineWorkTargetBinding values")
        if type(self.event_bindings) is not tuple or any(
            type(item) is not TimelineWorkTargetBinding for item in self.event_bindings
        ):
            raise TypeError("event_bindings must contain exact TimelineWorkTargetBinding values")
        if tuple(item.work_item for item in self.operation_bindings) != self.work_account.operation_items:
            raise ValueError("operation bindings must conserve work items in work order")
        if tuple(item.work_item for item in self.event_bindings) != self.work_account.event_items:
            raise ValueError("event bindings must conserve work items in work order")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineTargetBindingAccount.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return True

    @property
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


def bind_timeline_binding_work_account[T](
    work_account: TimelineBindingWorkAccount,
    *,
    owned_addresses: Mapping[LegalAddress, T],
    normalize: Callable[[LegalAddress], LegalAddress] | None = None,
    schedule_root_alias_for: Callable[[LegalAddress], LegalAddress | None] | None = None,
) -> TimelineTargetBindingAccount:
    """Bind every work item against the current owned timeline keys."""

    if type(work_account) is not TimelineBindingWorkAccount:
        raise TypeError("work_account must be an exact TimelineBindingWorkAccount")

    def _live_bind(item: TimelineBindingWorkItem) -> TimelineWorkTargetBinding:
        named = item.named_source_target
        if named is None:
            raise ValueError("live binding requires a named source target")
        alias = schedule_root_alias_for(named) if schedule_root_alias_for is not None else None
        named_binding = bind_timeline_named_source_target(
            named,
            owned_addresses=owned_addresses,
            normalize=normalize,
            schedule_root_alias=alias,
        )
        return TimelineWorkTargetBinding(
            work_item=item,
            disposition=(
                TimelineTargetBindingDisposition.BOUND
                if named_binding.binds_targets
                else TimelineTargetBindingDisposition.UNBOUND
            ),
            named_binding=named_binding,
        )

    def _operation_binding(item: TimelineBindingWorkItem) -> TimelineWorkTargetBinding:
        if item.disposition is TimelineBindingWorkDisposition.REQUIRES_BINDING:
            return _live_bind(item)
        disposition = {
            TimelineBindingWorkDisposition.WITHHELD: TimelineTargetBindingDisposition.WITHHELD,
            TimelineBindingWorkDisposition.EXCLUDED: TimelineTargetBindingDisposition.EXCLUDED,
            TimelineBindingWorkDisposition.PLAN_UNAVAILABLE: (
                TimelineTargetBindingDisposition.PLAN_UNAVAILABLE
            ),
        }[item.disposition]
        return TimelineWorkTargetBinding(work_item=item, disposition=disposition)

    def _event_binding(item: TimelineBindingWorkItem) -> TimelineWorkTargetBinding:
        if item.disposition is TimelineBindingWorkDisposition.EXCLUDED:
            return TimelineWorkTargetBinding(
                work_item=item,
                disposition=TimelineTargetBindingDisposition.EXCLUDED,
            )
        return TimelineWorkTargetBinding(
            work_item=item,
            disposition=TimelineTargetBindingDisposition.NOT_REQUIRED,
        )

    return TimelineTargetBindingAccount(
        work_account=work_account,
        input_account_root=work_account.input_account_root,
        operation_bindings=tuple(
            _operation_binding(item) for item in work_account.operation_items
        ),
        event_bindings=tuple(_event_binding(item) for item in work_account.event_items),
    )


class TimelineVersionSeedDisposition(StrEnum):
    """Whether one bound item seeded a ProvisionVersion."""

    SEEDED = "seeded"
    SKIPPED_UNBOUND = "skipped_unbound"
    SKIPPED_WITHHELD = "skipped_withheld"
    SKIPPED_EXCLUDED = "skipped_excluded"
    SKIPPED_UNAVAILABLE = "skipped_unavailable"
    NOT_REQUIRED = "not_required"


_SEED_DISPOSITION_BY_BINDING = {
    TimelineTargetBindingDisposition.UNBOUND: TimelineVersionSeedDisposition.SKIPPED_UNBOUND,
    TimelineTargetBindingDisposition.WITHHELD: TimelineVersionSeedDisposition.SKIPPED_WITHHELD,
    TimelineTargetBindingDisposition.EXCLUDED: TimelineVersionSeedDisposition.SKIPPED_EXCLUDED,
    TimelineTargetBindingDisposition.PLAN_UNAVAILABLE: (
        TimelineVersionSeedDisposition.SKIPPED_UNAVAILABLE
    ),
    TimelineTargetBindingDisposition.NOT_REQUIRED: TimelineVersionSeedDisposition.NOT_REQUIRED,
}


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineBoundVersionSeed:
    """One bound item's pre-write ProvisionVersion seed."""

    binding: TimelineWorkTargetBinding
    disposition: TimelineVersionSeedDisposition
    address: LegalAddress | None = None
    version: ProvisionVersion | None = None
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.binding) is not TimelineWorkTargetBinding:
            raise TypeError("binding must be an exact TimelineWorkTargetBinding")
        if type(self.disposition) is not TimelineVersionSeedDisposition:
            raise TypeError("disposition must be TimelineVersionSeedDisposition")
        if self.address is not None and type(self.address) is not LegalAddress:
            raise TypeError("address must be LegalAddress or None")
        if self.version is not None and type(self.version) is not ProvisionVersion:
            raise TypeError("version must be ProvisionVersion or None")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineBoundVersionSeed.replay_authorized is fixed false")
        if self.disposition is TimelineVersionSeedDisposition.SEEDED:
            if self.address is None or self.version is None:
                raise ValueError("seeded bound item must carry an address and ProvisionVersion")
            named_binding = self.binding.named_binding
            if named_binding is None or named_binding.bound_target != self.address:
                raise ValueError("seeded address must reuse the bound target")
        elif self.address is not None or self.version is not None:
            raise ValueError("non-seeded item cannot carry a version assignment")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return self.disposition is TimelineVersionSeedDisposition.SEEDED


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineBoundVersionSeedAccount:
    """Pure seeder over ``TimelineTargetBindingAccount``.

    Accepted bound items seed the current ProvisionVersion at the bound
    address.  The account does not authorize mutation.
    """

    binding_account: TimelineTargetBindingAccount
    input_account_root: str
    operation_seeds: tuple[TimelineBoundVersionSeed, ...]
    event_seeds: tuple[TimelineBoundVersionSeed, ...]
    replay_authorized: bool = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        if type(self.binding_account) is not TimelineTargetBindingAccount:
            raise TypeError("binding_account must be an exact TimelineTargetBindingAccount")
        _require_root(self.input_account_root)
        if self.input_account_root != self.binding_account.input_account_root:
            raise ValueError("version-seed account must reuse the binding-account root")
        if type(self.operation_seeds) is not tuple or any(
            type(item) is not TimelineBoundVersionSeed for item in self.operation_seeds
        ):
            raise TypeError("operation_seeds must contain exact TimelineBoundVersionSeed values")
        if type(self.event_seeds) is not tuple or any(
            type(item) is not TimelineBoundVersionSeed for item in self.event_seeds
        ):
            raise TypeError("event_seeds must contain exact TimelineBoundVersionSeed values")
        if tuple(item.binding for item in self.operation_seeds) != self.binding_account.operation_bindings:
            raise ValueError("operation seeds must conserve binding items in binding order")
        if tuple(item.binding for item in self.event_seeds) != self.binding_account.event_bindings:
            raise ValueError("event seeds must conserve binding items in binding order")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineBoundVersionSeedAccount.replay_authorized is fixed false")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return True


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


def seed_timeline_target_binding_account(
    binding_account: TimelineTargetBindingAccount,
    *,
    versions_by_address: Mapping[LegalAddress, _OwnedTimelineValue],
    _versions_at: Callable[
        [Mapping[LegalAddress, _OwnedTimelineValue], LegalAddress],
        tuple[ProvisionVersion, ...],
    ] = _timeline_versions_at,
) -> TimelineBoundVersionSeedAccount:
    """Seed the current ProvisionVersion at each accepted bound address."""

    if type(binding_account) is not TimelineTargetBindingAccount:
        raise TypeError("binding_account must be an exact TimelineTargetBindingAccount")

    def _operation_seed(binding: TimelineWorkTargetBinding) -> TimelineBoundVersionSeed:
        if binding.disposition is TimelineTargetBindingDisposition.BOUND:
            named_binding = binding.named_binding
            if named_binding is None or named_binding.bound_target is None:
                raise ValueError("bound item must carry a bound target")
            versions = _versions_at(
                versions_by_address,
                named_binding.bound_target,
            )
            return TimelineBoundVersionSeed(
                binding=binding,
                disposition=TimelineVersionSeedDisposition.SEEDED,
                address=named_binding.bound_target,
                version=versions[-1],
            )
        return TimelineBoundVersionSeed(
            binding=binding,
            disposition=_SEED_DISPOSITION_BY_BINDING[binding.disposition],
        )

    def _event_seed(binding: TimelineWorkTargetBinding) -> TimelineBoundVersionSeed:
        return TimelineBoundVersionSeed(
            binding=binding,
            disposition=_SEED_DISPOSITION_BY_BINDING[binding.disposition],
        )

    return TimelineBoundVersionSeedAccount(
        binding_account=binding_account,
        input_account_root=binding_account.input_account_root,
        operation_seeds=tuple(
            _operation_seed(binding) for binding in binding_account.operation_bindings
        ),
        event_seeds=tuple(_event_seed(binding) for binding in binding_account.event_bindings),
    )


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
    """Whether one seeded bound item produced a write-family version delta."""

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


_SKIP_DISPOSITION_BY_SEED = {
    TimelineVersionSeedDisposition.SKIPPED_UNBOUND: (
        TimelineVersionExecutionDisposition.SKIPPED_UNBOUND
    ),
    TimelineVersionSeedDisposition.SKIPPED_WITHHELD: (
        TimelineVersionExecutionDisposition.SKIPPED_WITHHELD
    ),
    TimelineVersionSeedDisposition.SKIPPED_EXCLUDED: (
        TimelineVersionExecutionDisposition.SKIPPED_EXCLUDED
    ),
    TimelineVersionSeedDisposition.SKIPPED_UNAVAILABLE: (
        TimelineVersionExecutionDisposition.SKIPPED_UNAVAILABLE
    ),
    TimelineVersionSeedDisposition.NOT_REQUIRED: (
        TimelineVersionExecutionDisposition.SKIPPED_NOT_REQUIRED
    ),
}


class TimelineVersionDescendantPolicy(StrEnum):
    """How compile may index payload descendants after applying a delta."""

    ALL = "all"
    REQUESTED = "requested"
    NONE = "none"


@dataclass(frozen=True, slots=True, match_args=False)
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


@dataclass(frozen=True, slots=True, match_args=False)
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


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineVersionExecution:
    """One seeded item's write-family version-construction outcome."""

    seed: TimelineBoundVersionSeed
    disposition: TimelineVersionExecutionDisposition
    write_address: LegalAddress | None = None
    deltas: tuple[TimelineVersionDelta, ...] = ()
    descendant_policy: TimelineVersionDescendantPolicy = (
        TimelineVersionDescendantPolicy.NONE
    )
    issues: tuple[TimelineVersionExecutionIssue, ...] = ()
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.seed) is not TimelineBoundVersionSeed:
            raise TypeError("seed must be an exact TimelineBoundVersionSeed")
        if type(self.disposition) is not TimelineVersionExecutionDisposition:
            raise TypeError("disposition must be TimelineVersionExecutionDisposition")
        if self.write_address is not None and type(self.write_address) is not LegalAddress:
            raise TypeError("write_address must be LegalAddress or None")
        if type(self.deltas) is not tuple or any(
            type(item) is not TimelineVersionDelta for item in self.deltas
        ):
            raise TypeError("deltas must contain exact TimelineVersionDelta values")
        if type(self.descendant_policy) is not TimelineVersionDescendantPolicy:
            raise TypeError("descendant_policy must be TimelineVersionDescendantPolicy")
        if type(self.issues) is not tuple or any(
            type(item) is not TimelineVersionExecutionIssue for item in self.issues
        ):
            raise TypeError("issues must contain exact TimelineVersionExecutionIssue values")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError("TimelineVersionExecution.replay_authorized is fixed false")
        if self.disposition is TimelineVersionExecutionDisposition.EXECUTED:
            if self.write_address is None:
                raise ValueError("executed item must name the write address")
            if len(self.deltas) != 1:
                raise ValueError("executed item must carry exactly one version delta")
            if self.deltas[0].address != self.write_address:
                raise ValueError("executed delta must land at the write address")
            if self.issues:
                raise ValueError("executed item cannot carry construction issues")
            if (
                self.seed.disposition is TimelineVersionSeedDisposition.SEEDED
                and self.seed.address != self.write_address
            ):
                raise ValueError("seeded bound address must be the write address")
        else:
            if self.deltas:
                raise ValueError("non-executed item cannot carry a version delta")
            if self.descendant_policy is not TimelineVersionDescendantPolicy.NONE:
                raise ValueError("non-executed item cannot request descendant indexing")
            if self.disposition in {
                TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD,
                TimelineVersionExecutionDisposition.FAILED_UNSUPPORTED_ACTION,
            }:
                if not self.issues:
                    raise ValueError("failed item must carry a construction issue")
            elif self.issues:
                raise ValueError("skipped item cannot carry a construction issue")

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False

    @property
    def executes_versions(self) -> bool:
        return self.disposition is TimelineVersionExecutionDisposition.EXECUTED


@dataclass(frozen=True, slots=True, match_args=False)
class TimelineVersionExecutionAccount:
    """Write-family version executor over ``TimelineBoundVersionSeedAccount``.

    Accepted seeded items may produce ProvisionVersion deltas.  The
    account does not authorize mutation, bind targets, or seed versions.
    """

    seed_account: TimelineBoundVersionSeedAccount
    input_account_root: str
    operation_executions: tuple[TimelineVersionExecution, ...]
    event_executions: tuple[TimelineVersionExecution, ...]
    replay_authorized: bool = False

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        if type(self.seed_account) is not TimelineBoundVersionSeedAccount:
            raise TypeError("seed_account must be an exact TimelineBoundVersionSeedAccount")
        _require_root(self.input_account_root)
        if self.input_account_root != self.seed_account.input_account_root:
            raise ValueError("version-execution account must reuse the seed-account root")
        if type(self.operation_executions) is not tuple or any(
            type(item) is not TimelineVersionExecution for item in self.operation_executions
        ):
            raise TypeError(
                "operation_executions must contain exact TimelineVersionExecution values"
            )
        if type(self.event_executions) is not tuple or any(
            type(item) is not TimelineVersionExecution for item in self.event_executions
        ):
            raise TypeError(
                "event_executions must contain exact TimelineVersionExecution values"
            )
        if tuple(item.seed for item in self.operation_executions) != self.seed_account.operation_seeds:
            raise ValueError("operation executions must conserve seed items in seed order")
        if tuple(item.seed for item in self.event_executions) != self.seed_account.event_seeds:
            raise ValueError("event executions must conserve seed items in seed order")
        if type(self.replay_authorized) is not bool or self.replay_authorized:
            raise ValueError(
                "TimelineVersionExecutionAccount.replay_authorized is fixed false"
            )

    @property
    def authorizes_mutation(self) -> bool:
        return False

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False

    @property
    def executes_versions(self) -> bool:
        return True


def skip_timeline_bound_version_execution(
    seed: TimelineBoundVersionSeed,
    *,
    disposition: TimelineVersionExecutionDisposition,
    write_address: LegalAddress | None = None,
) -> TimelineVersionExecution:
    """Record that a seeded item did not produce a write-family delta."""

    if type(seed) is not TimelineBoundVersionSeed:
        raise TypeError("seed must be an exact TimelineBoundVersionSeed")
    if type(disposition) is not TimelineVersionExecutionDisposition:
        raise TypeError("disposition must be TimelineVersionExecutionDisposition")
    if disposition is TimelineVersionExecutionDisposition.EXECUTED:
        raise ValueError("skip cannot use the executed disposition")
    if disposition in {
        TimelineVersionExecutionDisposition.FAILED_MISSING_PAYLOAD,
        TimelineVersionExecutionDisposition.FAILED_UNSUPPORTED_ACTION,
    }:
        raise ValueError("skip cannot use a failed construction disposition")
    return TimelineVersionExecution(
        seed=seed,
        disposition=disposition,
        write_address=write_address,
    )


def execute_timeline_bound_version_seed(
    seed: TimelineBoundVersionSeed,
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

    if type(seed) is not TimelineBoundVersionSeed:
        raise TypeError("seed must be an exact TimelineBoundVersionSeed")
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
        seed.disposition is TimelineVersionSeedDisposition.SEEDED
        and seed.address != write_address
    ):
        raise ValueError("seeded bound address must be the write address")
    if operation.action is StructuralAction.RENUMBER:
        return skip_timeline_bound_version_execution(
            seed,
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
        return TimelineVersionExecution(
            seed=seed,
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
        return TimelineVersionExecution(
            seed=seed,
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
        (
            operation.action in (StructuralAction.REPLACE, StructuralAction.HEADING_REPLACE)
            or is_text_patch_replace(operation)
        )
        and content is None
    ):
        return TimelineVersionExecution(
            seed=seed,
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
            operation.action in (StructuralAction.REPLACE, StructuralAction.INSERT)
            or is_text_patch_replace(operation)
        )
        and not repeal_placeholder
    ):
        expires = inherited_expires
    variant_kind = "temporary" if expires else "permanent"
    applicability = (
        tuple(temporal_applicability)
        if temporal_applicability
        else tuple(operation_applicability)
    )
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
    return TimelineVersionExecution(
        seed=seed,
        disposition=TimelineVersionExecutionDisposition.EXECUTED,
        write_address=write_address,
        deltas=(TimelineVersionDelta(address=write_address, version=version),),
        descendant_policy=descendant_policy,
    )


def assemble_timeline_version_execution_account(
    seed_account: TimelineBoundVersionSeedAccount,
    *,
    operation_executions: Sequence[TimelineVersionExecution] = (),
) -> TimelineVersionExecutionAccount:
    """Conserve every seed item, filling unexecuted rows with typed skips."""

    if type(seed_account) is not TimelineBoundVersionSeedAccount:
        raise TypeError("seed_account must be an exact TimelineBoundVersionSeedAccount")
    by_coordinate: dict[int, TimelineVersionExecution] = {}
    for execution in operation_executions:
        if type(execution) is not TimelineVersionExecution:
            raise TypeError("operation_executions must contain exact TimelineVersionExecution values")
        coordinate = execution.seed.binding.work_item.occurrence_ref.occurrence_coordinate
        if coordinate in by_coordinate:
            raise ValueError("duplicate version execution for one seed coordinate")
        by_coordinate[coordinate] = execution

    def _skip_for(seed: TimelineBoundVersionSeed) -> TimelineVersionExecution:
        if seed.disposition is TimelineVersionSeedDisposition.SEEDED:
            disposition = TimelineVersionExecutionDisposition.SKIPPED_PREWRITE
        else:
            disposition = _SKIP_DISPOSITION_BY_SEED[seed.disposition]
        return skip_timeline_bound_version_execution(seed, disposition=disposition)

    assembled_operations: list[TimelineVersionExecution] = []
    for seed in seed_account.operation_seeds:
        coordinate = seed.binding.work_item.occurrence_ref.occurrence_coordinate
        execution = by_coordinate.pop(coordinate, None)
        if execution is None:
            assembled_operations.append(_skip_for(seed))
            continue
        if execution.seed is not seed:
            raise ValueError("version execution must reuse the exact seed item")
        assembled_operations.append(execution)
    if by_coordinate:
        raise ValueError("version execution does not belong to this seed account")
    return TimelineVersionExecutionAccount(
        seed_account=seed_account,
        input_account_root=seed_account.input_account_root,
        operation_executions=tuple(assembled_operations),
        event_executions=tuple(
            _skip_for(seed) for seed in seed_account.event_seeds
        ),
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


@dataclass(frozen=True, slots=True, match_args=False)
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

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False

    @property
    def executes_versions(self) -> bool:
        return False

    @property
    def indexes_versions(self) -> bool:
        return self.disposition is TimelineVersionIndexDisposition.INDEXED


@dataclass(frozen=True, slots=True, match_args=False)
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
        if self.input_account_root != self.execution_account.input_account_root:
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

    @property
    def binds_targets(self) -> bool:
        return False

    @property
    def seeds_versions(self) -> bool:
        return False

    @property
    def executes_versions(self) -> bool:
        return False

    @property
    def indexes_versions(self) -> bool:
        return True

    @property
    def names_snapshot_ownership(self) -> bool:
        return True


TIMELINE_COMPLETE_VERSION_INDEX_SCHEMA = (
    "timeline.complete_version_index_account.internal.v1"
)
TIMELINE_COMPLETE_VERSION_INDEX_SCHEMA_V2 = (
    "timeline.complete_version_index_account.internal.v2"
)
_PRODUCED_VERSION_ROW_IDENTITY_SCHEMA = (
    "timeline.produced_version_row_identity.internal.v4"
)
_OUTPUT_SUBJECT_IDENTITY_SCHEMA = "timeline.produced_version_output_subject.internal.v3"
_OUTPUT_KEY_SCHEMA = "timeline.output_key.internal.v2"
_INTRINSIC_FINAL_VERSION_SCHEMA = "timeline.intrinsic_final_version.internal.v1"
_HISTORY_RECEIPT_POPULATION_SCHEMA = (
    "timeline.history_occurrence_receipt_population.internal.v1"
)
_PRODUCED_VERSION_ROW_SCHEMA = "timeline.produced_version_row.internal.v4"
_PRODUCED_VERSION_POPULATION_SCHEMA = (
    "timeline.produced_version_population.internal.v3"
)
_PRODUCTION_JOIN_SCHEMA = "timeline.version_production_join.internal.v3"
_ENRICHMENT_JOIN_SCHEMA = "timeline.version_enrichment_join.internal.v3"


class TimelineFinalVersionIdentityResidualCode(StrEnum):
    """Closed nonclaims retained beside the incumbent final-version root."""

    TEXT_ONLY_CONTENT_ROOT = "text_only_content_root"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineFinalVersionIdentityResidual:
    """Typed account of dimensions omitted by the incumbent content root."""

    code: TimelineFinalVersionIdentityResidualCode
    program_owner: str
    projection_field: str
    omitted_dimensions: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.code) is not TimelineFinalVersionIdentityResidualCode:
            raise TypeError(
                "TimelineFinalVersionIdentityResidual.code must be exact"
            )
        if self.code is not TimelineFinalVersionIdentityResidualCode.TEXT_ONLY_CONTENT_ROOT:
            raise ValueError("unsupported final-version identity residual code")
        if self.program_owner != "legal_state_value_program.incumbent_roots":
            raise ValueError("final-version residual must name its program owner")
        if self.projection_field != "content_root":
            raise ValueError("final-version residual must name content_root")
        if self.omitted_dimensions != ("attrs", "structure"):
            raise ValueError(
                "final-version residual must retain attrs and structure nonclaims"
            )
        if any(
            type(value) is not str
            for value in (
                self.program_owner,
                self.projection_field,
                *self.omitted_dimensions,
            )
        ):
            raise TypeError("final-version residual fields must be exact strings")


_FINAL_VERSION_IDENTITY_RESIDUALS = (
    TimelineFinalVersionIdentityResidual(
        code=TimelineFinalVersionIdentityResidualCode.TEXT_ONLY_CONTENT_ROOT,
        program_owner="legal_state_value_program.incumbent_roots",
        projection_field="content_root",
        omitted_dimensions=("attrs", "structure"),
    ),
)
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
_TIMELINE_HISTORY_OCCURRENCE_ROOT_SCHEMA = (
    "timeline.history_occurrence.candidate.internal.v4"
)
_TIMELINE_HISTORY_OCCURRENCE_ROOT_SCHEMA_PREVIOUS = (
    "timeline.history_occurrence.candidate.internal.v3"
)
_TIMELINE_HISTORY_OCCURRENCE_ROOT_NO_CONSUMER_NO_PERSISTENCE = True
_PRODUCER_IDENTITY_PLAN_UNAVAILABLE_RESIDUAL = (
    "TIMELINE_HISTORY_PRODUCER_IDENTITY_PLAN_UNAVAILABLE"
)
_PRODUCER_IDENTITY_JOIN_MISSING_RESIDUAL = (
    "TIMELINE_HISTORY_PRODUCER_IDENTITY_JOIN_MISSING"
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineHistoryOccurrenceReceipt:
    """One terminal receipt for one candidate occurrence in the complete index.

    The complete index requires exactly one terminal receipt per candidate
    occurrence, including base seeds, duplicate occurrences, and non-indexed
    candidates. ``sequence`` is the occurrence's position within its declared
    population order; it is source-local accounting evidence, never a legal
    precedence relation. The receipt is internal and has no public schema id
    or public ``to_wire()`` projection. ``_canonical_body`` exists solely so
    the complete index root can commit this receipt's fields; it is not an
    artifact.
    """

    population_kind: TimelineHistoryOriginKind
    disposition: TimelineVersionIndexDisposition
    sequence: int
    occurrence_root: str

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
    ) -> None:
        if type(self.population_kind) is not TimelineHistoryOriginKind:
            raise TypeError(
                "TimelineHistoryOccurrenceReceipt.population_kind must be "
                "TimelineHistoryOriginKind"
            )
        if type(self.disposition) is not TimelineVersionIndexDisposition:
            raise TypeError(
                "TimelineHistoryOccurrenceReceipt.disposition must be "
                "TimelineVersionIndexDisposition"
            )
        if type(self.sequence) is not int or self.sequence < 0:
            raise ValueError(
                "TimelineHistoryOccurrenceReceipt.sequence must be a "
                "non-negative int"
            )
        _require_root(self.occurrence_root)

    def _canonical_body(self) -> dict[str, WireValue]:
        return {
            "population_kind": self.population_kind.value,
            "disposition": self.disposition.value,
            "sequence": self.sequence,
            "occurrence_root": self.occurrence_root,
        }


def _history_receipt_population_root(
    receipts: Sequence[TimelineHistoryOccurrenceReceipt],
    *,
    population_kind: TimelineHistoryOriginKind,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _schema: str = _HISTORY_RECEIPT_POPULATION_SCHEMA,
) -> str:
    if any(receipt.population_kind is not population_kind for receipt in receipts):
        raise ValueError(
            f"receipt population_kind mismatch for {population_kind.value}"
        )
    return _identity_hash(
        {
            "schema": _schema,
            "population_kind": population_kind.value,
            "occurrence_roots": [receipt.occurrence_root for receipt in receipts],
        }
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


def _require_exact_optional_candidate_text_fields(
    fields: tuple[tuple[str, str | None], ...],
) -> None:
    """Validate optional text fields before generated equality can compare them."""

    for field_name, value in fields:
        if value is not None and type(value) is not str:
            raise TypeError(
                "TimelineHistoryCandidateOccurrence."
                f"{field_name} must be an exact str or None"
            )


def _require_exact_candidate_address_projection(
    value: JsonValue | None,
    *,
    field_name: str,
    _expected_fields: frozenset[str] = _CANDIDATE_ADDRESS_PROJECTION_FIELDS,
) -> None:
    """Validate the closed structural-address JSON species used by a candidate."""

    if value is None:
        return
    if type(value) is not dict:
        raise TypeError(
            "TimelineHistoryCandidateOccurrence."
            f"{field_name} must be an exact address projection or None"
        )
    if any(type(key) is not str for key in value) or frozenset(value) != _expected_fields:
        raise TypeError(
            "TimelineHistoryCandidateOccurrence."
            f"{field_name} must have the exact address projection fields"
        )
    path = value["path"]
    if type(path) is not list:
        raise TypeError(
            "TimelineHistoryCandidateOccurrence."
            f"{field_name}.path must be an exact list"
        )
    for index, pair in enumerate(path):
        if (
            type(pair) is not list
            or len(pair) != 2
            or any(type(component) is not str for component in pair)
        ):
            raise TypeError(
                "TimelineHistoryCandidateOccurrence."
                f"{field_name}.path[{index}] must contain two exact strings"
            )
    ordinals = value["ordinals"]
    if type(ordinals) is not list:
        raise TypeError(
            "TimelineHistoryCandidateOccurrence."
            f"{field_name}.ordinals must be an exact list"
        )
    for index, pair in enumerate(ordinals):
        if (
            type(pair) is not list
            or len(pair) != 2
            or any(type(component) is not int for component in pair)
        ):
            raise TypeError(
                "TimelineHistoryCandidateOccurrence."
                f"{field_name}.ordinals[{index}] must contain two exact ints"
            )
    for component_name in ("special", "root"):
        component = value[component_name]
        if component is not None and type(component) is not str:
            raise TypeError(
                "TimelineHistoryCandidateOccurrence."
                f"{field_name}.{component_name} must be an exact str or None"
            )
    if type(value["identity_token"]) is not str:
        raise TypeError(
            "TimelineHistoryCandidateOccurrence."
            f"{field_name}.identity_token must be an exact str"
        )


def _require_exact_candidate_source_anchor_projection(
    value: JsonValue | None,
    *,
    _expected_fields: frozenset[str] = (
        _CANDIDATE_SOURCE_ANCHOR_PROJECTION_FIELDS
    ),
) -> None:
    """Validate the closed source-anchor JSON species used by a candidate."""

    if value is None:
        return
    if type(value) is not dict:
        raise TypeError(
            "TimelineHistoryCandidateOccurrence.source_anchor must be an "
            "exact source-anchor projection or None"
        )
    if any(type(key) is not str for key in value) or frozenset(value) != _expected_fields:
        raise TypeError(
            "TimelineHistoryCandidateOccurrence.source_anchor must have the "
            "exact source-anchor projection fields"
        )
    for field_name in ("source_artifact_id", "span_unit", "quote_hash"):
        if type(value[field_name]) is not str:
            raise TypeError(
                "TimelineHistoryCandidateOccurrence.source_anchor."
                f"{field_name} must be an exact str"
            )
    for field_name in ("byte_offset", "byte_len"):
        if type(value[field_name]) is not int:
            raise TypeError(
                "TimelineHistoryCandidateOccurrence.source_anchor."
                f"{field_name} must be an exact int"
            )
    if value["span_unit"] != "byte":
        raise ValueError(
            "TimelineHistoryCandidateOccurrence.source_anchor.span_unit must "
            "be byte"
        )


def _require_exact_history_candidate_field_species(
    *,
    population_kind: TimelineHistoryOriginKind,
    subject: JsonValue | None,
    source_instrument_id: str | None,
    source_anchor: JsonValue | None,
    effective: str | None,
    enacted: str | None,
    expires: str | None,
    variant_kind: str | None,
    applicability: tuple[tuple[str, tuple[str, ...]], ...],
    content_hash: str | None,
    snapshot_ownership: str | None,
    replay_origin_op_id: str | None,
    replay_origin_action: str | None,
    replay_origin_original_target: JsonValue | None,
    replay_origin_landed_target: JsonValue | None,
    replay_origin_declared_destination: JsonValue | None,
    replay_origin_resolved_effective: str | None,
    producer_identity: TimelinePlanOperationIdentity | None,
    event_id: str | None,
    event_kind: str | None,
    _population_kind_type: type[TimelineHistoryOriginKind] = (
        TimelineHistoryOriginKind
    ),
    _producer_identity_type: type[TimelinePlanOperationIdentity] = (
        TimelinePlanOperationIdentity
    ),
    _require_optional_texts: Callable[
        [tuple[tuple[str, str | None], ...]], None
    ] = _require_exact_optional_candidate_text_fields,
    _require_address: Callable[..., None] = (
        _require_exact_candidate_address_projection
    ),
    _require_source_anchor: Callable[..., None] = (
        _require_exact_candidate_source_anchor_projection
    ),
) -> None:
    """Validate each candidate field against its declared scalar species."""

    if type(population_kind) is not _population_kind_type:
        raise TypeError(
            "TimelineHistoryCandidateOccurrence.population_kind must be "
            "TimelineHistoryOriginKind"
        )
    _require_optional_texts(
        (
            ("source_instrument_id", source_instrument_id),
            ("effective", effective),
            ("enacted", enacted),
            ("expires", expires),
            ("variant_kind", variant_kind),
            ("content_hash", content_hash),
            ("snapshot_ownership", snapshot_ownership),
            ("replay_origin_op_id", replay_origin_op_id),
            ("replay_origin_action", replay_origin_action),
            (
                "replay_origin_resolved_effective",
                replay_origin_resolved_effective,
            ),
            ("event_id", event_id),
            ("event_kind", event_kind),
        )
    )
    _require_address(subject, field_name="subject")
    _require_source_anchor(source_anchor)
    for field_name, target in (
        ("replay_origin_original_target", replay_origin_original_target),
        ("replay_origin_landed_target", replay_origin_landed_target),
        (
            "replay_origin_declared_destination",
            replay_origin_declared_destination,
        ),
    ):
        _require_address(target, field_name=field_name)
    if type(applicability) is not tuple:
        raise TypeError(
            "TimelineHistoryCandidateOccurrence.applicability must be an "
            "exact tuple"
        )
    for index, predicate in enumerate(applicability):
        if type(predicate) is not tuple or len(predicate) != 2:
            raise TypeError(
                "TimelineHistoryCandidateOccurrence.applicability items must "
                "be exact pairs"
            )
        dimension = predicate[0]
        includes = predicate[1]
        if type(dimension) is not str or not dimension:
            raise TypeError(
                "TimelineHistoryCandidateOccurrence.applicability dimension "
                f"must be an exact str (index={index})"
            )
        if type(includes) is not tuple or any(
            type(include) is not str or not include for include in includes
        ):
            raise TypeError(
                "TimelineHistoryCandidateOccurrence.applicability includes "
                "must be an exact tuple of exact strings, each non-empty "
                f"(index={index})"
            )
        if includes != tuple(sorted(set(includes))):
            raise ValueError(
                "TimelineHistoryCandidateOccurrence.applicability includes "
                "must be sorted and unique"
            )
    if producer_identity is not None and type(
        producer_identity
    ) is not _producer_identity_type:
        raise TypeError(
            "TimelineHistoryCandidateOccurrence.producer_identity must be "
            "TimelinePlanOperationIdentity or None"
        )


def _timeline_history_candidate_occurrence_root(
    occurrence: TimelineHistoryCandidateOccurrence,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _producer_identity_wire: Callable[
        [TimelinePlanOperationIdentity], dict[str, WireValue]
    ] = TimelinePlanOperationIdentity.to_wire,
    _schema: str = _TIMELINE_HISTORY_OCCURRENCE_ROOT_SCHEMA,
) -> str:
    return _identity_hash(
        {
            "schema": _schema,
            "population_kind": occurrence.population_kind.value,
            "subject": occurrence.subject,
            "source_instrument_id": occurrence.source_instrument_id,
            "source_anchor": occurrence.source_anchor,
            "effective": occurrence.effective,
            "enacted": occurrence.enacted,
            "expires": occurrence.expires,
            "variant_kind": occurrence.variant_kind,
            "applicability": [
                [dimension, list(includes)]
                for dimension, includes in occurrence.applicability
            ],
            "content_hash": occurrence.content_hash,
            "snapshot_ownership": occurrence.snapshot_ownership,
            "producer_identity": (
                None
                if occurrence.producer_identity is None
                else _producer_identity_wire(occurrence.producer_identity)
            ),
            "replay_origin": {
                "op_id": occurrence.replay_origin_op_id,
                "action": occurrence.replay_origin_action,
                "original_target": occurrence.replay_origin_original_target,
                "landed_target": occurrence.replay_origin_landed_target,
                "declared_destination": (
                    occurrence.replay_origin_declared_destination
                ),
                "resolved_effective": occurrence.replay_origin_resolved_effective,
            },
            "event_id": occurrence.event_id,
            "event_kind": occurrence.event_kind,
        }
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineHistoryCandidateOccurrence:
    """Typed identity projection for one candidate occurrence.

    Available for indexed, skipped, withheld, excluded, unavailable, and
    failed rows. It commits the currently owned candidate facts together with
    replay/origin identity and the producer's total typed identity join. It
    deliberately excludes terminal disposition, operation sequence, receipt
    sequence, and list order from identity; disposition remains accounting
    evidence on the receipt.
    """

    population_kind: TimelineHistoryOriginKind
    subject: JsonValue | None
    source_instrument_id: str | None
    source_anchor: JsonValue | None
    effective: str | None
    enacted: str | None
    expires: str | None
    variant_kind: str | None
    applicability: tuple[tuple[str, tuple[str, ...]], ...]
    content_hash: str | None
    snapshot_ownership: str | None
    replay_origin_op_id: str | None
    replay_origin_action: str | None
    replay_origin_original_target: JsonValue | None
    replay_origin_landed_target: JsonValue | None
    replay_origin_declared_destination: JsonValue | None
    replay_origin_resolved_effective: str | None
    producer_identity: TimelinePlanOperationIdentity | None = None
    event_id: str | None = None
    event_kind: str | None = None
    producer_occurrence_id: str | None = field(
        init=False,
        repr=False,
        compare=False,
        hash=False,
    )

    def __post_init__(
        self,
        _require_field_species: Callable[..., None] = (
            _require_exact_history_candidate_field_species
        ),
    ) -> None:
        _require_field_species(
            population_kind=self.population_kind,
            subject=self.subject,
            source_instrument_id=self.source_instrument_id,
            source_anchor=self.source_anchor,
            effective=self.effective,
            enacted=self.enacted,
            expires=self.expires,
            variant_kind=self.variant_kind,
            applicability=self.applicability,
            content_hash=self.content_hash,
            snapshot_ownership=self.snapshot_ownership,
            replay_origin_op_id=self.replay_origin_op_id,
            replay_origin_action=self.replay_origin_action,
            replay_origin_original_target=self.replay_origin_original_target,
            replay_origin_landed_target=self.replay_origin_landed_target,
            replay_origin_declared_destination=(
                self.replay_origin_declared_destination
            ),
            replay_origin_resolved_effective=(
                self.replay_origin_resolved_effective
            ),
            producer_identity=self.producer_identity,
            event_id=self.event_id,
            event_kind=self.event_kind,
        )
        if (
            self.population_kind is TimelineHistoryOriginKind.EXECUTED_OPERATION
            and self.producer_identity is None
        ):
            raise ValueError(
                "operation candidate occurrences require a total producer "
                "identity join"
            )
        object.__setattr__(
            self,
            "producer_occurrence_id",
            (
                None
                if self.producer_identity is None
                else self.producer_identity.occurrence_id
            ),
        )

    def occurrence_root(
        self,
        _resolve_root: Callable[[TimelineHistoryCandidateOccurrence], str] = (
            _timeline_history_candidate_occurrence_root
        ),
    ) -> str:
        """Return the domain-separated occurrence identity root."""

        return _resolve_root(self)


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


def join_timeline_history_producer_identity(
    *,
    occurrence_coordinate: int,
    plan: TimelineCompilationPlan,
    plan_operations: Mapping[int, TimelinePlanOperation],
    _identity_type: type[TimelinePlanOperationIdentity] = (
        TimelinePlanOperationIdentity
    ),
    _plan_unavailable_residual: str = (
        _PRODUCER_IDENTITY_PLAN_UNAVAILABLE_RESIDUAL
    ),
    _join_missing_residual: str = _PRODUCER_IDENTITY_JOIN_MISSING_RESIDUAL,
) -> TimelinePlanOperationIdentity:
    """Join one operation coordinate to its total producer identity.

    Never silently omits identity via nullable ``.get(...)->None``. When the
    plan row is present, return its owned identity (including status and
    residuals even when ``occurrence_id`` is absent). When the plan observer
    is unavailable and the coordinate is missing, emit a committed typed
    residual rather than dropping the axis.
    """

    if type(occurrence_coordinate) is not int or occurrence_coordinate < 0:
        raise ValueError(
            "occurrence_coordinate must be a non-negative int for producer "
            "identity join"
        )
    if type(plan) is not TimelineCompilationPlan:
        raise TypeError(
            "join_timeline_history_producer_identity requires an exact "
            "TimelineCompilationPlan"
        )
    plan_operation = plan_operations.get(occurrence_coordinate)
    if plan_operation is not None:
        return plan_operation.reference.identity
    if plan.observation_status == "unavailable":
        return _identity_type(
            identity_status="unavailable",
            residual_codes=(_plan_unavailable_residual,),
        )
    return _identity_type(
        identity_status="unavailable",
        residual_codes=(_join_missing_residual,),
    )


def project_timeline_history_candidate_occurrence(
    item: TimelineVersionIndexItem,
    *,
    population_kind: TimelineHistoryOriginKind,
    plan_operation: TimelinePlanOperation | None = None,
    plan_event: TimelinePlanEvent | None = None,
    producer_identity: TimelinePlanOperationIdentity | None = None,
    _project_address: Callable[
        [LegalAddress | None], _StructuralAddressProjection | None
    ] = _address_structural_identity,
    _project_applicability: Callable[
        [Sequence[ScopePredicate]], tuple[tuple[str, tuple[str, ...]], ...]
    ] = _applicability_projection,
    _project_replay_origin: Callable[
        [ProvisionWriteOrigin | None], _ReplayOriginProjection
    ] = _replay_origin_projection,
    _candidate_type: type[TimelineHistoryCandidateOccurrence] = (
        TimelineHistoryCandidateOccurrence
    ),
    _producer_identity_type: type[TimelinePlanOperationIdentity] = (
        TimelinePlanOperationIdentity
    ),
    _project_source_anchor: Callable[[SourceAnchor], dict[str, JsonValue]] = (
        closed_source_anchor_projection
    ),
    _producer_identity_missing_residual: str = (
        _PRODUCER_IDENTITY_JOIN_MISSING_RESIDUAL
    ),
) -> TimelineHistoryCandidateOccurrence:
    """Project candidate identity for one typed index item.

    Indexed rows prefer the landed :class:`ProvisionVersion` facts and the
    complete :class:`ProvisionWriteOrigin`. Non-indexed rows (skipped /
    withheld / excluded / unavailable / failed) remain identifiable from the
    binding work item and the matching plan operation/event facts so distinct
    source instruments or subjects never collapse onto one occurrence root.
    Terminal disposition stays on the receipt, not the candidate identity.
    Operation populations require a total producer-identity join.
    """

    version = item.version
    work_item = item.execution.seed.binding.work_item
    if population_kind is TimelineHistoryOriginKind.EXECUTED_OPERATION:
        if producer_identity is not None:
            joined_identity = producer_identity
        elif plan_operation is not None:
            joined_identity = plan_operation.reference.identity
        else:
            joined_identity = _producer_identity_type(
                identity_status="unavailable",
                residual_codes=(_producer_identity_missing_residual,),
            )
    else:
        joined_identity = producer_identity
    if version is not None:
        source = version.source
        (
            origin_op_id,
            origin_action,
            origin_original,
            origin_landed,
            origin_destination,
            origin_effective,
        ) = _project_replay_origin(version.replay_origin)
        return _candidate_type(
            population_kind=population_kind,
            subject=_project_address(item.address),
            source_instrument_id=(
                source.statute_id if source is not None else None
            ),
            source_anchor=(
                _project_source_anchor(source.source_anchor)
                if source is not None and source.source_anchor is not None
                else None
            ),
            effective=version.effective,
            enacted=version.enacted,
            expires=version.expires or None,
            variant_kind=version.variant_kind,
            applicability=_project_applicability(version.applicability),
            content_hash=version.content_hash,
            snapshot_ownership=version.snapshot_ownership or None,
            replay_origin_op_id=origin_op_id,
            replay_origin_action=origin_action,
            replay_origin_original_target=origin_original,
            replay_origin_landed_target=origin_landed,
            replay_origin_declared_destination=origin_destination,
            replay_origin_resolved_effective=origin_effective,
            producer_identity=joined_identity,
            event_id=plan_event.event_id if plan_event is not None else None,
            event_kind=plan_event.kind if plan_event is not None else None,
        )

    subject = _project_address(work_item.named_source_target)
    if subject is None and plan_operation is not None:
        subject = _project_address(plan_operation.reference.target)
    if plan_operation is not None:
        return _candidate_type(
            population_kind=population_kind,
            subject=subject,
            source_instrument_id=plan_operation.reference.source_statute or None,
            source_anchor=None,
            effective=plan_operation.effective or None,
            enacted=None,
            expires=None,
            variant_kind=None,
            applicability=tuple(
                (predicate.dimension, predicate.includes)
                for predicate in plan_operation.applicability
            ),
            content_hash=None,
            snapshot_ownership=None,
            replay_origin_op_id=plan_operation.reference.operation_id,
            replay_origin_action=plan_operation.action,
            replay_origin_original_target=_project_address(
                plan_operation.reference.target
            ),
            replay_origin_landed_target=subject,
            replay_origin_declared_destination=None,
            replay_origin_resolved_effective=plan_operation.effective or None,
            producer_identity=joined_identity,
            event_id=None,
            event_kind=None,
        )
    if plan_event is not None:
        return _candidate_type(
            population_kind=population_kind,
            subject=subject,
            source_instrument_id=plan_event.source_statute or None,
            source_anchor=None,
            effective=plan_event.effective or None,
            enacted=None,
            expires=plan_event.expires or None,
            variant_kind=None,
            applicability=(),
            content_hash=None,
            snapshot_ownership=None,
            replay_origin_op_id=None,
            replay_origin_action=None,
            replay_origin_original_target=None,
            replay_origin_landed_target=None,
            replay_origin_declared_destination=None,
            replay_origin_resolved_effective=None,
            producer_identity=None,
            event_id=plan_event.event_id,
            event_kind=plan_event.kind,
        )
    return _candidate_type(
        population_kind=population_kind,
        subject=subject,
        source_instrument_id=None,
        source_anchor=None,
        effective=None,
        enacted=None,
        expires=None,
        variant_kind=None,
        applicability=(),
        content_hash=None,
        snapshot_ownership=None,
        replay_origin_op_id=None,
        replay_origin_action=None,
        replay_origin_original_target=None,
        replay_origin_landed_target=None,
        replay_origin_declared_destination=None,
        replay_origin_resolved_effective=None,
        producer_identity=joined_identity,
    )


def _timeline_complete_version_index_account_root(
    account: TimelineCompleteVersionIndexAccount,
    _receipt_body: Callable[
        [TimelineHistoryOccurrenceReceipt], dict[str, WireValue]
    ] = TimelineHistoryOccurrenceReceipt._canonical_body,
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _schema_v2: str = TIMELINE_COMPLETE_VERSION_INDEX_SCHEMA_V2,
) -> str:
    """Canonical reliance read path for the complete version-index root."""

    body: dict[str, JsonValue] = {
        "schema": account.schema,
        "complete_history_input_root": account.complete_history_input_root,
        "legacy_input_account_root": account.legacy_index_account.input_account_root,
        "finalized_map_root": account.finalized_map_root,
        "base_receipts": [
            _receipt_body(receipt) for receipt in account.base_receipts
        ],
        "operation_receipts": [
            _receipt_body(receipt) for receipt in account.operation_receipts
        ],
        "event_receipts": [
            _receipt_body(receipt) for receipt in account.event_receipts
        ],
        "migration_receipts": [
            _receipt_body(receipt) for receipt in account.migration_receipts
        ],
        "contribution_receipts": [
            _receipt_body(receipt) for receipt in account.contribution_receipts
        ],
    }
    if account.schema == _schema_v2:
        body.update(
            {
                "legacy_index_projection_root": account.legacy_index_projection_root,
                "produced_version_population_root": (
                    account.produced_version_population_root
                ),
                "production_join_population_root": (
                    account.production_join_population_root
                ),
                "enrichment_join_population_root": (
                    account.enrichment_join_population_root
                ),
                "reconciliation_receipt_population_root": (
                    account.reconciliation_receipt_population_root
                ),
                "base_receipt_population_root": account.base_receipt_population_root,
                "operation_receipt_population_root": (
                    account.operation_receipt_population_root
                ),
                "event_receipt_population_root": account.event_receipt_population_root,
                "migration_receipt_population_root": (
                    account.migration_receipt_population_root
                ),
                "contribution_receipt_population_root": (
                    account.contribution_receipt_population_root
                ),
            }
        )
    return _identity_hash(body)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineCompleteVersionIndexAccount:
    """Canonical complete version-index account.

    Retains the exact legacy :class:`TimelineVersionIndexAccount` as a named
    compatibility projection and commits base, operation, and event receipts
    under one complete index root bound to the exact complete-history input
    root. The current policy declares migration-produced and committed-
    contribution populations but constructs both empty. The account is
    internal: it has no public schema id, no ``to_wire()``, and no
    permission or capability surface. Its fixed final-version identity
    residual records the incumbent text-only content-root limitation without
    entering the complete-index digest preimage.
    """

    legacy_index_account: TimelineVersionIndexAccount
    complete_history_input_root: str
    finalized_map_root: str
    base_receipts: tuple[TimelineHistoryOccurrenceReceipt, ...] = ()
    operation_receipts: tuple[TimelineHistoryOccurrenceReceipt, ...] = ()
    event_receipts: tuple[TimelineHistoryOccurrenceReceipt, ...] = ()
    migration_receipts: tuple[TimelineHistoryOccurrenceReceipt, ...] = ()
    contribution_receipts: tuple[TimelineHistoryOccurrenceReceipt, ...] = ()
    legacy_index_projection_root: str = ""
    produced_version_population_root: str = ""
    production_join_population_root: str = ""
    enrichment_join_population_root: str = ""
    reconciliation_receipt_population_root: str = ""
    base_receipt_population_root: str = ""
    operation_receipt_population_root: str = ""
    event_receipt_population_root: str = ""
    migration_receipt_population_root: str = ""
    contribution_receipt_population_root: str = ""
    final_version_identity_residuals: tuple[
        TimelineFinalVersionIdentityResidual, ...
    ] = _FINAL_VERSION_IDENTITY_RESIDUALS
    schema: str = TIMELINE_COMPLETE_VERSION_INDEX_SCHEMA

    def __post_init__(
        self,
        _index_account_type: type[TimelineVersionIndexAccount] = (
            TimelineVersionIndexAccount
        ),
        _receipt_type: type[TimelineHistoryOccurrenceReceipt] = (
            TimelineHistoryOccurrenceReceipt
        ),
        _receipt_population_root: Callable[..., str] = (
            _history_receipt_population_root
        ),
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _schema_v1: str = TIMELINE_COMPLETE_VERSION_INDEX_SCHEMA,
        _schema_v2: str = TIMELINE_COMPLETE_VERSION_INDEX_SCHEMA_V2,
        _expected_residuals: tuple[TimelineFinalVersionIdentityResidual, ...] = (
            _FINAL_VERSION_IDENTITY_RESIDUALS
        ),
    ) -> None:
        if type(self.schema) is not str:
            raise TypeError(
                "TimelineCompleteVersionIndexAccount.schema must be an exact str"
            )
        if self.schema not in {
            _schema_v1,
            _schema_v2,
        }:
            raise ValueError(
                "TimelineCompleteVersionIndexAccount.schema is not supported"
            )
        if type(self.legacy_index_account) is not _index_account_type:
            raise TypeError(
                "TimelineCompleteVersionIndexAccount.legacy_index_account must "
                "be an exact TimelineVersionIndexAccount"
            )
        if type(self.final_version_identity_residuals) is not tuple or any(
            type(item) is not TimelineFinalVersionIdentityResidual
            for item in self.final_version_identity_residuals
        ):
            raise TypeError(
                "TimelineCompleteVersionIndexAccount."
                "final_version_identity_residuals must contain exact residuals"
            )
        if self.final_version_identity_residuals != _expected_residuals:
            raise ValueError(
                "TimelineCompleteVersionIndexAccount must retain the incumbent "
                "final-version content-root residual"
            )
        _require_root(self.complete_history_input_root)
        _require_root(self.finalized_map_root)
        for name, receipts, kind in (
            ("base_receipts", self.base_receipts, TimelineHistoryOriginKind.BASE_VERSION),
            (
                "operation_receipts",
                self.operation_receipts,
                TimelineHistoryOriginKind.EXECUTED_OPERATION,
            ),
            (
                "event_receipts",
                self.event_receipts,
                TimelineHistoryOriginKind.TEMPORAL_EVENT,
            ),
            (
                "migration_receipts",
                self.migration_receipts,
                TimelineHistoryOriginKind.MIGRATION_PRODUCED,
            ),
            (
                "contribution_receipts",
                self.contribution_receipts,
                TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION,
            ),
        ):
            if type(receipts) is not tuple or any(
                type(item) is not _receipt_type for item in receipts
            ):
                raise TypeError(
                    f"TimelineCompleteVersionIndexAccount.{name} must contain "
                    "exact TimelineHistoryOccurrenceReceipt values"
                )
            if any(item.population_kind is not kind for item in receipts):
                raise ValueError(
                    f"TimelineCompleteVersionIndexAccount.{name} must carry "
                    f"only {kind.value} receipts"
                )
            if tuple(item.sequence for item in receipts) != tuple(
                range(len(receipts))
            ):
                raise ValueError(
                    f"TimelineCompleteVersionIndexAccount.{name} must number "
                    "receipts by declared population order"
                )
        if len(self.operation_receipts) != len(self.legacy_index_account.operation_items):
            raise ValueError(
                "operation_receipts must conserve the legacy operation_items "
                "population 1:1"
            )
        if len(self.event_receipts) != len(self.legacy_index_account.event_items):
            raise ValueError(
                "event_receipts must conserve the legacy event_items "
                "population 1:1"
            )
        if self.migration_receipts:
            raise ValueError(
                "TimelineCompleteVersionIndexAccount.migration_receipts is "
                "declared but proved empty by the current policy; no migration-produced "
                "version population exists at this compile stage today"
            )
        if self.contribution_receipts:
            raise ValueError(
                "TimelineCompleteVersionIndexAccount.contribution_receipts is "
                "declared but must be empty under the current policy"
            )
        if self.schema == _schema_v2:
            for name, root in (
                ("legacy_index_projection_root", self.legacy_index_projection_root),
                (
                    "produced_version_population_root",
                    self.produced_version_population_root,
                ),
                (
                    "production_join_population_root",
                    self.production_join_population_root,
                ),
                (
                    "enrichment_join_population_root",
                    self.enrichment_join_population_root,
                ),
                (
                    "reconciliation_receipt_population_root",
                    self.reconciliation_receipt_population_root,
                ),
                ("base_receipt_population_root", self.base_receipt_population_root),
                (
                    "operation_receipt_population_root",
                    self.operation_receipt_population_root,
                ),
                ("event_receipt_population_root", self.event_receipt_population_root),
                (
                    "migration_receipt_population_root",
                    self.migration_receipt_population_root,
                ),
                (
                    "contribution_receipt_population_root",
                    self.contribution_receipt_population_root,
                ),
            ):
                _require_root(root)
            expected_base = _receipt_population_root(
                self.base_receipts,
                population_kind=TimelineHistoryOriginKind.BASE_VERSION,
            )
            if self.base_receipt_population_root != expected_base:
                raise ValueError(
                    "base_receipt_population_root does not recompute from receipts"
                )
            expected_operation = _receipt_population_root(
                self.operation_receipts,
                population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
            )
            if self.operation_receipt_population_root != expected_operation:
                raise ValueError(
                    "operation_receipt_population_root does not recompute from receipts"
                )
            expected_event = _receipt_population_root(
                self.event_receipts,
                population_kind=TimelineHistoryOriginKind.TEMPORAL_EVENT,
            )
            if self.event_receipt_population_root != expected_event:
                raise ValueError(
                    "event_receipt_population_root does not recompute from receipts"
                )
            expected_migration = _receipt_population_root(
                self.migration_receipts,
                population_kind=TimelineHistoryOriginKind.MIGRATION_PRODUCED,
            )
            if self.migration_receipt_population_root != expected_migration:
                raise ValueError(
                    "migration_receipt_population_root does not recompute from receipts"
                )
            expected_contribution = _receipt_population_root(
                self.contribution_receipts,
                population_kind=TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION,
            )
            if self.contribution_receipt_population_root != expected_contribution:
                raise ValueError(
                    "contribution_receipt_population_root does not recompute from receipts"
                )

    @property
    def complete_index_root(
        self,
        _resolve_root: Callable[[TimelineCompleteVersionIndexAccount], str] = (
            _timeline_complete_version_index_account_root
        ),
    ) -> str:
        """Delegate to the captured canonical complete-index root reader.

        Binds the exact complete-history input root, not the legacy
        input-account root, and is domain-separated from both legacy roots. It
        also binds ``finalized_map_root`` so a map carrying an unreceipted
        extra address or version cannot retain a prior complete index root
        even before ``TimelineVersionIndexFinalization`` performs its
        reverse-coverage check. Evidence-only final-version identity residuals
        are deliberately outside this incumbent digest.
        """

        return _resolve_root(self)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineHistoryBaseOccurrencePopulation:
    """Typed base-seed occurrence population joined to compile accounts."""

    occurrence_roots: tuple[str, ...]
    row_count: int
    population_root: str
    complete_history_input_root: str
    input_account_root: str

    def __post_init__(
        self,
        _require_root: Callable[[JsonValue], str] = _require_account_root,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> None:
        if type(self.occurrence_roots) is not tuple:
            raise TypeError(
                "TimelineHistoryBaseOccurrencePopulation.occurrence_roots "
                "must be a tuple"
            )
        for occurrence_root in self.occurrence_roots:
            _require_root(occurrence_root)
        if type(self.row_count) is not int or self.row_count < 0:
            raise ValueError(
                "TimelineHistoryBaseOccurrencePopulation.row_count must be a "
                "non-negative int"
            )
        if self.row_count != len(self.occurrence_roots):
            raise ValueError(
                "TimelineHistoryBaseOccurrencePopulation.row_count must equal "
                "len(occurrence_roots)"
            )
        _require_root(self.population_root)
        _require_root(self.complete_history_input_root)
        _require_root(self.input_account_root)
        expected_population_root = _identity_hash(
            {
                "schema": "lawvm.timeline_history_base_occurrence_population.v1",
                "occurrence_roots": list(self.occurrence_roots),
                "complete_history_input_root": self.complete_history_input_root,
                "input_account_root": self.input_account_root,
            }
        )
        if self.population_root != expected_population_root:
            raise ValueError(
                "TimelineHistoryBaseOccurrencePopulation.population_root does "
                "not join its rows and account roots"
            )

    @classmethod
    def build(
        cls,
        *,
        occurrence_roots: tuple[str, ...],
        complete_history_input_root: str,
        input_account_root: str,
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    ) -> TimelineHistoryBaseOccurrencePopulation:
        population_root = _identity_hash(
            {
                "schema": "lawvm.timeline_history_base_occurrence_population.v1",
                "occurrence_roots": list(occurrence_roots),
                "complete_history_input_root": complete_history_input_root,
                "input_account_root": input_account_root,
            }
        )
        return cls(
            occurrence_roots=occurrence_roots,
            row_count=len(occurrence_roots),
            population_root=population_root,
            complete_history_input_root=complete_history_input_root,
            input_account_root=input_account_root,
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


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineHistoryEmptyDeclaredPopulation:
    """Declared-empty migration or contribution population.

    Finalization consumes this typed empty population rather than a raw
    receipt tuple or a defaulted empty argument.
    """

    kind: TimelineHistoryOriginKind

    def __post_init__(self) -> None:
        if type(self.kind) is not TimelineHistoryOriginKind:
            raise TypeError(
                "TimelineHistoryEmptyDeclaredPopulation.kind must be an exact "
                "TimelineHistoryOriginKind"
            )
        if self.kind not in {
            TimelineHistoryOriginKind.MIGRATION_PRODUCED,
            TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION,
        }:
            raise ValueError(
                "TimelineHistoryEmptyDeclaredPopulation.kind must be "
                "migration_produced or committed_contribution"
            )


_FINALIZED_MAP_ROOT_SCHEMA = "lawvm.timeline.finalized_map.v3"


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


TimelineVersionProducer = (
    "BaseVersionProducer | OperationVersionProducer | TemporalEventVersionProducer"
)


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
    """Declared-but-empty committed-contribution arm of the closed producer sum.

    Structurally present so the producer sum is closed; the current profile
    requires its declared population to be exactly empty. It deliberately does
    not carry a :class:`TimelineInputOccurrenceRef` because the executable
    input-population enum would make a committed contribution look executable.
    No workspace writer path accepts it; populating it belongs to the later
    contribution family gate. The producer root grants no replay authority.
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
    map mutation. The migration and committed-contribution partitions are
    structurally present and must be exactly empty in the current profile:
    they have no callable writer path and no replay authority until their
    later family gates. Declaring a producer authorizes nothing; it only
    fixes the accounting denominator a write must already belong to.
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
        if self.committed_contribution:
            raise ValueError(
                "the committed-contribution partition is declared but must be "
                "exactly empty"
            )
        roots = [
            producer.producer_root
            for producer in (*self.base, *self.operation, *self.temporal_event)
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
        BaseVersionProducer | OperationVersionProducer | TemporalEventVersionProducer,
        ...,
    ]:
        """Declared producers with a writer path, in declaration order."""
        return (*self.base, *self.operation, *self.temporal_event)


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


def _expected_base_seed_versions(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    _validate_map: Callable[
        [Mapping[LegalAddress, ProvisionTimeline]], None
    ] = _require_timeline_map_key_address_join,
) -> tuple[tuple[LegalAddress, ProvisionVersion], ...]:
    """Select the one base-seed version per address from finalized timelines.

    Statute-title facet addresses are excluded; they are not part of the
    base-seed occurrence population. This selector is shared by
    :func:`_expected_base_occurrence_roots_from_timelines` and the reverse
    finalized-map coverage check so both use one owner for "which version is
    the base seed at this address".
    """

    _validate_map(timelines)
    pairs: list[tuple[LegalAddress, ProvisionVersion]] = []
    for address, timeline in timelines.items():
        if type(address) is not LegalAddress:
            raise TypeError("timeline map keys must be LegalAddress")
        if type(timeline) is not ProvisionTimeline:
            raise TypeError("timeline map values must be ProvisionTimeline")
        if address.special is not None:
            continue
        for version in timeline.versions:
            if version.operation_sequence == 0 and version.replay_origin is None:
                pairs.append((address, version))
                break
    return tuple(pairs)


def _expected_base_occurrence_roots_from_timelines(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    _expected_versions: Callable[
        [Mapping[LegalAddress, ProvisionTimeline]],
        tuple[tuple[LegalAddress, ProvisionVersion], ...],
    ] = _expected_base_seed_versions,
    _project_seed: Callable[..., JsonValue] = (
        _timeline_base_seed_identity_projection
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> tuple[str, ...]:
    """Rebuild base-seed occurrence roots from finalized timeline base versions."""

    return tuple(
        _identity_hash(
            _project_seed(
                address,
                content_root=version.content_hash,
            )
        )
        for address, version in _expected_versions(timelines)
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


type TimelineProducedVersionOutputSubject = (
    TimelineBaseStructuralSeedOutputSubject
    | TimelineBaseTitleOrFacetSeedOutputSubject
    | TimelineOperationPrimaryOutputSubject
    | TimelinePayloadDescendantOutputSubject
    | TimelineRenumberSourceOutputSubject
    | TimelineRenumberDestinationOutputSubject
    | TimelineAncestorDerivedDescendantOutputSubject
    | TimelineTemporalEventOutputSubject
)


def _closed_output_subject_for_producer(
    *,
    output_role: TimelineProducedVersionOutputRole,
    address: LegalAddress,
    producer: BaseVersionProducer
    | OperationVersionProducer
    | TemporalEventVersionProducer,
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
    | TemporalEventVersionProducer,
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

    def validate(
        *,
        output_role: TimelineProducedVersionOutputRole,
        output_subject: TimelineProducedVersionOutputSubject,
        address: LegalAddress,
        producer: BaseVersionProducer
        | OperationVersionProducer
        | TemporalEventVersionProducer,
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


def _intrinsic_final_version_projection(
    version: ProvisionVersion,
    _version_type: type[ProvisionVersion] = ProvisionVersion,
    _project_origin: Callable[
        [ProvisionWriteOrigin | None],
        _ReplayOriginProjection,
    ] = _replay_origin_projection,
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
    if version.content is not None:
        _project_content(version.content)
    source = version.source
    (
        _legacy_origin_op_id,
        origin_action,
        origin_original,
        origin_landed,
        origin_destination,
        origin_effective,
    ) = _project_origin(version.replay_origin)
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
        "content_root": _content_hash(version.content),
        "source": _project_source(source) if source is not None else None,
        "snapshot_ownership": version.snapshot_ownership,
        "replay_origin": {
            "action": origin_action,
            "original_target": origin_original,
            "landed_target": origin_landed,
            "declared_destination": origin_destination,
            "resolved_effective": origin_effective,
        },
    }


def _provision_version_root(
    version: ProvisionVersion,
    _project_version: Callable[[ProvisionVersion], JsonValue] = (
        _intrinsic_final_version_projection
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    return _identity_hash(_project_version(version))


def _validate_final_version_carrier(
    version: ProvisionVersion,
    _version_type: type[ProvisionVersion] = ProvisionVersion,
    _content_hash: Callable[[IRNode | None], str] = irnode_content_hash,
) -> None:
    if type(version) is not _version_type:
        raise TypeError("version must be an exact ProvisionVersion")
    recomputed = _content_hash(version.content)
    if version.content_hash != recomputed:
        raise ValueError(
            "ProvisionVersion.content_hash does not match recomputed content hash"
        )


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
    producer: BaseVersionProducer | OperationVersionProducer | TemporalEventVersionProducer,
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
) -> OutputKey:
    _validate_output_subject(
        output_role=output_role,
        output_subject=output_subject,
        address=address,
        producer=producer,
    )
    _validate_version(final_version)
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
    producer: BaseVersionProducer | OperationVersionProducer | TemporalEventVersionProducer,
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
    producer: BaseVersionProducer | OperationVersionProducer | TemporalEventVersionProducer,
    _base_producer_type: type[BaseVersionProducer] = BaseVersionProducer,
    _operation_producer_type: type[OperationVersionProducer] = (
        OperationVersionProducer
    ),
    _event_producer_type: type[TemporalEventVersionProducer] = (
        TemporalEventVersionProducer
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
    raise TypeError("producer must be a closed version producer variant")


def _compute_row_root(
    *,
    row_identity: str,
    output_key: OutputKey,
    producer: BaseVersionProducer | OperationVersionProducer | TemporalEventVersionProducer,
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
    producer: BaseVersionProducer | OperationVersionProducer | TemporalEventVersionProducer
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


# Produced-version population alias retained for compile-result carriers.
TimelineProducedVersionLedger = TimelineProducedVersionPopulation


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
    produced_rows = sorted(
        zip(produced_row_identities, produced_row_roots, strict=True),
        key=lambda pair: pair[0],
    )
    return _identity_hash(
        {
            "schema": _schema,
            "producer_root": producer_root,
            "input_occurrence_root": input_occurrence_root,
            "terminal_receipt_root": terminal_receipt_root,
            "produced_row_identities": [identity for identity, _root in produced_rows],
            "produced_row_roots": [root for _identity, root in produced_rows],
            "enrichment_join_roots": sorted(enrichment_join_roots),
        }
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineVersionProductionJoin:
    producer: BaseVersionProducer | OperationVersionProducer | TemporalEventVersionProducer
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
    | TemporalEventVersionProducer,
    _base_producer_type: type[BaseVersionProducer] = BaseVersionProducer,
    _operation_producer_type: type[OperationVersionProducer] = (
        OperationVersionProducer
    ),
    _event_producer_type: type[TemporalEventVersionProducer] = (
        TemporalEventVersionProducer
    ),
) -> str:
    """Derive a production join's input claim from its retained producer."""

    if type(producer) is _base_producer_type:
        return producer.base_occurrence_root
    if type(producer) is _operation_producer_type:
        return producer.operation_occurrence_root
    if type(producer) is _event_producer_type:
        return producer.event_occurrence_root
    raise TypeError("production join producer must be an exact writable variant")


def _production_join_terminal_root_from_producer(
    producer: BaseVersionProducer
    | OperationVersionProducer
    | TemporalEventVersionProducer,
    _base_producer_type: type[BaseVersionProducer] = BaseVersionProducer,
    _operation_producer_type: type[OperationVersionProducer] = (
        OperationVersionProducer
    ),
    _event_producer_type: type[TemporalEventVersionProducer] = (
        TemporalEventVersionProducer
    ),
) -> str:
    """Derive a production join's terminal claim from its retained producer."""

    if type(producer) is _base_producer_type:
        return producer.terminal_receipt_root
    if type(producer) is _operation_producer_type:
        return producer.execution_terminal_receipt_root
    if type(producer) is _event_producer_type:
        return producer.event_occurrence_root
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


# This module is definition-complete for every symbol imported by
# timeline_results at this point.  The staged module-level import lets both
# modules capture the exact complete-history carrier without a per-call import.
from lawvm.core.timeline_results import (  # noqa: E402
    TimelineCompilationInputAccount,
    TimelineCompleteHistoryInputAccount,
    _timeline_complete_history_input_account_from_legacy,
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
) -> JsonValue:
    """Incumbent complete serving-history carrier projection.

    This compatibility projection deliberately retains legacy enumeration
    fields and the text-only content hash. It is not an output-identity or
    finalized-map root preimage. Enrichment comparison adds canonical IR
    content through :func:`_enrichment_provision_version_projection`.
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
    (
        origin_op_id,
        origin_action,
        origin_original,
        origin_landed,
        origin_destination,
        origin_effective,
    ) = _project_origin(version.replay_origin)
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
        "content_hash": _content_hash(version.content),
        "source": (
            _project_source(source) if source is not None else None
        ),
        "snapshot_ownership": version.snapshot_ownership or None,
        "replay_origin": {
            "op_id": origin_op_id,
            "action": origin_action,
            "original_target": origin_original,
            "landed_target": origin_landed,
            "declared_destination": origin_destination,
            "resolved_effective": origin_effective,
        },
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
class StandaloneEventOccurrenceUnavailable:
    """Fail-closed result for the predecessor route without an occurrence ref."""

    event: TemporalEvent
    diagnostics: tuple["TimelineIssue", ...]

    def __post_init__(self) -> None:
        if type(self.event) is not TemporalEvent:
            raise TypeError("event must be an exact TemporalEvent")
        if type(self.diagnostics) is not tuple:
            raise TypeError("diagnostics must be an exact tuple")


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


def _timeline_root_from_canonical_preimage(
    *,
    preimage: bytes,
    schema: str,
    profile: str,
    _decode: Callable[[bytes], JsonValue] = (
        _decode_timeline_canonical_preimage
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
) -> str:
    """Hash one detached root preimage after exact domain validation."""

    if type(schema) is not str or type(profile) is not str:
        raise TypeError("timeline root schema and profile must be exact strings")
    decoded = _decode(preimage)
    if type(decoded) is not dict:
        raise TypeError("timeline root preimage must decode to an exact object")
    if "schema" not in decoded or decoded["schema"] != schema:
        raise ValueError("timeline root preimage schema does not match its inventory")
    if "profile" not in decoded or decoded["profile"] != profile:
        raise ValueError("timeline root preimage profile does not match its inventory")
    return _identity_hash(decoded)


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


def _require_timeline_output_root_inventory(
    inventory: "TimelineOutputRootInventory",  # pep649-forward-ref: validator precedes carrier
    _entry_type: type[TimelineOutputRootInventoryEntry] = (
        TimelineOutputRootInventoryEntry
    ),
    _value_root: Callable[[bytes], str] = _timeline_value_map_root,
    _occurrence_root: Callable[[bytes], str] = (
        _timeline_occurrence_mapping_root
    ),
    _account_root: Callable[[bytes], str] = _timeline_output_account_root,
    _decode: Callable[[bytes], JsonValue] = (
        _decode_timeline_canonical_preimage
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
) -> None:
    """Require exact domains and roots for a three-entry internal inventory."""

    if type(inventory) is not TimelineOutputRootInventory:
        raise TypeError("root inventory must be TimelineOutputRootInventory")
    entries = (
        (
            inventory.value_map,
            _value_domain,
            _value_schema,
            _value_profile,
            _value_root,
        ),
        (
            inventory.occurrence_mapping,
            _occurrence_domain,
            _occurrence_schema,
            _occurrence_profile,
            _occurrence_root,
        ),
        (
            inventory.output_account,
            _account_domain,
            _account_schema,
            _account_profile,
            _account_root,
        ),
    )
    for entry, domain, schema, profile, root_resolver in entries:
        if type(entry) is not _entry_type:
            raise TypeError("root inventory entries must use the exact entry type")
        if (
            entry.domain is not domain
            or entry.schema != schema
            or entry.profile != profile
        ):
            raise ValueError("root inventory schema/profile identity is incorrect")
        if root_resolver(entry.canonical_preimage) != entry.baseline_root:
            raise ValueError("root inventory baseline does not recompute")
    account_preimage = _decode(inventory.output_account.canonical_preimage)
    if type(account_preimage) is not dict:
        raise TypeError("output account preimage must decode to an exact object")
    for name, expected in (
        ("value_map_root", inventory.value_map.baseline_root),
        (
            "occurrence_mapping_root",
            inventory.occurrence_mapping.baseline_root,
        ),
    ):
        if name not in account_preimage or account_preimage[name] != expected:
            raise ValueError("output account must commit both preceding roots")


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


def _require_timeline_frozen_output_product(
    product: "TimelineFrozenOutputProduct",  # pep649-forward-ref: validator precedes carrier
    _require_inventory: Callable[[TimelineOutputRootInventory], None] = (
        _require_timeline_output_root_inventory
    ),
    _decode: Callable[[bytes], JsonValue] = (
        _decode_timeline_canonical_preimage
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _require_root: Callable[[JsonValue], str] = _require_account_root,
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
    _serving_schema: str = _TIMELINE_FROZEN_SERVING_VALUE_MAP_SCHEMA,
    _intrinsic_version_schema: str = _INTRINSIC_FINAL_VERSION_SCHEMA,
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
    _require_inventory(product.root_inventory)

    serving_projection = _decode(product.serving_value_map_projection)
    value_preimage = _decode(
        product.root_inventory.value_map.canonical_preimage
    )
    occurrence_preimage = _decode(
        product.root_inventory.occurrence_mapping.canonical_preimage
    )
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
    if value_timelines != expected_value_timelines:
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
    if observed_placement_join != expected_placement_join:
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
    account_preimage = _decode(product.output_account.canonical_preimage)
    if type(account_preimage) is not dict:
        raise TypeError("output account preimage must decode to an exact object")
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
        if _decode(section_bytes) != account_preimage[section_name]:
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
        _intrinsic_final_version_projection
    ),
) -> JsonValue:
    """Detach one complete produced-output ledger row."""

    if type(row) is not _row_type:
        raise TypeError("row must be an exact TimelineProducedVersionRow")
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
    diagnostic: "TimelineIssue",  # pep649-forward-ref: avoid runtime import cycle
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
        _intrinsic_final_version_projection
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


def _detach_timeline_serving_map(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    _validate_map: Callable[
        [Mapping[LegalAddress, ProvisionTimeline]], None
    ] = _require_timeline_map_key_address_join,
    _address_key: Callable[[LegalAddress], bytes] = (
        _canonical_address_projection_key
    ),
    _detach_version: Callable[[ProvisionVersion], ProvisionVersion] = (
        detach_timeline_frozen_provision_version
    ),
) -> Mapping[LegalAddress, ProvisionTimeline]:
    """Reconstruct every carrier graph served after workspace finish."""

    _validate_map(timelines)
    detached: dict[LegalAddress, ProvisionTimeline] = {}
    detached_version_by_source_id: dict[int, ProvisionVersion] = {}
    for address in sorted(timelines, key=_address_key):
        detached_address = LegalAddress(
            path=tuple((kind, label) for kind, label in address.path),
            special=address.special,
            ordinals=tuple(address.ordinals),
            root=address.root,
        )
        detached_versions_list: list[ProvisionVersion] = []
        for version in timelines[address].versions:
            source_id = id(version)
            if source_id in detached_version_by_source_id:
                detached_version = detached_version_by_source_id[source_id]
            else:
                detached_version = _detach_version(version)
                detached_version_by_source_id[source_id] = detached_version
            detached_versions_list.append(detached_version)
        detached[detached_address] = ProvisionTimeline(
            address=detached_address,
            versions=tuple(detached_versions_list),
        )
    return MappingProxyType(detached)


def _freeze_timeline_output_product(
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    slots: Mapping[LegalAddress, Sequence[_MapVersionSlot]],
    declared_population: TimelineDeclaredProducerPopulation,
    produced_population: TimelineProducedVersionPopulation,
    join_populations: TimelineProducedVersionJoinPopulations,
    standalone_event_applications: tuple[StandaloneEventPlanApplied, ...],
    transformation_receipts: tuple[TimelineTransformationWriterReceipt, ...],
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
    _value_root: Callable[[bytes], str] = _timeline_value_map_root,
    _occurrence_root: Callable[[bytes], str] = (
        _timeline_occurrence_mapping_root
    ),
    _account_root: Callable[[bytes], str] = _timeline_output_account_root,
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
        "schema": _account_schema,
        "profile": _account_profile,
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
    account_preimage_bytes = _canonical_bytes(account_preimage)
    output_account_root = _account_root(account_preimage_bytes)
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
            schema=_account_schema,
            profile=_account_profile,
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
    )
    return TimelineFrozenOutputProduct(
        serving_value_map_projection=serving_value_map_bytes,
        placement_relation_projection=occurrence_preimage_bytes,
        output_account=frozen_account,
        root_inventory=inventory,
    )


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


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineMapWorkspaceFinishBundle:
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
        """Re-run the serving-map/frozen-product equality on demand."""

        _require_consistency(self)

    def __post_init__(
        self,
        _require_consistency: Callable[
            [TimelineMapWorkspaceFinishBundle], None
        ] = _require_timeline_finish_bundle_frozen_consistency,
    ) -> None:
        _require_consistency(self)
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


class _TimelineProducedRowDraft:
    __slots__ = (
        "producer",
        "output_role",
        "output_subject",
        "output_key",
        "address",
        "initial_version",
        "final_version",
        "enrichment_chain_root",
        "row_identity",
        "occurrence_handle",
    )

    def __init__(
        self,
        *,
        producer: BaseVersionProducer
        | OperationVersionProducer
        | TemporalEventVersionProducer,
        output_role: TimelineProducedVersionOutputRole,
        output_subject: TimelineProducedVersionOutputSubject,
        address: LegalAddress,
        initial_version: ProvisionVersion,
        final_version: ProvisionVersion,
        occurrence_handle: int,
        enrichment_chain_root: str | None = None,
        _compute_key: Callable[..., OutputKey] = _compute_output_key,
        _cross_check_key: Callable[..., None] = (
            _validate_output_key_against_row_fields
        ),
        _validate_version: Callable[[ProvisionVersion], None] = (
            _validate_final_version_carrier
        ),
        _compute_identity: Callable[..., str] = _compute_row_identity,
    ) -> None:
        _validate_version(initial_version)
        _validate_version(final_version)
        self.producer = producer
        self.output_role = output_role
        self.output_subject = output_subject
        self.address = address
        self.initial_version = initial_version
        self.final_version = final_version
        self.enrichment_chain_root = enrichment_chain_root
        self.occurrence_handle = occurrence_handle
        self.output_key = _compute_key(
            producer=producer,
            output_role=output_role,
            output_subject=output_subject,
            address=address,
            final_version=final_version,
        )
        _cross_check_key(
            output_key=self.output_key,
            producer=producer,
            output_role=output_role,
            output_subject=output_subject,
            address=address,
            final_version=final_version,
        )
        self.row_identity = _compute_identity(output_key=self.output_key)

    def detached(self) -> _TimelineProducedRowDraft:
        """Return an independently writable draft with the same row facts."""

        return _TimelineProducedRowDraft(
            producer=self.producer,
            output_role=self.output_role,
            output_subject=self.output_subject,
            address=self.address,
            initial_version=self.initial_version,
            final_version=self.final_version,
            occurrence_handle=self.occurrence_handle,
            enrichment_chain_root=self.enrichment_chain_root,
        )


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
    produced_pairs = tuple(
        sorted(
            (
                *zip(
                    last.produced_row_identities,
                    last.produced_row_roots,
                    strict=True,
                ),
                (row_identity, row_root),
            ),
            key=lambda pair: pair[0],
        )
    )
    produced_identities = tuple(identity for identity, _root in produced_pairs)
    produced_roots = tuple(root for _identity, root in produced_pairs)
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
    produced_pairs[produced_pairs.index(old_pair)] = (
        new_row_identity,
        new_row_root,
    )
    produced_pairs.sort(key=lambda pair: pair[0])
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
    enrichment_roots = tuple(
        sorted((*last.enrichment_join_roots, enrichment_join_root))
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
        ],
        str,
    ] = _production_join_input_root_from_producer,
    _terminal_root: Callable[
        [
            BaseVersionProducer
            | OperationVersionProducer
            | TemporalEventVersionProducer
        ],
        str,
    ] = _production_join_terminal_root_from_producer,
    _row_root: Callable[..., str] = _compute_row_root,
    _same_output_key: Callable[
        [OutputKey, OutputKey], bool
    ] = _same_output_key_identity,
) -> None:
    """Require exact final accounting for every declared writable producer."""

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
    if dict(draft_by_output_key_root) != expected_draft_index:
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
    for draft in row_drafts:
        producer_root = draft.producer.producer_root
        if (
            producer_root not in declared_by_root
            or declared_by_root[producer_root] != draft.producer
        ):
            raise ValueError(
                "workspace row producer is outside the declared population"
            )

    enrichment_roots = tuple(
        enrichment.enrichment_join_root for enrichment in enrichment_joins
    )
    if len(enrichment_roots) != len(set(enrichment_roots)):
        raise ValueError("workspace enrichment joins must be unique")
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
        producer_drafts = tuple(
            draft
            for draft in row_drafts
            if draft.producer.producer_root == producer_root
        )
        produced_pairs = tuple(
            sorted(
                (
                    (
                        draft.row_identity,
                        _row_root(
                            row_identity=draft.row_identity,
                            output_key=draft.output_key,
                            producer=draft.producer,
                            output_role=draft.output_role,
                            output_subject=draft.output_subject,
                            address=draft.address,
                            initial_version=draft.initial_version,
                            final_version=draft.final_version,
                            enrichment_chain_root=draft.enrichment_chain_root,
                        ),
                    )
                    for draft in producer_drafts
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
            sorted(
                enrichment.enrichment_join_root
                for enrichment in enrichment_joins
                if enrichment.temporal_event_producer_root == producer_root
            )
        )
        if (
            join.enrichment_join_roots != producer_enrichment_roots
            or join.enrichment_count != len(producer_enrichment_roots)
        ):
            raise ValueError(
                "production join enrichment account does not match workspace "
                "enrichments"
            )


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
        "production_joins",
        "enrichment_joins",
        "draft_by_output_key_root",
        "next_handle",
        "handle_by_version_id",
        "declared_producers",
        "standalone_event_input_binding",
        "join_index_by_producer_root",
        "standalone_event_applications",
        "transformation_receipts",
    )

    def __init__(
        self,
        *,
        owner: _TimelineMapWorkspaceOwnership,
        timelines: dict[LegalAddress, ProvisionTimeline],
        slots: dict[LegalAddress, list[_MapVersionSlot]],
        row_drafts: list[_TimelineProducedRowDraft],
        production_joins: list[TimelineVersionProductionJoin],
        enrichment_joins: list[TimelineVersionEnrichmentJoin],
        draft_by_output_key_root: dict[str, _TimelineProducedRowDraft],
        next_handle: int,
        handle_by_version_id: dict[int, tuple[int, ...]],
        declared_producers: TimelineDeclaredProducerPopulation | None,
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
        self.production_joins = production_joins
        self.enrichment_joins = enrichment_joins
        self.draft_by_output_key_root = draft_by_output_key_root
        self.next_handle = next_handle
        self.handle_by_version_id = handle_by_version_id
        self.declared_producers = declared_producers
        self.standalone_event_input_binding = standalone_event_input_binding
        self.join_index_by_producer_root = join_index_by_producer_root
        self.standalone_event_applications = standalone_event_applications
        self.transformation_receipts = transformation_receipts

    def detached(self) -> _TimelineMapWorkspaceState:
        """Return a collection-detached candidate owned by the same workspace."""

        return _TimelineMapWorkspaceState(
            owner=self.owner,
            timelines=dict(self.timelines),
            slots={
                address: list(address_slots)
                for address, address_slots in self.slots.items()
            },
            row_drafts=list(self.row_drafts),
            production_joins=list(self.production_joins),
            enrichment_joins=list(self.enrichment_joins),
            draft_by_output_key_root=dict(self.draft_by_output_key_root),
            next_handle=self.next_handle,
            handle_by_version_id=dict(self.handle_by_version_id),
            declared_producers=self.declared_producers,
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
        detached_drafts = [draft.detached() for draft in self.row_drafts]
        draft_pairs = tuple(
            zip(self.row_drafts, detached_drafts, strict=True)
        )
        detached_draft_index: dict[str, _TimelineProducedRowDraft] = {}
        for key_root, indexed_draft in self.draft_by_output_key_root.items():
            matches = tuple(
                detached_draft
                for active_draft, detached_draft in draft_pairs
                if active_draft is indexed_draft
            )
            if len(matches) != 1:
                raise ValueError(
                    "finish detachment requires each indexed draft to identify "
                    "exactly one workspace row"
                )
            for detached_draft in matches:
                detached_draft_index[key_root] = detached_draft
        candidate.row_drafts = detached_drafts
        candidate.draft_by_output_key_root = detached_draft_index
        return candidate


@final
class TimelineMapWorkspace:
    """Private one-shot map workspace; freezes once via :meth:`finish`."""

    __slots__ = (
        "_owner",
        "_state",
        "_base_statute_id",
        "_legacy_input_account_root",
        "_finished",
    )

    __reduce__: None = None
    __reduce_ex__: None = None

    def __init_subclass__(cls, **kwargs: Never) -> None:
        del cls, kwargs
        raise TypeError("TimelineMapWorkspace is runtime-sealed")

    def __init__(
        self,
        *,
        base_statute_id: str = "",
        legacy_input_account_root: str = "",
    ) -> None:
        if type(base_statute_id) is not str:
            raise TypeError("base_statute_id must be an exact str")
        if type(legacy_input_account_root) is not str:
            raise TypeError("legacy_input_account_root must be an exact str")
        self._owner = _TimelineMapWorkspaceOwnership()
        self._state = _TimelineMapWorkspaceState(
            owner=self._owner,
            timelines={},
            slots={},
            row_drafts=[],
            production_joins=[],
            enrichment_joins=[],
            draft_by_output_key_root={},
            next_handle=0,
            handle_by_version_id={},
            declared_producers=None,
            standalone_event_input_binding=None,
            join_index_by_producer_root={},
            standalone_event_applications=[],
            transformation_receipts=[],
        )
        self._base_statute_id = base_statute_id
        self._legacy_input_account_root = legacy_input_account_root
        self._finished = False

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
            ],
            str,
        ] = _production_join_input_root_from_producer,
        _terminal_root: Callable[
            [
                BaseVersionProducer
                | OperationVersionProducer
                | TemporalEventVersionProducer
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

    def bind_standalone_event_input_population(
        self,
        population: StandaloneEventPlanningInputPopulation,
        *,
        planner: StandaloneEventPlanner,
    ) -> None:
        """Bind exact compile inputs and their definition-time planner once."""

        state = self._writable_state()
        if type(population) is not StandaloneEventPlanningInputPopulation:
            raise TypeError(
                "population must be an exact StandaloneEventPlanningInputPopulation"
            )
        if state.standalone_event_input_binding is not None:
            raise ValueError("standalone-event input population is already bound")
        if type(planner) is not FunctionType:
            raise TypeError("planner must be an exact Python function")
        if not self._base_statute_id:
            raise ValueError(
                "standalone-event input population requires a workspace base statute"
            )
        if population.base_statute_id != self._base_statute_id:
            raise ValueError(
                "standalone-event input population does not match the workspace "
                "base statute"
            )
        population_input_root = (
            population.temporal_event_population.input_account_root
        )
        if not self._legacy_input_account_root:
            raise ValueError(
                "standalone-event input population requires the workspace's "
                "exact input account"
            )
        if population_input_root != self._legacy_input_account_root:
            raise ValueError(
                "standalone-event input population does not match the workspace "
                "input account"
            )
        candidate = state.detached()
        candidate.standalone_event_input_binding = (population, planner)
        self._publish_candidate(expected_state=state, candidate=candidate)

    def _declared_join_index_for_producer(
        self,
        producer: BaseVersionProducer
        | OperationVersionProducer
        | TemporalEventVersionProducer,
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
        return MappingProxyType(dict(self._state.timelines))

    def contains_address(self, address: LegalAddress) -> bool:
        return address in self._state.timelines

    def get_timeline(self, address: LegalAddress) -> ProvisionTimeline | None:
        return self._state.timelines.get(address)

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

    def apply_legacy_temporal_event_without_produced_rows(
        self,
        event: TemporalEvent,
    ) -> StandaloneEventOccurrenceUnavailable:
        """Refuse the predecessor route that lacks an exact event occurrence."""

        from lawvm.core.timeline_results import TimelineIssue

        if type(event) is not TemporalEvent:
            raise TypeError("event must be an exact TemporalEvent")
        return StandaloneEventOccurrenceUnavailable(
            event=event,
            diagnostics=(
                TimelineIssue(
                    kind="temporal_event_not_matched",
                    message=(
                        "compile_timelines: standalone TemporalEvent lacks its "
                        "exact input occurrence; reduced-provenance timeline "
                        f"mutation was refused (event_id={event.event_id!r})"
                    ),
                    source_statute=(
                        event.source.statute_id if event.source is not None else ""
                    ),
                    witness_event_ids=(event.event_id,),
                ),
            ),
        )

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

        staged_slots = {
            address: list(slots) for address, slots in state.slots.items()
        }
        staged_timelines = dict(state.timelines)
        staged_row_drafts = list(state.row_drafts)
        staged_production_joins = list(state.production_joins)
        staged_enrichment_joins = list(state.enrichment_joins)
        staged_drafts_by_key = dict(state.draft_by_output_key_root)
        staged_next_handle = state.next_handle
        staged_handle_by_version_id = dict(state.handle_by_version_id)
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
                    occurrence_handle=staged_next_handle,
                )
                if draft.output_key.key_root in staged_drafts_by_key:
                    raise TimelineOutputKeyCollisionError(
                        output_key_root=draft.output_key.key_root
                    )
                row_root = _row_root(
                    row_identity=draft.row_identity,
                    output_key=draft.output_key,
                    producer=draft.producer,
                    output_role=draft.output_role,
                    output_subject=draft.output_subject,
                    address=draft.address,
                    initial_version=draft.initial_version,
                    final_version=draft.final_version,
                    enrichment_chain_root=None,
                )
                if write.address in staged_slots:
                    prior_slots = tuple(staged_slots[write.address])
                else:
                    prior_slots = ()
                prepared = _prepare_landing(
                    address=write.address,
                    version=write.successor_version,
                    output_key=draft.output_key,
                    handle=staged_next_handle,
                    prior_slots=prior_slots,
                    replace_prior_slots=False,
                )
                staged_production_joins[join_index] = (
                    _add_output_row(
                        staged_production_joins[join_index],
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
                staged_slots[write.address] = list(prepared.slots)
                staged_timelines[write.address] = prepared.timeline
                staged_drafts_by_key[draft.output_key.key_root] = draft
                staged_row_drafts.append(draft)
                successor_version_id = id(write.successor_version)
                successor_handles = (
                    staged_handle_by_version_id[successor_version_id]
                    if successor_version_id in staged_handle_by_version_id
                    else ()
                )
                if draft.occurrence_handle in successor_handles:
                    raise ValueError(
                        "standalone-event append reused an occurrence handle"
                    )
                staged_handle_by_version_id[successor_version_id] = tuple(
                    sorted((*successor_handles, draft.occurrence_handle))
                )
                staged_next_handle += 1
                continue

            if type(write) is not StandaloneEventReplaceVersion:
                raise TypeError("preflight admitted an unsupported write variant")

            slots = staged_slots[write.address]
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
            predecessor_draft = staged_drafts_by_key[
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
            )
            existing_collision = staged_drafts_by_key.get(
                updated_draft.output_key.key_root
            )
            if (
                existing_collision is not None
                and existing_collision is not predecessor_draft
            ):
                raise TimelineOutputKeyCollisionError(
                    output_key_root=updated_draft.output_key.key_root
                )
            old_row_root = _row_root(
                row_identity=predecessor_draft.row_identity,
                output_key=predecessor_draft.output_key,
                producer=predecessor_draft.producer,
                output_role=predecessor_draft.output_role,
                output_subject=predecessor_draft.output_subject,
                address=predecessor_draft.address,
                initial_version=predecessor_draft.initial_version,
                final_version=predecessor_draft.final_version,
                enrichment_chain_root=predecessor_draft.enrichment_chain_root,
            )
            new_row_root = _row_root(
                row_identity=updated_draft.row_identity,
                output_key=updated_draft.output_key,
                producer=updated_draft.producer,
                output_role=updated_draft.output_role,
                output_subject=updated_draft.output_subject,
                address=updated_draft.address,
                initial_version=updated_draft.initial_version,
                final_version=updated_draft.final_version,
                enrichment_chain_root=updated_draft.enrichment_chain_root,
            )
            creator_join_index = state.join_index_by_producer_root[
                predecessor_draft.producer.producer_root
            ]
            updated_creator_join = _replace_output_row(
                staged_production_joins[creator_join_index],
                old_row_identity=predecessor_draft.row_identity,
                old_row_root=old_row_root,
                new_row_identity=updated_draft.row_identity,
                new_row_root=new_row_root,
            )
            temporal_join = (
                updated_creator_join
                if creator_join_index == join_index
                else staged_production_joins[join_index]
            )
            updated_temporal_join = _add_enrichment(
                temporal_join,
                enrichment_join_root=enrichment.enrichment_join_root,
            )
            staged_production_joins[creator_join_index] = updated_creator_join
            staged_production_joins[join_index] = updated_temporal_join
            draft_index = staged_row_drafts.index(predecessor_draft)
            staged_row_drafts[draft_index] = updated_draft
            del staged_drafts_by_key[predecessor_draft.output_key.key_root]
            staged_drafts_by_key[updated_draft.output_key.key_root] = updated_draft
            predecessor_version_id = id(predecessor_slot.version)
            predecessor_handles = (
                staged_handle_by_version_id[predecessor_version_id]
                if predecessor_version_id in staged_handle_by_version_id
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
                staged_handle_by_version_id[predecessor_version_id] = (
                    remaining_predecessor_handles
                )
            else:
                del staged_handle_by_version_id[predecessor_version_id]
            successor_handles = (
                staged_handle_by_version_id[successor_version_id]
                if successor_version_id in staged_handle_by_version_id
                else ()
            )
            if predecessor_slot.handle in successor_handles:
                raise ValueError(
                    "standalone-event replacement reused an occurrence handle"
                )
            staged_handle_by_version_id[successor_version_id] = tuple(
                sorted((*successor_handles, predecessor_slot.handle))
            )
            slots[coordinate] = _MapVersionSlot(
                handle=predecessor_slot.handle,
                output_key=updated_draft.output_key,
                version=write.successor_version,
            )
            staged_timelines[write.address] = ProvisionTimeline(
                address=write.address,
                versions=tuple(slot.version for slot in slots),
            )
            staged_enrichment_joins.append(enrichment)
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
        candidate = _TimelineMapWorkspaceState(
            owner=state.owner,
            timelines=staged_timelines,
            slots=staged_slots,
            row_drafts=staged_row_drafts,
            production_joins=staged_production_joins,
            enrichment_joins=staged_enrichment_joins,
            draft_by_output_key_root=staged_drafts_by_key,
            next_handle=staged_next_handle,
            handle_by_version_id=staged_handle_by_version_id,
            declared_producers=state.declared_producers,
            standalone_event_input_binding=(
                state.standalone_event_input_binding
            ),
            join_index_by_producer_root=dict(
                state.join_index_by_producer_root
            ),
            standalone_event_applications=list(
                state.standalone_event_applications
            ),
            transformation_receipts=list(state.transformation_receipts),
        )
        self._publish_standalone_event_workspace(
            expected_state=state,
            candidate=candidate,
            application=applied,
            transformation_receipts=tuple(staged_receipts),
        )
        return applied

    def _creator_for_handle(
        self,
        handle: int,
    ) -> BaseVersionProducer | OperationVersionProducer | TemporalEventVersionProducer:
        for draft in self._state.row_drafts:
            if draft.occurrence_handle == handle:
                return draft.producer
        raise ValueError("temporal enrichment could not locate creator producer")

    def _sync_timeline_from_slots(self, address: LegalAddress) -> None:
        self._writable_state()
        del address
        raise RuntimeError(
            "direct slot-to-timeline synchronization is unavailable; publish a "
            "detached workspace transaction"
        )

    def _sync_all_timelines_from_slots(self) -> None:
        self._writable_state()
        raise RuntimeError(
            "direct slot-to-timeline synchronization is unavailable; publish a "
            "detached workspace transaction"
        )

    def _replace_slot_version(
        self,
        address: LegalAddress,
        *,
        handle: int,
        version: ProvisionVersion,
        output_key: OutputKey,
        _same_address: Callable[[LegalAddress, LegalAddress], bool] = (
            _same_identity_address
        ),
    ) -> None:
        self._writable_state()
        del address, handle, version, output_key, _same_address
        raise RuntimeError(
            "direct slot replacement is unavailable; publish a detached "
            "workspace transaction"
        )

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
        _validate_version(version)
        handle = state.next_handle
        if type(handle) is not int or handle < 0:
            raise ValueError("timeline landing requires a non-negative next handle")
        if any(
            slot.handle == handle
            for address_slots in state.slots.values()
            for slot in address_slots
        ) or any(draft.occurrence_handle == handle for draft in state.row_drafts):
            raise ValueError("timeline landing next handle is stale")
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
        )
        output_key_root = draft.output_key.key_root
        if output_key_root in state.draft_by_output_key_root:
            raise TimelineOutputKeyCollisionError(
                output_key_root=output_key_root
            )
        row_root = _row_root(
            row_identity=draft.row_identity,
            output_key=draft.output_key,
            producer=producer,
            output_role=draft.output_role,
            output_subject=subject,
            address=address,
            initial_version=draft.initial_version,
            final_version=version,
            enrichment_chain_root=None,
        )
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
        candidate.row_drafts.append(draft)
        candidate.production_joins[join_index] = updated_join
        self._publish_candidate(expected_state=state, candidate=candidate)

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
                input_account_root=self._legacy_input_account_root,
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
        )
        output_key_root = draft.output_key.key_root
        if output_key_root in state.draft_by_output_key_root:
            raise TimelineOutputKeyCollisionError(
                output_key_root=output_key_root
            )
        row_root = _row_root(
            row_identity=draft.row_identity,
            output_key=draft.output_key,
            producer=producer,
            output_role=draft.output_role,
            output_subject=subject,
            address=address,
            initial_version=draft.initial_version,
            final_version=version,
            enrichment_chain_root=None,
        )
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
        candidate.row_drafts.append(draft)
        candidate.production_joins[join_index] = updated_join
        self._publish_candidate(expected_state=state, candidate=candidate)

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
        )
        output_key_root = draft.output_key.key_root
        if output_key_root in state.draft_by_output_key_root:
            raise TimelineOutputKeyCollisionError(
                output_key_root=output_key_root
            )
        row_root = _row_root(
            row_identity=draft.row_identity,
            output_key=draft.output_key,
            producer=producer,
            output_role=draft.output_role,
            output_subject=subject,
            address=address,
            initial_version=draft.initial_version,
            final_version=version,
            enrichment_chain_root=None,
        )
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
        candidate.row_drafts.append(draft)
        candidate.production_joins[join_index] = updated_join
        self._publish_candidate(expected_state=state, candidate=candidate)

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
        )
        updated_key_root = updated.output_key.key_root
        if updated_key_root in state.draft_by_output_key_root:
            existing = state.draft_by_output_key_root[updated_key_root]
            if existing is not draft:
                raise TimelineOutputKeyCollisionError(
                    output_key_root=updated_key_root
                )
        old_row_root = _row_root(
            row_identity=draft.row_identity,
            output_key=draft.output_key,
            producer=draft.producer,
            output_role=draft.output_role,
            output_subject=draft.output_subject,
            address=draft.address,
            initial_version=draft.initial_version,
            final_version=draft.final_version,
            enrichment_chain_root=draft.enrichment_chain_root,
        )
        new_row_root = _row_root(
            row_identity=updated.row_identity,
            output_key=updated.output_key,
            producer=updated.producer,
            output_role=updated.output_role,
            output_subject=updated.output_subject,
            address=updated.address,
            initial_version=updated.initial_version,
            final_version=updated.final_version,
            enrichment_chain_root=updated.enrichment_chain_root,
        )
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
        draft_index = state.row_drafts.index(draft)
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
        candidate.row_drafts[draft_index] = updated
        candidate.production_joins[creator_join_index] = updated_creator_join
        candidate.production_joins[join_index] = updated_temporal_join
        candidate.transformation_receipts.append(transformation_receipt)
        self._publish_candidate(expected_state=state, candidate=candidate)

    def sync_slots_after_external_timeline_mutation(
        self,
        before_timelines: Mapping[LegalAddress, ProvisionTimeline],
    ) -> None:
        """Refuse the predecessor route that synchronized an external mutation."""

        self._writable_state()
        del before_timelines
        raise RuntimeError(
            "external timeline mutation synchronization is unavailable; all map "
            "writes must publish through the workspace"
        )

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
            raise ValueError(
                "chronological resealing requires a declared producer population"
            )
        from lawvm.core.ir import reseal_provision_timeline_chronological_order

        slots = self._aligned_prior_slots(state, address)
        resealed = reseal_provision_timeline_chronological_order(timeline)
        slots_by_version_id: dict[int, list[_MapVersionSlot]] = {}
        for slot in slots:
            version_id = id(slot.version)
            if version_id not in slots_by_version_id:
                slots_by_version_id[version_id] = []
            slots_by_version_id[version_id].append(slot)
        consumed_by_version_id: dict[int, int] = {}
        reordered: list[_MapVersionSlot] = []
        for version in resealed.versions:
            version_id = id(version)
            if version_id not in slots_by_version_id:
                raise ValueError(
                    "chronological reorder lost a private map occurrence handle"
                )
            coordinate = (
                consumed_by_version_id[version_id]
                if version_id in consumed_by_version_id
                else 0
            )
            version_slots = slots_by_version_id[version_id]
            if coordinate >= len(version_slots):
                raise ValueError(
                    "chronological reorder duplicated a private map occurrence"
                )
            reordered.append(version_slots[coordinate])
            consumed_by_version_id[version_id] = coordinate + 1
        if len(reordered) != len(slots) or any(
            version_id not in consumed_by_version_id
            or consumed_by_version_id[version_id] != len(version_slots)
            for version_id, version_slots in slots_by_version_id.items()
        ):
            raise ValueError(
                "chronological reorder does not biject to map occurrence handles"
            )
        before_output_ids = tuple(slot.output_key.key_root for slot in slots)
        after_output_ids = tuple(slot.output_key.key_root for slot in reordered)
        if before_output_ids == after_output_ids:
            return None
        before_commitments = tuple(version_root(slot.version) for slot in slots)
        after_commitments = tuple(
            version_root(slot.version) for slot in reordered
        )
        before_coordinate_by_output = {
            slot.output_key.key_root: coordinate
            for coordinate, slot in enumerate(slots)
        }
        transformation = TimelineChronologicalResealingTransformation(
            writer_subject=TimelineChronologicalResealWriterSubject(
                declared_producer_population_root=(
                    state.declared_producers.population_root
                )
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
                    before_coordinate=before_coordinate_by_output[
                        slot.output_key.key_root
                    ],
                    after_coordinate=coordinate,
                )
                for coordinate, slot in enumerate(reordered)
            ),
        )
        return _PreparedChronologicalReseal(
            address=address,
            slots=tuple(reordered),
            timeline=resealed,
            receipt=receipt,
        )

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

    def finish(
        self,
        _validate_timeline_map: Callable[
            [Mapping[LegalAddress, ProvisionTimeline]], None
        ] = _require_timeline_map_key_address_join,
        _row_root: Callable[..., str] = _compute_row_root,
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
            _row_root=_row_root,
        )
        canonical_drafts = tuple(
            sorted(
                candidate.row_drafts,
                key=lambda draft: _row_root(
                    row_identity=draft.row_identity,
                    output_key=draft.output_key,
                    producer=draft.producer,
                    output_role=draft.output_role,
                    output_subject=draft.output_subject,
                    address=draft.address,
                    initial_version=draft.initial_version,
                    final_version=draft.final_version,
                    enrichment_chain_root=draft.enrichment_chain_root,
                ),
            )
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
                row_root=_row_root(
                    row_identity=draft.row_identity,
                    output_key=draft.output_key,
                    producer=draft.producer,
                    output_role=draft.output_role,
                    output_subject=draft.output_subject,
                    address=draft.address,
                    initial_version=draft.initial_version,
                    final_version=draft.final_version,
                    enrichment_chain_root=draft.enrichment_chain_root,
                ),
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
        reconciliation_state = candidate.detached()
        reconciliation = _reconcile(reconciliation_state.slots, population)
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
        input_account_root=execution_account.input_account_root,
        operation_items=tuple(
            _index_item(execution)
            for execution in execution_account.operation_executions
        ),
        event_items=tuple(
            _index_item(execution)
            for execution in execution_account.event_executions
        ),
    )


def _validate_reconciliation_receipts_against_timelines(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    population: TimelineProducedVersionPopulation,
    reconciliation_receipts: Sequence[TimelineVersionReconciliationReceipt],
    _same_output_key: Callable[[OutputKey, OutputKey], bool] = (
        _same_output_key_identity
    ),
    _same_address: Callable[[LegalAddress, LegalAddress], bool] = (
        _same_identity_address
    ),
    _address_key: Callable[[LegalAddress], bytes] = (
        _canonical_address_projection_key
    ),
    _version_key: Callable[[ProvisionVersion], bytes] = (
        _canonical_enrichment_version_projection_key
    ),
    _version_root: Callable[[ProvisionVersion], str] = (
        _provision_version_root
    ),
    _validate_timeline_map: Callable[
        [Mapping[LegalAddress, ProvisionTimeline]], None
    ] = _require_timeline_map_key_address_join,
) -> None:
    _validate_timeline_map(timelines)
    row_by_identity = {row.row_identity: row for row in population.rows}
    if len(row_by_identity) != len(population.rows):
        raise ValueError("duplicate produced-version row identities in population")
    total_map_versions = sum(len(timeline.versions) for timeline in timelines.values())
    if total_map_versions != len(reconciliation_receipts):
        raise ValueError("produced rows and map occurrences are not bijective")
    actual_value_multiplicity = Counter(
        (_address_key(address), _version_key(version))
        for address, timeline in timelines.items()
        for version in timeline.versions
    )
    receipt_value_multiplicity: Counter[tuple[bytes, bytes]] = Counter()
    seen_output_keys: set[str] = set()
    for receipt in reconciliation_receipts:
        if type(receipt) is not TimelineVersionReconciliationReceipt:
            raise TypeError("reconciliation receipts must have exact carrier type")
        occurrence = receipt.map_occurrence
        output_key_root = occurrence.output_key.key_root
        if output_key_root in seen_output_keys:
            raise TimelineOutputKeyCollisionError(output_key_root=output_key_root)
        seen_output_keys.add(output_key_root)
        row = row_by_identity.get(receipt.produced_row_identity)
        if row is None:
            raise ValueError(
                "reconciliation receipts do not biject to produced-version rows"
            )
        if row.row_root != receipt.produced_row_root:
            raise ValueError(
                "reconciliation receipts do not biject to produced-version rows"
            )
        if not _same_output_key(row.output_key, occurrence.output_key):
            raise ValueError(
                "final-map occurrence does not biject to exactly one produced row"
            )
        if not _same_address(row.address, occurrence.address):
            raise ValueError(
                "final-map occurrence does not biject to exactly one produced row"
            )
        final_root = _version_root(row.final_version)
        if final_root != occurrence.final_version_root:
            raise ValueError(
                "final-map occurrence does not biject to exactly one produced row"
            )
        value_key = (_address_key(occurrence.address), _version_key(row.final_version))
        receipt_value_multiplicity[value_key] += 1
    if receipt_value_multiplicity != actual_value_multiplicity:
        raise ValueError(
            "final-map occurrence does not biject: exact canonical address/version "
            "multiplicity differs"
        )
    if len(reconciliation_receipts) != len(population.rows):
        raise ValueError("produced rows and map occurrences are not bijective")


def _require_finalized_map_produced_row_coverage(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    produced_population: TimelineProducedVersionPopulation | TimelineProducedVersionLedger,
    reconciliation_receipts: Sequence[TimelineVersionReconciliationReceipt],
    _validate_receipts: Callable[..., None] = (
        _validate_reconciliation_receipts_against_timelines
    ),
) -> None:
    _validate_receipts(
        timelines,
        produced_population,
        reconciliation_receipts,
    )


def _finalized_map_root(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    _validate_timeline_map: Callable[
        [Mapping[LegalAddress, ProvisionTimeline]], None
    ] = _require_timeline_map_key_address_join,
    _project_address: Callable[[LegalAddress], JsonValue] = (
        _closed_address_projection_value
    ),
    _project_version: Callable[[ProvisionVersion], JsonValue] = (
        _intrinsic_final_version_projection
    ),
    _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
    _schema: str = _FINALIZED_MAP_ROOT_SCHEMA,
) -> str:
    _validate_timeline_map(timelines)
    rows: list[JsonValue] = []
    for address, timeline in timelines.items():
        for version in timeline.versions:
            rows.append(
                {
                    "address": _project_address(address),
                    "final_version": _project_version(version),
                }
            )
    return _identity_hash(
        {
            "schema": _schema,
            "rows": sorted(rows, key=_identity_hash),
        }
    )


def _validate_retained_enrichment_transition_claims(
    *,
    produced_version_ledger: TimelineProducedVersionLedger,
    join_populations: TimelineProducedVersionJoinPopulations,
    production_joins_by_producer_root: Mapping[
        str, TimelineVersionProductionJoin
    ],
    _address_key: Callable[[LegalAddress], bytes] = (
        _canonical_address_projection_key
    ),
    _version_root: Callable[[ProvisionVersion], str] = _provision_version_root,
    _same_version: Callable[[ProvisionVersion, ProvisionVersion], bool] = (
        _same_enrichment_version_projection
    ),
    _changed_fields: Callable[
        [ProvisionVersion, ProvisionVersion], tuple[str, ...]
    ] = _enrichment_changed_fields,
    _event_producer_type: type[TemporalEventVersionProducer] = (
        TemporalEventVersionProducer
    ),
) -> None:
    """Rejoin every retained enrichment edge to rows and event charges.

    A produced row retains its exact initial version and the terminal
    enrichment-join root. Joins must form one unambiguous before/after chain
    from that initial version to the row's exact final version. Every chain is
    owned by the row's exact creator, and every edge is charged exactly once
    to its retained temporal-event production join.
    """

    rows_by_creator: dict[
        str, dict[bytes, list[TimelineProducedVersionRow]]
    ] = {}
    terminal_enrichment_roots: set[str] = set()
    for row in produced_version_ledger.rows:
        creator_root = row.producer.producer_root
        address_key = _address_key(row.address)
        if creator_root not in rows_by_creator:
            rows_by_creator[creator_root] = {}
        rows_by_address = rows_by_creator[creator_root]
        if address_key not in rows_by_address:
            rows_by_address[address_key] = []
        rows_by_address[address_key].append(row)
        terminal_root = row.enrichment_chain_root
        if terminal_root is None:
            continue
        if terminal_root in terminal_enrichment_roots:
            raise ValueError(
                "produced rows must not share a terminal enrichment claim"
            )
        terminal_enrichment_roots.add(terminal_root)

    enrichments_by_root: dict[str, TimelineVersionEnrichmentJoin] = {}
    enrichments_by_creator: dict[
        str, dict[bytes, list[TimelineVersionEnrichmentJoin]]
    ] = {}
    charged_roots_by_event_producer: dict[str, list[str]] = {}
    for enrichment in join_populations.enrichment_joins:
        enrichment_root = enrichment.enrichment_join_root
        if enrichment_root in enrichments_by_root:
            raise ValueError(
                "enrichment joins must not repeat an enrichment_join_root"
            )
        enrichments_by_root[enrichment_root] = enrichment
        creator_root = enrichment.creator_producer_root
        if creator_root not in production_joins_by_producer_root:
            raise ValueError(
                "enrichment creator must belong to a retained production join"
            )
        event_root = enrichment.temporal_event_producer_root
        if event_root not in production_joins_by_producer_root:
            raise ValueError(
                "enrichment event must belong to a retained production join"
            )
        event_production_join = production_joins_by_producer_root[event_root]
        if type(event_production_join.producer) is not _event_producer_type:
            raise ValueError(
                "enrichment event root must identify a temporal-event producer"
            )
        if enrichment.before_version_root != _version_root(
            enrichment.before_version
        ):
            raise ValueError(
                "enrichment before root must rejoin its retained version"
            )
        if enrichment.after_version_root != _version_root(
            enrichment.after_version
        ):
            raise ValueError(
                "enrichment after root must rejoin its retained version"
            )
        if enrichment.changed_fields != _changed_fields(
            enrichment.before_version,
            enrichment.after_version,
        ):
            raise ValueError(
                "enrichment changed fields must rejoin its retained version "
                "transition"
            )
        address_key = _address_key(enrichment.address)
        if (
            creator_root not in rows_by_creator
            or address_key not in rows_by_creator[creator_root]
        ):
            raise ValueError(
                "enrichment transition must join a produced row owned by its "
                "creator at the claimed address"
            )
        if enrichment.before_version_root == enrichment.after_version_root:
            raise ValueError(
                "enrichment transition before and after roots must differ"
            )
        if creator_root not in enrichments_by_creator:
            enrichments_by_creator[creator_root] = {}
        creator_addresses = enrichments_by_creator[creator_root]
        if address_key not in creator_addresses:
            creator_addresses[address_key] = []
        creator_addresses[address_key].append(enrichment)
        if event_root not in charged_roots_by_event_producer:
            charged_roots_by_event_producer[event_root] = []
        charged_roots_by_event_producer[event_root].append(enrichment_root)

    for producer_root, production_join in (
        production_joins_by_producer_root.items()
    ):
        expected_charges = tuple(
            sorted(
                charged_roots_by_event_producer[producer_root]
                if producer_root in charged_roots_by_event_producer
                else ()
            )
        )
        if production_join.enrichment_join_roots != expected_charges:
            raise ValueError(
                "each enrichment claim must be charged to its exact "
                "temporal-event production join"
            )
        if production_join.enrichment_count != len(expected_charges):
            raise ValueError(
                "production join enrichment_count does not rejoin its exact "
                "temporal-event enrichment claims"
            )

    consumed_enrichment_roots: set[str] = set()
    for row in produced_version_ledger.rows:
        current_root = row.enrichment_chain_root
        if current_root is None:
            if not _same_version(row.initial_version, row.final_version):
                raise ValueError(
                    "an unenriched produced row must retain its exact initial "
                    "version"
                )
            continue
        expected_after_root = _version_root(row.final_version)
        expected_after_version = row.final_version
        creator_root = row.producer.producer_root
        address_key = _address_key(row.address)
        while True:
            if current_root in consumed_enrichment_roots:
                raise ValueError(
                    "enrichment transition chains must biject to produced rows"
                )
            if current_root not in enrichments_by_root:
                raise ValueError(
                    "produced row terminal enrichment root must join a "
                    "retained enrichment claim"
                )
            enrichment = enrichments_by_root[current_root]
            if (
                enrichment.creator_producer_root != creator_root
                or _address_key(enrichment.address) != address_key
            ):
                raise ValueError(
                    "enrichment transition chain must retain one creator and "
                    "address"
                )
            if enrichment.after_version_root != expected_after_root:
                raise ValueError(
                    "enrichment transition after root must join the next "
                    "transition or produced row"
                )
            if not _same_version(
                enrichment.after_version,
                expected_after_version,
            ):
                raise ValueError(
                    "enrichment transition after version must join the next "
                    "transition or produced row"
                )
            consumed_enrichment_roots.add(current_root)
            owner_enrichments = enrichments_by_creator[creator_root][
                address_key
            ]
            predecessors = tuple(
                candidate
                for candidate in owner_enrichments
                if (
                    candidate.enrichment_join_root
                    not in consumed_enrichment_roots
                    and candidate.enrichment_join_root
                    not in terminal_enrichment_roots
                    and candidate.after_version_root
                    == enrichment.before_version_root
                )
            )
            if any(
                not _same_version(
                    candidate.after_version,
                    enrichment.before_version,
                )
                for candidate in predecessors
            ):
                raise ValueError(
                    "enrichment predecessor root must rejoin the exact retained "
                    "before version"
                )
            if len(predecessors) > 1:
                raise ValueError(
                    "enrichment transition before root has ambiguous "
                    "predecessor claims"
                )
            if not predecessors:
                if (
                    enrichment.before_version_root
                    != _version_root(row.initial_version)
                    or not _same_version(
                        enrichment.before_version,
                        row.initial_version,
                    )
                ):
                    raise ValueError(
                        "the first enrichment before version must join the "
                        "produced row's retained initial version"
                    )
                break
            current_root = predecessors[0].enrichment_join_root
            expected_after_root = enrichment.before_version_root
            expected_after_version = enrichment.before_version

    if len(consumed_enrichment_roots) != len(enrichments_by_root):
        raise ValueError(
            "every retained enrichment claim must join exactly one produced "
            "row transition chain"
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineVersionIndexFinalization:
    """One finalization owner for the map, receipts, and both projections.

    A single owner receives the finalized timeline map, the exact typed
    complete-history-input account, typed base/operation/event populations,
    and explicit empty migration / contribution populations, then emits the
    map plus all receipts and both the legacy index projection and the
    canonical complete account. Map rows are bijectively reconciled against
    the compile-owned produced-version-row ledger.
    """

    timelines: Mapping[LegalAddress, ProvisionTimeline]
    legacy_index_account: TimelineVersionIndexAccount
    complete_index_account: TimelineCompleteVersionIndexAccount
    produced_version_ledger: TimelineProducedVersionLedger
    join_populations: TimelineProducedVersionJoinPopulations
    base_population: TimelineHistoryBaseOccurrencePopulation

    def __post_init__(
        self,
        _legacy_index_type: type[TimelineVersionIndexAccount] = (
            TimelineVersionIndexAccount
        ),
        _complete_index_type: type[TimelineCompleteVersionIndexAccount] = (
            TimelineCompleteVersionIndexAccount
        ),
        _production_input_root: Callable[
            [
                BaseVersionProducer
                | OperationVersionProducer
                | TemporalEventVersionProducer
            ],
            str,
        ] = _production_join_input_root_from_producer,
        _production_terminal_root: Callable[
            [
                BaseVersionProducer
                | OperationVersionProducer
                | TemporalEventVersionProducer
            ],
            str,
        ] = _production_join_terminal_root_from_producer,
        _validate_enrichment_claims: Callable[..., None] = (
            _validate_retained_enrichment_transition_claims
        ),
        _validate_timeline_map: Callable[
            [Mapping[LegalAddress, ProvisionTimeline]], None
        ] = _require_timeline_map_key_address_join,
        _joins_enrichment_chain: Callable[
            [
                ProvisionVersion,
                Sequence[ProvisionVersion],
                Sequence[TimelineVersionEnrichmentJoin],
            ],
            bool,
        ] = _indexed_version_joins_enrichment_chain,
        _finalized_root: Callable[
            [Mapping[LegalAddress, ProvisionTimeline]], str
        ] = _finalized_map_root,
        _validate_map_coverage: Callable[..., None] = (
            _require_finalized_map_produced_row_coverage
        ),
        _identity_hash: Callable[[JsonValue], str] = timeline_identity_hash,
        _production_schema: str = _PRODUCTION_JOIN_SCHEMA,
        _enrichment_schema: str = _ENRICHMENT_JOIN_SCHEMA,
        _reconciliation_schema: str = _RECONCILIATION_RECEIPT_SCHEMA,
        _complete_index_schema: str = TIMELINE_COMPLETE_VERSION_INDEX_SCHEMA_V2,
    ) -> None:
        if type(self.produced_version_ledger) is not TimelineProducedVersionLedger:
            raise TypeError(
                "TimelineVersionIndexFinalization.produced_version_ledger must "
                "be an exact TimelineProducedVersionPopulation"
            )
        if type(self.legacy_index_account) is not _legacy_index_type:
            raise TypeError(
                "TimelineVersionIndexFinalization.legacy_index_account must be "
                "an exact TimelineVersionIndexAccount"
            )
        if type(self.complete_index_account) is not _complete_index_type:
            raise TypeError(
                "TimelineVersionIndexFinalization.complete_index_account must "
                "be an exact TimelineCompleteVersionIndexAccount"
            )
        if (
            self.complete_index_account.legacy_index_account
            is not self.legacy_index_account
        ):
            raise ValueError(
                "TimelineVersionIndexFinalization must join the complete index "
                "to the exact legacy index account"
            )
        if type(self.base_population) is not TimelineHistoryBaseOccurrencePopulation:
            raise TypeError(
                "TimelineVersionIndexFinalization.base_population must be an "
                "exact TimelineHistoryBaseOccurrencePopulation"
            )
        if not isinstance(self.timelines, MappingProxyType):
            frozen = MappingProxyType(dict(self.timelines))
            object.__setattr__(self, "timelines", frozen)
        for address, timeline in self.timelines.items():
            if type(address) is not LegalAddress:
                raise TypeError(
                    "TimelineVersionIndexFinalization.timelines keys must be "
                    "LegalAddress"
                )
            if type(timeline) is not ProvisionTimeline:
                raise TypeError(
                    "TimelineVersionIndexFinalization.timelines values must be "
                    "ProvisionTimeline"
                )
        _validate_timeline_map(self.timelines)
        if (
            self.base_population.complete_history_input_root
            != self.complete_index_account.complete_history_input_root
            or self.base_population.input_account_root
            != self.legacy_index_account.input_account_root
        ):
            raise ValueError(
                "TimelineVersionIndexFinalization base population does not "
                "join its complete and legacy input accounts"
            )
        base_receipt_roots = tuple(
            receipt.occurrence_root
            for receipt in self.complete_index_account.base_receipts
        )
        if any(
            receipt.disposition is not TimelineVersionIndexDisposition.INDEXED
            for receipt in self.complete_index_account.base_receipts
        ):
            raise ValueError(
                "TimelineVersionIndexFinalization base receipts must all be indexed"
            )
        if base_receipt_roots != self.base_population.occurrence_roots:
            raise ValueError(
                "TimelineVersionIndexFinalization base receipt roots do not "
                "join the supplied base occurrence population"
            )
        if len(self.complete_index_account.operation_receipts) != len(
            self.legacy_index_account.operation_items
        ):
            raise ValueError(
                "TimelineVersionIndexFinalization operation receipts must join "
                "legacy operation_items 1:1"
            )
        if len(self.complete_index_account.event_receipts) != len(
            self.legacy_index_account.event_items
        ):
            raise ValueError(
                "TimelineVersionIndexFinalization event receipts must join "
                "legacy event_items 1:1"
            )
        if type(self.join_populations) is not TimelineProducedVersionJoinPopulations:
            raise TypeError(
                "TimelineVersionIndexFinalization.join_populations must be an exact "
                "TimelineProducedVersionJoinPopulations"
            )
        production_joins_by_producer_root: dict[
            str, TimelineVersionProductionJoin
        ] = {}
        for production_join in self.join_populations.production_joins:
            producer_root = production_join.producer.producer_root
            if producer_root in production_joins_by_producer_root:
                raise ValueError(
                    "production joins must contain at most one join per producer"
                )
            expected_input_root = _production_input_root(
                production_join.producer
            )
            expected_terminal_root = _production_terminal_root(
                production_join.producer
            )
            if production_join.input_occurrence_root != expected_input_root:
                raise ValueError(
                    "production join input_occurrence_root does not derive "
                    "from its retained producer"
                )
            if production_join.terminal_receipt_root != expected_terminal_root:
                raise ValueError(
                    "production join terminal_receipt_root does not derive "
                    "from its retained producer"
                )
            production_joins_by_producer_root[producer_root] = production_join
        produced_rows_by_producer_root: dict[
            str, list[tuple[str, str]]
        ] = {}
        for row in self.produced_version_ledger.rows:
            producer_root = row.producer.producer_root
            if producer_root in production_joins_by_producer_root:
                retained_producer = production_joins_by_producer_root[
                    producer_root
                ].producer
                if (
                    type(row.producer) is not type(retained_producer)
                    or row.producer != retained_producer
                ):
                    raise ValueError(
                        "produced-version row producer does not match its "
                        "retained production join producer"
                    )
            if producer_root not in produced_rows_by_producer_root:
                produced_rows_by_producer_root[producer_root] = []
            produced_rows_by_producer_root[producer_root].append(
                (row.row_identity, row.row_root)
            )
        missing_production_joins = (
            produced_rows_by_producer_root.keys()
            - production_joins_by_producer_root.keys()
        )
        if missing_production_joins:
            raise ValueError(
                "produced-version ledger rows must all join a production join"
            )
        for producer_root, production_join in (
            production_joins_by_producer_root.items()
        ):
            actual_rows = tuple(
                sorted(
                    (
                        produced_rows_by_producer_root[producer_root]
                        if producer_root in produced_rows_by_producer_root
                        else ()
                    ),
                    key=lambda row: row[0],
                )
            )
            claimed_rows = tuple(
                zip(
                    production_join.produced_row_identities,
                    production_join.produced_row_roots,
                    strict=True,
                )
            )
            if production_join.output_count != len(actual_rows):
                raise ValueError(
                    "production join output_count does not join its actual "
                    "produced-version ledger rows"
                )
            if claimed_rows != actual_rows:
                raise ValueError(
                    "production join row identities and roots do not join its "
                    "actual produced-version ledger rows"
                )
        expected_production_root = _identity_hash(
            {
                "schema": _production_schema + ".population",
                "join_roots": sorted(
                    join.join_root for join in self.join_populations.production_joins
                ),
            }
        )
        if (
            self.join_populations.production_join_population_root
            != expected_production_root
        ):
            raise ValueError(
                "production_join_population_root does not recompute from joins"
            )
        expected_enrichment_root = _identity_hash(
            {
                "schema": _enrichment_schema + ".population",
                "join_roots": sorted(
                    join.enrichment_join_root
                    for join in self.join_populations.enrichment_joins
                ),
            }
        )
        if (
            self.join_populations.enrichment_join_population_root
            != expected_enrichment_root
        ):
            raise ValueError(
                "enrichment_join_population_root does not recompute from joins"
            )
        expected_reconciliation_root = _identity_hash(
            {
                "schema": _reconciliation_schema + ".population",
                "receipt_roots": sorted(
                    receipt.receipt_root
                    for receipt in self.join_populations.reconciliation_receipts
                ),
            }
        )
        if (
            self.join_populations.reconciliation_receipt_population_root
            != expected_reconciliation_root
        ):
            raise ValueError(
                "reconciliation_receipt_population_root does not recompute from receipts"
            )
        if self.complete_index_account.schema == _complete_index_schema:
            if (
                self.complete_index_account.produced_version_population_root
                != self.produced_version_ledger.population_root
            ):
                raise ValueError(
                    "produced_version_population_root does not join the ledger"
                )
            if (
                self.complete_index_account.production_join_population_root
                != self.join_populations.production_join_population_root
            ):
                raise ValueError(
                    "complete index production_join_population_root mismatch"
                )
            if (
                self.complete_index_account.enrichment_join_population_root
                != self.join_populations.enrichment_join_population_root
            ):
                raise ValueError(
                    "complete index enrichment_join_population_root mismatch"
                )
            if (
                self.complete_index_account.reconciliation_receipt_population_root
                != self.join_populations.reconciliation_receipt_population_root
            ):
                raise ValueError(
                    "complete index reconciliation_receipt_population_root mismatch"
                )
        for population_name, items in (
            ("operation", self.legacy_index_account.operation_items),
            ("event", self.legacy_index_account.event_items),
        ):
            for item in items:
                if item.disposition is not TimelineVersionIndexDisposition.INDEXED:
                    continue
                if item.address is None or item.version is None:
                    raise ValueError(
                        f"indexed {population_name} items must name address "
                        "and version"
                    )
                timeline = self.timelines.get(item.address)
                if timeline is None:
                    raise ValueError(
                        "TimelineVersionIndexFinalization timelines map is "
                        f"missing an indexed {population_name} address"
                    )
                # Use the intrinsic final-version projection, not a four-field
                # subset: expiry, variant/status, applicability, closed source
                # occurrence/status facts, and semantic replay-origin facts
                # must move this join exactly like the finalized-map root they
                # share. Full source evidence and legacy op/sequence
                # enumeration are intentionally excluded.
                if not _joins_enrichment_chain(
                    item.version,
                    timeline.versions,
                    self.join_populations.enrichment_joins
                ):
                    raise ValueError(
                        "TimelineVersionIndexFinalization timelines map does "
                        f"not join an indexed {population_name} version"
                    )
        # The checks above are one-way (every indexed item names an
        # address/version present in the map). Close the reverse direction:
        # every address/version actually present in the map must be owned by
        # a receipt -- and join the canonical finalized-map root into the
        # complete account so a caller cannot retain a prior complete_index
        # root while substituting a map carrying an unreceipted extra entry.
        expected_finalized_map_root = _finalized_root(self.timelines)
        if self.complete_index_account.finalized_map_root != expected_finalized_map_root:
            raise ValueError(
                "TimelineVersionIndexFinalization complete_index_account."
                "finalized_map_root does not join the exact finalized "
                "timelines map"
            )
        _validate_map_coverage(
            self.timelines,
            self.produced_version_ledger,
            self.join_populations.reconciliation_receipts,
        )
        if len(self.join_populations.reconciliation_receipts) != len(
            self.produced_version_ledger.rows
        ):
            raise ValueError("produced rows and map occurrences are not bijective")
        receipt_identities = {
            receipt.produced_row_identity
            for receipt in self.join_populations.reconciliation_receipts
        }
        if receipt_identities != {
            row.row_identity for row in self.produced_version_ledger.rows
        }:
            raise ValueError(
                "reconciliation receipts do not biject to produced-version rows"
            )
        _validate_enrichment_claims(
            produced_version_ledger=self.produced_version_ledger,
            join_populations=self.join_populations,
            production_joins_by_producer_root=(
                production_joins_by_producer_root
            ),
        )


def _plan_event_by_coordinate(
    plan: TimelineCompilationPlan,
    *,
    occurrence_coordinate: int,
    event_population: TimelineHistoryEventOccurrencePopulation,
    work_item: TimelineBindingWorkItem,
) -> TimelinePlanEvent | None:
    """Join a plan event row to its exact canonical event coordinate.

    Selection is by ``occurrence_coordinate`` — the exact input-account
    coordinate shared by this row and ``event_population.events`` — and the
    row's full canonical projection is validated against
    ``event_population.events[occurrence_coordinate]`` before it may
    contribute to a receipt or root. An id-only lookup would allow the row's
    ``kind``, ``effective``, or ``source_statute`` to drift while retaining
    the same id.

    An observed plan must carry the requested coordinate; an omitted row is
    rejected rather than silently admitted. The binding work item retains the
    exact plan row joined at binding time, so finalization compares every
    plan-status field (including ``selected``, ``standalone``,
    ``excluded_authority_context``, and ``authority_context``) against that
    frozen witness. ``authority_context`` is also cross-checked against the
    canonical event's source.
    """

    if (
        occurrence_coordinate < 0
        or occurrence_coordinate >= event_population.row_count
    ):
        raise ValueError(
            "finalize_timeline_version_index event occurrence_coordinate is "
            "outside the typed event population"
        )
    if type(work_item) is not TimelineBindingWorkItem:
        raise TypeError(
            "finalize_timeline_version_index requires an exact "
            "TimelineBindingWorkItem for its plan-event join"
        )
    event = event_population.events[occurrence_coordinate]
    matches = tuple(
        plan_event
        for plan_event in plan.events
        if plan_event.occurrence_coordinate == occurrence_coordinate
    )
    if not matches:
        if plan.observation_status != "unavailable":
            raise ValueError(
                "finalize_timeline_version_index plan does not carry the "
                "requested event occurrence coordinate though its "
                "observation is available -- a complete/degraded plan may "
                "not silently omit a coordinate execution requires"
            )
        return None
    if len(matches) > 1:
        raise ValueError(
            "finalize_timeline_version_index plan carries duplicate event "
            "occurrence coordinates"
        )
    (plan_event,) = matches
    expected_source_statute = (
        event.source.statute_id if event.source is not None else ""
    )
    expected_binding_mode = (
        event.binding_mode.value if event.binding_mode is not None else ""
    )
    expected_authority_context = branch_context_from_source(event.source)
    if (
        plan_event.event_id != event.event_id
        or plan_event.kind != event.kind
        or plan_event.effective != event.effective
        or plan_event.expires != event.expires
        or plan_event.source_statute != expected_source_statute
        or plan_event.binding_mode != expected_binding_mode
        or plan_event.authority_context != expected_authority_context
    ):
        raise ValueError(
            "finalize_timeline_version_index plan event does not join the "
            "exact canonical event at its occurrence coordinate"
        )
    if work_item.matched_plan_event is None:
        raise ValueError(
            "finalize_timeline_version_index plan claims an event "
            "occurrence that carried no matched plan event at binding "
            "time"
        )
    if plan_event != work_item.matched_plan_event:
        raise ValueError(
            "finalize_timeline_version_index plan event does not join the "
            "exact plan-status facts (selected/standalone/"
            "excluded_authority_context/authority_context) committed at "
            "binding time"
        )
    return plan_event


def finalize_timeline_version_index(
    *,
    timelines: Mapping[LegalAddress, ProvisionTimeline],
    execution_account: TimelineVersionExecutionAccount,
    complete_history_input_account: TimelineCompleteHistoryInputAccount,
    base_population: TimelineHistoryBaseOccurrencePopulation,
    event_population: TimelineHistoryEventOccurrencePopulation,
    migration_population: TimelineHistoryEmptyDeclaredPopulation,
    contribution_population: TimelineHistoryEmptyDeclaredPopulation,
    produced_version_ledger: TimelineProducedVersionLedger,
    join_populations: TimelineProducedVersionJoinPopulations,
    base: IRStatute | None = None,
    label_norm: Callable[[str], str] | None = None,
    _complete_history_type: type[TimelineCompleteHistoryInputAccount] = (
        TimelineCompleteHistoryInputAccount
    ),
    _rebuild_complete_history: Callable[
        ..., TimelineCompleteHistoryInputAccount
    ] = _timeline_complete_history_input_account_from_legacy,
    _legacy_input_root: Callable[[TimelineCompilationInputAccount], str] = (
        TimelineCompilationInputAccount.account_root.fget
    ),
    _complete_history_input_root: Callable[
        [TimelineCompleteHistoryInputAccount], str
    ] = TimelineCompleteHistoryInputAccount.account_root.fget,
    _joined_base_roots: Callable[..., tuple[str, ...]] = (
        _joined_base_occurrence_roots_from_base_timelines
    ),
    _expected_base_roots: Callable[
        [Mapping[LegalAddress, ProvisionTimeline]], tuple[str, ...]
    ] = _expected_base_occurrence_roots_from_timelines,
    _ordered_event_root: Callable[[tuple[TemporalEvent, ...]], str] = (
        _ordered_temporal_event_root_from_tuple
    ),
    _legacy_event_root: Callable[[tuple[TemporalEvent, ...]], str] = (
        _temporal_event_root_from_ordered_events
    ),
    _assemble_index: Callable[..., TimelineVersionIndexAccount] = (
        assemble_timeline_version_index
    ),
    _project_candidate: Callable[..., TimelineHistoryCandidateOccurrence] = (
        project_timeline_history_candidate_occurrence
    ),
    _candidate_occurrence_root: Callable[
        [TimelineHistoryCandidateOccurrence], str
    ] = TimelineHistoryCandidateOccurrence.occurrence_root,
    _join_producer_identity: Callable[..., TimelinePlanOperationIdentity] = (
        join_timeline_history_producer_identity
    ),
    _event_by_coordinate: Callable[..., TimelinePlanEvent | None] = (
        _plan_event_by_coordinate
    ),
    _finalized_root: Callable[
        [Mapping[LegalAddress, ProvisionTimeline]], str
    ] = _finalized_map_root,
    _receipt_type: type[TimelineHistoryOccurrenceReceipt] = (
        TimelineHistoryOccurrenceReceipt
    ),
    _complete_index_type: type[TimelineCompleteVersionIndexAccount] = (
        TimelineCompleteVersionIndexAccount
    ),
    _receipt_population_root: Callable[..., str] = (
        _history_receipt_population_root
    ),
    _finalization_type: type[TimelineVersionIndexFinalization] = (
        TimelineVersionIndexFinalization
    ),
    _complete_index_schema: str = TIMELINE_COMPLETE_VERSION_INDEX_SCHEMA_V2,
) -> TimelineVersionIndexFinalization:
    """Finalize the timeline map with legacy and complete index owners.

    Consumes required typed populations and the exact typed
    complete-history-input account. Joins populations against the complete
    input and execution accounts and rejects mismatched maps, populations,
    and indexes. There is no ``occurrence_account_root`` fallback and no
    raw-root trust path.
    """

    if type(execution_account) is not TimelineVersionExecutionAccount:
        raise TypeError(
            "finalize_timeline_version_index requires an exact "
            "TimelineVersionExecutionAccount"
        )
    if type(timelines) is not dict and not isinstance(timelines, Mapping):
        raise TypeError(
            "finalize_timeline_version_index requires a timeline map"
        )
    if type(complete_history_input_account) is not _complete_history_type:
        raise TypeError(
            "finalize_timeline_version_index requires an exact "
            "TimelineCompleteHistoryInputAccount"
        )
    if type(base_population) is not TimelineHistoryBaseOccurrencePopulation:
        raise TypeError(
            "finalize_timeline_version_index requires an exact "
            "TimelineHistoryBaseOccurrencePopulation"
        )
    if type(event_population) is not TimelineHistoryEventOccurrencePopulation:
        raise TypeError(
            "finalize_timeline_version_index requires an exact "
            "TimelineHistoryEventOccurrencePopulation"
        )
    if type(migration_population) is not TimelineHistoryEmptyDeclaredPopulation:
        raise TypeError(
            "finalize_timeline_version_index requires an exact typed "
            "migration_population"
        )
    if type(contribution_population) is not TimelineHistoryEmptyDeclaredPopulation:
        raise TypeError(
            "finalize_timeline_version_index requires an exact typed "
            "contribution_population"
        )
    if migration_population.kind is not TimelineHistoryOriginKind.MIGRATION_PRODUCED:
        raise ValueError(
            "finalize_timeline_version_index migration_population must declare "
            "migration_produced"
        )
    if (
        contribution_population.kind
        is not TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION
    ):
        raise ValueError(
            "finalize_timeline_version_index contribution_population must "
            "declare committed_contribution"
        )
    if type(produced_version_ledger) is not TimelineProducedVersionLedger:
        raise TypeError(
            "finalize_timeline_version_index requires an exact "
            "TimelineProducedVersionLedger"
        )
    if type(join_populations) is not TimelineProducedVersionJoinPopulations:
        raise TypeError(
            "finalize_timeline_version_index requires exact join_populations"
        )
    legacy_input_account = complete_history_input_account.legacy_input_account
    legacy_input_root = _legacy_input_root(legacy_input_account)
    if legacy_input_root != execution_account.input_account_root:
        raise ValueError(
            "complete-history-input account legacy root does not join "
            "execution_account.input_account_root"
        )
    # Rebuild from the given account's claimed ordered root. This check proves
    # that complete_history_input_account is a legitimate
    # contribution-policy/count derivative of legacy_input_account. A separate
    # check below compares ordered_temporal_event_root with event_population;
    # this rebuild does not certify that event join.
    expected_complete = _rebuild_complete_history(
        legacy_input_account,
        ordered_temporal_event_root=complete_history_input_account.ordered_temporal_event_root,
    )
    if (
        _complete_history_input_root(complete_history_input_account)
        != _complete_history_input_root(expected_complete)
    ):
        raise ValueError(
            "complete-history-input account root does not match its typed "
            "legacy join"
        )
    complete_history_input_root = _complete_history_input_root(
        complete_history_input_account
    )
    if (
        base_population.complete_history_input_root != complete_history_input_root
        or base_population.input_account_root != legacy_input_root
    ):
        raise ValueError(
            "base population does not join complete-history-input and "
            "execution accounts"
        )
    if base is not None:
        expected_base_roots = _joined_base_roots(
            base,
            timelines,
            label_norm=label_norm,
        )
    else:
        expected_base_roots = _expected_base_roots(timelines)
    if base_population.occurrence_roots != expected_base_roots:
        raise ValueError(
            "base population occurrence roots do not join the timeline map "
            "base-seed versions in exact order"
        )
    if base_population.row_count != len(expected_base_roots):
        raise ValueError(
            "base population row_count does not join the timeline map "
            "base-seed population"
        )
    if (
        event_population.complete_history_input_root != complete_history_input_root
        or event_population.input_account_root != legacy_input_root
    ):
        raise ValueError(
            "event population does not join complete-history-input and "
            "execution accounts"
        )
    if event_population.row_count != legacy_input_account.temporal_event_count:
        raise ValueError(
            "event population row_count does not join complete-history-input "
            "temporal_event_count"
        )
    recomputed_ordered_event_root = _ordered_event_root(
        event_population.events
    )
    if (
        event_population.population_root != recomputed_ordered_event_root
        or recomputed_ordered_event_root
        != complete_history_input_account.ordered_temporal_event_root
    ):
        raise ValueError(
            "event population root does not join the exact ordered event "
            "tuple and complete-history-input ordered_temporal_event_root"
        )
    recomputed_legacy_event_root = _legacy_event_root(
        event_population.events
    )
    if (
        event_population.legacy_population_root != recomputed_legacy_event_root
        or recomputed_legacy_event_root != legacy_input_account.temporal_event_root
    ):
        raise ValueError(
            "event population legacy root does not join the exact event "
            "tuple's byte-stable compatibility projection and "
            "complete-history-input temporal_event_root"
        )
    if event_population.row_count != len(execution_account.event_executions):
        raise ValueError(
            "event population row_count does not join execution event "
            "population"
        )
    legacy_index_account = _assemble_index(
        execution_account,
        versions_by_address=timelines,
        enrichment_joins=(
            join_populations.enrichment_joins
        ),
    )
    seed_input = execution_account.seed_account.binding_account.work_account.seed_input
    plan = seed_input.prewrite_plan
    plan_operations = {
        operation.reference.occurrence_index: operation
        for operation in plan.operations
    }
    if len(plan_operations) != len(plan.operations):
        raise ValueError("pre-write plan has duplicate operation occurrence indexes")

    base_receipts = tuple(
        _receipt_type(
            population_kind=TimelineHistoryOriginKind.BASE_VERSION,
            disposition=TimelineVersionIndexDisposition.INDEXED,
            sequence=sequence,
            occurrence_root=occurrence_root,
        )
        for sequence, occurrence_root in enumerate(base_population.occurrence_roots)
    )
    operation_receipts = tuple(
        _receipt_type(
            population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
            disposition=item.disposition,
            sequence=sequence,
            occurrence_root=_candidate_occurrence_root(
                _project_candidate(
                    item,
                    population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
                    plan_operation=plan_operations.get(
                        item.execution.seed.binding.work_item.occurrence_ref.occurrence_coordinate
                    ),
                    producer_identity=_join_producer_identity(
                        occurrence_coordinate=(
                            item.execution.seed.binding.work_item.occurrence_ref.occurrence_coordinate
                        ),
                        plan=plan,
                        plan_operations=plan_operations,
                    ),
                ),
            ),
        )
        for sequence, item in enumerate(legacy_index_account.operation_items)
    )
    event_receipts = tuple(
        _receipt_type(
            population_kind=TimelineHistoryOriginKind.TEMPORAL_EVENT,
            disposition=item.disposition,
            sequence=sequence,
            occurrence_root=_candidate_occurrence_root(
                _project_candidate(
                    item,
                    population_kind=TimelineHistoryOriginKind.TEMPORAL_EVENT,
                    plan_event=_event_by_coordinate(
                        plan,
                        occurrence_coordinate=(
                            item.execution.seed.binding.work_item.occurrence_ref.occurrence_coordinate
                        ),
                        event_population=event_population,
                        work_item=item.execution.seed.binding.work_item,
                    ),
                ),
            ),
        )
        for sequence, item in enumerate(legacy_index_account.event_items)
    )
    complete_index_account = _complete_index_type(
        legacy_index_account=legacy_index_account,
        complete_history_input_root=complete_history_input_root,
        finalized_map_root=_finalized_root(timelines),
        base_receipts=base_receipts,
        operation_receipts=operation_receipts,
        event_receipts=event_receipts,
        migration_receipts=(),
        contribution_receipts=(),
        legacy_index_projection_root=legacy_index_account.input_account_root,
        produced_version_population_root=produced_version_ledger.population_root,
        production_join_population_root=join_populations.production_join_population_root,
        enrichment_join_population_root=join_populations.enrichment_join_population_root,
        reconciliation_receipt_population_root=(
            join_populations.reconciliation_receipt_population_root
        ),
        base_receipt_population_root=_receipt_population_root(
            base_receipts,
            population_kind=TimelineHistoryOriginKind.BASE_VERSION,
        ),
        operation_receipt_population_root=_receipt_population_root(
            operation_receipts,
            population_kind=TimelineHistoryOriginKind.EXECUTED_OPERATION,
        ),
        event_receipt_population_root=_receipt_population_root(
            event_receipts,
            population_kind=TimelineHistoryOriginKind.TEMPORAL_EVENT,
        ),
        migration_receipt_population_root=_receipt_population_root(
            (),
            population_kind=TimelineHistoryOriginKind.MIGRATION_PRODUCED,
        ),
        contribution_receipt_population_root=_receipt_population_root(
            (),
            population_kind=TimelineHistoryOriginKind.COMMITTED_CONTRIBUTION,
        ),
        schema=_complete_index_schema,
    )
    return _finalization_type(
        timelines=timelines,
        legacy_index_account=legacy_index_account,
        complete_index_account=complete_index_account,
        produced_version_ledger=produced_version_ledger,
        join_populations=join_populations,
        base_population=base_population,
    )



def timeline_snapshot_ownership_key(
    address: LegalAddress,
    version: ProvisionVersion,
) -> tuple[str | int, ...]:
    """Stable selected-version key for snapshot-ownership lookup."""

    if type(address) is not LegalAddress:
        raise TypeError("address must be an exact LegalAddress")
    if type(version) is not ProvisionVersion:
        raise TypeError("version must be an exact ProvisionVersion")
    return (
        str(address),
        version.effective,
        version.enacted,
        version.operation_sequence,
        version.content_hash,
    )


def selected_timeline_snapshot_ownership(
    active_versions: Mapping[LegalAddress, ProvisionVersion],
    *,
    version_index_account: TimelineVersionIndexAccount | None = None,
    timelines: Mapping[LegalAddress, ProvisionTimeline] | None = None,
    explicit: Mapping[LegalAddress, TimelineSnapshotOwnership] | None = None,
    _index_account_type: type[TimelineVersionIndexAccount] = (
        TimelineVersionIndexAccount
    ),
    _snapshot_key: Callable[
        [LegalAddress, ProvisionVersion], tuple[str | int, ...]
    ] = timeline_snapshot_ownership_key,
    _classify_snapshot: Callable[
        [ProvisionVersion], TimelineSnapshotOwnership
    ] = classify_timeline_snapshot_ownership,
) -> dict[LegalAddress, TimelineSnapshotOwnership]:
    """Resolve selected-address ownership from the index, then remaining versions.

    Explicit address facts win.  Indexed facts win over on-the-spot
    classification.  Materialization consumes this map; it does not reread
    ``lawvm_*`` attrs.
    """

    facts: dict[tuple[str | int, ...], TimelineSnapshotOwnership] = {}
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
                item.disposition is TimelineVersionIndexDisposition.INDEXED
                and item.address is not None
                and item.version is not None
                and item.snapshot_ownership is not None
            ):
                facts[_snapshot_key(item.address, item.version)] = (
                    item.snapshot_ownership
                )
    if timelines is not None:
        for address, timeline in timelines.items():
            if type(timeline) is not ProvisionTimeline:
                raise TypeError("timelines must contain exact ProvisionTimeline values")
            for version in timeline.versions:
                key = _snapshot_key(address, version)
                if key not in facts:
                    facts[key] = _classify_snapshot(version)
    selected: dict[LegalAddress, TimelineSnapshotOwnership] = {}
    if explicit is not None:
        for address, ownership in explicit.items():
            if type(address) is not LegalAddress:
                raise TypeError("explicit ownership keys must be LegalAddress")
            if type(ownership) is not TimelineSnapshotOwnership:
                raise TypeError("explicit ownership values must be TimelineSnapshotOwnership")
            selected[address] = ownership
    for address, version in active_versions.items():
        if address in selected:
            continue
        key = _snapshot_key(address, version)
        selected[address] = facts.get(key, _classify_snapshot(version))
    return selected
