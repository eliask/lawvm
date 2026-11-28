"""Bounded interpretation-candidate observation over exact source topology.

Owned by the maintained Finland base elaborator. Proposes transparent
provisions-wrapper carriers and direct section-node candidates as observation
only — never LegalLocus, genesis members, attachment/legal-body rulings, or
split/collapse/proved-absence positives.
"""

from dataclasses import dataclass
from typing import assert_never

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.enactment_genesis.account import (
    FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0,
    BoundedContentBankClaim,
    BoundedPlainSectionContentBank,
    InterpretationCandidateKind,
    InterpretationDispositionKind,
    InterpretationDispositionRow,
    InterpretationObservationFacet,
    InterpretationResidualDecision,
    InterpretationResidualRuleId,
    InterpretationResidualScopeKind,
    InterpretationResidualWitnessRow,
    InterpretationSupportEdgeRow,
    PlainSectionBuildPackage,
    PlainSectionComponentRole,
    PlainSectionContentAccount,
    PlainSectionContentContribution,
    PlainSectionContentDispositionKind,
    PlainSectionContentDispositionRow,
    PlainSectionMappingRow,
    PlainSectionNormalizationRuleId,
    PlainSectionNormalizationWitness,
    PlainSectionResidualRuleId,
    PlainSectionResolutionWitness,
    SectionNodeCandidateRow,
    StructuralSourceOccurrenceRow,
    TransparentCarrierProposalRow,
    bounded_plain_section_content_bank_root_for,
    interpretation_disposition_root_for,
    interpretation_observation_root_for,
    interpretation_residual_root_for,
    interpretation_support_edge_root_for,
    plain_section_content_account_root_for,
    plain_section_contribution_root_for,
    plain_section_disposition_root_for,
    plain_section_evidence_root_for,
    plain_section_ir_value_root,
    plain_section_mapping_root_for,
    plain_section_normalization_witness_root_for,
    plain_section_resolution_root_for,
    plain_section_support_root_for,
    section_node_candidate_root_for,
    transparent_carrier_proposal_root_for,
)
from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
    ALLOWED_WRAPPER_ATTR_EXPANDED_NAMES,
    ATTACHMENTS_NAME_ATTR,
    CONTENT_LOCAL_NAME,
    HEADING_LOCAL_NAME,
    NUM_LOCAL_NAME,
    POSITIVE_ELEMENT_NAMESPACES,
    PROVISIONS_WRAPPER_LOCAL_NAME,
    PROVISIONS_WRAPPER_NAME_ATTR,
    P_LOCAL_NAME,
    SECTION_EID_ATTR,
    SECTION_LOCAL_NAME,
    SUBSECTION_LOCAL_NAME,
    WRAPPER_NAME_ATTR_EXPANDED,
    XML_BOUNDARY_WHITESPACE,
    contribution_key_for,
    exact_attr_value,
    index_syntax_units,
)
from lawvm.finland.enactment_genesis.request import (
    FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1,
    FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
    FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    FinlandEnactmentGenesisRequest,
    SUPPORTED_INTERPRETATION_OBSERVATION_POLICY_ID,
    SUPPORTED_PARSER_FREEZE_POLICY_ID,
    SUPPORTED_PLAIN_DIRECT_SECTION_CONTENT_PROFILE_IDS,
    SUPPORTED_TOPOLOGY_PROFILE_ID,
)
from lawvm.finland.exact_source_topology.account import (
    FinlandSourceTopologyAttempt,
)
from lawvm.finland.exact_source_topology.population import (
    FinlandSourceStructuralOccurrence,
    SourceCarrierMarker,
    SourcePopulationChannel,
    SourceRegionKind,
    occurrence_leaf,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSyntaxUnit,
    FrozenSyntaxUnitKind,
)
from lawvm.substrate.roots import leaf_hash, seq_root

# Re-export declarative constants for observation-checker imports.
# Content-profile and interpretation eligibility decisions stay in this module;
# the independent checker evaluates the same declarative constants locally and
# must not import these decision helpers.
UNSUPPORTED_POLICY_SNIPPET = (
    "unsupported interpretation observation policy or consumer binding"
)


def interpretation_policy_compatible(request: FinlandEnactmentGenesisRequest) -> bool:
    """True when the bound interpretation policy matches supported consumers."""
    if (
        request.interpretation_observation_policy_id
        != SUPPORTED_INTERPRETATION_OBSERVATION_POLICY_ID
    ):
        return False
    if request.profile_id != FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0:
        return False
    topology_request = request.exact_source_topology.request
    return (
        topology_request.profile_id == SUPPORTED_TOPOLOGY_PROFILE_ID
        and topology_request.parser_freeze_policy_id
        == SUPPORTED_PARSER_FREEZE_POLICY_ID
    )


def syntax_subtree_evidence_root(unit: FinlandFrozenSyntaxUnit) -> str:
    """Frozen syntax subtree evidence for a section-node candidate."""
    return leaf_hash(
        "fi.enactment_genesis.interpretation.syntax_subtree_evidence",
        {
            "unit_id": unit.unit_id,
            "kind": str(unit.kind),
            "namespace_uri": unit.namespace_uri,
            "local_name": unit.local_name,
            "attributes": [list(pair) for pair in unit.attributes],
            "text": unit.text,
            "tail": unit.tail,
            "children_root": seq_root(
                "fi.enactment_genesis.interpretation.syntax_subtree_children",
                [syntax_subtree_evidence_root(child) for child in unit.children],
            ),
            "source_path": unit.source_path,
            "document_order_index": unit.document_order_index,
        },
    )


def local_syntax_evidence_root(unit: FinlandFrozenSyntaxUnit) -> str:
    """Exact local frozen-syntax witness for one residual occurrence.

    Covers kind, expanded name footing, all attributes, direct text, tail, and
    ordered child unit references — not a recursive subtree digest and not a
    truncated diagnostic snippet.
    """
    return leaf_hash(
        "fi.enactment_genesis.interpretation.local_syntax_evidence",
        {
            "unit_id": unit.unit_id,
            "kind": str(unit.kind),
            "namespace_uri": unit.namespace_uri,
            "local_name": unit.local_name,
            "attributes": [list(pair) for pair in unit.attributes],
            "text": unit.text,
            "tail": unit.tail,
            "ordered_child_unit_ids": [child.unit_id for child in unit.children],
        },
    )


def _insignificant_text(value: str | None) -> bool:
    return value is None or value.strip() == ""


def _is_section_element(occurrence: FinlandSourceStructuralOccurrence) -> bool:
    return (
        occurrence.local_name == SECTION_LOCAL_NAME
        and occurrence.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
    )


def _is_provisions_wrapper_unit(unit: FinlandFrozenSyntaxUnit) -> bool:
    return (
        unit.kind is FrozenSyntaxUnitKind.ELEMENT
        and unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
        and unit.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
        and exact_attr_value(unit, WRAPPER_NAME_ATTR_EXPANDED)
        == PROVISIONS_WRAPPER_NAME_ATTR
    )


def _wrapper_attrs_allowed(unit: FinlandFrozenSyntaxUnit) -> bool:
    for key, _value in unit.attributes:
        if key not in ALLOWED_WRAPPER_ATTR_EXPANDED_NAMES:
            return False
    return (
        exact_attr_value(unit, WRAPPER_NAME_ATTR_EXPANDED)
        == PROVISIONS_WRAPPER_NAME_ATTR
    )


def _candidate_id(
    kind: InterpretationCandidateKind, occurrence_id: str
) -> str:
    return f"interp:{kind.value}:{occurrence_id}"


def _edge_id(parent_candidate_id: str, ordinal: int, child_occurrence_id: str) -> str:
    return f"edge:{parent_candidate_id}:{ordinal}:{child_occurrence_id}"


_SNIPPET_BUDGET = 400
_SNIPPET_TEXT_BUDGET = 120
_SNIPPET_TAIL_BUDGET = 120
_SNIPPET_NAME_BUDGET = 80
_SNIPPET_ATTR_COUNT = 6
_SNIPPET_TRUNCATION_MARKER = "…"


def _clip_with_truncation_marker(value: str, budget: int) -> str:
    """Return ``value`` clipped to ``budget``, marking when content was cut."""
    if budget <= 0:
        return ""
    if len(value) <= budget:
        return value
    marker = _SNIPPET_TRUNCATION_MARKER
    if budget == 1:
        return marker
    return value[: budget - len(marker)] + marker


def _significant_field_excerpt(value: str, budget: int) -> str:
    """Return up to ``budget`` source chars that reach non-whitespace content.

    Leading whitespace is preserved when the significant content already fits
    inside a prefix window. Whenever leading whitespace would crowd out
    significant content near the budget edge, the excerpt slides so a useful
    significant window is displayed. Omitted prefix/suffix bytes are marked
    with ``…`` inside the budget; omission flags always agree with the final
    displayed source slice after marker costs are reserved. Exact frozen
    text/tail bytes remain untouched in ``local_syntax_evidence_root``.
    """
    if budget <= 0 or not value:
        return ""
    significant_at = 0
    while significant_at < len(value) and value[significant_at].isspace():
        significant_at += 1
    if significant_at >= len(value):
        return _clip_with_truncation_marker(value, budget)

    # Prefer a window that ends after as much significant content as fits.
    # When start stays 0, leading whitespace in a short value is preserved.
    end = min(len(value), significant_at + budget)
    start = max(0, end - budget)
    if start == 0 and end == len(value):
        return value[start:end]

    marker = _SNIPPET_TRUNCATION_MARKER
    # Marker cost and body bounds are interdependent: shrinking the body to
    # reserve a left marker can newly omit a right-edge character. Refit until
    # the displayed slice and the omission flags agree.
    omitted_left = start > 0
    omitted_right = end < len(value)
    body_start = start
    body_end = end
    for _ in range(4):
        marker_cost = int(omitted_left) + int(omitted_right)
        if budget <= marker_cost:
            return marker * min(budget, marker_cost)
        body_budget = budget - marker_cost
        body_end = min(len(value), significant_at + body_budget)
        body_start = max(0, body_end - body_budget)
        next_left = body_start > 0
        next_right = body_end < len(value)
        if next_left == omitted_left and next_right == omitted_right:
            break
        omitted_left = next_left
        omitted_right = next_right
    body = value[body_start:body_end]
    return (
        (marker if omitted_left else "")
        + body
        + (marker if omitted_right else "")
    )


def snippet_for_syntax_unit(unit: FinlandFrozenSyntaxUnit | None) -> str | None:
    """Source-derived residual witness snippet (declarative evidence encoding).

    Bounded diagnostic only — exact coverage is ``local_syntax_evidence_root``.
    Budget is field-partitioned: the element name/prefix is bounded, and
    significant text/tail (and the ``|tail:`` label) are reserved so long
    names or attributes cannot hide the local field that motivates a residual.
    Cut names and sliced fields mark omission inside the 400-character bound.
    """
    if unit is None:
        return None
    text = unit.text or ""
    text_piece = (
        _significant_field_excerpt(text, _SNIPPET_TEXT_BUDGET) if text else ""
    )
    tail = unit.tail or ""
    tail_piece = (
        f"|tail:{_significant_field_excerpt(tail, _SNIPPET_TAIL_BUDGET)}"
        if not _insignificant_text(tail)
        else ""
    )
    reserved_suffix = f"{text_piece}{tail_piece}"
    # Open-tag budget never consumes the reserved significant-field suffix.
    open_budget = max(0, _SNIPPET_BUDGET - len(reserved_suffix))
    # "<" + name + ">" consume the minimum open-tag footprint.
    name_room = max(0, open_budget - 2)
    name_budget = min(_SNIPPET_NAME_BUDGET, name_room)
    name = _clip_with_truncation_marker(unit.local_name, name_budget)
    open_prefix = f"<{name}"
    attr_budget = max(0, open_budget - len(open_prefix) - 1)
    attr_parts: list[str] = []
    used = 0
    for key, value in unit.attributes[:_SNIPPET_ATTR_COUNT]:
        if used >= attr_budget:
            break
        piece = f' {key}="{value}"'
        room = attr_budget - used
        if len(piece) > room:
            clipped = _clip_with_truncation_marker(piece, room)
            if clipped:
                attr_parts.append(clipped)
            break
        attr_parts.append(piece)
        used += len(piece)
    return f"{open_prefix}{''.join(attr_parts)}>{reserved_suffix}"


def _canonical_topology_attempts(
    request: FinlandEnactmentGenesisRequest,
) -> tuple[FinlandSourceTopologyAttempt, ...]:
    """v1 emission order: revisions by ``revision_id``, then source occurrence order."""
    return tuple(
        sorted(
            request.exact_source_topology.account.attempts,
            key=lambda attempt: attempt.revision_id,
        )
    )


def propose_interpretation_observation(
    request: FinlandEnactmentGenesisRequest,
) -> InterpretationObservationFacet:
    """Build the total interpretation-candidate facet for ``request``."""
    policy_id = request.interpretation_observation_policy_id
    dispositions: list[InterpretationDispositionRow] = []
    carriers: list[TransparentCarrierProposalRow] = []
    sections: list[SectionNodeCandidateRow] = []
    edges: list[InterpretationSupportEdgeRow] = []
    residuals: list[InterpretationResidualWitnessRow] = []

    if not interpretation_policy_compatible(request):
        return _all_residual_facet(
            request=request,
            policy_id=policy_id,
            residual_rule=InterpretationResidualRuleId.UNSUPPORTED_POLICY,
            snippet=UNSUPPORTED_POLICY_SNIPPET,
        )

    bindings_by_revision = {
        binding.revision_id: binding for binding in request.revision_syntax_bindings
    }

    for attempt in _canonical_topology_attempts(request):
        by_id = {occ.occurrence_id: occ for occ in attempt.occurrences}
        binding = bindings_by_revision.get(attempt.revision_id)
        syntax = None if binding is None else binding.syntax
        units = index_syntax_units(syntax) if syntax is not None else {}

        primary_bodies = [
            occ
            for occ in attempt.occurrences
            if occ.carrier_marker is SourceCarrierMarker.PRIMARY_BODY
        ]
        primary_body = primary_bodies[0] if len(primary_bodies) == 1 else None

        positive_occurrence_ids: set[str] = set()
        if primary_body is not None and syntax is not None:
            for child_id in primary_body.ordered_child_ids:
                child = by_id.get(child_id)
                if child is None:
                    continue
                unit = units.get(child.syntax_unit_id)
                if unit is None or not _is_provisions_wrapper_unit(unit):
                    continue
                if child.parent_occurrence_id != primary_body.occurrence_id:
                    continue
                if child.channel is not SourcePopulationChannel.IN_POPULATION:
                    continue
                qualified, reason = _qualify_direct_section_wrapper(
                    wrapper=child,
                    wrapper_unit=unit,
                    by_id=by_id,
                    units=units,
                )
                if not qualified:
                    # Retain wrapper + population as residuals; do not emit positives.
                    continue
                carrier_id = _candidate_id(
                    InterpretationCandidateKind.TRANSPARENT_PROVISIONS_CARRIER,
                    child.occurrence_id,
                )
                child_candidate_ids: list[str] = []
                source_leaf = occurrence_leaf(child)
                section_children = [
                    by_id[cid]
                    for cid in child.ordered_child_ids
                    if cid in by_id and _is_section_element(by_id[cid])
                ]
                for ordinal, section_occ in enumerate(section_children):
                    section_unit = units[section_occ.syntax_unit_id]
                    section_id = _candidate_id(
                        InterpretationCandidateKind.SECTION_NODE,
                        section_occ.occurrence_id,
                    )
                    child_candidate_ids.append(section_id)
                    section_leaf = occurrence_leaf(section_occ)
                    subtree = syntax_subtree_evidence_root(section_unit)
                    section_root = section_node_candidate_root_for(
                        candidate_id=section_id,
                        revision_id=section_occ.revision_id,
                        source_occurrence_id=section_occ.occurrence_id,
                        rule_id=(
                            FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0
                        ),
                        source_occurrence_leaf=section_leaf,
                        subtree_evidence_root=subtree,
                        policy_id=policy_id,
                    )
                    sections.append(
                        SectionNodeCandidateRow(
                            candidate_id=section_id,
                            revision_id=section_occ.revision_id,
                            source_occurrence_id=section_occ.occurrence_id,
                            rule_id=(
                                FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0
                            ),
                            source_occurrence_leaf=section_leaf,
                            subtree_evidence_root=subtree,
                            candidate_root=section_root,
                        )
                    )
                    edge_id = _edge_id(carrier_id, ordinal, section_occ.occurrence_id)
                    edge_root = interpretation_support_edge_root_for(
                        edge_id=edge_id,
                        revision_id=section_occ.revision_id,
                        parent_candidate_id=carrier_id,
                        child_candidate_id=section_id,
                        child_source_occurrence_id=section_occ.occurrence_id,
                        ordinal=ordinal,
                        policy_id=policy_id,
                    )
                    edges.append(
                        InterpretationSupportEdgeRow(
                            edge_id=edge_id,
                            revision_id=section_occ.revision_id,
                            parent_candidate_id=carrier_id,
                            child_candidate_id=section_id,
                            child_source_occurrence_id=section_occ.occurrence_id,
                            ordinal=ordinal,
                            edge_root=edge_root,
                        )
                    )
                    positive_occurrence_ids.add(section_occ.occurrence_id)
                    _ = reason  # qualification succeeded
                ordered = tuple(child_candidate_ids)
                proposal_root = transparent_carrier_proposal_root_for(
                    candidate_id=carrier_id,
                    revision_id=child.revision_id,
                    source_occurrence_id=child.occurrence_id,
                    rule_id=(
                        FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0
                    ),
                    ordered_child_candidate_ids=ordered,
                    source_occurrence_leaf=source_leaf,
                    policy_id=policy_id,
                )
                carriers.append(
                    TransparentCarrierProposalRow(
                        candidate_id=carrier_id,
                        revision_id=child.revision_id,
                        source_occurrence_id=child.occurrence_id,
                        rule_id=(
                            FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0
                        ),
                        ordered_child_candidate_ids=ordered,
                        source_occurrence_leaf=source_leaf,
                        proposal_root=proposal_root,
                    )
                )
                positive_occurrence_ids.add(child.occurrence_id)

        # Scope maps over independently admitted candidates for this revision.
        revision_sections = [
            row for row in sections if row.revision_id == attempt.revision_id
        ]
        revision_carriers = [
            row for row in carriers if row.revision_id == attempt.revision_id
        ]
        section_scope_by_occ, ambiguous_section_scope = (
            _section_descendant_scope_map(revision_sections, by_id)
        )
        sibling_scope_by_occ = _sibling_region_scope_map(
            carriers=revision_carriers,
            primary_body=primary_body,
            by_id=by_id,
        )

        for occurrence in attempt.occurrences:
            unit = units.get(occurrence.syntax_unit_id)
            if occurrence.occurrence_id in positive_occurrence_ids:
                kind = (
                    InterpretationDispositionKind.POSITIVE_CANDIDATE
                )
                if occurrence.local_name == PROVISIONS_WRAPPER_LOCAL_NAME:
                    candidate_id = _candidate_id(
                        InterpretationCandidateKind.TRANSPARENT_PROVISIONS_CARRIER,
                        occurrence.occurrence_id,
                    )
                else:
                    candidate_id = _candidate_id(
                        InterpretationCandidateKind.SECTION_NODE,
                        occurrence.occurrence_id,
                    )
                residual_rule_id = None
                disposition = _disposition_row(
                    occurrence=occurrence,
                    disposition_kind=kind,
                    residual_rule_id=residual_rule_id,
                    candidate_id=candidate_id,
                    policy_id=policy_id,
                )
                dispositions.append(disposition)
                continue

            decision = residual_decision_for_occurrence(
                occurrence=occurrence,
                unit=unit,
                primary_body=primary_body,
                by_id=by_id,
                units=units,
                syntax_available=syntax is not None,
            )
            dispositions.append(
                _disposition_row(
                    occurrence=occurrence,
                    disposition_kind=decision.disposition_kind,
                    residual_rule_id=decision.residual_rule,
                    candidate_id=None,
                    policy_id=policy_id,
                )
            )
            scope = _residual_scope_for_occurrence(
                occurrence=occurrence,
                unit=unit,
                syntax_available=syntax is not None,
                section_scope_by_occ=section_scope_by_occ,
                ambiguous_section_scope=ambiguous_section_scope,
                sibling_scope_by_occ=sibling_scope_by_occ,
            )
            residuals.append(
                _residual_row(
                    occurrence=occurrence,
                    residual_rule=decision.residual_rule,
                    snippet=decision.witness_snippet,
                    scope=scope,
                    unit=unit,
                    policy_id=policy_id,
                )
            )

    return _seal_facet(
        policy_id=policy_id,
        dispositions=tuple(dispositions),
        transparent_carriers=tuple(carriers),
        section_candidates=tuple(sections),
        support_edges=tuple(edges),
        residual_witnesses=tuple(residuals),
    )


def _qualify_direct_section_wrapper(
    *,
    wrapper: FinlandSourceStructuralOccurrence,
    wrapper_unit: FinlandFrozenSyntaxUnit,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> tuple[bool, InterpretationResidualRuleId | None]:
    if not _wrapper_attrs_allowed(wrapper_unit):
        return False, InterpretationResidualRuleId.CARRIER_TEXT_TAIL_OR_UNKNOWN_ATTRIBUTE
    if not (
        _insignificant_text(wrapper_unit.text)
        and _insignificant_text(wrapper_unit.tail)
    ):
        return False, InterpretationResidualRuleId.CARRIER_TEXT_TAIL_OR_UNKNOWN_ATTRIBUTE

    element_children: list[FinlandSourceStructuralOccurrence] = []
    for child_id in wrapper.ordered_child_ids:
        child = by_id.get(child_id)
        if child is None:
            return False, InterpretationResidualRuleId.OUTSIDE_FIRST_FAMILY
        child_unit = units.get(child.syntax_unit_id)
        if child_unit is None:
            return False, InterpretationResidualRuleId.SYNTAX_UNAVAILABLE
        if child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
            # Comments / PIs under the wrapper withhold transparency.
            return False, InterpretationResidualRuleId.OUTSIDE_FIRST_FAMILY
        if not _insignificant_text(child_unit.tail):
            # Significant inter-element tails break the transparent carrier shape.
            return False, InterpretationResidualRuleId.CARRIER_TEXT_TAIL_OR_UNKNOWN_ATTRIBUTE
        element_children.append(child)

    if not element_children:
        return False, InterpretationResidualRuleId.OUTSIDE_FIRST_FAMILY
    if not all(_is_section_element(child) for child in element_children):
        return False, InterpretationResidualRuleId.MIXED_OR_NONSECTION_WRAPPER_CHILDREN
    return True, None


def residual_decision_for_occurrence(
    *,
    occurrence: FinlandSourceStructuralOccurrence,
    unit: FinlandFrozenSyntaxUnit | None,
    primary_body: FinlandSourceStructuralOccurrence | None,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
    syntax_available: bool,
) -> InterpretationResidualDecision:
    """Producer residual decision for one source occurrence.

    Owned by the interpretation proposer. The independent checker derives
    the same closed residual reason/scope/snippet from admitted syntax
    without calling this helper or ``_qualify_direct_section_wrapper``.
    """
    snippet = snippet_for_syntax_unit(unit)
    if not syntax_available or unit is None:
        return InterpretationResidualDecision(
            disposition_kind=InterpretationDispositionKind.SCOPED_RESIDUAL,
            residual_rule=InterpretationResidualRuleId.SYNTAX_UNAVAILABLE,
            witness_snippet=snippet,
        )
    if occurrence.channel is SourcePopulationChannel.OUT_OF_POPULATION:
        return InterpretationResidualDecision(
            disposition_kind=InterpretationDispositionKind.OUT_OF_OBSERVATION_SCOPE,
            residual_rule=InterpretationResidualRuleId.OUT_OF_POPULATION_RETAINED,
            witness_snippet=snippet,
        )
    if occurrence.region is SourceRegionKind.ATTACHMENTS:
        return InterpretationResidualDecision(
            disposition_kind=InterpretationDispositionKind.SCOPED_RESIDUAL,
            residual_rule=InterpretationResidualRuleId.ATTACHMENTS_OR_REGION_UNRESOLVED,
            witness_snippet=snippet,
        )
    if (
        occurrence.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
        and exact_attr_value(unit, WRAPPER_NAME_ATTR_EXPANDED)
        == ATTACHMENTS_NAME_ATTR
    ):
        return InterpretationResidualDecision(
            disposition_kind=InterpretationDispositionKind.SCOPED_RESIDUAL,
            residual_rule=InterpretationResidualRuleId.ATTACHMENTS_OR_REGION_UNRESOLVED,
            witness_snippet=snippet,
        )
    if (
        occurrence.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
        and exact_attr_value(unit, WRAPPER_NAME_ATTR_EXPANDED)
        == PROVISIONS_WRAPPER_NAME_ATTR
    ):
        if (
            primary_body is None
            or occurrence.parent_occurrence_id != primary_body.occurrence_id
        ):
            return InterpretationResidualDecision(
                disposition_kind=InterpretationDispositionKind.SCOPED_RESIDUAL,
                residual_rule=InterpretationResidualRuleId.NESTED_OR_FOREIGN_WRAPPER,
                witness_snippet=snippet,
            )
        _ok, reason = _qualify_direct_section_wrapper(
            wrapper=occurrence,
            wrapper_unit=unit,
            by_id=by_id,
            units=units,
        )
        return InterpretationResidualDecision(
            disposition_kind=InterpretationDispositionKind.SCOPED_RESIDUAL,
            residual_rule=reason
            or InterpretationResidualRuleId.OUTSIDE_FIRST_FAMILY,
            witness_snippet=snippet,
        )
    # Nested descendants of a positive section remain uninterpreted content.
    ancestor = occurrence.parent_occurrence_id
    while ancestor is not None:
        parent = by_id.get(ancestor)
        if parent is None:
            break
        if _is_section_element(parent) and (
            primary_body is not None
            and parent.parent_occurrence_id is not None
        ):
            grand = by_id.get(parent.parent_occurrence_id)
            if (
                grand is not None
                and grand.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
                and units.get(grand.syntax_unit_id) is not None
                and _is_provisions_wrapper_unit(units[grand.syntax_unit_id])
                and grand.parent_occurrence_id == (
                    None if primary_body is None else primary_body.occurrence_id
                )
            ):
                return InterpretationResidualDecision(
                    disposition_kind=InterpretationDispositionKind.SCOPED_RESIDUAL,
                    residual_rule=(
                        InterpretationResidualRuleId.NESTED_CONTENT_UNINTERPRETED
                    ),
                    witness_snippet=snippet,
                )
        ancestor = parent.parent_occurrence_id
    return InterpretationResidualDecision(
        disposition_kind=InterpretationDispositionKind.SCOPED_RESIDUAL,
        residual_rule=InterpretationResidualRuleId.UNRESOLVED_INTERPRETATION,
        witness_snippet=snippet,
    )


@dataclass(frozen=True, slots=True)
class _ResidualScopeBinding:
    scope_kind: InterpretationResidualScopeKind
    section_candidate_id: str | None
    section_source_occurrence_id: str | None
    source_region_root_occurrence_id: str | None
    source_body_occurrence_id: str | None


def _collect_descendant_occurrence_ids(
    root_occurrence_id: str,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
) -> set[str]:
    """Strict descendants via ordered-child edges (excludes the root)."""
    root = by_id.get(root_occurrence_id)
    if root is None:
        return set()
    found: set[str] = set()
    stack = list(root.ordered_child_ids)
    while stack:
        child_id = stack.pop()
        if child_id in found:
            continue
        found.add(child_id)
        child = by_id.get(child_id)
        if child is not None:
            stack.extend(child.ordered_child_ids)
    return found


def _section_descendant_scope_map(
    section_candidates: list[SectionNodeCandidateRow],
    by_id: dict[str, FinlandSourceStructuralOccurrence],
) -> tuple[dict[str, tuple[str, str]], set[str]]:
    """Map occurrence_id → (section_candidate_id, section_source_occurrence_id).

    Ambiguous/conflicting anchors are collected and never chosen by iteration.
    """
    scope: dict[str, tuple[str, str]] = {}
    ambiguous: set[str] = set()
    for section in section_candidates:
        for desc_id in _collect_descendant_occurrence_ids(
            section.source_occurrence_id, by_id
        ):
            if desc_id in ambiguous:
                continue
            prior = scope.get(desc_id)
            binding = (section.candidate_id, section.source_occurrence_id)
            if prior is None:
                scope[desc_id] = binding
            elif prior != binding:
                del scope[desc_id]
                ambiguous.add(desc_id)
    return scope, ambiguous


def _sibling_region_scope_map(
    *,
    carriers: list[TransparentCarrierProposalRow],
    primary_body: FinlandSourceStructuralOccurrence | None,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
) -> dict[str, tuple[str, str]]:
    """Map occurrence_id → (source_region_root_id, source_body_id).

    Non-candidate direct children of the same primary body as a qualified
    transparent carrier, including each root and its retained descendants.
    """
    if primary_body is None or not carriers:
        return {}
    carrier_occurrence_ids = {
        row.source_occurrence_id for row in carriers
    }
    scope: dict[str, tuple[str, str]] = {}
    body_id = primary_body.occurrence_id
    for child_id in primary_body.ordered_child_ids:
        if child_id in carrier_occurrence_ids:
            continue
        if child_id not in by_id:
            continue
        region_ids = {child_id} | _collect_descendant_occurrence_ids(
            child_id, by_id
        )
        for occ_id in region_ids:
            # Account each sibling occurrence once (first region root wins).
            scope.setdefault(occ_id, (child_id, body_id))
    return scope


def _residual_scope_for_occurrence(
    *,
    occurrence: FinlandSourceStructuralOccurrence,
    unit: FinlandFrozenSyntaxUnit | None,
    syntax_available: bool,
    section_scope_by_occ: dict[str, tuple[str, str]],
    ambiguous_section_scope: set[str],
    sibling_scope_by_occ: dict[str, tuple[str, str]],
) -> _ResidualScopeBinding:
    """Producer scope association for one residual occurrence."""
    if not syntax_available or unit is None:
        return _ResidualScopeBinding(
            scope_kind=(
                InterpretationResidualScopeKind.SCOPE_UNAVAILABLE_OR_UNSUPPORTED
            ),
            section_candidate_id=None,
            section_source_occurrence_id=None,
            source_region_root_occurrence_id=None,
            source_body_occurrence_id=None,
        )
    occ_id = occurrence.occurrence_id
    if occ_id in ambiguous_section_scope:
        # Conflicting anchors are rejected — no invented section binding.
        return _ResidualScopeBinding(
            scope_kind=InterpretationResidualScopeKind.OTHER_RETAINED_SOURCE_SCOPE,
            section_candidate_id=None,
            section_source_occurrence_id=None,
            source_region_root_occurrence_id=None,
            source_body_occurrence_id=None,
        )
    section_binding = section_scope_by_occ.get(occ_id)
    if section_binding is not None:
        candidate_id, section_occ_id = section_binding
        return _ResidualScopeBinding(
            scope_kind=(
                InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
            ),
            section_candidate_id=candidate_id,
            section_source_occurrence_id=section_occ_id,
            source_region_root_occurrence_id=None,
            source_body_occurrence_id=None,
        )
    sibling_binding = sibling_scope_by_occ.get(occ_id)
    if sibling_binding is not None:
        region_root, body_id = sibling_binding
        return _ResidualScopeBinding(
            scope_kind=(
                InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
            ),
            section_candidate_id=None,
            section_source_occurrence_id=None,
            source_region_root_occurrence_id=region_root,
            source_body_occurrence_id=body_id,
        )
    return _ResidualScopeBinding(
        scope_kind=InterpretationResidualScopeKind.OTHER_RETAINED_SOURCE_SCOPE,
        section_candidate_id=None,
        section_source_occurrence_id=None,
        source_region_root_occurrence_id=None,
        source_body_occurrence_id=None,
    )


def _disposition_row(
    *,
    occurrence: FinlandSourceStructuralOccurrence,
    disposition_kind: InterpretationDispositionKind,
    residual_rule_id: InterpretationResidualRuleId | None,
    candidate_id: str | None,
    policy_id: str,
) -> InterpretationDispositionRow:
    root = interpretation_disposition_root_for(
        revision_id=occurrence.revision_id,
        occurrence_id=occurrence.occurrence_id,
        disposition_kind=disposition_kind,
        residual_rule_id=residual_rule_id,
        candidate_id=candidate_id,
        policy_id=policy_id,
    )
    return InterpretationDispositionRow(
        revision_id=occurrence.revision_id,
        occurrence_id=occurrence.occurrence_id,
        disposition_kind=disposition_kind,
        residual_rule_id=residual_rule_id,
        candidate_id=candidate_id,
        disposition_root=root,
    )


def _residual_row(
    *,
    occurrence: FinlandSourceStructuralOccurrence,
    residual_rule: InterpretationResidualRuleId,
    snippet: str | None,
    scope: _ResidualScopeBinding,
    unit: FinlandFrozenSyntaxUnit | None,
    policy_id: str,
) -> InterpretationResidualWitnessRow:
    syntax_unit_id = None if unit is None else unit.unit_id
    source_leaf = occurrence_leaf(occurrence)
    local_evidence = (
        None if unit is None else local_syntax_evidence_root(unit)
    )
    root = interpretation_residual_root_for(
        revision_id=occurrence.revision_id,
        occurrence_id=occurrence.occurrence_id,
        residual_rule_id=residual_rule,
        witness_snippet=snippet,
        scope_kind=scope.scope_kind,
        section_candidate_id=scope.section_candidate_id,
        section_source_occurrence_id=scope.section_source_occurrence_id,
        source_region_root_occurrence_id=(
            scope.source_region_root_occurrence_id
        ),
        source_body_occurrence_id=scope.source_body_occurrence_id,
        syntax_unit_id=syntax_unit_id,
        source_occurrence_leaf=source_leaf,
        local_syntax_evidence_root=local_evidence,
        policy_id=policy_id,
    )
    return InterpretationResidualWitnessRow(
        revision_id=occurrence.revision_id,
        occurrence_id=occurrence.occurrence_id,
        residual_rule_id=residual_rule,
        witness_snippet=snippet,
        scope_kind=scope.scope_kind,
        section_candidate_id=scope.section_candidate_id,
        section_source_occurrence_id=scope.section_source_occurrence_id,
        source_region_root_occurrence_id=(
            scope.source_region_root_occurrence_id
        ),
        source_body_occurrence_id=scope.source_body_occurrence_id,
        syntax_unit_id=syntax_unit_id,
        source_occurrence_leaf=source_leaf,
        local_syntax_evidence_root=local_evidence,
        residual_root=root,
    )


def _all_residual_facet(
    *,
    request: FinlandEnactmentGenesisRequest,
    policy_id: str,
    residual_rule: InterpretationResidualRuleId,
    snippet: str | None,
) -> InterpretationObservationFacet:
    dispositions: list[InterpretationDispositionRow] = []
    residuals: list[InterpretationResidualWitnessRow] = []
    unsupported_scope = _ResidualScopeBinding(
        scope_kind=(
            InterpretationResidualScopeKind.SCOPE_UNAVAILABLE_OR_UNSUPPORTED
        ),
        section_candidate_id=None,
        section_source_occurrence_id=None,
        source_region_root_occurrence_id=None,
        source_body_occurrence_id=None,
    )
    for attempt in _canonical_topology_attempts(request):
        for occurrence in attempt.occurrences:
            dispositions.append(
                _disposition_row(
                    occurrence=occurrence,
                    disposition_kind=InterpretationDispositionKind.SCOPED_RESIDUAL,
                    residual_rule_id=residual_rule,
                    candidate_id=None,
                    policy_id=policy_id,
                )
            )
            residuals.append(
                _residual_row(
                    occurrence=occurrence,
                    residual_rule=residual_rule,
                    snippet=snippet,
                    scope=unsupported_scope,
                    unit=None,
                    policy_id=policy_id,
                )
            )
    return _seal_facet(
        policy_id=policy_id,
        dispositions=tuple(dispositions),
        transparent_carriers=(),
        section_candidates=(),
        support_edges=(),
        residual_witnesses=tuple(residuals),
    )


def _seal_facet(
    *,
    policy_id: str,
    dispositions: tuple[InterpretationDispositionRow, ...],
    transparent_carriers: tuple[TransparentCarrierProposalRow, ...],
    section_candidates: tuple[SectionNodeCandidateRow, ...],
    support_edges: tuple[InterpretationSupportEdgeRow, ...],
    residual_witnesses: tuple[InterpretationResidualWitnessRow, ...],
) -> InterpretationObservationFacet:
    # Explicit v1 revision ordering: stable-group by revision_id so transport
    # attempt order cannot change the sealed observation root. Relative source
    # child / occurrence order within a revision is preserved.
    dispositions = tuple(sorted(dispositions, key=lambda row: row.revision_id))
    transparent_carriers = tuple(
        sorted(transparent_carriers, key=lambda row: row.revision_id)
    )
    section_candidates = tuple(
        sorted(section_candidates, key=lambda row: row.revision_id)
    )
    support_edges = tuple(sorted(support_edges, key=lambda row: row.revision_id))
    residual_witnesses = tuple(
        sorted(residual_witnesses, key=lambda row: row.revision_id)
    )
    residual_count = sum(
        1
        for row in dispositions
        if row.disposition_kind
        is not InterpretationDispositionKind.POSITIVE_CANDIDATE
    )
    observation_root = interpretation_observation_root_for(
        policy_id=policy_id,
        dispositions=dispositions,
        transparent_carriers=transparent_carriers,
        section_candidates=section_candidates,
        support_edges=support_edges,
        residual_witnesses=residual_witnesses,
        declared_disposition_count=len(dispositions),
        positive_carrier_count=len(transparent_carriers),
        positive_section_count=len(section_candidates),
        residual_count=residual_count,
    )
    return InterpretationObservationFacet(
        policy_id=policy_id,
        dispositions=dispositions,
        transparent_carriers=transparent_carriers,
        section_candidates=section_candidates,
        support_edges=support_edges,
        residual_witnesses=residual_witnesses,
        declared_disposition_count=len(dispositions),
        positive_carrier_count=len(transparent_carriers),
        positive_section_count=len(section_candidates),
        residual_count=residual_count,
        observation_root=observation_root,
    )


def plain_section_content_profile_compatible(
    request: FinlandEnactmentGenesisRequest,
) -> bool:
    """True when the bound content profile matches supported consumers."""
    if (
        request.plain_direct_section_content_profile_id
        not in SUPPORTED_PLAIN_DIRECT_SECTION_CONTENT_PROFILE_IDS
    ):
        return False
    if request.profile_id != FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0:
        return False
    topology_request = request.exact_source_topology.request
    return (
        topology_request.profile_id == SUPPORTED_TOPOLOGY_PROFILE_ID
        and topology_request.parser_freeze_policy_id
        == SUPPORTED_PARSER_FREEZE_POLICY_ID
        and interpretation_policy_compatible(request)
    )


def is_xml_boundary_whitespace_only(value: str | None) -> bool:
    """True when value is empty or only U+0020 / tab / CR / LF."""
    if value is None or value == "":
        return True
    return all(ch in XML_BOUNDARY_WHITESPACE for ch in value)


def trim_xml_boundary_whitespace(raw: str) -> tuple[str, bool]:
    """Strip XML whitespace at boundaries; return (trimmed, changed)."""
    start = 0
    end = len(raw)
    while start < end and raw[start] in XML_BOUNDARY_WHITESPACE:
        start += 1
    while end > start and raw[end - 1] in XML_BOUNDARY_WHITESPACE:
        end -= 1
    trimmed = raw[start:end]
    return trimmed, trimmed != raw


def parse_positive_ascii_decimal(token: str) -> int | None:
    """Positive ASCII decimal without leading zeroes — structured recognizer."""
    if not token or not token.isascii() or not token.isdigit():
        return None
    if token[0] == "0":
        return None
    return int(token)


def parse_section_eid_number(eid: str) -> int | None:
    """Parse ``sec_N`` into N."""
    prefix = "sec_"
    if not eid.startswith(prefix):
        return None
    return parse_positive_ascii_decimal(eid[len(prefix) :])


def parse_subsection_eid_number(eid: str, section_n: int) -> int | None:
    """Parse ``sec_N__subsec_M`` requiring parent section N."""
    expected_prefix = f"sec_{section_n}__subsec_"
    if not eid.startswith(expected_prefix):
        return None
    return parse_positive_ascii_decimal(eid[len(expected_prefix) :])


def parse_section_num_leaf(text: str) -> int | None:
    """Parse exact ``N §`` (N, one ASCII space, section sign)."""
    if len(text) < 3 or text[-1] != "§" or text[-2] != " ":
        return None
    return parse_positive_ascii_decimal(text[:-2])


def _unit_has_only_eid_attr(unit: FinlandFrozenSyntaxUnit) -> bool:
    if len(unit.attributes) != 1:
        return False
    return unit.attributes[0][0] == SECTION_EID_ATTR


def _unit_has_no_attrs(unit: FinlandFrozenSyntaxUnit) -> bool:
    return len(unit.attributes) == 0


def _is_akn_element(unit: FinlandFrozenSyntaxUnit, local_name: str) -> bool:
    return (
        unit.kind is FrozenSyntaxUnitKind.ELEMENT
        and unit.local_name == local_name
        and unit.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
    )


def _collect_eid_duplicate_ids(
    attempt_occurrences: tuple[FinlandSourceStructuralOccurrence, ...],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> set[str]:
    """Return occurrence ids whose eId value is duplicated in the revision."""
    eid_to_occ: dict[str, list[str]] = {}
    for occ in attempt_occurrences:
        unit = units.get(occ.syntax_unit_id)
        if unit is None:
            continue
        eid = exact_attr_value(unit, SECTION_EID_ATTR)
        if eid is None:
            continue
        eid_to_occ.setdefault(eid, []).append(occ.occurrence_id)
    blocked: set[str] = set()
    for _eid, occ_ids in eid_to_occ.items():
        if len(occ_ids) > 1:
            blocked.update(occ_ids)
    return blocked


def _qualify_content_wrapper(
    *,
    wrapper: FinlandSourceStructuralOccurrence,
    wrapper_unit: FinlandFrozenSyntaxUnit,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> bool:
    """Content-profile wrapper gate: exact attrs + XML-whitespace only."""
    if not _wrapper_attrs_allowed(wrapper_unit):
        return False
    if not (
        is_xml_boundary_whitespace_only(wrapper_unit.text)
        and is_xml_boundary_whitespace_only(wrapper_unit.tail)
    ):
        return False
    element_children: list[FinlandSourceStructuralOccurrence] = []
    for child_id in wrapper.ordered_child_ids:
        child = by_id.get(child_id)
        if child is None:
            return False
        child_unit = units.get(child.syntax_unit_id)
        if child_unit is None:
            return False
        if child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
            return False
        if not is_xml_boundary_whitespace_only(child_unit.tail):
            return False
        element_children.append(child)
    if not element_children:
        return False
    return all(_is_section_element(child) for child in element_children)


@dataclass(frozen=True, slots=True)
class DirectSectionFrame:
    """Number and heading qualified by the plain-section leaf rules.

    The body is not part of this frame. A rich inline, list, or table
    section can carry the same frame without becoming a plain paragraph.
    """

    source_eid: str
    number: int
    number_text: str
    heading_text: str
    num_occurrence_id: str
    heading_occurrence_id: str
    num_raw: str
    heading_raw: str


def qualify_direct_section_frame(
    *,
    section_occ: FinlandSourceStructuralOccurrence,
    section_unit: FinlandFrozenSyntaxUnit,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> DirectSectionFrame | None:
    """Return the qualified frame, or None when the leaf rules fail.

    This is the plain-section owner's frame decision. It does not admit
    the section body.
    """

    read = _read_direct_section_frame(
        section_occ=section_occ,
        section_unit=section_unit,
        by_id=by_id,
        units=units,
    )
    if read is None:
        return None
    frame, _subsection_pairs = read
    return frame


def _read_direct_section_frame(
    *,
    section_occ: FinlandSourceStructuralOccurrence,
    section_unit: FinlandFrozenSyntaxUnit,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
    heading_optional: bool = False,
) -> tuple[DirectSectionFrame, tuple[tuple[FinlandSourceStructuralOccurrence, FinlandFrozenSyntaxUnit], ...]] | None:
    """Frame plus the element children that follow the heading.

    ``heading_optional`` admits a section whose first body child is a
    subsection rather than a heading. The caller must already be on the
    heading-optional profile; the default remains heading-required.
    """

    if not _is_akn_element(section_unit, SECTION_LOCAL_NAME):
        return None
    if not _unit_has_only_eid_attr(section_unit):
        return None
    if not is_xml_boundary_whitespace_only(section_unit.text):
        return None
    if not is_xml_boundary_whitespace_only(section_unit.tail):
        return None
    eid = exact_attr_value(section_unit, SECTION_EID_ATTR)
    if eid is None:
        return None
    section_n = parse_section_eid_number(eid)
    if section_n is None:
        return None

    element_children: list[
        tuple[FinlandSourceStructuralOccurrence, FinlandFrozenSyntaxUnit]
    ] = []
    for child_id in section_occ.ordered_child_ids:
        child = by_id.get(child_id)
        if child is None:
            return None
        child_unit = units.get(child.syntax_unit_id)
        if child_unit is None:
            return None
        if child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
            return None
        if not is_xml_boundary_whitespace_only(child_unit.tail):
            return None
        element_children.append((child, child_unit))
    num_occ, num_unit = element_children[0]
    if (
        heading_optional
        and len(element_children) >= 2
        and not _is_akn_element(element_children[1][1], HEADING_LOCAL_NAME)
    ):
        heading_occ = None
        heading_unit = None
        subsection_pairs = tuple(element_children[1:])
    else:
        if len(element_children) < 3:
            return None
        heading_occ, heading_unit = element_children[1]
        subsection_pairs = tuple(element_children[2:])
    if not subsection_pairs:
        return None
    if not _is_akn_element(num_unit, NUM_LOCAL_NAME):
        return None
    if not _unit_has_no_attrs(num_unit):
        return None
    if num_unit.children:
        return None
    if not is_xml_boundary_whitespace_only(num_unit.tail):
        return None
    num_raw = num_unit.text or ""
    number_text, _num_changed = trim_xml_boundary_whitespace(num_raw)
    if number_text == "":
        return None
    number = parse_section_num_leaf(number_text)
    if number is None or number != section_n:
        return None
    if heading_unit is None:
        heading_raw = ""
        heading_text = ""
        heading_occurrence_id = ""
    else:
        if not _is_akn_element(heading_unit, HEADING_LOCAL_NAME):
            return None
        if not _unit_has_no_attrs(heading_unit):
            return None
        if heading_unit.children:
            return None
        if not is_xml_boundary_whitespace_only(heading_unit.tail):
            return None
        heading_raw = heading_unit.text or ""
        heading_text, _heading_changed = trim_xml_boundary_whitespace(heading_raw)
        if heading_text == "":
            return None
        if heading_occ is None:
            raise AssertionError("invariant violated: heading_occ is not None")
        heading_occurrence_id = heading_occ.occurrence_id
    frame = DirectSectionFrame(
        source_eid=eid,
        number=number,
        number_text=number_text,
        heading_text=heading_text,
        num_occurrence_id=num_occ.occurrence_id,
        heading_occurrence_id=heading_occurrence_id,
        num_raw=num_raw,
        heading_raw=heading_raw,
    )
    return frame, subsection_pairs


def exclusion_subsection_ir(
    label: str,
    exclusion,
) -> tuple[IRNode, tuple[tuple[str, PlainSectionComponentRole], ...]]:
    """Declarative IR for one intro-plus-items subsection. Not a proposer."""
    roles: list[tuple[str, PlainSectionComponentRole]] = [
        (exclusion.subsection_occurrence_id, PlainSectionComponentRole.SUBSECTION),
        (
            exclusion.intro_occurrence_id,
            PlainSectionComponentRole.TRANSPARENT_CONTENT_CARRIER,
        ),
        (
            exclusion.intro_paragraph_occurrence_id,
            PlainSectionComponentRole.CONTENT_TEXT,
        ),
    ]
    items: list[IRNode] = []
    for item in exclusion.items:
        roles.extend(
            (
                (
                    item.paragraph_occurrence_id,
                    PlainSectionComponentRole.TRANSPARENT_CONTENT_CARRIER,
                ),
                (item.label_occurrence_id, PlainSectionComponentRole.CONTENT_TEXT),
                (item.item_occurrence_id, PlainSectionComponentRole.CONTENT_TEXT),
            )
        )
        items.append(
            IRNode(
                kind=IRNodeKind.ITEM,
                children=(
                    IRNode(kind=IRNodeKind.NUM, text=item.label_text),
                    IRNode(kind=IRNodeKind.CONTENT, text=item.item_text),
                ),
            )
        )
    node = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label=label,
        children=(IRNode(kind=IRNodeKind.INTRO, text=exclusion.intro_text), *items),
    )
    return node, tuple(roles)


def table_subsection_ir(
    label: str,
    *,
    subsection_occurrence_id: str,
    content_occurrence_id: str,
    table,
) -> tuple[IRNode, tuple[tuple[str, PlainSectionComponentRole], ...]]:
    """Declarative IR for one table-plus-prose subsection. Not a proposer."""
    roles: list[tuple[str, PlainSectionComponentRole]] = [
        (subsection_occurrence_id, PlainSectionComponentRole.SUBSECTION),
        (content_occurrence_id, PlainSectionComponentRole.TRANSPARENT_CONTENT_CARRIER),
        (table.table_occurrence_id, PlainSectionComponentRole.TRANSPARENT_CONTENT_CARRIER),
    ]
    seen_rows: set[str] = set()
    for cell in table.cells:
        if cell.row_occurrence_id not in seen_rows:
            seen_rows.add(cell.row_occurrence_id)
            roles.append(
                (
                    cell.row_occurrence_id,
                    PlainSectionComponentRole.TRANSPARENT_CONTENT_CARRIER,
                )
            )
        roles.append((cell.cell_occurrence_id, PlainSectionComponentRole.CONTENT_TEXT))
        if cell.content_occurrence_id is not None:
            roles.append(
                (cell.content_occurrence_id, PlainSectionComponentRole.CONTENT_TEXT)
            )
    for sibling in table.prose_siblings:
        roles.append((sibling.occurrence_id, PlainSectionComponentRole.CONTENT_TEXT))
    cells_by_row: dict[int, list] = {}
    for cell in table.cells:
        cells_by_row.setdefault(cell.row_index, []).append(cell)
    table_node = IRNode(
        kind=IRNodeKind.TABLE,
        children=tuple(
            IRNode(
                kind=IRNodeKind.ROW,
                children=tuple(
                    IRNode(
                        kind=(
                            IRNodeKind.HEADER_CELL
                            if cell.local_name == "th"
                            else IRNodeKind.CELL
                        ),
                        text=cell.raw_text,
                    )
                    for cell in cells_by_row[row_index]
                ),
            )
            for row_index in range(table.row_count)
        ),
    )
    prose = {sibling.order: sibling.raw_text for sibling in table.prose_siblings}
    node = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label=label,
        children=tuple(
            IRNode(kind=IRNodeKind.P, text=prose[index]) if index in prose else table_node
            for index in range(len(prose) + 1)
        ),
    )
    return node, tuple(roles)


def _element_children_of(
    occurrence: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> list[tuple[FinlandSourceStructuralOccurrence, FinlandFrozenSyntaxUnit]] | None:
    found: list[tuple[FinlandSourceStructuralOccurrence, FinlandFrozenSyntaxUnit]] = []
    for child_id in occurrence.ordered_child_ids:
        child = by_id.get(child_id)
        if child is None:
            return None
        child_unit = units.get(child.syntax_unit_id)
        if child_unit is None or child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
            return None
        if not is_xml_boundary_whitespace_only(child_unit.tail):
            return None
        found.append((child, child_unit))
    return found


def _admit_plain_subsection(
    *,
    sub_occ: FinlandSourceStructuralOccurrence,
    section_eid: str,
    section_occurrence_id: str,
    subsection_label: str,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
    normalize_leaf,
) -> tuple[IRNode, tuple[tuple[str, PlainSectionComponentRole], ...]] | None:
    """One subsection: childless paragraph, intro list, or one table plus prose."""
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        SourceSpanRole,
        exclusion_from_subsection,
        inline_from_subsection,
        table_from_subsection,
    )

    children = _element_children_of(sub_occ, by_id, units)
    if children is not None and len(children) == 1:
        content_occ, content_unit = children[0]
        if (
            _is_akn_element(content_unit, CONTENT_LOCAL_NAME)
            and _unit_has_no_attrs(content_unit)
            and is_xml_boundary_whitespace_only(content_unit.text)
        ):
            paragraphs = _element_children_of(content_occ, by_id, units)
            if paragraphs is not None and len(paragraphs) == 1:
                p_occ, p_unit = paragraphs[0]
                if (
                    _is_akn_element(p_unit, P_LOCAL_NAME)
                    and _unit_has_no_attrs(p_unit)
                    and not p_unit.children
                ):
                    p_text = normalize_leaf(p_occ, p_unit.text or "")
                    if p_text is not None:
                        node = IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label=subsection_label,
                            children=(IRNode(kind=IRNodeKind.CONTENT, text=p_text),),
                        )
                        roles = (
                            (sub_occ.occurrence_id, PlainSectionComponentRole.SUBSECTION),
                            (
                                content_occ.occurrence_id,
                                PlainSectionComponentRole.TRANSPARENT_CONTENT_CARRIER,
                            ),
                            (p_occ.occurrence_id, PlainSectionComponentRole.CONTENT_TEXT),
                        )
                        return node, roles
        inline = inline_from_subsection(
            section_eid=section_eid,
            section_occurrence_id=section_occurrence_id,
            sub_occ=sub_occ,
            by_id=by_id,
            units=units,
        )
        if inline is not None:
            content_text = "".join(span.text or "" for span in inline.spans)
            node = IRNode(
                kind=IRNodeKind.SUBSECTION,
                label=subsection_label,
                children=(IRNode(kind=IRNodeKind.CONTENT, text=content_text),),
            )
            roles: list[tuple[str, PlainSectionComponentRole]] = [
                (
                    sub_occ.occurrence_id,
                    PlainSectionComponentRole.SUBSECTION,
                ),
                (
                    content_occ.occurrence_id,
                    PlainSectionComponentRole.TRANSPARENT_CONTENT_CARRIER,
                ),
                (
                    inline.paragraph_occurrence_id,
                    PlainSectionComponentRole.CONTENT_TEXT,
                ),
            ]
            for span in inline.spans:
                if (
                    span.role is SourceSpanRole.INLINE
                    and span.inline_occurrence_id is not None
                ):
                    roles.append(
                        (
                            span.inline_occurrence_id,
                            PlainSectionComponentRole.CONTENT_TEXT,
                        )
                    )
            return node, tuple(roles)
    exclusion = exclusion_from_subsection(
        section_eid=section_eid,
        section_occurrence_id=section_occurrence_id,
        sub_occ=sub_occ,
        by_id=by_id,
        units=units,
    )
    if exclusion is not None:
        return exclusion_subsection_ir(subsection_label, exclusion)
    table = table_from_subsection(
        section_eid=section_eid,
        section_occurrence_id=section_occurrence_id,
        sub_occ=sub_occ,
        by_id=by_id,
        units=units,
    )
    if table is None or children is None or len(children) != 1:
        return None
    return table_subsection_ir(
        subsection_label,
        subsection_occurrence_id=sub_occ.occurrence_id,
        content_occurrence_id=children[0][0].occurrence_id,
        table=table,
    )


def _try_build_plain_section(
    *,
    section_occ: FinlandSourceStructuralOccurrence,
    section_unit: FinlandFrozenSyntaxUnit,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
    work_id: str,
    profile_id: str,
    duplicate_blocked: set[str],
    structural_by_key: dict[tuple[str, str], StructuralSourceOccurrenceRow],
    heading_optional: bool = False,
) -> PlainSectionBuildPackage | None:
    """Return contribution package or None when the section is unsupported."""
    if section_occ.occurrence_id in duplicate_blocked:
        return None
    read = _read_direct_section_frame(
        section_occ=section_occ,
        section_unit=section_unit,
        by_id=by_id,
        units=units,
        heading_optional=heading_optional,
    )
    if read is None:
        return None
    frame, subsection_pairs = read
    from lawvm.finland.original_enactment_source_completeness.content_families import (
        section_level_content_family_owns,
    )

    # A heading plus one subsection already owned by the inline, list, or
    # table reader stays on that path. Mixed subsections are not that shape.
    if section_level_content_family_owns(
        section_eid=frame.source_eid,
        section=section_occ,
        by_id=by_id,
        units=units,
    ):
        return None
    eid = frame.source_eid
    section_n = frame.number
    num_occ = by_id[frame.num_occurrence_id]
    heading_occ = (
        None
        if not frame.heading_occurrence_id
        else by_id[frame.heading_occurrence_id]
    )
    num_text = frame.number_text
    heading_text = frame.heading_text

    normalizations: list[PlainSectionNormalizationWitness] = []
    owned_occurrence_ids: set[str] = {section_occ.occurrence_id}

    def _record_trim(
        occ: FinlandSourceStructuralOccurrence, raw: str, trimmed: str
    ) -> None:
        if raw == trimmed:
            return
        root = plain_section_normalization_witness_root_for(
            rule_id=PlainSectionNormalizationRuleId.XML_BOUNDARY_WHITESPACE,
            source_occurrence_id=occ.occurrence_id,
            revision_id=occ.revision_id,
            before_text=raw,
            after_text=trimmed,
            profile_id=profile_id,
        )
        normalizations.append(
            PlainSectionNormalizationWitness(
                rule_id=PlainSectionNormalizationRuleId.XML_BOUNDARY_WHITESPACE,
                source_occurrence_id=occ.occurrence_id,
                revision_id=occ.revision_id,
                before_text=raw,
                after_text=trimmed,
                witness_root=root,
            )
        )

    _record_trim(num_occ, frame.num_raw, num_text)
    if heading_occ is not None:
        _record_trim(heading_occ, frame.heading_raw, heading_text)
    owned_occurrence_ids.add(num_occ.occurrence_id)
    if heading_occ is not None:
        owned_occurrence_ids.add(heading_occ.occurrence_id)

    def _normalize_leaf(
        occ: FinlandSourceStructuralOccurrence, raw: str
    ) -> str | None:
        trimmed, _changed = trim_xml_boundary_whitespace(raw)
        if trimmed == "":
            return None
        _record_trim(occ, raw, trimmed)
        return trimmed

    subsection_nodes: list[IRNode] = []
    mappings: list[PlainSectionMappingRow] = []
    role_by_occ: dict[str, PlainSectionComponentRole] = {
        section_occ.occurrence_id: PlainSectionComponentRole.SECTION,
        num_occ.occurrence_id: PlainSectionComponentRole.NUM,
    }
    if heading_occ is not None:
        role_by_occ[heading_occ.occurrence_id] = PlainSectionComponentRole.HEADING
    contrib_key = contribution_key_for(
        work_id=work_id,
        revision_id=section_occ.revision_id,
        source_section_eid=eid,
    )

    for ordinal, (sub_occ, sub_unit) in enumerate(subsection_pairs, start=1):
        if sub_occ.occurrence_id in duplicate_blocked:
            return None
        if not _is_akn_element(sub_unit, SUBSECTION_LOCAL_NAME):
            return None
        if not _unit_has_only_eid_attr(sub_unit):
            return None
        if not is_xml_boundary_whitespace_only(sub_unit.text):
            return None
        if not is_xml_boundary_whitespace_only(sub_unit.tail):
            return None
        sub_eid = exact_attr_value(sub_unit, SECTION_EID_ATTR)
        if sub_eid is None:
            return None
        sub_m = parse_subsection_eid_number(sub_eid, section_n)
        if sub_m is None or sub_m != ordinal:
            return None
        admitted = _admit_plain_subsection(
            sub_occ=sub_occ,
            section_eid=eid,
            section_occurrence_id=section_occ.occurrence_id,
            subsection_label=str(sub_m),
            by_id=by_id,
            units=units,
            normalize_leaf=_normalize_leaf,
        )
        if admitted is None:
            return None
        node, roles = admitted
        owned_occurrence_ids.update(occ_id for occ_id, _role in roles)
        for occ_id, role in roles:
            role_by_occ[occ_id] = role
        subsection_nodes.append(node)

    section_value = IRNode(
        kind=IRNodeKind.SECTION,
        label=str(section_n),
        children=(
            IRNode(kind=IRNodeKind.NUM, text=num_text),
            *(
                (IRNode(kind=IRNodeKind.HEADING, text=heading_text),)
                if heading_occ is not None
                else ()
            ),
            *subsection_nodes,
        ),
    )
    content_value_root = plain_section_ir_value_root(section_value)

    mapping_roots: list[str] = []
    source_leaves: list[str] = []
    for occ_id, role in role_by_occ.items():
        occ = by_id[occ_id]
        mapping_id = f"map:{contrib_key}:{occ_id}:{role.value}"
        mapping_root = plain_section_mapping_root_for(
            mapping_id=mapping_id,
            revision_id=occ.revision_id,
            source_occurrence_id=occ_id,
            contribution_key=contrib_key,
            component_role=role,
            profile_id=profile_id,
        )
        mappings.append(
            PlainSectionMappingRow(
                mapping_id=mapping_id,
                revision_id=occ.revision_id,
                source_occurrence_id=occ_id,
                contribution_key=contrib_key,
                component_role=role,
                mapping_root=mapping_root,
            )
        )
        mapping_roots.append(mapping_root)
        source_leaves.append(occurrence_leaf(occ))

    support_root = plain_section_support_root_for(
        contribution_key=contrib_key,
        mapping_roots=tuple(mapping_roots),
        source_occurrence_leaves=tuple(source_leaves),
        normalization_roots=tuple(row.witness_root for row in normalizations),
    )
    subtree_evidence = syntax_subtree_evidence_root(section_unit)

    resolutions: list[PlainSectionResolutionWitness] = []
    disposition_rows: list[PlainSectionContentDispositionRow] = []
    for occ_id, role in role_by_occ.items():
        occ = by_id[occ_id]
        structural = structural_by_key.get((occ.revision_id, occ_id))
        if structural is None:
            # Missing structural witness: refuse positive section (no empty-root
            # fallback old terminal).
            return None
        old_terminal = str(structural.terminal)
        old_terminal_root = structural.terminal_root
        match role:
            case PlainSectionComponentRole.SECTION:
                new_disp = PlainSectionContentDispositionKind.EMITTED_SECTION_CONTENT
            case PlainSectionComponentRole.TRANSPARENT_CONTENT_CARRIER:
                new_disp = PlainSectionContentDispositionKind.TRANSPARENT_CARRIER
            case (
                PlainSectionComponentRole.NUM
                | PlainSectionComponentRole.HEADING
                | PlainSectionComponentRole.SUBSECTION
                | PlainSectionComponentRole.CONTENT_TEXT
                | PlainSectionComponentRole.TRANSPARENT_WRAPPER_CONTEXT
            ):
                new_disp = PlainSectionContentDispositionKind.MAPPED_COMPONENT
            case _:
                assert_never(role)
        res_root = plain_section_resolution_root_for(
            revision_id=occ.revision_id,
            occurrence_id=occ_id,
            old_terminal=old_terminal,
            old_terminal_root=old_terminal_root,
            rule_id=profile_id,
            new_disposition=new_disp,
            contribution_key=contrib_key,
            profile_id=profile_id,
        )
        resolutions.append(
            PlainSectionResolutionWitness(
                revision_id=occ.revision_id,
                occurrence_id=occ_id,
                old_terminal=old_terminal,
                old_terminal_root=old_terminal_root,
                rule_id=profile_id,
                new_disposition=new_disp,
                contribution_key=contrib_key,
                resolution_root=res_root,
            )
        )
        disp_root = plain_section_disposition_root_for(
            revision_id=occ.revision_id,
            occurrence_id=occ_id,
            disposition_kind=new_disp,
            residual_rule_id=None,
            contribution_key=contrib_key,
            profile_id=profile_id,
        )
        disposition_rows.append(
            PlainSectionContentDispositionRow(
                revision_id=occ.revision_id,
                occurrence_id=occ_id,
                disposition_kind=new_disp,
                residual_rule_id=None,
                contribution_key=contrib_key,
                disposition_root=disp_root,
            )
        )

    evidence_root = plain_section_evidence_root_for(
        contribution_key=contrib_key,
        source_section_eid=eid,
        syntax_subtree_evidence_root=subtree_evidence,
        resolution_roots=tuple(row.resolution_root for row in resolutions),
    )
    contribution_root = plain_section_contribution_root_for(
        contribution_key=contrib_key,
        profile_id=profile_id,
        work_id=work_id,
        revision_id=section_occ.revision_id,
        source_section_eid=eid,
        source_section_occurrence_id=section_occ.occurrence_id,
        content_value_root=content_value_root,
        support_root=support_root,
        evidence_root=evidence_root,
        unresolved_external_placement=True,
        unresolved_temporal_applicability=True,
    )
    contribution = PlainSectionContentContribution(
        contribution_key=contrib_key,
        profile_id=profile_id,
        work_id=work_id,
        revision_id=section_occ.revision_id,
        source_section_eid=eid,
        source_section_occurrence_id=section_occ.occurrence_id,
        section_value=section_value,
        content_value_root=content_value_root,
        support_root=support_root,
        evidence_root=evidence_root,
        unresolved_external_placement=True,
        unresolved_temporal_applicability=True,
        contribution_root=contribution_root,
    )
    return PlainSectionBuildPackage(
        contribution=contribution,
        mappings=tuple(mappings),
        normalizations=tuple(normalizations),
        resolutions=tuple(resolutions),
        dispositions=tuple(disposition_rows),
        owned_occurrence_ids=frozenset(owned_occurrence_ids),
    )


def propose_plain_direct_section_content(
    request: FinlandEnactmentGenesisRequest,
    *,
    structural_occurrence_rows: tuple[StructuralSourceOccurrenceRow, ...] = (),
) -> PlainSectionContentAccount:
    """Propose unplaced plain-section contributions over admitted topology."""
    profile_id = request.plain_direct_section_content_profile_id
    heading_optional = (
        profile_id == FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1
    )
    structural_by_key: dict[tuple[str, str], StructuralSourceOccurrenceRow] = {
        (row.revision_id, row.occurrence_id): row
        for row in structural_occurrence_rows
    }

    if not plain_section_content_profile_compatible(request):
        return _all_residual_content_account(
            request=request,
            profile_id=profile_id,
            residual_rule=PlainSectionResidualRuleId.UNSUPPORTED_PROFILE,
        )

    dispositions: list[PlainSectionContentDispositionRow] = []
    contributions: list[PlainSectionContentContribution] = []
    mappings: list[PlainSectionMappingRow] = []
    normalizations: list[PlainSectionNormalizationWitness] = []
    resolutions: list[PlainSectionResolutionWitness] = []
    owned_positive_ids: set[tuple[str, str]] = set()

    bindings_by_revision = {
        binding.revision_id: binding for binding in request.revision_syntax_bindings
    }

    for attempt in _canonical_topology_attempts(request):
        by_id = {occ.occurrence_id: occ for occ in attempt.occurrences}
        binding = bindings_by_revision.get(attempt.revision_id)
        syntax = None if binding is None else binding.syntax
        units = index_syntax_units(syntax) if syntax is not None else {}
        duplicate_blocked = _collect_eid_duplicate_ids(attempt.occurrences, units)

        primary_bodies = [
            occ
            for occ in attempt.occurrences
            if occ.carrier_marker is SourceCarrierMarker.PRIMARY_BODY
        ]
        primary_body = primary_bodies[0] if len(primary_bodies) == 1 else None

        if primary_body is not None and syntax is not None:
            for child_id in primary_body.ordered_child_ids:
                child = by_id.get(child_id)
                if child is None:
                    continue
                unit = units.get(child.syntax_unit_id)
                if unit is None or not _is_provisions_wrapper_unit(unit):
                    continue
                if child.parent_occurrence_id != primary_body.occurrence_id:
                    continue
                if child.channel is not SourcePopulationChannel.IN_POPULATION:
                    continue
                if not _qualify_content_wrapper(
                    wrapper=child,
                    wrapper_unit=unit,
                    by_id=by_id,
                    units=units,
                ):
                    continue
                structural = structural_by_key.get(
                    (child.revision_id, child.occurrence_id)
                )
                if structural is None:
                    # Missing structural witness: do not invent empty-root
                    # old terminals for transparent-wrapper support.
                    continue
                # Wrapper is transparent context (zero own legal nodes).
                wrapper_disp_root = plain_section_disposition_root_for(
                    revision_id=child.revision_id,
                    occurrence_id=child.occurrence_id,
                    disposition_kind=(
                        PlainSectionContentDispositionKind.TRANSPARENT_CARRIER
                    ),
                    residual_rule_id=None,
                    contribution_key=None,
                    profile_id=profile_id,
                )
                dispositions.append(
                    PlainSectionContentDispositionRow(
                        revision_id=child.revision_id,
                        occurrence_id=child.occurrence_id,
                        disposition_kind=(
                            PlainSectionContentDispositionKind.TRANSPARENT_CARRIER
                        ),
                        residual_rule_id=None,
                        contribution_key=None,
                        disposition_root=wrapper_disp_root,
                    )
                )
                owned_positive_ids.add((child.revision_id, child.occurrence_id))
                mapping_id = f"map:wrapper:{child.occurrence_id}"
                mapping_root = plain_section_mapping_root_for(
                    mapping_id=mapping_id,
                    revision_id=child.revision_id,
                    source_occurrence_id=child.occurrence_id,
                    contribution_key=None,
                    component_role=(
                        PlainSectionComponentRole.TRANSPARENT_WRAPPER_CONTEXT
                    ),
                    profile_id=profile_id,
                )
                mappings.append(
                    PlainSectionMappingRow(
                        mapping_id=mapping_id,
                        revision_id=child.revision_id,
                        source_occurrence_id=child.occurrence_id,
                        contribution_key=None,
                        component_role=(
                            PlainSectionComponentRole.TRANSPARENT_WRAPPER_CONTEXT
                        ),
                        mapping_root=mapping_root,
                    )
                )
                old_terminal = str(structural.terminal)
                old_terminal_root = structural.terminal_root
                res_root = plain_section_resolution_root_for(
                    revision_id=child.revision_id,
                    occurrence_id=child.occurrence_id,
                    old_terminal=old_terminal,
                    old_terminal_root=old_terminal_root,
                    rule_id=profile_id,
                    new_disposition=(
                        PlainSectionContentDispositionKind.TRANSPARENT_CARRIER
                    ),
                    contribution_key=None,
                    profile_id=profile_id,
                )
                resolutions.append(
                    PlainSectionResolutionWitness(
                        revision_id=child.revision_id,
                        occurrence_id=child.occurrence_id,
                        old_terminal=old_terminal,
                        old_terminal_root=old_terminal_root,
                        rule_id=profile_id,
                        new_disposition=(
                            PlainSectionContentDispositionKind.TRANSPARENT_CARRIER
                        ),
                        contribution_key=None,
                        resolution_root=res_root,
                    )
                )

                section_children = [
                    by_id[cid]
                    for cid in child.ordered_child_ids
                    if cid in by_id and _is_section_element(by_id[cid])
                ]
                for section_occ in section_children:
                    section_unit = units.get(section_occ.syntax_unit_id)
                    if section_unit is None:
                        continue
                    built = _try_build_plain_section(
                        section_occ=section_occ,
                        section_unit=section_unit,
                        by_id=by_id,
                        units=units,
                        work_id=request.work_id,
                        profile_id=profile_id,
                        duplicate_blocked=duplicate_blocked,
                        structural_by_key=structural_by_key,
                        heading_optional=heading_optional,
                    )
                    if built is None:
                        continue
                    contributions.append(built.contribution)
                    mappings.extend(built.mappings)
                    normalizations.extend(built.normalizations)
                    resolutions.extend(built.resolutions)
                    dispositions.extend(built.dispositions)
                    for oid in built.owned_occurrence_ids:
                        owned_positive_ids.add((section_occ.revision_id, oid))

        # Total disposition over remaining occurrences.
        for occurrence in attempt.occurrences:
            key = (occurrence.revision_id, occurrence.occurrence_id)
            if key in owned_positive_ids:
                continue
            unit = units.get(occurrence.syntax_unit_id)
            if occurrence.occurrence_id in duplicate_blocked and _is_section_element(
                occurrence
            ):
                kind = PlainSectionContentDispositionKind.DUPLICATE_IDENTIFIER_BLOCKED
                residual = PlainSectionResidualRuleId.DUPLICATE_EID
            elif occurrence.channel is SourcePopulationChannel.OUT_OF_POPULATION:
                kind = PlainSectionContentDispositionKind.RETAINED_EVIDENCE
                residual = PlainSectionResidualRuleId.OUT_OF_CONTENT_SCOPE
            elif (
                primary_body is not None
                and occurrence.parent_occurrence_id == primary_body.occurrence_id
                and unit is not None
                and _is_provisions_wrapper_unit(unit)
            ):
                kind = PlainSectionContentDispositionKind.UNSUPPORTED_SHAPE
                residual = PlainSectionResidualRuleId.UNSUPPORTED_SHAPE
            elif _is_section_element(occurrence):
                kind = PlainSectionContentDispositionKind.UNSUPPORTED_SHAPE
                residual = PlainSectionResidualRuleId.UNSUPPORTED_SHAPE
            else:
                kind = PlainSectionContentDispositionKind.OUT_OF_CONTENT_SCOPE
                residual = PlainSectionResidualRuleId.OUT_OF_CONTENT_SCOPE
            disp_root = plain_section_disposition_root_for(
                revision_id=occurrence.revision_id,
                occurrence_id=occurrence.occurrence_id,
                disposition_kind=kind,
                residual_rule_id=residual,
                contribution_key=None,
                profile_id=profile_id,
            )
            dispositions.append(
                PlainSectionContentDispositionRow(
                    revision_id=occurrence.revision_id,
                    occurrence_id=occurrence.occurrence_id,
                    disposition_kind=kind,
                    residual_rule_id=residual,
                    contribution_key=None,
                    disposition_root=disp_root,
                )
            )

    return _seal_plain_section_content_account(
        profile_id=profile_id,
        dispositions=tuple(dispositions),
        contributions=tuple(contributions),
        mappings=tuple(mappings),
        normalizations=tuple(normalizations),
        resolutions=tuple(resolutions),
    )


def _all_residual_content_account(
    *,
    request: FinlandEnactmentGenesisRequest,
    profile_id: str,
    residual_rule: PlainSectionResidualRuleId,
) -> PlainSectionContentAccount:
    dispositions: list[PlainSectionContentDispositionRow] = []
    for attempt in _canonical_topology_attempts(request):
        for occurrence in attempt.occurrences:
            kind = PlainSectionContentDispositionKind.UNSUPPORTED_PROFILE
            disp_root = plain_section_disposition_root_for(
                revision_id=occurrence.revision_id,
                occurrence_id=occurrence.occurrence_id,
                disposition_kind=kind,
                residual_rule_id=residual_rule,
                contribution_key=None,
                profile_id=profile_id,
            )
            dispositions.append(
                PlainSectionContentDispositionRow(
                    revision_id=occurrence.revision_id,
                    occurrence_id=occurrence.occurrence_id,
                    disposition_kind=kind,
                    residual_rule_id=residual_rule,
                    contribution_key=None,
                    disposition_root=disp_root,
                )
            )
    return _seal_plain_section_content_account(
        profile_id=profile_id,
        dispositions=tuple(dispositions),
        contributions=(),
        mappings=(),
        normalizations=(),
        resolutions=(),
    )


def _seal_plain_section_content_account(
    *,
    profile_id: str,
    dispositions: tuple[PlainSectionContentDispositionRow, ...],
    contributions: tuple[PlainSectionContentContribution, ...],
    mappings: tuple[PlainSectionMappingRow, ...],
    normalizations: tuple[PlainSectionNormalizationWitness, ...],
    resolutions: tuple[PlainSectionResolutionWitness, ...],
) -> PlainSectionContentAccount:
    dispositions = tuple(sorted(dispositions, key=lambda row: row.revision_id))
    contributions = tuple(sorted(contributions, key=lambda row: row.revision_id))
    mappings = tuple(sorted(mappings, key=lambda row: row.revision_id))
    normalizations = tuple(sorted(normalizations, key=lambda row: row.revision_id))
    resolutions = tuple(sorted(resolutions, key=lambda row: row.revision_id))
    unsupported_count = sum(
        1
        for row in dispositions
        if row.disposition_kind
        not in (
            PlainSectionContentDispositionKind.EMITTED_SECTION_CONTENT,
            PlainSectionContentDispositionKind.MAPPED_COMPONENT,
            PlainSectionContentDispositionKind.TRANSPARENT_CARRIER,
        )
    )
    account_root = plain_section_content_account_root_for(
        profile_id=profile_id,
        dispositions=dispositions,
        contributions=contributions,
        mappings=mappings,
        normalizations=normalizations,
        resolutions=resolutions,
        declared_disposition_count=len(dispositions),
        contribution_count=len(contributions),
        unsupported_count=unsupported_count,
    )
    return PlainSectionContentAccount(
        profile_id=profile_id,
        dispositions=dispositions,
        contributions=contributions,
        mappings=mappings,
        normalizations=normalizations,
        resolutions=resolutions,
        declared_disposition_count=len(dispositions),
        contribution_count=len(contributions),
        unsupported_count=unsupported_count,
        account_root=account_root,
    )


def receive_bounded_plain_section_content_bank(
    request: FinlandEnactmentGenesisRequest,
    content_account: PlainSectionContentAccount,
    *,
    structural_occurrence_rows: tuple[StructuralSourceOccurrenceRow, ...] = (),
) -> BoundedPlainSectionContentBank:
    """Phase-local bank receiver — request-bound; refuses forged values."""
    # Lazy import: checker must not import producer decision helpers; receiver
    # may consult the independent checker after that firewall is in place.
    from lawvm.finland.enactment_genesis.check import (
        check_structural_occurrence_rows_against_topology,
    )
    from lawvm.finland.enactment_genesis.interpretation_check import (
        check_plain_direct_section_content,
    )

    profile_id = content_account.profile_id
    # Structural premise must clear the existing topology-bound owner before a
    # positive bank; content correspondence alone must not mint old terminals.
    structural_violations = check_structural_occurrence_rows_against_topology(
        request=request,
        structural_rows=structural_occurrence_rows,
    )
    content_violations = check_plain_direct_section_content(
        request,
        content_account,
        structural_occurrence_rows=structural_occurrence_rows,
    )
    contributions = content_account.contributions
    if (
        structural_violations
        or content_violations
        or content_account.profile_id
        not in SUPPORTED_PLAIN_DIRECT_SECTION_CONTENT_PROFILE_IDS
        or profile_id != request.plain_direct_section_content_profile_id
    ):
        claim = BoundedContentBankClaim.REFUSED
        contributions = ()
    elif not contributions:
        claim = BoundedContentBankClaim.EMPTY
    else:
        # Refuse positive bank when any contribution's actual value diverges
        # from its committed roots (forged payload with stale commitments).
        value_ok = True
        for row in contributions:
            recomputed = plain_section_ir_value_root(row.section_value)
            if (
                recomputed != row.content_value_root
                or row.work_id != request.work_id
                or not row.unresolved_external_placement
                or not row.unresolved_temporal_applicability
                or bool(row.section_value.attrs)
            ):
                value_ok = False
                break
            if any(
                bool(child.attrs) or any(bool(g.attrs) for g in child.children)
                for child in row.section_value.children
            ):
                value_ok = False
                break
        if not value_ok:
            claim = BoundedContentBankClaim.REFUSED
            contributions = ()
        else:
            claim = BoundedContentBankClaim.BOUNDED_UNPLACED_CONTENT_ONLY
    bank_root = bounded_plain_section_content_bank_root_for(
        profile_id=profile_id,
        claim=claim,
        contributions=contributions,
        content_account_root=content_account.account_root,
    )
    return BoundedPlainSectionContentBank(
        profile_id=profile_id,
        claim=claim,
        contributions=contributions,
        content_account_root=content_account.account_root,
        bank_root=bank_root,
    )

# Re-export policy constant for consumers.
INTERPRETATION_OBSERVATION_POLICY_V1 = FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1
