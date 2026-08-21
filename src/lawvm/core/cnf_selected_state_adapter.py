"""Read-only adapter from materialized :class:`IRNode` state to CNF input.

The CNF foundation deliberately consumes a flat population of
``CNFStateUnit`` rows.  This module is the narrow production seam that makes
those rows from an already-materialized legal-state tree.  It does not select
the tree, replay operations, derive a lifecycle, parse text, or mint identity.

The caller must provide one :class:`CNFNodeIdentityBinding` for every node in
the materialized tree.  The binding carries the intrinsic, versioned identity
and occupancy owned by the legal-state/lineage producer.  The adapter uses the
``IRNode`` object only as an ephemeral lookup handle while traversing this
single immutable tree; the object identity is never written to a CNF row,
address, edge, or commitment.  Missing, duplicate, or orphaned bindings are
typed blockers.  In particular, an eId/id attribute is only a source locator
witness consumed alongside an explicit binding; it is never promoted to a
CNF identity.

Unknown IR attributes are retained as typed CNF attributes so the existing
profile checker can block them.  Non-canonical attribute values and malformed
child links are adapter blockers.  Thus the adapter cannot obtain a positive
projection by silently dropping a field that the typed IR carries.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import ClassVar, Final, NamedTuple, TypeGuard

from lawvm.substrate.canonical_json import JsonValue

from lawvm.core.cnf_foundation import (
    CNFAttribute,
    CNFIntrinsicIdentity,
    CNF_OCCUPANCY_VALUES,
    CNFProfile,
    CNFProjection,
    CNFSelectedState,
    CNFSelectedStateContext,
    CNFStateUnit,
    CONSERVATIVE_PROFILE,
    project_selected_state,
)
from lawvm.core.ir import IRNode
from lawvm.substrate.roots import leaf_hash

CNF_SELECTED_STATE_ADAPTER_SCHEMA: Final[str] = (
    "lawvm.cnf.selected_state_adapter.v0"
)
_ADAPTER_DOMAIN = "cnf.selected_state_adapter.v0"
_IDENTITY_LOCATOR_ATTRIBUTES = frozenset({"eId", "id"})
_BLOCK_RULE_ID = "cnf.selected_state_adapter.blocked_input.v0"


class CNFSelectedStateAdapterError(ValueError):
    """A malformed selected-state adapter carrier."""


class CNFAdapterStatus(StrEnum):
    """Whether the IR-to-CNF row conversion itself had blocking residuals."""

    READY = "ready"
    BLOCKED = "blocked"


class CNFAdapterResidualCode(StrEnum):
    """Closed adapter failures; no failure is inferred from raw text."""

    MISSING_BINDING = "CNF.ADAPTER_MISSING_BINDING"
    DUPLICATE_BINDING = "CNF.ADAPTER_DUPLICATE_BINDING"
    ORPHAN_BINDING = "CNF.ADAPTER_ORPHAN_BINDING"
    INVALID_CHILD = "CNF.ADAPTER_INVALID_CHILD"
    STRUCTURAL_CYCLE = "CNF.ADAPTER_STRUCTURAL_CYCLE"
    STRUCTURAL_ALIAS = "CNF.ADAPTER_STRUCTURAL_ALIAS"
    INVALID_LABEL = "CNF.ADAPTER_INVALID_LABEL"
    INVALID_TEXT = "CNF.ADAPTER_INVALID_TEXT"
    INVALID_ATTRIBUTE_NAME = "CNF.ADAPTER_INVALID_ATTRIBUTE_NAME"
    NON_CANONICAL_ATTRIBUTE = "CNF.ADAPTER_NON_CANONICAL_ATTRIBUTE"
    INVALID_IDENTITY_LOCATOR = "CNF.ADAPTER_INVALID_IDENTITY_LOCATOR"
    PARENT_BINDING_MISSING = "CNF.ADAPTER_PARENT_BINDING_MISSING"


def _token(value: JsonValue, field_name: str, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise CNFSelectedStateAdapterError(
            f"{field_name} must be an exact string"
        )
    if not allow_empty and not value:
        raise CNFSelectedStateAdapterError(
            f"{field_name} must be non-empty"
        )
    if value != value.strip() or "\x00" in value:
        raise CNFSelectedStateAdapterError(
            f"{field_name} must be canonical text"
        )
    return value


def _is_json_value(value: JsonValue) -> TypeGuard[JsonValue]:
    """Check the substrate JSON shape without coercing an IR attribute."""

    if value is None or type(value) in {str, bool, int}:
        return True
    if isinstance(value, (list, tuple)):
        return all(_is_json_value(item) for item in value)
    if isinstance(value, Mapping):
        return all(
            type(key) is str and _is_json_value(item)
            for key, item in value.items()
        )
    return False


def _path_text(path: tuple[int, ...]) -> str:
    return "root" if not path else "root/" + "/".join(str(index) for index in path)


@dataclass(frozen=True, slots=True, match_args=False)
class CNFNodeIdentityBinding:
    """Caller-owned identity and occupancy for one materialized IR node.

    ``node`` is a runtime join handle only.  Its object identity is not part
    of the carrier's serialized form and is never used as legal identity.
    ``identity`` must be an intrinsic entity/incarnation pair supplied by the
    legal-state or lineage owner; ``occupancy`` is likewise supplied rather
    than guessed from missing text or rendered presence.
    """

    node: IRNode
    identity: CNFIntrinsicIdentity
    occupancy: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.node) is not IRNode:
            raise CNFSelectedStateAdapterError(
                "binding.node must be exactly IRNode"
            )
        if type(self.identity) is not CNFIntrinsicIdentity:
            raise CNFSelectedStateAdapterError(
                "binding.identity must be exactly CNFIntrinsicIdentity"
            )
        occupancy = _token(self.occupancy, "binding.occupancy")
        if occupancy not in CNF_OCCUPANCY_VALUES:
            raise CNFSelectedStateAdapterError(
                f"binding.occupancy {occupancy!r} is not in the closed v0 vocabulary"
            )
        object.__setattr__(self, "occupancy", occupancy)


@dataclass(frozen=True, slots=True, match_args=False)
class CNFAdapterResidual:
    """One adapter-owned blocker with a tree locator witness."""

    code: CNFAdapterResidualCode
    locator: tuple[int, ...]
    detail: str
    node_kind: str = ""
    residual_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, CNFAdapterResidualCode):
            raise CNFSelectedStateAdapterError(
                "adapter residual code must be CNFAdapterResidualCode"
            )
        locator = tuple(self.locator)
        if any(type(index) is not int or index < 0 for index in locator):
            raise CNFSelectedStateAdapterError(
                "adapter residual locator must contain non-negative integers"
            )
        object.__setattr__(self, "locator", locator)
        object.__setattr__(
            self,
            "detail",
            _token(self.detail, "adapter residual.detail"),
        )
        object.__setattr__(
            self,
            "node_kind",
            _token(self.node_kind, "adapter residual.node_kind", allow_empty=True),
        )
        object.__setattr__(
            self,
            "residual_id",
            leaf_hash(_ADAPTER_DOMAIN + ".residual", self.to_canonical_dict()),
        )

    def with_fields(self, **changes: object) -> "CNFAdapterResidual":
        """Named successor: patch init fields; recomputes residual_id."""
        allowed = {"code", "locator", "detail", "node_kind"}
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CNFAdapterResidual.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_SELECTED_STATE_ADAPTER_SCHEMA + ".residual",
            "code": self.code.value,
            "locator": list(self.locator),
            "locator_text": _path_text(self.locator),
            "node_kind": self.node_kind,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class CNFIdentityLocatorConsumption:
    """Evidence that a source eId/id was consumed beside an owner binding."""

    locator: tuple[int, ...]
    attribute_name: str
    value: str

    def __post_init__(self) -> None:
        locator = tuple(self.locator)
        if any(type(index) is not int or index < 0 for index in locator):
            raise CNFSelectedStateAdapterError(
                "identity-locator witness locator must contain non-negative integers"
            )
        object.__setattr__(self, "locator", locator)
        object.__setattr__(
            self,
            "attribute_name",
            _token(self.attribute_name, "identity-locator.attribute_name"),
        )
        object.__setattr__(
            self,
            "value",
            _token(self.value, "identity-locator.value"),
        )

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_SELECTED_STATE_ADAPTER_SCHEMA + ".identity_locator",
            "locator": list(self.locator),
            "locator_text": _path_text(self.locator),
            "attribute_name": self.attribute_name,
            "value": self.value,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class CNFSelectedStateAdapterResult:
    """Re-derivable adapter output and its qualification residuals."""

    status: CNFAdapterStatus
    selected_state: CNFSelectedState
    residuals: tuple[CNFAdapterResidual, ...]
    identity_locator_consumptions: tuple[CNFIdentityLocatorConsumption, ...] = ()
    adapter_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, CNFAdapterStatus):
            raise CNFSelectedStateAdapterError(
                "adapter status must be CNFAdapterStatus"
            )
        if type(self.selected_state) is not CNFSelectedState:
            raise CNFSelectedStateAdapterError(
                "adapter selected_state must be exactly CNFSelectedState"
            )
        residuals = tuple(self.residuals)
        if any(type(item) is not CNFAdapterResidual for item in residuals):
            raise CNFSelectedStateAdapterError(
                "adapter residuals must contain exact CNFAdapterResidual values"
            )
        object.__setattr__(self, "residuals", residuals)
        consumptions = tuple(self.identity_locator_consumptions)
        if any(
            type(item) is not CNFIdentityLocatorConsumption
            for item in consumptions
        ):
            raise CNFSelectedStateAdapterError(
                "identity locator consumptions must contain exact typed values"
            )
        object.__setattr__(self, "identity_locator_consumptions", consumptions)
        if self.status is CNFAdapterStatus.READY and residuals:
            raise CNFSelectedStateAdapterError(
                "ready adapter result cannot carry residuals"
            )
        if self.status is CNFAdapterStatus.BLOCKED and not residuals:
            raise CNFSelectedStateAdapterError(
                "blocked adapter result must carry residuals"
            )
        object.__setattr__(
            self,
            "adapter_root",
            leaf_hash(_ADAPTER_DOMAIN + ".result", self.to_canonical_dict()),
        )

    def with_fields(self, **changes: object) -> "CNFSelectedStateAdapterResult":
        """Named successor: patch init fields; recomputes adapter_root."""
        allowed = {
            "authorizes_mutation",
            "identity_locator_consumptions",
            "replay_authorized",
            "residuals",
            "selected_state",
            "status"
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "CNFSelectedStateAdapterResult.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        return replace(self, **changes)  # type: ignore[arg-type]

    @property
    def blocked(self) -> bool:
        return self.status is CNFAdapterStatus.BLOCKED

    @property
    def qualified(self) -> bool:
        """Whether the adapter supplied a complete typed input population.

        This does not mean that the requested CNF profile accepts every row;
        unsupported profile kinds/facets remain the projector/checker's own
        typed blockers.
        """

        return self.status is CNFAdapterStatus.READY

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": CNF_SELECTED_STATE_ADAPTER_SCHEMA + ".result",
            "status": self.status.value,
            "selected_state_root": self.selected_state.selected_state_root,
            "residuals": [item.residual_id for item in self.residuals],
            "identity_locator_consumptions": [
                item.to_canonical_dict()
                for item in self.identity_locator_consumptions
            ],
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, match_args=False)
class CNFSelectedStateProjection:
    """Adapter output paired with the existing constructive CNF projection."""

    adaptation: CNFSelectedStateAdapterResult
    projection: CNFProjection

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False


@dataclass(frozen=True, slots=True, match_args=False)
class _NodeVisit:
    node: IRNode
    parent: IRNode | None
    locator: tuple[int, ...]


def _walk_ir_tree(
    root: IRNode,
) -> tuple[tuple[_NodeVisit, ...], tuple[CNFAdapterResidual, ...]]:
    """Walk one immutable tree and retain malformed links as blockers."""

    visits: list[_NodeVisit] = []
    residuals: list[CNFAdapterResidual] = []
    # The integer key is an ephemeral cycle guard only; it is not emitted in
    # any carrier.  The output identity comes solely from the binding.
    stack: list[tuple[IRNode, IRNode | None, tuple[int, ...], bool]] = [
        (root, None, (), False)
    ]
    active: set[int] = set()
    seen: set[int] = set()
    while stack:
        node, parent, locator, exiting = stack.pop()
        node_key = id(node)
        if exiting:
            active.discard(node_key)
            continue
        if node_key in active:
            residuals.append(
                CNFAdapterResidual(
                    CNFAdapterResidualCode.STRUCTURAL_CYCLE,
                    locator,
                    "materialized IR tree repeats an ancestor object",
                    str(node.kind),
                )
            )
            continue
        if node_key in seen:
            residuals.append(
                CNFAdapterResidual(
                    CNFAdapterResidualCode.STRUCTURAL_ALIAS,
                    locator,
                    "materialized IR graph reuses one node under multiple parents",
                    str(node.kind),
                )
            )
            continue
        seen.add(node_key)
        active.add(node_key)
        visits.append(_NodeVisit(node=node, parent=parent, locator=locator))
        stack.append((node, parent, locator, True))
        for index in range(len(node.children) - 1, -1, -1):
            child = node.children[index]
            child_locator = locator + (index,)
            if type(child) is not IRNode:
                residuals.append(
                    CNFAdapterResidual(
                        CNFAdapterResidualCode.INVALID_CHILD,
                        child_locator,
                        "IRNode child is not exactly IRNode",
                        str(node.kind),
                    )
                )
                continue
            stack.append((child, node, child_locator, False))
    return tuple(visits), tuple(residuals)


class _AttributeRowsResult(NamedTuple):
    attributes: tuple[CNFAttribute, ...]
    consumptions: tuple[CNFIdentityLocatorConsumption, ...]
    residuals: tuple[CNFAdapterResidual, ...]


def _attribute_rows(
    node: IRNode,
    locator: tuple[int, ...],
    *,
    has_binding: bool,
) -> _AttributeRowsResult:
    attributes: list[CNFAttribute] = []
    consumptions: list[CNFIdentityLocatorConsumption] = []
    residuals: list[CNFAdapterResidual] = []
    for name, value in node.attrs.items():
        if type(name) is not str or not name:
            residuals.append(
                CNFAdapterResidual(
                    CNFAdapterResidualCode.INVALID_ATTRIBUTE_NAME,
                    locator,
                    "IRNode attribute name is not a non-empty string",
                    str(node.kind),
                )
            )
            continue
        if name in _IDENTITY_LOCATOR_ATTRIBUTES:
            if has_binding and type(value) is str and value.strip():
                consumptions.append(
                    CNFIdentityLocatorConsumption(locator, name, value)
                )
            elif not has_binding:
                # The missing identity binding residual below owns this case;
                # do not promote the locator into an inferred identity.
                continue
            else:
                residuals.append(
                    CNFAdapterResidual(
                        CNFAdapterResidualCode.INVALID_IDENTITY_LOCATOR,
                        locator,
                        f"{name} locator is not a non-empty string",
                        str(node.kind),
                    )
                )
            continue
        if not _is_json_value(value):
            residuals.append(
                CNFAdapterResidual(
                    CNFAdapterResidualCode.NON_CANONICAL_ATTRIBUTE,
                    locator,
                    f"attribute {name!r} is not canonical JSON",
                    str(node.kind),
                )
            )
            continue
        attributes.append(CNFAttribute(name=name, value=value))
    return _AttributeRowsResult(
        tuple(attributes),
        tuple(consumptions),
        tuple(residuals),
    )


def adapt_materialized_ir_to_selected_state(
    root: IRNode,
    *,
    legal_state_root: str,
    context: CNFSelectedStateContext,
    identity_bindings: Iterable[CNFNodeIdentityBinding],
    profile: CNFProfile = CONSERVATIVE_PROFILE,
) -> CNFSelectedStateAdapterResult:
    """Build CNF input from one already-materialized typed IR tree.

    ``legal_state_root`` and all context/account heads are caller-owned
    commitments.  This function only joins them to rows derived from ``root``
    and supplied bindings.  It never computes a root from source text, chooses
    a branch/date/source, or invokes replay/materialization.
    """

    if type(root) is not IRNode:
        raise CNFSelectedStateAdapterError("root must be exactly IRNode")
    if type(context) is not CNFSelectedStateContext:
        raise CNFSelectedStateAdapterError(
            "context must be exactly CNFSelectedStateContext"
        )
    if type(profile) is not CNFProfile:
        raise CNFSelectedStateAdapterError("profile must be exactly CNFProfile")

    binding_values = tuple(identity_bindings)
    if any(type(item) is not CNFNodeIdentityBinding for item in binding_values):
        raise CNFSelectedStateAdapterError(
            "identity_bindings must contain exact CNFNodeIdentityBinding values"
        )
    binding_by_runtime_node: dict[int, CNFNodeIdentityBinding] = {}
    duplicate_runtime_nodes: set[int] = set()
    for binding in binding_values:
        runtime_key = id(binding.node)
        if runtime_key in binding_by_runtime_node:
            duplicate_runtime_nodes.add(runtime_key)
            continue
        binding_by_runtime_node[runtime_key] = binding

    visits, walk_residuals = _walk_ir_tree(root)
    residuals: list[CNFAdapterResidual] = list(walk_residuals)
    visited_runtime_nodes = {id(visit.node) for visit in visits}
    for binding in binding_values:
        runtime_key = id(binding.node)
        if runtime_key in duplicate_runtime_nodes:
            residuals.append(
                CNFAdapterResidual(
                    CNFAdapterResidualCode.DUPLICATE_BINDING,
                    (),
                    "more than one identity binding names the same runtime node",
                    str(binding.node.kind),
                )
            )
        elif runtime_key not in visited_runtime_nodes:
            residuals.append(
                CNFAdapterResidual(
                    CNFAdapterResidualCode.ORPHAN_BINDING,
                    (),
                    "identity binding names a node outside the materialized tree",
                    str(binding.node.kind),
                )
            )

    units: list[CNFStateUnit] = []
    consumptions: list[CNFIdentityLocatorConsumption] = []
    for visit in visits:
        node = visit.node
        runtime_key = id(node)
        binding = binding_by_runtime_node.get(runtime_key)
        local_residuals: list[CNFAdapterResidual] = []
        if binding is None or runtime_key in duplicate_runtime_nodes:
            local_residuals.append(
                CNFAdapterResidual(
                    CNFAdapterResidualCode.MISSING_BINDING
                    if binding is None
                    else CNFAdapterResidualCode.DUPLICATE_BINDING,
                    visit.locator,
                    "every materialized node requires exactly one owner identity binding",
                    str(node.kind),
                )
            )
        parent_identity: str | None = None
        if visit.parent is not None:
            parent_key = id(visit.parent)
            parent_binding = binding_by_runtime_node.get(parent_key)
            if parent_binding is None or parent_key in duplicate_runtime_nodes:
                local_residuals.append(
                    CNFAdapterResidual(
                        CNFAdapterResidualCode.PARENT_BINDING_MISSING,
                        visit.locator,
                        "child cannot carry a parent identity without its owner binding",
                        str(node.kind),
                    )
                )
            else:
                parent_identity = parent_binding.identity.key

        label = node.label
        text = node.text
        if label is not None and type(label) is not str:
            local_residuals.append(
                CNFAdapterResidual(
                    CNFAdapterResidualCode.INVALID_LABEL,
                    visit.locator,
                    "IRNode label is not a string",
                    str(node.kind),
                )
            )
            label = ""
        if type(text) is not str:
            local_residuals.append(
                CNFAdapterResidual(
                    CNFAdapterResidualCode.INVALID_TEXT,
                    visit.locator,
                    "IRNode text is not a string",
                    str(node.kind),
                )
            )
            text = ""
        attributes, node_consumptions, attribute_residuals = _attribute_rows(
            node,
            visit.locator,
            has_binding=binding is not None and runtime_key not in duplicate_runtime_nodes,
        )
        local_residuals.extend(attribute_residuals)
        consumptions.extend(node_consumptions)
        residuals.extend(local_residuals)
        units.append(
            CNFStateUnit.build(
                identity=(binding.identity if binding is not None and runtime_key not in duplicate_runtime_nodes else None),
                kind=str(node.kind),
                label=label or "",
                # This is a structural order locator, not node identity.  The
                # owner identity is carried separately by ``binding``.
                order_key=".".join(str(index) for index in visit.locator) or "root",
                parent_identity=parent_identity,
                occupancy=binding.occupancy if binding is not None else "unknown",
                text_payload=text,
                attributes=attributes,
                requested_disposition=(
                    "blocked" if local_residuals else None
                ),
                disposition_rule_id=_BLOCK_RULE_ID if local_residuals else "",
            )
        )

    # An orphan/duplicate/walk residual has no single row that can own it.
    # Conservatively block every row so a caller cannot ignore the adapter
    # report and obtain a positive CNF projection from a partial join.
    if residuals:
        units = [
            replace(
                unit,
                requested_disposition="blocked",
                disposition_rule_id=_BLOCK_RULE_ID,
            )
            for unit in units
        ]

    selected_state = CNFSelectedState(
        context=context,
        context_root=context.context_root,
        profile_id=profile.profile_id,
        profile_root=profile.profile_root,
        legal_state_root=legal_state_root,
        units=tuple(units),
    )
    ordered_residuals = tuple(sorted({item.residual_id: item for item in residuals}.values(), key=lambda item: item.residual_id))
    status = CNFAdapterStatus.BLOCKED if ordered_residuals else CNFAdapterStatus.READY
    return CNFSelectedStateAdapterResult(
        status=status,
        selected_state=selected_state,
        residuals=ordered_residuals,
        identity_locator_consumptions=tuple(
            sorted(
                consumptions,
                key=lambda item: (item.locator, item.attribute_name, item.value),
            )
        ),
    )


def project_materialized_ir_to_cnf(
    root: IRNode,
    *,
    legal_state_root: str,
    context: CNFSelectedStateContext,
    identity_bindings: Iterable[CNFNodeIdentityBinding],
    profile: CNFProfile = CONSERVATIVE_PROFILE,
    expected_context: CNFSelectedStateContext | None = None,
    strict: bool = False,
) -> CNFSelectedStateProjection:
    """Run the adapter and existing CNF projector as one read-only vertical."""

    adaptation = adapt_materialized_ir_to_selected_state(
        root,
        legal_state_root=legal_state_root,
        context=context,
        identity_bindings=identity_bindings,
        profile=profile,
    )
    projection = project_selected_state(
        adaptation.selected_state,
        profile,
        expected_context=expected_context,
        strict=strict,
    )
    return CNFSelectedStateProjection(adaptation, projection)


__all__ = [
    "CNFAdapterResidual",
    "CNFAdapterResidualCode",
    "CNFAdapterStatus",
    "CNFIdentityLocatorConsumption",
    "CNFNodeIdentityBinding",
    "CNFSelectedStateAdapterError",
    "CNFSelectedStateAdapterResult",
    "CNFSelectedStateProjection",
    "CNF_SELECTED_STATE_ADAPTER_SCHEMA",
    "adapt_materialized_ir_to_selected_state",
    "project_materialized_ir_to_cnf",
]
