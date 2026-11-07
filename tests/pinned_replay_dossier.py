"""Opt-in process-local dossier cache for pinned Finland test replays.

The ordinary test helper deliberately replays from the reference executor on
every call.  This module adds the first developer-loop reuse seam described by
the performance programme without making a cache a legal-state authority:

* the key names every semantic/control input that the pinned helper admits;
* custom corpora, caller sinks, callbacks, and pilot/expression lanes bypass it;
* the stored value is a detached public projection plus a private process-local
  result copy (never a persistent lxml/source-root artifact);
* reads return a fresh typed detachment, so callers cannot mutate a cached result or
  any caller-owned sink through object aliasing;
* ``verify`` recomputes the reference replay and compares the complete public
  result projection before the fresh result is returned.

This is intentionally process-scoped and opt-in.  It is not the persistent
StageArtifact/CAS seam and it never grants replay or mutation authority.
"""

import datetime as dt
import hashlib
import json
import math
import threading
from dataclasses import dataclass, fields, is_dataclass, replace
from enum import Enum
from typing import TYPE_CHECKING, Iterable, Mapping, TypeAlias, cast

if TYPE_CHECKING:
    from lawvm.core.ir import IRNode
    from lawvm.core.compile_result import StrictProfile
    from lawvm.finland.ops import AmendmentOp, ResolvedOp
    from lawvm.finland.payload_normalize import SubsectionSlotAssignmentResult
    from lawvm.finland.replay_products import (
        FiSourceCompilationProduct,
        ReplayProducts,
    )
    from lawvm.finland.statute import ReplayState
    from lawvm.finland.statute import ReplayResult

PINNED_REPLAY_DOSSIER_SCHEMA = "lawvm.fi.pinned_replay_dossier.v1"

JsonValue: TypeAlias = (
    None
    | bool
    | int
    | float
    | str
    | list["JsonValue"]
    | dict[str, "JsonValue"]
)


class PinnedReplayDossierProjectionError(TypeError):
    """Raised when a replay result cannot cross the detached cache boundary."""


class PinnedReplayDossierMismatch(AssertionError):
    """Raised by verify mode when a cached replay differs from the reference."""


def _canonical_json(value: JsonValue) -> bytes:
    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise PinnedReplayDossierProjectionError(
            f"FI.PINNED_REPLAY_DOSSIER.NON_CANONICAL_PROJECTION: {exc}"
        ) from exc


def _type_name(value: object) -> str:
    cls = type(value)
    return f"{cls.__module__}.{cls.__qualname__}"


def _sequence_projection(values: Iterable[object], *, tag: str) -> dict[str, JsonValue]:
    projected: list[JsonValue] = [_project_value(value) for value in values]
    return {tag: projected}


def _mapping_projection(value: Mapping[object, object]) -> dict[str, JsonValue]:
    rows: list[JsonValue] = []
    for key, item in value.items():
        rows.append([_project_value(key), _project_value(item)])
    rows.sort(key=lambda row: _canonical_json(row))
    return {"$mapping": rows}


def _project_value(value: object) -> JsonValue:
    """Project one result value without retaining executable/source objects."""

    if value is None or type(value) in {bool, int, float, str}:
        if type(value) is float and not math.isfinite(cast(float, value)):
            raise PinnedReplayDossierProjectionError(
                "FI.PINNED_REPLAY_DOSSIER.NON_FINITE_FLOAT"
            )
        return cast(JsonValue, value)
    if isinstance(value, Enum):
        return {"$enum": _type_name(value), "value": _project_value(value.value)}
    if type(value) is bytes:
        return {"$bytes_hex": cast(bytes, value).hex()}
    if type(value) is bytearray:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.MUTABLE_BYTES"
        )
    if isinstance(value, dt.datetime | dt.date | dt.time):
        return {"$datetime": _type_name(value), "value": value.isoformat()}

    # IRNode/IRStatute expose canonical, semantic projections that preserve
    # attrs and children.  Importing lazily keeps this observation module out of
    # the core.ir import cycle.
    from lawvm.core.ir import IRNode, IRStatute

    if type(value) is IRNode:
        return {"$ir_node": _project_value(value.to_jsonable_dict())}
    if type(value) is IRStatute:
        return {"$ir_statute": _project_value(value.to_jsonable_dict())}

    # The FI payload-slot map has a deliberate process-local identity lane
    # keyed by ``id(AmendmentOp)`` plus a stable-op-id lane.  The identity lane
    # is useful during lowering but is not a deterministic dossier fact; the
    # canonical projection therefore carries stable bindings, or the bound
    # node multiset when no stable id exists.
    from lawvm.finland.payload_normalize import SubsectionSlotMap

    if type(value) is SubsectionSlotMap:
        stable_rows: list[JsonValue] = [
            [op_id, _project_value(node)]
            for op_id, node in value._by_stable_op_id.items()
        ]
        if stable_rows:
            stable_rows.sort(key=lambda row: _canonical_json(row))
            return {"$subsection_slot_map": {"stable": stable_rows}}
        nodes: list[JsonValue] = [_project_value(node) for node in value._by_op_id.values()]
        nodes.sort(key=_canonical_json)
        unbound_slots: dict[str, JsonValue] = {"unbound": nodes}
        return {"$subsection_slot_map": unbound_slots}

    if isinstance(value, Mapping):
        return _mapping_projection(cast(Mapping[object, object], value))
    if type(value) is list:
        return _sequence_projection(cast(list[object], value), tag="$list")
    if type(value) is tuple:
        return _sequence_projection(cast(tuple[object, ...], value), tag="$tuple")
    if type(value) is set:
        projected = [_project_value(item) for item in cast(set[object], value)]
        projected.sort(key=_canonical_json)
        return {"$set": projected}
    if type(value) is frozenset:
        projected = [_project_value(item) for item in cast(frozenset[object], value)]
        projected.sort(key=_canonical_json)
        return {"$frozenset": projected}

    if is_dataclass(value) and not isinstance(value, type):
        field_rows: dict[str, JsonValue] = {}
        for field in fields(value):
            # ReplayState and other runtime carriers keep derived indexes and
            # memo tables private.  They are deliberately excluded from the
            # detached semantic/evidence projection and rebuilt on demand.
            if field.name.startswith("_"):
                continue
            field_rows[field.name] = _project_value(getattr(value, field.name))
        return {"$dataclass": _type_name(value), "fields": field_rows}

    # A small number of typed evidence carriers expose only a canonical JSON
    # method rather than dataclass fields.  Admit that explicit projection
    # protocol; arbitrary objects (including lxml roots) fail loudly.
    to_jsonable = getattr(value, "to_jsonable", None)
    if callable(to_jsonable):
        return {
            "$jsonable": _type_name(value),
            "value": _project_value(to_jsonable()),
        }
    to_jsonable_dict = getattr(value, "to_jsonable_dict", None)
    if callable(to_jsonable_dict):
        return {
            "$jsonable_dict": _type_name(value),
            "value": _project_value(to_jsonable_dict()),
        }

    raise PinnedReplayDossierProjectionError(
        "FI.PINNED_REPLAY_DOSSIER.UNSUPPORTED_VALUE: " + _type_name(value)
    )


def _assert_detached_result(result: "ReplayResult") -> None:
    from lawvm.finland.statute import ReplayResult

    if type(result) is not ReplayResult:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.RESULT_TYPE: expected exact ReplayResult"
        )
    if result.compile_dossier is not None:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.COMPILE_DOSSIER_ATTACHED: "
            "compile dossier results are caller-owned and bypass the cache"
        )
    if "_tree_cache" in vars(result):
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.LIVE_TREE_ATTACHED: "
            "a lazy lxml tree was materialized on the result"
        )


def _detach_ir_node(node: object) -> "IRNode":
    """Reconstruct one immutable IR tree without generic object copying."""

    from lawvm.core.ir import IRNode

    if type(node) is not IRNode:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.IR_NODE_TYPE: expected exact IRNode"
        )
    return IRNode(
        kind=node.kind,
        label=node.label,
        text=node.text,
        attrs=node.attrs,
        children=tuple(_detach_ir_node(child) for child in node.children),
    )


def _detach_replay_state(state: object) -> "ReplayState":
    """Rebuild a replay state and intentionally drop derived lookup caches."""

    from lawvm.finland.statute import ReplayState

    if type(state) is not ReplayState:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.REPLAY_STATE_TYPE: expected exact ReplayState"
        )
    return ReplayState(
        ir=_detach_ir_node(state.ir),
        revision=state.revision,
    )


def _detach_slot_assignment(
    assignment: object,
    amendment_map: Mapping[int, "AmendmentOp"],
) -> "SubsectionSlotAssignmentResult | None":
    """Rebind identity-keyed payload slots to detached amendment shells."""

    from lawvm.finland.payload_normalize import (
        SubsectionSlotAssignmentResult,
        SubsectionSlotMap,
    )

    if assignment is None:
        return None
    if type(assignment) is not SubsectionSlotAssignmentResult:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.SLOT_ASSIGNMENT_TYPE: "
            "expected exact SubsectionSlotAssignmentResult"
        )
    source_map = assignment.subsec_map
    detached_by_identity: dict[int, IRNode] = {}
    for identity_key, node in source_map._by_op_id.items():
        detached_op = amendment_map.get(identity_key)
        if detached_op is None:
            raise PinnedReplayDossierProjectionError(
                "FI.PINNED_REPLAY_DOSSIER.SLOT_ASSIGNMENT_BINDING: "
                "identity-keyed slot has no detached AmendmentOp owner"
            )
        detached_by_identity[id(detached_op)] = _detach_ir_node(node)
    detached_stable: dict[str, IRNode] = {
        op_id: _detach_ir_node(node)
        for op_id, node in source_map._by_stable_op_id.items()
    }
    detached_identity_stable = {
        id(amendment_map[identity_key]): op_id
        for identity_key, op_id in source_map._stable_id_by_identity_key.items()
        if identity_key in amendment_map
    }
    return replace(
        assignment,
        subsec_map=SubsectionSlotMap(
            detached_by_identity,
            by_stable_op_id=detached_stable,
            stable_id_by_identity_key=detached_identity_stable,
        ),
    )


def _detach_resolved_op(
    operation: object,
    amendment_map: Mapping[int, "AmendmentOp"],
) -> "ResolvedOp":
    """Reconstruct the mutable FI late-waist shell with typed nested values."""

    from lawvm.finland.ops import ResolvedOp

    if type(operation) is not ResolvedOp:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.RESOLVED_OP_TYPE: expected exact ResolvedOp"
        )
    detached_amendment = amendment_map.get(id(operation.op))
    if detached_amendment is None:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.AMENDMENT_OP_BINDING: "
            "resolved operation has no detached AmendmentOp owner"
        )
    return replace(
        operation,
        op=detached_amendment,
        muutos_ir=(
            _detach_ir_node(operation.muutos_ir)
            if operation.muutos_ir is not None
            else None
        ),
        cross_ir=(
            _detach_ir_node(operation.cross_ir)
            if operation.cross_ir is not None
            else None
        ),
        amend_sub_ir=(
            _detach_ir_node(operation.amend_sub_ir)
            if operation.amend_sub_ir is not None
            else None
        ),
        slot_assignment=_detach_slot_assignment(
            operation.slot_assignment,
            amendment_map,
        ),
    )


def _detach_source_compilation(product: object) -> "FiSourceCompilationProduct":
    """Detach the mutable late-waist operation lists owned by source stages."""

    from lawvm.finland.replay_products import FiSourceCompilationProduct

    if type(product) is not FiSourceCompilationProduct:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.SOURCE_COMPILATION_TYPE: "
            "expected exact FiSourceCompilationProduct"
        )
    detached_stages = []
    for stage in product.stages:
        amendment_map = {
            id(item.op): replace(item.op)
            for item in stage.stage.value
        }
        detached_stages.append(
            replace(
                stage,
                stage=replace(
                    stage.stage,
                    value=[
                        _detach_resolved_op(item, amendment_map)
                        for item in stage.stage.value
                    ],
                ),
            )
        )
    return replace(product, stages=tuple(detached_stages))


def _detach_replay_products(products: object) -> "ReplayProducts":
    """Rebuild mutable replay products while retaining frozen evidence carriers."""

    from lawvm.finland.replay_products import ReplayProducts
    from lawvm.core.ir import IRStatute

    if type(products) is not ReplayProducts:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.REPLAY_PRODUCTS_TYPE: expected exact ReplayProducts"
        )
    structural_stage = products.structural_stage
    if structural_stage is not None:
        structural_stage = replace(
            structural_stage,
            value=_detach_ir_node(structural_stage.value),
        )
    materialization_stage = products.materialization_stage
    if materialization_stage is not None:
        materialization_value = materialization_stage.value
        if type(materialization_value) is not IRStatute:
            raise PinnedReplayDossierProjectionError(
                "FI.PINNED_REPLAY_DOSSIER.MATERIALIZATION_STAGE_TYPE: "
                "expected exact IRStatute"
            )
        materialization_stage = replace(
            materialization_stage,
            value=IRStatute(
                statute_id=materialization_value.statute_id,
                title=materialization_value.title,
                body=_detach_ir_node(materialization_value.body),
                supplements=tuple(
                    _detach_ir_node(supplement)
                    for supplement in materialization_value.supplements
                ),
                metadata=materialization_value.metadata,
            ),
        )
    timelines = products.timelines
    detached_timelines = None if timelines is None else dict(timelines)
    return replace(
        products,
        replay_fold_state=_detach_replay_state(products.replay_fold_state),
        materialized_state=_detach_replay_state(products.materialized_state),
        timelines=detached_timelines,
        structural_stage=structural_stage,
        materialization_stage=materialization_stage,
    )


def _detach_replay_result(result: "ReplayResult") -> "ReplayResult":
    """Reconstruct the cache-owned result through typed replay boundaries.

    ``ReplayResult`` contains a Finland parser-authenticated
    ``SourceDescendantScopeResult``. Generic ``deepcopy`` cannot reconstruct
    that closed carrier because its constructor requires the parser mint token.
    The cache therefore detaches only at its owned typed seams: immutable IR is
    rebuilt, replay lookup caches are dropped, mutable source-stage lists are
    reconstructed, and the authenticated scope fact remains the same validated
    carrier rather than being re-minted or bypassed.
    """

    from lawvm.finland.statute import ReplayResult

    if type(result) is not ReplayResult:
        raise PinnedReplayDossierProjectionError(
            "FI.PINNED_REPLAY_DOSSIER.RESULT_TYPE: expected exact ReplayResult"
        )
    source_compilation = _detach_source_compilation(result.source_compilation)
    run_account = result.run_account
    if run_account is not None:
        run_account = replace(run_account, source_compilation=source_compilation)
    context = replace(result.ctx, base_ir=_detach_ir_node(result.ctx.base_ir))
    payload_ir = (
        _detach_ir_node(result.base_expression_payload_source_ir)
        if result.base_expression_payload_source_ir is not None
        else None
    )
    return replace(
        result,
        ctx=context,
        products=_detach_replay_products(result.products),
        source_compilation=source_compilation,
        run_account=run_account,
        base_expression_payload_source_ir=payload_ir,
    )


def _project_result(result: "ReplayResult") -> bytes:
    _assert_detached_result(result)
    projection = _project_value(result)
    return _canonical_json(projection)


@dataclass(frozen=True, slots=True)
class PinnedReplayCacheKey:
    """Exact semantic/control identity for one pinned FI replay call."""

    parent_id: str
    oracle_version: str
    mode: str
    stop_before: str
    strict_profile_root: str
    quiet: bool
    build_full_products: bool
    as_of: str
    strict_johto_temporal: bool
    schema: str = PINNED_REPLAY_DOSSIER_SCHEMA

    def __post_init__(self) -> None:
        for name in (
            "parent_id",
            "oracle_version",
            "mode",
            "strict_profile_root",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value:
                raise ValueError(f"PinnedReplayCacheKey.{name} must be non-empty text")
        if type(self.stop_before) is not str or type(self.as_of) is not str:
            raise TypeError("PinnedReplayCacheKey date/cutoff fields must be strings")
        if type(self.quiet) is not bool or type(self.build_full_products) is not bool:
            raise TypeError("PinnedReplayCacheKey boolean fields must be bool")
        if type(self.strict_johto_temporal) is not bool:
            raise TypeError("PinnedReplayCacheKey.strict_johto_temporal must be bool")
        if self.schema != PINNED_REPLAY_DOSSIER_SCHEMA:
            raise ValueError("unsupported PinnedReplayCacheKey schema")

    def to_wire(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "parent_id": self.parent_id,
            "oracle_version": self.oracle_version,
            "mode": self.mode,
            "stop_before": self.stop_before,
            "strict_profile_root": self.strict_profile_root,
            "quiet": self.quiet,
            "build_full_products": self.build_full_products,
            "as_of": self.as_of,
            "strict_johto_temporal": self.strict_johto_temporal,
        }

    @property
    def digest(self) -> str:
        return hashlib.sha256(_canonical_json(self.to_wire())).hexdigest()

    @classmethod
    def from_call(
        cls,
        *,
        parent_id: str,
        oracle_version: str,
        mode: str,
        stop_before: str,
        strict_profile: "StrictProfile | None",
        quiet: bool,
        build_full_products: bool,
        as_of: str,
        strict_johto_temporal: bool,
    ) -> "PinnedReplayCacheKey":
        if strict_profile is None:
            strict_profile_root = "none"
        else:
            profile_projection = _project_value(strict_profile)
            strict_profile_root = hashlib.sha256(
                _canonical_json(profile_projection)
            ).hexdigest()
        return cls(
            parent_id=parent_id,
            oracle_version=oracle_version,
            mode=mode,
            stop_before=stop_before,
            strict_profile_root=strict_profile_root,
            quiet=quiet,
            build_full_products=build_full_products,
            as_of=as_of,
            strict_johto_temporal=strict_johto_temporal,
        )


@dataclass(frozen=True, slots=True)
class PinnedReplayDossier:
    """Detached parity dossier plus a process-local result copy."""

    key: PinnedReplayCacheKey
    result: "ReplayResult"
    projection: bytes

    def __post_init__(self) -> None:
        _assert_detached_result(self.result)
        if type(self.projection) is not bytes:
            raise TypeError("PinnedReplayDossier.projection must be bytes")
        if self.projection != _project_result(self.result):
            raise ValueError("PinnedReplayDossier projection does not match result")

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.projection).hexdigest()

    def clone_result(self) -> "ReplayResult":
        clone = _detach_replay_result(self.result)
        _assert_detached_result(clone)
        return clone


class PinnedReplayDossierStore:
    """Thread-safe process cache of exact pinned replay dossiers."""

    def __init__(self) -> None:
        self._entries: dict[str, PinnedReplayDossier] = {}
        self._lock = threading.RLock()

    def get(self, key: PinnedReplayCacheKey) -> PinnedReplayDossier | None:
        with self._lock:
            entry = self._entries.get(key.digest)
            if entry is None:
                return None
            if entry.key != key:
                raise RuntimeError(
                    "FI.PINNED_REPLAY_DOSSIER.KEY_COLLISION: digest mapped to a different key"
                )
            return entry

    def put(
        self,
        key: PinnedReplayCacheKey,
        result: "ReplayResult",
    ) -> PinnedReplayDossier:
        projection = _project_result(result)
        detached = _detach_replay_result(result)
        entry = PinnedReplayDossier(key=key, result=detached, projection=projection)
        with self._lock:
            existing = self._entries.get(key.digest)
            if existing is not None:
                if existing.key != key:
                    raise RuntimeError(
                        "FI.PINNED_REPLAY_DOSSIER.KEY_COLLISION: digest mapped to a different key"
                    )
                if existing.projection != projection:
                    raise RuntimeError(
                        "FI.PINNED_REPLAY_DOSSIER.NON_DETERMINISTIC_RESULT: "
                        "same exact request produced different public dossier"
                    )
                return existing
            self._entries[key.digest] = entry
        return entry

    def verify(
        self,
        entry: PinnedReplayDossier,
        reference: "ReplayResult",
    ) -> None:
        reference_projection = _project_result(reference)
        if reference_projection != entry.projection:
            expected = hashlib.sha256(entry.projection).hexdigest()
            actual = hashlib.sha256(reference_projection).hexdigest()
            raise PinnedReplayDossierMismatch(
                "FI.PINNED_REPLAY_DOSSIER.PARITY_MISMATCH: "
                f"key={entry.key.digest} expected={expected} actual={actual}"
            )

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


__all__ = [
    "PINNED_REPLAY_DOSSIER_SCHEMA",
    "PinnedReplayCacheKey",
    "PinnedReplayDossier",
    "PinnedReplayDossierMismatch",
    "PinnedReplayDossierProjectionError",
    "PinnedReplayDossierStore",
]
