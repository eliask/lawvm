"""Independent checker for the interpretation-candidate observation facet.

Validates frozen facet totality, support cardinality, policy binding, and
exact evidence without calling the interpretation proposer, elaboration
producer, topology compute/partition helpers, BSS compute, seed, replay,
timeline, PIT, or oracle.
"""

from enum import StrEnum

from lawvm.finland.enactment_genesis.account import (
    FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0,
    InterpretationCandidateKind,
    InterpretationDispositionKind,
    InterpretationObservationFacet,
    interpretation_disposition_root_for,
    interpretation_observation_root_for,
    interpretation_residual_root_for,
    interpretation_support_edge_root_for,
    section_node_candidate_root_for,
    transparent_carrier_proposal_root_for,
)
from lawvm.finland.enactment_genesis.interpretation import (
    ALLOWED_WRAPPER_ATTR_LOCAL_NAMES,
    PROVISIONS_WRAPPER_LOCAL_NAME,
    PROVISIONS_WRAPPER_NAME_ATTR,
    SECTION_LOCAL_NAME,
    WRAPPER_ELEMENT_NAMESPACES,
    index_syntax_units,
    interpretation_policy_compatible,
    syntax_subtree_evidence_root,
)
from lawvm.finland.enactment_genesis.request import (
    FinlandEnactmentGenesisRequest,
)
from lawvm.finland.exact_source_topology.population import (
    FinlandSourceStructuralOccurrence,
    SourceCarrierMarker,
    SourcePopulationChannel,
    occurrence_leaf,
)
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSyntaxUnit,
    FrozenSyntaxUnitKind,
)


class InterpretationObservationCheckViolation(StrEnum):
    POLICY_MISMATCH = "interpretation_policy_mismatch"
    TOTALITY_BROKEN = "interpretation_totality_broken"
    SUPPORT_BROKEN = "interpretation_support_broken"
    CANDIDATE_MISMATCH = "interpretation_candidate_mismatch"
    EVIDENCE_MISMATCH = "interpretation_evidence_mismatch"
    ROOT_MISMATCH = "interpretation_root_mismatch"
    COUNT_MISMATCH = "interpretation_count_mismatch"
    FORBIDDEN_POSITIVE = "interpretation_forbidden_positive"
    QUALIFICATION_MISMATCH = "interpretation_qualification_mismatch"
    PLANE_CROSSING = "interpretation_plane_crossing"


def check_interpretation_observation(
    request: FinlandEnactmentGenesisRequest,
    facet: InterpretationObservationFacet,
) -> tuple[InterpretationObservationCheckViolation, ...]:
    """Return independent violations for the frozen interpretation facet."""
    violations: list[InterpretationObservationCheckViolation] = []

    if facet.policy_id != request.interpretation_observation_policy_id:
        violations.append(InterpretationObservationCheckViolation.POLICY_MISMATCH)

    if (
        request.interpretation_observation_policy_id
        and not interpretation_policy_compatible(request)
        and facet.positive_carrier_count > 0
    ):
        violations.append(InterpretationObservationCheckViolation.FORBIDDEN_POSITIVE)

    source_keys: list[tuple[str, str]] = []
    occurrence_by_key: dict[tuple[str, str], FinlandSourceStructuralOccurrence] = {}
    for attempt in request.exact_source_topology.account.attempts:
        for occurrence in attempt.occurrences:
            key = (occurrence.revision_id, occurrence.occurrence_id)
            source_keys.append(key)
            occurrence_by_key[key] = occurrence

    disposition_keys = [
        (row.revision_id, row.occurrence_id) for row in facet.dispositions
    ]
    if len(disposition_keys) != len(set(disposition_keys)):
        violations.append(InterpretationObservationCheckViolation.TOTALITY_BROKEN)
    if sorted(disposition_keys) != sorted(source_keys):
        violations.append(InterpretationObservationCheckViolation.TOTALITY_BROKEN)

    residual_keys = [
        (row.revision_id, row.occurrence_id) for row in facet.residual_witnesses
    ]
    expected_residual_keys = [
        (row.revision_id, row.occurrence_id)
        for row in facet.dispositions
        if row.disposition_kind is not InterpretationDispositionKind.POSITIVE_CANDIDATE
    ]
    if sorted(residual_keys) != sorted(expected_residual_keys):
        violations.append(InterpretationObservationCheckViolation.TOTALITY_BROKEN)

    positive_disp = [
        row
        for row in facet.dispositions
        if row.disposition_kind is InterpretationDispositionKind.POSITIVE_CANDIDATE
    ]
    carrier_by_id = {row.candidate_id: row for row in facet.transparent_carriers}
    section_by_id = {row.candidate_id: row for row in facet.section_candidates}
    if len(carrier_by_id) != len(facet.transparent_carriers) or len(
        section_by_id
    ) != len(facet.section_candidates):
        violations.append(InterpretationObservationCheckViolation.CANDIDATE_MISMATCH)

    positive_candidate_ids = {row.candidate_id for row in positive_disp}
    declared_candidate_ids = set(carrier_by_id) | set(section_by_id)
    if positive_candidate_ids != declared_candidate_ids:
        violations.append(InterpretationObservationCheckViolation.CANDIDATE_MISMATCH)
    if any(row.candidate_id is None for row in positive_disp):
        violations.append(InterpretationObservationCheckViolation.CANDIDATE_MISMATCH)

    # Reject collapse / absence style positives — closed candidate kinds only.
    for row in facet.transparent_carriers:
        if row.rule_id != (
            FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0
        ):
            violations.append(InterpretationObservationCheckViolation.FORBIDDEN_POSITIVE)
    for row in facet.section_candidates:
        if row.rule_id != (
            FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0
        ):
            violations.append(InterpretationObservationCheckViolation.FORBIDDEN_POSITIVE)

    bindings_by_revision = {
        binding.revision_id: binding for binding in request.revision_syntax_bindings
    }
    expected_carrier_ids: set[str] = set()
    expected_section_ids: set[str] = set()

    if interpretation_policy_compatible(request):
        for attempt in request.exact_source_topology.account.attempts:
            by_id = {occ.occurrence_id: occ for occ in attempt.occurrences}
            binding = bindings_by_revision.get(attempt.revision_id)
            syntax = None if binding is None else binding.syntax
            if syntax is None:
                continue
            units = index_syntax_units(syntax)
            primary_bodies = [
                occ
                for occ in attempt.occurrences
                if occ.carrier_marker is SourceCarrierMarker.PRIMARY_BODY
            ]
            if len(primary_bodies) != 1:
                continue
            primary_body = primary_bodies[0]
            for child_id in primary_body.ordered_child_ids:
                child = by_id.get(child_id)
                if child is None:
                    continue
                unit = units.get(child.syntax_unit_id)
                if unit is None:
                    continue
                if not _checker_is_provisions_wrapper(unit):
                    continue
                if child.parent_occurrence_id != primary_body.occurrence_id:
                    continue
                if child.channel is not SourcePopulationChannel.IN_POPULATION:
                    continue
                if not _checker_wrapper_qualifies(child, unit, by_id, units):
                    continue
                carrier_id = (
                    f"interp:{InterpretationCandidateKind.TRANSPARENT_PROVISIONS_CARRIER.value}:"
                    f"{child.occurrence_id}"
                )
                expected_carrier_ids.add(carrier_id)
                section_children = [
                    by_id[cid]
                    for cid in child.ordered_child_ids
                    if cid in by_id and _checker_is_section(by_id[cid])
                ]
                for section_occ in section_children:
                    section_id = (
                        f"interp:{InterpretationCandidateKind.SECTION_NODE.value}:"
                        f"{section_occ.occurrence_id}"
                    )
                    expected_section_ids.add(section_id)

    if set(carrier_by_id) != expected_carrier_ids or set(section_by_id) != (
        expected_section_ids
    ):
        violations.append(
            InterpretationObservationCheckViolation.QUALIFICATION_MISMATCH
        )

    # Support edges: complete ordered child vector per carrier; no orphans.
    edges_by_parent: dict[str, list] = {}
    seen_edge_ids: set[str] = set()
    for edge in facet.support_edges:
        if edge.edge_id in seen_edge_ids:
            violations.append(InterpretationObservationCheckViolation.SUPPORT_BROKEN)
        seen_edge_ids.add(edge.edge_id)
        if edge.parent_candidate_id not in carrier_by_id:
            violations.append(InterpretationObservationCheckViolation.SUPPORT_BROKEN)
            continue
        if edge.child_candidate_id not in section_by_id:
            violations.append(InterpretationObservationCheckViolation.SUPPORT_BROKEN)
            continue
        section = section_by_id[edge.child_candidate_id]
        if section.source_occurrence_id != edge.child_source_occurrence_id:
            violations.append(InterpretationObservationCheckViolation.SUPPORT_BROKEN)
        edges_by_parent.setdefault(edge.parent_candidate_id, []).append(edge)

    for carrier in facet.transparent_carriers:
        parent_edges = sorted(
            edges_by_parent.get(carrier.candidate_id, []),
            key=lambda row: row.ordinal,
        )
        if tuple(edge.child_candidate_id for edge in parent_edges) != (
            carrier.ordered_child_candidate_ids
        ):
            violations.append(InterpretationObservationCheckViolation.SUPPORT_BROKEN)
        if [edge.ordinal for edge in parent_edges] != list(range(len(parent_edges))):
            violations.append(InterpretationObservationCheckViolation.SUPPORT_BROKEN)
        source = occurrence_by_key.get(
            (carrier.revision_id, carrier.source_occurrence_id)
        )
        if source is None:
            violations.append(InterpretationObservationCheckViolation.CANDIDATE_MISMATCH)
            continue
        if carrier.source_occurrence_leaf != occurrence_leaf(source):
            violations.append(InterpretationObservationCheckViolation.EVIDENCE_MISMATCH)
        # Child vector must match topology ordered children that are sections.
        binding = bindings_by_revision.get(carrier.revision_id)
        syntax = None if binding is None else binding.syntax
        if syntax is None:
            violations.append(InterpretationObservationCheckViolation.EVIDENCE_MISMATCH)
            continue
        units = index_syntax_units(syntax)
        by_id = {
            occ.occurrence_id: occ
            for attempt in request.exact_source_topology.account.attempts
            if attempt.revision_id == carrier.revision_id
            for occ in attempt.occurrences
        }
        expected_section_occ_ids = [
            cid
            for cid in source.ordered_child_ids
            if cid in by_id and _checker_is_section(by_id[cid])
        ]
        claimed_section_occ_ids = [
            section_by_id[cid].source_occurrence_id
            for cid in carrier.ordered_child_candidate_ids
            if cid in section_by_id
        ]
        if expected_section_occ_ids != claimed_section_occ_ids:
            violations.append(InterpretationObservationCheckViolation.SUPPORT_BROKEN)

    for section in facet.section_candidates:
        source = occurrence_by_key.get(
            (section.revision_id, section.source_occurrence_id)
        )
        if source is None:
            violations.append(InterpretationObservationCheckViolation.CANDIDATE_MISMATCH)
            continue
        if section.source_occurrence_leaf != occurrence_leaf(source):
            violations.append(InterpretationObservationCheckViolation.EVIDENCE_MISMATCH)
        binding = bindings_by_revision.get(section.revision_id)
        syntax = None if binding is None else binding.syntax
        if syntax is None:
            violations.append(InterpretationObservationCheckViolation.EVIDENCE_MISMATCH)
            continue
        units = index_syntax_units(syntax)
        unit = units.get(source.syntax_unit_id)
        if unit is None:
            violations.append(InterpretationObservationCheckViolation.EVIDENCE_MISMATCH)
            continue
        if section.subtree_evidence_root != syntax_subtree_evidence_root(unit):
            violations.append(InterpretationObservationCheckViolation.EVIDENCE_MISMATCH)

    # Reseal row roots and facet root.
    policy_id = facet.policy_id
    for row in facet.dispositions:
        expected = interpretation_disposition_root_for(
            revision_id=row.revision_id,
            occurrence_id=row.occurrence_id,
            disposition_kind=row.disposition_kind,
            residual_rule_id=row.residual_rule_id,
            candidate_id=row.candidate_id,
            policy_id=policy_id,
        )
        if row.disposition_root != expected:
            violations.append(InterpretationObservationCheckViolation.ROOT_MISMATCH)
    for row in facet.transparent_carriers:
        expected = transparent_carrier_proposal_root_for(
            candidate_id=row.candidate_id,
            revision_id=row.revision_id,
            source_occurrence_id=row.source_occurrence_id,
            rule_id=row.rule_id,
            ordered_child_candidate_ids=row.ordered_child_candidate_ids,
            source_occurrence_leaf=row.source_occurrence_leaf,
            policy_id=policy_id,
        )
        if row.proposal_root != expected:
            violations.append(InterpretationObservationCheckViolation.ROOT_MISMATCH)
    for row in facet.section_candidates:
        expected = section_node_candidate_root_for(
            candidate_id=row.candidate_id,
            revision_id=row.revision_id,
            source_occurrence_id=row.source_occurrence_id,
            rule_id=row.rule_id,
            source_occurrence_leaf=row.source_occurrence_leaf,
            subtree_evidence_root=row.subtree_evidence_root,
            policy_id=policy_id,
        )
        if row.candidate_root != expected:
            violations.append(InterpretationObservationCheckViolation.ROOT_MISMATCH)
    for row in facet.support_edges:
        expected = interpretation_support_edge_root_for(
            edge_id=row.edge_id,
            revision_id=row.revision_id,
            parent_candidate_id=row.parent_candidate_id,
            child_candidate_id=row.child_candidate_id,
            child_source_occurrence_id=row.child_source_occurrence_id,
            ordinal=row.ordinal,
            policy_id=policy_id,
        )
        if row.edge_root != expected:
            violations.append(InterpretationObservationCheckViolation.ROOT_MISMATCH)
    for row in facet.residual_witnesses:
        expected = interpretation_residual_root_for(
            revision_id=row.revision_id,
            occurrence_id=row.occurrence_id,
            residual_rule_id=row.residual_rule_id,
            witness_snippet=row.witness_snippet,
            policy_id=policy_id,
        )
        if row.residual_root != expected:
            violations.append(InterpretationObservationCheckViolation.ROOT_MISMATCH)

    residual_count = sum(
        1
        for row in facet.dispositions
        if row.disposition_kind
        is not InterpretationDispositionKind.POSITIVE_CANDIDATE
    )
    if (
        facet.declared_disposition_count != len(facet.dispositions)
        or facet.positive_carrier_count != len(facet.transparent_carriers)
        or facet.positive_section_count != len(facet.section_candidates)
        or facet.residual_count != residual_count
    ):
        violations.append(InterpretationObservationCheckViolation.COUNT_MISMATCH)

    expected_root = interpretation_observation_root_for(
        policy_id=facet.policy_id,
        dispositions=facet.dispositions,
        transparent_carriers=facet.transparent_carriers,
        section_candidates=facet.section_candidates,
        support_edges=facet.support_edges,
        residual_witnesses=facet.residual_witnesses,
        declared_disposition_count=facet.declared_disposition_count,
        positive_carrier_count=facet.positive_carrier_count,
        positive_section_count=facet.positive_section_count,
        residual_count=facet.residual_count,
    )
    if facet.observation_root != expected_root:
        violations.append(InterpretationObservationCheckViolation.ROOT_MISMATCH)

    # Plane: observation candidates must not reuse genesis member id vocabulary.
    for row in facet.transparent_carriers:
        if row.candidate_id.startswith("member:"):
            violations.append(InterpretationObservationCheckViolation.PLANE_CROSSING)
    for row in facet.section_candidates:
        if row.candidate_id.startswith("member:"):
            violations.append(InterpretationObservationCheckViolation.PLANE_CROSSING)

    return tuple(dict.fromkeys(violations))


def _checker_attr_local(key: str) -> str:
    if key.startswith("{") and "}" in key:
        return key.split("}", 1)[1]
    return key


def _checker_attr_value(unit: FinlandFrozenSyntaxUnit, local_name: str) -> str | None:
    for key, value in unit.attributes:
        if _checker_attr_local(key) == local_name:
            return value
    return None


def _checker_insignificant(value: str | None) -> bool:
    return value is None or value.strip() == ""


def _checker_is_provisions_wrapper(unit: FinlandFrozenSyntaxUnit) -> bool:
    return (
        unit.kind is FrozenSyntaxUnitKind.ELEMENT
        and unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
        and unit.namespace_uri in WRAPPER_ELEMENT_NAMESPACES
        and _checker_attr_value(unit, "name") == PROVISIONS_WRAPPER_NAME_ATTR
    )


def _checker_is_section(occurrence: FinlandSourceStructuralOccurrence) -> bool:
    return (
        occurrence.local_name == SECTION_LOCAL_NAME
        and occurrence.namespace_uri in WRAPPER_ELEMENT_NAMESPACES
    )


def _checker_wrapper_qualifies(
    wrapper: FinlandSourceStructuralOccurrence,
    wrapper_unit: FinlandFrozenSyntaxUnit,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> bool:
    for key, _value in wrapper_unit.attributes:
        if _checker_attr_local(key) not in ALLOWED_WRAPPER_ATTR_LOCAL_NAMES:
            return False
    if _checker_attr_value(wrapper_unit, "name") != PROVISIONS_WRAPPER_NAME_ATTR:
        return False
    if not (
        _checker_insignificant(wrapper_unit.text)
        and _checker_insignificant(wrapper_unit.tail)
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
        if not _checker_insignificant(child_unit.tail):
            return False
        element_children.append(child)
    if not element_children:
        return False
    return all(_checker_is_section(child) for child in element_children)

