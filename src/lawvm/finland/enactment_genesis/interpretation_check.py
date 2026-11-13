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
from typing import assert_never

from lawvm.core.ir import IRNode
from lawvm.finland.enactment_genesis.account import (
    FI_INTERPRETATION_TRANSPARENT_PROVISIONS_WRAPPER_DIRECT_SECTIONS_V0,
    BoundedContentBankClaim,
    BoundedPlainSectionContentBank,
    ExpectedPlainSectionBuildPackage,
    ExpectedPlainSectionContribution,
    ExpectedPlainSectionDisposition,
    ExpectedPlainSectionMapping,
    ExpectedPlainSectionNormalization,
    ExpectedPlainSectionRelation,
    ExpectedPlainSectionResolution,
    InterpretationCandidateKind,
    InterpretationDispositionKind,
    InterpretationObservationFacet,
    InterpretationResidualDecision,
    InterpretationResidualRuleId,
    InterpretationResidualScopeKind,
    InterpretationResidualWitnessRow,
    InterpretationSupportEdgeRow,
    PlainSectionComponentRole,
    PlainSectionContentAccount,
    PlainSectionContentContribution,
    PlainSectionContentDispositionKind,
    PlainSectionNormalizationRuleId,
    PlainSectionResidualRuleId,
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
from lawvm.finland.enactment_genesis.interpretation import (
    UNSUPPORTED_POLICY_SNIPPET,
    local_syntax_evidence_root,
    snippet_for_syntax_unit,
    syntax_subtree_evidence_root,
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
    FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0,
    FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1,
    FinlandEnactmentGenesisRequest,
    SUPPORTED_INTERPRETATION_OBSERVATION_POLICY_ID,
    SUPPORTED_PARSER_FREEZE_POLICY_ID,
    SUPPORTED_PLAIN_DIRECT_SECTION_CONTENT_PROFILE_IDS,
    SUPPORTED_TOPOLOGY_PROFILE_ID,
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
        and not _checker_interpretation_policy_compatible(request)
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

    if _checker_interpretation_policy_compatible(request):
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
    policy_compatible = _checker_interpretation_policy_compatible(request)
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
    # Every carrier is a key, so a carrier without support edges has an
    # explicit empty child vector.
    edges_by_parent: dict[str, list[InterpretationSupportEdgeRow]] = {
        carrier.candidate_id: [] for carrier in facet.transparent_carriers
    }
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
            edges_by_parent[carrier.candidate_id],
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
    ATTR_FORBIDDEN = "plain_section_attr_forbidden"
    MULTIPLICITY_BROKEN = "plain_section_multiplicity_broken"
    BINDING_MISMATCH = "plain_section_binding_mismatch"
    DISPOSITION_MISMATCH = "plain_section_disposition_mismatch"



def check_plain_direct_section_content(
    request: FinlandEnactmentGenesisRequest,
    account: PlainSectionContentAccount,
    *,
    structural_occurrence_rows: tuple[StructuralSourceOccurrenceRow, ...] = (),
) -> tuple[PlainSectionContentCheckViolation, ...]:
    """Independently check plain-section content account (no proposer calls)."""
    violations: list[PlainSectionContentCheckViolation] = []

    if account.profile_id != request.plain_direct_section_content_profile_id:
        violations.append(PlainSectionContentCheckViolation.POLICY_MISMATCH)

    compatible = _checker_plain_section_profile_compatible(request)
    if not compatible and account.contribution_count > 0:
        violations.append(PlainSectionContentCheckViolation.FORBIDDEN_POSITIVE)

    expected_keys: list[tuple[str, str]] = []
    occurrence_by_key: dict[tuple[str, str], FinlandSourceStructuralOccurrence] = {}
    for attempt in sorted(
        request.exact_source_topology.account.attempts,
        key=lambda row: row.revision_id,
    ):
        for occurrence in attempt.occurrences:
            key = (occurrence.revision_id, occurrence.occurrence_id)
            expected_keys.append(key)
            occurrence_by_key[key] = occurrence

    actual_keys = [(row.revision_id, row.occurrence_id) for row in account.dispositions]
    if sorted(actual_keys) != sorted(expected_keys) or len(actual_keys) != len(
        expected_keys
    ):
        violations.append(PlainSectionContentCheckViolation.TOTALITY_BROKEN)
    if len({(row.revision_id, row.occurrence_id) for row in account.dispositions}) != len(
        account.dispositions
    ):
        violations.append(PlainSectionContentCheckViolation.TOTALITY_BROKEN)

    if len(account.contributions) != len(
        {row.contribution_key for row in account.contributions}
    ):
        violations.append(PlainSectionContentCheckViolation.MULTIPLICITY_BROKEN)
    if len(account.mappings) != len({row.mapping_id for row in account.mappings}):
        violations.append(PlainSectionContentCheckViolation.MULTIPLICITY_BROKEN)
    if len(account.normalizations) != len(
        {
            (row.revision_id, row.source_occurrence_id, str(row.rule_id))
            for row in account.normalizations
        }
    ):
        violations.append(PlainSectionContentCheckViolation.MULTIPLICITY_BROKEN)
    if len(account.resolutions) != len(
        {(row.revision_id, row.occurrence_id) for row in account.resolutions}
    ):
        violations.append(PlainSectionContentCheckViolation.MULTIPLICITY_BROKEN)

    expected = _independently_expected_plain_section_relation(
        request,
        structural_occurrence_rows=structural_occurrence_rows,
    )
    expected_by_key = {row.contribution_key: row for row in expected.contributions}
    actual_by_key = {row.contribution_key: row for row in account.contributions}
    if len(actual_by_key) != len(account.contributions):
        violations.append(PlainSectionContentCheckViolation.MULTIPLICITY_BROKEN)
    if set(actual_by_key) != set(expected_by_key):
        violations.append(PlainSectionContentCheckViolation.CONTRIBUTION_MISMATCH)
    else:
        for key, contribution in actual_by_key.items():
            violations.extend(
                _check_one_plain_section_contribution(
                    request=request,
                    contribution=contribution,
                    expected=expected_by_key[key],
                    account=account,
                    occurrence_by_key=occurrence_by_key,
                )
            )

    violations.extend(
        _check_complete_plain_section_support_relation(
            request=request,
            account=account,
            expected=expected,
            occurrence_by_key=occurrence_by_key,
        )
    )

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

    return tuple(dict.fromkeys(violations))


def _check_complete_plain_section_support_relation(
    *,
    request: FinlandEnactmentGenesisRequest,
    account: PlainSectionContentAccount,
    expected: ExpectedPlainSectionRelation,
    occurrence_by_key: dict[tuple[str, str], FinlandSourceStructuralOccurrence],
) -> list[PlainSectionContentCheckViolation]:
    """Both-direction exact support / disposition / resolution correspondence."""
    violations: list[PlainSectionContentCheckViolation] = []
    profile_id = request.plain_direct_section_content_profile_id

    expected_disp = {
        (row.revision_id, row.occurrence_id): row for row in expected.dispositions
    }
    actual_disp = {
        (row.revision_id, row.occurrence_id): row for row in account.dispositions
    }
    if len(actual_disp) != len(account.dispositions):
        violations.append(PlainSectionContentCheckViolation.MULTIPLICITY_BROKEN)
    if set(actual_disp) != set(expected_disp):
        violations.append(PlainSectionContentCheckViolation.DISPOSITION_MISMATCH)
    else:
        for key, want in expected_disp.items():
            got = actual_disp[key]
            if (
                got.disposition_kind is not want.disposition_kind
                or got.residual_rule_id is not want.residual_rule_id
                or got.contribution_key != want.contribution_key
            ):
                violations.append(
                    PlainSectionContentCheckViolation.DISPOSITION_MISMATCH
                )
            recomputed = plain_section_disposition_root_for(
                revision_id=got.revision_id,
                occurrence_id=got.occurrence_id,
                disposition_kind=got.disposition_kind,
                residual_rule_id=got.residual_rule_id,
                contribution_key=got.contribution_key,
                profile_id=profile_id,
            )
            if got.disposition_root != recomputed:
                violations.append(PlainSectionContentCheckViolation.ROOT_MISMATCH)

    expected_maps = {
        (row.revision_id, row.source_occurrence_id): row for row in expected.mappings
    }
    actual_maps = {
        (row.revision_id, row.source_occurrence_id): row for row in account.mappings
    }
    if len(actual_maps) != len(account.mappings):
        violations.append(PlainSectionContentCheckViolation.MULTIPLICITY_BROKEN)
    if set(actual_maps) != set(expected_maps):
        violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
    else:
        for key, want in expected_maps.items():
            got = actual_maps[key]
            if (
                got.mapping_id != want.mapping_id
                or got.contribution_key != want.contribution_key
                or got.component_role is not want.component_role
            ):
                violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
            if key not in occurrence_by_key:
                violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
            recomputed = plain_section_mapping_root_for(
                mapping_id=got.mapping_id,
                revision_id=got.revision_id,
                source_occurrence_id=got.source_occurrence_id,
                contribution_key=got.contribution_key,
                component_role=got.component_role,
                profile_id=profile_id,
            )
            if got.mapping_root != recomputed:
                violations.append(PlainSectionContentCheckViolation.ROOT_MISMATCH)

    expected_norms = {
        (row.revision_id, row.occurrence_id): row for row in expected.normalizations
    }
    actual_norms = {
        (row.revision_id, row.source_occurrence_id): row
        for row in account.normalizations
    }
    if len(actual_norms) != len(account.normalizations):
        violations.append(PlainSectionContentCheckViolation.MULTIPLICITY_BROKEN)
    if set(actual_norms) != set(expected_norms):
        violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
    else:
        for key, want in expected_norms.items():
            got = actual_norms[key]
            if got.rule_id is not (
                PlainSectionNormalizationRuleId.XML_BOUNDARY_WHITESPACE
            ):
                violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
                continue
            if (
                got.rule_id is not want.rule_id
                or got.before_text != want.before_text
                or got.after_text != want.after_text
            ):
                violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
                continue
            recomputed = plain_section_normalization_witness_root_for(
                rule_id=want.rule_id,
                source_occurrence_id=got.source_occurrence_id,
                revision_id=got.revision_id,
                before_text=got.before_text,
                after_text=got.after_text,
                profile_id=profile_id,
            )
            if got.witness_root != recomputed:
                violations.append(PlainSectionContentCheckViolation.ROOT_MISMATCH)

    expected_res = {
        (row.revision_id, row.occurrence_id): row for row in expected.resolutions
    }
    actual_res = {
        (row.revision_id, row.occurrence_id): row for row in account.resolutions
    }
    if len(actual_res) != len(account.resolutions):
        violations.append(PlainSectionContentCheckViolation.MULTIPLICITY_BROKEN)
    if set(actual_res) != set(expected_res):
        violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
    else:
        for key, want in expected_res.items():
            got = actual_res[key]
            if key not in occurrence_by_key:
                violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
            if (
                got.old_terminal != want.old_terminal
                or got.old_terminal_root != want.old_terminal_root
                or got.rule_id != want.rule_id
                or got.new_disposition is not want.new_disposition
                or got.contribution_key != want.contribution_key
            ):
                violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
            recomputed = plain_section_resolution_root_for(
                revision_id=got.revision_id,
                occurrence_id=got.occurrence_id,
                old_terminal=got.old_terminal,
                old_terminal_root=got.old_terminal_root,
                rule_id=got.rule_id,
                new_disposition=got.new_disposition,
                contribution_key=got.contribution_key,
                profile_id=profile_id,
            )
            if got.resolution_root != recomputed:
                violations.append(PlainSectionContentCheckViolation.ROOT_MISMATCH)

    return violations


def _check_one_plain_section_contribution(
    *,
    request: FinlandEnactmentGenesisRequest,
    contribution: PlainSectionContentContribution,
    expected: ExpectedPlainSectionContribution,
    account: PlainSectionContentAccount,
    occurrence_by_key: dict[tuple[str, str], FinlandSourceStructuralOccurrence],
) -> list[PlainSectionContentCheckViolation]:
    violations: list[PlainSectionContentCheckViolation] = []
    if contribution.source_section_eid != expected.source_section_eid:
        violations.append(PlainSectionContentCheckViolation.CONTRIBUTION_MISMATCH)
    if contribution.source_section_occurrence_id != expected.source_section_occurrence_id:
        violations.append(PlainSectionContentCheckViolation.BINDING_MISMATCH)
    if contribution.revision_id != expected.revision_id:
        violations.append(PlainSectionContentCheckViolation.BINDING_MISMATCH)
    if contribution.work_id != request.work_id:
        violations.append(PlainSectionContentCheckViolation.BINDING_MISMATCH)
    if contribution.profile_id != account.profile_id:
        violations.append(PlainSectionContentCheckViolation.POLICY_MISMATCH)

    recomputed_value = plain_section_ir_value_root(contribution.section_value)
    expected_value = plain_section_ir_value_root(expected.section_value)
    if (
        contribution.content_value_root != recomputed_value
        or recomputed_value != expected.content_value_root
        or expected_value != expected.content_value_root
    ):
        violations.append(PlainSectionContentCheckViolation.VALUE_MISMATCH)
    if contribution.section_value.label != str(expected.section_number):
        violations.append(PlainSectionContentCheckViolation.VALUE_MISMATCH)
    subsections = [
        child
        for child in contribution.section_value.children
        if child.kind.value == "subsection"
    ]
    if len(subsections) != expected.subsection_count:
        violations.append(PlainSectionContentCheckViolation.VALUE_MISMATCH)
    if _ir_tree_has_attrs(contribution.section_value):
        violations.append(PlainSectionContentCheckViolation.ATTR_FORBIDDEN)
    if (
        not contribution.unresolved_external_placement
        or not contribution.unresolved_temporal_applicability
    ):
        violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)

    # Recompute support/evidence from source-bound dependencies — never trust
    # arbitrary committed dependency roots on the contribution.
    profile_id = account.profile_id
    owned_mappings = [
        row
        for row in account.mappings
        if row.contribution_key == contribution.contribution_key
        and row.revision_id == contribution.revision_id
    ]
    mapping_by_occ = {row.source_occurrence_id: row for row in owned_mappings}
    if set(mapping_by_occ) != set(expected.owned_occurrence_ids):
        violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)

    mapping_roots: list[str] = []
    source_leaves: list[str] = []
    for occ_id, role in expected.mapping_roles:
        row = mapping_by_occ.get(occ_id)
        occ = occurrence_by_key.get((contribution.revision_id, occ_id))
        if row is None or occ is None or row.component_role is not role:
            violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
            continue
        mapping_roots.append(
            plain_section_mapping_root_for(
                mapping_id=row.mapping_id,
                revision_id=row.revision_id,
                source_occurrence_id=row.source_occurrence_id,
                contribution_key=row.contribution_key,
                component_role=row.component_role,
                profile_id=profile_id,
            )
        )
        source_leaves.append(occurrence_leaf(occ))

    owned_norms = [
        row
        for row in account.normalizations
        if row.revision_id == contribution.revision_id
        and row.source_occurrence_id in expected.owned_occurrence_ids
    ]
    expected_norm_ids = {row.occurrence_id for row in expected.normalization_expectations}
    actual_norm_ids = {row.source_occurrence_id for row in owned_norms}
    if actual_norm_ids != expected_norm_ids:
        violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
    normalization_roots: list[str] = []
    for want in expected.normalization_expectations:
        matches = [
            row
            for row in owned_norms
            if row.source_occurrence_id == want.occurrence_id
        ]
        if len(matches) != 1:
            violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
            continue
        row = matches[0]
        if (
            row.rule_id is not want.rule_id
            or row.before_text != want.before_text
            or row.after_text != want.after_text
        ):
            violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
            continue
        normalization_roots.append(
            plain_section_normalization_witness_root_for(
                rule_id=want.rule_id,
                source_occurrence_id=row.source_occurrence_id,
                revision_id=row.revision_id,
                before_text=row.before_text,
                after_text=row.after_text,
                profile_id=profile_id,
            )
        )

    expected_support = plain_section_support_root_for(
        contribution_key=contribution.contribution_key,
        mapping_roots=tuple(mapping_roots),
        source_occurrence_leaves=tuple(source_leaves),
        normalization_roots=tuple(normalization_roots),
    )
    if contribution.support_root != expected_support:
        violations.append(PlainSectionContentCheckViolation.ROOT_MISMATCH)

    owned_resolutions = [
        row
        for row in account.resolutions
        if row.contribution_key == contribution.contribution_key
        and row.revision_id == contribution.revision_id
    ]
    resolution_by_occ = {row.occurrence_id: row for row in owned_resolutions}
    if set(resolution_by_occ) != set(expected.owned_occurrence_ids):
        violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
    resolution_roots: list[str] = []
    for occ_id, role in expected.mapping_roles:
        row = resolution_by_occ.get(occ_id)
        if row is None:
            violations.append(PlainSectionContentCheckViolation.SUPPORT_MISMATCH)
            continue
        want_disp = _checker_plain_section_disposition(role)
        if row.new_disposition is not want_disp:
            violations.append(PlainSectionContentCheckViolation.DISPOSITION_MISMATCH)
        resolution_roots.append(
            plain_section_resolution_root_for(
                revision_id=row.revision_id,
                occurrence_id=row.occurrence_id,
                old_terminal=row.old_terminal,
                old_terminal_root=row.old_terminal_root,
                rule_id=row.rule_id,
                new_disposition=row.new_disposition,
                contribution_key=row.contribution_key,
                profile_id=profile_id,
            )
        )

    expected_evidence = plain_section_evidence_root_for(
        contribution_key=contribution.contribution_key,
        source_section_eid=contribution.source_section_eid,
        syntax_subtree_evidence_root=expected.syntax_subtree_evidence_root,
        resolution_roots=tuple(resolution_roots),
    )
    if contribution.evidence_root != expected_evidence:
        violations.append(PlainSectionContentCheckViolation.ROOT_MISMATCH)

    recomputed_contribution_root = plain_section_contribution_root_for(
        contribution_key=contribution.contribution_key,
        profile_id=contribution.profile_id,
        work_id=contribution.work_id,
        revision_id=contribution.revision_id,
        source_section_eid=contribution.source_section_eid,
        source_section_occurrence_id=contribution.source_section_occurrence_id,
        content_value_root=recomputed_value,
        support_root=expected_support,
        evidence_root=expected_evidence,
        unresolved_external_placement=contribution.unresolved_external_placement,
        unresolved_temporal_applicability=(
            contribution.unresolved_temporal_applicability
        ),
    )
    if contribution.contribution_root != recomputed_contribution_root:
        violations.append(PlainSectionContentCheckViolation.ROOT_MISMATCH)
    return violations


def _checker_plain_section_disposition(
    role: PlainSectionComponentRole,
) -> PlainSectionContentDispositionKind:
    """Checker-local disposition each component role must carry."""
    match role:
        case PlainSectionComponentRole.SECTION:
            return PlainSectionContentDispositionKind.EMITTED_SECTION_CONTENT
        case PlainSectionComponentRole.TRANSPARENT_CONTENT_CARRIER:
            return PlainSectionContentDispositionKind.TRANSPARENT_CARRIER
        case (
            PlainSectionComponentRole.NUM
            | PlainSectionComponentRole.HEADING
            | PlainSectionComponentRole.SUBSECTION
            | PlainSectionComponentRole.CONTENT_TEXT
            | PlainSectionComponentRole.TRANSPARENT_WRAPPER_CONTEXT
        ):
            return PlainSectionContentDispositionKind.MAPPED_COMPONENT
        case _:
            assert_never(role)


def _ir_tree_has_attrs(node: IRNode) -> bool:
    if node.attrs:
        return True
    return any(_ir_tree_has_attrs(child) for child in node.children)


def check_bounded_plain_section_content_bank(
    request: FinlandEnactmentGenesisRequest,
    content_account: PlainSectionContentAccount,
    bank: BoundedPlainSectionContentBank,
    *,
    structural_occurrence_rows: tuple[StructuralSourceOccurrenceRow, ...] = (),
) -> tuple[PlainSectionContentCheckViolation, ...]:
    """Check bank ↔ content-account correspondence without producer re-entry."""
    # Lazy: check.py imports this module; reuse the structural topology owner.
    from lawvm.finland.enactment_genesis.check import (
        check_structural_occurrence_rows_against_topology,
    )

    violations: list[PlainSectionContentCheckViolation] = []
    structural_violations = check_structural_occurrence_rows_against_topology(
        request=request,
        structural_rows=structural_occurrence_rows,
    )
    content_violations = check_plain_direct_section_content(
        request,
        content_account,
        structural_occurrence_rows=structural_occurrence_rows,
    )
    if bank.profile_id != content_account.profile_id:
        violations.append(PlainSectionContentCheckViolation.BANK_MISMATCH)
    if bank.content_account_root != content_account.account_root:
        violations.append(PlainSectionContentCheckViolation.BANK_MISMATCH)
    if bank.profile_id != request.plain_direct_section_content_profile_id:
        violations.append(PlainSectionContentCheckViolation.POLICY_MISMATCH)

    expected_claim: BoundedContentBankClaim
    if (
        structural_violations
        or content_violations
        or content_account.profile_id != request.plain_direct_section_content_profile_id
    ):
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

    content_by_key = {row.contribution_key: row for row in expected_contributions}
    if len(bank.contributions) != len(
        {row.contribution_key for row in bank.contributions}
    ):
        violations.append(PlainSectionContentCheckViolation.MULTIPLICITY_BROKEN)
    for bank_row in bank.contributions:
        content_row = content_by_key.get(bank_row.contribution_key)
        if content_row is None:
            violations.append(PlainSectionContentCheckViolation.BANK_MISMATCH)
            continue
        bank_value = plain_section_ir_value_root(bank_row.section_value)
        content_value = plain_section_ir_value_root(content_row.section_value)
        if (
            bank_value != content_value
            or bank_row.content_value_root != bank_value
            or bank_row.content_value_root != content_row.content_value_root
            or bank_row.section_value != content_row.section_value
        ):
            violations.append(PlainSectionContentCheckViolation.VALUE_MISMATCH)
        if bank_row.contribution_root != content_row.contribution_root:
            violations.append(PlainSectionContentCheckViolation.BANK_MISMATCH)
        if (
            bank_row.support_root != content_row.support_root
            or bank_row.evidence_root != content_row.evidence_root
            or bank_row.source_section_eid != content_row.source_section_eid
            or bank_row.source_section_occurrence_id
            != content_row.source_section_occurrence_id
            or bank_row.revision_id != content_row.revision_id
            or bank_row.work_id != content_row.work_id
        ):
            violations.append(PlainSectionContentCheckViolation.BINDING_MISMATCH)
        if _ir_tree_has_attrs(bank_row.section_value):
            violations.append(PlainSectionContentCheckViolation.ATTR_FORBIDDEN)
        recomputed_root = plain_section_contribution_root_for(
            contribution_key=bank_row.contribution_key,
            profile_id=bank_row.profile_id,
            work_id=bank_row.work_id,
            revision_id=bank_row.revision_id,
            source_section_eid=bank_row.source_section_eid,
            source_section_occurrence_id=bank_row.source_section_occurrence_id,
            content_value_root=bank_value,
            support_root=bank_row.support_root,
            evidence_root=bank_row.evidence_root,
            unresolved_external_placement=bank_row.unresolved_external_placement,
            unresolved_temporal_applicability=(
                bank_row.unresolved_temporal_applicability
            ),
        )
        if bank_row.contribution_root != recomputed_root:
            violations.append(PlainSectionContentCheckViolation.ROOT_MISMATCH)

    if content_violations and bank.claim is (
        BoundedContentBankClaim.BOUNDED_UNPLACED_CONTENT_ONLY
    ):
        violations.append(PlainSectionContentCheckViolation.BANK_CLAIM_MISMATCH)
    if content_violations and bank.contributions:
        violations.append(PlainSectionContentCheckViolation.BANK_MISMATCH)

    expected_bank_root = bounded_plain_section_content_bank_root_for(
        profile_id=bank.profile_id,
        claim=bank.claim,
        contributions=bank.contributions,
        content_account_root=bank.content_account_root,
    )
    if bank.bank_root != expected_bank_root:
        violations.append(PlainSectionContentCheckViolation.ROOT_MISMATCH)
    return tuple(dict.fromkeys(violations))


def _checker_interpretation_policy_compatible(
    request: FinlandEnactmentGenesisRequest,
) -> bool:
    """Checker-local interpretation eligibility from declarative constants."""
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


def _checker_plain_section_profile_compatible(
    request: FinlandEnactmentGenesisRequest,
) -> bool:
    """Checker-local content-profile eligibility (no producer decision import)."""
    if (
        request.plain_direct_section_content_profile_id
        not in SUPPORTED_PLAIN_DIRECT_SECTION_CONTENT_PROFILE_IDS
    ):
        return False
    if request.profile_id != FI_ENACTMENT_GENESIS_ORIGINAL_ENACTMENT_PROFILE_V0:
        return False
    topology_request = request.exact_source_topology.request
    if (
        topology_request.profile_id != SUPPORTED_TOPOLOGY_PROFILE_ID
        or topology_request.parser_freeze_policy_id
        != SUPPORTED_PARSER_FREEZE_POLICY_ID
    ):
        return False
    return _checker_interpretation_policy_compatible(request)


def _checker_is_xml_ws_only(value: str | None) -> bool:
    if value is None or value == "":
        return True
    return all(ch in XML_BOUNDARY_WHITESPACE for ch in value)


def _checker_trim_xml_ws(raw: str) -> tuple[str, bool]:
    start = 0
    end = len(raw)
    while start < end and raw[start] in XML_BOUNDARY_WHITESPACE:
        start += 1
    while end > start and raw[end - 1] in XML_BOUNDARY_WHITESPACE:
        end -= 1
    trimmed = raw[start:end]
    return trimmed, trimmed != raw


def _checker_parse_positive_ascii_decimal(token: str) -> int | None:
    if not token or not token.isascii() or not token.isdigit():
        return None
    if token[0] == "0":
        return None
    return int(token)


def _checker_parse_section_eid_number(eid: str) -> int | None:
    prefix = "sec_"
    if not eid.startswith(prefix):
        return None
    return _checker_parse_positive_ascii_decimal(eid[len(prefix) :])


def _checker_parse_subsection_eid_number(eid: str, section_n: int) -> int | None:
    expected_prefix = f"sec_{section_n}__subsec_"
    if not eid.startswith(expected_prefix):
        return None
    return _checker_parse_positive_ascii_decimal(eid[len(expected_prefix) :])


def _checker_parse_section_num_leaf(text: str) -> int | None:
    if len(text) < 3 or text[-1] != "§" or text[-2] != " ":
        return None
    return _checker_parse_positive_ascii_decimal(text[:-2])


def _structural_old_terminal(
    *,
    revision_id: str,
    occurrence_id: str,
    structural_by_key: dict[tuple[str, str], StructuralSourceOccurrenceRow],
) -> tuple[str, str] | None:
    """Return source-bound old terminal/root, or None when the witness is absent.

    Missing structural rows must not acquire an empty-root fallback terminal.
    """
    structural = structural_by_key.get((revision_id, occurrence_id))
    if structural is None:
        return None
    return str(structural.terminal), structural.terminal_root


def _independently_expected_plain_section_relation(
    request: FinlandEnactmentGenesisRequest,
    *,
    structural_occurrence_rows: tuple[StructuralSourceOccurrenceRow, ...] = (),
) -> ExpectedPlainSectionRelation:
    """Derive the complete expected support/disposition/resolution relation."""
    profile_id = request.plain_direct_section_content_profile_id
    heading_optional = (
        profile_id == FI_PLAIN_DIRECT_SECTION_HEADING_OPTIONAL_V1
    )
    structural_by_key = {
        (row.revision_id, row.occurrence_id): row
        for row in structural_occurrence_rows
    }
    if not _checker_plain_section_profile_compatible(request):
        dispositions: list[ExpectedPlainSectionDisposition] = []
        for attempt in sorted(
            request.exact_source_topology.account.attempts,
            key=lambda row: row.revision_id,
        ):
            for occurrence in attempt.occurrences:
                dispositions.append(
                    ExpectedPlainSectionDisposition(
                        revision_id=occurrence.revision_id,
                        occurrence_id=occurrence.occurrence_id,
                        disposition_kind=(
                            PlainSectionContentDispositionKind.UNSUPPORTED_PROFILE
                        ),
                        residual_rule_id=PlainSectionResidualRuleId.UNSUPPORTED_PROFILE,
                        contribution_key=None,
                    )
                )
        return ExpectedPlainSectionRelation(
            contributions=(),
            mappings=(),
            normalizations=(),
            resolutions=(),
            dispositions=tuple(dispositions),
        )

    contributions: list[ExpectedPlainSectionContribution] = []
    mappings: list[ExpectedPlainSectionMapping] = []
    normalizations: list[ExpectedPlainSectionNormalization] = []
    resolutions: list[ExpectedPlainSectionResolution] = []
    dispositions: list[ExpectedPlainSectionDisposition] = []
    owned_positive_ids: set[tuple[str, str]] = set()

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
        units = index_syntax_units(syntax) if syntax is not None else {}
        eid_counts: dict[str, int] = {}
        for occ in attempt.occurrences:
            unit = units.get(occ.syntax_unit_id)
            if unit is None:
                continue
            eid = exact_attr_value(unit, SECTION_EID_ATTR)
            if eid is not None:
                eid_counts[eid] = eid_counts.get(eid, 0) + 1
        duplicate_eids = {eid for eid, count in eid_counts.items() if count > 1}
        duplicate_blocked = {
            occ.occurrence_id
            for occ in attempt.occurrences
            if (unit := units.get(occ.syntax_unit_id)) is not None
            and (eid := exact_attr_value(unit, SECTION_EID_ATTR)) is not None
            and eid in duplicate_eids
        }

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
                if not _content_checker_wrapper_qualifies(
                    unit, child, by_id, units
                ):
                    continue

                old_bound = _structural_old_terminal(
                    revision_id=child.revision_id,
                    occurrence_id=child.occurrence_id,
                    structural_by_key=structural_by_key,
                )
                if old_bound is None:
                    # Missing structural witness: no empty-root fallback.
                    continue
                old_terminal, old_terminal_root = old_bound
                owned_positive_ids.add((child.revision_id, child.occurrence_id))
                mapping_id = f"map:wrapper:{child.occurrence_id}"
                mappings.append(
                    ExpectedPlainSectionMapping(
                        mapping_id=mapping_id,
                        revision_id=child.revision_id,
                        source_occurrence_id=child.occurrence_id,
                        contribution_key=None,
                        component_role=(
                            PlainSectionComponentRole.TRANSPARENT_WRAPPER_CONTEXT
                        ),
                    )
                )
                resolutions.append(
                    ExpectedPlainSectionResolution(
                        revision_id=child.revision_id,
                        occurrence_id=child.occurrence_id,
                        old_terminal=old_terminal,
                        old_terminal_root=old_terminal_root,
                        rule_id=profile_id,
                        new_disposition=(
                            PlainSectionContentDispositionKind.TRANSPARENT_CARRIER
                        ),
                        contribution_key=None,
                    )
                )
                dispositions.append(
                    ExpectedPlainSectionDisposition(
                        revision_id=child.revision_id,
                        occurrence_id=child.occurrence_id,
                        disposition_kind=(
                            PlainSectionContentDispositionKind.TRANSPARENT_CARRIER
                        ),
                        residual_rule_id=None,
                        contribution_key=None,
                    )
                )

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
                        profile_id=profile_id,
                        duplicate_eids=duplicate_eids,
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
                    for oid in built.contribution.owned_occurrence_ids:
                        owned_positive_ids.add((section_occ.revision_id, oid))

        for occurrence in attempt.occurrences:
            key = (occurrence.revision_id, occurrence.occurrence_id)
            if key in owned_positive_ids:
                continue
            unit = units.get(occurrence.syntax_unit_id)
            if occurrence.occurrence_id in duplicate_blocked and _checker_is_section(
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
                and unit.local_name == PROVISIONS_WRAPPER_LOCAL_NAME
                and unit.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
                and exact_attr_value(unit, WRAPPER_NAME_ATTR_EXPANDED)
                == PROVISIONS_WRAPPER_NAME_ATTR
            ):
                kind = PlainSectionContentDispositionKind.UNSUPPORTED_SHAPE
                residual = PlainSectionResidualRuleId.UNSUPPORTED_SHAPE
            elif _checker_is_section(occurrence):
                kind = PlainSectionContentDispositionKind.UNSUPPORTED_SHAPE
                residual = PlainSectionResidualRuleId.UNSUPPORTED_SHAPE
            else:
                kind = PlainSectionContentDispositionKind.OUT_OF_CONTENT_SCOPE
                residual = PlainSectionResidualRuleId.OUT_OF_CONTENT_SCOPE
            dispositions.append(
                ExpectedPlainSectionDisposition(
                    revision_id=occurrence.revision_id,
                    occurrence_id=occurrence.occurrence_id,
                    disposition_kind=kind,
                    residual_rule_id=residual,
                    contribution_key=None,
                )
            )

    return ExpectedPlainSectionRelation(
        contributions=tuple(contributions),
        mappings=tuple(mappings),
        normalizations=tuple(normalizations),
        resolutions=tuple(resolutions),
        dispositions=tuple(dispositions),
    )


def _checker_is_section(occurrence: FinlandSourceStructuralOccurrence) -> bool:
    return (
        occurrence.local_name == SECTION_LOCAL_NAME
        and occurrence.namespace_uri in POSITIVE_ELEMENT_NAMESPACES
    )


def _content_checker_wrapper_qualifies(
    unit: FinlandFrozenSyntaxUnit,
    wrapper: FinlandSourceStructuralOccurrence,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
) -> bool:
    if exact_attr_value(unit, WRAPPER_NAME_ATTR_EXPANDED) != PROVISIONS_WRAPPER_NAME_ATTR:
        return False
    for key, _value in unit.attributes:
        if key not in ALLOWED_WRAPPER_ATTR_EXPANDED_NAMES:
            return False
    if not _checker_is_xml_ws_only(unit.text) or not _checker_is_xml_ws_only(unit.tail):
        return False
    element_children: list[FinlandSourceStructuralOccurrence] = []
    for cid in wrapper.ordered_child_ids:
        child = by_id.get(cid)
        if child is None:
            return False
        child_unit = units.get(child.syntax_unit_id)
        if child_unit is None or child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
            return False
        if not _checker_is_xml_ws_only(child_unit.tail):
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
    section_occ: FinlandSourceStructuralOccurrence,
    section_unit: FinlandFrozenSyntaxUnit,
    by_id: dict[str, FinlandSourceStructuralOccurrence],
    units: dict[str, FinlandFrozenSyntaxUnit],
    work_id: str,
    profile_id: str,
    duplicate_eids: set[str],
    structural_by_key: dict[tuple[str, str], StructuralSourceOccurrenceRow],
    heading_optional: bool = False,
) -> ExpectedPlainSectionBuildPackage | None:
    from lawvm.core.semantic_types import IRNodeKind

    if section_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
        return None
    if section_unit.local_name != SECTION_LOCAL_NAME:
        return None
    if section_unit.namespace_uri not in POSITIVE_ELEMENT_NAMESPACES:
        return None
    if len(section_unit.attributes) != 1 or section_unit.attributes[0][0] != SECTION_EID_ATTR:
        return None
    if not _checker_is_xml_ws_only(section_unit.text):
        return None
    if not _checker_is_xml_ws_only(section_unit.tail):
        return None
    eid = exact_attr_value(section_unit, SECTION_EID_ATTR)
    if eid is None or eid in duplicate_eids:
        return None
    section_n = _checker_parse_section_eid_number(eid)
    if section_n is None:
        return None

    element_children: list[
        tuple[FinlandSourceStructuralOccurrence, FinlandFrozenSyntaxUnit]
    ] = []
    for cid in section_occ.ordered_child_ids:
        child = by_id.get(cid)
        if child is None:
            return None
        child_unit = units.get(child.syntax_unit_id)
        if child_unit is None or child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
            return None
        if not _checker_is_xml_ws_only(child_unit.tail):
            return None
        element_children.append((child, child_unit))
    num_occ, num_unit = element_children[0]
    if (
        heading_optional
        and len(element_children) >= 2
        and element_children[1][1].local_name != HEADING_LOCAL_NAME
    ):
        heading_occ = None
        heading_unit = None
        subsection_pairs = element_children[1:]
    else:
        if len(element_children) < 3:
            return None
        heading_occ, heading_unit = element_children[1]
        subsection_pairs = element_children[2:]
    if (
        num_unit.local_name != NUM_LOCAL_NAME
        or num_unit.namespace_uri not in POSITIVE_ELEMENT_NAMESPACES
    ):
        return None
    if num_unit.attributes:
        return None
    if num_unit.children:
        return None
    num_raw = num_unit.text or ""
    num_text, num_changed = _checker_trim_xml_ws(num_raw)
    if not num_text:
        return None
    if heading_unit is None:
        heading_raw = ""
        heading_text = ""
        heading_changed = False
    else:
        if (
            heading_unit.local_name != HEADING_LOCAL_NAME
            or heading_unit.namespace_uri not in POSITIVE_ELEMENT_NAMESPACES
        ):
            return None
        if heading_unit.attributes or heading_unit.children:
            return None
        heading_raw = heading_unit.text or ""
        heading_text, heading_changed = _checker_trim_xml_ws(heading_raw)
        if not heading_text:
            return None
    num_n = _checker_parse_section_num_leaf(num_text)
    if num_n is None or num_n != section_n:
        return None

    owned: set[str] = {
        section_occ.occurrence_id,
        num_occ.occurrence_id,
    }
    roles: list[tuple[str, PlainSectionComponentRole]] = [
        (section_occ.occurrence_id, PlainSectionComponentRole.SECTION),
        (num_occ.occurrence_id, PlainSectionComponentRole.NUM),
    ]
    if heading_occ is not None:
        owned.add(heading_occ.occurrence_id)
        roles.append(
            (heading_occ.occurrence_id, PlainSectionComponentRole.HEADING)
        )
    norms: list[ExpectedPlainSectionNormalization] = []
    if num_changed:
        norms.append(
            ExpectedPlainSectionNormalization(
                occurrence_id=num_occ.occurrence_id,
                revision_id=num_occ.revision_id,
                before_text=num_raw,
                after_text=num_text,
                rule_id=PlainSectionNormalizationRuleId.XML_BOUNDARY_WHITESPACE,
            )
        )
    if heading_changed and heading_occ is not None:
        norms.append(
            ExpectedPlainSectionNormalization(
                occurrence_id=heading_occ.occurrence_id,
                revision_id=heading_occ.revision_id,
                before_text=heading_raw,
                after_text=heading_text,
                rule_id=PlainSectionNormalizationRuleId.XML_BOUNDARY_WHITESPACE,
            )
        )

    subsection_nodes: list[IRNode] = []
    for ordinal, (sub_occ, sub_unit) in enumerate(subsection_pairs, start=1):
        if (
            sub_unit.local_name != SUBSECTION_LOCAL_NAME
            or sub_unit.namespace_uri not in POSITIVE_ELEMENT_NAMESPACES
        ):
            return None
        if len(sub_unit.attributes) != 1 or sub_unit.attributes[0][0] != SECTION_EID_ATTR:
            return None
        if not _checker_is_xml_ws_only(sub_unit.text):
            return None
        sub_eid = exact_attr_value(sub_unit, SECTION_EID_ATTR)
        if sub_eid is None or sub_eid in duplicate_eids:
            return None
        sub_m = _checker_parse_subsection_eid_number(sub_eid, section_n)
        if sub_m is None or sub_m != ordinal:
            return None
        content_children: list[
            tuple[FinlandSourceStructuralOccurrence, FinlandFrozenSyntaxUnit]
        ] = []
        for cid in sub_occ.ordered_child_ids:
            child = by_id.get(cid)
            if child is None:
                return None
            child_unit = units.get(child.syntax_unit_id)
            if child_unit is None or child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
                return None
            if not _checker_is_xml_ws_only(child_unit.tail):
                return None
            content_children.append((child, child_unit))
        if len(content_children) != 1:
            return None
        content_occ, content_unit = content_children[0]
        if (
            content_unit.local_name != CONTENT_LOCAL_NAME
            or content_unit.namespace_uri not in POSITIVE_ELEMENT_NAMESPACES
            or content_unit.attributes
        ):
            return None
        if not _checker_is_xml_ws_only(content_unit.text):
            return None
        p_children: list[
            tuple[FinlandSourceStructuralOccurrence, FinlandFrozenSyntaxUnit]
        ] = []
        for cid in content_occ.ordered_child_ids:
            child = by_id.get(cid)
            if child is None:
                return None
            child_unit = units.get(child.syntax_unit_id)
            if child_unit is None or child_unit.kind is not FrozenSyntaxUnitKind.ELEMENT:
                return None
            if not _checker_is_xml_ws_only(child_unit.tail):
                return None
            p_children.append((child, child_unit))
        if len(p_children) != 1:
            return None
        p_occ, p_unit = p_children[0]
        if (
            p_unit.local_name != P_LOCAL_NAME
            or p_unit.namespace_uri not in POSITIVE_ELEMENT_NAMESPACES
            or p_unit.attributes
            or p_unit.children
        ):
            return None
        p_raw = p_unit.text or ""
        p_text, p_changed = _checker_trim_xml_ws(p_raw)
        if not p_text:
            return None
        if p_changed:
            norms.append(
                ExpectedPlainSectionNormalization(
                    occurrence_id=p_occ.occurrence_id,
                    revision_id=p_occ.revision_id,
                    before_text=p_raw,
                    after_text=p_text,
                    rule_id=PlainSectionNormalizationRuleId.XML_BOUNDARY_WHITESPACE,
                )
            )
        owned.update(
            {
                sub_occ.occurrence_id,
                content_occ.occurrence_id,
                p_occ.occurrence_id,
            }
        )
        roles.extend(
            (
                (sub_occ.occurrence_id, PlainSectionComponentRole.SUBSECTION),
                (
                    content_occ.occurrence_id,
                    PlainSectionComponentRole.TRANSPARENT_CONTENT_CARRIER,
                ),
                (p_occ.occurrence_id, PlainSectionComponentRole.CONTENT_TEXT),
            )
        )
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
            *(
                (IRNode(kind=IRNodeKind.HEADING, text=heading_text),)
                if heading_occ is not None
                else ()
            ),
            *subsection_nodes,
        ),
    )
    key = contribution_key_for(
        work_id=work_id,
        revision_id=section_occ.revision_id,
        source_section_eid=eid,
    )
    built_maps: list[ExpectedPlainSectionMapping] = []
    built_res: list[ExpectedPlainSectionResolution] = []
    built_disps: list[ExpectedPlainSectionDisposition] = []
    for occ_id, role in roles:
        occ = by_id[occ_id]
        old_bound = _structural_old_terminal(
            revision_id=occ.revision_id,
            occurrence_id=occ_id,
            structural_by_key=structural_by_key,
        )
        if old_bound is None:
            # Missing structural witness: withhold positive section build.
            return None
        old_terminal, old_terminal_root = old_bound
        mapping_id = f"map:{key}:{occ_id}:{role.value}"
        built_maps.append(
            ExpectedPlainSectionMapping(
                mapping_id=mapping_id,
                revision_id=occ.revision_id,
                source_occurrence_id=occ_id,
                contribution_key=key,
                component_role=role,
            )
        )
        new_disp = _checker_plain_section_disposition(role)
        built_res.append(
            ExpectedPlainSectionResolution(
                revision_id=occ.revision_id,
                occurrence_id=occ_id,
                old_terminal=old_terminal,
                old_terminal_root=old_terminal_root,
                rule_id=profile_id,
                new_disposition=new_disp,
                contribution_key=key,
            )
        )
        built_disps.append(
            ExpectedPlainSectionDisposition(
                revision_id=occ.revision_id,
                occurrence_id=occ_id,
                disposition_kind=new_disp,
                residual_rule_id=None,
                contribution_key=key,
            )
        )

    contrib = ExpectedPlainSectionContribution(
        contribution_key=key,
        source_section_eid=eid,
        source_section_occurrence_id=section_occ.occurrence_id,
        revision_id=section_occ.revision_id,
        content_value_root=plain_section_ir_value_root(section_value),
        section_number=section_n,
        subsection_count=len(subsection_nodes),
        section_value=section_value,
        owned_occurrence_ids=frozenset(owned),
        mapping_roles=tuple(roles),
        normalization_expectations=tuple(norms),
        syntax_subtree_evidence_root=syntax_subtree_evidence_root(section_unit),
    )
    return ExpectedPlainSectionBuildPackage(
        contribution=contrib,
        mappings=tuple(built_maps),
        normalizations=tuple(norms),
        resolutions=tuple(built_res),
        dispositions=tuple(built_disps),
    )
