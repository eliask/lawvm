"""Shadow Amendment ClauseAST for the U.S. source-language migration.

This is deliberately an observation-only waist.  The incumbent USLM lowerer
remains the sole producer of candidate ``LegalOperation`` values; the source
tree lane parses typed hierarchy/scope/payload evidence alongside that report
so parent declarations, inherited targets, source order, shared payloads,
temporal riders, and dependencies can be measured before any parser promotion.
No field on :class:`ClauseAST` grants replay authority.

The shadow lane is intentionally built from ``USAmendatoryReport`` rather than
re-scanning rendered prose.  A missing incumbent witness is a typed residual,
not an invitation to recover semantics from raw text after the typed waist.
"""

import hashlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace as dataclass_replace
from enum import StrEnum
from collections.abc import Iterable, Mapping

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, ScopePredicate
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.provenance import SourceAnchor
from lawvm.substrate.canonical_json import JsonValue, canonical_json_bytes
from lawvm.us_federal.amendatory import (
    USAmendatoryReport,
    USAmendmentInstruction,
    USInstructionStatus,
    _amendatory_unit_children,
    _amending_actions,
    _collect_each_place_strike_exceptions,
    _first_usc_ref,
    _iter_instruction_units,
    _is_each_place_instruction,
    _following_section_list_items,
    _inherited_title_from_section_classification,
    _localname,
    _multi_section_head_items,
    _parse_explicit_subunit_target_list,
    _prior_sibling_target_resolution,
    _prior_sibling_title_resolution,
    _quoted_content_node,
    _refine_with_subunit_scope_anchor,
    _shallow_text,
    _strike_insert_unit_list,
    _strike_insert_unit_range,
    _strike_structural_unit_list,
    _strike_structural_unit_list_with_explicit_parent,
    _strike_unit_mixed_range_list,
    _strike_unit_range,
    _text_of,
    _unit_title_only_scope,
    US_EACH_PLACE_STRIKE_EXCEPTION_DIMENSION,
    _UniqueByteRunBody,
    _unique_byte_run_body_records,
    _unit_own_target,
    _resolve_target,
    _parse_uslm_xml,
    parse_usc_container_target,
    parse_usc_target_phrase,
    parse_relative_usc_target,
    lower_plaw_amendatory,
)
from lawvm.us_federal.nonpositive import (
    ACT_NAME_AMBIGUOUS_FINDING_RULE_ID,
    RULE_PAREN_HREF_DISAGREE,
    RULE_TABLE3_HREF_DISAGREE,
    NonPositiveResolveStatus,
    NonPositiveTargetWitness,
    UscNoteCitation,
    parse_named_act_citation,
    parse_usc_paren_cite,
    parse_usc_paren_cites,
    parse_usc_note_cite,
    resolve_nonpositive_target,
)

CLAUSE_AST_SHADOW_CONVERSION_RULE_ID = "us_clause_ast_shadow_conversion"
CLAUSE_AST_SOURCE_SPAN_RULE_ID = "us_clause_ast_source_span_unavailable"
CLAUSE_AST_TARGET_RULE_ID = "us_clause_ast_target_unresolved"
CLAUSE_AST_PARITY_RULE_ID = "us_clause_ast_shadow_parity"
CLAUSE_AST_DEPENDENCY_RULE_ID = "us_clause_ast_source_order_dependency"
CLAUSE_AST_REPLAY_BLOCKED_RULE_ID = "us_clause_ast_replay_authority_blocked"
CLAUSE_AST_IDENTITY_COLLISION_RULE_ID = "us_clause_ast_source_identity_collision"
CLAUSE_AST_SOURCE_TREE_RULE_ID = "us_clause_ast_source_tree_parser"
CLAUSE_AST_SOURCE_TREE_PARENT_RULE_ID = "us_clause_ast_source_tree_parent_scope"
CLAUSE_AST_SOURCE_TREE_SIBLING_RULE_ID = "us_clause_ast_source_tree_sibling_scope"
CLAUSE_AST_SOURCE_TREE_TARGET_LIST_RULE_ID = "us_clause_ast_source_tree_target_list"
CLAUSE_AST_SOURCE_TREE_PARENTHETICAL_RULE_ID = (
    "us_clause_ast_source_tree_parenthetical_targets"
)
CLAUSE_AST_SOURCE_TREE_CLASSIFICATION_RULE_ID = (
    "us_clause_ast_source_tree_classification_target"
)
CLAUSE_AST_SOURCE_TREE_CONTAINER_SCOPE_RULE_ID = (
    "us_clause_ast_source_tree_container_scope"
)
CLAUSE_AST_SOURCE_TREE_CONTAINER_RELATIVE_RULE_ID = (
    "us_clause_ast_source_tree_container_relative_target"
)
CLAUSE_AST_SOURCE_TREE_SIBLING_TITLE_RULE_ID = (
    "us_clause_ast_source_tree_sibling_title"
)
CLAUSE_AST_SOURCE_TREE_STRUCTURAL_TARGET_RULE_ID = (
    "us_clause_ast_source_tree_structural_targets"
)
CLAUSE_AST_SOURCE_TREE_ORDER_RULE_ID = "us_clause_ast_source_tree_source_order"
CLAUSE_AST_SOURCE_TREE_SCOPE_WITNESS_RULE_ID = "us_clause_ast_source_tree_scope_witness"
CLAUSE_AST_SOURCE_TREE_NODE_ROLE_RULE_ID = "us_clause_ast_source_tree_node_role"
CLAUSE_AST_SOURCE_TREE_NAMED_ACT_RULE_ID = "us_clause_ast_source_tree_named_act_unresolved"
CLAUSE_AST_SOURCE_TREE_NAMED_ACT_UNCODIFIED_RULE_ID = (
    "us_clause_ast_source_tree_named_act_uncodified"
)
CLAUSE_AST_SOURCE_TREE_NAMED_ACT_AMBIGUOUS_RULE_ID = (
    "us_clause_ast_source_tree_named_act_ambiguous"
)
CLAUSE_AST_SOURCE_TREE_NAMED_ACT_UNMAPPED_RULE_ID = (
    "us_clause_ast_source_tree_named_act_unmapped"
)
CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID = "us_clause_ast_source_tree_invariant"
CLAUSE_AST_EXCEPTION_RESIDUAL_RULE_ID = "us_clause_ast_exception_set_unresolved"
CLAUSE_AST_FANOUT_SCOPE_RESIDUAL_RULE_ID = "us_clause_ast_fanout_scope_projection"
CLAUSE_AST_CENSUS_RULE_ID = "us_clause_ast_shadow_census"
CLAUSE_AST_CENSUS_DUPLICATE_NODE_RULE_ID = "us_clause_ast_shadow_duplicate_source_node"
CLAUSE_AST_GATE_RULE_ID = "us_clause_ast_shadow_held_out_gate"
CLAUSE_AST_GATE_BLOCKED_RULE_ID = "us_clause_ast_shadow_held_out_gate_blocked"


class ClauseASTNodeKind(StrEnum):
    """Typed hierarchy levels in the shadow syntax tree."""

    DOCUMENT = "document"
    INSTRUCTION = "instruction"
    OPERATION = "operation"
    RESIDUAL = "residual"


class ClauseASTScopeOrigin(StrEnum):
    """How a candidate target entered one AST node."""

    EXPLICIT = "explicit_source"
    INHERITED = "inherited_source"
    RELATIVE = "relative_source"
    UNRESOLVED = "unresolved"


class ClauseASTSourceNodeRole(StrEnum):
    """Whether a source node owns a target claim or only source structure.

    A structural wrapper can contain amendatory descendants without claiming
    their target.  Keeping that distinction typed prevents the held-out target
    gate from treating an unclaimed parent as a failed target resolution while
    still retaining the parent node and its residual account.
    """

    TARGET_CLAIM = "target_claim"
    SCOPE_CONTAINER = "scope_container"


class ClauseASTUnderlyingActResolution(StrEnum):
    """Codification outcome for a source-owned named-Act citation.

    The outcome is evidence about the Act/codification plane only.  A typed
    ``UNCODIFIED`` note witness is distinct from an ``UNRESOLVED`` Act-to-USC
    join.  Even a ``CODIFIED`` carrier does not grant replay authority; the
    ordinary ``ClauseASTTarget`` remains the sole observation of the USC target
    in this shadow lane.
    """

    CODIFIED = "codified"
    UNCODIFIED = "uncodified"
    AMBIGUOUS = "ambiguous"
    UNMAPPED = "unmapped"
    UNRESOLVED = "unresolved"


class ClauseASTParityStatus(StrEnum):
    """Comparison result against the incumbent typed instruction."""

    EXACT = "exact"
    RESIDUAL = "residual"
    DIVERGENT = "divergent"


class ClauseASTShadowGateStatus(StrEnum):
    """Closed outcomes for the observation-only ClauseAST promotion gate."""

    PASS = "pass"
    INSUFFICIENT = "insufficient_evidence"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class ClauseASTSourceSpan:
    """Source footing carried without treating text as semantic authority."""

    source_artifact_id: str
    token_span: tuple[int, int] | None = None
    byte_span: tuple[int, int] | None = None
    raw_text: str = ""

    def __post_init__(self) -> None:
        if not self.source_artifact_id.strip():
            raise ValueError("ClauseASTSourceSpan.source_artifact_id must be non-empty")
        for name, span in (("token_span", self.token_span), ("byte_span", self.byte_span)):
            if span is not None and (
                len(span) != 2 or type(span[0]) is not int or type(span[1]) is not int
                or span[0] < 0 or span[1] <= span[0]
            ):
                raise ValueError(f"{name} must be a non-empty half-open span")

    @property
    def available(self) -> bool:
        return self.token_span is not None or self.byte_span is not None

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "source_artifact_id": self.source_artifact_id,
            "token_span": list(self.token_span) if self.token_span is not None else None,
            "byte_span": list(self.byte_span) if self.byte_span is not None else None,
            "raw_text": self.raw_text,
            "available": self.available,
        }


@dataclass(frozen=True, slots=True)
class ClauseASTTarget:
    """Target scope plus its typed provenance and candidate set."""

    address: LegalAddress | None
    candidates: tuple[LegalAddress, ...] = ()
    origin: ClauseASTScopeOrigin = ClauseASTScopeOrigin.UNRESOLVED
    inherited_from: str = ""
    scope_stack: tuple[LegalAddress, ...] = ()
    resolution_rule_id: str = ""
    antecedent_span: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        if self.address is not None and self.address not in self.candidates:
            object.__setattr__(self, "candidates", (*self.candidates, self.address))
        if self.origin is ClauseASTScopeOrigin.INHERITED and not self.inherited_from:
            raise ValueError("inherited target must name its antecedent node")
        if self.origin is ClauseASTScopeOrigin.UNRESOLVED and self.address is not None:
            raise ValueError("unresolved target cannot carry an address")
        if self.antecedent_span is not None:
            if (
                type(self.antecedent_span) is not tuple
                or len(self.antecedent_span) != 2
                or any(type(value) is not int for value in self.antecedent_span)
                or self.antecedent_span[0] < 0
                or self.antecedent_span[1] <= self.antecedent_span[0]
            ):
                raise ValueError("antecedent_span must be a non-empty half-open span")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "address": str(self.address) if self.address is not None else "",
            "candidates": [str(candidate) for candidate in self.candidates],
            "origin": self.origin.value,
            "inherited_from": self.inherited_from,
            "scope_stack": [str(scope) for scope in self.scope_stack],
            "resolution_rule_id": self.resolution_rule_id,
            "antecedent_span": (
                list(self.antecedent_span) if self.antecedent_span is not None else None
            ),
        }


@dataclass(frozen=True, slots=True)
class ClauseASTStructuralTargetSet:
    """Typed child targets proved by a bounded source structural grammar.

    These are source-language observations (for example, the members of a
    ``paragraphs (1) through (3)`` strike).  They are kept separate from the
    clause's enclosing ``target`` so a child range cannot silently overwrite its
    parent scope or become an executable operation.
    """

    targets: tuple[LegalAddress, ...]
    rule_id: str

    def __post_init__(self) -> None:
        if len(self.targets) < 2:
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_STRUCTURAL_TARGET_RULE_ID}: "
                "structural target set must contain at least two members"
            )
        if len(self.targets) != len(set(self.targets)):
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_STRUCTURAL_TARGET_RULE_ID}: duplicate "
                "structural target"
            )
        if not self.rule_id.strip():
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_STRUCTURAL_TARGET_RULE_ID}: rule id "
                "must be non-blank"
            )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "targets": [str(target) for target in self.targets],
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class ClauseASTUnderlyingActTarget:
    """Source-owned Act section kept separate from a codified USC target.

    Named-Act prose identifies an originating Act section, while the USC
    address (when one is proved) is an editorial codification relation.  The
    two claims must remain distinct: an unmapped or note-only Act citation is
    preserved here as a residual instead of being pointed at a guessed USC
    node, and a codified address is only a witness on this observation carrier.
    A typed note citation records an uncodified destination without pretending
    that the numbered USC section is an executable target.
    """

    act_name: str
    act_section: str
    origin_act_key: str = ""
    codified_address: LegalAddress | None = None
    note_citation: UscNoteCitation | None = None
    resolution_rule_id: str = ""
    resolution: ClauseASTUnderlyingActResolution = (
        ClauseASTUnderlyingActResolution.UNRESOLVED
    )

    def __post_init__(self) -> None:
        if not self.act_name.strip():
            raise ValueError("ClauseASTUnderlyingActTarget.act_name must be non-empty")
        if not self.act_section.strip():
            raise ValueError(
                "ClauseASTUnderlyingActTarget.act_section must be non-empty"
            )
        if not isinstance(self.resolution, ClauseASTUnderlyingActResolution):
            raise TypeError(
                "ClauseASTUnderlyingActTarget.resolution must be "
                "ClauseASTUnderlyingActResolution"
            )
        if self.resolution_rule_id and not self.resolution_rule_id.strip():
            raise ValueError(
                "ClauseASTUnderlyingActTarget.resolution_rule_id must be non-blank"
            )
        if self.resolution is ClauseASTUnderlyingActResolution.CODIFIED:
            if self.codified_address is None:
                raise ValueError(
                    "codified underlying-Act target must carry a USC address"
                )
            if self.note_citation is not None:
                raise ValueError(
                    "codified underlying-Act target cannot carry a USC note witness"
                )
        elif self.resolution is ClauseASTUnderlyingActResolution.UNCODIFIED:
            if self.note_citation is None:
                raise ValueError(
                    "uncodified underlying-Act target must carry a USC note witness"
                )
            if self.codified_address is not None:
                raise ValueError(
                    "uncodified underlying-Act target cannot carry a USC address"
                )
        elif self.resolution in {
            ClauseASTUnderlyingActResolution.AMBIGUOUS,
            ClauseASTUnderlyingActResolution.UNMAPPED,
        }:
            if not self.resolution_rule_id:
                raise ValueError(
                    "ambiguous or unmapped underlying-Act target must carry a "
                    "resolution rule"
                )
            if self.codified_address is not None or self.note_citation is not None:
                raise ValueError(
                    "ambiguous or unmapped underlying-Act target cannot carry a "
                    "codified or note witness"
                )
        elif self.codified_address is not None or self.note_citation is not None:
            raise ValueError(
                "unresolved underlying-Act target cannot carry a codified or note witness"
            )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "act_name": self.act_name,
            "act_section": self.act_section,
            "origin_act_key": self.origin_act_key,
            "codified_address": (
                str(self.codified_address) if self.codified_address is not None else ""
            ),
            "note_citation": (
                {
                    "address": str(self.note_citation.address),
                    "surface": self.note_citation.surface,
                }
                if self.note_citation is not None
                else None
            ),
            "resolution_rule_id": self.resolution_rule_id,
            "resolution": self.resolution.value,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class ClauseASTTemporalFrame:
    """Temporal/applicability riders copied from the typed operation source."""

    enacted: str = ""
    effective: str = ""
    expires: str = ""
    applicability: tuple[ScopePredicate, ...] = ()
    legal_status: str = ""

    @classmethod
    def from_operation(cls, operation: LegalOperation) -> "ClauseASTTemporalFrame":
        source = operation.source
        return cls(
            enacted=source.enacted if source is not None else "",
            effective=source.effective if source is not None else "",
            expires=source.expires if source is not None else "",
            applicability=tuple(operation.applicability),
            legal_status=source.legal_status if source is not None else "",
        )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "enacted": self.enacted,
            "effective": self.effective,
            "expires": self.expires,
            "applicability": [
                {"dimension": predicate.dimension, "includes": sorted(predicate.includes)}
                for predicate in self.applicability
            ],
            "legal_status": self.legal_status,
        }


@dataclass(frozen=True, slots=True)
class ClauseASTNode:
    """One immutable AST node, including residuals and child identity."""

    node_id: str
    kind: ClauseASTNodeKind
    parent_id: str
    source_span: ClauseASTSourceSpan
    target: ClauseASTTarget
    action: str = ""
    operation_id: str = ""
    sequence: int = 0
    group_id: str = ""
    payload: IRNode | None = None
    payload_digest: str = ""
    temporal: ClauseASTTemporalFrame = field(default_factory=ClauseASTTemporalFrame)
    child_ids: tuple[str, ...] = ()
    member_ids: tuple[str, ...] = ()
    exception_targets: tuple[LegalAddress, ...] = ()
    residual_rule_ids: tuple[str, ...] = ()
    # Source hierarchy is distinct from the execution parent (which remains the
    # document/instruction/operation containment above).  These IDs are derived
    # from the typed instruction identity path; they never authorize replay.
    source_parent_id: str = ""
    source_child_ids: tuple[str, ...] = ()
    # When a source-owned tree is available, this links the incumbent
    # instruction/operation observation to its source clause node.  It is an
    # evidence edge only; it never grants replay authority.
    source_node_id: str = ""

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "node_id": self.node_id,
            "kind": self.kind.value,
            "parent_id": self.parent_id,
            "source_span": self.source_span.to_jsonable(),
            "target": self.target.to_jsonable(),
            "action": self.action,
            "operation_id": self.operation_id,
            "sequence": self.sequence,
            "group_id": self.group_id,
            "payload_digest": self.payload_digest,
            "temporal": self.temporal.to_jsonable(),
            "child_ids": list(self.child_ids),
            "member_ids": list(self.member_ids),
            "exception_targets": [str(target) for target in self.exception_targets],
            "residual_rule_ids": list(self.residual_rule_ids),
            "source_parent_id": self.source_parent_id,
            "source_child_ids": list(self.source_child_ids),
            "source_node_id": self.source_node_id,
        }


@dataclass(frozen=True, slots=True)
class ClauseASTSourceNode:
    """One source-owned USLM clause node in the shadow parser lane.

    The node carries declarations and inherited scope from the source tree,
    not from a replayed operation.  ``source_role`` distinguishes a node that
    owns a target/action claim from a structural wrapper that only carries
    source hierarchy.  ``target`` is an observation of the parser-owned scope
    resolution; it is intentionally not an execution capability.
    ``exception_keys`` preserve the source exception algebra even when a
    title-qualified :class:`LegalAddress` cannot be formed safely.
    """

    node_id: str
    source_id: str
    parent_id: str
    source_kind: str
    source_role: ClauseASTSourceNodeRole
    sequence: int
    source_span: ClauseASTSourceSpan
    declared_target: ClauseASTTarget
    target: ClauseASTTarget
    actions: tuple[str, ...] = ()
    raw_text: str = ""
    payload: IRNode | None = None
    payload_digest: str = ""
    temporal: ClauseASTTemporalFrame = field(default_factory=ClauseASTTemporalFrame)
    structural_targets: ClauseASTStructuralTargetSet | None = None
    underlying_act_target: ClauseASTUnderlyingActTarget | None = None
    scope_witness_text: str = ""
    exception_targets: tuple[LegalAddress, ...] = ()
    exception_keys: tuple[str, ...] = ()
    shared_payload_group: str = ""
    child_ids: tuple[str, ...] = ()
    residual_rule_ids: tuple[str, ...] = ()

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "node_id": self.node_id,
            "source_id": self.source_id,
            "parent_id": self.parent_id,
            "source_kind": self.source_kind,
            "source_role": self.source_role.value,
            "sequence": self.sequence,
            "source_span": self.source_span.to_jsonable(),
            "declared_target": self.declared_target.to_jsonable(),
            "target": self.target.to_jsonable(),
            "actions": list(self.actions),
            "raw_text": self.raw_text,
            "payload_digest": self.payload_digest,
            "temporal": self.temporal.to_jsonable(),
            "structural_targets": (
                self.structural_targets.to_jsonable()
                if self.structural_targets is not None
                else None
            ),
            "underlying_act_target": (
                self.underlying_act_target.to_jsonable()
                if self.underlying_act_target is not None
                else None
            ),
            "scope_witness_text": self.scope_witness_text,
            "exception_targets": [str(target) for target in self.exception_targets],
            "exception_keys": list(self.exception_keys),
            "shared_payload_group": self.shared_payload_group,
            "child_ids": list(self.child_ids),
            "residual_rule_ids": list(self.residual_rule_ids),
        }


@dataclass(frozen=True, slots=True)
class ClauseASTSourceCoverage:
    """Closed census over source-tree nodes and their typed residuals."""

    nodes_total: int
    target_resolved: int
    target_unresolved: int
    target_claims: int
    target_claims_resolved: int
    target_claims_unresolved: int
    scope_containers: int
    explicit_targets: int
    inherited_targets: int
    source_spans_available: int
    source_spans_unavailable: int
    shared_payload_nodes: int
    dependencies: int
    underlying_act_targets: int
    underlying_act_codified: int
    underlying_act_unresolved: int
    underlying_act_uncodified: int
    underlying_act_ambiguous: int
    underlying_act_unmapped: int
    residual_counts: tuple[tuple[str, int], ...] = ()

    def __post_init__(self) -> None:
        numeric_fields = (
            ("nodes_total", self.nodes_total),
            ("target_resolved", self.target_resolved),
            ("target_unresolved", self.target_unresolved),
            ("target_claims", self.target_claims),
            ("target_claims_resolved", self.target_claims_resolved),
            ("target_claims_unresolved", self.target_claims_unresolved),
            ("scope_containers", self.scope_containers),
            ("explicit_targets", self.explicit_targets),
            ("inherited_targets", self.inherited_targets),
            ("source_spans_available", self.source_spans_available),
            ("source_spans_unavailable", self.source_spans_unavailable),
            ("shared_payload_nodes", self.shared_payload_nodes),
            ("dependencies", self.dependencies),
            ("underlying_act_targets", self.underlying_act_targets),
            ("underlying_act_codified", self.underlying_act_codified),
            ("underlying_act_unresolved", self.underlying_act_unresolved),
            ("underlying_act_uncodified", self.underlying_act_uncodified),
            ("underlying_act_ambiguous", self.underlying_act_ambiguous),
            ("underlying_act_unmapped", self.underlying_act_unmapped),
        )
        for name, value in numeric_fields:
            if type(value) is not int or value < 0:
                raise ValueError(
                    f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: "
                    f"{name} must be a non-negative integer"
                )
        if self.target_resolved + self.target_unresolved != self.nodes_total:
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: target counts "
                "do not conserve source-tree nodes"
            )
        if self.target_claims + self.scope_containers != self.nodes_total:
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: source-node roles "
                "do not conserve source-tree nodes"
            )
        if self.target_claims_resolved + self.target_claims_unresolved != self.target_claims:
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: target-claim counts "
                "do not conserve target-claim nodes"
            )
        if self.source_spans_available + self.source_spans_unavailable != self.nodes_total:
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: source-span counts "
                "do not conserve source-tree nodes"
            )
        if self.explicit_targets + self.inherited_targets > self.target_resolved:
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: target-origin counts "
                "exceed resolved targets"
            )
        if self.shared_payload_nodes > self.nodes_total:
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: shared-payload count "
                "exceeds source-tree nodes"
            )
        if (
            self.underlying_act_codified
            + self.underlying_act_uncodified
            + self.underlying_act_ambiguous
            + self.underlying_act_unmapped
            + self.underlying_act_unresolved
            != self.underlying_act_targets
        ):
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: underlying-Act "
                "resolution counts do not conserve carriers"
            )
        if self.underlying_act_targets > self.nodes_total:
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: underlying-Act "
                "carrier count exceeds source nodes"
            )
        residual_ids = tuple(rule_id for rule_id, _count in self.residual_counts)
        if any(not rule_id.strip() for rule_id in residual_ids):
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: residual rule id "
                "must be non-blank"
            )
        if len(residual_ids) != len(set(residual_ids)):
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: duplicate residual rule id"
            )
        for rule_id, count in self.residual_counts:
            if type(count) is not int or count < 0:
                raise ValueError(
                    f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: residual count "
                    f"for {rule_id!r} must be a non-negative integer"
                )

    @classmethod
    def from_tree(
        cls,
        nodes: Iterable[ClauseASTSourceNode],
        *,
        dependency_count: int,
    ) -> "ClauseASTSourceCoverage":
        node_tuple = tuple(nodes)
        residual_counts: dict[str, int] = {}
        for node in node_tuple:
            for rule_id in node.residual_rule_ids:
                residual_counts[rule_id] = residual_counts.get(rule_id, 0) + 1
        return cls(
            nodes_total=len(node_tuple),
            target_resolved=sum(node.target.address is not None for node in node_tuple),
            target_unresolved=sum(node.target.address is None for node in node_tuple),
            target_claims=sum(
                node.source_role is ClauseASTSourceNodeRole.TARGET_CLAIM
                for node in node_tuple
            ),
            target_claims_resolved=sum(
                node.source_role is ClauseASTSourceNodeRole.TARGET_CLAIM
                and node.target.address is not None
                for node in node_tuple
            ),
            target_claims_unresolved=sum(
                node.source_role is ClauseASTSourceNodeRole.TARGET_CLAIM
                and node.target.address is None
                for node in node_tuple
            ),
            scope_containers=sum(
                node.source_role is ClauseASTSourceNodeRole.SCOPE_CONTAINER
                for node in node_tuple
            ),
            explicit_targets=sum(
                node.target.origin is ClauseASTScopeOrigin.EXPLICIT for node in node_tuple
            ),
            inherited_targets=sum(
                node.target.origin is ClauseASTScopeOrigin.INHERITED for node in node_tuple
            ),
            source_spans_available=sum(node.source_span.available for node in node_tuple),
            source_spans_unavailable=sum(
                not node.source_span.available for node in node_tuple
            ),
            shared_payload_nodes=sum(
                bool(node.shared_payload_group) for node in node_tuple
            ),
            dependencies=dependency_count,
            underlying_act_targets=sum(
                node.underlying_act_target is not None for node in node_tuple
            ),
            underlying_act_codified=sum(
                node.underlying_act_target is not None
                and node.underlying_act_target.resolution
                is ClauseASTUnderlyingActResolution.CODIFIED
                for node in node_tuple
            ),
            underlying_act_unresolved=sum(
                node.underlying_act_target is not None
                and node.underlying_act_target.resolution
                is ClauseASTUnderlyingActResolution.UNRESOLVED
                for node in node_tuple
            ),
            underlying_act_uncodified=sum(
                node.underlying_act_target is not None
                and node.underlying_act_target.resolution
                is ClauseASTUnderlyingActResolution.UNCODIFIED
                for node in node_tuple
            ),
            underlying_act_ambiguous=sum(
                node.underlying_act_target is not None
                and node.underlying_act_target.resolution
                is ClauseASTUnderlyingActResolution.AMBIGUOUS
                for node in node_tuple
            ),
            underlying_act_unmapped=sum(
                node.underlying_act_target is not None
                and node.underlying_act_target.resolution
                is ClauseASTUnderlyingActResolution.UNMAPPED
                for node in node_tuple
            ),
            residual_counts=tuple(sorted(residual_counts.items())),
        )

    @property
    def target_resolution_fraction(self) -> float | None:
        return (
            self.target_resolved / self.nodes_total if self.nodes_total else None
        )

    @property
    def target_claim_resolution_fraction(self) -> float | None:
        return (
            self.target_claims_resolved / self.target_claims
            if self.target_claims
            else None
        )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "nodes_total": self.nodes_total,
            "target_resolved": self.target_resolved,
            "target_unresolved": self.target_unresolved,
            "target_resolution_fraction": (
                f"{self.target_resolution_fraction:.6f}"
                if self.target_resolution_fraction is not None
                else None
            ),
            "target_claims": self.target_claims,
            "target_claims_resolved": self.target_claims_resolved,
            "target_claims_unresolved": self.target_claims_unresolved,
            "target_claim_resolution_fraction": (
                f"{self.target_claim_resolution_fraction:.6f}"
                if self.target_claim_resolution_fraction is not None
                else None
            ),
            "scope_containers": self.scope_containers,
            "explicit_targets": self.explicit_targets,
            "inherited_targets": self.inherited_targets,
            "source_spans_available": self.source_spans_available,
            "source_spans_unavailable": self.source_spans_unavailable,
            "shared_payload_nodes": self.shared_payload_nodes,
            "dependencies": self.dependencies,
            "underlying_act_targets": self.underlying_act_targets,
            "underlying_act_codified": self.underlying_act_codified,
            "underlying_act_unresolved": self.underlying_act_unresolved,
            "underlying_act_uncodified": self.underlying_act_uncodified,
            "underlying_act_ambiguous": self.underlying_act_ambiguous,
            "underlying_act_unmapped": self.underlying_act_unmapped,
            "residual_counts": dict(self.residual_counts),
        }


@dataclass(frozen=True, slots=True)
class ClauseASTSourceTree:
    """A typed source-tree account used only by the ClauseAST shadow lane."""

    root_id: str
    statute_id: str
    source_artifact_id: str
    nodes: tuple[ClauseASTSourceNode, ...]
    dependencies: tuple["ClauseASTDependency", ...] = ()
    residual_rule_ids: tuple[str, ...] = ()
    replay_authorized: bool = False
    mode: str = "source_tree_shadow"

    def __post_init__(self) -> None:
        if self.replay_authorized:
            raise ValueError(
                f"{CLAUSE_AST_REPLAY_BLOCKED_RULE_ID}: source tree cannot authorize replay"
            )
        if not self.root_id.strip() or not self.statute_id.strip() or not self.source_artifact_id.strip():
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: source-tree identity "
                "fields must be non-blank"
            )
        ids = [node.node_id for node in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError(
                f"{CLAUSE_AST_IDENTITY_COLLISION_RULE_ID}: duplicate source-tree node id"
            )
        source_ids = [node.source_id for node in self.nodes]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError(
                f"{CLAUSE_AST_IDENTITY_COLLISION_RULE_ID}: duplicate source-tree source id"
            )
        node_by_id = dict(zip(ids, self.nodes, strict=True))
        sequences = [node.sequence for node in self.nodes]
        if len(sequences) != len(set(sequences)):
            raise ValueError(
                f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: source node sequence "
                "must be unique"
            )
        for node in self.nodes:
            if not node.node_id.strip() or not node.source_id.strip() or not node.source_kind.strip():
                raise ValueError(
                    f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: source node identity "
                    "fields must be non-blank"
                )
            if not isinstance(node.source_role, ClauseASTSourceNodeRole):
                raise TypeError(
                    f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: source node role "
                    "must be ClauseASTSourceNodeRole"
                )
            if type(node.sequence) is not int or node.sequence < 0:
                raise ValueError(
                    f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: source node sequence "
                    "must be a non-negative integer"
                )
            if node.source_span.source_artifact_id != self.source_artifact_id:
                raise ValueError(
                    f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: source span artifact "
                    "does not match source tree artifact"
                )
            if node.parent_id != self.root_id and node.parent_id not in node_by_id:
                raise ValueError(
                    f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: source node parent "
                    f"{node.parent_id!r} is not present"
                )
            if node.parent_id == node.node_id:
                raise ValueError(
                    f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: source node cannot "
                    "parent itself"
                )
            if len(node.child_ids) != len(set(node.child_ids)):
                raise ValueError(
                    f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: duplicate child id "
                    f"under {node.node_id!r}"
                )
            for child_id in node.child_ids:
                child = node_by_id.get(child_id)
                if child is None:
                    raise ValueError(
                        f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: child {child_id!r} "
                        f"under {node.node_id!r} is not present"
                    )
                if child.parent_id != node.node_id:
                    raise ValueError(
                        f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: child {child_id!r} "
                        "does not point back to its source parent"
                    )
        for node in self.nodes:
            if node.parent_id == self.root_id:
                continue
            parent = node_by_id[node.parent_id]
            if node.node_id not in parent.child_ids:
                raise ValueError(
                    f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: source parent "
                    f"{parent.node_id!r} omits child {node.node_id!r}"
                )
            seen: set[str] = set()
            cursor = node
            while cursor.parent_id != self.root_id:
                if cursor.node_id in seen:
                    raise ValueError(
                        f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: source parent "
                        "cycle detected"
                    )
                seen.add(cursor.node_id)
                cursor = node_by_id[cursor.parent_id]
        for dependency in self.dependencies:
            if dependency.predecessor_id not in node_by_id:
                raise ValueError(
                    f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: dependency predecessor "
                    f"{dependency.predecessor_id!r} is not present"
                )
            if dependency.successor_id not in node_by_id:
                raise ValueError(
                    f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: dependency successor "
                    f"{dependency.successor_id!r} is not present"
                )
            if dependency.predecessor_id == dependency.successor_id:
                raise ValueError(
                    f"{CLAUSE_AST_SOURCE_TREE_INVARIANT_RULE_ID}: dependency cannot "
                    "self-reference"
                )

    @property
    def node_by_id(self) -> Mapping[str, ClauseASTSourceNode]:
        return {node.node_id: node for node in self.nodes}

    @property
    def node_by_source_id(self) -> Mapping[str, ClauseASTSourceNode]:
        return {node.source_id: node for node in self.nodes}

    @property
    def coverage(self) -> ClauseASTSourceCoverage:
        return ClauseASTSourceCoverage.from_tree(
            self.nodes,
            dependency_count=len(self.dependencies),
        )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "root_id": self.root_id,
            "statute_id": self.statute_id,
            "source_artifact_id": self.source_artifact_id,
            "mode": self.mode,
            "replay_authorized": False,
            "nodes": [node.to_jsonable() for node in self.nodes],
            "dependencies": [edge.to_jsonable() for edge in self.dependencies],
            "coverage": self.coverage.to_jsonable(),
            "residual_rule_ids": list(self.residual_rule_ids),
            "truth_claim": "clause_ast_source_tree_shadow_not_replay_authority",
        }


@dataclass(frozen=True, slots=True)
class ClauseASTDependency:
    """A witnessed source-order predecessor edge."""

    predecessor_id: str
    successor_id: str
    rule_id: str
    source_span: tuple[int, int] | None = None

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "predecessor_id": self.predecessor_id,
            "successor_id": self.successor_id,
            "rule_id": self.rule_id,
            "source_span": list(self.source_span) if self.source_span is not None else None,
        }


@dataclass(frozen=True, slots=True)
class ClauseAST:
    """Shadow AST plus explicit no-authority contract."""

    statute_id: str
    source_artifact_id: str
    root_id: str
    nodes: tuple[ClauseASTNode, ...]
    dependencies: tuple[ClauseASTDependency, ...]
    residual_rule_ids: tuple[str, ...]
    replay_authorized: bool = False
    mode: str = "shadow"
    source_tree: ClauseASTSourceTree | None = None

    def __post_init__(self) -> None:
        if self.replay_authorized:
            raise ValueError(f"{CLAUSE_AST_REPLAY_BLOCKED_RULE_ID}: shadow AST cannot authorize replay")
        ids = [node.node_id for node in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("ClauseAST node ids must be unique")

    @property
    def node_by_id(self) -> Mapping[str, ClauseASTNode]:
        return {node.node_id: node for node in self.nodes}

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "statute_id": self.statute_id,
            "source_artifact_id": self.source_artifact_id,
            "root_id": self.root_id,
            "mode": self.mode,
            "replay_authorized": self.replay_authorized,
            "nodes": [node.to_jsonable() for node in self.nodes],
            "dependencies": [edge.to_jsonable() for edge in self.dependencies],
            "residual_rule_ids": list(self.residual_rule_ids),
            "source_tree": (
                self.source_tree.to_jsonable() if self.source_tree is not None else None
            ),
            "truth_claim": "clause_ast_shadow_observation_not_replay_authority",
        }


@dataclass(frozen=True, slots=True)
class ClauseASTParityRow:
    """One instruction-level shadow comparison row."""

    instruction_id: str
    ast_node_id: str
    status: ClauseASTParityStatus
    rule_id: str
    incumbent_target: str = ""
    ast_target: str = ""
    incumbent_action: str = ""
    ast_action: str = ""
    detail: str = ""

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "instruction_id": self.instruction_id,
            "ast_node_id": self.ast_node_id,
            "status": self.status.value,
            "rule_id": self.rule_id,
            "incumbent_target": self.incumbent_target,
            "ast_target": self.ast_target,
            "incumbent_action": self.incumbent_action,
            "ast_action": self.ast_action,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class ClauseASTShadowResult:
    """AST and parity rows; the result is never executable."""

    ast: ClauseAST
    parity: tuple[ClauseASTParityRow, ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if self.replay_authorized or self.ast.replay_authorized:
            raise ValueError(f"{CLAUSE_AST_REPLAY_BLOCKED_RULE_ID}: shadow result cannot authorize replay")

    @property
    def exact_count(self) -> int:
        return sum(row.status is ClauseASTParityStatus.EXACT for row in self.parity)

    @property
    def residual_count(self) -> int:
        return sum(row.status is ClauseASTParityStatus.RESIDUAL for row in self.parity)

    @property
    def divergent_count(self) -> int:
        return sum(row.status is ClauseASTParityStatus.DIVERGENT for row in self.parity)

    @property
    def parity_fraction(self) -> float | None:
        return self.exact_count / len(self.parity) if self.parity else None

    @property
    def source_coverage(self) -> ClauseASTSourceCoverage | None:
        return self.ast.source_tree.coverage if self.ast.source_tree is not None else None

    def to_jsonable(self) -> dict[str, JsonValue | float]:
        return {
            "ast": self.ast.to_jsonable(),
            "parity": [row.to_jsonable() for row in self.parity],
            "exact_count": self.exact_count,
            "residual_count": self.residual_count,
            "divergent_count": self.divergent_count,
            "parity_fraction": self.parity_fraction,
            "source_coverage": (
                self.source_coverage.to_jsonable()
                if self.source_coverage is not None
                else None
            ),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class ClauseASTShadowCensus:
    """Closed, observation-only aggregate over source-tree shadow results.

    This carrier is deliberately separate from parity accuracy or replay
    authorization.  It counts every supplied shadow, including repeated source
    nodes, and records duplicate source-node identities as a residual instead of
    collapsing them into a seemingly unique denominator.  The aggregate is the
    accounting seam needed for a held-out target-resolution census; it does not
    declare the Stage 4 threshold passed.
    """

    shadows_total: int
    source_trees_total: int
    source_node_occurrences: int
    source_node_unique_occurrences: int
    source_node_duplicate_occurrences: int
    target_resolved: int
    target_unresolved: int
    target_claims: int
    target_claims_resolved: int
    target_claims_unresolved: int
    scope_containers: int
    explicit_targets: int
    inherited_targets: int
    source_spans_available: int
    source_spans_unavailable: int
    shared_payload_nodes: int
    dependencies: int
    underlying_act_targets: int
    underlying_act_codified: int
    underlying_act_unresolved: int
    underlying_act_uncodified: int
    underlying_act_ambiguous: int
    underlying_act_unmapped: int
    parity_rows: int
    parity_exact: int
    parity_residual: int
    parity_divergent: int
    residual_rule_counts: tuple[tuple[str, int], ...] = ()
    duplicate_source_node_keys: tuple[str, ...] = ()
    replay_authorized: bool = False
    rule_id: str = CLAUSE_AST_CENSUS_RULE_ID

    def __post_init__(self) -> None:
        if self.replay_authorized:
            raise ValueError(
                f"{CLAUSE_AST_REPLAY_BLOCKED_RULE_ID}: shadow census cannot authorize replay"
            )
        numeric_fields = (
            ("shadows_total", self.shadows_total),
            ("source_trees_total", self.source_trees_total),
            ("source_node_occurrences", self.source_node_occurrences),
            ("source_node_unique_occurrences", self.source_node_unique_occurrences),
            ("source_node_duplicate_occurrences", self.source_node_duplicate_occurrences),
            ("target_resolved", self.target_resolved),
            ("target_unresolved", self.target_unresolved),
            ("target_claims", self.target_claims),
            ("target_claims_resolved", self.target_claims_resolved),
            ("target_claims_unresolved", self.target_claims_unresolved),
            ("scope_containers", self.scope_containers),
            ("explicit_targets", self.explicit_targets),
            ("inherited_targets", self.inherited_targets),
            ("source_spans_available", self.source_spans_available),
            ("source_spans_unavailable", self.source_spans_unavailable),
            ("shared_payload_nodes", self.shared_payload_nodes),
            ("dependencies", self.dependencies),
            ("underlying_act_targets", self.underlying_act_targets),
            ("underlying_act_codified", self.underlying_act_codified),
            ("underlying_act_unresolved", self.underlying_act_unresolved),
            ("underlying_act_uncodified", self.underlying_act_uncodified),
            ("underlying_act_ambiguous", self.underlying_act_ambiguous),
            ("underlying_act_unmapped", self.underlying_act_unmapped),
            ("parity_rows", self.parity_rows),
            ("parity_exact", self.parity_exact),
            ("parity_residual", self.parity_residual),
            ("parity_divergent", self.parity_divergent),
        )
        for name, value in numeric_fields:
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.source_node_duplicate_occurrences != (
            self.source_node_occurrences - self.source_node_unique_occurrences
        ):
            raise ValueError(
                f"{CLAUSE_AST_CENSUS_DUPLICATE_NODE_RULE_ID}: duplicate count mismatch"
            )
        if self.parity_exact + self.parity_residual + self.parity_divergent != self.parity_rows:
            raise ValueError(
                f"{CLAUSE_AST_CENSUS_RULE_ID}: parity counts do not conserve rows"
            )
        if self.target_resolved + self.target_unresolved != self.source_node_occurrences:
            raise ValueError(
                f"{CLAUSE_AST_CENSUS_RULE_ID}: source target counts do not conserve "
                "source occurrences"
            )
        if self.target_claims + self.scope_containers != self.source_node_occurrences:
            raise ValueError(
                f"{CLAUSE_AST_CENSUS_RULE_ID}: source-node role counts do not "
                "conserve source occurrences"
            )
        if self.target_claims_resolved + self.target_claims_unresolved != self.target_claims:
            raise ValueError(
                f"{CLAUSE_AST_CENSUS_RULE_ID}: target-claim counts do not conserve "
                "target claims"
            )
        if (
            self.underlying_act_codified
            + self.underlying_act_uncodified
            + self.underlying_act_ambiguous
            + self.underlying_act_unmapped
            + self.underlying_act_unresolved
            != self.underlying_act_targets
        ):
            raise ValueError(
                f"{CLAUSE_AST_CENSUS_RULE_ID}: underlying-Act resolution counts "
                "do not conserve carriers"
            )
        if self.underlying_act_targets > self.source_node_occurrences:
            raise ValueError(
                f"{CLAUSE_AST_CENSUS_RULE_ID}: underlying-Act carrier count "
                "exceeds source occurrences"
            )

    @classmethod
    def from_shadows(
        cls,
        shadows: Iterable[ClauseASTShadowResult],
    ) -> "ClauseASTShadowCensus":
        """Aggregate shadows without dropping duplicate or source-less lanes."""

        shadow_tuple = tuple(shadows)
        source_trees = tuple(
            shadow.ast.source_tree
            for shadow in shadow_tuple
            if shadow.ast.source_tree is not None
        )
        source_nodes = tuple(
            (tree.source_artifact_id, node.node_id)
            for tree in source_trees
            for node in tree.nodes
        )
        source_node_counts: dict[tuple[str, str], int] = {}
        for key in source_nodes:
            source_node_counts[key] = source_node_counts.get(key, 0) + 1
        duplicate_keys = tuple(
            sorted(
                f"{artifact_id}\x00{node_id}"
                for (artifact_id, node_id), count in source_node_counts.items()
                if count > 1
            )
        )
        coverage = tuple(tree.coverage for tree in source_trees)
        residual_counts: dict[str, int] = {}
        for item in coverage:
            for rule_id, count in item.residual_counts:
                residual_counts[rule_id] = residual_counts.get(rule_id, 0) + count
        return cls(
            shadows_total=len(shadow_tuple),
            source_trees_total=len(source_trees),
            source_node_occurrences=len(source_nodes),
            source_node_unique_occurrences=len(source_node_counts),
            source_node_duplicate_occurrences=(
                len(source_nodes) - len(source_node_counts)
            ),
            target_resolved=sum(item.target_resolved for item in coverage),
            target_unresolved=sum(item.target_unresolved for item in coverage),
            target_claims=sum(item.target_claims for item in coverage),
            target_claims_resolved=sum(
                item.target_claims_resolved for item in coverage
            ),
            target_claims_unresolved=sum(
                item.target_claims_unresolved for item in coverage
            ),
            scope_containers=sum(item.scope_containers for item in coverage),
            explicit_targets=sum(item.explicit_targets for item in coverage),
            inherited_targets=sum(item.inherited_targets for item in coverage),
            source_spans_available=sum(item.source_spans_available for item in coverage),
            source_spans_unavailable=sum(
                item.source_spans_unavailable for item in coverage
            ),
            shared_payload_nodes=sum(item.shared_payload_nodes for item in coverage),
            dependencies=sum(item.dependencies for item in coverage),
            underlying_act_targets=sum(
                item.underlying_act_targets for item in coverage
            ),
            underlying_act_codified=sum(
                item.underlying_act_codified for item in coverage
            ),
            underlying_act_unresolved=sum(
                item.underlying_act_unresolved for item in coverage
            ),
            underlying_act_uncodified=sum(
                item.underlying_act_uncodified for item in coverage
            ),
            underlying_act_ambiguous=sum(
                item.underlying_act_ambiguous for item in coverage
            ),
            underlying_act_unmapped=sum(
                item.underlying_act_unmapped for item in coverage
            ),
            parity_rows=sum(len(shadow.parity) for shadow in shadow_tuple),
            parity_exact=sum(shadow.exact_count for shadow in shadow_tuple),
            parity_residual=sum(shadow.residual_count for shadow in shadow_tuple),
            parity_divergent=sum(shadow.divergent_count for shadow in shadow_tuple),
            residual_rule_counts=tuple(sorted(residual_counts.items())),
            duplicate_source_node_keys=duplicate_keys,
        )

    @property
    def target_resolution_fraction(self) -> float | None:
        denominator = self.target_resolved + self.target_unresolved
        return self.target_resolved / denominator if denominator else None

    @property
    def target_claim_resolution_fraction(self) -> float | None:
        denominator = self.target_claims
        return self.target_claims_resolved / denominator if denominator else None

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "shadows_total": self.shadows_total,
            "source_trees_total": self.source_trees_total,
            "source_node_occurrences": self.source_node_occurrences,
            "source_node_unique_occurrences": self.source_node_unique_occurrences,
            "source_node_duplicate_occurrences": self.source_node_duplicate_occurrences,
            "duplicate_source_node_keys": list(self.duplicate_source_node_keys),
            "target_resolved": self.target_resolved,
            "target_unresolved": self.target_unresolved,
            "target_resolution_fraction": (
                f"{self.target_resolution_fraction:.6f}"
                if self.target_resolution_fraction is not None
                else None
            ),
            "target_claims": self.target_claims,
            "target_claims_resolved": self.target_claims_resolved,
            "target_claims_unresolved": self.target_claims_unresolved,
            "target_claim_resolution_fraction": (
                f"{self.target_claim_resolution_fraction:.6f}"
                if self.target_claim_resolution_fraction is not None
                else None
            ),
            "scope_containers": self.scope_containers,
            "explicit_targets": self.explicit_targets,
            "inherited_targets": self.inherited_targets,
            "source_spans_available": self.source_spans_available,
            "source_spans_unavailable": self.source_spans_unavailable,
            "shared_payload_nodes": self.shared_payload_nodes,
            "dependencies": self.dependencies,
            "underlying_act_targets": self.underlying_act_targets,
            "underlying_act_codified": self.underlying_act_codified,
            "underlying_act_unresolved": self.underlying_act_unresolved,
            "underlying_act_uncodified": self.underlying_act_uncodified,
            "underlying_act_ambiguous": self.underlying_act_ambiguous,
            "underlying_act_unmapped": self.underlying_act_unmapped,
            "parity_rows": self.parity_rows,
            "parity_exact": self.parity_exact,
            "parity_residual": self.parity_residual,
            "parity_divergent": self.parity_divergent,
            "residual_rule_counts": dict(self.residual_rule_counts),
            "replay_authorized": False,
            "truth_claim": "clause_ast_shadow_census_not_replay_authority",
        }


@dataclass(frozen=True, slots=True)
class ClauseASTShadowGate:
    """Integer-exact held-out gate for the ClauseAST shadow migration.

    The gate is deliberately an evidence carrier, not a promotion capability.
    It accepts a census only when the source-occurrence denominator is unique,
    typed target-claim and structural-container roles conserve that denominator,
    and the resolved target-claim count reaches the required integer percentage.
    Repeated source identities block the gate instead of being silently
    deduplicated into a favourable ratio.  A passing gate therefore says only
    that this census met its declared threshold; the AST remains replay-blocked
    until a separate promotion decision supplies the canonical parser and
    execution proof.
    """

    status: ClauseASTShadowGateStatus
    source_node_unique_occurrences: int
    target_claim_unique_occurrences: int
    target_resolved_unique: int
    target_unresolved_unique: int
    minimum_unique_occurrences: int
    required_resolution_percent: int
    reason: str
    replay_authorized: bool = False
    rule_id: str = CLAUSE_AST_GATE_RULE_ID

    def __post_init__(self) -> None:
        if not isinstance(self.status, ClauseASTShadowGateStatus):
            raise TypeError("ClauseASTShadowGate.status must be ClauseASTShadowGateStatus")
        for name, value in (
            ("source_node_unique_occurrences", self.source_node_unique_occurrences),
            ("target_claim_unique_occurrences", self.target_claim_unique_occurrences),
            ("target_resolved_unique", self.target_resolved_unique),
            ("target_unresolved_unique", self.target_unresolved_unique),
            ("minimum_unique_occurrences", self.minimum_unique_occurrences),
            ("required_resolution_percent", self.required_resolution_percent),
        ):
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.minimum_unique_occurrences <= 0:
            raise ValueError("minimum_unique_occurrences must be positive")
        if (
            self.required_resolution_percent < 0
            or self.required_resolution_percent > 100
        ):
            raise ValueError("required_resolution_percent must be in [0, 100]")
        if (
            self.status is not ClauseASTShadowGateStatus.BLOCKED
            and self.target_resolved_unique + self.target_unresolved_unique
            > self.target_claim_unique_occurrences
        ):
            raise ValueError(
                f"{CLAUSE_AST_GATE_RULE_ID}: target counts exceed unique target claims"
            )
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("ClauseASTShadowGate.reason must be non-empty")
        if self.replay_authorized:
            raise ValueError(
                f"{CLAUSE_AST_REPLAY_BLOCKED_RULE_ID}: shadow gate cannot authorize replay"
            )

    @property
    def target_total_unique(self) -> int:
        return self.target_resolved_unique + self.target_unresolved_unique

    @property
    def threshold_met(self) -> bool:
        """Return the declared percentage test without floating-point rounding."""

        denominator = self.target_total_unique
        return (
            denominator > 0
            and self.target_resolved_unique * 100
            >= self.required_resolution_percent * denominator
        )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "status": self.status.value,
            "source_node_unique_occurrences": self.source_node_unique_occurrences,
            "target_claim_unique_occurrences": self.target_claim_unique_occurrences,
            "target_resolved_unique": self.target_resolved_unique,
            "target_unresolved_unique": self.target_unresolved_unique,
            "target_total_unique": self.target_total_unique,
            "minimum_unique_occurrences": self.minimum_unique_occurrences,
            "required_resolution_percent": self.required_resolution_percent,
            "threshold_met": self.threshold_met,
            "reason": self.reason,
            "replay_authorized": False,
            "truth_claim": "clause_ast_shadow_gate_not_replay_authority",
        }


def evaluate_clause_ast_shadow_gate(
    census: ClauseASTShadowCensus,
    *,
    minimum_unique_occurrences: int = 100,
    required_resolution_percent: int = 95,
) -> ClauseASTShadowGate:
    """Evaluate the declared Stage 4 target-resolution gate.

    The default threshold mirrors the reconciled plan's 95% held-out target
    resolution requirement.  This function never promotes an AST, reorders an
    operation, or authorizes replay; it emits a typed blocked/insufficient/pass
    account for a caller's evidence dossier.
    """

    if not isinstance(census, ClauseASTShadowCensus):
        raise TypeError("evaluate_clause_ast_shadow_gate requires ClauseASTShadowCensus")
    if type(minimum_unique_occurrences) is not int or minimum_unique_occurrences <= 0:
        raise ValueError("minimum_unique_occurrences must be a positive integer")
    if (
        type(required_resolution_percent) is not int
        or required_resolution_percent < 0
        or required_resolution_percent > 100
    ):
        raise ValueError("required_resolution_percent must be an integer in [0, 100]")

    unique = census.source_node_unique_occurrences
    target_claim_unique = census.target_claims
    resolved = census.target_claims_resolved
    unresolved = census.target_claims_unresolved
    if census.source_node_duplicate_occurrences:
        status = ClauseASTShadowGateStatus.BLOCKED
        reason = (
            f"{CLAUSE_AST_GATE_BLOCKED_RULE_ID}: duplicate source-node identities "
            "must be resolved before a unique held-out denominator can be admitted"
        )
    elif census.source_node_occurrences != unique:
        status = ClauseASTShadowGateStatus.BLOCKED
        reason = (
            f"{CLAUSE_AST_GATE_BLOCKED_RULE_ID}: source occurrence and unique "
            "counts disagree"
        )
    elif census.target_claims + census.scope_containers != unique:
        status = ClauseASTShadowGateStatus.BLOCKED
        reason = (
            f"{CLAUSE_AST_GATE_BLOCKED_RULE_ID}: source-node role counts do not "
            "conserve the unique source-occurrence denominator"
        )
    elif resolved + unresolved != target_claim_unique:
        status = ClauseASTShadowGateStatus.BLOCKED
        reason = (
            f"{CLAUSE_AST_GATE_BLOCKED_RULE_ID}: target-claim counts do not "
            "conserve the unique target-claim denominator"
        )
    elif target_claim_unique < minimum_unique_occurrences:
        status = ClauseASTShadowGateStatus.INSUFFICIENT
        reason = (
            f"{CLAUSE_AST_GATE_RULE_ID}: held-out census has {target_claim_unique} "
            f"unique target claims; {minimum_unique_occurrences} are required"
        )
    elif resolved * 100 < required_resolution_percent * target_claim_unique:
        status = ClauseASTShadowGateStatus.BLOCKED
        reason = (
            f"{CLAUSE_AST_GATE_BLOCKED_RULE_ID}: resolved {resolved}/"
            f"{target_claim_unique} unique target claims, "
            f"below the {required_resolution_percent}% threshold"
        )
    else:
        status = ClauseASTShadowGateStatus.PASS
        reason = (
            f"{CLAUSE_AST_GATE_RULE_ID}: resolved {resolved}/{target_claim_unique} "
            f"unique target claims at or above the {required_resolution_percent}% threshold"
        )
    return ClauseASTShadowGate(
        status=status,
        source_node_unique_occurrences=unique,
        target_claim_unique_occurrences=target_claim_unique,
        target_resolved_unique=resolved,
        target_unresolved_unique=unresolved,
        minimum_unique_occurrences=minimum_unique_occurrences,
        required_resolution_percent=required_resolution_percent,
        reason=reason,
    )


def _source_span(
    instruction: USAmendmentInstruction,
    operation: LegalOperation | None,
    *,
    source_artifact_id: str,
) -> ClauseASTSourceSpan:
    witness: ParseWitness | None = (
        operation.parse_witness if operation is not None else instruction.parse_witness
    )
    anchor: SourceAnchor | None = (
        operation.source.source_anchor
        if operation is not None and operation.source is not None
        else None
    )
    return ClauseASTSourceSpan(
        source_artifact_id=source_artifact_id,
        token_span=witness.source_span if witness is not None else None,
        byte_span=(
            (anchor.byte_offset, anchor.byte_offset + anchor.byte_len)
            if anchor is not None
            else None
        ),
        raw_text=instruction.raw_text or (operation.raw_text if operation is not None else ""),
    )


def _payload_digest(payload: IRNode | None) -> str:
    if payload is None:
        return ""
    return "sha256:" + hashlib.sha256(
        canonical_json_bytes(payload.to_jsonable_dict())
    ).hexdigest()


def _source_tree_scope_stack(address: LegalAddress | None) -> tuple[LegalAddress, ...]:
    """Build the explicit source scope stack without consulting live state."""

    return _scope_stack(address)


def _source_tree_has_owned_action(element: ET.Element) -> bool:
    """Whether an element owns an amendatory action outside child units.

    ``_amending_actions(element)`` includes descendant operations.  A parent
    source wrapper therefore cannot be treated as a target claim merely because
    a child carries an action.  Excluding structural unit children mirrors the
    incumbent target-scan boundary and gives the source node a typed role without
    changing any operation or replay authority.
    """

    excluded_actions = {
        action
        for child in _amendatory_unit_children(element)
        for action in child.iter()
        if _localname(action.tag) == "amendingAction"
    }
    return any(
        _localname(action.tag) == "amendingAction" and action not in excluded_actions
        for action in element.iter()
    )


def _source_tree_underlying_act_target(
    raw_text: str,
    *,
    element: ET.Element,
    codified_address: LegalAddress | None,
    witness: NonPositiveTargetWitness | None,
) -> ClauseASTUnderlyingActTarget | None:
    """Build the source-owned underlying-Act carrier, without granting authority.

    The named-Act parser is the same typed recognizer used by the incumbent
    non-positive resolver.  The carrier records the Act citation and, when the
    incumbent typed resolver proved one, its codified USC witness.  It never
    consults a live tree or the amending Public Law's classification row as a
    fallback.
    """

    if not raw_text or not _source_tree_has_owned_action(element):
        return None
    citation = parse_named_act_citation(raw_text)
    if citation is None:
        return None
    note_citation = parse_usc_note_cite(raw_text)
    resolution_rule_id = witness.rule_id if witness is not None else ""
    if (
        codified_address is None
        and witness is not None
        and witness.address is not None
        and witness.resolve_status is not NonPositiveResolveStatus.DISAGREE
        and witness.rule_id
        not in {RULE_PAREN_HREF_DISAGREE, RULE_TABLE3_HREF_DISAGREE}
    ):
        # The amendatory write no longer copies this classification onto
        # LegalOperation.target. The USC address remains on this witness.
        codified_address = witness.address
    if note_citation is not None:
        # The typed note witness is the stronger source-owned statement: a note
        # citation is not a codified body landing, even when another recovery
        # lane happened to supply an address for the same source span.
        codified_address = None
        resolution = ClauseASTUnderlyingActResolution.UNCODIFIED
    elif codified_address is not None:
        resolution = ClauseASTUnderlyingActResolution.CODIFIED
    elif witness is not None and witness.rule_id == ACT_NAME_AMBIGUOUS_FINDING_RULE_ID:
        resolution = ClauseASTUnderlyingActResolution.AMBIGUOUS
    elif (
        witness is not None
        and witness.resolve_status is NonPositiveResolveStatus.UNMAPPED
    ):
        resolution = ClauseASTUnderlyingActResolution.UNMAPPED
    else:
        resolution = ClauseASTUnderlyingActResolution.UNRESOLVED
    return ClauseASTUnderlyingActTarget(
        act_name=citation.act_name,
        act_section=citation.act_section,
        origin_act_key=citation.origin_act_key,
        codified_address=codified_address,
        note_citation=note_citation,
        resolution_rule_id=resolution_rule_id,
        resolution=resolution,
    )


def _source_tree_named_act_witness(
    raw_text: str,
    *,
    element: ET.Element,
) -> NonPositiveTargetWitness | None:
    """Carry the incumbent named-Act resolver's terminal finding as evidence.

    This is deliberately an observation-only call.  It reuses the existing
    non-positive resolver for its typed outcome and rule id, but never replaces
    the source-tree target, broadens scope, or supplies replay authority.
    """

    if not raw_text or not _source_tree_has_owned_action(element):
        return None
    if parse_named_act_citation(raw_text) is None:
        return None
    return resolve_nonpositive_target(
        raw_text=raw_text,
        act_name_source=raw_text,
    )


def _source_tree_classification_target(
    element: ET.Element,
    *,
    section: ET.Element | None,
    source_scope_text: str,
    existing_target: LegalAddress | None,
) -> LegalAddress | None:
    """Thread one source-section classification title into a relative head.

    A USLM section may carry a typed ``/us/usc/tN/sM`` classification ref while
    its prose says ``Section M ... of the Internal Revenue Code`` rather than
    ``of title N``.  The incumbent classifier already owns this exact
    same-section join.  Reuse it as a source-tree observation; a missing or
    multi-title classification remains unresolved and no live-tree or first
    match fallback is introduced.
    """

    if section is None:
        return None
    title = _inherited_title_from_section_classification(section, source_scope_text)
    if not title:
        return None
    classified = parse_relative_usc_target(source_scope_text, inherited_title=title)
    if classified is None:
        return None
    if existing_target is None:
        return classified
    if (
        classified.path[:2] == existing_target.path[:2]
        and len(classified.path) > len(existing_target.path)
    ):
        return classified
    return None


def _source_tree_container_scope(
    element: ET.Element,
    *,
    source_scope_text: str,
) -> LegalAddress | None:
    """Carry one canonical USC container scope from a source-owned chapeau.

    A chapter/subchapter/part chapeau can be the placement scope for nested
    section operations without itself naming a section.  The incumbent
    ``parse_usc_container_target`` recognizer owns this grammar; this bridge
    records its typed address in the observation tree only.  It never treats a
    container scope as a child target or searches the live USC tree.
    """

    exclusions = _amendatory_unit_children(element)
    target_phrase, target_href = _first_usc_ref(element, exclude=exclusions)
    if target_phrase or target_href:
        parsed = parse_usc_container_target(target_phrase, target_href)
        if parsed is not None:
            return parsed
    return parse_usc_container_target(source_scope_text)


def _source_tree_container_relative_target(
    source_scope_text: str,
    *,
    parent_scope: LegalAddress | None,
) -> LegalAddress | None:
    """Resolve one relative section under a proved container title.

    A container chapeau proves a title coordinate for descendants, but it does
    not itself authorize a child mutation.  Reuse the incumbent relative USC
    grammar with that explicit title only when the child prose proves a section
    target; container/table prose remains unresolved.
    """

    if parent_scope is None or not parent_scope.path:
        return None
    if parent_scope.path[0][0] != "title":
        return None
    return parse_relative_usc_target(
        source_scope_text,
        inherited_title=parent_scope.path[0][1],
    )


def _source_tree_resolve_typed_own_target(
    element: ET.Element,
    *,
    source_scope_text: str,
    statute_id: str,
) -> LegalAddress | None:
    """Reuse the incumbent typed resolver for a source-owned unresolved target.

    ``_unit_own_target`` deliberately handles ordinary positive-law prose and
    hrefs.  The incumbent ``_resolve_target`` additionally owns the
    non-positive Act-section → USC lane.  This bridge calls it only with the
    exact source unit's own ref/prose, with classification and inherited-title
    fallbacks disabled; a missing/ambiguous Act row therefore remains unresolved
    instead of becoming a first-match or Public-Law-classification guess.
    """

    exclusions = _amendatory_unit_children(element)
    target_phrase, target_href = _first_usc_ref(element, exclude=exclusions)
    named_act = parse_named_act_citation(source_scope_text) is not None
    if not target_phrase and not target_href and not named_act:
        return None
    instruction_id = (element.get("identifier") or element.get("id") or "").strip()
    address, _status = _resolve_target(
        target_phrase,
        target_href,
        raw_text=source_scope_text if named_act else "",
        instruction_id=instruction_id,
        statute_id=statute_id,
    )
    if address is None or not named_act:
        return address
    # The named-Act Table III join may prove only the section while the same
    # source formula carries a typed ``(N U.S.C. M(subunit))`` parenthetical.
    # Refine only when both channels prove the same title/section prefix; a
    # disagreement remains on the conservative Table III section address.
    parenthetical = parse_usc_paren_cite(source_scope_text)
    if (
        parenthetical is not None
        and len(address.path) >= 2
        and len(parenthetical.path) >= 2
        and parenthetical.path[:2] == address.path[:2]
    ):
        return parenthetical
    return address


def _source_tree_parenthetical_candidates(
    source_scope_text: str,
) -> tuple[LegalAddress, ...]:
    """Carry unquoted USC parenthetical targets proved by the source parser.

    ``source_scope_text`` is the owning unit's shallow, quoted-payload-free
    surface.  The non-positive parser owns citation multiplicity; this helper
    only transports its typed result into the observation tree.  A single
    candidate is safe to admit as the unit's explicit source target.  A set of
    candidates remains unresolved and is carried for later adjudication.
    """

    return parse_usc_paren_cites(source_scope_text)


def _source_tree_target(
    address: LegalAddress | None,
    *,
    origin: ClauseASTScopeOrigin,
    inherited_from: str = "",
    resolution_rule_id: str = "",
) -> ClauseASTTarget:
    if address is None:
        return ClauseASTTarget(address=None, origin=ClauseASTScopeOrigin.UNRESOLVED)
    return ClauseASTTarget(
        address=address,
        candidates=(address,),
        origin=origin,
        inherited_from=inherited_from,
        scope_stack=_source_tree_scope_stack(address),
        resolution_rule_id=resolution_rule_id
        or (
            CLAUSE_AST_SOURCE_TREE_PARENT_RULE_ID
            if origin is ClauseASTScopeOrigin.INHERITED
            else ""
        ),
    )


def _source_tree_target_list_candidates(
    raw_text: str,
    *,
    base_address: LegalAddress | None,
) -> tuple[LegalAddress, ...]:
    """Return source-owned list targets without collapsing them to one address.

    The U.S. amendatory parser already owns the bounded plural-section,
    following-section, and explicit-subunit-list grammars.  The ClauseAST shadow
    reuses those typed recognizers only to preserve candidate scope evidence;
    multiple candidates remain unresolved and never become replay operations.
    """

    candidates: list[LegalAddress] = []
    plural = _multi_section_head_items(raw_text)
    following = _following_section_list_items(raw_text)
    section_lists = tuple(item for item in (plural, following) if item is not None)
    for title, labels in section_lists:
        for label in labels:
            address = parse_usc_target_phrase(
                f"section {label} of title {title}, United States Code"
            )
            if address is not None and address not in candidates:
                candidates.append(address)

    explicit = _parse_explicit_subunit_target_list(raw_text)
    if explicit is not None and base_address is not None:
        prefix: list[tuple[str, str]] = []
        for kind, label in base_address.path:
            prefix.append((kind, label))
            if kind == "section":
                break
        if any(kind == "section" for kind, _label in prefix):
            for chain in explicit.chains:
                address = LegalAddress(path=(*prefix, *chain))
                if address not in candidates:
                    candidates.append(address)
    return tuple(candidates)


def _source_tree_structural_targets(
    raw_text: str,
    *,
    base_address: LegalAddress | None,
) -> ClauseASTStructuralTargetSet | None:
    """Preserve bounded structural child targets proved by the US parser.

    The source-tree shadow does not lower these members or replace its enclosing
    clause target.  It only carries the child set already proved by the incumbent
    structural recognizers, so a later parity/admission stage can compare the
    source grammar with the operation fan-out without selecting a member here.
    """

    if base_address is None:
        return None
    structural_candidates: tuple[LegalAddress, ...] | None = None
    structural_rule_id = CLAUSE_AST_SOURCE_TREE_STRUCTURAL_TARGET_RULE_ID
    for parsed in (
        _strike_structural_unit_list_with_explicit_parent(raw_text, base_address),
        _strike_structural_unit_list(raw_text, base_address),
        _strike_unit_range(raw_text, base_address),
        _strike_unit_mixed_range_list(raw_text, base_address),
    ):
        if parsed is not None and len(parsed) >= 2:
            structural_candidates = parsed
            break
    if structural_candidates is None:
        for parsed in (
            _strike_insert_unit_range(raw_text, base_address),
            _strike_insert_unit_list(raw_text, base_address),
        ):
            if parsed is not None and len(parsed.targets) >= 2:
                structural_candidates = parsed.targets
                break
    if structural_candidates is None:
        return None
    return ClauseASTStructuralTargetSet(
        targets=tuple(dict.fromkeys(structural_candidates)),
        rule_id=structural_rule_id,
    )


def _source_tree_exception_addresses(
    entries: Iterable[str],
    *,
    title: str,
) -> tuple[LegalAddress, ...]:
    """Convert the owning parser's exception keys into typed addresses.

    The key grammar is produced by the U.S. each-place exception parser.  A
    missing title leaves the key in ``exception_keys`` and deliberately yields
    no address rather than guessing a title from a live tree.
    """

    if not title:
        return ()
    addresses: list[LegalAddress] = []
    kinds = ("section", "subsection", "paragraph", "subparagraph", "clause", "subclause")
    for entry in entries:
        key = entry.removeprefix("first:")
        parts = key.split(":")
        if len(parts) < 2 or parts[0] != "s" or not parts[1]:
            continue
        labels = parts[2:]
        if len(labels) >= len(kinds):
            continue
        path = [("title", title), ("section", parts[1])]
        path.extend((kinds[index + 1], label) for index, label in enumerate(labels))
        address = LegalAddress(path=tuple(path))
        if address not in addresses:
            addresses.append(address)
    return tuple(addresses)


def _source_tree_span_for_element(
    element: ET.Element,
    *,
    source_artifact_id: str,
    body_records: Iterable[_UniqueByteRunBody],
) -> ClauseASTSourceSpan:
    """Attach the longest already-proved source body span to one XML element."""

    raw_text = _text_of(element)
    best: _UniqueByteRunBody | None = None
    best_len = -1
    for record in body_records:
        text = record.text
        if text and text in raw_text and len(text) > best_len:
            best = record
            best_len = len(text)
    anchor = best.source_anchor if best is not None else None
    byte_span = (
        (anchor.byte_offset, anchor.byte_offset + anchor.byte_len)
        if anchor is not None
        else None
    )
    return ClauseASTSourceSpan(
        source_artifact_id=source_artifact_id,
        byte_span=byte_span,
        raw_text=raw_text,
    )


def _source_tree_node_key(
    element: ET.Element,
    *,
    source_span: ClauseASTSourceSpan,
    source_artifact_id: str,
    parent_context: tuple[tuple[str, str, str], ...] = (),
    prefer_explicit: bool = True,
) -> str:
    """Return a content-addressed source identity for one source occurrence.

    A duplicate USLM ``identifier`` is not an identity: the same label can be
    reused in separate amendatory parent clauses.  In that case the key is
    derived from the owned source span, surface, and typed ancestor context.
    The ancestor context is a semantic discriminator (kind + identifier/text),
    never a list ordinal, so repeated ``(1)``/``(A)`` clauses under distinct
    parent declarations remain separately accountable without inventing a
    positional identity.
    """

    explicit = (element.get("identifier") or element.get("id") or "").strip()
    if explicit and prefer_explicit:
        return explicit
    material = {
        "source_artifact_id": source_artifact_id,
        "kind": _localname(element.tag),
        "source_span": source_span.to_jsonable(),
        "surface": " ".join(source_span.raw_text.split()),
        "parent_context": [
            {
                "kind": kind,
                "identifier": identifier,
                "surface": surface,
            }
            for kind, identifier, surface in parent_context
        ],
    }
    digest = hashlib.sha256(canonical_json_bytes(material)).hexdigest()
    return f"source-occurrence-{digest}"


def build_clause_ast_source_tree(
    plaw_bytes: bytes,
    *,
    statute_id: str,
    source_artifact_id: str,
    enacted: str = "",
    parsed_root: ET.Element | None = None,
) -> ClauseASTSourceTree:
    """Parse one USLM tree into a typed, observation-only source ClauseAST lane.

    The parser owns source hierarchy and scope evidence by consuming the U.S.
    frontend's typed source-tree helpers.  It does not inspect a materialized
    statute, select a live target, or create an executable operation.  The same
    parsed root may be supplied to the incumbent lowerer so the production
    shadow path does not parse the XML twice.
    """

    if not statute_id.strip() or not source_artifact_id.strip():
        raise ValueError("source-tree ClauseAST requires non-blank statute and artifact ids")
    root = parsed_root if parsed_root is not None else _parse_uslm_xml(plaw_bytes)
    main = next((node for node in root.iter() if _localname(node.tag) == "main"), None)
    root_id = f"source-ast:{statute_id}"
    if main is None:
        return ClauseASTSourceTree(
            root_id=root_id,
            statute_id=statute_id,
            source_artifact_id=source_artifact_id,
            nodes=(),
            residual_rule_ids=(CLAUSE_AST_SOURCE_TREE_RULE_ID,),
        )

    parent_of: dict[ET.Element, ET.Element | None] = {main: None}
    for parent in main.iter():
        for child in parent:
            parent_of[child] = parent

    source_kinds = frozenset(
        {"section", "subsection", "paragraph", "subparagraph", "clause", "subclause"}
    )
    source_elements = tuple(
        element
        for element in main.iter()
        if _localname(element.tag) in source_kinds and _amending_actions(element)
    )

    # The source span pass is evidence-only.  It reuses the already parsed root
    # and the shared byte-run proof; no source text is treated as replay meaning.
    body_records = tuple(
        _unique_byte_run_body_records(
            plaw_bytes,
            source_artifact_id=source_artifact_id,
            candidate_clauses=tuple(_text_of(element) for element in source_elements),
            root=root,
        )
    )
    spans = {
        element: _source_tree_span_for_element(
            element,
            source_artifact_id=source_artifact_id,
            body_records=body_records,
        )
        for element in source_elements
    }
    explicit_counts: dict[str, int] = {}
    for element in source_elements:
        explicit = (element.get("identifier") or element.get("id") or "").strip()
        if explicit:
            explicit_counts[explicit] = explicit_counts.get(explicit, 0) + 1

    source_ids: dict[ET.Element, str] = {}

    def parent_context(element: ET.Element) -> tuple[tuple[str, str, str], ...]:
        """Return stable typed ancestor evidence for an unidentifiable node."""

        context: list[tuple[str, str, str]] = []
        parent = parent_of.get(element)
        while parent is not None:
            kind = _localname(parent.tag)
            if kind in source_kinds:
                context.append(
                    (
                        kind,
                        (parent.get("identifier") or parent.get("id") or "").strip(),
                        " ".join(_text_of(parent).split()),
                    )
                )
            parent = parent_of.get(parent)
        return tuple(reversed(context))

    for element in source_elements:
        explicit = (element.get("identifier") or element.get("id") or "").strip()
        source_id = (
            explicit
            if explicit and explicit_counts.get(explicit) == 1
            else _source_tree_node_key(
                element,
                source_span=spans[element],
                source_artifact_id=source_artifact_id,
                parent_context=parent_context(element),
                prefer_explicit=False,
            )
        )
        if source_id in source_ids.values():
            raise ValueError(
                f"{CLAUSE_AST_IDENTITY_COLLISION_RULE_ID}: source-tree identity {source_id!r}"
            )
        source_ids[element] = source_id

    # `_iter_instruction_units` is the owning U.S. source-scope parser.  Keep
    # its result keyed by the actual XML element so an absent identifier cannot
    # force a positional fallback.
    inherited_by_element: dict[
        ET.Element, tuple[LegalAddress | None, str, str, str]
    ] = {}
    section_by_element: dict[ET.Element, ET.Element] = {}
    for section in main.iter():
        if _localname(section.tag) != "section":
            continue
        for (
            _unit_id,
            unit,
            inherited,
            effective_text,
            expires_text,
            _inherited_via_classification,
            _inherited_via_sibling_title,
            scope_text,
        ) in _iter_instruction_units(section):
            inherited_by_element[unit] = (
                inherited,
                effective_text,
                expires_text,
                scope_text,
            )
            section_by_element[unit] = section
        for element in section.iter():
            if element in source_ids:
                section_by_element.setdefault(element, section)

    parent_ids: dict[ET.Element, str] = {}
    source_parent_elements: dict[ET.Element, ET.Element | None] = {}
    for element in source_elements:
        parent = parent_of.get(element)
        while parent is not None and parent not in source_ids:
            parent = parent_of.get(parent)
        source_parent_elements[element] = parent
        parent_ids[element] = (
            f"{root_id}:node:{source_ids[parent]}" if parent is not None else root_id
        )

    exception_entries_by_section: dict[ET.Element, frozenset[str] | None] = {}
    for section in main.iter():
        if _localname(section.tag) != "section":
            continue
        actions = _amending_actions(section)
        if (
            any(action.casefold() in {"delete", "strike"} for action in actions)
            and _is_each_place_instruction(_text_of(section))
        ):
            exception_entries_by_section[section] = _collect_each_place_strike_exceptions(
                section
            )

    nodes: list[ClauseASTSourceNode] = []
    residuals: list[str] = [CLAUSE_AST_SOURCE_TREE_RULE_ID]
    resolved_targets: dict[ET.Element, LegalAddress] = {}
    # A container's address is a typed title-context witness for relative
    # child grammar, even when the container itself owns an amendment action.
    # Keep this separate from structural scope inheritance: context must never
    # authorize a blanket child mutation target.
    container_contexts: dict[ET.Element, LegalAddress] = {}
    resolved_container_scopes: dict[ET.Element, LegalAddress] = {}
    for sequence, element in enumerate(source_elements):
        source_id = source_ids[element]
        span = spans[element]
        own_target = _unit_own_target(
            element,
            exclude=_amendatory_unit_children(element),
        )
        title_only_scope = _unit_title_only_scope(
            element,
            exclude=_amendatory_unit_children(element),
        )
        source_scope_text = _shallow_text(
            element,
            exclude=_amendatory_unit_children(element),
        )
        parenthetical_candidates = _source_tree_parenthetical_candidates(
            source_scope_text
        )
        classification_target_admitted = False
        if own_target is None:
            typed_own_target = _source_tree_resolve_typed_own_target(
                element,
                source_scope_text=source_scope_text,
                statute_id=statute_id,
            )
            if typed_own_target is not None:
                own_target = typed_own_target
        classified_target = _source_tree_classification_target(
            element,
            section=section_by_element.get(element),
            source_scope_text=source_scope_text,
            existing_target=own_target,
        )
        if classified_target is not None:
            own_target = classified_target
            classification_target_admitted = True
        source_parent = source_parent_elements.get(element)
        parent_container_scope = (
            container_contexts.get(source_parent)
            if source_parent is not None
            else None
        )
        parent_structural_container_scope = (
            resolved_container_scopes.get(source_parent)
            if source_parent is not None
            else None
        )
        container_scope = _source_tree_container_scope(
            element,
            source_scope_text=source_scope_text,
        )
        container_relative_target_admitted = False
        if own_target is None and parent_container_scope is not None:
            container_relative_target = _source_tree_container_relative_target(
                source_scope_text,
                parent_scope=parent_container_scope,
            )
            if container_relative_target is not None:
                own_target = container_relative_target
                container_relative_target_admitted = True
        sibling_title_target_admitted = False
        sibling_title_candidate_targets: tuple[LegalAddress, ...] = ()
        source_section_for_relative = section_by_element.get(element)
        if own_target is None and source_section_for_relative is not None:
            sibling_title_resolution = _prior_sibling_title_resolution(
                source_section_for_relative,
                element,
            )
            if sibling_title_resolution.title is not None:
                sibling_title_target = parse_relative_usc_target(
                    source_scope_text,
                    inherited_title=sibling_title_resolution.title,
                )
                if sibling_title_target is not None:
                    own_target = sibling_title_target
                    sibling_title_target_admitted = True
            elif sibling_title_resolution.candidate_titles:
                sibling_title_candidate_targets = tuple(
                    candidate
                    for title in sibling_title_resolution.candidate_titles
                    if (
                        candidate := parse_relative_usc_target(
                            source_scope_text,
                            inherited_title=title,
                        )
                    )
                    is not None
                )
        container_scope_admitted = own_target is None and container_scope is not None
        if (
            own_target is None
            and len(parenthetical_candidates) == 1
            and _source_tree_has_owned_action(element)
        ):
            # The citation is in this unit's own unquoted scope and is the only
            # codified USC witness.  Admit it as a source-tree observation; the
            # shadow tree never grants replay authority.
            own_target = parenthetical_candidates[0]
        source_owned_target = own_target
        underlying_act_witness = _source_tree_named_act_witness(
            source_scope_text,
            element=element,
        )
        underlying_act_target = _source_tree_underlying_act_target(
            source_scope_text,
            element=element,
            codified_address=source_owned_target,
            witness=underlying_act_witness,
        )
        inherited_record = inherited_by_element.get(element)
        inherited_address = inherited_record[0] if inherited_record is not None else None
        if parent_structural_container_scope is not None:
            # The incumbent iterator may expose a bare title from the same
            # chapeau.  Once the stronger container witness is admitted, do not
            # let that lossy title-only carrier widen a child operation.
            inherited_address = None
        parent_id = parent_ids[element]
        declared_address = own_target
        if container_scope_admitted:
            declared_address = container_scope
        elif declared_address is None and title_only_scope:
            declared_address = LegalAddress(path=(("title", title_only_scope),))
        source_role = (
            ClauseASTSourceNodeRole.TARGET_CLAIM
            if own_target is not None or _source_tree_has_owned_action(element)
            else ClauseASTSourceNodeRole.SCOPE_CONTAINER
        )
        declared_target = _source_tree_target(
            declared_address,
            origin=ClauseASTScopeOrigin.EXPLICIT,
            resolution_rule_id=(
                CLAUSE_AST_SOURCE_TREE_CLASSIFICATION_RULE_ID
                if classification_target_admitted
                else (
                    CLAUSE_AST_SOURCE_TREE_CONTAINER_SCOPE_RULE_ID
                    if container_scope_admitted
                    else (
                        CLAUSE_AST_SOURCE_TREE_CONTAINER_RELATIVE_RULE_ID
                        if container_relative_target_admitted
                        else (
                            CLAUSE_AST_SOURCE_TREE_SIBLING_TITLE_RULE_ID
                            if sibling_title_target_admitted
                            else ""
                        )
                    )
                )
            ),
        )
        if declared_address is not None:
            target = declared_target
        elif inherited_address is not None:
            target = _source_tree_target(
                inherited_address,
                origin=ClauseASTScopeOrigin.INHERITED,
                inherited_from=parent_id,
            )
        else:
            # Parent source nodes can carry a proved section/sub-unit scope even
            # when this nested node has no citation of its own.  Reuse the owning
            # amendatory scope parser for the child anchor; never select a live
            # target, broaden a sibling, or infer from list order.  Redesignation
            # families keep their existing parent scope and remain on their
            # family-local paired-target lane rather than receiving a generic
            # anchor refinement.
            parent_target = (
                resolved_targets.get(source_parent)
                if source_parent is not None
                else None
            )
            if parent_structural_container_scope is not None:
                # A chapter/subchapter/part chapeau is placement context, not a
                # blanket child target.  Descendants must carry their own typed
                # section or remain unresolved; do not widen a child operation
                # to the enclosing container by inheritance.
                parent_target = None
            if parent_target is None:
                target = ClauseASTTarget(address=None)
            else:
                actions_for_scope = tuple(_amending_actions(element))
                refined_parent = parent_target
                if "redesignate" not in {
                    action.casefold() for action in actions_for_scope
                }:
                    refined_parent = _refine_with_subunit_scope_anchor(
                        parent_target,
                        _shallow_text(
                            element,
                            exclude=_amendatory_unit_children(element),
                        ),
                    )
                target = _source_tree_target(
                    refined_parent,
                    origin=ClauseASTScopeOrigin.INHERITED,
                    inherited_from=parent_ids[element],
                )
        sibling_candidates: tuple[LegalAddress, ...] = ()
        if target.address is None:
            source_section = section_by_element.get(element)
            if source_section is not None:
                sibling_resolution = _prior_sibling_target_resolution(
                    source_section,
                    element,
                )
                if sibling_resolution.target is not None:
                    target = _source_tree_target(
                        sibling_resolution.target,
                        origin=ClauseASTScopeOrigin.RELATIVE,
                        resolution_rule_id=CLAUSE_AST_SOURCE_TREE_SIBLING_RULE_ID,
                    )
                elif sibling_resolution.candidate_targets:
                    sibling_candidates = sibling_resolution.candidate_targets
        base_address = target.address or declared_address or inherited_address
        target_list_candidates = _source_tree_target_list_candidates(
            source_scope_text,
            base_address=base_address,
        )
        combined_candidates = tuple(
            dict.fromkeys(
                (
                    *sibling_candidates,
                    *sibling_title_candidate_targets,
                    *target_list_candidates,
                    *parenthetical_candidates,
                )
            )
        )
        if len(target_list_candidates) > 1:
            # A plural/list grammar proves the candidate set but not one target;
            # retain every address as an unresolved source residual.
            target = ClauseASTTarget(
                address=None,
                candidates=combined_candidates,
                origin=ClauseASTScopeOrigin.UNRESOLVED,
                resolution_rule_id=CLAUSE_AST_SOURCE_TREE_TARGET_LIST_RULE_ID,
            )
        elif sibling_candidates:
            target = ClauseASTTarget(
                address=None,
                candidates=combined_candidates,
                origin=ClauseASTScopeOrigin.UNRESOLVED,
                resolution_rule_id=CLAUSE_AST_SOURCE_TREE_SIBLING_RULE_ID,
            )
        elif sibling_title_candidate_targets:
            target = ClauseASTTarget(
                address=None,
                candidates=combined_candidates,
                origin=ClauseASTScopeOrigin.UNRESOLVED,
                resolution_rule_id=CLAUSE_AST_SOURCE_TREE_SIBLING_TITLE_RULE_ID,
            )
        elif len(parenthetical_candidates) > 1:
            target = ClauseASTTarget(
                address=None,
                candidates=parenthetical_candidates,
                origin=ClauseASTScopeOrigin.UNRESOLVED,
                resolution_rule_id=CLAUSE_AST_SOURCE_TREE_PARENTHETICAL_RULE_ID,
            )
        structural_targets = _source_tree_structural_targets(
            source_scope_text,
            base_address=base_address,
        )
        scope_witness_text = inherited_record[3] if inherited_record is not None else ""
        if target.address is not None:
            resolved_targets[element] = target.address
            if container_scope_admitted:
                container_contexts[element] = target.address
            if (
                container_scope_admitted
                and source_role is ClauseASTSourceNodeRole.SCOPE_CONTAINER
            ):
                resolved_container_scopes[element] = target.address
        actions = tuple(_amending_actions(element))
        payload = _quoted_content_node(element)
        payload_digest = _payload_digest(payload)
        effective_text = inherited_record[1] if inherited_record is not None else ""
        expires_text = inherited_record[2] if inherited_record is not None else ""
        section = section_by_element.get(element)
        exception_entries = (
            exception_entries_by_section.get(section)
            if section is not None
            and any(action.casefold() in {"delete", "strike"} for action in actions)
            else frozenset()
        )
        if exception_entries is None:
            # Preserve the owning parser's poison value in the shadow carrier;
            # an empty tuple would falsely look like an unconditional scope.
            exception_keys = ("unparsed",)
            exception_targets: tuple[LegalAddress, ...] = ()
        else:
            exception_keys = tuple(sorted(exception_entries))
            title = (
                target.address.path[0][1]
                if target.address is not None and target.address.path
                and target.address.path[0][0] == "title"
                else ""
            )
            exception_targets = _source_tree_exception_addresses(
                exception_keys,
                title=title,
            )
        node_residuals: list[str] = []
        if target_list_candidates:
            node_residuals.append(CLAUSE_AST_SOURCE_TREE_TARGET_LIST_RULE_ID)
            residuals.append(CLAUSE_AST_SOURCE_TREE_TARGET_LIST_RULE_ID)
        if parenthetical_candidates:
            node_residuals.append(CLAUSE_AST_SOURCE_TREE_PARENTHETICAL_RULE_ID)
            residuals.append(CLAUSE_AST_SOURCE_TREE_PARENTHETICAL_RULE_ID)
        if classification_target_admitted:
            node_residuals.append(CLAUSE_AST_SOURCE_TREE_CLASSIFICATION_RULE_ID)
            residuals.append(CLAUSE_AST_SOURCE_TREE_CLASSIFICATION_RULE_ID)
        if container_scope_admitted:
            node_residuals.append(CLAUSE_AST_SOURCE_TREE_CONTAINER_SCOPE_RULE_ID)
            residuals.append(CLAUSE_AST_SOURCE_TREE_CONTAINER_SCOPE_RULE_ID)
        if container_relative_target_admitted:
            node_residuals.append(CLAUSE_AST_SOURCE_TREE_CONTAINER_RELATIVE_RULE_ID)
            residuals.append(CLAUSE_AST_SOURCE_TREE_CONTAINER_RELATIVE_RULE_ID)
        if sibling_candidates:
            node_residuals.append(CLAUSE_AST_SOURCE_TREE_SIBLING_RULE_ID)
            residuals.append(CLAUSE_AST_SOURCE_TREE_SIBLING_RULE_ID)
        if sibling_title_target_admitted or sibling_title_candidate_targets:
            node_residuals.append(CLAUSE_AST_SOURCE_TREE_SIBLING_TITLE_RULE_ID)
            residuals.append(CLAUSE_AST_SOURCE_TREE_SIBLING_TITLE_RULE_ID)
        if structural_targets is not None:
            node_residuals.append(CLAUSE_AST_SOURCE_TREE_STRUCTURAL_TARGET_RULE_ID)
            residuals.append(CLAUSE_AST_SOURCE_TREE_STRUCTURAL_TARGET_RULE_ID)
        if scope_witness_text:
            node_residuals.append(CLAUSE_AST_SOURCE_TREE_SCOPE_WITNESS_RULE_ID)
            residuals.append(CLAUSE_AST_SOURCE_TREE_SCOPE_WITNESS_RULE_ID)
        if not span.available:
            node_residuals.append(CLAUSE_AST_SOURCE_SPAN_RULE_ID)
            residuals.append(CLAUSE_AST_SOURCE_SPAN_RULE_ID)
        if target.address is None:
            node_residuals.append(CLAUSE_AST_TARGET_RULE_ID)
            residuals.append(CLAUSE_AST_TARGET_RULE_ID)
        if (
            source_role is ClauseASTSourceNodeRole.SCOPE_CONTAINER
            and target.address is None
        ):
            node_residuals.append(CLAUSE_AST_SOURCE_TREE_NODE_ROLE_RULE_ID)
            residuals.append(CLAUSE_AST_SOURCE_TREE_NODE_ROLE_RULE_ID)
        if underlying_act_target is not None:
            underlying_residual_rule = {
                ClauseASTUnderlyingActResolution.UNCODIFIED: (
                    CLAUSE_AST_SOURCE_TREE_NAMED_ACT_UNCODIFIED_RULE_ID
                ),
                ClauseASTUnderlyingActResolution.AMBIGUOUS: (
                    CLAUSE_AST_SOURCE_TREE_NAMED_ACT_AMBIGUOUS_RULE_ID
                ),
                ClauseASTUnderlyingActResolution.UNMAPPED: (
                    CLAUSE_AST_SOURCE_TREE_NAMED_ACT_UNMAPPED_RULE_ID
                ),
                ClauseASTUnderlyingActResolution.UNRESOLVED: (
                    CLAUSE_AST_SOURCE_TREE_NAMED_ACT_RULE_ID
                ),
            }.get(underlying_act_target.resolution)
            if underlying_residual_rule is not None:
                node_residuals.append(underlying_residual_rule)
                residuals.append(underlying_residual_rule)
        if exception_entries is None:
            node_residuals.append(CLAUSE_AST_EXCEPTION_RESIDUAL_RULE_ID)
            residuals.append(CLAUSE_AST_EXCEPTION_RESIDUAL_RULE_ID)
        temporal = ClauseASTTemporalFrame(
            enacted=enacted,
            effective=effective_text,
            expires=expires_text,
            applicability=(
                (
                    ScopePredicate(
                        dimension=US_EACH_PLACE_STRIKE_EXCEPTION_DIMENSION,
                        includes=frozenset(exception_keys),
                    ),
                )
                if exception_keys
                else ()
            ),
            legal_status="source_tree_observation",
        )
        nodes.append(
            ClauseASTSourceNode(
                node_id=f"{root_id}:node:{source_id}",
                source_id=source_id,
                parent_id=parent_id,
                source_kind=_localname(element.tag),
                source_role=source_role,
                sequence=sequence,
                source_span=span,
                declared_target=declared_target,
                target=target,
                actions=actions,
                raw_text=span.raw_text,
                payload=payload,
                payload_digest=payload_digest,
                temporal=temporal,
                structural_targets=structural_targets,
                underlying_act_target=underlying_act_target,
                scope_witness_text=scope_witness_text,
                exception_targets=exception_targets,
                exception_keys=exception_keys,
                residual_rule_ids=tuple(dict.fromkeys(node_residuals)),
            )
        )

    payload_counts: dict[str, int] = {}
    for node in nodes:
        if node.payload_digest:
            payload_counts[node.payload_digest] = payload_counts.get(node.payload_digest, 0) + 1
    children: dict[str, list[str]] = {}
    for node in nodes:
        children.setdefault(node.parent_id, []).append(node.node_id)
    nodes = [
        dataclass_replace(
            node,
            child_ids=tuple(children.get(node.node_id, ())),
            shared_payload_group=(
                node.payload_digest
                if node.payload_digest and payload_counts.get(node.payload_digest, 0) > 1
                else ""
            ),
        )
        for node in nodes
    ]
    source_node_by_id = {node.node_id: node for node in nodes}
    dependencies: list[ClauseASTDependency] = []
    for node in nodes:
        if node.target.origin is not ClauseASTScopeOrigin.INHERITED:
            continue
        parent = source_node_by_id.get(node.parent_id)
        if parent is None:
            continue
        dependencies.append(
            ClauseASTDependency(
                predecessor_id=parent.node_id,
                successor_id=node.node_id,
                rule_id=CLAUSE_AST_SOURCE_TREE_PARENT_RULE_ID,
                source_span=node.source_span.token_span,
            )
        )
    siblings_by_parent: dict[str, list[ClauseASTSourceNode]] = {}
    for node in nodes:
        siblings_by_parent.setdefault(node.parent_id, []).append(node)
    for sibling_nodes in siblings_by_parent.values():
        ordered = tuple(sorted(sibling_nodes, key=lambda node: node.sequence))
        for predecessor, successor in zip(ordered, ordered[1:], strict=False):
            dependencies.append(
                ClauseASTDependency(
                    predecessor_id=predecessor.node_id,
                    successor_id=successor.node_id,
                    rule_id=CLAUSE_AST_SOURCE_TREE_ORDER_RULE_ID,
                    source_span=successor.source_span.token_span,
                )
            )
    if any(
        dependency.rule_id == CLAUSE_AST_SOURCE_TREE_ORDER_RULE_ID
        for dependency in dependencies
    ):
        residuals.append(CLAUSE_AST_SOURCE_TREE_ORDER_RULE_ID)
    return ClauseASTSourceTree(
        root_id=root_id,
        statute_id=statute_id,
        source_artifact_id=source_artifact_id,
        nodes=tuple(nodes),
        dependencies=tuple(dependencies),
        residual_rule_ids=tuple(dict.fromkeys(residuals)),
    )


def _normalized_surface(value: str) -> str:
    """Normalize carried surface text for identity evidence only.

    The surface is never parsed here and never authorizes replay.  Collapsing
    whitespace merely keeps an occurrence key stable when an acquisition lane
    presents the same owned clause with formatting differences.
    """

    return " ".join(value.split())


def _operation_identity_material(
    operation: LegalOperation,
    source_span: ClauseASTSourceSpan,
) -> dict[str, JsonValue]:
    """Return typed operation evidence used by the source-occurrence key.

    ``LegalOperation`` intentionally has no generic JSON serializer.  Keep the
    identity material local to this observation plane and include the fields
    that distinguish a source operation without using list position.
    """

    patch = operation.text_patch
    source = operation.source
    return {
        "source_span": source_span.to_jsonable(),
        "action": operation.action.value,
        "sequence": operation.sequence,
        "target": str(operation.target),
        "anchor": str(operation.anchor) if operation.anchor is not None else "",
        "destination": (
            str(operation.destination) if operation.destination is not None else ""
        ),
        "move_destination": (
            str(operation.move_destination)
            if operation.move_destination is not None
            else ""
        ),
        "group_id": operation.group_id or "",
        "witness_rule_id": operation.witness_rule_id or "",
        "payload": (
            operation.payload.to_jsonable_dict()
            if operation.payload is not None
            else None
        ),
        "text_patch": (
            {
                "kind": patch.kind.value,
                "match_text": patch.selector.match_text,
                "occurrence": patch.selector.occurrence,
                "replacement": patch.replacement,
            }
            if patch is not None
            else None
        ),
        "raw_text": _normalized_surface(operation.raw_text),
        "source_statute_id": source.statute_id if source is not None else "",
        "enacted": source.enacted if source is not None else "",
        "effective": source.effective if source is not None else "",
        "provenance_tags": list(operation.provenance_tags),
    }


def _stable_operation_key(
    operation: LegalOperation,
    source_span: ClauseASTSourceSpan,
    *,
    duplicate_operation_ids: frozenset[str] = frozenset(),
) -> str:
    """Return an operation identity without a positional fallback.

    Explicit operation IDs are retained when unique.  A source family may
    legally fan one instruction into several typed operations while reusing its
    instruction ID; in that case the duplicate ID is not a unique identity and
    the already-owned target/payload/source witness becomes the content key.
    Exact unidentifiable duplicates still collide and remain a named residual.
    """

    if operation.op_id.strip() and operation.op_id.strip() not in duplicate_operation_ids:
        return operation.op_id.strip()
    material = _operation_identity_material(operation, source_span)
    digest = hashlib.sha256(canonical_json_bytes(material)).hexdigest()
    return f"occurrence-{digest}"


def _stable_instruction_key(
    instruction: USAmendmentInstruction,
    operation: LegalOperation | None,
    source_span: ClauseASTSourceSpan,
    *,
    duplicate_instruction_ids: frozenset[str] = frozenset(),
) -> str:
    """Return a stable source-occurrence key for an instruction.

    Explicit parser identities remain authoritative for the observation key.
    Missing identities are content-addressed by source artifact/span, typed
    construction family, normalized surface, and all owned operation members;
    no row/list ordinal is incorporated.
    """

    if (
        instruction.instruction_id.strip()
        and instruction.instruction_id.strip() not in duplicate_instruction_ids
    ):
        return instruction.instruction_id.strip()
    members = tuple(
        member
        for member in (instruction.operation, *instruction.extra_operations)
        if member is not None
    )
    material: dict[str, JsonValue] = {
        "source_span": source_span.to_jsonable(),
        "construction_family": instruction.witness_rule_id,
        "surface": _normalized_surface(
            instruction.raw_text
            or (operation.raw_text if operation is not None else "")
        ),
        "action": instruction.action,
        "target_phrase": _normalized_surface(instruction.target_phrase),
        "target_href": instruction.target_href,
        "target_address": (
            str(instruction.target_address)
            if instruction.target_address is not None
            else ""
        ),
        "status": instruction.instruction_status.value,
        "operation_ids": [member.op_id for member in members],
        "operations": [
            _operation_identity_material(
                member,
                _source_span(
                    instruction,
                    member,
                    source_artifact_id=source_span.source_artifact_id,
                ),
            )
            for member in members
        ],
    }
    digest = hashlib.sha256(canonical_json_bytes(material)).hexdigest()
    return f"occurrence-{digest}"


def _duplicate_instruction_ids(report: USAmendatoryReport) -> frozenset[str]:
    counts: dict[str, int] = {}
    for instruction in report.instructions:
        instruction_id = instruction.instruction_id.strip()
        if instruction_id:
            counts[instruction_id] = counts.get(instruction_id, 0) + 1
    return frozenset(
        instruction_id for instruction_id, count in counts.items() if count > 1
    )


def _duplicate_operation_ids(report: USAmendatoryReport) -> frozenset[str]:
    counts: dict[str, int] = {}
    for instruction in report.instructions:
        for operation in (
            operation
            for operation in (instruction.operation, *instruction.extra_operations)
            if operation is not None
        ):
            operation_id = operation.op_id.strip()
            if operation_id:
                counts[operation_id] = counts.get(operation_id, 0) + 1
    return frozenset(operation_id for operation_id, count in counts.items() if count > 1)


def _scope_stack(address: LegalAddress | None) -> tuple[LegalAddress, ...]:
    if address is None:
        return ()
    return tuple(
        LegalAddress(path=address.path[: index])
        for index in range(1, len(address.path) + 1)
    )


def _target_for_instruction(
    instruction: USAmendmentInstruction,
    operation: LegalOperation | None,
    *,
    previous: tuple[str, LegalAddress] | None,
    source_parent: tuple[str, LegalAddress] | None = None,
) -> ClauseASTTarget:
    address = operation.target if operation is not None else instruction.target_address
    witness = operation.parse_witness if operation is not None else instruction.parse_witness
    if address is not None:
        origin = ClauseASTScopeOrigin.EXPLICIT
        inherited_from = ""
        resolution_rule_id = ""
        antecedent_span: tuple[int, int] | None = None
        if witness is not None and witness.resolution is not None:
            origin = (
                ClauseASTScopeOrigin.INHERITED
                if source_parent is not None
                else ClauseASTScopeOrigin.RELATIVE
            )
            inherited_from = (
                source_parent[0]
                if source_parent is not None
                else instruction.instruction_id
            )
            resolution_rule_id = witness.resolution.resolver_rule_id
            antecedent_span = witness.resolution.antecedent_span
        return ClauseASTTarget(
            address=address,
            candidates=(address,),
            origin=origin,
            inherited_from=inherited_from,
            scope_stack=_scope_stack(address),
            resolution_rule_id=resolution_rule_id,
            antecedent_span=antecedent_span,
        )
    # A source-path prefix is hierarchy evidence only.  It cannot authorize an
    # inherited target by itself; the owning parser must carry a typed resolver
    # witness (including the antecedent span) before this shadow can project a
    # scope.  Otherwise the leaf remains an explicit unresolved residual.
    if source_parent is not None and witness is not None and witness.resolution is not None:
        return ClauseASTTarget(
            address=source_parent[1],
            candidates=(source_parent[1],),
            origin=ClauseASTScopeOrigin.INHERITED,
            inherited_from=source_parent[0],
            scope_stack=_scope_stack(source_parent[1]),
            resolution_rule_id=witness.resolution.resolver_rule_id,
            antecedent_span=witness.resolution.antecedent_span,
        )
    if previous is not None and witness is not None and witness.resolution is not None:
        return ClauseASTTarget(
            address=previous[1],
            candidates=(previous[1],),
            origin=ClauseASTScopeOrigin.INHERITED,
            inherited_from=previous[0],
            scope_stack=_scope_stack(previous[1]),
            resolution_rule_id=witness.resolution.resolver_rule_id,
            antecedent_span=witness.resolution.antecedent_span,
        )
    return ClauseASTTarget(address=None, origin=ClauseASTScopeOrigin.UNRESOLVED)


def _source_parent_raw_id(
    instruction_id: str,
    prior_instruction_ids: tuple[str, ...],
) -> str:
    """Return the nearest typed source-path ancestor, if one is present.

    USLM instruction identities are slash-delimited source paths (for example
    ``.../s1/a/1``).  The suffix used for a fan-out member (``@...``) is not a
    source path component.  This is an observation-only hierarchy projection;
    it does not parse prose or select a target from the live legal tree.
    """

    current = instruction_id.split("@", 1)[0].rstrip("/")
    if "/" not in current:
        return ""
    candidates = tuple(
        candidate
        for candidate in prior_instruction_ids
        if candidate
        and candidate != instruction_id
        and current.startswith(candidate.rstrip("/") + "/")
    )
    return max(candidates, key=len, default="")


def _node_residuals(
    instruction: USAmendmentInstruction,
    source_span: ClauseASTSourceSpan,
    target: ClauseASTTarget,
) -> tuple[str, ...]:
    # The conversion itself is an observation/finding: until promotion, this
    # AST is a shadow account and never an executable source-language owner.
    residuals: list[str] = [CLAUSE_AST_SHADOW_CONVERSION_RULE_ID]
    if not source_span.available:
        residuals.append(CLAUSE_AST_SOURCE_SPAN_RULE_ID)
    if target.address is None:
        residuals.append(CLAUSE_AST_TARGET_RULE_ID)
    if instruction.instruction_status is not USInstructionStatus.ACCEPTED:
        if instruction.finding is not None:
            residuals.append(instruction.finding.rule_id)
    return tuple(dict.fromkeys(residuals))


def build_clause_ast_from_report(
    report: USAmendatoryReport,
    *,
    source_artifact_id: str,
    source_tree: ClauseASTSourceTree | None = None,
) -> ClauseAST:
    """Wrap incumbent typed instructions in one hierarchical shadow AST."""

    if not source_artifact_id.strip():
        raise ValueError("source_artifact_id must be non-empty")
    root_id = f"ast:{report.statute_id}"
    nodes: list[ClauseASTNode] = [
        ClauseASTNode(
            node_id=root_id,
            kind=ClauseASTNodeKind.DOCUMENT,
            parent_id="",
            source_span=ClauseASTSourceSpan(source_artifact_id=source_artifact_id),
            target=ClauseASTTarget(address=None),
        )
    ]
    node_ids: set[str] = {root_id}
    dependencies: list[ClauseASTDependency] = []
    residuals: list[str] = []
    previous_target: tuple[str, LegalAddress] | None = None
    previous_by_group: dict[str, str] = {}
    prior_source_ids: list[str] = []
    source_nodes_by_id: dict[str, str] = {}
    source_targets_by_id: dict[str, LegalAddress] = {}
    source_nodes_by_source_id = (
        source_tree.node_by_source_id if source_tree is not None else {}
    )
    source_nodes_by_surface: dict[str, tuple[ClauseASTSourceNode, ...]] = {}
    if source_tree is not None:
        surface_groups: dict[str, list[ClauseASTSourceNode]] = {}
        for source_node in source_tree.nodes:
            surface = " ".join(source_node.raw_text.split())
            surface_groups.setdefault(surface, []).append(source_node)
        source_nodes_by_surface = {
            surface: tuple(nodes) for surface, nodes in surface_groups.items()
        }
    duplicate_instruction_ids = _duplicate_instruction_ids(report)
    duplicate_operation_ids = _duplicate_operation_ids(report)
    for index, instruction in enumerate(report.instructions):
        operation = instruction.operation
        span = _source_span(
            instruction,
            operation,
            source_artifact_id=source_artifact_id,
        )
        instruction_key = _stable_instruction_key(
            instruction,
            operation,
            span,
            duplicate_instruction_ids=duplicate_instruction_ids,
        )
        instruction_id = f"{root_id}:instruction:{instruction_key}"
        raw_instruction_id = instruction.instruction_id.strip()
        source_parent_raw_id = _source_parent_raw_id(
            raw_instruction_id,
            tuple(prior_source_ids),
        )
        source_parent_node_id = source_nodes_by_id.get(source_parent_raw_id, "")
        source_parent_target = (
            (source_parent_node_id, source_targets_by_id[source_parent_raw_id])
            if source_parent_node_id and source_parent_raw_id in source_targets_by_id
            else None
        )
        source_node: ClauseASTSourceNode | None = None
        if source_tree is not None and raw_instruction_id and "@" not in raw_instruction_id:
            source_node = source_nodes_by_source_id.get(raw_instruction_id)
        if source_node is None and source_tree is not None:
            # Missing XML identifiers are linked only by an exact owned source
            # surface plus typed target witness.  Multiple candidates remain
            # unlinked; XML/list order is never an identity fallback.
            normalized_raw = " ".join(
                (instruction.raw_text or (operation.raw_text if operation is not None else "")).split()
            )
            candidates = tuple(
                node
                for node in source_nodes_by_surface.get(normalized_raw, ())
                if node.target.address is None
                or node.target.address == instruction.target_address
            )
            if len(candidates) == 1:
                source_node = candidates[0]
        target = (
            source_node.target
            if source_node is not None
            else _target_for_instruction(
                instruction,
                operation,
                previous=previous_target,
                source_parent=source_parent_target,
            )
        )
        if instruction_id in node_ids:
            raise ValueError(
                f"{CLAUSE_AST_IDENTITY_COLLISION_RULE_ID}: duplicate instruction "
                f"identity {instruction_id}"
            )
        residual_rule_ids = _node_residuals(instruction, span, target)
        if source_tree is not None and "@" in raw_instruction_id:
            residual_rule_ids = tuple(
                dict.fromkeys(
                    (*residual_rule_ids, CLAUSE_AST_FANOUT_SCOPE_RESIDUAL_RULE_ID)
                )
            )
        if residual_rule_ids:
            residuals.extend(residual_rule_ids)
        op_members = tuple(
            operation
            for operation in (instruction.operation, *instruction.extra_operations)
            if operation is not None
        )
        member_ids: list[str] = []
        for member in op_members:
            member_origin = (
                target.origin
                if target.address is not None
                else ClauseASTScopeOrigin.EXPLICIT
            )
            member_target = ClauseASTTarget(
                address=member.target,
                candidates=(member.target,),
                origin=member_origin,
                inherited_from=(target.inherited_from if target.address is not None else ""),
                scope_stack=_scope_stack(member.target),
                resolution_rule_id=(target.resolution_rule_id if target.address is not None else ""),
                antecedent_span=(target.antecedent_span if target.address is not None else None),
            )
            member_span = _source_span(
                instruction,
                member,
                source_artifact_id=source_artifact_id,
            )
            operation_key = _stable_operation_key(
                member,
                member_span,
                duplicate_operation_ids=duplicate_operation_ids,
            )
            member_id = f"{instruction_id}:operation:{operation_key}"
            if member_id in node_ids:
                raise ValueError(
                    f"{CLAUSE_AST_IDENTITY_COLLISION_RULE_ID}: duplicate operation "
                    f"identity {member_id}"
                )
            member_residuals = _node_residuals(instruction, member_span, member_target)
            node = ClauseASTNode(
                node_id=member_id,
                kind=ClauseASTNodeKind.OPERATION,
                parent_id=instruction_id,
                source_span=member_span,
                target=member_target,
                action=member.action.value,
                operation_id=member.op_id,
                sequence=member.sequence,
                group_id=member.group_id or "",
                payload=member.payload,
                payload_digest=_payload_digest(member.payload),
                temporal=ClauseASTTemporalFrame.from_operation(member),
                residual_rule_ids=member_residuals,
                source_node_id=source_node.node_id if source_node is not None else "",
            )
            nodes.append(node)
            node_ids.add(member_id)
            member_ids.append(member_id)
            group_id = member.group_id or ""
            if group_id and group_id in previous_by_group:
                dependencies.append(
                    ClauseASTDependency(
                        predecessor_id=previous_by_group[group_id],
                        successor_id=member_id,
                        rule_id=CLAUSE_AST_DEPENDENCY_RULE_ID,
                        source_span=member_span.token_span,
                    )
                )
            if group_id:
                previous_by_group[group_id] = member_id
            if member.target_version_dependency is not None:
                residuals.append(CLAUSE_AST_DEPENDENCY_RULE_ID)
        instruction_node = ClauseASTNode(
            node_id=instruction_id,
            kind=ClauseASTNodeKind.INSTRUCTION,
            parent_id=root_id,
            source_span=span,
            target=target,
            action=operation.action.value if operation is not None else instruction.action,
            operation_id=operation.op_id if operation is not None else "",
            sequence=operation.sequence if operation is not None else index,
            group_id=operation.group_id or "" if operation is not None else "",
            payload=operation.payload if operation is not None else None,
            payload_digest=_payload_digest(operation.payload if operation is not None else None),
            temporal=ClauseASTTemporalFrame.from_operation(operation)
            if operation is not None
            else ClauseASTTemporalFrame(),
            child_ids=tuple(member_ids),
            member_ids=tuple(member_ids),
            residual_rule_ids=residual_rule_ids,
            source_parent_id=source_parent_node_id,
            source_node_id=source_node.node_id if source_node is not None else "",
        )
        # A typed resolver witness makes the source-parent relationship an
        # execution-order observation: the child selector was resolved from a
        # proved parent, so the parent operation must precede the child in any
        # structured batch.  A bare path prefix alone is not enough to invent a
        # dependency, and residual parents remain unlinked rather than guessed.
        if (
            source_parent_node_id
            and member_ids
            and operation is not None
            and operation.parse_witness is not None
            and operation.parse_witness.resolution is not None
        ):
            parent_node = next(
                (node for node in nodes if node.node_id == source_parent_node_id),
                None,
            )
            if parent_node is not None and parent_node.child_ids:
                edge = ClauseASTDependency(
                    predecessor_id=parent_node.child_ids[-1],
                    successor_id=member_ids[0],
                    rule_id=CLAUSE_AST_DEPENDENCY_RULE_ID,
                    source_span=span.token_span,
                )
                if not any(
                    existing.predecessor_id == edge.predecessor_id
                    and existing.successor_id == edge.successor_id
                    for existing in dependencies
                ):
                    dependencies.append(edge)
        nodes.append(instruction_node)
        node_ids.add(instruction_id)
        if raw_instruction_id:
            prior_source_ids.append(raw_instruction_id)
            source_nodes_by_id.setdefault(raw_instruction_id, instruction_node.node_id)
            if target.address is not None:
                source_targets_by_id.setdefault(raw_instruction_id, target.address)
        previous_target = (instruction_node.node_id, target.address) if target.address else previous_target

    source_children: dict[str, list[str]] = {}
    for node in nodes:
        if node.kind is not ClauseASTNodeKind.INSTRUCTION or not node.source_parent_id:
            continue
        source_children.setdefault(node.source_parent_id, []).append(node.node_id)
    if source_children:
        nodes = [
            (
                dataclass_replace(
                    node,
                    source_child_ids=tuple(source_children.get(node.node_id, ())),
                )
                if node.kind is ClauseASTNodeKind.INSTRUCTION
                else node
            )
            for node in nodes
        ]
    if source_tree is not None and source_tree.dependencies:
        instruction_by_source_id = {
            node.source_node_id: node
            for node in nodes
            if node.kind is ClauseASTNodeKind.INSTRUCTION and node.source_node_id
        }
        for source_edge in source_tree.dependencies:
            predecessor = instruction_by_source_id.get(source_edge.predecessor_id)
            successor = instruction_by_source_id.get(source_edge.successor_id)
            if predecessor is None or successor is None:
                continue
            predecessor_id = predecessor.child_ids[-1] if predecessor.child_ids else predecessor.node_id
            successor_id = successor.child_ids[0] if successor.child_ids else successor.node_id
            if any(
                edge.predecessor_id == predecessor_id
                and edge.successor_id == successor_id
                for edge in dependencies
            ):
                continue
            dependencies.append(
                ClauseASTDependency(
                    predecessor_id=predecessor_id,
                    successor_id=successor_id,
                    rule_id=source_edge.rule_id,
                    source_span=source_edge.source_span,
                )
            )
    # Attach children to the immutable root after all instruction IDs are known.
    root = nodes[0]
    nodes[0] = ClauseASTNode(
        node_id=root.node_id,
        kind=root.kind,
        parent_id=root.parent_id,
        source_span=root.source_span,
        target=root.target,
        child_ids=tuple(node.node_id for node in nodes if node.kind is ClauseASTNodeKind.INSTRUCTION),
        residual_rule_ids=tuple(
            dict.fromkeys(
                (*residuals, *(source_tree.residual_rule_ids if source_tree is not None else ()))
            )
        ),
    )
    return ClauseAST(
        statute_id=report.statute_id,
        source_artifact_id=source_artifact_id,
        root_id=root_id,
        nodes=tuple(nodes),
        dependencies=tuple(dependencies),
        residual_rule_ids=tuple(
            dict.fromkeys(
                (*residuals, *(source_tree.residual_rule_ids if source_tree is not None else ()))
            )
        ),
        source_tree=source_tree,
    )


def _instruction_node(ast: ClauseAST, instruction_id: str) -> ClauseASTNode:
    prefix = f"{ast.root_id}:instruction:{instruction_id}"
    try:
        return next(node for node in ast.nodes if node.node_id == prefix)
    except StopIteration as exc:
        raise ValueError(f"{CLAUSE_AST_PARITY_RULE_ID}: missing AST node {prefix}") from exc


def compare_clause_ast_to_report(
    ast: ClauseAST,
    report: USAmendatoryReport,
) -> tuple[ClauseASTParityRow, ...]:
    """Compare the shadow tree to the incumbent instruction carriers."""

    rows: list[ClauseASTParityRow] = []
    by_id = ast.node_by_id
    duplicate_instruction_ids = _duplicate_instruction_ids(report)
    for instruction in report.instructions:
        operation = instruction.operation
        span = _source_span(
            instruction,
            operation,
            source_artifact_id=ast.source_artifact_id,
        )
        instruction_key = _stable_instruction_key(
            instruction,
            operation,
            span,
            duplicate_instruction_ids=duplicate_instruction_ids,
        )
        node_id = f"{ast.root_id}:instruction:{instruction_key}"
        node = by_id.get(node_id)
        if node is None:
            rows.append(
                ClauseASTParityRow(
                    instruction_id=instruction.instruction_id,
                    ast_node_id=node_id,
                    status=ClauseASTParityStatus.DIVERGENT,
                    rule_id=CLAUSE_AST_PARITY_RULE_ID,
                    detail="incumbent instruction has no shadow node",
                )
            )
            continue
        incumbent = instruction.operation
        incumbent_target = str(incumbent.target) if incumbent is not None else str(instruction.target_address or "")
        ast_target = str(node.target.address) if node.target.address is not None else ""
        incumbent_action = incumbent.action.value if incumbent is not None else instruction.action
        if instruction.instruction_status is not USInstructionStatus.ACCEPTED:
            status = ClauseASTParityStatus.RESIDUAL
            detail = "incumbent instruction remains non-authoritative residual"
        elif incumbent_target == ast_target and incumbent_action == node.action:
            status = ClauseASTParityStatus.EXACT
            detail = "typed target/action parity"
        else:
            status = ClauseASTParityStatus.DIVERGENT
            detail = "typed target/action mismatch"
        rows.append(
            ClauseASTParityRow(
                instruction_id=instruction.instruction_id,
                ast_node_id=node_id,
                status=status,
                rule_id=CLAUSE_AST_PARITY_RULE_ID,
                incumbent_target=incumbent_target,
                ast_target=ast_target,
                incumbent_action=incumbent_action,
                ast_action=node.action,
                detail=detail,
            )
        )
    return tuple(rows)


def build_clause_ast_shadow(
    plaw_bytes: bytes,
    *,
    statute_id: str,
    proof_title: str = "",
    source_artifact_id: str = "",
) -> ClauseASTShadowResult:
    """Run one source-tree parse plus incumbent lowering into a shadow AST."""

    if not source_artifact_id:
        source_artifact_id = statute_id
    parsed_root = _parse_uslm_xml(plaw_bytes)
    source_tree = build_clause_ast_source_tree(
        plaw_bytes,
        statute_id=statute_id,
        source_artifact_id=source_artifact_id,
        parsed_root=parsed_root,
    )
    report = lower_plaw_amendatory(
        plaw_bytes,
        statute_id=statute_id,
        proof_title=proof_title,
        _parsed_root=parsed_root,
    )
    return build_clause_ast_shadow_from_report(
        report,
        source_artifact_id=source_artifact_id,
        source_tree=source_tree,
    )


def build_clause_ast_shadow_from_report(
    report: USAmendatoryReport,
    *,
    source_artifact_id: str,
    source_tree: ClauseASTSourceTree | None = None,
    source_bytes: bytes | None = None,
) -> ClauseASTShadowResult:
    """Build the shadow from an already-owned typed report.

    The production dry-run has already lowered each Public Law.  Reusing that
    report keeps the shadow lane from re-scanning source bytes or establishing a
    second semantic owner behind the amendatory parser.
    """

    if not isinstance(report, USAmendatoryReport):
        raise TypeError("build_clause_ast_shadow_from_report requires USAmendatoryReport")
    if not source_artifact_id.strip():
        raise ValueError("source_artifact_id must be non-empty")
    if source_tree is not None and source_bytes is not None:
        raise ValueError("source-tree shadow accepts either source_tree or source_bytes")
    if source_bytes is not None:
        source_tree = build_clause_ast_source_tree(
            source_bytes,
            statute_id=report.statute_id,
            source_artifact_id=source_artifact_id,
            enacted=report.enacted,
        )
    ast = build_clause_ast_from_report(
        report,
        source_artifact_id=source_artifact_id,
        source_tree=source_tree,
    )
    return ClauseASTShadowResult(ast=ast, parity=compare_clause_ast_to_report(ast, report))
