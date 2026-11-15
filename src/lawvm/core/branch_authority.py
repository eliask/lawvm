"""Authority and branch context for legal-state claims.

The default LawVM replay lane is enacted law. Drafts, bills, proposals, and
consultation texts can still be represented as executable claims, but they must
carry an explicit non-enacted branch context so they cannot leak into ordinary
point-in-time materialization by accident.

Absent provenance (``OperationSource is None``) is never treated as enacted.
It resolves to ``UNKNOWN_AUTHORITY_CONTEXT`` (authority layer ``unbound``).
Only an explicit enacted ``OperationSource`` or an intentional
``DEFAULT_ENACTED_CONTEXT`` query selector admits ordinary materialization.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from collections.abc import Sequence

if TYPE_CHECKING:
    from lawvm.core.ir import LegalOperation, TextPatchSpec
    from lawvm.core.provenance import OperationSource
    from lawvm.core.semantic_types import StructuralAction

AuthorityLayer = Literal[
    "enacted",
    "proposal",
    "draft",
    "consultation",
    "editorial",
    "oracle",
    "unbound",
]

LegalStatus = Literal[
    "commenced",
    "uncommenced",
    "pending_condition",
    "withdrawn",
    "failed",
    "superseded",
    "unknown",
]

BranchEdgeKind = Literal[
    "targets",
    "would_amend",
    "would_insert",
    "would_replace",
    "would_repeal",
    "derived_from",
    "terminated_by",
]

BranchLifecycleKind = Literal[
    "introduced",
    "amended",
    "passed",
    "withdrawn",
    "failed",
    "enacted",
    "superseded",
]

ENACTED_AUTHORITY: AuthorityLayer = "enacted"
PROPOSAL_AUTHORITY: AuthorityLayer = "proposal"
DRAFT_AUTHORITY: AuthorityLayer = "draft"
CONSULTATION_AUTHORITY: AuthorityLayer = "consultation"
EDITORIAL_AUTHORITY: AuthorityLayer = "editorial"
ORACLE_AUTHORITY: AuthorityLayer = "oracle"
UNBOUND_AUTHORITY: AuthorityLayer = "unbound"

COMMENCED_STATUS: LegalStatus = "commenced"
UNCOMMENCED_STATUS: LegalStatus = "uncommenced"
PENDING_CONDITION_STATUS: LegalStatus = "pending_condition"
WITHDRAWN_STATUS: LegalStatus = "withdrawn"
FAILED_STATUS: LegalStatus = "failed"
SUPERSEDED_STATUS: LegalStatus = "superseded"
UNKNOWN_STATUS: LegalStatus = "unknown"

TARGETS_EDGE: BranchEdgeKind = "targets"
WOULD_AMEND_EDGE: BranchEdgeKind = "would_amend"
WOULD_INSERT_EDGE: BranchEdgeKind = "would_insert"
WOULD_REPLACE_EDGE: BranchEdgeKind = "would_replace"
WOULD_REPEAL_EDGE: BranchEdgeKind = "would_repeal"
DERIVED_FROM_EDGE: BranchEdgeKind = "derived_from"
TERMINATED_BY_EDGE: BranchEdgeKind = "terminated_by"

BRANCH_INTRODUCED: BranchLifecycleKind = "introduced"
BRANCH_AMENDED: BranchLifecycleKind = "amended"
BRANCH_PASSED: BranchLifecycleKind = "passed"
BRANCH_WITHDRAWN: BranchLifecycleKind = "withdrawn"
BRANCH_FAILED: BranchLifecycleKind = "failed"
BRANCH_ENACTED: BranchLifecycleKind = "enacted"
BRANCH_SUPERSEDED: BranchLifecycleKind = "superseded"

NON_ENACTED_AUTHORITIES = frozenset({
    PROPOSAL_AUTHORITY,
    DRAFT_AUTHORITY,
    CONSULTATION_AUTHORITY,
})

_AUTHORITY_VALUES = frozenset({
    ENACTED_AUTHORITY,
    PROPOSAL_AUTHORITY,
    DRAFT_AUTHORITY,
    CONSULTATION_AUTHORITY,
    EDITORIAL_AUTHORITY,
    ORACLE_AUTHORITY,
    UNBOUND_AUTHORITY,
})

_STATUS_VALUES = frozenset({
    COMMENCED_STATUS,
    UNCOMMENCED_STATUS,
    PENDING_CONDITION_STATUS,
    WITHDRAWN_STATUS,
    FAILED_STATUS,
    SUPERSEDED_STATUS,
    UNKNOWN_STATUS,
})

_BRANCH_EDGE_VALUES = frozenset({
    TARGETS_EDGE,
    WOULD_AMEND_EDGE,
    WOULD_INSERT_EDGE,
    WOULD_REPLACE_EDGE,
    WOULD_REPEAL_EDGE,
    DERIVED_FROM_EDGE,
    TERMINATED_BY_EDGE,
})

_BRANCH_LIFECYCLE_VALUES = frozenset({
    BRANCH_INTRODUCED,
    BRANCH_AMENDED,
    BRANCH_PASSED,
    BRANCH_WITHDRAWN,
    BRANCH_FAILED,
    BRANCH_ENACTED,
    BRANCH_SUPERSEDED,
})


def _require_text(value, name: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if not allow_empty and not value.strip():
        raise ValueError(f"{name} must be non-empty")
    if allow_empty and value and not value.strip():
        raise ValueError(f"{name} must be empty or non-blank")
    return value


def _require_choice(value, allowed: frozenset[str], name: str) -> str:
    typed_value = _require_text(value, name)
    if typed_value not in allowed:
        raise ValueError(f"unsupported {name}: {typed_value!r}")
    return typed_value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class BranchContext:
    """Authority/status selector for a legal graph or materialization query."""

    authority_layer: AuthorityLayer = ENACTED_AUTHORITY
    legal_status: LegalStatus = COMMENCED_STATUS
    branch_id: str = ""
    scenario_id: str = ""

    def __post_init__(self) -> None:
        _require_choice(self.authority_layer, _AUTHORITY_VALUES, "authority_layer")
        _require_choice(self.legal_status, _STATUS_VALUES, "legal_status")
        _require_text(self.branch_id, "branch_id", allow_empty=True)
        _require_text(self.scenario_id, "scenario_id", allow_empty=True)
        if self.authority_layer in NON_ENACTED_AUTHORITIES and not self.branch_id:
            raise ValueError(
                f"authority_layer={self.authority_layer!r} requires a branch_id"
            )
        if self.scenario_id and not self.branch_id:
            raise ValueError("scenario_id requires a branch_id")

    @property
    def is_enacted_default(self) -> bool:
        return (
            self.authority_layer == ENACTED_AUTHORITY
            and self.legal_status == COMMENCED_STATUS
            and not self.branch_id
            and not self.scenario_id
        )

    @property
    def is_unbound(self) -> bool:
        return self.authority_layer == UNBOUND_AUTHORITY


DEFAULT_ENACTED_CONTEXT = BranchContext()

# Missing provenance is unbound / unknown — never silently enacted.
UNKNOWN_AUTHORITY_CONTEXT = BranchContext(
    authority_layer=UNBOUND_AUTHORITY,
    legal_status=UNKNOWN_STATUS,
)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LegalBranch:
    """Named non-default branch in the legal-state graph."""

    branch_id: str
    authority_layer: AuthorityLayer
    legal_status: LegalStatus = UNKNOWN_STATUS
    scenario_id: str = ""
    parent_branch_id: str = ""
    source_artifact_id: str = ""
    title: str = ""
    terminated_by: str = ""

    def __post_init__(self) -> None:
        _require_text(self.branch_id, "LegalBranch.branch_id")
        _require_choice(self.authority_layer, _AUTHORITY_VALUES, "LegalBranch.authority_layer")
        _require_choice(self.legal_status, _STATUS_VALUES, "LegalBranch.legal_status")
        for field_name, value in (
            ("scenario_id", self.scenario_id),
            ("parent_branch_id", self.parent_branch_id),
            ("source_artifact_id", self.source_artifact_id),
            ("title", self.title),
            ("terminated_by", self.terminated_by),
        ):
            _require_text(value, f"LegalBranch.{field_name}", allow_empty=True)
        BranchContext(
            authority_layer=self.authority_layer,
            legal_status=self.legal_status,
            branch_id=self.branch_id,
            scenario_id=self.scenario_id,
        )
        if self.legal_status in {WITHDRAWN_STATUS, FAILED_STATUS, SUPERSEDED_STATUS} and not self.terminated_by:
            raise ValueError(
                f"LegalBranch(status={self.legal_status!r}) requires terminated_by"
            )

    def to_context(self) -> BranchContext:
        return BranchContext(
            authority_layer=self.authority_layer,
            legal_status=self.legal_status,
            branch_id=self.branch_id,
            scenario_id=self.scenario_id,
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "branch_id": self.branch_id,
            "authority_layer": self.authority_layer,
            "legal_status": self.legal_status,
            "scenario_id": self.scenario_id,
            "parent_branch_id": self.parent_branch_id,
            "source_artifact_id": self.source_artifact_id,
            "title": self.title,
            "terminated_by": self.terminated_by,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class BranchGraphEdge:
    """Graph/export edge for branch-local or proposal-state claims."""

    branch_id: str
    edge_kind: BranchEdgeKind
    scenario_id: str = ""
    source_artifact_id: str = ""
    source_statute_id: str = ""
    source_unit_id: str = ""
    target_statute_id: str = ""
    target_address: str = ""
    operation_id: str = ""
    authority_layer: AuthorityLayer = PROPOSAL_AUTHORITY
    legal_status: LegalStatus = UNKNOWN_STATUS

    def __post_init__(self) -> None:
        _require_text(self.branch_id, "BranchGraphEdge.branch_id")
        _require_choice(self.edge_kind, _BRANCH_EDGE_VALUES, "BranchGraphEdge.edge_kind")
        _require_choice(self.authority_layer, _AUTHORITY_VALUES, "BranchGraphEdge.authority_layer")
        _require_choice(self.legal_status, _STATUS_VALUES, "BranchGraphEdge.legal_status")
        for field_name, value in (
            ("scenario_id", self.scenario_id),
            ("source_artifact_id", self.source_artifact_id),
            ("source_statute_id", self.source_statute_id),
            ("source_unit_id", self.source_unit_id),
            ("target_statute_id", self.target_statute_id),
            ("target_address", self.target_address),
            ("operation_id", self.operation_id),
        ):
            _require_text(value, f"BranchGraphEdge.{field_name}", allow_empty=True)
        BranchContext(
            authority_layer=self.authority_layer,
            legal_status=self.legal_status,
            branch_id=self.branch_id,
            scenario_id=self.scenario_id,
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "branch_id": self.branch_id,
            "edge_kind": self.edge_kind,
            "scenario_id": self.scenario_id,
            "source_artifact_id": self.source_artifact_id,
            "source_statute_id": self.source_statute_id,
            "source_unit_id": self.source_unit_id,
            "target_statute_id": self.target_statute_id,
            "target_address": self.target_address,
            "operation_id": self.operation_id,
            "authority_layer": self.authority_layer,
            "legal_status": self.legal_status,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class BranchLifecycleEvent:
    """Lifecycle fact for a branch/proposal, not an enacted-state mutation."""

    event_id: str
    branch_id: str
    event_kind: BranchLifecycleKind
    scenario_id: str = ""
    source_artifact_id: str = ""
    event_date: str = ""
    resulting_status: LegalStatus = UNKNOWN_STATUS
    derived_enacted_source_id: str = ""

    def __post_init__(self) -> None:
        _require_text(self.event_id, "BranchLifecycleEvent.event_id")
        _require_text(self.branch_id, "BranchLifecycleEvent.branch_id")
        _require_choice(
            self.event_kind,
            _BRANCH_LIFECYCLE_VALUES,
            "BranchLifecycleEvent.event_kind",
        )
        _require_choice(
            self.resulting_status,
            _STATUS_VALUES,
            "BranchLifecycleEvent.resulting_status",
        )
        for field_name, value in (
            ("scenario_id", self.scenario_id),
            ("source_artifact_id", self.source_artifact_id),
            ("event_date", self.event_date),
            ("derived_enacted_source_id", self.derived_enacted_source_id),
        ):
            _require_text(value, f"BranchLifecycleEvent.{field_name}", allow_empty=True)
        terminal_status_by_event = {
            BRANCH_WITHDRAWN: WITHDRAWN_STATUS,
            BRANCH_FAILED: FAILED_STATUS,
            BRANCH_SUPERSEDED: SUPERSEDED_STATUS,
            BRANCH_ENACTED: COMMENCED_STATUS,
        }
        if (
            self.event_kind in terminal_status_by_event
            and self.resulting_status != terminal_status_by_event[self.event_kind]
        ):
            raise ValueError(
                f"BranchLifecycleEvent(kind={self.event_kind!r}) requires "
                f"resulting_status={terminal_status_by_event[self.event_kind]!r}"
            )
        if self.event_kind in {BRANCH_ENACTED, BRANCH_SUPERSEDED} and not self.derived_enacted_source_id:
            raise ValueError(
                f"BranchLifecycleEvent(kind={self.event_kind!r}) requires derived_enacted_source_id"
            )

    def to_dict(self) -> dict[str, str]:
        return {
            "event_id": self.event_id,
            "branch_id": self.branch_id,
            "event_kind": self.event_kind,
            "scenario_id": self.scenario_id,
            "source_artifact_id": self.source_artifact_id,
            "event_date": self.event_date,
            "resulting_status": self.resulting_status,
            "derived_enacted_source_id": self.derived_enacted_source_id,
        }
def branch_context_from_source(source: "OperationSource | None") -> BranchContext:  # pep649-forward-ref: import cycle with provenance
    """Resolve branch context from provenance.

    ``None`` yields ``UNKNOWN_AUTHORITY_CONTEXT`` (unbound). It does **not**
    manufacture enacted law. Callers that need the historical default must use
    :func:`legacy_test_default_enacted_context` in scoped tests only.
    """

    if source is None:
        return UNKNOWN_AUTHORITY_CONTEXT
    return BranchContext(
        authority_layer=source.authority_layer,
        legal_status=source.legal_status,
        branch_id=source.branch_id,
        scenario_id=source.scenario_id,
    )


def legacy_test_default_enacted_context() -> BranchContext:
    """Named legacy/test adapter: manufacture ``DEFAULT_ENACTED_CONTEXT``.

    Ordinary materialization, public dossiers, and production callers must not
    use this. Prefer an explicit enacted ``OperationSource`` on fixtures that
    exercise the enacted lane. The returned context must not be injected into
    ``enacted_materialization_ops`` via a sourceless ``LegalOperation``.
    """

    return DEFAULT_ENACTED_CONTEXT


def branch_context_from_operation(op: "LegalOperation") -> BranchContext:  # pep649-forward-ref: import cycle with ir via provenance
    return branch_context_from_source(op.source)


def operation_matches_branch_context(op: "LegalOperation", context: BranchContext) -> bool:  # pep649-forward-ref: import cycle with ir via provenance
    return branch_context_from_operation(op) == context


def source_matches_overlay_context(source: "OperationSource | None", context: BranchContext) -> bool:  # pep649-forward-ref: import cycle with provenance
    """Return True when a source belongs in the selected materialization lane.

    Unbound / missing provenance never matches the enacted default lane.
    """

    source_context = branch_context_from_source(source)
    if source_context.is_unbound:
        return False
    if context.is_enacted_default:
        return source_context.is_enacted_default
    return source_context.is_enacted_default or source_context == context


def operation_matches_overlay_context(op: "LegalOperation", context: BranchContext) -> bool:  # pep649-forward-ref: import cycle with ir via provenance
    return source_matches_overlay_context(op.source, context)


def enacted_materialization_ops(ops: Sequence["LegalOperation"]) -> tuple["LegalOperation", ...]:  # pep649-forward-ref: import cycle with ir via provenance
    """Return operations eligible for ordinary enacted/current materialization.

    Sourceless operations resolve to unbound authority and are excluded.
    """

    return tuple(op for op in ops if branch_context_from_operation(op).is_enacted_default)


def branch_materialization_ops(
    ops: Sequence["LegalOperation"],  # pep649-forward-ref: import cycle with ir via provenance
    context: BranchContext,
) -> tuple["LegalOperation", ...]:  # pep649-forward-ref: import cycle with ir via provenance
    """Return operations belonging to the requested legal branch context."""

    return tuple(op for op in ops if operation_matches_branch_context(op, context))


def branch_overlay_materialization_ops(
    ops: Sequence["LegalOperation"],  # pep649-forward-ref: import cycle with ir via provenance
    context: BranchContext,
) -> tuple["LegalOperation", ...]:  # pep649-forward-ref: import cycle with ir via provenance
    """Return default enacted operations plus the selected branch context.

    This is a selector only. It does not promote proposal/draft claims into
    enacted law; callers must explicitly pass a non-default branch context.
    """

    return tuple(op for op in ops if operation_matches_overlay_context(op, context))


def branch_graph_edge_from_operation(
    op: "LegalOperation",  # pep649-forward-ref: import cycle with ir via provenance
    *,
    target_statute_id: str,
    source_unit_id: str = "",
) -> BranchGraphEdge | None:
    """Project a non-enacted branch operation into a graph/export edge.

    Default enacted operations return ``None`` because they are ordinary replay
    inputs, not proposal/draft branch claims.
    """

    context = branch_context_from_operation(op)
    if context.authority_layer not in NON_ENACTED_AUTHORITIES:
        return None
    if not target_statute_id:
        raise ValueError("branch_graph_edge_from_operation requires target_statute_id")
    # Import lazily: ``timeline_addresses`` depends on ``core.ir`` and
    # ``core.provenance``; importing it while this module defines the authority
    # literals would create a provenance→branch_authority cycle.
    from lawvm.core.timeline_addresses import legal_address_identity_token

    source = op.source
    return BranchGraphEdge(
        branch_id=context.branch_id,
        edge_kind=branch_edge_kind_for_action(op.action, text_patch=op.text_patch),
        scenario_id=context.scenario_id,
        source_artifact_id=source.statute_id if source is not None else "",
        source_statute_id=source.statute_id if source is not None else "",
        source_unit_id=source_unit_id or (op.group_id or ""),
        target_statute_id=target_statute_id,
        # ``LegalAddress.__str__`` is a display form and intentionally omits
        # sparse duplicate-label ordinals.  Branch edges are an identity-bearing
        # projection, so retain those selectors in the stable token; otherwise
        # two proposed claims against distinct duplicate occurrences collapse to
        # one graph target/text-map key.
        target_address=legal_address_identity_token(op.target),
        operation_id=op.op_id,
        authority_layer=context.authority_layer,
        legal_status=context.legal_status,
    )


def branch_graph_edges_from_operations(
    ops: Sequence["LegalOperation"],  # pep649-forward-ref: import cycle with ir via provenance
    *,
    target_statute_id: str,
) -> tuple[BranchGraphEdge, ...]:
    """Project all non-enacted branch operations into graph/export edges."""

    return tuple(
        edge
        for op in ops
        if (edge := branch_graph_edge_from_operation(op, target_statute_id=target_statute_id))
        is not None
    )


def branch_edge_kind_for_action(
    action: StructuralAction,
    *,
    text_patch: "TextPatchSpec | None" = None,  # pep649-forward-ref: import cycle with ir via provenance
) -> BranchEdgeKind:
    """Map a core structural action to a conservative branch graph edge kind.

    A TEXT_PATCH (§2.1 O6) carries its replace-vs-repeal sense on
    ``text_patch.kind``: a DELETE-kind patch is a bounded word repeal (repeal
    edge), everything else (REPLACE/APPEND) writes content (replace edge). This
    preserves the pre-collapse TEXT_REPEAL→repeal / TEXT_REPLACE→replace split.
    """

    from lawvm.core.semantic_types import StructuralAction, TextPatchKindEnum

    if action is StructuralAction.INSERT:
        return WOULD_INSERT_EDGE
    if action is StructuralAction.TEXT_PATCH:
        if text_patch is not None and text_patch.kind is TextPatchKindEnum.DELETE:
            return WOULD_REPEAL_EDGE
        return WOULD_REPLACE_EDGE
    if action is StructuralAction.REPEAL:
        return WOULD_REPEAL_EDGE
    if action in {
        StructuralAction.REPLACE,
        StructuralAction.HEADING_REPLACE,
    }:
        return WOULD_REPLACE_EDGE
    return WOULD_AMEND_EDGE
