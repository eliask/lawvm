"""Independent checker for the interpretation-candidate observation facet.

Validates frozen facet totality, exact source/candidate/disposition and
support correspondence, closed residual reason/scope/witnesses, exact
expanded attribute qualification, policy binding, and evidence without
calling the interpretation proposer, residual decision helper, wrapper
classifier, elaboration producer, topology compute/partition helpers,
BSS compute, seed, replay, timeline, PIT, or oracle.

Shared profile constants, typed carriers, and declarative evidence
encoders may be reused; producer classification dispatch may not.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.enactment_genesis.account import (
    FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0,
    BoundedContentBankClaim,
    BoundedPlainSectionContentBank,
    InterpretationCandidateKind,
    InterpretationDispositionKind,
    InterpretationObservationFacet,
    InterpretationResidualDecision,
    InterpretationResidualRuleId,
    InterpretationResidualScopeKind,
    InterpretationResidualWitnessRow,
    InterpretationSupportEdgeRow,
    PlainSectionContentAccount,
    PlainSectionContentDispositionKind,
    SectionNodeCandidateRow,
    TransparentCarrierProposalRow,
    bounded_plain_section_content_bank_root_for,
    interpretation_disposition_root_for,
    interpretation_observation_root_for,
    interpretation_residual_root_for,
    interpretation_support_edge_root_for,
    plain_section_content_account_root_for,
    plain_section_ir_value_root,
    section_node_candidate_root_for,
    transparent_carrier_proposal_root_for,
)
from lawvm.finland.enactment_genesis.interpretation import (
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
    UNSUPPORTED_POLICY_SNIPPET,
    WRAPPER_NAME_ATTR_EXPANDED,
    contribution_key_for,
    exact_attr_value,
    index_syntax_units,
    interpretation_policy_compatible,
    is_xml_boundary_whitespace_only,
    local_syntax_evidence_root,
    parse_section_eid_number,
    parse_section_num_leaf,
    parse_subsection_eid_number,
    plain_section_content_profile_compatible,
    snippet_for_syntax_unit,
    syntax_subtree_evidence_root,
    trim_xml_boundary_whitespace,
)
from lawvm.finland.enactment_genesis.request import (
    FinlandEnactmentGenesisRequest,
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


class InterpretationObservationCheckViolation(StrEnum):
    POLICY_MISMATCH = "interpretation_policy_mismatch"
    TOTALITY_BROKEN = "interpretation_totality_broken"
    SUPPORT_BROKEN = "interpretation_support_broken"
    CANDIDATE_MISMATCH = "interpretation_candidate_mismatch"
    EVIDENCE_MISMATCH = "interpretation_evidence_mismatch"
    RESIDUAL_MISMATCH = "interpretation_residual_mismatch"
    SCOPE_MISMATCH = "interpretation_scope_mismatch"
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
    admitted_revision_ids: set[str] = set()
    for attempt in request.exact_source_topology.account.attempts:
        admitted_revision_ids.add(attempt.revision_id)
        for occurrence in attempt.occurrences:
            key = (occurrence.revision_id, occurrence.occurrence_id)
            source_keys.append(key)
            occurrence_by_key[key] = occurrence

    # v1 canonical emission: revision_id order, source occurrence order retained.
    canonical_source_keys: list[tuple[str, str]] = []
    for attempt in sorted(
        request.exact_source_topology.account.attempts,
        key=lambda row: row.revision_id,
    ):
        for occurrence in attempt.occurrences:
            canonical_source_keys.append(
                (occurrence.revision_id, occurrence.occurrence_id)
            )

    disposition_keys = [
        (row.revision_id, row.occurrence_id) for row in facet.dispositions
    ]
    if len(disposition_keys) != len(set(disposition_keys)):
        violations.append(InterpretationObservationCheckViolation.TOTALITY_BROKEN)
    if sorted(disposition_keys) != sorted(source_keys):
        violations.append(InterpretationObservationCheckViolation.TOTALITY_BROKEN)
    if disposition_keys != canonical_source_keys:
        violations.append(InterpretationObservationCheckViolation.TOTALITY_BROKEN)

    residual_keys = [
        (row.revision_id, row.occurrence_id) for row in facet.residual_witnesses
    ]
    expected_residual_keys = [
        (row.revision_id, row.occurrence_id)
        for row in facet.dispositions
        if row.disposition_kind is not InterpretationDispositionKind.POSITIVE_CANDIDATE
    ]
    if residual_keys != expected_residual_keys:
        violations.append(InterpretationObservationCheckViolation.TOTALITY_BROKEN)
    if len(residual_keys) != len(set(residual_keys)):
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
    expected_positive_by_source: dict[tuple[str, str], str] = {}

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
                expected_positive_by_source[
                    (child.revision_id, child.occurrence_id)
                ] = carrier_id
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
                    expected_positive_by_source[
                        (section_occ.revision_id, section_occ.occurrence_id)
                    ] = section_id

    if set(carrier_by_id) != expected_carrier_ids or set(section_by_id) != (
        expected_section_ids
    ):
        violations.append(
            InterpretationObservationCheckViolation.QUALIFICATION_MISMATCH
        )

    # Exact source↔candidate↔disposition bijection (preserve multiplicity).
    positive_candidate_ids_listed = [row.candidate_id for row in positive_disp]
    declared_candidate_ids = set(carrier_by_id) | set(section_by_id)
    if any(candidate_id is None for candidate_id in positive_candidate_ids_listed):
        violations.append(InterpretationObservationCheckViolation.CANDIDATE_MISMATCH)
    if len(positive_candidate_ids_listed) != len(set(positive_candidate_ids_listed)):
        violations.append(InterpretationObservationCheckViolation.CANDIDATE_MISMATCH)
    if set(positive_candidate_ids_listed) != declared_candidate_ids:
        violations.append(InterpretationObservationCheckViolation.CANDIDATE_MISMATCH)
    if len(positive_disp) != len(declared_candidate_ids):
        violations.append(InterpretationObservationCheckViolation.CANDIDATE_MISMATCH)

    disposition_by_key = {
        (row.revision_id, row.occurrence_id): row for row in facet.dispositions
    }
    residual_by_key = {
        (row.revision_id, row.occurrence_id): row for row in facet.residual_witnesses
    }

    for row in positive_disp:
        key = (row.revision_id, row.occurrence_id)
        expected_id = expected_positive_by_source.get(key)
        if (
            row.candidate_id is None
            or expected_id is None
            or row.candidate_id != expected_id
        ):
            violations.append(
                InterpretationObservationCheckViolation.CANDIDATE_MISMATCH
            )
            continue
        if row.residual_rule_id is not None:
            violations.append(
                InterpretationObservationCheckViolation.CANDIDATE_MISMATCH
            )
        if row.candidate_id in carrier_by_id:
            carrier = carrier_by_id[row.candidate_id]
            if (
                carrier.revision_id != row.revision_id
                or carrier.source_occurrence_id != row.occurrence_id
            ):
                violations.append(
                    InterpretationObservationCheckViolation.CANDIDATE_MISMATCH
                )
        elif row.candidate_id in section_by_id:
            section = section_by_id[row.candidate_id]
            if (
                section.revision_id != row.revision_id
                or section.source_occurrence_id != row.occurrence_id
            ):
                violations.append(
                    InterpretationObservationCheckViolation.CANDIDATE_MISMATCH
                )
        else:
            violations.append(
                InterpretationObservationCheckViolation.CANDIDATE_MISMATCH
            )

    for candidate_id, carrier in carrier_by_id.items():
        key = (carrier.revision_id, carrier.source_occurrence_id)
        disp = disposition_by_key.get(key)
        if (
            disp is None
            or disp.disposition_kind
            is not InterpretationDispositionKind.POSITIVE_CANDIDATE
            or disp.candidate_id != candidate_id
        ):
            violations.append(
                InterpretationObservationCheckViolation.CANDIDATE_MISMATCH
            )
    for candidate_id, section in section_by_id.items():
        key = (section.revision_id, section.source_occurrence_id)
        disp = disposition_by_key.get(key)
        if (
            disp is None
            or disp.disposition_kind
            is not InterpretationDispositionKind.POSITIVE_CANDIDATE
            or disp.candidate_id != candidate_id
        ):
            violations.append(
                InterpretationObservationCheckViolation.CANDIDATE_MISMATCH
            )

    # Independently validate closed residual reason/scope/witnesses.
    policy_compatible = interpretation_policy_compatible(request)
    for attempt in request.exact_source_topology.account.attempts:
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
        section_scope_by_occ, ambiguous_section_scope = (
            _checker_section_descendant_scope_map(
                revision_id=attempt.revision_id,
                expected_section_ids=expected_section_ids,
                section_by_id=section_by_id,
                by_id=by_id,
            )
        )
        sibling_scope_by_occ = _checker_sibling_region_scope_map(
            revision_id=attempt.revision_id,
            expected_carrier_ids=expected_carrier_ids,
            carrier_by_id=carrier_by_id,
            primary_body=primary_body,
            by_id=by_id,
        )
        for occurrence in attempt.occurrences:
            key = (occurrence.revision_id, occurrence.occurrence_id)
            disp = disposition_by_key.get(key)
            if disp is None:
                continue
            if key in expected_positive_by_source:
                continue
            if (
                disp.disposition_kind
                is InterpretationDispositionKind.POSITIVE_CANDIDATE
            ):
                violations.append(
                    InterpretationObservationCheckViolation.CANDIDATE_MISMATCH
                )
                continue
            residual = residual_by_key.get(key)
            if residual is None:
                violations.append(
                    InterpretationObservationCheckViolation.RESIDUAL_MISMATCH
                )
                continue
            if not isinstance(disp.residual_rule_id, InterpretationResidualRuleId):
                violations.append(
                    InterpretationObservationCheckViolation.RESIDUAL_MISMATCH
                )
                continue
            if not isinstance(
                residual.residual_rule_id, InterpretationResidualRuleId
            ):
                violations.append(
                    InterpretationObservationCheckViolation.RESIDUAL_MISMATCH
                )
                continue
            if not isinstance(
                residual.scope_kind, InterpretationResidualScopeKind
            ):
                violations.append(
                    InterpretationObservationCheckViolation.SCOPE_MISMATCH
                )
                continue
            if disp.candidate_id is not None:
                violations.append(
                    InterpretationObservationCheckViolation.RESIDUAL_MISMATCH
                )
            unit = units.get(occurrence.syntax_unit_id)
            if not policy_compatible:
                expected_kind = InterpretationDispositionKind.SCOPED_RESIDUAL
                expected_rule = InterpretationResidualRuleId.UNSUPPORTED_POLICY
                expected_snippet = UNSUPPORTED_POLICY_SNIPPET
                expected_scope = _CheckerScopeExpectation(
                    scope_kind=(
                        InterpretationResidualScopeKind.SCOPE_UNAVAILABLE_OR_UNSUPPORTED
                    ),
                    section_candidate_id=None,
                    section_source_occurrence_id=None,
                    source_region_root_occurrence_id=None,
                    source_body_occurrence_id=None,
                    syntax_unit_id=None,
                    source_occurrence_leaf=occurrence_leaf(occurrence),
                    local_syntax_evidence_root=None,
                )
            else:
                decision = _checker_residual_decision(
                    occurrence=occurrence,
                    unit=unit,
                    primary_body=primary_body,
                    by_id=by_id,
                    units=units,
                    syntax_available=syntax is not None,
                )
                expected_kind = decision.disposition_kind
                expected_rule = decision.residual_rule
                expected_snippet = decision.witness_snippet
                expected_scope = _checker_expected_scope(
                    occurrence=occurrence,
                    unit=unit,
                    syntax_available=syntax is not None,
                    section_scope_by_occ=section_scope_by_occ,
                    ambiguous_section_scope=ambiguous_section_scope,
                    sibling_scope_by_occ=sibling_scope_by_occ,
                )
            if (
                disp.disposition_kind is not expected_kind
                or disp.residual_rule_id is not expected_rule
                or residual.residual_rule_id is not expected_rule
                or residual.witness_snippet != expected_snippet
            ):
                violations.append(
                    InterpretationObservationCheckViolation.RESIDUAL_MISMATCH
                )
            if (
                residual.scope_kind is not expected_scope.scope_kind
                or residual.section_candidate_id
                != expected_scope.section_candidate_id
                or residual.section_source_occurrence_id
                != expected_scope.section_source_occurrence_id
                or residual.source_region_root_occurrence_id
                != expected_scope.source_region_root_occurrence_id
                or residual.source_body_occurrence_id
                != expected_scope.source_body_occurrence_id
                or residual.syntax_unit_id != expected_scope.syntax_unit_id
                or residual.source_occurrence_leaf
                != expected_scope.source_occurrence_leaf
                or residual.local_syntax_evidence_root
                != expected_scope.local_syntax_evidence_root
            ):
                violations.append(
                    InterpretationObservationCheckViolation.SCOPE_MISMATCH
                )
            if not _checker_scope_fields_well_formed(residual):
                violations.append(
                    InterpretationObservationCheckViolation.SCOPE_MISMATCH
                )
            if occurrence.occurrence_id in ambiguous_section_scope:
                violations.append(
                    InterpretationObservationCheckViolation.SCOPE_MISMATCH
                )

    # Support edges: complete ordered child vector; revision/endpoint binding.
    edges_by_parent: dict[str, list[InterpretationSupportEdgeRow]] = {}
    seen_edge_ids: set[str] = set()
    for edge in facet.support_edges:
        if edge.edge_id in seen_edge_ids:
            violations.append(InterpretationObservationCheckViolation.SUPPORT_BROKEN)
        seen_edge_ids.add(edge.edge_id)
        if edge.revision_id not in admitted_revision_ids:
            violations.append(InterpretationObservationCheckViolation.SUPPORT_BROKEN)
        if edge.parent_candidate_id not in carrier_by_id:
            violations.append(InterpretationObservationCheckViolation.SUPPORT_BROKEN)
            continue
        if edge.child_candidate_id not in section_by_id:
            violations.append(InterpretationObservationCheckViolation.SUPPORT_BROKEN)
            continue
        carrier = carrier_by_id[edge.parent_candidate_id]
        section = section_by_id[edge.child_candidate_id]
        if (
            edge.revision_id != carrier.revision_id
            or edge.revision_id != section.revision_id
        ):
            violations.append(InterpretationObservationCheckViolation.SUPPORT_BROKEN)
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
            scope_kind=row.scope_kind,
            section_candidate_id=row.section_candidate_id,
            section_source_occurrence_id=row.section_source_occurrence_id,
            source_region_root_occurrence_id=(
                row.source_region_root_occurrence_id
            ),
            source_body_occurrence_id=row.source_body_occurrence_id,
            syntax_unit_id=row.syntax_unit_id,
            source_occurrence_leaf=row.source_occurrence_leaf,
            local_syntax_evidence_root=row.local_syntax_evidence_root,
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


def _checker_is_provisions_wrapper(unit: FinlandFrozenSyntaxUnit) -> bool:
    return (
        unit.kind is FrozenSyntaxUnitKind.ELEMENT
        and unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
        and unit.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
        and exact_attr_value(unit, WRAPPER_NAME_ATTR_EXPANDED)
        == PROVISIONS_WRAPPER_NAME_ATTR
    )


def _checker_is_section(occurrence: FinlandSourceStructuralOccurrence) -> bool:
    return (
        occurrence.local_name == SECTION_LOCAL_NAME
        and occurrence.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
    )


def _checker_insignificant(value: str | None) -> bool:
    return value is None or value.strip() == ""


def _checker_wrapper_attrs_allowed(unit: FinlandFrozenSyntaxUnit) -> bool:
    for key, _value in unit.attributes:
        if key not in ALLOWED_WRAPPER_ATTR_EXPANDED_NAMES:
            return False
    return (
        exact_attr_value(unit, WRAPPER_NAME_ATTR_EXPANDED)
        == PROVISIONS_WRAPPER_NAME_ATTR
    )


def _checker_wrapper_reject_rule(
    wrapper: FinlandSourceStructuralOccurrence,
    wrapper_unit: FinlandFrozenSyntaxUnit,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> InterpretationResidualRuleId | None:
    """Closed residual reason when a provisions wrapper is not positive.

    Independent of the producer wrapper classifier; returns ``None`` only
    when the wrapper would qualify as a positive carrier.
    """
    if not _checker_wrapper_attrs_allowed(wrapper_unit):
        return InterpretationResidualRuleId.CARRIER_TEXT_TAIL_OR_UNKNOWN_ATTRIBUTE
    if not (
        _checker_insignificant(wrapper_unit.text)
        and _checker_insignificant(wrapper_unit.tail)
    ):
        return InterpretationResidualRuleId.CARRIER_TEXT_TAIL_OR_UNKNOWN_ATTRIBUTE

    element_children: list[FinlandSourceStructuralOccurrence] = []
    for child_id in wrapper.ordered_child_ids:
        child = by_id.get(child_id)
        if child is None:
            return InterpretationResidualRuleId.OUTSIDE_FIRST_FAMILY
        child_unit = units.get(child.syntax_unit_id)
        if child_unit is None:
            return InterpretationResidualRuleId.SYNTAX_UNAVAILABLE
        if child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
            return InterpretationResidualRuleId.OUTSIDE_FIRST_FAMILY
        if not _checker_insignificant(child_unit.tail):
            return InterpretationResidualRuleId.CARRIER_TEXT_TAIL_OR_UNKNOWN_ATTRIBUTE
        element_children.append(child)

    if not element_children:
        return InterpretationResidualRuleId.OUTSIDE_FIRST_FAMILY
    if not all(_checker_is_section(child) for child in element_children):
        return InterpretationResidualRuleId.MIXED_OR_NONSECTION_WRAPPER_CHILDREN
    return None


def _checker_wrapper_qualifies(
    wrapper: FinlandSourceStructuralOccurrence,
    wrapper_unit: FinlandFrozenSyntaxUnit,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> bool:
    return (
        _checker_wrapper_reject_rule(wrapper, wrapper_unit, by_id, units) is None
    )


@dataclass(frozen=True, slots=True)
class _CheckerScopeExpectation:
    scope_kind: InterpretationResidualScopeKind
    section_candidate_id: str | None
    section_source_occurrence_id: str | None
    source_region_root_occurrence_id: str | None
    source_body_occurrence_id: str | None
    syntax_unit_id: str | None
    source_occurrence_leaf: str | None
    local_syntax_evidence_root: str | None


def _checker_collect_descendants(
    root_occurrence_id: str,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
) -> set[str]:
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


def _checker_section_descendant_scope_map(
    *,
    revision_id: str,
    expected_section_ids: set[str],
    section_by_id: dict[str, SectionNodeCandidateRow],
    by_id: dict[str, FinlandSourceStructuralOccurrence],
) -> tuple[dict[str, tuple[str, str]], set[str]]:
    scope: dict[str, tuple[str, str]] = {}
    ambiguous: set[str] = set()
    for candidate_id in expected_section_ids:
        section = section_by_id.get(candidate_id)
        if section is None or section.revision_id != revision_id:
            continue
        for desc_id in _checker_collect_descendants(
            section.source_occurrence_id, by_id
        ):
            if desc_id in ambiguous:
                continue
            binding = (section.candidate_id, section.source_occurrence_id)
            prior = scope.get(desc_id)
            if prior is None:
                scope[desc_id] = binding
            elif prior != binding:
                del scope[desc_id]
                ambiguous.add(desc_id)
    return scope, ambiguous


def _checker_sibling_region_scope_map(
    *,
    revision_id: str,
    expected_carrier_ids: set[str],
    carrier_by_id: dict[str, TransparentCarrierProposalRow],
    primary_body: FinlandSourceStructuralOccurrence | None,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
) -> dict[str, tuple[str, str]]:
    if primary_body is None:
        return {}
    carriers = [
        carrier_by_id[cid]
        for cid in expected_carrier_ids
        if cid in carrier_by_id and carrier_by_id[cid].revision_id == revision_id
    ]
    if not carriers:
        return {}
    carrier_occurrence_ids = {row.source_occurrence_id for row in carriers}
    scope: dict[str, tuple[str, str]] = {}
    body_id = primary_body.occurrence_id
    for child_id in primary_body.ordered_child_ids:
        if child_id in carrier_occurrence_ids:
            continue
        if child_id not in by_id:
            continue
        region_ids = {child_id} | _checker_collect_descendants(child_id, by_id)
        for occ_id in region_ids:
            scope.setdefault(occ_id, (child_id, body_id))
    return scope


def _checker_expected_scope(
    *,
    occurrence: FinlandSourceStructuralOccurrence,
    unit: FinlandFrozenSyntaxUnit | None,
    syntax_available: bool,
    section_scope_by_occ: dict[str, tuple[str, str]],
    ambiguous_section_scope: set[str],
    sibling_scope_by_occ: dict[str, tuple[str, str]],
) -> _CheckerScopeExpectation:
    leaf = occurrence_leaf(occurrence)
    if not syntax_available or unit is None:
        return _CheckerScopeExpectation(
            scope_kind=(
                InterpretationResidualScopeKind.SCOPE_UNAVAILABLE_OR_UNSUPPORTED
            ),
            section_candidate_id=None,
            section_source_occurrence_id=None,
            source_region_root_occurrence_id=None,
            source_body_occurrence_id=None,
            syntax_unit_id=None,
            source_occurrence_leaf=leaf,
            local_syntax_evidence_root=None,
        )
    local_evidence = local_syntax_evidence_root(unit)
    occ_id = occurrence.occurrence_id
    if occ_id in ambiguous_section_scope:
        return _CheckerScopeExpectation(
            scope_kind=InterpretationResidualScopeKind.OTHER_RETAINED_SOURCE_SCOPE,
            section_candidate_id=None,
            section_source_occurrence_id=None,
            source_region_root_occurrence_id=None,
            source_body_occurrence_id=None,
            syntax_unit_id=unit.unit_id,
            source_occurrence_leaf=leaf,
            local_syntax_evidence_root=local_evidence,
        )
    section_binding = section_scope_by_occ.get(occ_id)
    if section_binding is not None:
        candidate_id, section_occ_id = section_binding
        return _CheckerScopeExpectation(
            scope_kind=(
                InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
            ),
            section_candidate_id=candidate_id,
            section_source_occurrence_id=section_occ_id,
            source_region_root_occurrence_id=None,
            source_body_occurrence_id=None,
            syntax_unit_id=unit.unit_id,
            source_occurrence_leaf=leaf,
            local_syntax_evidence_root=local_evidence,
        )
    sibling_binding = sibling_scope_by_occ.get(occ_id)
    if sibling_binding is not None:
        region_root, body_id = sibling_binding
        return _CheckerScopeExpectation(
            scope_kind=(
                InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
            ),
            section_candidate_id=None,
            section_source_occurrence_id=None,
            source_region_root_occurrence_id=region_root,
            source_body_occurrence_id=body_id,
            syntax_unit_id=unit.unit_id,
            source_occurrence_leaf=leaf,
            local_syntax_evidence_root=local_evidence,
        )
    return _CheckerScopeExpectation(
        scope_kind=InterpretationResidualScopeKind.OTHER_RETAINED_SOURCE_SCOPE,
        section_candidate_id=None,
        section_source_occurrence_id=None,
        source_region_root_occurrence_id=None,
        source_body_occurrence_id=None,
        syntax_unit_id=unit.unit_id,
        source_occurrence_leaf=leaf,
        local_syntax_evidence_root=local_evidence,
    )


def _checker_scope_fields_well_formed(
    residual: InterpretationResidualWitnessRow,
) -> bool:
    kind = residual.scope_kind
    if kind is InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT:
        return (
            residual.section_candidate_id is not None
            and residual.section_source_occurrence_id is not None
            and residual.source_region_root_occurrence_id is None
            and residual.source_body_occurrence_id is None
            and residual.local_syntax_evidence_root is not None
            and residual.syntax_unit_id is not None
        )
    if kind is (
        InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
    ):
        return (
            residual.section_candidate_id is None
            and residual.section_source_occurrence_id is None
            and residual.source_region_root_occurrence_id is not None
            and residual.source_body_occurrence_id is not None
            and residual.local_syntax_evidence_root is not None
            and residual.syntax_unit_id is not None
        )
    if kind is InterpretationResidualScopeKind.OTHER_RETAINED_SOURCE_SCOPE:
        return (
            residual.section_candidate_id is None
            and residual.section_source_occurrence_id is None
            and residual.source_region_root_occurrence_id is None
            and residual.source_body_occurrence_id is None
        )
    if kind is (
        InterpretationResidualScopeKind.SCOPE_UNAVAILABLE_OR_UNSUPPORTED
    ):
        return (
            residual.section_candidate_id is None
            and residual.section_source_occurrence_id is None
            and residual.source_region_root_occurrence_id is None
            and residual.source_body_occurrence_id is None
            and residual.local_syntax_evidence_root is None
            and residual.syntax_unit_id is None
        )
    return False


def _checker_residual_decision(
    *,
    occurrence: FinlandSourceStructuralOccurrence,
    unit: FinlandFrozenSyntaxUnit | None,
    primary_body: FinlandSourceStructuralOccurrence | None,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
    syntax_available: bool,
) -> InterpretationResidualDecision:
    """Derive expected residual reason/scope/snippet from admitted syntax.

    Closed declarative rules only — does not call producer residual
    decision or wrapper classification dispatch.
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
        reason = _checker_wrapper_reject_rule(
            occurrence, unit, by_id, units
        )
        return InterpretationResidualDecision(
            disposition_kind=InterpretationDispositionKind.SCOPED_RESIDUAL,
            residual_rule=reason
            or InterpretationResidualRuleId.OUTSIDE_FIRST_FAMILY,
            witness_snippet=snippet,
        )
    ancestor = occurrence.parent_occurrence_id
    while ancestor is not None:
        parent = by_id.get(ancestor)
        if parent is None:
            break
        if _checker_is_section(parent) and (
            primary_body is not None and parent.parent_occurrence_id is not None
        ):
            grand = by_id.get(parent.parent_occurrence_id)
            if (
                grand is not None
                and grand.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
                and units.get(grand.syntax_unit_id) is not None
                and _checker_is_provisions_wrapper(units[grand.syntax_unit_id])
                and grand.parent_occurrence_id
                == (
                    None
                    if primary_body is None
                    else primary_body.occurrence_id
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


class PlainSectionContentCheckViolation(StrEnum):
    POLICY_MISMATCH = "plain_section_policy_mismatch"
    TOTALITY_BROKEN = "plain_section_totality_broken"
    CONTRIBUTION_MISMATCH = "plain_section_contribution_mismatch"
    VALUE_MISMATCH = "plain_section_value_mismatch"
    SUPPORT_MISMATCH = "plain_section_support_mismatch"
    ROOT_MISMATCH = "plain_section_root_mismatch"
    COUNT_MISMATCH = "plain_section_count_mismatch"
    FORBIDDEN_POSITIVE = "plain_section_forbidden_positive"
    BANK_MISMATCH = "plain_section_bank_mismatch"
    BANK_CLAIM_MISMATCH = "plain_section_bank_claim_mismatch"
    PRODUCER_REENTRY = "plain_section_producer_reentry"


def check_plain_direct_section_content(
    request: FinlandEnactmentGenesisRequest,
    account: PlainSectionContentAccount,
) -> tuple[PlainSectionContentCheckViolation, ...]:
    """Independently check plain-section content account (no proposer calls)."""
    violations: list[PlainSectionContentCheckViolation] = []

    if account.profile_id != request.plain_direct_section_content_profile_id:
        violations.append(PlainSectionContentCheckViolation.POLICY_MISMATCH)

    compatible = plain_section_content_profile_compatible(request)
    if not compatible and account.contribution_count > 0:
        violations.append(PlainSectionContentCheckViolation.FORBIDDEN_POSITIVE)

    expected_keys: list[tuple[str, str]] = []
    for attempt in sorted(
        request.exact_source_topology.account.attempts,
        key=lambda row: row.revision_id,
    ):
        for occurrence in attempt.occurrences:
            expected_keys.append((occurrence.revision_id, occurrence.occurrence_id))

    actual_keys = [(row.revision_id, row.occurrence_id) for row in account.dispositions]
    if sorted(actual_keys) != sorted(expected_keys) or len(actual_keys) != len(
        expected_keys
    ):
        violations.append(PlainSectionContentCheckViolation.TOTALITY_BROKEN)
    if len({(row.revision_id, row.occurrence_id) for row in account.dispositions}) != len(
        account.dispositions
    ):
        violations.append(PlainSectionContentCheckViolation.TOTALITY_BROKEN)

    expected_contributions = _independently_expected_plain_sections(request)
    actual_by_key = {row.contribution_key: row for row in account.contributions}
    expected_by_key = {row[0]: row for row in expected_contributions}
    if set(actual_by_key) != set(expected_by_key):
        violations.append(PlainSectionContentCheckViolation.CONTRIBUTION_MISMATCH)
    else:
        for key, contribution in actual_by_key.items():
            expected_eid, expected_value_root, expected_n, expected_sub_count = (
                expected_by_key[key][1],
                expected_by_key[key][2],
                expected_by_key[key][3],
                expected_by_key[key][4],
            )
            if contribution.source_section_eid != expected_eid:
                violations.append(
                    PlainSectionContentCheckViolation.CONTRIBUTION_MISMATCH
                )
            recomputed_value = plain_section_ir_value_root(contribution.section_value)
            if (
                contribution.content_value_root != recomputed_value
                or recomputed_value != expected_value_root
            ):
                violations.append(PlainSectionContentCheckViolation.VALUE_MISMATCH)
            if contribution.section_value.label != str(expected_n):
                violations.append(PlainSectionContentCheckViolation.VALUE_MISMATCH)
            subsections = [
                child
                for child in contribution.section_value.children
                if child.kind.value == "subsection"
            ]
            if len(subsections) != expected_sub_count:
                violations.append(PlainSectionContentCheckViolation.VALUE_MISMATCH)
            if (
                not contribution.unresolved_external_placement
                or not contribution.unresolved_temporal_applicability
            ):
                violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)

    unsupported = sum(
        1
        for row in account.dispositions
        if row.disposition_kind
        not in (
            PlainSectionContentDispositionKind.EMITTED_SECTION_CONTENT,
            PlainSectionContentDispositionKind.MAPPED_COMPONENT,
            PlainSectionContentDispositionKind.TRANSPARENT_CARRIER,
        )
    )
    if (
        account.declared_disposition_count != len(account.dispositions)
        or account.contribution_count != len(account.contributions)
        or account.unsupported_count != unsupported
    ):
        violations.append(PlainSectionContentCheckViolation.COUNT_MISMATCH)

    recomputed_root = plain_section_content_account_root_for(
        profile_id=account.profile_id,
        dispositions=account.dispositions,
        contributions=account.contributions,
        mappings=account.mappings,
        normalizations=account.normalizations,
        resolutions=account.resolutions,
        declared_disposition_count=account.declared_disposition_count,
        contribution_count=account.contribution_count,
        unsupported_count=account.unsupported_count,
    )
    if account.account_root != recomputed_root:
        violations.append(PlainSectionContentCheckViolation.ROOT_MISMATCH)

    # Guard: checker must not have imported the producer entrypoint at call time
    # via this module's namespace for eligibility — only declarative helpers.
    # Poison-test contracts assert this separately by monkeypatching proposers.

    return tuple(dict.fromkeys(violations))


def check_bounded_plain_section_content_bank(
    request: FinlandEnactmentGenesisRequest,
    content_account: PlainSectionContentAccount,
    bank: BoundedPlainSectionContentBank,
) -> tuple[PlainSectionContentCheckViolation, ...]:
    """Check bank ↔ content-account correspondence without producer re-entry."""
    violations: list[PlainSectionContentCheckViolation] = []
    if bank.profile_id != content_account.profile_id:
        violations.append(PlainSectionContentCheckViolation.BANK_MISMATCH)
    if bank.content_account_root != content_account.account_root:
        violations.append(PlainSectionContentCheckViolation.BANK_MISMATCH)
    if bank.profile_id != request.plain_direct_section_content_profile_id:
        violations.append(PlainSectionContentCheckViolation.POLICY_MISMATCH)

    expected_claim: BoundedContentBankClaim
    if content_account.profile_id != request.plain_direct_section_content_profile_id:
        expected_claim = BoundedContentBankClaim.REFUSED
        expected_contributions = ()
    elif not content_account.contributions:
        expected_claim = BoundedContentBankClaim.EMPTY
        expected_contributions = ()
    else:
        expected_claim = BoundedContentBankClaim.BOUNDED_UNPLACED_CONTENT_ONLY
        expected_contributions = content_account.contributions

    if bank.claim is not expected_claim:
        violations.append(PlainSectionContentCheckViolation.BANK_CLAIM_MISMATCH)
    if tuple(row.contribution_key for row in bank.contributions) != tuple(
        row.contribution_key for row in expected_contributions
    ):
        violations.append(PlainSectionContentCheckViolation.BANK_MISMATCH)
    for left, right in zip(bank.contributions, expected_contributions, strict=False):
        if left.contribution_root != right.contribution_root:
            violations.append(PlainSectionContentCheckViolation.BANK_MISMATCH)
        if left.content_value_root != right.content_value_root:
            violations.append(PlainSectionContentCheckViolation.VALUE_MISMATCH)

    expected_bank_root = bounded_plain_section_content_bank_root_for(
        profile_id=bank.profile_id,
        claim=bank.claim,
        contributions=bank.contributions,
        content_account_root=bank.content_account_root,
    )
    if bank.bank_root != expected_bank_root:
        violations.append(PlainSectionContentCheckViolation.ROOT_MISMATCH)
    return tuple(dict.fromkeys(violations))


def _independently_expected_plain_sections(
    request: FinlandEnactmentGenesisRequest,
) -> list[tuple[str, str, str, int, int]]:
    """Derive expected (key, eid, value_root, N, subsection_count) without proposer.

    Uses only declarative grammar helpers shared with the producer encoding.
    """
    from lawvm.finland.exact_source_topology.population import (
        SourceCarrierMarker,
        SourcePopulationChannel,
    )

    if not plain_section_content_profile_compatible(request):
        return []

    results: list[tuple[str, str, str, int, int]] = []
    bindings_by_revision = {
        binding.revision_id: binding for binding in request.revision_syntax_bindings
    }
    for attempt in sorted(
        request.exact_source_topology.account.attempts,
        key=lambda row: row.revision_id,
    ):
        by_id = {occ.occurrence_id: occ for occ in attempt.occurrences}
        binding = bindings_by_revision.get(attempt.revision_id)
        syntax = None if binding is None else binding.syntax
        if syntax is None:
            continue
        units = index_syntax_units(syntax)
        # Duplicate eId scan.
        eid_counts: dict[str, int] = {}
        for occ in attempt.occurrences:
            unit = units.get(occ.syntax_unit_id)
            if unit is None:
                continue
            eid = exact_attr_value(unit, SECTION_EID_ATTR)
            if eid is not None:
                eid_counts[eid] = eid_counts.get(eid, 0) + 1
        duplicate_eids = {eid for eid, count in eid_counts.items() if count > 1}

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
            if not (
                unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
                and unit.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
                and exact_attr_value(unit, WRAPPER_NAME_ATTR_EXPANDED)
                == PROVISIONS_WRAPPER_NAME_ATTR
            ):
                continue
            if child.parent_occurrence_id != primary_body.occurrence_id:
                continue
            if child.channel is not SourcePopulationChannel.IN_POPULATION:
                continue
            if not _content_checker_wrapper_qualifies(unit, child, by_id, units):
                continue
            for section_id in child.ordered_child_ids:
                section_occ = by_id.get(section_id)
                if section_occ is None:
                    continue
                section_unit = units.get(section_occ.syntax_unit_id)
                if section_unit is None:
                    continue
                built = _content_checker_try_plain_section(
                    section_occ=section_occ,
                    section_unit=section_unit,
                    by_id=by_id,
                    units=units,
                    work_id=request.work_id,
                    duplicate_eids=duplicate_eids,
                )
                if built is not None:
                    results.append(built)
    return results


def _content_checker_wrapper_qualifies(unit, wrapper, by_id, units) -> bool:
    if exact_attr_value(unit, WRAPPER_NAME_ATTR_EXPANDED) != PROVISIONS_WRAPPER_NAME_ATTR:
        return False
    for key, _value in unit.attributes:
        if key not in ALLOWED_WRAPPER_ATTR_EXPANDED_NAMES:
            return False
    if not is_xml_boundary_whitespace_only(unit.text) or not is_xml_boundary_whitespace_only(
        unit.tail
    ):
        # Prefer XML-ws only; fall back insignificant empty after strip for carrier.
        if (unit.text or "").strip() or (unit.tail or "").strip():
            return False
    element_children = []
    for cid in wrapper.ordered_child_ids:
        child = by_id.get(cid)
        if child is None:
            return False
        child_unit = units.get(child.syntax_unit_id)
        if child_unit is None or child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
            return False
        if (child_unit.tail or "").strip():
            return False
        element_children.append(child)
    if not element_children:
        return False
    return all(
        child.local_name == SECTION_LOCAL_NAME
        and child.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
        for child in element_children
    )


def _content_checker_try_plain_section(
    *,
    section_occ,
    section_unit,
    by_id,
    units,
    work_id: str,
    duplicate_eids: set[str],
) -> tuple[str, str, str, int, int] | None:
    from lawvm.core.ir import IRNode
    from lawvm.core.semantic_types import IRNodeKind

    if section_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
        return None
    if section_unit.local_name != SECTION_LOCAL_NAME:
        return None
    if section_unit.namespace_uri not in POSITIVE_ELEMENT_NAMESPACES:
        return None
    if len(section_unit.attributes) != 1 or section_unit.attributes[0][0] != SECTION_EID_ATTR:
        return None
    if not is_xml_boundary_whitespace_only(section_unit.text):
        return None
    if not is_xml_boundary_whitespace_only(section_unit.tail):
        return None
    eid = exact_attr_value(section_unit, SECTION_EID_ATTR)
    if eid is None or eid in duplicate_eids:
        return None
    section_n = parse_section_eid_number(eid)
    if section_n is None:
        return None

    element_children = []
    for cid in section_occ.ordered_child_ids:
        child = by_id.get(cid)
        if child is None:
            return None
        child_unit = units.get(child.syntax_unit_id)
        if child_unit is None or child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
            return None
        if not is_xml_boundary_whitespace_only(child_unit.tail):
            return None
        element_children.append((child, child_unit))
    if len(element_children) < 3:
        return None
    num_occ, num_unit = element_children[0]
    heading_occ, heading_unit = element_children[1]
    subsection_pairs = element_children[2:]
    if num_unit.local_name != NUM_LOCAL_NAME or heading_unit.local_name != HEADING_LOCAL_NAME:
        return None
    if num_unit.attributes or heading_unit.attributes:
        return None
    if num_unit.children or heading_unit.children:
        return None
    num_text, _ = trim_xml_boundary_whitespace(num_unit.text or "")
    heading_text, _ = trim_xml_boundary_whitespace(heading_unit.text or "")
    if not num_text or not heading_text:
        return None
    num_n = parse_section_num_leaf(num_text)
    if num_n is None or num_n != section_n:
        return None

    subsection_nodes = []
    for ordinal, (sub_occ, sub_unit) in enumerate(subsection_pairs, start=1):
        if sub_unit.local_name != SUBSECTION_LOCAL_NAME:
            return None
        if len(sub_unit.attributes) != 1 or sub_unit.attributes[0][0] != SECTION_EID_ATTR:
            return None
        if not is_xml_boundary_whitespace_only(sub_unit.text):
            return None
        sub_eid = exact_attr_value(sub_unit, SECTION_EID_ATTR)
        if sub_eid is None or sub_eid in duplicate_eids:
            return None
        sub_m = parse_subsection_eid_number(sub_eid, section_n)
        if sub_m is None or sub_m != ordinal:
            return None
        content_children = []
        for cid in sub_occ.ordered_child_ids:
            child = by_id.get(cid)
            if child is None:
                return None
            child_unit = units.get(child.syntax_unit_id)
            if child_unit is None or child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
                return None
            if not is_xml_boundary_whitespace_only(child_unit.tail):
                return None
            content_children.append((child, child_unit))
        if len(content_children) != 1:
            return None
        content_occ, content_unit = content_children[0]
        if content_unit.local_name != CONTENT_LOCAL_NAME or content_unit.attributes:
            return None
        if not is_xml_boundary_whitespace_only(content_unit.text):
            return None
        p_children = []
        for cid in content_occ.ordered_child_ids:
            child = by_id.get(cid)
            if child is None:
                return None
            child_unit = units.get(child.syntax_unit_id)
            if child_unit is None or child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
                return None
            if not is_xml_boundary_whitespace_only(child_unit.tail):
                return None
            p_children.append((child, child_unit))
        if len(p_children) != 1:
            return None
        _p_occ, p_unit = p_children[0]
        if p_unit.local_name != P_LOCAL_NAME or p_unit.attributes or p_unit.children:
            return None
        p_text, _ = trim_xml_boundary_whitespace(p_unit.text or "")
        if not p_text:
            return None
        subsection_nodes.append(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label=str(sub_m),
                children=(IRNode(kind=IRNodeKind.CONTENT, text=p_text),),
            )
        )

    section_value = IRNode(
        kind=IRNodeKind.SECTION,
        label=str(section_n),
        children=(
            IRNode(kind=IRNodeKind.NUM, text=num_text),
            IRNode(kind=IRNodeKind.HEADING, text=heading_text),
            *subsection_nodes,
        ),
    )
    key = contribution_key_for(
        work_id=work_id,
        revision_id=section_occ.revision_id,
        source_section_eid=eid,
    )
    return (
        key,
        eid,
        plain_section_ir_value_root(section_value),
        section_n,
        len(subsection_nodes),
    )
