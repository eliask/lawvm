"""Closed jurisdiction-neutral execution-subject carrier.

The `ExecutionSubjectDescriptor` root commits *the exact operation(s) that may
execute* — the "subject" a later four-root `ExecutionPermit` binds. Per the sol
reconciliation, the subject
does NOT bind a `LegalOperation + CanonicalIntent` value; it binds ONE closed,
jurisdiction-neutral executable projection extracted from the actual late
execution waist (for Finland, the fully-elaborated `ResolvedOp`). A jurisdiction
adapter (built separately, e.g. `finland/execution_subject_adapter.py`) produces
the closed `closed_executable_operation` mapping from its runner; NEITHER
`ResolvedOp` nor any frontend-private dataclass crosses into this neutral carrier.

Reliance discipline (sol adversarial review 2026-07-16, HIGH 1-4 closed here):

  * **Immutable identity.** Identity is anchored to the canonical BYTES of the
    validated projection (`_closed_operation_canonical`); the member leaf and every
    recompute derive from a fresh parse of those bytes, so NO mutation of any exposed
    Python structure — including a `FrozenDict` base-class `dict.__setitem__` bypass —
    can change committed identity. A `freeze_mapping` view is exposed for read
    convenience only and identity never trusts it. The descriptor additionally
    recomputes every member leaf live and rejects a cached/live mismatch (no
    member→descriptor TOCTOU window).
  * **Deep grammar closure (generic lanes) + honest adapter delegation.**
    `_validate_closed_operation` validates the FULL recursive v1 grammar of the
    generic-typed lanes neutral core OWNS — every address record (exact
    `path/special/ordinals/root`, typed), every `IRNode` payload recursively, the
    applicability list with exact `ScopePredicate` semantics (non-empty dimension,
    sorted unique includes), the core `SourceAnchor` grammar, and non-empty scalar
    discriminants — so a degenerate `address={}`, a malformed IR node, an integer
    `source_anchor`, or an empty `op_id` is rejected, not silently defaulted. The
    frontend-local subrecords whose complete grammar neutral core cannot own
    (`scope_confidence`, `execution_provenance`, `sparse_slot_bindings`,
    `payload_completeness`, `descendant_scope_result`) are shape-checked here and
    tagged with a mandatory `projection_schema`; their COMPLETE field validation +
    the proof that the named adapter actually ran (schema/read-set registry tied to
    the transition context) are the FI adapter's responsibility (step 3.2b). This
    carrier is therefore honestly "generic-closed + adapter-tagged", NOT a proof the
    adapter validated the FI subrecords — a self-declared `projection_schema` tag is
    a pin, not evidence the adapter ran.
  * **Claim ⟂ projection are not parallel authorities.** The member proves the
    executable projection DENOTES its bound `CandidateClaim` on the equalities this
    NEUTRAL carrier can own: recomputed claim id self-consistency; plain target-path
    equality; payload materiality kind + commitment (recomputed from the elaborated
    bundle); applicability extent commitment (recomputed). Effective-action / canonical-
    intent / claim-action reconciliation is DEFERRED to the FI adapter's typed mapping
    (a `.lower()` string equality would both over- and under-bind), so this carrier does
    NOT prove action-family equality — the adapter does (step 3.2b).
  * **Every executable address lane obeys the v1 claim representability rule**
    (sol §4): a `CandidateClaim` (v1 target = a `(kind, label)` path tuple) paired
    with a facet / ordinal / compartment root on ANY populated address lane
    (target, relocation destination, move destination, relabel source/destination,
    move source/destination-parent) — or a non-null facet/special-mode mirror — is
    `CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE`.
  * SINGLE vs ATOMIC_GROUP ordered by `member_ordinal` (NOT `lo.sequence`) via
    `seq_root`.

EVIDENCE ONLY — the descriptor authorizes nothing. This carrier is untrusted
evidence until an adapter (step 3.2b) and an independent consumer RECONSTRUCT it
from typed inputs and compare roots. Possession of a hash-consistent descriptor is
NOT proof of late-waist extraction; the read-set manifest, the fail-closed decoy
validators, the resolver-binding recompute, and the three-way re-elaboration
equality (subject leaf == dry-run leaf == pre-apply leaf,
`EXECUTION_SUBJECT_REELABORATION_MISMATCH` before any tree write) live in the
adapter and the permit-consumption seam. The enum below owns those codes so there
is one vocabulary. Authority is minted only at the permit boundary after an
independent verifier (OLD minter stays `VERIFIER_ABSENT`).
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TypeGuard

from lawvm.core.execution_authorization import ExecutionAuthorization
from lawvm.core.frozen_values import _jsonable_value, freeze_mapping
from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    ParameterUpdateSpec,
    ScopePredicate,
    TargetVersionDependency,
    TextOccurrenceSelection,
    TextSelector,
)
from lawvm.core.range_migration import RangeMigrationSpec
from lawvm.core.parse_witness import ParseWitness, ResolutionWitness
from lawvm.core.mutation_boundary_proof import (
    PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID,
)
from lawvm.core.provenance import ExpiryOverride, OperationSource, SourceAnchor
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.substrate.canonical_json import CanonicalJsonError, canonical_json_bytes
from lawvm.substrate.roots import leaf_hash, seq_root

from .candidate import CandidateClaim
from .hashing import (
    JsonValue,
    SCHEMA_EXECUTION_SUBJECT,
    _DOMAIN_APPLICABILITY_EXTENT,
    _DOMAIN_ELABORATED_PAYLOAD,
    _DOMAIN_EXECUTION_SUBJECT,
    _DOMAIN_EXECUTION_SUBJECT_MEMBER,
    _normalize_required,
    _require_enum,
    is_content_hash,
)

# Closed neutral-core vocabularies the generic projection lanes must draw from
# (sol pass-3 HIGH 1: an advertised typed projection must not admit values it
# could never emit). ``_FACET_VALUES`` / ``_IR_KIND_VALUES`` are DERIVED from the
# owning core enums. ``_TARGET_UNIT_KINDS`` / ``_ROUTING_KINDS`` / ``_TARGET_FAMILIES``
# are FROZEN v1 wire mirrors of the owning core types (``TargetUnitKind``, the
# ``CanonicalIntent`` variant tags, ``NodeTarget``/``FacetTarget``/``TextTarget``):
# kept as schema-local literals on purpose so a later core union/Literal growth does
# NOT silently widen this frozen v1 acceptance set.
_FACET_VALUES = frozenset(member.value for member in FacetKind)
# A CONCRETE facet mirror for a facet-family target: not the null/NONE sentinel and
# not the WHOLE_ACT boundary sentinel (sol pass-4 fix 4).
_CONCRETE_FACET_VALUES = _FACET_VALUES - {FacetKind.NONE.value, FacetKind.WHOLE_ACT.value}
_IR_KIND_VALUES = frozenset(member.value for member in IRNodeKind)
_TARGET_UNIT_KINDS = frozenset({"section", "chapter", "part"})  # core TargetUnitKind
_ROUTING_KINDS = frozenset({"Replace", "Insert", "Repeal", "TextPatch", "Relabel", "Move"})
_TARGET_FAMILIES = frozenset({"node", "facet", "text"})

class ExecutionSubjectRejectionCode(StrEnum):
    """Closed vocabulary of typed execution-subject rejections (sol reconcile §§1-7)."""

    # Neutral-carrier rejections (raised here):
    #  * UNREPRESENTABLE_PROJECTION — malformed/incomplete v1 grammar (wrong shape/type);
    #  * CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE — a WELL-FORMED address whose facet/
    #    ordinal/compartment richness the v1 path-tuple claim cannot express;
    #  * INTERNAL_PROJECTION_INCONSISTENT — two projection fields contradict each other
    #    (a routing mirror disagreeing with the canonical address);
    #  * CLAIM_PROJECTION_MISMATCH — the projection does not denote the bound claim.
    CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE = "CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE"
    EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION = "EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION"
    EXECUTION_SUBJECT_INTERNAL_PROJECTION_INCONSISTENT = (
        "EXECUTION_SUBJECT_INTERNAL_PROJECTION_INCONSISTENT"
    )
    EXECUTION_SUBJECT_CLAIM_PROJECTION_MISMATCH = "EXECUTION_SUBJECT_CLAIM_PROJECTION_MISMATCH"
    # Adapter / consumption-seam rejections (raised by the jurisdiction adapter and
    # the permit-consumption gate; owned here so the vocabulary has a single owner):
    EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT = "EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT"
    EXECUTION_SUBJECT_REELABORATION_MISMATCH = "EXECUTION_SUBJECT_REELABORATION_MISMATCH"


class UnrepresentableSubjectError(ValueError):
    """A closed executable projection cannot faithfully back an execution subject."""

    def __init__(self, code: ExecutionSubjectRejectionCode, message: str) -> None:
        self.code = code
        super().__init__(f"{code.value}: {message}")


def _reject(code: ExecutionSubjectRejectionCode, message: str) -> UnrepresentableSubjectError:
    return UnrepresentableSubjectError(code, message)


_UNREPRESENTABLE = ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_UNREPRESENTABLE_PROJECTION
_CLAIM_MISMATCH = ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_CLAIM_PROJECTION_MISMATCH
_UNREPRESENTABLE_ADDRESS = (
    ExecutionSubjectRejectionCode.CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE
)
_INTERNAL_INCONSISTENT = (
    ExecutionSubjectRejectionCode.EXECUTION_SUBJECT_INTERNAL_PROJECTION_INCONSISTENT
)


class SubjectKind(StrEnum):
    """Whether the subject authorizes one operation or one atomic group."""

    SINGLE = "single"
    ATOMIC_GROUP = "atomic_group"


# The closed shape of ``closed_executable_operation`` (sol reconcile §1.1). Every
# key is MANDATORY and present with ``null`` / ``[]`` / the closed value; omission
# is forbidden so a subject cannot silently drop a load-bearing runner input.
_REQUIRED_CLOSED_OP_GROUPS: dict[str, tuple[str, ...]] = {
    # Pins the adapter grammar that produced the frontend-local subrecords, tying
    # the subject to a versioned read-set (the adapter validates their full fields).
    "projection_schema": ("adapter_id", "adapter_version", "read_set_manifest_id"),
    "operation_identity": (
        "op_id",
        "amendment_op_id",
        "legal_operation_id",
        "intrinsic_operation_id",
        "intrinsic_identity_schema",
        "intrinsic_identity_role",
        "qualification_residual_code",
    ),
    "execution_action": ("action",),
    "mutation_boundary_binding": (
        "legal_operation_projection_hash",
        "strip_root_prefix",
        "recipe_id",
    ),
    "resolved_target": ("address", "target_unit_kind", "effective_special_mode"),
    "resolved_relocation": ("destination_address", "move_destination"),
    "routing_intent": (
        "kind",
        "target_family",
        "target_leaf_kind",
        "target_facet",
        "relabel_source",
        "relabel_destination",
        "move_source",
        "move_destination_parent",
    ),
    "elaboration_bundle": (
        "payload_materiality_kind",
        "primary_ir",
        "cross_ir",
        "assigned_subsection_ir",
        "selected_slot_ir",
        "sparse_slot_bindings",
        "payload_completeness",
    ),
    "source_execution_slice": (
        "source_statute",
        "enacted",
        "effective",
        "expires",
        "operation_source_title",
        "resolved_source_issue_date",
        "resolved_source_title",
        "source_anchor",
        "descendant_scope_result",
    ),
}
_REQUIRED_CLOSED_OP_SCALARS: tuple[str, ...] = (
    "scope_confidence",
    "execution_provenance",
    "applicability",
)
_ADDRESS_KEYS = frozenset({"path", "special", "ordinals", "root"})
_IR_KEYS = frozenset({"kind", "label", "text", "attrs", "children"})
# The core `SourceAnchor.as_jsonable()` grammar (provenance.py) — a core-owned lane
# neutral core validates exactly (sol re-review HIGH 1).
_SOURCE_ANCHOR_KEYS = frozenset(
    {"source_artifact_id", "span_unit", "byte_offset", "byte_len", "quote_hash"}
)
# The routing_intent address-bearing lanes + the relocation lanes: every populated
# address here must satisfy the v1 claim representability rule (sol HIGH 4).
_ROUTING_ADDRESS_LANES = (
    "relabel_source",
    "relabel_destination",
    "move_source",
    "move_destination_parent",
)


# ---------------------------------------------------------------------------
# Neutral closed projection helpers (adapters build the closed pieces with these)
# ---------------------------------------------------------------------------


def closed_address_projection(
    address: LegalAddress | None,
    _address_type: type[LegalAddress] = LegalAddress,
    _kind_type: type[IRNodeKind] = IRNodeKind,
) -> JsonValue:
    """Losslessly project a `LegalAddress` to the canonical closed form.

    Enumerates ALL declared `LegalAddress` fields (``ir.py`` path/special/ordinals/
    root) so two addresses differing only in an ordinal or compartment root project
    to different bytes. ``None`` (no address) projects to ``null``.
    """

    if address is None:
        return None
    if type(address) is not _address_type:
        raise TypeError("closed_address_projection requires a LegalAddress or None")

    def _kind_wire(kind: JsonValue) -> str:
        # A few legacy frontend snapshot constructors put the owning
        # ``IRNodeKind`` enum in the path even though LegalAddress's canonical
        # waist is string-valued.  Normalize that typed enum at this closed
        # projection boundary so compile-account hashing remains total; reject
        # any other shape instead of stringifying an unknown semantic value.
        if isinstance(kind, str):
            return kind
        if type(kind) is _kind_type:
            return kind.value
        raise TypeError(
            "closed_address_projection path kinds must be strings or IRNodeKind"
        )

    return {
        "path": [[_kind_wire(kind), label] for kind, label in address.path],
        "special": None if address.special is None else address.special.value,
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
        "root": address.root,
    }


def closed_scope_predicate_projection(
    predicates: tuple[ScopePredicate, ...],
    _predicate_type: type[ScopePredicate] = ScopePredicate,
) -> JsonValue:
    """Project an ordered `ScopePredicate` tuple (sol reconcile §5).

    Outer predicate order is preserved (it is significant); only the ``includes``
    frozenset within each predicate is sorted (canonical JSON rejects sets).
    """

    projection: list[JsonValue] = []
    for index, predicate in enumerate(predicates):
        if type(predicate) is not _predicate_type:
            raise TypeError(f"applicability[{index}] must be a ScopePredicate")
        projection.append(
            {
                "dimension": predicate.dimension,
                "includes": sorted(predicate.includes),
            }
        )
    return projection


def closed_ir_projection(
    node: IRNode | None,
    _node_type: type[IRNode] = IRNode,
    _project_node: Callable[..., JsonValue] = IRNode.to_jsonable_dict,
) -> JsonValue:
    """Project an `IRNode` payload losslessly via ``to_jsonable_dict`` (incl. attrs).

    NOT ``irnode_content_hash`` (text only) or ``structural_subtree_hash`` (attrs
    blind): the executable payload identity requires exact attrs and child order.
    ``None`` projects to ``null``.
    """

    if node is None:
        return None
    if type(node) is not _node_type:
        raise TypeError("closed_ir_projection requires an IRNode or None")
    return _project_node(node)


def closed_source_anchor_projection(
    anchor: SourceAnchor,
    _anchor_type: type[SourceAnchor] = SourceAnchor,
) -> dict[str, JsonValue]:
    """Project one exact source anchor directly from its primitive fields."""

    if type(anchor) is not _anchor_type:
        raise TypeError(
            "closed_source_anchor_projection requires an exact SourceAnchor"
        )
    return {
        "source_artifact_id": anchor.source_artifact_id,
        "span_unit": "byte",
        "byte_offset": anchor.byte_offset,
        "byte_len": anchor.byte_len,
        "quote_hash": anchor.quote_hash,
    }


def _closed_text_selector_projection(selector: TextSelector) -> dict[str, JsonValue]:
    """Project one selector into the closed executable-operation identity.

    ``selection is None`` follows
    ``core.operation_identity.selector_legacy_selection_absent.v1`` and omits
    the key, so a selector with no explicit selection keeps its previous
    bytes. The legacy integer is not mapped onto a selection.
    """

    if type(selector) is not TextSelector:
        raise TypeError("text selector must be exactly TextSelector")
    selection = selector.selection
    if selection is not None and type(selection) is not TextOccurrenceSelection:
        raise TypeError(
            "TextSelector.selection must be exactly TextOccurrenceSelection or None"
        )
    projected: dict[str, JsonValue] = {
        "match_text": selector.match_text,
        "occurrence": selector.occurrence,
        "end_occurrence": selector.end_occurrence,
        "end_match_text": selector.end_match_text,
        "occurrence_mode": selector.occurrence_mode,
    }
    if selection is None:
        return projected
    projected["selection"] = selection.value
    return projected


def closed_legal_operation_projection(
    operation: LegalOperation,
    _operation_type: type[LegalOperation] = LegalOperation,
    _source_type: type[OperationSource] = OperationSource,
    _expiry_override_type: type[ExpiryOverride] = ExpiryOverride,
    _parse_witness_type: type[ParseWitness] = ParseWitness,
    _resolution_witness_type: type[ResolutionWitness] = ResolutionWitness,
    _target_version_dependency_type: type[TargetVersionDependency] = (
        TargetVersionDependency
    ),
    _parameter_update_type: type[ParameterUpdateSpec] = ParameterUpdateSpec,
    _range_migration_type: type[RangeMigrationSpec] = RangeMigrationSpec,
    _execution_authorization_type: type[ExecutionAuthorization] = (
        ExecutionAuthorization
    ),
    _project_address: Callable[[LegalAddress | None], JsonValue] = (
        closed_address_projection
    ),
    _project_ir: Callable[[IRNode | None], JsonValue] = closed_ir_projection,
    _project_scope: Callable[[tuple[ScopePredicate, ...]], JsonValue] = (
        closed_scope_predicate_projection
    ),
    _project_source_anchor: Callable[[SourceAnchor], dict[str, JsonValue]] = (
        closed_source_anchor_projection
    ),
    _project_jsonable: Callable[..., JsonValue] = _jsonable_value,
    _project_execution_authorization: Callable[..., JsonValue] = (
        ExecutionAuthorization.to_dict
    ),
    _project_range_migration: Callable[..., JsonValue] = RangeMigrationSpec.as_dict,
) -> dict[str, JsonValue]:
    """Project every core-owned ``LegalOperation`` field without frontend reach-back.

    The projection deliberately fails closed on a populated frontend-private
    ``scope_confidence`` rider.  Core can carry that protocol value but cannot
    interpret or canonically serialize a jurisdiction-local implementation.
    """

    if type(operation) is not _operation_type:
        raise TypeError("closed_legal_operation_projection requires an exact LegalOperation")
    if operation.scope_confidence is not None:
        raise TypeError(
            "closed LegalOperation projection cannot own frontend-private scope_confidence"
        )

    source: JsonValue = None
    if operation.source is not None:
        if type(operation.source) is not _source_type:
            raise TypeError("LegalOperation.source must be an exact OperationSource")
        expiry_chain: list[JsonValue] = []
        for index, override in enumerate(operation.source.expiry_chain):
            if type(override) is not _expiry_override_type:
                raise TypeError(
                    f"LegalOperation.source.expiry_chain[{index}] must be an exact ExpiryOverride"
                )
            expiry_chain.append(
                {
                    "source_statute_id": override.source_statute_id,
                    "source_title": override.source_title,
                    "enacted": override.enacted,
                    "effective": override.effective,
                    "new_expires": override.new_expires,
                    "section_labels": sorted(override.section_labels),
                }
            )
        source_anchor = operation.source.source_anchor
        source = {
            "statute_id": operation.source.statute_id,
            "title": operation.source.title,
            "enacted": operation.source.enacted,
            "effective": operation.source.effective,
            "expires": operation.source.expires,
            "expires_original": operation.source.expires_original,
            "expiry_chain": expiry_chain,
            "raw_text": operation.source.raw_text,
            "source_anchor": (
                _project_source_anchor(source_anchor)
                if source_anchor is not None
                else None
            ),
            "corrected_by": operation.source.corrected_by,
            "commencement_source": operation.source.commencement_source,
            "commencement_title": operation.source.commencement_title,
            "authority_layer": operation.source.authority_layer,
            "legal_status": operation.source.legal_status,
            "branch_id": operation.source.branch_id,
            "scenario_id": operation.source.scenario_id,
            "expected_apply_count": operation.source.expected_apply_count,
        }

    witness: JsonValue = None
    if operation.parse_witness is not None:
        if type(operation.parse_witness) is not _parse_witness_type:
            raise TypeError("LegalOperation.parse_witness must be an exact ParseWitness")
        resolution: JsonValue = None
        if operation.parse_witness.resolution is not None:
            if type(operation.parse_witness.resolution) is not _resolution_witness_type:
                raise TypeError(
                    "LegalOperation.parse_witness.resolution must be an exact ResolutionWitness"
                )
            resolution = {
                "resolver_rule_id": operation.parse_witness.resolution.resolver_rule_id,
                "antecedent_span": (
                    [
                        operation.parse_witness.resolution.antecedent_span[0],
                        operation.parse_witness.resolution.antecedent_span[1],
                    ]
                    if operation.parse_witness.resolution.antecedent_span
                    is not None
                    else None
                ),
                "context": _project_jsonable(
                    operation.parse_witness.resolution.context,
                    path="LegalOperation.parse_witness.resolution.context",
                ),
            }
        witness = {
            "rule_id": operation.parse_witness.rule_id,
            "source_span": (
                [
                    operation.parse_witness.source_span[0],
                    operation.parse_witness.source_span[1],
                ]
                if operation.parse_witness.source_span is not None
                else None
            ),
            "resolution": resolution,
        }

    text_patch: JsonValue = None
    if operation.text_patch is not None:
        text_patch = {
            "kind": operation.text_patch.kind.value,
            "selector": _closed_text_selector_projection(operation.text_patch.selector),
            "replacement": operation.text_patch.replacement,
        }

    execution_authorization: JsonValue = None
    if operation.execution_authorization is not None:
        if type(operation.execution_authorization) is not _execution_authorization_type:
            raise TypeError(
                "LegalOperation.execution_authorization must be an exact "
                "ExecutionAuthorization"
            )
        execution_authorization = _project_execution_authorization(
            operation.execution_authorization
        )

    target_version_dependency: JsonValue = None
    if operation.target_version_dependency is not None:
        if (
            type(operation.target_version_dependency)
            is not _target_version_dependency_type
        ):
            raise TypeError(
                "LegalOperation.target_version_dependency must be an exact "
                "TargetVersionDependency"
            )
        target_version_dependency = {
            "source_statute_id": (
                operation.target_version_dependency.source_statute_id
            ),
            "target": _project_address(operation.target_version_dependency.target),
            "rule_id": operation.target_version_dependency.rule_id,
            "source_span": [
                operation.target_version_dependency.source_span[0],
                operation.target_version_dependency.source_span[1],
            ],
        }

    text_split: JsonValue = None
    if operation.text_split is not None:
        split = operation.text_split

        text_split = {
            "source_rule_id": split.source_rule_id,
            "prefix_selector": _closed_text_selector_projection(split.prefix_selector),
            "children": [
                {
                    "kind": child.kind.value,
                    "label": child.label,
                    "end_selector": (
                        _closed_text_selector_projection(child.end_selector)
                        if child.end_selector is not None
                        else None
                    ),
                }
                for child in split.children
            ],
        }

    parameter_update: JsonValue = None
    if operation.parameter_update is not None:
        if type(operation.parameter_update) is not _parameter_update_type:
            raise TypeError(
                "LegalOperation.parameter_update must be an exact "
                "ParameterUpdateSpec"
            )
        parameter = operation.parameter_update
        parameter_update = {
            "rule_id": parameter.rule_id,
            "kind": parameter.kind,
            "before_value": parameter.before_value,
            "after_value": parameter.after_value,
            "source_clause_digest": parameter.source_clause_digest,
        }

    range_migration: JsonValue = None
    if operation.range_migration is not None:
        if type(operation.range_migration) is not _range_migration_type:
            raise TypeError(
                "LegalOperation.range_migration must be an exact "
                "RangeMigrationSpec"
            )
        range_migration = _project_range_migration(operation.range_migration)

    projection = {
        "op_id": operation.op_id,
        "sequence": operation.sequence,
        "action": operation.action.value,
        "target": _project_address(operation.target),
        "payload": _project_ir(operation.payload),
        "anchor": _project_address(operation.anchor),
        "insert_order": (
            operation.insert_order.value if operation.insert_order is not None else None
        ),
        "destination": _project_address(operation.destination),
        "source": source,
        "applicability": _project_scope(operation.applicability),
        "provenance_tags": list(operation.provenance_tags),
        "text_patch": text_patch,
        "group_id": operation.group_id,
        "witness_rule_id": operation.witness_rule_id,
        "parse_witness": witness,
        "scope_confidence": None,
        "move_destination": _project_address(operation.move_destination),
        "raw_text": operation.raw_text,
        "execution_authorization": execution_authorization,
        "snapshot_ownership": operation.snapshot_ownership,
        "target_version_dependency": target_version_dependency,
        # Keep every LegalOperation field in the closed projection, including
        # the optional typed structural split program.  ``None`` is deliberate:
        # the boundary manifest is total even for ordinary operations, while a
        # populated split remains committed in the same operation hash.
        "text_split": text_split,
        "parameter_update": parameter_update,
    }
    # The mutation-boundary read set is fixed-width.  Keep the optional rider
    # explicit as ``None`` for ordinary operations so the FI composite hash,
    # promotion frame, and generic boundary frame commit the same shape while
    # Japan may populate the typed range migration.
    projection["range_migration"] = range_migration
    return projection


def elaborated_payload_commitment(elaboration_bundle: JsonValue) -> str:
    """Commitment over the exact elaborated payload bundle (sol HIGH 3 / reconcile §1.2).

    A `CandidateClaim`'s ``payload_materiality_commitment`` MUST equal this over the
    subject's ``elaboration_bundle`` — the claim denotes the same closed elaborated
    body the runner executes, not a pre-elaboration ``lo.payload``.
    """

    return leaf_hash(_DOMAIN_ELABORATED_PAYLOAD, elaboration_bundle)


def applicability_extent_commitment(applicability: JsonValue) -> str:
    """Commitment over the ordered applicability projection (sol HIGH 3 / reconcile §5).

    A `CandidateClaim`'s ``extent_commitment`` MUST equal this over the subject's
    applicability tuple.
    """

    return leaf_hash(_DOMAIN_APPLICABILITY_EXTENT, applicability)


# ---------------------------------------------------------------------------
# Deep grammar validation of the closed executable projection (sol HIGH 2)
# ---------------------------------------------------------------------------


def _is_json_dict(value: JsonValue) -> TypeGuard[dict[str, JsonValue]]:
    return type(value) is dict


def _is_json_list(value: JsonValue) -> TypeGuard[list[JsonValue]]:
    return type(value) is list


def _as_mapping(value: JsonValue, where: str) -> dict[str, JsonValue]:
    if not _is_json_dict(value):
        raise _reject(_UNREPRESENTABLE, f"{where} must be an exact plain mapping")
    return value


def _as_list(value: JsonValue, where: str) -> list[JsonValue]:
    if not _is_json_list(value):
        raise _reject(_UNREPRESENTABLE, f"{where} must be an exact plain list")
    return value


def _require_exact_keys(mapping: dict[str, JsonValue], keys: frozenset[str], where: str) -> None:
    actual = set(mapping)
    missing = keys - actual
    surplus = actual - keys
    if missing:
        raise _reject(_UNREPRESENTABLE, f"{where} missing keys {sorted(missing)}")
    if surplus:
        raise _reject(_UNREPRESENTABLE, f"{where} carries unprojected keys {sorted(surplus)}")


def _require_str(value: JsonValue, where: str) -> str:
    if type(value) is not str:
        raise _reject(_UNREPRESENTABLE, f"{where} must be an exact string")
    return value


def _require_nonempty_str(value: JsonValue, where: str) -> str:
    text = _require_str(value, where)
    if not text.strip():
        raise _reject(_UNREPRESENTABLE, f"{where} must be a non-empty string")
    return text


def _require_opt_str(value: JsonValue, where: str) -> None:
    if value is not None and type(value) is not str:
        raise _reject(_UNREPRESENTABLE, f"{where} must be an exact string or null")


def _require_int(value: JsonValue, where: str) -> int:
    if type(value) is not int:
        raise _reject(_UNREPRESENTABLE, f"{where} must be an exact integer")
    return value


def _validate_exact_json_tree(value: JsonValue, where: str = "closed_executable_operation") -> None:
    """Reject foreign container/scalar subclasses before validating or hashing.

    Validation and canonical serialization must observe the same immutable-shape
    semantics.  A ``dict``/``list`` subclass can expose one view through iteration
    and another through ``items()`` or the JSON encoder, creating a validation-to-
    commitment substitution window.  The closed projection grammar is deliberately
    plain JSON, so exact builtins are the complete admitted population.
    """

    value_type = type(value)
    if value is None or value_type in (str, int, bool):
        return
    if value_type is list:
        for index, inner in enumerate(_as_list(value, where)):
            _validate_exact_json_tree(inner, f"{where}[{index}]")
        return
    if value_type is dict:
        mapping = _as_mapping(value, where)
        for key, inner in mapping.items():
            if type(key) is not str:
                raise _reject(_UNREPRESENTABLE, f"{where} carries a non-exact-string key")
            _validate_exact_json_tree(inner, f"{where}.{key}")
        return
    raise _reject(
        _UNREPRESENTABLE,
        f"{where} carries non-plain JSON value {value_type.__name__}",
    )


def _validate_source_anchor(value: JsonValue) -> None:
    """Validate the core `SourceAnchor` projection grammar (null when absent)."""

    if value is None:
        return
    where = "source_execution_slice.source_anchor"
    mapping = _as_mapping(value, where)
    _require_exact_keys(mapping, _SOURCE_ANCHOR_KEYS, where)
    _require_nonempty_str(mapping["source_artifact_id"], f"{where}.source_artifact_id")
    # `SourceAnchor.as_jsonable()` can only ever emit ``span_unit="byte"`` (provenance.py).
    if _require_str(mapping["span_unit"], f"{where}.span_unit") != "byte":
        raise _reject(_UNREPRESENTABLE, f"{where}.span_unit must be 'byte'")
    if _require_int(mapping["byte_offset"], f"{where}.byte_offset") < 0:
        raise _reject(_UNREPRESENTABLE, f"{where}.byte_offset must be >= 0")
    if _require_int(mapping["byte_len"], f"{where}.byte_len") <= 0:
        raise _reject(_UNREPRESENTABLE, f"{where}.byte_len must be > 0")
    if not is_content_hash(_require_str(mapping["quote_hash"], f"{where}.quote_hash")):
        raise _reject(_UNREPRESENTABLE, f"{where}.quote_hash must be a sha256:<64-lower-hex> digest")


def _validate_address(value: JsonValue, where: str, *, nullable: bool) -> None:
    if value is None:
        if nullable:
            return
        # A MISSING required address is malformed grammar, not a well-formed rich
        # address the claim cannot express (sol re-review LOW 6).
        raise _reject(_UNREPRESENTABLE, f"{where} address is required")
    mapping = _as_mapping(value, where)
    _require_exact_keys(mapping, _ADDRESS_KEYS, where)
    path = mapping["path"]
    if type(path) is not list or not path:
        raise _reject(_UNREPRESENTABLE, f"{where}.path must be an exact non-empty list")
    for index, element in enumerate(path):
        if (
            type(element) is not list
            or len(element) != 2
            or type(element[0]) is not str
            or type(element[1]) is not str
            or not element[0]
        ):
            raise _reject(_UNREPRESENTABLE, f"{where}.path[{index}] must be a [kind, label] pair")
    # ``special`` is a ``FacetKind.value`` or null (never an arbitrary string).
    special = mapping["special"]
    if special is not None and (type(special) is not str or special not in _FACET_VALUES):
        raise _reject(_UNREPRESENTABLE, f"{where}.special must be null or a FacetKind value")
    # Exact ``LegalAddress`` ordinal semantics (ir.py): sparse (index, ordinal) pairs
    # with index in range, 1-based ordinal value, unique indices.
    ordinals = mapping["ordinals"]
    if type(ordinals) is not list:
        raise _reject(_UNREPRESENTABLE, f"{where}.ordinals must be an exact list")
    depth = len(path)
    seen_indices: set[int] = set()
    for index, pair in enumerate(ordinals):
        if (
            type(pair) is not list
            or len(pair) != 2
            or type(pair[0]) is not int
            or type(pair[1]) is not int
        ):
            raise _reject(_UNREPRESENTABLE, f"{where}.ordinals[{index}] must be an [int, int] pair")
        path_index, ordinal_value = pair[0], pair[1]
        if not 0 <= path_index < depth:
            # Do NOT interpolate the untrusted `path_index`: a well-typed but out-of-range oversized
            # int (>~4300 decimal digits) would raw-raise in `str()` here before the typed rejection
            # is built (sol V2-rework-12 R5.1). `index`/`depth` are small, trusted counts.
            raise _reject(_UNREPRESENTABLE, f"{where}.ordinals[{index}] index out of range [0, {depth})")
        if ordinal_value < 1:
            raise _reject(_UNREPRESENTABLE, f"{where}.ordinals[{index}] value must be 1-based (>= 1)")
        if path_index in seen_indices:
            raise _reject(_UNREPRESENTABLE, f"{where}.ordinals index {path_index} appears more than once")
        seen_indices.add(path_index)
    # ``root`` is null (body) or a non-empty compartment name (never "").
    root = mapping["root"]
    if root is not None and (type(root) is not str or not root):
        raise _reject(_UNREPRESENTABLE, f"{where}.root must be null or a non-empty compartment name")


def _validate_ir(value: JsonValue, where: str) -> None:
    if value is None:
        return
    mapping = _as_mapping(value, where)
    _require_exact_keys(mapping, _IR_KEYS, where)
    if _require_str(mapping["kind"], f"{where}.kind") not in _IR_KIND_VALUES:
        raise _reject(_UNREPRESENTABLE, f"{where}.kind must be an IRNodeKind value")
    _require_opt_str(mapping["label"], f"{where}.label")
    _require_str(mapping["text"], f"{where}.text")
    _as_mapping(mapping["attrs"], f"{where}.attrs")
    children = mapping["children"]
    if not _is_json_list(children):
        raise _reject(_UNREPRESENTABLE, f"{where}.children must be an exact list")
    for index, child in enumerate(children):
        _validate_ir(child, f"{where}.children[{index}]")


def _validate_applicability(value: JsonValue) -> None:
    if type(value) is not list:
        raise _reject(_UNREPRESENTABLE, "applicability must be an exact list")
    for index, predicate in enumerate(_as_list(value, "applicability")):
        where = f"applicability[{index}]"
        mapping = _as_mapping(predicate, where)
        _require_exact_keys(mapping, frozenset({"dimension", "includes"}), where)
        # Exact typed `ScopePredicate` semantics (ir.py:179-193): a non-empty dimension
        # and a set — i.e. sorted, no duplicates (sol re-review HIGH 1).
        _require_nonempty_str(mapping["dimension"], f"{where}.dimension")
        includes = mapping["includes"]
        # `ScopePredicate.__post_init__` drops empty members and stores a set, so the
        # typed projection is a sorted list of non-empty unique strings.
        if type(includes) is not list or any(
            type(item) is not str or not item for item in includes
        ):
            raise _reject(_UNREPRESENTABLE, f"{where}.includes must be a list of non-empty strings")
        if list(includes) != sorted({item for item in includes if type(item) is str}):
            raise _reject(
                _UNREPRESENTABLE, f"{where}.includes must be a sorted set (no duplicates)"
            )


def _validate_range_migration(value: JsonValue) -> None:
    """Validate the optional closed projection of a range migration rider."""

    if value is None:
        return
    mapping = _as_mapping(value, "range_migration")
    _require_exact_keys(
        mapping,
        frozenset({"schema_version", "rule_id", "steps", "replay_authorized"}),
        "range_migration",
    )
    if mapping["schema_version"] != "lawvm.core.range_migration.v1":
        raise _reject(
            _UNREPRESENTABLE,
            "range_migration.schema_version is not the core v1 schema",
        )
    if mapping["rule_id"] != "core.range_migration.atomic_sibling_relabel.v1":
        raise _reject(
            _UNREPRESENTABLE,
            "range_migration.rule_id is not the core atomic relabel rule",
        )
    if mapping["replay_authorized"] is not False:
        raise _reject(
            _UNREPRESENTABLE,
            "range_migration.replay_authorized must be false",
        )
    steps = mapping["steps"]
    if type(steps) is not list or not steps:
        raise _reject(
            _UNREPRESENTABLE,
            "range_migration.steps must be a non-empty list",
        )
    for index, step in enumerate(_as_list(steps, "range_migration.steps")):
        where = f"range_migration.steps[{index}]"
        row = _as_mapping(step, where)
        _require_exact_keys(row, frozenset({"source", "destination", "replay_authorized"}), where)
        _validate_address(row["source"], f"{where}.source", nullable=False)
        _validate_address(row["destination"], f"{where}.destination", nullable=False)
        if row["replay_authorized"] is not False:
            raise _reject(_UNREPRESENTABLE, f"{where}.replay_authorized must be false")


def _validate_closed_operation(projection: JsonValue) -> dict[str, JsonValue]:
    """Validate the full v3 grammar of the closed executable projection (§1.1)."""

    try:
        _validate_exact_json_tree(projection)
    except RecursionError as exc:
        raise _reject(
            _UNREPRESENTABLE,
            "closed_executable_operation contains a cyclic or excessively deep JSON tree",
        ) from exc
    mapping = _as_mapping(projection, "closed_executable_operation")
    expected_top = set(_REQUIRED_CLOSED_OP_GROUPS) | set(_REQUIRED_CLOSED_OP_SCALARS)
    optional_top = {"range_migration"}
    actual_top = set(mapping)
    missing = expected_top - actual_top
    surplus = actual_top - expected_top - optional_top
    if missing:
        raise _reject(_UNREPRESENTABLE, f"closed_executable_operation missing keys {sorted(missing)}")
    if surplus:
        raise _reject(
            _UNREPRESENTABLE,
            f"closed_executable_operation carries unprojected keys {sorted(surplus)}",
        )
    for group, keys in _REQUIRED_CLOSED_OP_GROUPS.items():
        sub = _as_mapping(mapping[group], f"closed_executable_operation.{group}")
        _require_exact_keys(sub, frozenset(keys), f"closed_executable_operation.{group}")
    _validate_range_migration(mapping.get("range_migration"))

    # projection_schema pin (all string) — ties the frontend-local subrecords to a
    # versioned adapter grammar that validated their exact fields before construction.
    schema = _as_mapping(mapping["projection_schema"], "projection_schema")
    for key in ("adapter_id", "adapter_version", "read_set_manifest_id"):
        if not _require_str(schema[key], f"projection_schema.{key}").strip():
            raise _reject(_UNREPRESENTABLE, f"projection_schema.{key} must be non-empty")

    # Generic-typed lanes owned fully here (non-empty where the runner reads a value).
    _require_nonempty_str(
        _as_mapping(mapping["operation_identity"], "operation_identity")["op_id"], "op_id"
    )
    identity = _as_mapping(mapping["operation_identity"], "operation_identity")
    _require_nonempty_str(identity["amendment_op_id"], "amendment_op_id")
    _require_str(identity["legal_operation_id"], "legal_operation_id")
    _require_nonempty_str(
        identity["intrinsic_operation_id"], "intrinsic_operation_id"
    )
    _require_nonempty_str(
        identity["intrinsic_identity_schema"], "intrinsic_identity_schema"
    )
    _require_nonempty_str(
        identity["intrinsic_identity_role"], "intrinsic_identity_role"
    )
    _require_nonempty_str(
        identity["qualification_residual_code"],
        "qualification_residual_code",
    )
    _require_nonempty_str(
        _as_mapping(mapping["execution_action"], "execution_action")["action"], "action"
    )
    boundary_binding = _as_mapping(
        mapping["mutation_boundary_binding"],
        "mutation_boundary_binding",
    )
    operation_projection_hash = _require_str(
        boundary_binding["legal_operation_projection_hash"],
        "mutation_boundary_binding.legal_operation_projection_hash",
    )
    if not is_content_hash(operation_projection_hash):
        raise _reject(
            _UNREPRESENTABLE,
            "mutation_boundary_binding.legal_operation_projection_hash must be "
            "a canonical content hash",
        )
    recipe_id = _require_nonempty_str(
        boundary_binding["recipe_id"], "mutation_boundary_binding.recipe_id"
    )
    if recipe_id != PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID:
        raise _reject(
            _UNREPRESENTABLE,
            "mutation_boundary_binding.recipe_id is not the exact core per-op "
            "mutation-boundary verifier recipe",
        )
    strip_root_prefix = boundary_binding["strip_root_prefix"]
    if type(strip_root_prefix) is not list:
        raise _reject(
            _UNREPRESENTABLE,
            "mutation_boundary_binding.strip_root_prefix must be an exact list",
        )
    for index, step in enumerate(_as_list(strip_root_prefix, "mutation_boundary_binding.strip_root_prefix")):
        if (
            type(step) is not list
            or len(step) != 2
            or type(step[0]) is not str
            or not step[0].strip()
            or type(step[1]) is not str
        ):
            raise _reject(
                _UNREPRESENTABLE,
                "mutation_boundary_binding.strip_root_prefix"
                f"[{index}] must be [non-empty kind, string label]",
            )

    target = _as_mapping(mapping["resolved_target"], "resolved_target")
    _validate_address(target["address"], "resolved_target.address", nullable=False)
    if (
        _require_nonempty_str(target["target_unit_kind"], "resolved_target.target_unit_kind")
        not in _TARGET_UNIT_KINDS
    ):
        raise _reject(
            _UNREPRESENTABLE,
            f"resolved_target.target_unit_kind must be one of {sorted(_TARGET_UNIT_KINDS)}",
        )
    _require_opt_str(target["effective_special_mode"], "resolved_target.effective_special_mode")

    relocation = _as_mapping(mapping["resolved_relocation"], "resolved_relocation")
    _validate_address(
        relocation["destination_address"], "resolved_relocation.destination_address", nullable=True
    )
    _validate_address(
        relocation["move_destination"], "resolved_relocation.move_destination", nullable=True
    )

    routing = _as_mapping(mapping["routing_intent"], "routing_intent")
    if _require_nonempty_str(routing["kind"], "routing_intent.kind") not in _ROUTING_KINDS:
        raise _reject(
            _UNREPRESENTABLE,
            f"routing_intent.kind must be a CanonicalIntent variant {sorted(_ROUTING_KINDS)}",
        )
    if (
        _require_nonempty_str(routing["target_family"], "routing_intent.target_family")
        not in _TARGET_FAMILIES
    ):
        raise _reject(
            _UNREPRESENTABLE,
            f"routing_intent.target_family must be one of {sorted(_TARGET_FAMILIES)}",
        )
    _require_opt_str(routing["target_leaf_kind"], "routing_intent.target_leaf_kind")
    _require_opt_str(routing["target_facet"], "routing_intent.target_facet")
    for lane in _ROUTING_ADDRESS_LANES:
        _validate_address(routing[lane], f"routing_intent.{lane}", nullable=True)

    bundle = _as_mapping(mapping["elaboration_bundle"], "elaboration_bundle")
    _require_str(bundle["payload_materiality_kind"], "elaboration_bundle.payload_materiality_kind")
    for ir_key in ("primary_ir", "cross_ir", "assigned_subsection_ir", "selected_slot_ir"):
        _validate_ir(bundle[ir_key], f"elaboration_bundle.{ir_key}")
    sparse = bundle["sparse_slot_bindings"]
    if type(sparse) is not list:
        raise _reject(
            _UNREPRESENTABLE,
            "elaboration_bundle.sparse_slot_bindings must be an exact list",
        )
    for index, binding in enumerate(_as_list(sparse, "elaboration_bundle.sparse_slot_bindings")):
        _as_mapping(binding, f"elaboration_bundle.sparse_slot_bindings[{index}]")
    if bundle["payload_completeness"] is not None:
        _as_mapping(bundle["payload_completeness"], "elaboration_bundle.payload_completeness")

    slice_ = _as_mapping(mapping["source_execution_slice"], "source_execution_slice")
    _require_nonempty_str(slice_["source_statute"], "source_execution_slice.source_statute")
    # `OperationSource.enacted`/`effective` are typed default-EMPTY facts (provenance.py);
    # empty timing is a load-bearing absence the projection commits exactly. Grounded-date
    # sufficiency is an adapter/authorization completeness residual, not neutral grammar.
    _require_str(slice_["enacted"], "source_execution_slice.enacted")
    _require_str(slice_["effective"], "source_execution_slice.effective")
    _require_opt_str(slice_["expires"], "source_execution_slice.expires")
    _require_str(
        slice_["operation_source_title"],
        "source_execution_slice.operation_source_title",
    )
    _require_str(
        slice_["resolved_source_issue_date"],
        "source_execution_slice.resolved_source_issue_date",
    )
    _require_str(
        slice_["resolved_source_title"],
        "source_execution_slice.resolved_source_title",
    )
    _validate_source_anchor(slice_["source_anchor"])
    if slice_["descendant_scope_result"] is not None:
        _as_mapping(slice_["descendant_scope_result"], "source_execution_slice.descendant_scope_result")

    # Frontend-local subrecords: shape delegated to the pinned adapter grammar; the
    # neutral carrier only requires the right container kind (never an arbitrary type).
    if mapping["scope_confidence"] is not None:
        _as_mapping(mapping["scope_confidence"], "scope_confidence")
    provenance = _as_mapping(mapping["execution_provenance"], "execution_provenance")
    _require_str(provenance.get("variant"), "execution_provenance.variant")
    _validate_applicability(mapping["applicability"])

    # Every value must be canonical JSON (no float / set / bytes / arbitrary object).
    try:
        canonical_json_bytes(mapping)
    except CanonicalJsonError as exc:
        raise _reject(
            _UNREPRESENTABLE, f"closed_executable_operation is not canonical JSON: {exc}"
        ) from exc
    return mapping


def _address_is_plain_representable(address: JsonValue) -> bool:
    """Whether a projected address is a bare ``(kind, label)`` path (v1-claim-representable).

    Every NON-null ``special`` — including ``FacetKind.NONE`` (``""``) — blocks: a
    `CandidateClaim` v1 target is only a path tuple and cannot carry facet identity that
    `LegalAddress` distinguishes (sol reconcile §4 / pass-3).
    """

    mapping = _as_mapping(address, "address")
    if mapping.get("special") is not None:
        return False
    if mapping.get("ordinals"):
        return False
    if mapping.get("root") is not None:
        return False
    return True


def _check_addresses_representable(projection: dict[str, JsonValue]) -> None:
    """sol §4 / HIGH 4: EVERY populated executable address lane must be a plain path.

    `CandidateClaim` v1 target is only a ``(kind, label)`` path tuple; a facet,
    ordinal, or compartment root on any lane the claim/migration must cover is
    unrepresentable. Facet/leaf routing mirrors must equal the canonical address.
    """

    target = _as_mapping(projection["resolved_target"], "resolved_target")
    target_address = target["address"]
    routing = _as_mapping(projection["routing_intent"], "routing_intent")
    family = routing["target_family"]
    facet = routing["target_facet"]
    # Family ⟷ facet-mirror COHERENCE is checked FIRST — BEFORE any v1-richness
    # classification — so a contradictory/incomplete routing record is always an
    # INTERNAL_PROJECTION_INCONSISTENT contradiction, never mislabelled as a
    # well-formed-but-rich CANDIDATE_TARGET_ADDRESS_UNREPRESENTABLE when it is ALSO
    # rich (sol pass-5). node: no facet; facet: a concrete FacetKind mirror
    # (not null / NONE / WHOLE_ACT); text: no facet mirror (its selector rides
    # elsewhere).
    if family == "node":
        if facet is not None:
            raise _reject(
                _INTERNAL_INCONSISTENT,
                "routing_intent.target_facet is set on a node-family target",
            )
    elif family == "facet":
        if facet not in _CONCRETE_FACET_VALUES:
            raise _reject(
                _INTERNAL_INCONSISTENT,
                f"routing_intent.target_family='facet' requires a concrete FacetKind "
                f"mirror, got target_facet={facet!r}",
            )
    elif family == "text":
        if facet is not None:
            raise _reject(
                _INTERNAL_INCONSISTENT,
                "routing_intent.target_family='text' must not carry a facet mirror",
            )
    # Now the coherent record's v1-representability. A rich address, an execution
    # special mode, or a coherent facet/text family each carries identity the
    # path-tuple CandidateClaim v1 cannot express.
    if not _address_is_plain_representable(target_address):
        raise _reject(
            _UNREPRESENTABLE_ADDRESS,
            "resolved_target.address carries a facet/ordinal/compartment root; "
            "CandidateClaim v1 target is a path tuple and cannot represent it",
        )
    if target["effective_special_mode"] is not None:
        raise _reject(
            _UNREPRESENTABLE_ADDRESS,
            "resolved_target.effective_special_mode is a facet execution mode the "
            "path-tuple CandidateClaim v1 cannot own",
        )
    if family != "node":
        raise _reject(
            _UNREPRESENTABLE_ADDRESS,
            f"routing_intent.target_family {family!r} is a facet/text target; CandidateClaim "
            "v1 carries only a path tuple and cannot represent it",
        )
    address_map = _as_mapping(target_address, "resolved_target.address")
    path = _as_list(address_map["path"], "resolved_target.address.path")
    leaf_pair = path[-1]
    if type(leaf_pair) is not list or not leaf_pair:
        raise _reject(
            _INTERNAL_INCONSISTENT,
            "resolved_target.address.path leaf must be a non-empty [kind, label] pair",
        )
    leaf_kind = leaf_pair[0]
    # Node target: the leaf mirror must be present and equal the canonical address
    # leaf, and the declared target_unit_kind must appear in the canonical path (FI
    # keeps a coarse unit while appending descendant levels, so containment — not leaf
    # equality — is the neutral invariant; the leaf mirror stays exact separately).
    if routing["target_leaf_kind"] != leaf_kind:
        raise _reject(
            _INTERNAL_INCONSISTENT,
            f"routing_intent.target_leaf_kind {routing['target_leaf_kind']!r} != "
            f"canonical target leaf kind {leaf_kind!r} (null mirror is not accepted)",
        )
    path_kinds = {
        element[0]
        for element in path
        if type(element) is list and element
    }
    if target["target_unit_kind"] not in path_kinds:
        raise _reject(
            _INTERNAL_INCONSISTENT,
            f"resolved_target.target_unit_kind {target['target_unit_kind']!r} does not "
            f"appear in the canonical path kinds {sorted(str(kind) for kind in path_kinds)}",
        )
    # Relocation + relabel/move lanes: any populated address must be plain too.
    relocation = _as_mapping(projection["resolved_relocation"], "resolved_relocation")
    lanes: list[tuple[str, JsonValue]] = [
        ("resolved_relocation.destination_address", relocation["destination_address"]),
        ("resolved_relocation.move_destination", relocation["move_destination"]),
    ]
    for lane in _ROUTING_ADDRESS_LANES:
        lanes.append((f"routing_intent.{lane}", routing[lane]))
    for lane_name, lane_address in lanes:
        if lane_address is None:
            continue
        if not _address_is_plain_representable(lane_address):
            raise _reject(
                _UNREPRESENTABLE_ADDRESS,
                f"{lane_name} carries a facet/ordinal/compartment root the v1 claim "
                "cannot represent",
            )


def validate_closed_executable_projection(projection: JsonValue) -> dict[str, JsonValue]:
    """Prove the FULL v1 grammar AND the v0 member-representability rule of a closed
    executable projection WITHOUT binding a claim; return the validated mapping.

    This is exactly the grammar + representability gate ``ExecutionSubjectMember``
    enforces at ``__post_init__`` (minus the claim-denotation equalities, which require
    a claim). A caller that holds only the projection — e.g. the FI action-reconciliation
    kernel proving its fresh adapter extraction is a closed v0 member — MUST run this so
    that "the adapter did not raise" is never mistaken for grammatical + representability
    closure: the neutral grammar/ordinal-root/op_id and the facet-execution-mode /
    rich-address representability checks otherwise run only later, at member assembly.
    Raises the typed ``UnrepresentableSubjectError`` on any violation.
    """

    validated = _validate_closed_operation(projection)
    _check_addresses_representable(validated)
    return validated


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExecutionSubjectMember:
    """One executable operation bound into the subject.

    The scalar identity fields are sourced FROM ``candidate_claim`` (recomputing its
    id) AND the executable projection is proved to denote that claim (target-path,
    payload materiality kind + recomputed commitment, recomputed extent), so a member
    can neither commit a scalar that diverges from its claim nor bind an operation the
    claim's materiality does not denote. Identity is anchored to the IMMUTABLE canonical
    bytes of the projection, so no mutation of the exposed structure can change it.

    Proofs that require inputs this neutral carrier does not hold are DEFERRED to the FI
    adapter + the permit-consumption seam (step 3.2b): effective-action reconciliation
    through a typed FI mapping; claim-to-unique-accepted-`CandidateRecord` membership in
    a closed candidate set; the full `ResolverBinding` recompute + resolved-path/region
    containment; and independent re-extraction from the actual late waist. A caller-built
    claim whose commitments match a caller-built bundle is CONSISTENT here but is only
    AUTHORITATIVE once reconstructed from typed inputs at consumption.
    """

    member_ordinal: int
    candidate_claim: CandidateClaim
    resolver_binding_id: str
    closed_executable_operation: JsonValue
    _closed_operation_canonical: str = field(init=False, repr=False, compare=False)
    member_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.member_ordinal, int) or isinstance(self.member_ordinal, bool):
            raise TypeError("member_ordinal must be an int")
        if self.member_ordinal < 0:
            raise ValueError("member_ordinal must be non-negative")
        if not isinstance(self.candidate_claim, CandidateClaim):
            raise TypeError("candidate_claim must be a CandidateClaim")
        object.__setattr__(
            self,
            "resolver_binding_id",
            _normalize_required(self.resolver_binding_id, "resolver_binding_id"),
        )
        validated = _validate_closed_operation(self.closed_executable_operation)
        _check_addresses_representable(validated)
        self._check_claim_denoted(validated)
        # The IMMUTABLE identity boundary is the canonical bytes, not a Python object:
        # ``member_leaf_hash`` and every recompute are derived from a fresh parse of
        # this text, so no mutation of any exposed structure (including a ``FrozenDict``
        # base-class ``dict.__setitem__`` bypass) can change committed identity.
        object.__setattr__(
            self,
            "_closed_operation_canonical",
            canonical_json_bytes(validated).decode("utf-8"),
        )
        # A deep-frozen view is exposed for reads/serialization convenience; identity
        # never trusts it.
        object.__setattr__(self, "closed_executable_operation", freeze_mapping(validated))
        object.__setattr__(
            self,
            "member_leaf_hash",
            leaf_hash(_DOMAIN_EXECUTION_SUBJECT_MEMBER, self._identity_body()),
        )

    def _parsed_operation(self) -> JsonValue:
        """The closed operation re-parsed from the immutable canonical bytes."""

        return json.loads(self._closed_operation_canonical)

    def operation_id(self) -> str:
        """Stable operation id owned by the validated executable projection.

        The value is read from the immutable canonical bytes, never from the
        exposed frozen view.  Account-side trace strings can therefore be
        checked against the operation owner without reinterpreting raw input or
        trusting a caller-maintained duplicate.
        """

        parsed = self._parsed_operation()
        if not _is_json_dict(parsed):
            raise TypeError("closed executable operation must decode to an exact dict")
        identity = _as_mapping(parsed["operation_identity"], "operation_identity")
        return _require_str(identity["op_id"], "operation_identity.op_id")

    def _check_claim_denoted(self, projection: dict[str, JsonValue]) -> None:
        """sol HIGH 3: prove the executable projection DENOTES the bound claim."""

        claim = self.candidate_claim
        # Claim self-consistency: the stored id equals a live recompute of its body.
        if claim.recompute_id() != claim.candidate_claim_id:
            raise _reject(_CLAIM_MISMATCH, "candidate_claim id is not internally consistent")

        # Plain target path equality. The frozen projection stores the path as a
        # tuple-of-tuples; normalize both sides so the comparison is form-agnostic.
        resolved_target = _as_mapping(projection["resolved_target"], "resolved_target")
        target_address = _as_mapping(
            resolved_target["address"],
            "resolved_target.address",
        )
        path = _as_list(target_address["path"], "resolved_target.address.path")
        projected_path = tuple(
            tuple(pair)
            for pair in path
            if type(pair) is list
        )
        claim_path = tuple((kind, label) for kind, label in claim.target_address)
        if projected_path != claim_path:
            raise _reject(
                _CLAIM_MISMATCH,
                f"resolved_target.address.path {projected_path} != "
                f"claim.target_address {claim_path}",
            )

        # NOTE (sol re-review MEDIUM 5): action-family reconciliation is DEFERRED to the
        # FI adapter (step 3.2b). A `.lower()` string equality between `claim.action_family`
        # and `routing_intent.kind` is neither necessary (FI lowers RENUMBER->relabel and
        # facet INSERT->Replace, which a spelling match would wrongly reject) nor sufficient
        # (a routing string proves nothing about the effective ResolvedOp action). The
        # adapter must prove effective action == canonical intent == claim action through a
        # typed FI mapping, and validate `execution_action.action`. Baking `.lower()` here
        # would both over- and under-bind, so it is intentionally not enforced.

        # Payload materiality kind + commitment recomputed from the elaborated bundle.
        bundle = _as_mapping(projection["elaboration_bundle"], "elaboration_bundle")
        if claim.payload_materiality_kind().value != bundle["payload_materiality_kind"]:
            raise _reject(
                _CLAIM_MISMATCH,
                f"claim.payload_materiality_kind {claim.payload_materiality_kind().value!r} != "
                f"elaboration_bundle kind {bundle['payload_materiality_kind']!r}",
            )
        if claim.payload_materiality_commitment() != elaborated_payload_commitment(bundle):
            raise _reject(
                _CLAIM_MISMATCH,
                "claim.payload_materiality_commitment does not match the elaborated payload bundle",
            )

        # Extent commitment recomputed from the applicability projection.
        if claim.extent_commitment() != applicability_extent_commitment(projection["applicability"]):
            raise _reject(
                _CLAIM_MISMATCH,
                "claim.extent_commitment does not match the applicability projection",
            )

    def _identity_body(self) -> dict[str, JsonValue]:
        claim = self.candidate_claim
        return {
            "schema": SCHEMA_EXECUTION_SUBJECT,
            "record": "execution_subject_member",
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "member_ordinal": self.member_ordinal,
            "candidate_claim_id": claim.recompute_id(),
            "candidate_id": claim.candidate_id(),
            "operation_materiality_commitment": claim.operation_materiality_commitment(),
            "resolver_binding_id": self.resolver_binding_id,
            "effective_time_scope": claim.effective_time_scope().to_canonical_dict(),
            "jurisdiction": claim.jurisdiction,
            "branch_id": claim.branch_id,
            "authority_regime": claim.authority_regime(),
            "target_region": list(claim.target_region()),
            "expected_migration_paths": list(claim.expected_migration_paths()),
            "expected_recovery_paths": list(claim.expected_recovery_paths()),
            "expected_editorial_projection_paths": list(
                claim.expected_editorial_projection_paths()
            ),
            "closed_executable_operation": self._parsed_operation(),
        }

    def recompute_leaf_hash(self) -> str:
        """Recompute the member leaf live from the immutable canonical bytes."""

        return leaf_hash(_DOMAIN_EXECUTION_SUBJECT_MEMBER, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "member_leaf_hash": self.member_leaf_hash}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ExecutionSubjectDescriptor:
    """Closed commitment to the exact operation(s) a permit may execute.

    EVIDENCE ONLY — authorizes nothing. The member root is built from a LIVE
    recompute of every member leaf (rejecting any cached/live mismatch), and
    ``recompute_root()`` rebuilds it again, so no member→descriptor tamper window
    exists and a consumer can detect a stale cached root.
    """

    kind: SubjectKind
    members: tuple[ExecutionSubjectMember, ...]
    atomic_group_id: str | None = None
    member_root: str = field(init=False)
    execution_subject_root: str = field(init=False)

    def __post_init__(self) -> None:
        _require_enum(self.kind, SubjectKind, "kind")
        members = tuple(self.members)
        if not members:
            raise ValueError("execution subject must have at least one member")
        for index, member in enumerate(members):
            if not isinstance(member, ExecutionSubjectMember):
                raise TypeError(f"members[{index}] must be an ExecutionSubjectMember")
            # Reject a member whose cached leaf disagrees with a live recompute (a
            # projection mutated between member and descriptor construction).
            if member.recompute_leaf_hash() != member.member_leaf_hash:
                raise UnrepresentableSubjectError(
                    _UNREPRESENTABLE,
                    f"members[{index}] cached member_leaf_hash disagrees with live recompute",
                )
        ordinals = [member.member_ordinal for member in members]
        if sorted(ordinals) != list(range(len(members))):
            raise ValueError(
                "member_ordinal values must be a contiguous 0..n-1 permutation, "
                f"got {sorted(ordinals)}"
            )
        ordered = tuple(sorted(members, key=lambda member: member.member_ordinal))
        object.__setattr__(self, "members", ordered)
        if self.kind is SubjectKind.SINGLE:
            if len(ordered) != 1:
                raise ValueError("a SINGLE subject must bind exactly one member")
            if self.atomic_group_id is not None:
                raise ValueError("a SINGLE subject must not carry an atomic_group_id")
        else:
            if len(ordered) < 2:
                raise ValueError("an ATOMIC_GROUP subject must bind at least two members")
            group_id = self.atomic_group_id
            if not group_id:
                raise ValueError("an ATOMIC_GROUP subject must carry an atomic_group_id")
            object.__setattr__(
                self, "atomic_group_id", _normalize_required(group_id, "atomic_group_id")
            )
        member_root = seq_root(
            _DOMAIN_EXECUTION_SUBJECT_MEMBER,
            [member.recompute_leaf_hash() for member in ordered],
        )
        object.__setattr__(self, "member_root", member_root)
        object.__setattr__(
            self,
            "execution_subject_root",
            leaf_hash(_DOMAIN_EXECUTION_SUBJECT, self._identity_body(member_root)),
        )

    def _identity_body(self, member_root: str) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_EXECUTION_SUBJECT,
            "record": "execution_subject",
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "kind": self.kind.value,
            "atomic_group_id": self.atomic_group_id,
            "member_count": len(self.members),
            "member_root": member_root,
        }

    def recompute_root(self) -> str:
        """Recompute the subject root live, rebuilding every member leaf."""

        member_root = seq_root(
            _DOMAIN_EXECUTION_SUBJECT_MEMBER,
            [member.recompute_leaf_hash() for member in self.members],
        )
        return leaf_hash(_DOMAIN_EXECUTION_SUBJECT, self._identity_body(member_root))

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(self.member_root),
            "members": [member.to_canonical_dict() for member in self.members],
            "execution_subject_root": self.execution_subject_root,
        }


_EXECUTION_SUBJECT_PROJECTION_KEYS = frozenset(
    {
        "schema",
        "record",
        "authority_plane",
        "authorizes_mutation",
        "kind",
        "atomic_group_id",
        "member_count",
        "member_root",
        "members",
        "execution_subject_root",
    }
)
_EXECUTION_SUBJECT_MEMBER_PROJECTION_KEYS = frozenset(
    {
        "schema",
        "record",
        "authority_plane",
        "authorizes_mutation",
        "member_ordinal",
        "candidate_claim_id",
        "candidate_id",
        "operation_materiality_commitment",
        "resolver_binding_id",
        "effective_time_scope",
        "jurisdiction",
        "branch_id",
        "authority_regime",
        "target_region",
        "expected_migration_paths",
        "expected_recovery_paths",
        "expected_editorial_projection_paths",
        "closed_executable_operation",
        "member_leaf_hash",
    }
)


def execution_subject_root_from_canonical_projection(
    projection: JsonValue,
) -> str:
    """Recompute the owner root from detached canonical projection content.

    This is commitment checking, not a second semantic validation of the
    candidate claim. The caller must separately establish that the projection
    came from a validated subject; this function rejects shape drift, validates
    the closed executable-operation grammar, and never trusts carried roots.
    """

    if type(projection) is not dict:
        raise TypeError("execution-subject projection must be exactly dict")
    mapping = _as_mapping(projection, "execution-subject projection")
    if frozenset(mapping) != _EXECUTION_SUBJECT_PROJECTION_KEYS:
        raise ValueError("execution-subject projection has missing or unknown keys")
    members_value = mapping["members"]
    if type(members_value) is not list or not members_value:
        raise ValueError("execution-subject members must be a non-empty exact list")
    member_hashes: list[str] = []
    ordinals: list[int] = []
    for index, member_value in enumerate(members_value):
        if type(member_value) is not dict:
            raise TypeError(f"execution-subject members[{index}] must be exactly dict")
        member = _as_mapping(member_value, f"execution-subject members[{index}]")
        if frozenset(member) != _EXECUTION_SUBJECT_MEMBER_PROJECTION_KEYS:
            raise ValueError(
                f"execution-subject members[{index}] has missing or unknown keys"
            )
        ordinal = member["member_ordinal"]
        if type(ordinal) is not int or ordinal < 0:
            raise ValueError(
                f"execution-subject members[{index}].member_ordinal is invalid"
            )
        validate_closed_executable_projection(
            member["closed_executable_operation"]
        )
        carried_leaf = member["member_leaf_hash"]
        if type(carried_leaf) is not str or not is_content_hash(carried_leaf):
            raise ValueError(
                f"execution-subject members[{index}].member_leaf_hash is invalid"
            )
        member_body = {
            key: value
            for key, value in member.items()
            if key != "member_leaf_hash"
        }
        computed_leaf = leaf_hash(
            _DOMAIN_EXECUTION_SUBJECT_MEMBER,
            member_body,
        )
        if carried_leaf != computed_leaf:
            raise ValueError(
                f"execution-subject members[{index}] carries a stale leaf hash"
            )
        ordinals.append(ordinal)
        member_hashes.append(computed_leaf)
    if ordinals != list(range(len(ordinals))):
        raise ValueError(
            "execution-subject members must be ordered by contiguous ordinal"
        )
    member_root = seq_root(_DOMAIN_EXECUTION_SUBJECT_MEMBER, member_hashes)
    if mapping["member_count"] != len(member_hashes):
        raise ValueError("execution-subject member_count is stale")
    if mapping["member_root"] != member_root:
        raise ValueError("execution-subject member_root is stale")
    subject_body = {
        key: value
        for key, value in mapping.items()
        if key not in {"members", "execution_subject_root"}
    }
    computed_root = leaf_hash(
        _DOMAIN_EXECUTION_SUBJECT,
        subject_body,
    )
    if mapping["execution_subject_root"] != computed_root:
        raise ValueError("execution-subject root is stale")
    return computed_root
