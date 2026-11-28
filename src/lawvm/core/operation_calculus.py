"""apply-seam canonical-operation observations.

This module is deliberately a projection layer around the existing
``LegalOperation`` and apply seam.  It does not replace either owner and none
of its carriers authorizes replay.  The two small pieces here are:

* intrinsic effect/occurrence identities, with old ``op_id``/sequence values
  retained only in an explicit compatibility projection; and
* a total apply outcome that distinguishes an explicitly declared idempotent
  no-op from a skipped, failed, or otherwise uncheckable attempt.

The identity projection is intentionally conservative.  A source occurrence
without a source-unit, effective moment, and exact source anchor remains an
unresolved residual; the projection never falls back to raw text, list order,
or a legacy operation id.  The outcome projection likewise keeps the existing
apply seam's richer invariant and recovery codes instead of collapsing them to
one generic failure.
"""

import hashlib
import json
from collections import OrderedDict, deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Literal, Protocol, TypeAlias, TypeVar, assert_never, final

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.char_span_metric import CharSpanState
from lawvm.core.frozen_values import _jsonable_value, freeze_mapping
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationOccurrenceDerivation,
    ScopePredicate,
    TargetVersionDependency,
    TextOccurrenceSelection,
    TextPatchSpec,
    TextSelector,
    TextSplitChildSpec,
    TextSplitSpec,
    require_exact_legal_address_projection,
)
from lawvm.core.range_migration import RangeMigrationSpec
from lawvm.core.semantic_types import IRNodeKind, TextPatchKindEnum
from lawvm.substrate.canonical_json import (
    CanonicalJsonError,
    canonical_json_bytes,
    semantic_hash,
)
from lawvm.core.state_head import StateHeadCache

OPERATION_IDENTITY_SCHEMA = "lawvm.operation_identity.observation.v1"
OUTCOME_SCHEMA = "lawvm.operation_outcome.observation.v1"
OPERATION_IDENTITY_CROSSWALK_SCHEMA = (
    "lawvm.operation_identity_crosswalk.internal.v0"
)
OPERATION_PRODUCER_OCCURRENCE_SCHEMA = (
    "timeline.operation_occurrence.internal.v2"
)
OPERATION_IDENTITY_PROJECTED_SCALAR_RULE_ID = (
    "core.operation_identity.projected_scalar_shape.v1"
)
# A selector with ``selection is None`` keeps the historical field set.
# Emitting null, or deriving a kind from ``occurrence``, would move every
# existing identity. Core does not map that integer onto a selection.
SELECTOR_LEGACY_SELECTION_ABSENT_RULE_ID = (
    "core.operation_identity.selector_legacy_selection_absent.v1"
)

_MAX_STATE_HEAD_NODE_CACHE_BYTES = 64 * 1024 * 1024

OperationStateCarrier: TypeAlias = IRNode | IRStatute | CharSpanState
StateHeadCacheLike: TypeAlias = StateHeadCache | dict[int, tuple[OperationStateCarrier, str]]


class _Sha256Accumulator(Protocol):
    """Narrow mechanical interface captured by intrinsic identity hashing."""

    def update(self, data: bytes, /) -> None: ...

    def hexdigest(self) -> str: ...


class OperationIdentityProjectionError(TypeError):
    """Nominal refusal from a typed operation-identity projector."""


@dataclass(slots=True, match_args=False)
class _CanonicalNodeBytesCache:
    """Bounded identity cache for complete canonical IR subtree bytes.

    This cache is a mechanical aid for the evidence-only state-head projection.
    It is deliberately owned by one :class:`StateHeadMemo`, never global or
    serialized, and carries each node object beside its ``id`` key so an object
    id can never return a digest for a recycled object.  A byte bound, rather
    than an unbounded node count, prevents a large legal tree from retaining a
    quadratic collection of encoded subtree strings.  LRU eviction only loses
    an acceleration fact; the next request rebuilds the bytes from the
    immutable ``IRNode``.
    """

    entries: OrderedDict[int, tuple[IRNode, bytes]] = field(default_factory=OrderedDict)
    encoded_bytes: int = 0
    max_bytes: int = _MAX_STATE_HEAD_NODE_CACHE_BYTES

    @staticmethod
    def _quote(value: str | None) -> bytes:
        return json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")

    def _remember(self, node: IRNode, encoded: bytes) -> None:
        key = id(node)
        previous = self.entries.pop(key, None)
        if previous is not None:
            self.encoded_bytes -= len(previous[1])
        if len(encoded) > self.max_bytes:
            return
        while self.entries and self.encoded_bytes + len(encoded) > self.max_bytes:
            _old_key, (_old_node, old_encoded) = self.entries.popitem(last=False)
            self.encoded_bytes -= len(old_encoded)
        self.entries[key] = (node, encoded)
        self.encoded_bytes += len(encoded)

    def bytes_for(self, node: IRNode) -> bytes:
        key = id(node)
        cached = self.entries.get(key)
        if cached is not None and cached[0] is node:
            self.entries.move_to_end(key)
            return cached[1]
        # A stale entry can only occur after an explicit cache eviction and
        # object-id reuse; identity-checking keeps that case fail-closed.
        if cached is not None:
            self.entries.pop(key)
            self.encoded_bytes -= len(cached[1])

        attrs = _jsonable_value(node.attrs, path="IRNode.attrs")
        children = b",".join(self.bytes_for(child) for child in node.children)
        encoded = (
            b'{"attrs":'
            + canonical_json_bytes(attrs)
            + b',"children":['
            + children
            + b'],"kind":'
            + self._quote(str(node.kind))
            + b',"label":'
            + self._quote(node.label)
            + b',"text":'
            + self._quote(node.text)
            + b"}"
        )
        self._remember(node, encoded)
        return encoded

    def state_bytes(self, state: IRNode | IRStatute) -> bytes:
        if type(state) is IRNode:
            # The ordinary IR constructor guarantees these exact shapes.  If a
            # caller has bypassed it with object.__setattr__, let the incumbent
            # projection path handle the malformed state instead of silently
            # changing its diagnostic/error surface.
            if (
                type(state.label) not in (str, type(None))
                or type(state.text) is not str
                or type(state.children) is not tuple
            ):
                raise TypeError("incremental state-head projection requires a canonical IRNode shape")
            return self.bytes_for(state)
        if type(state) is not IRStatute:
            raise TypeError(f"unsupported incremental state type: {type(state).__name__}")
        if (
            type(state.statute_id) is not str
            or type(state.title) is not str
            or type(state.supplements) is not tuple
        ):
            raise TypeError("incremental state-head projection requires a canonical IRStatute shape")
        metadata = _jsonable_value(state.metadata, path="IRStatute.metadata")
        supplements = b",".join(self.bytes_for(item) for item in state.supplements)
        return (
            b'{"body":'
            + self.bytes_for(state.body)
            + b',"metadata":'
            + canonical_json_bytes(metadata)
            + b',"statute_id":'
            + self._quote(state.statute_id)
            + b',"supplements":['
            + supplements
            + b'],"title":'
            + self._quote(state.title)
            + b"}"
        )

    def clear(self) -> None:
        self.entries.clear()
        self.encoded_bytes = 0


@dataclass(slots=True, match_args=False)
class StateHeadMemo:
    """Bounded cache for canonical IR state-head projections.

    The cache is deliberately identity-checked and owns no global/process
    lifetime.  The default apply seam creates one per attempt; a replay driver
    may explicitly share one across adjacent immutable states.  Keeping each
    object alongside its ``id`` key prevents an ``id`` reuse from returning a
    digest for a different state, while the two-entry bound prevents an
    evidence-only optimization from retaining a complete replay history.
    """

    _entries: dict[int, tuple[IRNode | IRStatute, str]] = field(default_factory=dict)
    _node_cache: _CanonicalNodeBytesCache = field(default_factory=_CanonicalNodeBytesCache)

    def lookup(self, state: IRNode | IRStatute) -> str | None:
        entry = self._entries.get(id(state))
        if entry is None or entry[0] is not state:
            return None
        return entry[1]

    def remember(self, state: IRNode | IRStatute, head: str) -> None:
        key = id(state)
        current = self._entries.get(key)
        if current is not None and current[0] is state:
            # Keep the most recently used entry at the insertion-order tail so
            # the bounded eviction below retains the adjacent predecessor.
            self._entries.pop(key)
        elif len(self._entries) >= 2:
            # A replay fold only needs the current and immediately preceding
            # immutable states.  This explicit bound is also the cache
            # lifecycle guard for callers that reuse a memo across a fold.
            self._entries.pop(next(iter(self._entries)))
        self._entries[key] = (state, head)

    def head(self, state: IRNode | IRStatute) -> str:
        """Return an exact cached head for the observation seam."""

        cached = self.lookup(state)
        if cached is not None:
            return cached
        head = self.canonical_head(state)
        self.remember(state, head)
        return head

    def canonical_head(self, state: IRNode | IRStatute) -> str:
        """Compute an exact canonical state head, reusing immutable subtrees.

        The returned digest is byte-identical to
        ``semantic_hash(state.to_jsonable_dict())`` for canonical IR shapes.
        The caller retains ownership of residual/error mapping; this method is
        only the bounded mechanical projection used after the normal memo miss.
        """

        encoded = self._node_cache.state_bytes(state)
        return "sha256:" + hashlib.sha256(encoded).hexdigest()

    def clear(self) -> None:
        """Release retained state roots at an explicit replay-lifecycle seam."""

        self._entries.clear()
        self._node_cache.clear()


class OperationIdentityResidualCode(StrEnum):
    """Closed residual vocabulary for intrinsic operation identity."""

    EFFECT_PAYLOAD_UNAVAILABLE = "effect_payload_identity_unavailable"
    EFFECT_RIDER_UNAVAILABLE = "effect_rider_identity_unavailable"
    SOURCE_UNIT_MISSING = "occurrence_source_unit_missing"
    EFFECT_MOMENT_MISSING = "occurrence_effect_moment_missing"
    SOURCE_ANCHOR_MISSING = "occurrence_source_anchor_missing"
    EFFECT_ID_MISSING = "occurrence_effect_id_missing"
    DERIVATION_PROOF_REQUIRES_POPULATION = (
        "occurrence_derivation_proof_requires_population"
    )
    DERIVATION_PARENT_NOT_IN_POPULATION = (
        "occurrence_derivation_parent_not_in_population"
    )
    DERIVATION_PARENT_EFFECT_MISMATCH = (
        "occurrence_derivation_parent_effect_mismatch"
    )
    DERIVATION_PARENT_OCCURRENCE_MISMATCH = (
        "occurrence_derivation_parent_occurrence_mismatch"
    )
    DERIVATION_PARENT_AMBIGUOUS = "occurrence_derivation_parent_ambiguous"
    DERIVATION_CYCLE = "occurrence_derivation_cycle"
    DERIVATION_PARENT_UNRESOLVED = (
        "occurrence_derivation_parent_unresolved"
    )


class OperationOccurrenceRelationKind(StrEnum):
    """Closed semantic relation admitted into a derived occurrence identity."""

    DERIVED_FROM_ADMITTED_PARENT = "derived_from_admitted_parent_occurrence"


class OperationOutcomeDisposition(StrEnum):
    """Top-level result of one apply attempt."""

    APPLIED = "applied"
    DECLARED_NOOP = "declared_noop"
    REJECTED = "rejected"


class OperationOutcomeSubtype(StrEnum):
    """More precise outcome reason retained below the top-level disposition."""

    LANDED = "landed"
    RECOVERY_REWRITTEN = "recovery_rewritten"
    DECLARED_NOOP = "declared_noop"
    SKIPPED = "skipped"
    FAILED_CANDIDATE_WRITE = "failed_candidate_write"
    INVARIANT_REJECTED = "invariant_rejected"
    UNCHECKABLE = "uncheckable"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationIdentityResidual:
    """A preserved identity gap; this carrier never authorizes an operation."""

    code: OperationIdentityResidualCode | str
    field: str
    detail: str

    replay_authorized: ClassVar[bool] = False

    def __post_init__(
        self,
        _residual_code_type: type[OperationIdentityResidualCode] = (
            OperationIdentityResidualCode
        ),
    ) -> None:
        if not isinstance(self.code, (_residual_code_type, str)):
            raise TypeError("OperationIdentityResidual.code must be a string or closed code")
        if type(self.field) is not str or not self.field.strip():
            raise ValueError("OperationIdentityResidual.field must be non-empty text")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("OperationIdentityResidual.detail must be non-empty text")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationOutcomeResidual:
    """One apply residual preserved alongside a typed outcome."""

    code: str
    detail: str
    source: Literal["identity", "state", "apply"]

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not str or not self.code.strip():
            raise ValueError("OperationOutcomeResidual.code must be non-empty text")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("OperationOutcomeResidual.detail must be non-empty text")
        if self.source not in {"identity", "state", "apply"}:
            raise ValueError(
                "OperationOutcomeResidual.source must be identity, state, or apply"
            )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class NoOpRecord:
    """Typed account row for an explicitly idempotent zero-write attempt.

    A materializer may attach this only when its typed operation contract says
    that no state change is the expected, idempotent result.  The declaration is
    evidence consumed by the outcome mapper; it is not a permit and never
    suppresses the independent state metric.
    """

    rule_id: str
    reason_code: str
    idempotent: bool = True

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name, value in (
            ("rule_id", self.rule_id),
            ("reason_code", self.reason_code),
        ):
            if type(value) is not str or not value.strip() or value != value.strip():
                raise ValueError(f"NoOpRecord.{name} must be canonical non-empty text")
        if type(self.idempotent) is not bool:
            raise TypeError("NoOpRecord.idempotent must be a boolean")
        if not self.idempotent:
            raise ValueError("NoOpRecord requires an explicit idempotent contract")

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "reason_code": self.reason_code,
            "idempotent": self.idempotent,
            "replay_authorized": False,
        }


# Compatibility spelling for the materializer input seam.  The canonical
# output/account vocabulary is ``NoOpRecord``; keeping this alias avoids making
# existing frontend adapters rename their local declaration in the same wave.
NoOpDeclaration = NoOpRecord


def _address_projection(
    address: LegalAddress,
    _address_type: type[LegalAddress] = LegalAddress,
    _validate_address: Callable[[LegalAddress], LegalAddress] = (
        require_exact_legal_address_projection
    ),
) -> dict[str, JsonValue]:
    """Project an exact legal address without using its rendered string."""

    if type(address) is not _address_type:
        raise TypeError("address must be exactly LegalAddress")
    _validate_address(address)
    return {
        "path": [[kind, label] for kind, label in address.path],
        "special": address.special.value if address.special is not None else None,
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
        "root": address.root,
    }


def _same_operation_identity_address(
    left: LegalAddress,
    right: LegalAddress,
    _project_address: Callable[[LegalAddress], dict[str, JsonValue]] = (
        _address_projection
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> bool:
    """Compare addresses by the canonical projection operation identity uses."""

    return _canonical_bytes(_project_address(left)) == _canonical_bytes(
        _project_address(right)
    )


def _selector_projection(
    selector: TextSelector,
    _selector_type: type[TextSelector] = TextSelector,
) -> dict[str, JsonValue]:
    if type(selector) is not _selector_type:
        raise OperationIdentityProjectionError(
            "selector must be exactly TextSelector"
        )
    if type(selector.match_text) is not str:
        raise OperationIdentityProjectionError(
            "TextSelector.match_text must be an exact str"
        )
    if type(selector.occurrence) is not int:
        raise OperationIdentityProjectionError(
            "TextSelector.occurrence must be an exact int"
        )
    if type(selector.end_occurrence) is not int:
        raise OperationIdentityProjectionError(
            "TextSelector.end_occurrence must be an exact int"
        )
    if selector.end_match_text is not None and type(selector.end_match_text) is not str:
        raise OperationIdentityProjectionError(
            "TextSelector.end_match_text must be an exact str or None"
        )
    if type(selector.occurrence_mode) is not str:
        raise OperationIdentityProjectionError(
            "TextSelector.occurrence_mode must be an exact str"
        )
    selection = selector.selection
    if (
        selection is not None
        and type(selection) is not TextOccurrenceSelection
    ):
        raise OperationIdentityProjectionError(
            f"{SELECTOR_LEGACY_SELECTION_ABSENT_RULE_ID} does not apply: "
            "TextSelector.selection must be exactly TextOccurrenceSelection or None"
        )
    projected: dict[str, JsonValue] = {
        "match_text": selector.match_text,
        "occurrence": selector.occurrence,
        "end_occurrence": selector.end_occurrence,
        "end_match_text": selector.end_match_text,
        "occurrence_mode": selector.occurrence_mode,
    }
    # SELECTOR_LEGACY_SELECTION_ABSENT_RULE_ID: omit the key. The legacy
    # integer stays ``occurrence`` and is not rewritten into a selection.
    if selection is None:
        return projected
    projected["selection"] = selection.value
    return projected


def _text_patch_projection(
    patch: TextPatchSpec,
    _patch_type: type[TextPatchSpec] = TextPatchSpec,
    _patch_kind_type: type[TextPatchKindEnum] = TextPatchKindEnum,
    _project_selector: Callable[[TextSelector], dict[str, JsonValue]] = (
        _selector_projection
    ),
) -> dict[str, JsonValue]:
    if type(patch) is not _patch_type:
        raise OperationIdentityProjectionError(
            "patch must be exactly TextPatchSpec"
        )
    if type(patch.kind) is not _patch_kind_type:
        raise OperationIdentityProjectionError(
            "TextPatchSpec.kind must be exactly TextPatchKindEnum"
        )
    if patch.replacement is not None and type(patch.replacement) is not str:
        raise OperationIdentityProjectionError(
            "TextPatchSpec.replacement must be an exact str or None"
        )
    return {
        "kind": patch.kind.value,
        "selector": _project_selector(patch.selector),
        "replacement": patch.replacement,
    }


def _text_split_projection(
    split: TextSplitSpec,
    _split_type: type[TextSplitSpec] = TextSplitSpec,
    _child_type: type[TextSplitChildSpec] = TextSplitChildSpec,
    _node_kind_type: type[IRNodeKind] = IRNodeKind,
    _project_selector: Callable[[TextSelector], dict[str, JsonValue]] = (
        _selector_projection
    ),
) -> dict[str, JsonValue]:
    if type(split) is not _split_type:
        raise OperationIdentityProjectionError(
            "split must be exactly TextSplitSpec"
        )
    if type(split.children) is not tuple:
        raise OperationIdentityProjectionError(
            "TextSplitSpec.children must be an exact tuple"
        )
    if type(split.source_rule_id) is not str:
        raise OperationIdentityProjectionError(
            "TextSplitSpec.source_rule_id must be an exact str"
        )
    for index, child in enumerate(split.children):
        if type(child) is not _child_type:
            raise OperationIdentityProjectionError(
                f"TextSplitSpec.children[{index}] must be exactly TextSplitChildSpec"
            )
        if type(child.kind) is not _node_kind_type:
            raise OperationIdentityProjectionError(
                f"TextSplitSpec.children[{index}].kind must be exactly IRNodeKind"
            )
        if type(child.label) is not str:
            raise OperationIdentityProjectionError(
                f"TextSplitSpec.children[{index}].label must be an exact str"
            )
    return {
        "prefix_selector": _project_selector(split.prefix_selector),
        "children": [
            {
                "kind": child.kind.value,
                "label": child.label,
                "end_selector": (
                    _project_selector(child.end_selector)
                    if child.end_selector is not None
                    else None
                ),
            }
            for child in split.children
        ],
    }


def _range_migration_projection(
    migration: RangeMigrationSpec,
    _migration_type: type[RangeMigrationSpec] = RangeMigrationSpec,
    _project_migration: Callable[
        [RangeMigrationSpec], dict[str, JsonValue]
    ] = RangeMigrationSpec.as_dict,
) -> dict[str, JsonValue]:
    if type(migration) is not _migration_type:
        raise TypeError("range_migration must be exactly RangeMigrationSpec")
    return _project_migration(migration)


def _applicability_projection(
    predicates: tuple[ScopePredicate, ...],
    _predicate_type: type[ScopePredicate] = ScopePredicate,
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Project the sorted applicability multiset used by operation identity."""

    if type(predicates) is not tuple:
        raise TypeError("applicability predicates must be an exact tuple")
    rows: list[tuple[str, tuple[str, ...]]] = []
    for index, predicate in enumerate(predicates):
        if type(predicate) is not _predicate_type:
            raise TypeError(
                "applicability predicates must contain exact ScopePredicate "
                f"values (index={index})"
            )
        if type(predicate.dimension) is not str or not predicate.dimension:
            raise TypeError(
                "applicability dimension must be a non-empty exact string "
                f"(index={index})"
            )
        if type(predicate.includes) is not frozenset or any(
            type(value) is not str or not value
            for value in predicate.includes
        ):
            raise TypeError(
                "applicability includes must be an exact frozenset of exact "
                f"strings, each non-empty (index={index})"
            )
        rows.append((predicate.dimension, tuple(sorted(predicate.includes))))
    return tuple(sorted(rows))


def _dependency_projection(
    dependency: TargetVersionDependency | None,
    _dependency_type: type[TargetVersionDependency] = TargetVersionDependency,
    _project_address: Callable[[LegalAddress], dict[str, JsonValue]] = (
        _address_projection
    ),
) -> dict[str, JsonValue] | None:
    if dependency is None:
        return None
    if type(dependency) is not _dependency_type:
        raise TypeError("dependency must be exactly TargetVersionDependency")
    return {
        "source_statute_id": dependency.source_statute_id,
        "target": _project_address(dependency.target),
        "rule_id": dependency.rule_id,
        "source_span": [dependency.source_span[0], dependency.source_span[1]],
    }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ProvedOperationOccurrenceDerivation:
    """Causal relation admitted into one child occurrence identity.

    Proposal spelling and validator evidence stay on
    :class:`OperationOccurrenceDerivationProof`.  Identity commits only the
    declared semantic relation kind and the admitted parent producer-occurrence
    root.  The root remains available for a partial, anchorless parent and
    recursively commits a proved rider when the parent itself is derived.
    """

    relation_kind: OperationOccurrenceRelationKind
    parent_admitted_occurrence_root: str

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.relation_kind) is not OperationOccurrenceRelationKind:
            raise TypeError(
                "ProvedOperationOccurrenceDerivation.relation_kind must be exact"
            )
        if type(self.parent_admitted_occurrence_root) is not str:
            raise TypeError(
                "parent_admitted_occurrence_root must be an exact str"
            )
        digest = self.parent_admitted_occurrence_root.removeprefix("sha256:")
        if (
            not self.parent_admitted_occurrence_root.startswith("sha256:")
            or len(digest) != 64
            or any(char not in "0123456789abcdef" for char in digest)
        ):
            raise ValueError(
                "parent_admitted_occurrence_root must be a lowercase sha256 root"
            )


def _operation_occurrence_derivation_projection(
    derivation: ProvedOperationOccurrenceDerivation | None,
    _derivation_type: type[ProvedOperationOccurrenceDerivation] = (
        ProvedOperationOccurrenceDerivation
    ),
) -> dict[str, JsonValue] | None:
    """Project only a rider proved against the same compile population."""

    if derivation is None:
        return None
    if type(derivation) is not _derivation_type:
        raise TypeError(
            "derivation must be exactly ProvedOperationOccurrenceDerivation"
        )
    return {
        "relation_kind": derivation.relation_kind.value,
        "parent_admitted_occurrence_root": (
            derivation.parent_admitted_occurrence_root
        ),
    }


def _domain_hash(
    domain: str,
    body: JsonValue,
    _identity_schema: str = OPERATION_IDENTITY_SCHEMA,
    _new_digest: Callable[[], _Sha256Accumulator] = hashlib.sha256,
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> str:
    envelope: dict[str, JsonValue] = {
        "schema": _identity_schema,
        "domain": domain,
        "body": body,
    }
    digest = _new_digest()
    digest.update(b"lawvm:operation_identity:\x00")
    digest.update(_canonical_bytes(envelope))
    return "sha256:" + digest.hexdigest()


def _typed_digest(
    domain: str,
    body: JsonValue,
    *,
    field: str,
    _semantic_hash: Callable[[JsonValue], str] = semantic_hash,
    _canonical_errors: tuple[type[BaseException], ...] = (
        CanonicalJsonError,
        TypeError,
    ),
    _residual_type: type[OperationIdentityResidual] = OperationIdentityResidual,
    _residual_code: OperationIdentityResidualCode = (
        OperationIdentityResidualCode.EFFECT_RIDER_UNAVAILABLE
    ),
) -> tuple[str, tuple[OperationIdentityResidual, ...]]:
    try:
        return _semantic_hash(body), ()
    except _canonical_errors as exc:
        return "", (
            _residual_type(
                code=_residual_code,
                field=field,
                detail=f"{domain} identity cannot be canonicalized: {exc}",
            ),
        )


_ProjectedRiderT = TypeVar("_ProjectedRiderT")


def _projected_typed_digest(
    domain: str,
    value: _ProjectedRiderT,
    *,
    field: str,
    project: Callable[[_ProjectedRiderT], JsonValue],
    _digest: Callable[..., tuple[str, tuple[OperationIdentityResidual, ...]]] = (
        _typed_digest
    ),
    _projection_errors: tuple[type[BaseException], ...] = (
        OperationIdentityProjectionError,
    ),
    _residual_type: type[OperationIdentityResidual] = OperationIdentityResidual,
    _residual_code: OperationIdentityResidualCode = (
        OperationIdentityResidualCode.EFFECT_RIDER_UNAVAILABLE
    ),
) -> tuple[str, tuple[OperationIdentityResidual, ...]]:
    """Project one typed rider before hashing or retain its named refusal."""

    try:
        projection = project(value)
    except _projection_errors as exc:
        return "", (
            _residual_type(
                code=_residual_code,
                field=field,
                detail=f"{domain} identity projection refused: {exc}",
            ),
        )
    return _digest(domain, projection, field=field)


def _payload_digest(
    payload: IRNode | None,
    _semantic_hash: Callable[[JsonValue], str] = semantic_hash,
    _canonical_errors: tuple[type[BaseException], ...] = (
        CanonicalJsonError,
        TypeError,
    ),
    _residual_type: type[OperationIdentityResidual] = OperationIdentityResidual,
    _residual_code: OperationIdentityResidualCode = (
        OperationIdentityResidualCode.EFFECT_PAYLOAD_UNAVAILABLE
    ),
    _payload_type: type[IRNode] = IRNode,
    _project_payload: Callable[[IRNode], dict[str, JsonValue]] = (
        IRNode.to_jsonable_dict
    ),
) -> tuple[str, tuple[OperationIdentityResidual, ...]]:
    if payload is None:
        return "", ()
    try:
        if type(payload) is not _payload_type:
            raise TypeError("payload must be exactly IRNode")
        body = _project_payload(payload)
        return _semantic_hash(body), ()
    except _canonical_errors as exc:
        return "", (
            _residual_type(
                code=_residual_code,
                field="payload",
                detail=f"payload identity cannot be canonicalized: {exc}",
            ),
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class EffectIdentityBody:
    """Typed semantic effect body; source occurrence facts are excluded."""

    action: str
    target: LegalAddress
    payload_digest: str
    anchor: LegalAddress | None
    insert_order: str
    destination: LegalAddress | None
    move_destination: LegalAddress | None
    applicability: tuple[tuple[str, tuple[str, ...]], ...]
    effective: str
    enacted: str
    expires: str
    expires_original: str
    commencement_source: str
    authority_layer: str
    legal_status: str
    branch_id: str
    scenario_id: str
    text_patch_digest: str
    text_split_digest: str
    range_migration_digest: str
    parameter_update_digest: str

    replay_authorized: ClassVar[bool] = False

    def __post_init__(
        self,
        _address_type: type[LegalAddress] = LegalAddress,
        _validate_address: Callable[[LegalAddress], LegalAddress] = (
            require_exact_legal_address_projection
        ),
    ) -> None:
        for name, value in (
            ("action", self.action),
            ("payload_digest", self.payload_digest),
            ("insert_order", self.insert_order),
            ("effective", self.effective),
            ("enacted", self.enacted),
            ("expires", self.expires),
            ("expires_original", self.expires_original),
            ("commencement_source", self.commencement_source),
            ("authority_layer", self.authority_layer),
            ("legal_status", self.legal_status),
            ("branch_id", self.branch_id),
            ("scenario_id", self.scenario_id),
            ("text_patch_digest", self.text_patch_digest),
            ("text_split_digest", self.text_split_digest),
            ("range_migration_digest", self.range_migration_digest),
            ("parameter_update_digest", self.parameter_update_digest),
        ):
            if type(value) is not str:
                raise TypeError(
                    f"{OPERATION_IDENTITY_PROJECTED_SCALAR_RULE_ID}: "
                    f"EffectIdentityBody.{name} must be an exact str"
                )
        for name, address in (
            ("target", self.target),
            ("anchor", self.anchor),
            ("destination", self.destination),
            ("move_destination", self.move_destination),
        ):
            if address is None and name != "target":
                continue
            if type(address) is not _address_type:
                raise TypeError(
                    f"{OPERATION_IDENTITY_PROJECTED_SCALAR_RULE_ID}: "
                    f"EffectIdentityBody.{name} must be exactly LegalAddress"
                )
            _validate_address(address)
        if type(self.applicability) is not tuple:
            raise TypeError(
                f"{OPERATION_IDENTITY_PROJECTED_SCALAR_RULE_ID}: "
                "EffectIdentityBody.applicability must be an exact tuple"
            )
        for index, row in enumerate(self.applicability):
            if type(row) is not tuple or len(row) != 2:
                raise TypeError(
                    f"{OPERATION_IDENTITY_PROJECTED_SCALAR_RULE_ID}: "
                    "EffectIdentityBody.applicability rows must be exact pairs"
                )
            dimension, includes = row
            if type(dimension) is not str or not dimension:
                raise TypeError(
                    f"{OPERATION_IDENTITY_PROJECTED_SCALAR_RULE_ID}: "
                    "EffectIdentityBody.applicability dimension must be a "
                    "non-empty exact str"
                )
            if type(includes) is not tuple or any(
                type(value) is not str or not value
                for value in includes
            ):
                raise TypeError(
                    f"{OPERATION_IDENTITY_PROJECTED_SCALAR_RULE_ID}: "
                    "EffectIdentityBody.applicability includes must contain "
                    f"exact strings, each non-empty, at row {index}"
                )
            if includes != tuple(sorted(set(includes))):
                raise ValueError(
                    "EffectIdentityBody.applicability includes must be sorted "
                    "and unique"
                )
        if self.applicability != tuple(sorted(self.applicability)):
            raise ValueError(
                "EffectIdentityBody.applicability rows must use Python "
                "string/tuple order"
            )

    def to_projection(
        self,
        _project_address: Callable[[LegalAddress], dict[str, JsonValue]] = (
            _address_projection
        ),
    ) -> dict[str, JsonValue]:
        projection: dict[str, JsonValue] = {
            "action": self.action,
            "target": _project_address(self.target),
            "payload_digest": self.payload_digest,
            "anchor": (
                _project_address(self.anchor)
                if self.anchor is not None
                else None
            ),
            "destination": (
                _project_address(self.destination)
                if self.destination is not None
                else None
            ),
            "move_destination": (
                _project_address(self.move_destination)
                if self.move_destination is not None
                else None
            ),
            "applicability": [
                {"dimension": dimension, "includes": list(includes)}
                for dimension, includes in self.applicability
            ],
            "effective": self.effective,
            "enacted": self.enacted,
            "expires": self.expires,
            "expires_original": self.expires_original,
            "commencement_source": self.commencement_source,
            "authority_layer": self.authority_layer,
            "legal_status": self.legal_status,
            "branch_id": self.branch_id,
            "scenario_id": self.scenario_id,
            "text_patch_digest": self.text_patch_digest,
            "text_split_digest": self.text_split_digest,
            "parameter_update_digest": self.parameter_update_digest,
        }
        # Preserve the v1 identity projection for operations that cannot carry
        # insertion placement; populated before/after values must nevertheless
        # distinguish otherwise-identical anchored INSERT effects.
        if self.insert_order:
            projection["insert_order"] = self.insert_order
        # Preserve the v1 identity projection for ordinary operations; a
        # populated range rider is committed explicitly so two otherwise equal
        # effects cannot collide.
        if self.range_migration_digest:
            projection["range_migration_digest"] = self.range_migration_digest
        return projection


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OccurrenceIdentityBody:
    """Typed source occurrence body bound to one semantic effect."""

    effect_id: str
    source_unit_id: str
    source_artifact_id: str
    source_span: tuple[int, int]
    source_quote_hash: str
    effective: str
    atomic_group_id: str
    predecessor: Mapping[str, JsonValue] | None
    derivation: ProvedOperationOccurrenceDerivation | None = None

    replay_authorized: ClassVar[bool] = False

    def __post_init__(
        self,
        _freeze_predecessor: Callable[
            [Mapping[str, JsonValue]], Mapping[str, JsonValue]
        ] = freeze_mapping,
        _derivation_type: type[ProvedOperationOccurrenceDerivation] = (
            ProvedOperationOccurrenceDerivation
        ),
    ) -> None:
        for name, value in (
            ("effect_id", self.effect_id),
            ("source_unit_id", self.source_unit_id),
            ("source_artifact_id", self.source_artifact_id),
            ("source_quote_hash", self.source_quote_hash),
            ("effective", self.effective),
            ("atomic_group_id", self.atomic_group_id),
        ):
            if type(value) is not str:
                raise TypeError(
                    f"{OPERATION_IDENTITY_PROJECTED_SCALAR_RULE_ID}: "
                    f"OccurrenceIdentityBody.{name} must be an exact str"
                )
        if type(self.source_span) is not tuple or len(self.source_span) != 2:
            raise TypeError(
                f"{OPERATION_IDENTITY_PROJECTED_SCALAR_RULE_ID}: "
                "OccurrenceIdentityBody.source_span must be an exact integer pair"
            )
        if any(type(offset) is not int for offset in self.source_span):
            raise TypeError(
                f"{OPERATION_IDENTITY_PROJECTED_SCALAR_RULE_ID}: "
                "OccurrenceIdentityBody.source_span must contain exact ints"
            )
        # Named freeze owner for the optional predecessor map: copy then seal
        # via freeze_mapping so callers cannot alias-mutate nested JsonValue.
        if self.predecessor is None:
            pass
        else:
            object.__setattr__(
                self,
                "predecessor",
                _freeze_predecessor(self.predecessor),
            )
        if self.derivation is not None and type(
            self.derivation
        ) is not _derivation_type:
            raise TypeError(
                "OccurrenceIdentityBody.derivation must be exactly "
                "ProvedOperationOccurrenceDerivation or None"
            )

    def to_projection(
        self,
        _project_derivation: Callable[
            [ProvedOperationOccurrenceDerivation | None],
            dict[str, JsonValue] | None,
        ] = _operation_occurrence_derivation_projection,
    ) -> dict[str, JsonValue]:
        projection: dict[str, JsonValue] = {
            "effect_id": self.effect_id,
            "source_unit_id": self.source_unit_id,
            "source_artifact_id": self.source_artifact_id,
            "source_span": [self.source_span[0], self.source_span[1]],
            "source_quote_hash": self.source_quote_hash,
            "effective": self.effective,
            "atomic_group_id": self.atomic_group_id,
            "predecessor": self.predecessor,
        }
        derivation = _project_derivation(self.derivation)
        # Keep every pre-existing occurrence id byte-identical.  The additive
        # key exists only for an actually derived operation occurrence.
        if derivation is not None:
            projection["derivation"] = derivation
        return projection


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegacyOperationIdentity:
    """Old identifiers retained solely as an explicit compatibility witness."""

    op_id: str
    sequence: int
    identity_role: Literal["compatibility_evidence"] = "compatibility_evidence"

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.op_id) is not str:
            raise TypeError("LegacyOperationIdentity.op_id must be an exact str")
        if type(self.sequence) is not int or isinstance(self.sequence, bool):
            raise TypeError("LegacyOperationIdentity.sequence must be an exact int")
        if self.identity_role != "compatibility_evidence":
            raise ValueError(
                "legacy operation ids may only be retained as compatibility evidence"
            )

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "op_id": self.op_id,
            "sequence": self.sequence,
            "identity_role": self.identity_role,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationIdentityCrosswalk:
    """One compatibility-only old-id to intrinsic-id crosswalk row.

    The row makes the CO1 migration evidence explicit without treating the
    legacy parser id or sequence as semantic identity.  An unresolved effect
    or occurrence remains represented by an empty/``None`` destination and its
    typed residual codes; no fallback destination is invented.
    """

    old_op_id: str
    old_sequence: int
    effect_id: str
    occurrence_id: str | None
    residual_codes: tuple[str, ...] = ()

    schema: ClassVar[str] = OPERATION_IDENTITY_CROSSWALK_SCHEMA
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.old_op_id) is not str:
            raise TypeError("OperationIdentityCrosswalk.old_op_id must be an exact str")
        if self.old_op_id and self.old_op_id != self.old_op_id.strip():
            raise ValueError(
                "OperationIdentityCrosswalk.old_op_id must be stripped text when present"
            )
        if type(self.old_sequence) is not int or isinstance(self.old_sequence, bool):
            raise TypeError(
                "OperationIdentityCrosswalk.old_sequence must be an exact int"
            )
        if type(self.effect_id) is not str:
            raise TypeError("OperationIdentityCrosswalk.effect_id must be an exact str")
        if self.occurrence_id is not None and type(self.occurrence_id) is not str:
            raise TypeError(
                "OperationIdentityCrosswalk.occurrence_id must be an exact str or None"
            )
        if type(self.residual_codes) is not tuple or any(
            type(code) is not str or not code.strip() for code in self.residual_codes
        ):
            raise TypeError(
                "OperationIdentityCrosswalk.residual_codes must be a tuple of non-empty strings"
            )
        if self.occurrence_id is not None and not self.effect_id:
            raise ValueError(
                "an occurrence identity cannot be present without an effect identity"
            )

    @classmethod
    def from_projection(
        cls,
        projection: OperationIdentityProjection,
    ) -> OperationIdentityCrosswalk:
        if type(projection) is not OperationIdentityProjection:
            raise TypeError(
                "projection must be exactly OperationIdentityProjection"
            )
        residual_codes = [str(item.code) for item in projection.residuals]
        if not projection.legacy.op_id:
            residual_codes.append("legacy_operation_id_missing")
        return cls(
            old_op_id=projection.legacy.op_id,
            old_sequence=projection.legacy.sequence,
            effect_id=projection.effect_id,
            occurrence_id=projection.occurrence_id,
            residual_codes=tuple(residual_codes),
        )

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "old_op_id": self.old_op_id,
            "old_sequence": self.old_sequence,
            "old_identity_role": "compatibility_evidence",
            "effect_id": self.effect_id,
            "occurrence_id": self.occurrence_id,
            "residual_codes": list(self.residual_codes),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationIdentityProjection:
    """Intrinsic effect/occurrence ids plus an old-id compatibility crosswalk."""

    effect_body: EffectIdentityBody
    effect_id: str
    occurrence_body: OccurrenceIdentityBody | None
    occurrence_id: str | None
    legacy: LegacyOperationIdentity
    residuals: tuple[OperationIdentityResidual, ...] = ()

    schema: ClassVar[str] = OPERATION_IDENTITY_SCHEMA
    replay_authorized: ClassVar[bool] = False

    def __post_init__(
        self,
        _effect_body_type: type[EffectIdentityBody] = EffectIdentityBody,
        _legacy_type: type[LegacyOperationIdentity] = LegacyOperationIdentity,
        _occurrence_body_type: type[OccurrenceIdentityBody] = (
            OccurrenceIdentityBody
        ),
        _residual_type: type[OperationIdentityResidual] = OperationIdentityResidual,
    ) -> None:
        if type(self.effect_body) is not _effect_body_type:
            raise TypeError("effect_body must be exactly EffectIdentityBody")
        if type(self.legacy) is not _legacy_type:
            raise TypeError("legacy must be exactly LegacyOperationIdentity")
        if type(self.effect_id) is not str:
            raise TypeError("effect_id must be an exact str")
        if (
            self.occurrence_body is not None
            and type(self.occurrence_body) is not _occurrence_body_type
        ):
            raise TypeError("occurrence_body must be OccurrenceIdentityBody or None")
        if self.occurrence_id is not None and type(self.occurrence_id) is not str:
            raise TypeError("occurrence_id must be an exact str or None")
        if (self.occurrence_body is None) != (self.occurrence_id is None):
            raise ValueError("occurrence body and occurrence id must resolve together")
        residuals = tuple(self.residuals)
        if not all(type(item) is _residual_type for item in residuals):
            raise TypeError("residuals must contain exact OperationIdentityResidual values")
        object.__setattr__(self, "residuals", residuals)

    def to_projection(
        self,
        _identity_schema: str = OPERATION_IDENTITY_SCHEMA,
        _project_effect: Callable[
            [EffectIdentityBody], dict[str, JsonValue]
        ] = EffectIdentityBody.to_projection,
        _project_occurrence: Callable[
            [OccurrenceIdentityBody], dict[str, JsonValue]
        ] = OccurrenceIdentityBody.to_projection,
        _project_legacy: Callable[
            [LegacyOperationIdentity], dict[str, JsonValue]
        ] = LegacyOperationIdentity.to_projection,
    ) -> dict[str, JsonValue]:
        return {
            "schema": _identity_schema,
            "effect_id": self.effect_id,
            "occurrence_id": self.occurrence_id,
            "effect_body": _project_effect(self.effect_body),
            "occurrence_body": (
                _project_occurrence(self.occurrence_body)
                if self.occurrence_body is not None
                else None
            ),
            "legacy": _project_legacy(self.legacy),
            "residuals": [
                {
                    "code": str(item.code),
                    "field": item.field,
                    "detail": item.detail,
                }
                for item in self.residuals
            ],
            "replay_authorized": False,
        }

    @property
    def legacy_crosswalk(self) -> OperationIdentityCrosswalk:
        """Return the explicit compatibility crosswalk for this projection."""

        return OperationIdentityCrosswalk.from_projection(self)


def _project_operation_identity(
    operation: LegalOperation,
    *,
    proved_derivation: ProvedOperationOccurrenceDerivation | None,
    derivation_residuals: tuple[OperationIdentityResidual, ...],
    _operation_type: type[LegalOperation] = LegalOperation,
    _digest_payload: Callable[
        [IRNode | None], tuple[str, tuple[OperationIdentityResidual, ...]]
    ] = _payload_digest,
    _digest_typed: Callable[..., tuple[str, tuple[OperationIdentityResidual, ...]]] = (
        _typed_digest
    ),
    _digest_projected_typed: Callable[
        ..., tuple[str, tuple[OperationIdentityResidual, ...]]
    ] = _projected_typed_digest,
    _project_text_patch: Callable[[TextPatchSpec], dict[str, JsonValue]] = (
        _text_patch_projection
    ),
    _project_text_split: Callable[[TextSplitSpec], dict[str, JsonValue]] = (
        _text_split_projection
    ),
    _project_range_migration: Callable[
        [RangeMigrationSpec], dict[str, JsonValue]
    ] = _range_migration_projection,
    _project_applicability: Callable[
        [tuple[ScopePredicate, ...]], tuple[tuple[str, tuple[str, ...]], ...]
    ] = _applicability_projection,
    _project_dependency: Callable[
        [TargetVersionDependency | None], dict[str, JsonValue] | None
    ] = _dependency_projection,
    _effect_body_type: type[EffectIdentityBody] = EffectIdentityBody,
    _occurrence_body_type: type[OccurrenceIdentityBody] = OccurrenceIdentityBody,
    _identity_type: type[OperationIdentityProjection] = OperationIdentityProjection,
    _legacy_type: type[LegacyOperationIdentity] = LegacyOperationIdentity,
    _residual_type: type[OperationIdentityResidual] = OperationIdentityResidual,
    _residual_codes: type[OperationIdentityResidualCode] = (
        OperationIdentityResidualCode
    ),
    _hash_domain: Callable[[str, JsonValue], str] = _domain_hash,
    _project_effect_body: Callable[
        [EffectIdentityBody], dict[str, JsonValue]
    ] = EffectIdentityBody.to_projection,
    _project_occurrence_body: Callable[
        [OccurrenceIdentityBody], dict[str, JsonValue]
    ] = OccurrenceIdentityBody.to_projection,
) -> OperationIdentityProjection:
    """Build an identity using only a derivation already proved by Core."""

    if type(operation) is not _operation_type:
        raise TypeError("operation must be exactly LegalOperation")

    residuals: list[OperationIdentityResidual] = []
    payload_digest, payload_residuals = _digest_payload(operation.payload)
    residuals.extend(payload_residuals)

    text_patch_digest = ""
    if operation.text_patch is not None:
        text_patch_digest, patch_residuals = _digest_projected_typed(
            "text_patch",
            operation.text_patch,
            field="text_patch",
            project=_project_text_patch,
            _digest=_digest_typed,
        )
        residuals.extend(patch_residuals)

    text_split_digest = ""
    if operation.text_split is not None:
        text_split_digest, split_residuals = _digest_projected_typed(
            "text_split",
            operation.text_split,
            field="text_split",
            project=_project_text_split,
            _digest=_digest_typed,
        )
        residuals.extend(split_residuals)

    range_migration_digest = ""
    if operation.range_migration is not None:
        range_migration_digest, migration_residuals = _digest_typed(
            "range_migration",
            _project_range_migration(operation.range_migration),
            field="range_migration",
        )
        residuals.extend(migration_residuals)

    parameter_update_digest = ""
    if operation.parameter_update is not None:
        parameter_update_digest, parameter_residuals = _digest_typed(
            "parameter_update",
            {
                "kind": operation.parameter_update.kind,
                "before_value": operation.parameter_update.before_value,
                "after_value": operation.parameter_update.after_value,
            },
            field="parameter_update",
        )
        residuals.extend(parameter_residuals)

    applicability = _project_applicability(operation.applicability)
    source = operation.source
    effect_body = _effect_body_type(
        action=operation.action.value,
        target=operation.target,
        payload_digest=payload_digest,
        anchor=operation.anchor,
        insert_order=(
            operation.insert_order.value if operation.insert_order is not None else ""
        ),
        destination=operation.destination,
        move_destination=operation.move_destination,
        applicability=applicability,
        effective=source.effective if source is not None else "",
        enacted=source.enacted if source is not None else "",
        expires=source.expires if source is not None else "",
        expires_original=source.expires_original if source is not None else "",
        commencement_source=source.commencement_source if source is not None else "",
        authority_layer=source.authority_layer if source is not None else "",
        legal_status=source.legal_status if source is not None else "",
        branch_id=source.branch_id if source is not None else "",
        scenario_id=source.scenario_id if source is not None else "",
        text_patch_digest=text_patch_digest,
        text_split_digest=text_split_digest,
        range_migration_digest=range_migration_digest,
        parameter_update_digest=parameter_update_digest,
    )
    effect_id = ""
    if not residuals:
        effect_id = _hash_domain("effect", _project_effect_body(effect_body))

    occurrence_body: OccurrenceIdentityBody | None = None
    occurrence_id: str | None = None
    occurrence_residuals: list[OperationIdentityResidual] = []
    if not effect_id:
        occurrence_residuals.append(
            _residual_type(
                code=_residual_codes.EFFECT_ID_MISSING,
                field="effect_id",
                detail="effect identity is unresolved, so occurrence identity remains unresolved",
            )
        )
    if source is None:
        occurrence_residuals.append(
            _residual_type(
                code=_residual_codes.SOURCE_UNIT_MISSING,
                field="source.statute_id",
                detail="operation has no source carrier; no source-unit identity is inferred",
            )
        )
        occurrence_residuals.append(
            _residual_type(
                code=_residual_codes.EFFECT_MOMENT_MISSING,
                field="source.effective",
                detail="operation has no source effective moment; no default date is inferred",
            )
        )
        occurrence_residuals.append(
            _residual_type(
                code=_residual_codes.SOURCE_ANCHOR_MISSING,
                field="source.source_anchor",
                detail="operation has no exact source anchor; raw text and sequence are not fallbacks",
            )
        )
    else:
        if not source.statute_id.strip():
            occurrence_residuals.append(
                _residual_type(
                    code=_residual_codes.SOURCE_UNIT_MISSING,
                    field="source.statute_id",
                    detail="source statute id is blank; no source-unit identity is inferred",
                )
            )
        if not source.effective.strip():
            occurrence_residuals.append(
                _residual_type(
                    code=_residual_codes.EFFECT_MOMENT_MISSING,
                    field="source.effective",
                    detail="source effective moment is blank; no date is inferred from raw text",
                )
            )
        anchor = source.source_anchor
        if anchor is None:
            occurrence_residuals.append(
                _residual_type(
                    code=_residual_codes.SOURCE_ANCHOR_MISSING,
                    field="source.source_anchor",
                    detail="exact source anchor is unavailable; raw text and sequence are not fallbacks",
                )
            )
        if not occurrence_residuals:
            if anchor is None:
                raise ValueError(
                    "operation occurrence identity unexpectedly lacks source anchor"
                )
            occurrence_body = _occurrence_body_type(
                effect_id=effect_id,
                source_unit_id=source.statute_id,
                source_artifact_id=anchor.source_artifact_id,
                source_span=(anchor.byte_offset, anchor.byte_offset + anchor.byte_len),
                source_quote_hash=anchor.quote_hash,
                effective=source.effective,
                atomic_group_id=operation.group_id or "",
                predecessor=_project_dependency(operation.target_version_dependency),
                derivation=proved_derivation,
            )
            occurrence_id = _hash_domain(
                "occurrence",
                _project_occurrence_body(occurrence_body),
            )

    residuals.extend(occurrence_residuals)
    residuals.extend(derivation_residuals)
    return _identity_type(
        effect_body=effect_body,
        effect_id=effect_id,
        occurrence_body=occurrence_body,
        occurrence_id=occurrence_id,
        legacy=_legacy_type(
            op_id=operation.op_id,
            sequence=operation.sequence,
        ),
        residuals=tuple(residuals),
    )


def project_operation_identity(operation: LegalOperation) -> OperationIdentityProjection:
    """Build an unridered intrinsic identity for one isolated operation.

    A derivation proposal cannot be proved without the declared operation
    population of the same compile.  The proposal therefore stays out of this
    occurrence preimage and is preserved as a typed residual.  Use
    :func:`project_operation_identity_population` at producer-admission
    boundaries where an exact population is available.
    """

    if type(operation) is not LegalOperation:
        raise TypeError("operation must be exactly LegalOperation")
    proposal = operation.producer_occurrence_derivation
    residuals = (
        (
            OperationIdentityResidual(
                code=(
                    OperationIdentityResidualCode.DERIVATION_PROOF_REQUIRES_POPULATION
                ),
                field="producer_occurrence_derivation",
                detail=(
                    "a derivation proposal requires the same-compile parent "
                    "population proof before it may distinguish occurrences"
                ),
            ),
        )
        if proposal is not None
        else ()
    )
    return _project_operation_identity(
        operation,
        proved_derivation=None,
        derivation_residuals=residuals,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _OperationOccurrenceJoinFacts:
    """Closed source cohort used to join a child to its causal parent."""

    source_unit_id: str
    effective: str
    atomic_group_id: str
    source_artifact_id: str | None
    source_span: tuple[int, int] | None
    source_quote_hash: str | None
    authority_layer: str
    legal_status: str
    branch_id: str
    scenario_id: str

    def __post_init__(self) -> None:
        for name, value in (
            ("source_unit_id", self.source_unit_id),
            ("effective", self.effective),
            ("atomic_group_id", self.atomic_group_id),
            ("authority_layer", self.authority_layer),
            ("legal_status", self.legal_status),
            ("branch_id", self.branch_id),
            ("scenario_id", self.scenario_id),
        ):
            if type(value) is not str:
                raise TypeError(
                    f"{OPERATION_IDENTITY_PROJECTED_SCALAR_RULE_ID}: "
                    f"_OperationOccurrenceJoinFacts.{name} must be an exact str"
                )
        for name, value in (
            ("source_artifact_id", self.source_artifact_id),
            ("source_quote_hash", self.source_quote_hash),
        ):
            if value is not None and type(value) is not str:
                raise TypeError(
                    f"{OPERATION_IDENTITY_PROJECTED_SCALAR_RULE_ID}: "
                    f"_OperationOccurrenceJoinFacts.{name} must be an exact str or None"
                )
        if self.source_span is not None and (
            type(self.source_span) is not tuple
            or len(self.source_span) != 2
            or any(type(offset) is not int for offset in self.source_span)
        ):
            raise TypeError(
                f"{OPERATION_IDENTITY_PROJECTED_SCALAR_RULE_ID}: "
                "_OperationOccurrenceJoinFacts.source_span must be an exact "
                "integer pair or None"
            )


def _operation_occurrence_join_facts(
    operation: LegalOperation,
) -> _OperationOccurrenceJoinFacts | None:
    source = operation.source
    if (
        source is None
        or not source.statute_id.strip()
        or not source.effective.strip()
    ):
        return None
    anchor = source.source_anchor
    return _OperationOccurrenceJoinFacts(
        source_unit_id=source.statute_id,
        effective=source.effective,
        atomic_group_id=operation.group_id or "",
        source_artifact_id=(
            anchor.source_artifact_id if anchor is not None else None
        ),
        source_span=(
            (anchor.byte_offset, anchor.byte_offset + anchor.byte_len)
            if anchor is not None
            else None
        ),
        source_quote_hash=anchor.quote_hash if anchor is not None else None,
        authority_layer=source.authority_layer,
        legal_status=source.legal_status,
        branch_id=source.branch_id,
        scenario_id=source.scenario_id,
    )


def _operation_occurrence_join_facts_projection(
    facts: _OperationOccurrenceJoinFacts | None,
    _facts_type: type[_OperationOccurrenceJoinFacts] = _OperationOccurrenceJoinFacts,
) -> JsonValue:
    if facts is None:
        return None
    if type(facts) is not _facts_type:
        raise TypeError("operation occurrence join facts must be exact")
    return {
        "source_unit_id": facts.source_unit_id,
        "effective": facts.effective,
        "atomic_group_id": facts.atomic_group_id,
        "source_artifact_id": facts.source_artifact_id,
        "source_span": (
            [facts.source_span[0], facts.source_span[1]]
            if facts.source_span is not None
            else None
        ),
        "source_quote_hash": facts.source_quote_hash,
        "authority_layer": facts.authority_layer,
        "legal_status": facts.legal_status,
        "branch_id": facts.branch_id,
        "scenario_id": facts.scenario_id,
    }


def _same_operation_occurrence_join_facts(
    left: _OperationOccurrenceJoinFacts | None,
    right: _OperationOccurrenceJoinFacts | None,
    _project_facts: Callable[[_OperationOccurrenceJoinFacts | None], JsonValue] = (
        _operation_occurrence_join_facts_projection
    ),
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> bool:
    """Compare source cohorts by the canonical facts admitted into proof."""

    return _canonical_bytes(_project_facts(left)) == _canonical_bytes(
        _project_facts(right)
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationOccurrenceDerivationProof:
    """Proof that one proposal names one admitted same-compile parent.

    Coordinates and proposal fields are evidence-account facts.  The child
    identity receives only :meth:`proved_derivation`, whose parent root is
    validated against the final admitted population row.
    """

    proposal: OperationOccurrenceDerivation
    child_operation: LegalOperation
    parent_operation: LegalOperation
    child_occurrence_coordinate: int
    parent_occurrence_coordinate: int
    parent_effect_id: str
    parent_occurrence_id: str | None
    parent_admitted_occurrence_root: str

    rule_id: ClassVar[str] = (
        "core.operation_occurrence_derivation.exact_parent_join.v1"
    )
    replay_authorized: ClassVar[bool] = False

    def __post_init__(
        self,
        _same_address: Callable[[LegalAddress, LegalAddress], bool] = (
            _same_operation_identity_address
        ),
        _project_identity: Callable[..., OperationIdentityProjection] = (
            _project_operation_identity
        ),
        _join_facts: Callable[
            [LegalOperation], _OperationOccurrenceJoinFacts | None
        ] = _operation_occurrence_join_facts,
        _same_join_facts: Callable[
            [
                _OperationOccurrenceJoinFacts | None,
                _OperationOccurrenceJoinFacts | None,
            ],
            bool,
        ] = _same_operation_occurrence_join_facts,
    ) -> None:
        if type(self.proposal) is not OperationOccurrenceDerivation:
            raise TypeError("proposal must be exactly OperationOccurrenceDerivation")
        if type(self.child_operation) is not LegalOperation:
            raise TypeError("child_operation must be exactly LegalOperation")
        if type(self.parent_operation) is not LegalOperation:
            raise TypeError("parent_operation must be exactly LegalOperation")
        if self.child_operation.producer_occurrence_derivation is not self.proposal:
            raise ValueError("proof proposal must be the exact child proposal")
        for name, coordinate in (
            ("child_occurrence_coordinate", self.child_occurrence_coordinate),
            ("parent_occurrence_coordinate", self.parent_occurrence_coordinate),
        ):
            if type(coordinate) is not int or coordinate < 0:
                raise TypeError(f"{name} must be a non-negative exact int")
        if self.child_occurrence_coordinate == self.parent_occurrence_coordinate:
            raise ValueError("a derivation child cannot be its own parent occurrence")
        if self.parent_operation.action is not self.proposal.parent_action:
            raise ValueError("proved parent action does not match the proposal")
        if not _same_address(
            self.parent_operation.target,
            self.proposal.parent_target,
        ):
            raise ValueError("proved parent target does not match the proposal")
        parent_identity = _project_identity(
            self.parent_operation,
            proved_derivation=None,
            derivation_residuals=(),
        )
        if (
            not parent_identity.effect_id
            or parent_identity.effect_id != self.proposal.parent_effect_id
            or self.parent_effect_id != parent_identity.effect_id
        ):
            raise ValueError(
                "proved parent effect id does not recompute from the canonical parent"
            )
        if self.parent_occurrence_id is not None:
            if type(self.parent_occurrence_id) is not str:
                raise TypeError("parent_occurrence_id must be an exact str or None")
            occurrence_digest = self.parent_occurrence_id.removeprefix("sha256:")
            if (
                not self.parent_occurrence_id.startswith("sha256:")
                or len(occurrence_digest) != 64
                or any(
                    char not in "0123456789abcdef"
                    for char in occurrence_digest
                )
            ):
                raise ValueError(
                    "parent_occurrence_id must be a lowercase sha256 root"
                )
        if type(self.parent_admitted_occurrence_root) is not str:
            raise TypeError(
                "parent_admitted_occurrence_root must be an exact str"
            )
        admitted_digest = self.parent_admitted_occurrence_root.removeprefix(
            "sha256:"
        )
        if (
            not self.parent_admitted_occurrence_root.startswith("sha256:")
            or len(admitted_digest) != 64
            or any(char not in "0123456789abcdef" for char in admitted_digest)
        ):
            raise ValueError(
                "parent_admitted_occurrence_root must be a lowercase sha256 root"
            )
        child_facts = _join_facts(self.child_operation)
        parent_facts = _join_facts(self.parent_operation)
        if child_facts is None or not _same_join_facts(
            child_facts,
            parent_facts,
        ):
            raise ValueError(
                "derivation child is not joined to the parent source cohort"
            )

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "proposal": {
                "rule_id": self.proposal.rule_id,
                "parent_effect_id": self.proposal.parent_effect_id,
                "parent_action": self.proposal.parent_action.value,
                "parent_target": _address_projection(
                    self.proposal.parent_target
                ),
            },
            "child_occurrence_coordinate": self.child_occurrence_coordinate,
            "parent_occurrence_coordinate": self.parent_occurrence_coordinate,
            "parent_effect_id": self.parent_effect_id,
            "parent_occurrence_id": self.parent_occurrence_id,
            "parent_admitted_occurrence_root": (
                self.parent_admitted_occurrence_root
            ),
        }

    def proved_derivation(self) -> ProvedOperationOccurrenceDerivation:
        """Return the small identity rider admitted by this exact proof."""

        return ProvedOperationOccurrenceDerivation(
            relation_kind=(
                OperationOccurrenceRelationKind.DERIVED_FROM_ADMITTED_PARENT
            ),
            parent_admitted_occurrence_root=(
                self.parent_admitted_occurrence_root
            ),
        )


def _same_proved_operation_derivation(
    left: ProvedOperationOccurrenceDerivation | None,
    right: ProvedOperationOccurrenceDerivation | None,
    _project_derivation: Callable[
        [ProvedOperationOccurrenceDerivation | None],
        dict[str, JsonValue] | None,
    ] = _operation_occurrence_derivation_projection,
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> bool:
    """Compare derivations by the canonical projection identity commits."""

    return _canonical_bytes(_project_derivation(left)) == _canonical_bytes(
        _project_derivation(right)
    )


def _operation_producer_occurrence_preimage(
    operation: LegalOperation,
    identity: OperationIdentityProjection,
    proved_derivation: ProvedOperationOccurrenceDerivation | None,
    _operation_type: type[LegalOperation] = LegalOperation,
    _identity_type: type[OperationIdentityProjection] = OperationIdentityProjection,
    _derivation_type: type[ProvedOperationOccurrenceDerivation] = (
        ProvedOperationOccurrenceDerivation
    ),
    _project_dependency: Callable[
        [TargetVersionDependency | None], dict[str, JsonValue] | None
    ] = _dependency_projection,
    _project_derivation: Callable[
        [ProvedOperationOccurrenceDerivation | None],
        dict[str, JsonValue] | None,
    ] = _operation_occurrence_derivation_projection,
    _same_derivation: Callable[
        [
            ProvedOperationOccurrenceDerivation | None,
            ProvedOperationOccurrenceDerivation | None,
        ],
        bool,
    ] = _same_proved_operation_derivation,
    _project_occurrence_body: Callable[
        [OccurrenceIdentityBody], dict[str, JsonValue]
    ] = OccurrenceIdentityBody.to_projection,
    _project_effect_body: Callable[
        [EffectIdentityBody], dict[str, JsonValue]
    ] = EffectIdentityBody.to_projection,
) -> dict[str, JsonValue]:
    """Project one producer occurrence without legacy enumeration facts."""

    if type(operation) is not _operation_type:
        raise TypeError("operation must be exactly LegalOperation")
    if type(identity) is not _identity_type:
        raise TypeError("identity must be exactly OperationIdentityProjection")
    if proved_derivation is not None and type(
        proved_derivation
    ) is not _derivation_type:
        raise TypeError(
            "proved_derivation must be exactly "
            "ProvedOperationOccurrenceDerivation or None"
        )
    occurrence_body = identity.occurrence_body
    if occurrence_body is not None:
        if not _same_derivation(
            occurrence_body.derivation,
            proved_derivation,
        ):
            raise ValueError(
                "resolved occurrence identity does not retain the proved derivation"
            )
        return _project_occurrence_body(occurrence_body)

    source = operation.source
    source_anchor = source.source_anchor if source is not None else None
    projection: dict[str, JsonValue] = {
        "effect_id": identity.effect_id,
        "source_unit_id": source.statute_id if source is not None else "",
        "source_artifact_id": (
            source_anchor.source_artifact_id
            if source_anchor is not None
            else ""
        ),
        "source_span": (
            [
                source_anchor.byte_offset,
                source_anchor.byte_offset + source_anchor.byte_len,
            ]
            if source_anchor is not None
            else None
        ),
        "source_quote_hash": (
            source_anchor.quote_hash if source_anchor is not None else ""
        ),
        "effective": source.effective if source is not None else "",
        "atomic_group_id": operation.group_id or "",
        "predecessor": _project_dependency(
            operation.target_version_dependency
        ),
    }
    if not identity.effect_id:
        # An unresolved effect id cannot commit the failed canonical bytes,
        # but the already-typed effect facts remain intrinsic and exactly
        # recomputable from the LegalOperation.  Retain those facts so two
        # known-distinct malformed effects cannot false-merge merely because
        # their diagnostic codes stay on the evidence account.
        projection["effect_body"] = _project_effect_body(identity.effect_body)
    derivation_projection = _project_derivation(proved_derivation)
    if derivation_projection is not None:
        projection["derivation"] = derivation_projection
    return projection


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationProducerIdentityProjection:
    """Frozen producer projection and the exact root admission consumes."""

    effect_id: str
    occurrence_id: str | None
    occurrence_preimage: Mapping[str, JsonValue]
    residual_codes: tuple[str, ...]
    producer_occurrence_root: str = field(
        init=False,
        repr=False,
        hash=False,
    )

    identity_schema: ClassVar[str] = OPERATION_IDENTITY_SCHEMA

    def __post_init__(
        self,
        _mapping_type: type[Mapping[str, JsonValue]] = Mapping,
        _freeze_projection: Callable[
            [Mapping[str, JsonValue]], Mapping[str, JsonValue]
        ] = freeze_mapping,
        _semantic_hash: Callable[[JsonValue], str] = semantic_hash,
        _producer_schema: str = OPERATION_PRODUCER_OCCURRENCE_SCHEMA,
        _identity_schema: str = OPERATION_IDENTITY_SCHEMA,
    ) -> None:
        if type(self.effect_id) is not str:
            raise TypeError("effect_id must be an exact str")
        if self.occurrence_id is not None and type(self.occurrence_id) is not str:
            raise TypeError("occurrence_id must be an exact str or None")
        if not isinstance(self.occurrence_preimage, _mapping_type):
            raise TypeError("occurrence_preimage must be a JSON mapping")
        object.__setattr__(
            self,
            "occurrence_preimage",
            _freeze_projection(self.occurrence_preimage),
        )
        if type(self.residual_codes) is not tuple or any(
            type(code) is not str or not code.strip()
            for code in self.residual_codes
        ):
            raise TypeError(
                "residual_codes must be a tuple of non-empty exact strings"
            )
        if self.residual_codes != tuple(sorted(self.residual_codes)):
            raise ValueError("residual_codes must be in canonical sorted order")
        object.__setattr__(
            self,
            "producer_occurrence_root",
            _semantic_hash(
                {
                    "schema": _producer_schema,
                    "identity": {
                        "identity_schema": _identity_schema,
                        "effect_id": self.effect_id,
                        "occurrence_id": self.occurrence_id,
                        "occurrence_preimage": self.occurrence_preimage,
                        "residual_codes": list(self.residual_codes),
                    },
                }
            ),
        )

    def to_projection(
        self,
        _identity_schema: str = OPERATION_IDENTITY_SCHEMA,
    ) -> dict[str, JsonValue]:
        return {
            "identity_schema": _identity_schema,
            "effect_id": self.effect_id,
            "occurrence_id": self.occurrence_id,
            "occurrence_preimage": self.occurrence_preimage,
            "residual_codes": list(self.residual_codes),
        }


def _build_operation_producer_identity_projection(
    operation: LegalOperation,
    identity: OperationIdentityProjection,
    proved_derivation: ProvedOperationOccurrenceDerivation | None,
) -> OperationProducerIdentityProjection:
    source = operation.source
    source_anchor = source.source_anchor if source is not None else None
    intrinsic_residual_codes: list[str] = []
    if not identity.effect_id:
        intrinsic_residual_codes.append(
            str(OperationIdentityResidualCode.EFFECT_ID_MISSING)
        )
    if source is None or not source.statute_id.strip():
        intrinsic_residual_codes.append(
            str(OperationIdentityResidualCode.SOURCE_UNIT_MISSING)
        )
    if source is None or not source.effective.strip():
        intrinsic_residual_codes.append(
            str(OperationIdentityResidualCode.EFFECT_MOMENT_MISSING)
        )
    if source_anchor is None:
        intrinsic_residual_codes.append(
            str(OperationIdentityResidualCode.SOURCE_ANCHOR_MISSING)
        )
    return OperationProducerIdentityProjection(
        effect_id=identity.effect_id,
        occurrence_id=identity.occurrence_id,
        occurrence_preimage=_operation_producer_occurrence_preimage(
            operation,
            identity,
            proved_derivation,
        ),
        # These codes add no producer distinction: each recomputes from the
        # intrinsic empty/present values already committed above.  Effect
        # canonicalization diagnostics and derivation proposal/proof failures
        # remain on the identity/evidence account and never enter this root.
        residual_codes=tuple(sorted(intrinsic_residual_codes)),
    )


def _recompute_operation_producer_identity_from_primitives(
    operation: LegalOperation,
    proved_derivation: ProvedOperationOccurrenceDerivation | None,
    derivation_residuals: tuple[OperationIdentityResidual, ...],
    _project_identity: Callable[..., OperationIdentityProjection] = (
        _project_operation_identity
    ),
    _project_preimage: Callable[
        [
            LegalOperation,
            OperationIdentityProjection,
            ProvedOperationOccurrenceDerivation | None,
        ],
        dict[str, JsonValue],
    ] = _operation_producer_occurrence_preimage,
    _producer_type: type[OperationProducerIdentityProjection] = (
        OperationProducerIdentityProjection
    ),
    _residual_codes: type[OperationIdentityResidualCode] = (
        OperationIdentityResidualCode
    ),
) -> tuple[OperationIdentityProjection, OperationProducerIdentityProjection]:
    """Rederive one complete producer projection through captured owners."""

    identity = _project_identity(
        operation,
        proved_derivation=proved_derivation,
        derivation_residuals=derivation_residuals,
    )
    source = operation.source
    source_anchor = source.source_anchor if source is not None else None
    residual_codes: list[str] = []
    if not identity.effect_id:
        residual_codes.append(str(_residual_codes.EFFECT_ID_MISSING))
    if source is None or not source.statute_id.strip():
        residual_codes.append(str(_residual_codes.SOURCE_UNIT_MISSING))
    if source is None or not source.effective.strip():
        residual_codes.append(str(_residual_codes.EFFECT_MOMENT_MISSING))
    if source_anchor is None:
        residual_codes.append(str(_residual_codes.SOURCE_ANCHOR_MISSING))
    producer_identity = _producer_type(
        effect_id=identity.effect_id,
        occurrence_id=identity.occurrence_id,
        occurrence_preimage=_project_preimage(
            operation,
            identity,
            proved_derivation,
        ),
        residual_codes=tuple(sorted(residual_codes)),
    )
    return identity, producer_identity


def _operation_producer_identity_body(
    operation: LegalOperation,
    identity: OperationIdentityProjection,
    proved_derivation: ProvedOperationOccurrenceDerivation | None,
) -> dict[str, JsonValue]:
    return _build_operation_producer_identity_projection(
        operation,
        identity,
        proved_derivation,
    ).to_projection()


def _same_operation_identity_projection(
    left: OperationIdentityProjection,
    right: OperationIdentityProjection,
    _identity_type: type[OperationIdentityProjection] = (
        OperationIdentityProjection
    ),
    _project_identity: Callable[
        [OperationIdentityProjection], dict[str, JsonValue]
    ] = OperationIdentityProjection.to_projection,
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> bool:
    """Compare complete operation identities by their canonical projection."""

    if type(left) is not _identity_type or type(right) is not _identity_type:
        raise TypeError("operation identity comparison requires exact carriers")
    return _canonical_bytes(_project_identity(left)) == _canonical_bytes(
        _project_identity(right)
    )


def _same_operation_producer_identity(
    left: OperationProducerIdentityProjection,
    right: OperationProducerIdentityProjection,
    _producer_type: type[OperationProducerIdentityProjection] = (
        OperationProducerIdentityProjection
    ),
    _project_producer: Callable[
        [OperationProducerIdentityProjection], dict[str, JsonValue]
    ] = OperationProducerIdentityProjection.to_projection,
    _canonical_bytes: Callable[[JsonValue], bytes] = canonical_json_bytes,
) -> bool:
    """Compare producer identity by committed projection and derived root."""

    if type(left) is not _producer_type or type(right) is not _producer_type:
        raise TypeError("producer identity comparison requires exact carriers")
    return (
        left.producer_occurrence_root == right.producer_occurrence_root
        and _canonical_bytes(_project_producer(left))
        == _canonical_bytes(_project_producer(right))
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationIdentityPopulationRow:
    """One exact population member and its proof-bounded identity result."""

    occurrence_coordinate: int
    operation: LegalOperation
    identity: OperationIdentityProjection
    producer_identity: OperationProducerIdentityProjection
    derivation_proof: OperationOccurrenceDerivationProof | None = None
    derivation_residuals: tuple[OperationIdentityResidual, ...] = ()

    def __post_init__(
        self,
        _recompute_identity_pair: Callable[
            [
                LegalOperation,
                ProvedOperationOccurrenceDerivation | None,
                tuple[OperationIdentityResidual, ...],
            ],
            tuple[
                OperationIdentityProjection,
                OperationProducerIdentityProjection,
            ],
        ] = _recompute_operation_producer_identity_from_primitives,
        _operation_type: type[LegalOperation] = LegalOperation,
        _identity_type: type[OperationIdentityProjection] = (
            OperationIdentityProjection
        ),
        _producer_identity_type: type[OperationProducerIdentityProjection] = (
            OperationProducerIdentityProjection
        ),
        _proof_type: type[OperationOccurrenceDerivationProof] = (
            OperationOccurrenceDerivationProof
        ),
        _residual_type: type[OperationIdentityResidual] = (
            OperationIdentityResidual
        ),
        _proved_derivation_type: type[ProvedOperationOccurrenceDerivation] = (
            ProvedOperationOccurrenceDerivation
        ),
        _derived_relation_kind: OperationOccurrenceRelationKind = (
            OperationOccurrenceRelationKind.DERIVED_FROM_ADMITTED_PARENT
        ),
        _same_identity: Callable[
            [OperationIdentityProjection, OperationIdentityProjection], bool
        ] = _same_operation_identity_projection,
        _same_producer_identity: Callable[
            [
                OperationProducerIdentityProjection,
                OperationProducerIdentityProjection,
            ],
            bool,
        ] = _same_operation_producer_identity,
    ) -> None:
        if type(self.occurrence_coordinate) is not int or self.occurrence_coordinate < 0:
            raise TypeError("occurrence_coordinate must be a non-negative exact int")
        if type(self.operation) is not _operation_type:
            raise TypeError("operation must be exactly LegalOperation")
        if type(self.identity) is not _identity_type:
            raise TypeError("identity must be exactly OperationIdentityProjection")
        if type(self.producer_identity) is not _producer_identity_type:
            raise TypeError(
                "producer_identity must be exactly "
                "OperationProducerIdentityProjection"
            )
        if self.derivation_proof is not None and type(
            self.derivation_proof
        ) is not _proof_type:
            raise TypeError(
                "derivation_proof must be exactly OperationOccurrenceDerivationProof or None"
            )
        if type(self.derivation_residuals) is not tuple or any(
            type(residual) is not _residual_type
            for residual in self.derivation_residuals
        ):
            raise TypeError(
                "derivation_residuals must contain exact OperationIdentityResidual values"
            )
        if self.derivation_proof is not None:
            if self.derivation_residuals:
                raise ValueError("a proved derivation cannot also carry proof residuals")
            if (
                self.derivation_proof.child_operation is not self.operation
                or self.derivation_proof.child_occurrence_coordinate
                != self.occurrence_coordinate
            ):
                raise ValueError("derivation proof does not bind this exact row")
        proposal = self.operation.producer_occurrence_derivation
        if proposal is None and (
            self.derivation_proof is not None or self.derivation_residuals
        ):
            raise ValueError("an operation without a proposal cannot carry rider proof state")
        if proposal is not None and (
            (self.derivation_proof is None) == (not self.derivation_residuals)
        ):
            raise ValueError(
                "a derivation proposal requires exactly one of proof or residuals"
            )
        for residual in self.derivation_residuals:
            if residual not in self.identity.residuals:
                raise ValueError("identity must retain every derivation proof residual")
        proved_derivation = None
        if self.derivation_proof is not None:
            proved_derivation = _proved_derivation_type(
                relation_kind=_derived_relation_kind,
                parent_admitted_occurrence_root=(
                    self.derivation_proof.parent_admitted_occurrence_root
                ),
            )
        expected_identity, expected_producer_identity = _recompute_identity_pair(
            self.operation,
            proved_derivation,
            self.derivation_residuals,
        )
        if not _same_identity(self.identity, expected_identity):
            raise ValueError(
                "identity does not recompute from the exact operation row"
            )
        if not _same_producer_identity(
            self.producer_identity,
            expected_producer_identity,
        ):
            raise ValueError(
                "producer_identity does not recompute from the admitted row"
            )


def project_operation_producer_identity(
    row: OperationIdentityPopulationRow,
) -> dict[str, JsonValue]:
    """Project the proof-bounded identity consumed by producer admission."""

    if type(row) is not OperationIdentityPopulationRow:
        raise TypeError("row must be exactly OperationIdentityPopulationRow")
    return row.producer_identity.to_projection()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationIdentityPopulationProjection:
    """Total same-compile identity account and derivation proof boundary."""

    input_operations: tuple[LegalOperation, ...]
    rows: tuple[OperationIdentityPopulationRow, ...]
    account_root: str = field(init=False, repr=False, compare=False, hash=False)

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.input_operations) is not tuple or any(
            type(operation) is not LegalOperation for operation in self.input_operations
        ):
            raise TypeError("input_operations must contain exact LegalOperation values")
        if type(self.rows) is not tuple or any(
            type(row) is not OperationIdentityPopulationRow for row in self.rows
        ):
            raise TypeError("rows must contain exact OperationIdentityPopulationRow values")
        if len(self.rows) != len(self.input_operations):
            raise ValueError("identity rows must account for every input operation")
        proof_parent_by_child: dict[int, int] = {}
        for coordinate, (operation, row) in enumerate(
            zip(self.input_operations, self.rows, strict=True)
        ):
            if row.occurrence_coordinate != coordinate or row.operation is not operation:
                raise ValueError(
                    "identity rows must preserve the exact input object population"
                )
            proof = row.derivation_proof
            if proof is None:
                continue
            parent_coordinate = proof.parent_occurrence_coordinate
            if parent_coordinate >= len(self.input_operations):
                raise ValueError("proved parent coordinate is outside the input population")
            if self.input_operations[parent_coordinate] is not proof.parent_operation:
                raise ValueError("proof parent is not the exact declared input member")
            parent_row = self.rows[parent_coordinate]
            if (
                parent_row.operation.producer_occurrence_derivation is not None
                and parent_row.derivation_proof is None
            ):
                raise ValueError(
                    "a derivation proof cannot bind an unresolved derived parent"
                )
            if proof.parent_effect_id != parent_row.identity.effect_id:
                raise ValueError(
                    "proof parent effect does not match the admitted parent row"
                )
            if proof.parent_occurrence_id != parent_row.identity.occurrence_id:
                raise ValueError(
                    "proof parent occurrence id does not match the admitted parent row"
                )
            if (
                proof.parent_admitted_occurrence_root
                != parent_row.producer_identity.producer_occurrence_root
            ):
                raise ValueError(
                    "proof parent root does not match the admitted parent row"
                )
            proof_parent_by_child[coordinate] = parent_coordinate
        for start in proof_parent_by_child:
            visited: set[int] = set()
            coordinate = start
            while coordinate in proof_parent_by_child:
                if coordinate in visited:
                    raise ValueError("proved derivation graph must be acyclic")
                visited.add(coordinate)
                coordinate = proof_parent_by_child[coordinate]
        object.__setattr__(
            self,
            "account_root",
            semantic_hash(
                {
                    "schema": "lawvm.operation_identity_population.observation.v1",
                    "rows": [
                        {
                            "occurrence_coordinate": row.occurrence_coordinate,
                            "effect_id": row.identity.effect_id,
                            "occurrence_id": row.identity.occurrence_id,
                            "producer_occurrence_root": (
                                row.producer_identity.producer_occurrence_root
                            ),
                            "derivation_proof": (
                                row.derivation_proof.to_projection()
                                if row.derivation_proof is not None
                                else None
                            ),
                            "derivation_residual_codes": [
                                str(residual.code)
                                for residual in row.derivation_residuals
                            ],
                        }
                        for row in self.rows
                    ],
                }
            ),
        )

    def row_at(self, occurrence_coordinate: int) -> OperationIdentityPopulationRow:
        if type(occurrence_coordinate) is not int:
            raise TypeError("occurrence_coordinate must be an exact int")
        if occurrence_coordinate < 0 or occurrence_coordinate >= len(self.rows):
            raise ValueError("occurrence_coordinate is outside the identity population")
        return self.rows[occurrence_coordinate]

    def identity_at(self, occurrence_coordinate: int) -> OperationIdentityProjection:
        return self.row_at(occurrence_coordinate).identity


def _derivation_residual(
    *,
    code: OperationIdentityResidualCode,
    detail: str,
) -> tuple[OperationIdentityResidual, ...]:
    return (
        OperationIdentityResidual(
            code=code,
            field="producer_occurrence_derivation",
            detail=detail,
        ),
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ResolvedDerivationParent:
    """The proposal names exactly one parent coordinate in this population."""

    parent_coordinate: int

    def __post_init__(self) -> None:
        if type(self.parent_coordinate) is not int or self.parent_coordinate < 0:
            raise TypeError("parent_coordinate must be a non-negative exact int")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _RefusedDerivationParent:
    """The proposal has no admitted parent; the residuals are the refusal."""

    residuals: tuple[OperationIdentityResidual, ...]

    def __post_init__(self) -> None:
        if (
            type(self.residuals) is not tuple
            or not self.residuals
            or any(type(residual) is not OperationIdentityResidual for residual in self.residuals)
        ):
            raise TypeError(
                "residuals must be a non-empty tuple of exact identity residuals"
            )


_DerivationParentOutcome: TypeAlias = _ResolvedDerivationParent | _RefusedDerivationParent


def _resolve_derivation_parent_candidate(
    *,
    operations: tuple[LegalOperation, ...],
    base_identities: tuple[OperationIdentityProjection, ...],
    child_coordinate: int,
    _same_address: Callable[[LegalAddress, LegalAddress], bool] = (
        _same_operation_identity_address
    ),
    _join_facts: Callable[
        [LegalOperation], _OperationOccurrenceJoinFacts | None
    ] = _operation_occurrence_join_facts,
    _same_join_facts: Callable[
        [
            _OperationOccurrenceJoinFacts | None,
            _OperationOccurrenceJoinFacts | None,
        ],
        bool,
    ] = _same_operation_occurrence_join_facts,
) -> _DerivationParentOutcome:
    operation = operations[child_coordinate]
    proposal = operation.producer_occurrence_derivation
    if proposal is None:
        raise ValueError("derivation parent resolution requires a proposal")
    structural_candidates = tuple(
        coordinate
        for coordinate, parent in enumerate(operations)
        if coordinate != child_coordinate
        and parent.action is proposal.parent_action
        and _same_address(parent.target, proposal.parent_target)
    )
    if not structural_candidates:
        return _RefusedDerivationParent(
            residuals=_derivation_residual(
                code=(
                    OperationIdentityResidualCode.DERIVATION_PARENT_NOT_IN_POPULATION
                ),
                detail=(
                    "no operation with the proposed parent action and target "
                    "exists in this compile population"
                ),
            ),
        )
    effect_candidates = tuple(
        coordinate
        for coordinate in structural_candidates
        if base_identities[coordinate].effect_id == proposal.parent_effect_id
    )
    if not effect_candidates:
        return _RefusedDerivationParent(
            residuals=_derivation_residual(
                code=(
                    OperationIdentityResidualCode.DERIVATION_PARENT_EFFECT_MISMATCH
                ),
                detail=(
                    "the proposed parent effect id does not recompute from "
                    "any action/target-matching parent"
                ),
            ),
        )
    child_join = _join_facts(operation)
    joined_candidates = tuple(
        coordinate
        for coordinate in effect_candidates
        if child_join is not None
        and _same_join_facts(
            child_join,
            _join_facts(operations[coordinate]),
        )
    )
    if not joined_candidates:
        return _RefusedDerivationParent(
            residuals=_derivation_residual(
                code=(
                    OperationIdentityResidualCode.DERIVATION_PARENT_OCCURRENCE_MISMATCH
                ),
                detail=(
                    "the child does not share the closed source cohort with "
                    "an effect-matching parent"
                ),
            ),
        )
    if len(joined_candidates) != 1:
        return _RefusedDerivationParent(
            residuals=_derivation_residual(
                code=OperationIdentityResidualCode.DERIVATION_PARENT_AMBIGUOUS,
                detail=(
                    "the proposal resolves to more than one parent effect in "
                    "the same source cohort"
                ),
            ),
        )
    (joined_parent_coordinate,) = joined_candidates
    return _ResolvedDerivationParent(
        parent_coordinate=joined_parent_coordinate,
    )


def _derivation_cycle_coordinates(
    parent_by_child: Mapping[int, int],
) -> frozenset[int]:
    """Return exactly the coordinates in cycles of an out-degree-one graph."""

    complete: set[int] = set()
    cycle_coordinates: set[int] = set()
    for start in parent_by_child:
        if start in complete:
            continue
        path: list[int] = []
        path_index: dict[int, int] = {}
        coordinate = start
        while coordinate in parent_by_child and coordinate not in complete:
            repeated_at = path_index.get(coordinate)
            if repeated_at is not None:
                cycle_coordinates.update(path[repeated_at:])
                break
            path_index[coordinate] = len(path)
            path.append(coordinate)
            coordinate = parent_by_child[coordinate]
        complete.update(path)
    return frozenset(cycle_coordinates)


def _build_operation_identity_population_row(
    *,
    occurrence_coordinate: int,
    operation: LegalOperation,
    derivation_proof: OperationOccurrenceDerivationProof | None,
    derivation_residuals: tuple[OperationIdentityResidual, ...],
) -> OperationIdentityPopulationRow:
    proved_derivation = (
        derivation_proof.proved_derivation()
        if derivation_proof is not None
        else None
    )
    identity = _project_operation_identity(
        operation,
        proved_derivation=proved_derivation,
        derivation_residuals=derivation_residuals,
    )
    return OperationIdentityPopulationRow(
        occurrence_coordinate=occurrence_coordinate,
        operation=operation,
        identity=identity,
        producer_identity=_build_operation_producer_identity_projection(
            operation,
            identity,
            proved_derivation,
        ),
        derivation_proof=derivation_proof,
        derivation_residuals=derivation_residuals,
    )


def project_operation_identity_population(
    operations: tuple[LegalOperation, ...],
) -> OperationIdentityPopulationProjection:
    """Prove proposed parent relations in dependency order and account all rows."""

    if type(operations) is not tuple or any(
        type(operation) is not LegalOperation for operation in operations
    ):
        raise TypeError("operations must be a tuple of exact LegalOperation values")
    base_identities = tuple(
        _project_operation_identity(
            operation,
            proved_derivation=None,
            derivation_residuals=(),
        )
        for operation in operations
    )
    parent_resolutions = {
        coordinate: _resolve_derivation_parent_candidate(
            operations=operations,
            base_identities=base_identities,
            child_coordinate=coordinate,
        )
        for coordinate, operation in enumerate(operations)
        if operation.producer_occurrence_derivation is not None
    }
    exact_parent_by_child: dict[int, int] = {}
    for coordinate, resolution in parent_resolutions.items():
        match resolution:
            case _ResolvedDerivationParent() as resolved:
                exact_parent_by_child[coordinate] = resolved.parent_coordinate
            case _RefusedDerivationParent():
                pass
            case _ as unreachable:
                assert_never(unreachable)
    cycle_coordinates = _derivation_cycle_coordinates(exact_parent_by_child)
    children_by_parent: dict[int, list[int]] = {}
    for child_coordinate, parent_coordinate in exact_parent_by_child.items():
        children_by_parent.setdefault(parent_coordinate, []).append(
            child_coordinate
        )

    rows_by_coordinate: list[OperationIdentityPopulationRow | None] = [
        None for _operation in operations
    ]
    ready: deque[int] = deque()
    for coordinate, operation in enumerate(operations):
        proposal = operation.producer_occurrence_derivation
        residuals: tuple[OperationIdentityResidual, ...] | None = None
        if proposal is None:
            residuals = ()
        elif coordinate in cycle_coordinates:
            residuals = _derivation_residual(
                code=OperationIdentityResidualCode.DERIVATION_CYCLE,
                detail=(
                    "the proposed derivation parent graph contains a cycle; "
                    "no cyclic rider enters occurrence identity"
                ),
            )
        else:
            resolution = parent_resolutions[coordinate]
            match resolution:
                case _RefusedDerivationParent() as refused:
                    residuals = refused.residuals
                case _ResolvedDerivationParent():
                    pass
                case _ as unreachable:
                    assert_never(unreachable)
        if residuals is None:
            continue
        rows_by_coordinate[coordinate] = _build_operation_identity_population_row(
            occurrence_coordinate=coordinate,
            operation=operation,
            derivation_proof=None,
            derivation_residuals=residuals,
        )
        ready.append(coordinate)

    while ready:
        parent_coordinate = ready.popleft()
        parent_row = rows_by_coordinate[parent_coordinate]
        if parent_row is None:
            raise RuntimeError("ready derivation parent has no admitted row")
        child_coordinates = (
            children_by_parent[parent_coordinate]
            if parent_coordinate in children_by_parent
            else []
        )
        for child_coordinate in child_coordinates:
            if rows_by_coordinate[child_coordinate] is not None:
                continue
            operation = operations[child_coordinate]
            proposal = operation.producer_occurrence_derivation
            if proposal is None:
                raise RuntimeError("derived child unexpectedly lost its proposal")
            if (
                parent_row.operation.producer_occurrence_derivation is not None
                and parent_row.derivation_proof is None
            ):
                proof = None
                residuals = _derivation_residual(
                    code=(
                        OperationIdentityResidualCode.DERIVATION_PARENT_UNRESOLVED
                    ),
                    detail=(
                        "the proposed parent has an unresolved derivation; the "
                        "child cannot bind a hypothetical parent occurrence"
                    ),
                )
            else:
                proof = OperationOccurrenceDerivationProof(
                    proposal=proposal,
                    child_operation=operation,
                    parent_operation=parent_row.operation,
                    child_occurrence_coordinate=child_coordinate,
                    parent_occurrence_coordinate=parent_coordinate,
                    parent_effect_id=parent_row.identity.effect_id,
                    parent_occurrence_id=parent_row.identity.occurrence_id,
                    parent_admitted_occurrence_root=(
                        parent_row.producer_identity.producer_occurrence_root
                    ),
                )
                residuals = ()
            rows_by_coordinate[child_coordinate] = (
                _build_operation_identity_population_row(
                    occurrence_coordinate=child_coordinate,
                    operation=operation,
                    derivation_proof=proof,
                    derivation_residuals=residuals,
                )
            )
            ready.append(child_coordinate)

    if any(row is None for row in rows_by_coordinate):
        raise RuntimeError(
            "derivation dependency accounting did not resolve every input row"
        )
    rows = tuple(
        row for row in rows_by_coordinate if row is not None
    )
    return OperationIdentityPopulationProjection(
        input_operations=operations,
        rows=rows,
    )


def _state_head(
    value: OperationStateCarrier,
    *,
    role: Literal["before", "after"],
    cache: StateHeadCacheLike | None = None,
    state_head_memo: StateHeadMemo | None = None,
) -> tuple[str, OperationOutcomeResidual | None]:
    is_tree_state = type(value) is IRNode or type(value) is IRStatute
    if state_head_memo is not None and is_tree_state:
        cached = state_head_memo.lookup(value)
        if cached is not None:
            return cached, None
        # The bounded subtree encoder is an evidence-only acceleration. If a
        # malformed value cannot use it, fall through to the incumbent
        # projection below so the existing residual/error contract remains
        # authoritative.
        try:
            head = state_head_memo.canonical_head(value)
        except (CanonicalJsonError, TypeError):
            pass
        else:
            state_head_memo.remember(value, head)
            return head, None
    body: JsonValue
    if type(value) is IRNode:
        try:
            if cache is not None:
                if isinstance(cache, StateHeadCache):
                    return cache.head(value), None
                cached = cache.get(id(value))
                if cached is not None and cached[0] is value:
                    return cached[1], None
            body = value.to_jsonable_dict()
        except (CanonicalJsonError, TypeError) as exc:
            return "", OperationOutcomeResidual(
                code="state_head_unavailable",
                detail=f"{role} IRNode state cannot be projected: {exc}",
                source="state",
            )
    elif type(value) is IRStatute:
        try:
            if cache is not None:
                if isinstance(cache, StateHeadCache):
                    return cache.head(value), None
                cached = cache.get(id(value))
                if cached is not None and cached[0] is value:
                    return cached[1], None
            body = value.to_jsonable_dict()
        except (CanonicalJsonError, TypeError) as exc:
            return "", OperationOutcomeResidual(
                code="state_head_unavailable",
                detail=f"{role} IRStatute state cannot be projected: {exc}",
                source="state",
            )
    elif type(value) is CharSpanState:
        body = {
            "section_text": value.section_text,
            "located_node_text": value.located_node_text,
        }
    else:
        return "", OperationOutcomeResidual(
            code="state_head_unavailable",
            detail=f"{role} state type {type(value).__name__} has no canonical head projection",
            source="state",
        )
    try:
        head = semantic_hash(body)
        if state_head_memo is not None and is_tree_state:
            state_head_memo.remember(value, head)
        elif type(cache) is dict and is_tree_state:
            cache[id(value)] = (value, head)
        return head, None
    except (CanonicalJsonError, TypeError) as exc:
        return "", OperationOutcomeResidual(
            code="state_head_unavailable",
            detail=f"{role} state head cannot be canonicalized: {exc}",
            source="state",
        )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationOutcome:
    """Total, non-authorizing result emitted by the apply seam."""

    disposition: OperationOutcomeDisposition
    subtype: OperationOutcomeSubtype
    operation_identity: OperationIdentityProjection
    target: LegalAddress
    before_state_head: str
    after_state_head: str
    no_op_record: NoOpRecord | None = None
    residuals: tuple[OperationOutcomeResidual, ...] = ()
    receipt_present: bool = False

    schema: ClassVar[str] = OUTCOME_SCHEMA
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.disposition, OperationOutcomeDisposition):
            raise TypeError("disposition must be OperationOutcomeDisposition")
        if not isinstance(self.subtype, OperationOutcomeSubtype):
            raise TypeError("subtype must be OperationOutcomeSubtype")
        if type(self.operation_identity) is not OperationIdentityProjection:
            raise TypeError("operation_identity must be OperationIdentityProjection")
        if type(self.target) is not LegalAddress:
            raise TypeError("target must be exactly LegalAddress")
        if type(self.before_state_head) is not str or type(self.after_state_head) is not str:
            raise TypeError("state heads must be exact strings")
        if self.no_op_record is not None and type(self.no_op_record) is not NoOpRecord:
            raise TypeError("no_op_record must be NoOpRecord or None")
        if type(self.receipt_present) is not bool:
            raise TypeError("receipt_present must be a boolean")
        residuals = tuple(self.residuals)
        if not all(type(item) is OperationOutcomeResidual for item in residuals):
            raise TypeError("residuals must contain exact OperationOutcomeResidual values")
        object.__setattr__(self, "residuals", residuals)

        # Keep the outcome carrier itself closed over the production matrix.
        # ``derive_operation_outcome`` already emits these combinations, but
        # direct consumers can otherwise construct a contradictory value (for
        # example, an applied landed result with a declared-no-op witness) and
        # make the contradiction look like a typed success downstream.
        if self.disposition is OperationOutcomeDisposition.APPLIED:
            if self.subtype not in {
                OperationOutcomeSubtype.LANDED,
                OperationOutcomeSubtype.RECOVERY_REWRITTEN,
            }:
                raise ValueError(
                    "OperationOutcome disposition/subtype matrix mismatch: "
                    "applied requires landed or recovery_rewritten subtype"
                )
            if self.no_op_record is not None:
                raise ValueError(
                    "OperationOutcome matrix mismatch: applied cannot carry a "
                    "NoOpRecord"
                )
        elif self.disposition is OperationOutcomeDisposition.DECLARED_NOOP:
            if self.subtype is not OperationOutcomeSubtype.DECLARED_NOOP:
                raise ValueError(
                    "OperationOutcome disposition/subtype matrix mismatch: "
                    "declared_noop requires declared_noop subtype"
                )
            if self.no_op_record is None:
                raise ValueError(
                    "OperationOutcome matrix mismatch: declared_noop requires a "
                    "NoOpRecord"
                )
        else:
            if self.subtype not in {
                OperationOutcomeSubtype.SKIPPED,
                OperationOutcomeSubtype.FAILED_CANDIDATE_WRITE,
                OperationOutcomeSubtype.INVARIANT_REJECTED,
                OperationOutcomeSubtype.UNCHECKABLE,
            }:
                raise ValueError(
                    "OperationOutcome disposition/subtype matrix mismatch: "
                    "rejected requires a rejected subtype"
                )
            if self.no_op_record is not None:
                raise ValueError(
                    "OperationOutcome matrix mismatch: rejected cannot carry a "
                    "NoOpRecord"
                )
            if not residuals:
                raise ValueError(
                    "OperationOutcome matrix mismatch: rejected requires a "
                    "typed residual"
                )

    @property
    def effect_id(self) -> str:
        """Convenience view; the identity projection remains the owner."""

        return self.operation_identity.effect_id

    @property
    def occurrence_id(self) -> str | None:
        """Convenience view; unresolved occurrences remain ``None``."""

        return self.operation_identity.occurrence_id

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "disposition": self.disposition.value,
            "subtype": self.subtype.value,
            "operation_identity": self.operation_identity.to_projection(),
            "target": _address_projection(self.target),
            "before_state_head": self.before_state_head,
            "after_state_head": self.after_state_head,
            "no_op_record": (
                self.no_op_record.to_projection()
                if self.no_op_record is not None
                else None
            ),
            "residuals": [
                {"code": item.code, "detail": item.detail, "source": item.source}
                for item in self.residuals
            ],
            "receipt_present": self.receipt_present,
            "replay_authorized": False,
        }


def _identity_residuals(
    identity: OperationIdentityProjection,
) -> list[OperationOutcomeResidual]:
    return [
        OperationOutcomeResidual(
            code=str(item.code),
            detail=item.detail,
            source="identity",
        )
        for item in identity.residuals
    ]


def derive_operation_outcome(
    *,
    operation: LegalOperation,
    identity: OperationIdentityProjection,
    before_state: OperationStateCarrier,
    after_state: OperationStateCarrier,
    candidate_write: bool,
    landed_write: bool,
    materializer_claimed_applied: bool,
    failed_candidate_write: bool,
    invariant_rejection_codes: tuple[str, ...],
    recovery_disposition: Literal["not_invoked", "skipped", "rewritten"],
    recovery_reason_code: str,
    no_op: NoOpRecord | None,
    receipt_present: bool,
    additional_residuals: tuple[OperationOutcomeResidual, ...] = (),
    state_head_cache: StateHeadCacheLike | None = None,
    state_head_memo: StateHeadMemo | None = None,
) -> OperationOutcome:
    """Map existing seam accounting to a total typed outcome.

    This function is intentionally a projection over already-computed seam
    facts.  It never re-resolves a target, replays an operation, or turns a
    residual into authority.
    """

    if type(operation) is not LegalOperation:
        raise TypeError("operation must be exactly LegalOperation")
    if type(identity) is not OperationIdentityProjection:
        raise TypeError("identity must be exactly OperationIdentityProjection")
    if no_op is not None and type(no_op) is not NoOpRecord:
        raise TypeError("no_op must be NoOpRecord or None")
    if type(additional_residuals) is not tuple or any(
        type(value) is not OperationOutcomeResidual for value in additional_residuals
    ):
        raise TypeError(
            "additional_residuals must contain exact OperationOutcomeResidual values"
        )
    bool_fields = {
        "candidate_write": candidate_write,
        "landed_write": landed_write,
        "materializer_claimed_applied": materializer_claimed_applied,
        "failed_candidate_write": failed_candidate_write,
        "receipt_present": receipt_present,
    }
    if any(type(value) is not bool for value in bool_fields.values()):
        raise TypeError("outcome mapping booleans must be exact bool values")

    residuals = _identity_residuals(identity)
    # Closure/footprint observations are supplied by their phase-local owners
    # as typed residuals.  The mapper only carries them into the total outcome;
    # it never re-derives their meaning or upgrades them into replay authority.
    residuals.extend(additional_residuals)
    before_head, before_residual = _state_head(
        before_state,
        role="before",
        cache=state_head_cache,
        state_head_memo=state_head_memo,
    )
    after_head, after_residual = _state_head(
        after_state,
        role="after",
        cache=state_head_cache,
        state_head_memo=state_head_memo,
    )
    if before_residual is not None:
        residuals.append(before_residual)
    if after_residual is not None:
        residuals.append(after_residual)

    for code in invariant_rejection_codes:
        residuals.append(
            OperationOutcomeResidual(
                code=code,
                detail="apply seam invariant rejected the candidate or its accounting",
                source="apply",
            )
        )
    if recovery_disposition == "rewritten":
        residuals.append(
            OperationOutcomeResidual(
                code="recovery_rewritten",
                detail="profile recovery supplied one bounded rewritten operation",
                source="apply",
            )
        )
    elif recovery_disposition == "skipped":
        residuals.append(
            OperationOutcomeResidual(
                code=recovery_reason_code or "recovery_skipped",
                detail="profile recovery skipped the failed operation",
                source="apply",
            )
        )

    no_op_conflict = no_op is not None and (
        candidate_write or landed_write or materializer_claimed_applied
    )
    if no_op_conflict:
        residuals.append(
            OperationOutcomeResidual(
                code="declared_noop_contradiction",
                detail="explicit no-op declaration conflicts with observed or claimed mutation",
                source="apply",
            )
        )

    if landed_write and not no_op_conflict and not invariant_rejection_codes:
        disposition = OperationOutcomeDisposition.APPLIED
        subtype = (
            OperationOutcomeSubtype.RECOVERY_REWRITTEN
            if recovery_disposition == "rewritten"
            else OperationOutcomeSubtype.LANDED
        )
    elif (
        not candidate_write
        and not landed_write
        and not invariant_rejection_codes
        and not failed_candidate_write
        and recovery_disposition == "not_invoked"
        and no_op is not None
        and not no_op_conflict
    ):
        disposition = OperationOutcomeDisposition.DECLARED_NOOP
        subtype = OperationOutcomeSubtype.DECLARED_NOOP
    else:
        disposition = OperationOutcomeDisposition.REJECTED
        if failed_candidate_write:
            subtype = OperationOutcomeSubtype.FAILED_CANDIDATE_WRITE
        elif recovery_disposition == "skipped":
            subtype = OperationOutcomeSubtype.SKIPPED
        elif invariant_rejection_codes or no_op_conflict:
            subtype = OperationOutcomeSubtype.INVARIANT_REJECTED
        else:
            subtype = OperationOutcomeSubtype.UNCHECKABLE
            residuals.append(
                OperationOutcomeResidual(
                    code="legacy_no_write_without_noop_declaration",
                    detail=(
                        "the materializer returned no landed write without an explicit "
                        "idempotent NoOpDeclaration"
                    ),
                    source="apply",
                )
            )

    return OperationOutcome(
        disposition=disposition,
        subtype=subtype,
        operation_identity=identity,
        target=operation.target,
        before_state_head=before_head,
        after_state_head=after_head,
        no_op_record=(
            no_op if disposition is OperationOutcomeDisposition.DECLARED_NOOP else None
        ),
        residuals=tuple(residuals),
        receipt_present=receipt_present,
    )


__all__ = [
    "EffectIdentityBody",
    "LegacyOperationIdentity",
    "NoOpDeclaration",
    "NoOpRecord",
    "OccurrenceIdentityBody",
    "OperationIdentityCrosswalk",
    "OperationIdentityPopulationProjection",
    "OperationIdentityPopulationRow",
    "OperationIdentityProjection",
    "OperationIdentityResidual",
    "OperationIdentityResidualCode",
    "OperationOccurrenceDerivationProof",
    "OperationOccurrenceRelationKind",
    "OperationOutcome",
    "OperationOutcomeDisposition",
    "OperationOutcomeResidual",
    "OperationOutcomeSubtype",
    "OperationProducerIdentityProjection",
    "OperationStateCarrier",
    "ProvedOperationOccurrenceDerivation",
    "StateHeadCache",
    "derive_operation_outcome",
    "project_operation_identity",
    "project_operation_identity_population",
    "project_operation_producer_identity",
]
