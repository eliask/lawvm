"""Bounded interpretation-candidate observation over exact source topology.

Owned by the maintained Finland base elaborator. Proposes transparent
provisions-wrapper carriers and direct section-node candidates as observation
only — never LegalLocus, genesis members, attachment/legal-body rulings, or
split/collapse/proved-absence positives.
"""

from dataclasses import dataclass

from lawvm.finland.enactment_genesis.account import (
    FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0,
    InterpretationCandidateKind,
    InterpretationDispositionKind,
    InterpretationDispositionRow,
    InterpretationObservationFacet,
    InterpretationResidualDecision,
    InterpretationResidualRuleId,
    InterpretationResidualScopeKind,
    InterpretationResidualWitnessRow,
    InterpretationSupportEdgeRow,
    SectionNodeCandidateRow,
    TransparentCarrierProposalRow,
    interpretation_disposition_root_for,
    interpretation_observation_root_for,
    interpretation_residual_root_for,
    interpretation_support_edge_root_for,
    section_node_candidate_root_for,
    transparent_carrier_proposal_root_for,
)
from lawvm.finland.enactment_genesis.request import (
    FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1,
    FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
    FinlandEnactmentGenesisRequest,
    SUPPORTED_INTERPRETATION_OBSERVATION_POLICY_ID,
    SUPPORTED_PARSER_FREEZE_POLICY_ID,
    SUPPORTED_TOPOLOGY_PROFILE_ID,
)
from lawvm.finland.exact_source_topology.account import (
    FinlandSourceTopologyAttempt,
)
from lawvm.finland.exact_source_topology.population import (
    AKN_NS,
    FINLEX_NS,
    FinlandSourceStructuralOccurrence,
    SourceCarrierMarker,
    SourcePopulationChannel,
    SourceRegionKind,
    occurrence_leaf,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSourceSyntax,
    FinlandFrozenSyntaxUnit,
    FrozenSyntaxUnitKind,
    expanded_name,
)
from lawvm.substrate.roots import leaf_hash, seq_root

# Declarative first-family constants (shared with the independent checker).
PROVISIONS_WRAPPER_LOCAL_NAME = "hcontainer"
PROVISIONS_WRAPPER_NAME_ATTR = "statuteProvisionsWrapper"
SECTION_LOCAL_NAME = "section"
# Exact expanded attribute names only — no local-name stripping.
WRAPPER_NAME_ATTR_EXPANDED = "name"
WRAPPER_EID_ATTR_EXPANDED = "eId"
WRAPPER_OUTLINE_ATTR_EXPANDED = expanded_name(FINLEX_NS, "outline")
ALLOWED_WRAPPER_ATTR_EXPANDED_NAMES: frozenset[str] = frozenset(
    {
        WRAPPER_NAME_ATTR_EXPANDED,
        WRAPPER_EID_ATTR_EXPANDED,
        WRAPPER_OUTLINE_ATTR_EXPANDED,
    }
)
# Positive family is AKN-bound; EMPTY_NS admission upstream is not eligibility.
POSITIVE_ELEMENT_NAMESPACES: frozenset[str] = frozenset({AKN_NS})
ATTACHMENTS_NAME_ATTR = "attachments"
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


def index_syntax_units(
    syntax: FinlandFrozenSourceSyntax,
) -> dict[str, FinlandFrozenSyntaxUnit]:
    index: dict[str, FinlandFrozenSyntaxUnit] = {}

    def walk(unit: FinlandFrozenSyntaxUnit) -> None:
        index[unit.unit_id] = unit
        for child in unit.children:
            walk(child)

    if syntax.document_element is not None:
        walk(syntax.document_element)
    for unit in syntax.leading_units:
        walk(unit)
    for unit in syntax.trailing_units:
        walk(unit)
    return index


def exact_attr_value(
    unit: FinlandFrozenSyntaxUnit, expanded_attr_name: str
) -> str | None:
    """Return the value of an exact expanded attribute name, or None."""
    for key, value in unit.attributes:
        if key == expanded_attr_name:
            return value
    return None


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


# Re-export policy constant for consumers.
INTERPRETATION_OBSERVATION_POLICY_V1 = FI_ENACTMENT_GENESIS_INTERPRETATION_OBSERVATION_V1
