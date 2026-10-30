"""Real-corpus observation witnesses for Finland enactment-genesis shadow.

``2023/127`` and ``2024/716`` close as Produced programme observations (not
CHECKED_ORIGIN mints) with structural terminal ledgers over exact source
topology. ``1990/1295`` withholds full-work genesis; later amendment
``1997/29`` retrojection is refused. Gap ≠ proved legal absence.
"""

import hashlib

from lawvm.finland.base_source_set import (
    BaseSourceRole,
    BaseSourceSetFullWorkClaim,
    BaseSourceSetFrontierTerminal,
    BaseSourceSetOutcome,
    FinlandBaseSourceReadBinding,
    compute_finland_base_source_set,
    make_base_source_set_request,
    make_selected_base_source_use,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.enactment_genesis import (
    EnactmentGenesisFrontierTerminal,
    EnactmentGenesisFullWorkClaim,
    EnactmentGenesisOutcome,
    InterpretationDispositionKind,
    InterpretationResidualRuleId,
    InterpretationResidualScopeKind,
    PredecessorObservationKind,
    PredecessorObservationRow,
    SourceOccurrenceTerminal,
    check_finland_enactment_genesis,
    compute_finland_enactment_genesis,
    make_enactment_genesis_request,
    member_observation_fingerprint,
)
from lawvm.finland.exact_source_topology import (
    SourcePopulationChannel,
    SourceTopologyOutcome,
    compute_finland_exact_source_topology,
    make_exact_source_topology_request,
)


_TIP_PIN = "fi_enactment_genesis_observation_witness_v0"
_ABRIDGED_GAP_MARKER = b"Puuttuu luvut"


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _bss_and_bytes_for_work(work_id: str, *, later_amendment_id: str | None = None):
    corpus = get_corpus()
    payload = corpus.read_source(work_id)
    assert payload is not None, f"missing archive bytes for {work_id}"
    digest = _digest(payload)
    abridged = _ABRIDGED_GAP_MARKER in payload
    revision_id = f"rev:farchive:{work_id}:{digest[:16]}"
    roles = (
        BaseSourceRole.METADATA_EXPRESSION,
        BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        BaseSourceRole.BODY_TEXT_EXPRESSION,
    )
    uses = tuple(
        make_selected_base_source_use(
            role=role,
            work_id=work_id,
            revision_id=revision_id,
            content_digest=digest,
        )
        for role in roles
    )
    bindings = tuple(
        FinlandBaseSourceReadBinding(
            role=role,
            expected_digest=digest,
            observed_digest=digest,
            abridged_gap_marker_present=abridged,
            pairing_group="consolidated_akn",
        )
        for role in roles
    )
    later_digests: tuple[str, ...] = ()
    if later_amendment_id is not None:
        later_payload = corpus.read_source(later_amendment_id)
        assert later_payload is not None
        later_digests = (_digest(later_payload),)
    request = make_base_source_set_request(
        work_id=work_id,
        tip_pin=_TIP_PIN,
        selected_uses=uses,
        read_bindings=bindings,
        later_amendment_digests=later_digests,
    )
    bss = compute_finland_base_source_set(request)
    return bss, payload, revision_id


def _topology_for(bss, payload: bytes, revision_id: str):
    return compute_finland_exact_source_topology(
        make_exact_source_topology_request(
            tip_pin=_TIP_PIN,
            bss_computation=bss,
            owned_bytes_by_revision={revision_id: payload},
        )
    )


def _matching_predecessors(members):
    rows: list[PredecessorObservationRow] = []
    for member in members:
        fp = member_observation_fingerprint(member)
        rows.append(
            PredecessorObservationRow(
                observation_id=f"base_ir:{member.member_id}",
                kind=PredecessorObservationKind.BASE_IR_LOCUS,
                fingerprint=fp,
                topology_marker=None,
                normalization_marker=None,
                frontier_marker=False,
            )
        )
        rows.append(
            PredecessorObservationRow(
                observation_id=f"timeline_seed:{member.member_id}",
                kind=PredecessorObservationKind.TIMELINE_BASE_SEED_ROW,
                fingerprint=fp,
                topology_marker=None,
                normalization_marker=None,
                frontier_marker=False,
            )
        )
    return tuple(rows)


def _genesis_for_produced_bss(bss, payload: bytes, revision_id: str):
    topology = _topology_for(bss, payload, revision_id)
    draft = compute_finland_enactment_genesis(
        make_enactment_genesis_request(
            tip_pin=_TIP_PIN,
            base_source_set=bss,
            exact_source_topology=topology,
        )
    )
    request = make_enactment_genesis_request(
        tip_pin=_TIP_PIN,
        base_source_set=bss,
        exact_source_topology=topology,
        predecessor_observations=_matching_predecessors(draft.account.members),
    )
    return request, compute_finland_enactment_genesis(request)


def _exact_scoped_occurrence_sets(request, facet):
    """Independently derive expected section-descendant and sibling occurrence keys."""
    expected_section, expected_sibling, table_names, sibling_root_names, _ = (
        _assert_independent_residual_row_anchors(request, facet)
    )
    return expected_section, expected_sibling, table_names, sibling_root_names


def _assert_independent_residual_row_anchors(request, facet):
    """Assert each residual row's candidate/region/body anchor and local witness.

    Derives expected scope independently from admitted topology + facet
    candidate/carrier sets, then checks every residual against that derivation
    rather than trusting the production checker alone.
    """
    from lawvm.finland.enactment_genesis.interpretation import (
        index_syntax_units,
        local_syntax_evidence_root,
    )
    from lawvm.finland.exact_source_topology.population import occurrence_leaf

    section_keys = {
        (row.revision_id, row.source_occurrence_id): row
        for row in facet.section_candidates
    }
    carrier_keys = {
        (row.revision_id, row.source_occurrence_id): row
        for row in facet.transparent_carriers
    }
    residuals = {
        (row.revision_id, row.occurrence_id): row for row in facet.residual_witnesses
    }
    assert len(residuals) == len(facet.residual_witnesses)
    expected_section: set[tuple[str, str]] = set()
    expected_sibling: set[tuple[str, str]] = set()
    expected_keys: set[tuple[str, str]] = set()
    table_names: list[str] = []
    sibling_root_names: set[str] = set()
    syntax_by_rev = {
        binding.revision_id: index_syntax_units(binding.syntax)
        for binding in request.revision_syntax_bindings
        if binding.syntax is not None
    }
    for attempt in request.exact_source_topology.account.attempts:
        by_id = {occ.occurrence_id: occ for occ in attempt.occurrences}
        carrier_bodies = {
            by_id[src].parent_occurrence_id
            for (rev, src) in carrier_keys
            if rev == attempt.revision_id and src in by_id
        }
        units = syntax_by_rev.get(attempt.revision_id, {})
        for occurrence in attempt.occurrences:
            key = (attempt.revision_id, occurrence.occurrence_id)
            if key in section_keys or key in carrier_keys:
                assert key not in residuals
                continue
            expected_keys.add(key)
            row = residuals[key]
            unit = units[occurrence.syntax_unit_id]
            assert row.syntax_unit_id == unit.unit_id
            assert row.source_occurrence_leaf == occurrence_leaf(occurrence)
            assert row.local_syntax_evidence_root == local_syntax_evidence_root(unit)
            ancestor = occurrence
            section = None
            region = None
            while ancestor is not None:
                ancestor_key = (attempt.revision_id, ancestor.occurrence_id)
                if ancestor is not occurrence and ancestor_key in section_keys:
                    assert section is None
                    section = section_keys[ancestor_key]
                if (
                    ancestor.parent_occurrence_id in carrier_bodies
                    and ancestor_key not in carrier_keys
                ):
                    region = ancestor
                ancestor = by_id.get(ancestor.parent_occurrence_id)
            if section is not None:
                expected_section.add(key)
                assert row.scope_kind is (
                    InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
                )
                assert row.section_candidate_id == section.candidate_id
                assert row.section_source_occurrence_id == section.source_occurrence_id
                table_names.append(unit.local_name)
            elif region is not None:
                expected_sibling.add(key)
                assert row.scope_kind is (
                    InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
                )
                assert row.source_region_root_occurrence_id == region.occurrence_id
                assert row.source_body_occurrence_id == region.parent_occurrence_id
                assert row.section_candidate_id is None
                root_unit = units.get(region.syntax_unit_id)
                if root_unit is not None:
                    sibling_root_names.add(
                        dict(root_unit.attributes).get("name", root_unit.local_name)
                    )
            else:
                assert row.scope_kind is (
                    InterpretationResidualScopeKind.OTHER_RETAINED_SOURCE_SCOPE
                )
    assert set(residuals) == expected_keys
    return (
        expected_section,
        expected_sibling,
        table_names,
        sibling_root_names,
        residuals,
    )


def test_2023_127_shadow_genesis_observation_produced_not_checked_origin() -> None:
    bss, payload, revision_id = _bss_and_bytes_for_work("2023/127")
    assert bss.outcome is BaseSourceSetOutcome.PRODUCED
    assert bss.account.full_work_claim is BaseSourceSetFullWorkClaim.NOT_CLAIMED
    request, computation = _genesis_for_produced_bss(bss, payload, revision_id)
    assert computation.outcome is EnactmentGenesisOutcome.PRODUCED
    assert computation.programme_root is not None
    assert (
        computation.account.full_work_claim
        is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    )
    assert computation.account.compiled_member_count >= 3
    assert computation.account.unexplained_delta_count == 0
    assert computation.elaboration.outcome is EnactmentGenesisOutcome.PRODUCED
    assert request.exact_source_topology.outcome is SourceTopologyOutcome.PRODUCED
    structural = computation.elaboration.account.structural_occurrence_rows
    role_count = computation.elaboration.account.declared_occurrence_count
    assert len(structural) > role_count
    assert any(
        row.channel is SourcePopulationChannel.IN_POPULATION
        and row.terminal is SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
        for row in structural
    )
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 1
    assert facet.positive_section_count == 9
    assert len(facet.support_edges) == 9
    section_ids = {row.candidate_id for row in facet.section_candidates}
    section_scoped = [
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
    ]
    assert section_scoped
    assert {row.section_candidate_id for row in section_scoped} <= section_ids
    assert all(
        row.local_syntax_evidence_root is not None
        and row.syntax_unit_id is not None
        for row in section_scoped
    )
    sibling_scoped = [
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
    ]
    assert sibling_scoped
    assert all(row.section_candidate_id is None for row in sibling_scoped)
    expected_section, expected_sibling, local_names, sibling_roots = (
        _exact_scoped_occurrence_sets(request, facet)
    )
    observed_section = {
        (row.revision_id, row.occurrence_id) for row in section_scoped
    }
    observed_sibling = {
        (row.revision_id, row.occurrence_id) for row in sibling_scoped
    }
    assert observed_section == expected_section
    assert observed_sibling == expected_sibling
    assert local_names.count("table") >= 2
    assert local_names.count("td") >= 20
    assert "conclusions" in sibling_roots
    # Nested tables/content under positives keep exact local witnesses.
    assert any(
        row.witness_snippet is not None
        and ("<table" in row.witness_snippet or "<td" in row.witness_snippet)
        for row in section_scoped
    )
    # Structural terminals stay unsupported; candidates are a separate facet.
    assert all(
        row.terminal is SourceOccurrenceTerminal.UNSUPPORTED_SOURCE_OCCURRENCE
        for row in structural
        if row.channel is SourcePopulationChannel.IN_POPULATION
    )
    assert check_finland_enactment_genesis(request, computation) == ()
    membership = computation.original_content_membership
    assert membership is not None
    assert tuple(row.section_eid for row in membership.members) == (
        "sec_1",
        "sec_5",
        "sec_6",
        "sec_7",
    )
    assert tuple(
        row.source_section_eid
        for row in computation.bounded_plain_section_content_bank.contributions
    ) == ("sec_2", "sec_3", "sec_4", "sec_8", "sec_9")
    assert {row.section_eid for row in membership.members if row.cell_binding_grammar is not None} == {
        "sec_6",
        "sec_7",
    }
    # Full-work claim remains observation — never a CHECKED_ORIGIN mint.
    assert computation.account.full_work_claim is not (
        EnactmentGenesisFullWorkClaim.WITHHELD_FRONTIER
    )


def test_2024_716_replicates_observation_shape_with_distinct_roots() -> None:
    primary_bss, primary_payload, primary_rev = _bss_and_bytes_for_work("2023/127")
    replica_bss, replica_payload, replica_rev = _bss_and_bytes_for_work("2024/716")
    _, primary = _genesis_for_produced_bss(primary_bss, primary_payload, primary_rev)
    request, replica = _genesis_for_produced_bss(
        replica_bss, replica_payload, replica_rev
    )
    assert replica.outcome is EnactmentGenesisOutcome.PRODUCED
    assert replica.programme_root is not None
    assert (
        replica.account.full_work_claim
        is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
    )
    assert (
        replica.account.compiled_member_count == primary.account.compiled_member_count
    )
    assert (
        replica.elaboration.account.declared_occurrence_count
        == primary.elaboration.account.declared_occurrence_count
    )
    assert replica.elaboration.account.declared_structural_count > (
        replica.elaboration.account.declared_occurrence_count
    )
    assert replica.claim_root != primary.claim_root
    assert replica.programme_root != primary.programme_root
    facet = replica.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 1
    assert facet.positive_section_count == 6
    assert any(
        row.residual_rule_id
        is InterpretationResidualRuleId.ATTACHMENTS_OR_REGION_UNRESOLVED
        for row in facet.residual_witnesses
    )
    sibling_scoped = [
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
    ]
    assert sibling_scoped
    assert all(row.section_candidate_id is None for row in sibling_scoped)
    section_scoped = [
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
    ]
    assert section_scoped
    assert all(
        row.local_syntax_evidence_root is not None for row in section_scoped
    )
    expected_section, expected_sibling, _names, sibling_roots = (
        _exact_scoped_occurrence_sets(request, facet)
    )
    assert {
        (row.revision_id, row.occurrence_id) for row in section_scoped
    } == expected_section
    assert {
        (row.revision_id, row.occurrence_id) for row in sibling_scoped
    } == expected_sibling
    assert {"attachments", "conclusions"} <= sibling_roots
    # Source BODY classification is not a legal-body ruling.
    assert all(
        row.disposition_kind is not InterpretationDispositionKind.POSITIVE_CANDIDATE
        or row.candidate_id is not None
        for row in facet.dispositions
    )
    assert check_finland_enactment_genesis(request, replica) == ()


def test_1990_1295_withholds_full_work_genesis_and_refuses_1997_29_retrojection() -> None:
    bss, payload, revision_id = _bss_and_bytes_for_work(
        "1990/1295", later_amendment_id="1997/29"
    )
    assert bss.outcome is BaseSourceSetOutcome.WITHHELD
    assert (
        bss.account.frontier_terminal
        is BaseSourceSetFrontierTerminal.SOURCE_GAP_OCCURRENCE
    )
    topology = _topology_for(bss, payload, revision_id)
    request = make_enactment_genesis_request(
        tip_pin=_TIP_PIN,
        base_source_set=bss,
        exact_source_topology=topology,
    )
    computation = compute_finland_enactment_genesis(request)
    assert computation.outcome is EnactmentGenesisOutcome.WITHHELD
    assert computation.programme_root is None
    assert (
        computation.account.frontier_terminal
        is EnactmentGenesisFrontierTerminal.SOURCE_GAP_OCCURRENCE
    )
    assert (
        computation.account.full_work_claim
        is EnactmentGenesisFullWorkClaim.WITHHELD_FRONTIER
    )
    # N2: gap ≠ proved legal absence.
    assert any(
        row.terminal is SourceOccurrenceTerminal.SOURCE_GAP_OCCURRENCE
        for row in computation.elaboration.account.source_occurrence_rows
    )
    assert all(
        row.terminal is not SourceOccurrenceTerminal.PROVED_LEGAL_ABSENCE
        for row in computation.elaboration.account.source_occurrence_rows
    )
    assert all(
        row.terminal is not SourceOccurrenceTerminal.PROVED_LEGAL_ABSENCE
        for row in computation.elaboration.account.structural_occurrence_rows
    )
    # Chapter-children provisions wrapper is outside the first positive family.
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 0
    assert facet.positive_section_count == 0
    assert facet.residual_count == facet.declared_disposition_count
    assert check_finland_enactment_genesis(request, computation) == ()

    # N1: later amendment bytes cannot fill genesis.
    later = bss.request.later_amendment_digests[0]
    poison_uses = tuple(
        make_selected_base_source_use(
            role=use.role,
            work_id=use.work_id,
            revision_id="rev:1997/29",
            content_digest=later,
        )
        if use.role is BaseSourceRole.BODY_STRUCTURE_EXPRESSION
        else use
        for use in bss.request.selected_uses
    )
    poison_bindings = tuple(
        FinlandBaseSourceReadBinding(
            role=binding.role,
            expected_digest=later
            if binding.role is BaseSourceRole.BODY_STRUCTURE_EXPRESSION
            else binding.expected_digest,
            observed_digest=later
            if binding.role is BaseSourceRole.BODY_STRUCTURE_EXPRESSION
            else binding.observed_digest,
            abridged_gap_marker_present=binding.abridged_gap_marker_present,
            pairing_group=binding.pairing_group,
        )
        for binding in bss.request.read_bindings
    )
    poison_bss = compute_finland_base_source_set(
        make_base_source_set_request(
            work_id=bss.request.work_id,
            tip_pin=bss.request.tip_pin,
            selected_uses=poison_uses,
            read_bindings=poison_bindings,
            later_amendment_digests=bss.request.later_amendment_digests,
        )
    )
    assert poison_bss.outcome is BaseSourceSetOutcome.CONTRADICTED
    corpus = get_corpus()
    later_payload = corpus.read_source("1997/29")
    assert later_payload is not None
    poison_topology = compute_finland_exact_source_topology(
        make_exact_source_topology_request(
            tip_pin=_TIP_PIN,
            bss_computation=poison_bss,
            owned_bytes_by_revision={
                revision_id: payload,
                "rev:1997/29": later_payload,
            },
        )
    )
    poison_req = make_enactment_genesis_request(
        tip_pin=_TIP_PIN,
        base_source_set=poison_bss,
        exact_source_topology=poison_topology,
    )
    poison_comp = compute_finland_enactment_genesis(poison_req)
    assert poison_comp.outcome is EnactmentGenesisOutcome.CONTRADICTED
    assert poison_comp.programme_root is None
    assert check_finland_enactment_genesis(poison_req, poison_comp) == ()


def test_2002_1248_mixed_wrapper_stays_nonpositive_first_family() -> None:
    bss, payload, revision_id = _bss_and_bytes_for_work("2002/1248")
    request, computation = _genesis_for_produced_bss(bss, payload, revision_id)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count == 0
    assert facet.positive_section_count == 0
    assert any(
        row.disposition_kind is InterpretationDispositionKind.SCOPED_RESIDUAL
        for row in facet.dispositions
    )
    # Trailing direct-section descendants stay non-positive without section scope.
    assert all(
        row.scope_kind
        is not InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
        for row in facet.residual_witnesses
    )
    assert check_finland_enactment_genesis(request, computation) == ()


def test_2009_1182_direct_section_table_and_attachments_scopes() -> None:
    bss, payload, revision_id = _bss_and_bytes_for_work("2009/1182")
    request, computation = _genesis_for_produced_bss(bss, payload, revision_id)
    facet = computation.elaboration.account.interpretation_observation
    assert facet.positive_carrier_count >= 1
    assert facet.positive_section_count >= 1
    section_scoped = [
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.SECTION_CANDIDATE_DESCENDANT
    ]
    assert section_scoped
    assert all(
        row.local_syntax_evidence_root is not None for row in section_scoped
    )
    sibling_scoped = [
        row
        for row in facet.residual_witnesses
        if row.scope_kind
        is InterpretationResidualScopeKind.NONCANDIDATE_SIBLING_SOURCE_SUBTREE
    ]
    assert sibling_scoped
    assert all(row.section_candidate_id is None for row in sibling_scoped)
    expected_section, expected_sibling, local_names, sibling_roots = (
        _exact_scoped_occurrence_sets(request, facet)
    )
    assert {
        (row.revision_id, row.occurrence_id) for row in section_scoped
    } == expected_section
    assert {
        (row.revision_id, row.occurrence_id) for row in sibling_scoped
    } == expected_sibling
    assert {"attachments", "conclusions"} <= sibling_roots
    # Census: no tables under candidate sections for this work; assert that witness.
    assert local_names.count("table") == 0
    assert check_finland_enactment_genesis(request, computation) == ()



def test_native_plain_section_content_bank_primary_and_replication() -> None:
    """Native sec_2 positives enter the bounded bank; observation conserved."""
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.finland.enactment_genesis import BoundedContentBankClaim

    primary_bss, primary_payload, primary_rev = _bss_and_bytes_for_work("2023/127")
    replica_bss, replica_payload, replica_rev = _bss_and_bytes_for_work("2024/716")
    primary_req, primary = _genesis_for_produced_bss(
        primary_bss, primary_payload, primary_rev
    )
    replica_req, replica = _genesis_for_produced_bss(
        replica_bss, replica_payload, replica_rev
    )
    assert check_finland_enactment_genesis(primary_req, primary) == ()
    assert check_finland_enactment_genesis(replica_req, replica) == ()

    for computation, expected_eid, expected_subs in (
        (primary, "sec_2", 1),
        (replica, "sec_2", 2),
    ):
        bank = computation.bounded_plain_section_content_bank
        assert bank.claim is BoundedContentBankClaim.BOUNDED_UNPLACED_CONTENT_ONLY
        by_eid = {row.source_section_eid: row for row in bank.contributions}
        assert expected_eid in by_eid
        section = by_eid[expected_eid].section_value
        assert section.kind is IRNodeKind.SECTION and section.label == "2"
        subs = [c for c in section.children if c.kind is IRNodeKind.SUBSECTION]
        assert len(subs) == expected_subs
        assert all(row.unresolved_external_placement for row in bank.contributions)
        # Whole-work claim stays observation-only; members stay role-level.
        assert (
            computation.account.full_work_claim
            is EnactmentGenesisFullWorkClaim.OBSERVATION_ONLY
        )
        assert computation.account.compiled_member_count == 3


def test_independent_incumbent_predecessor_comparison_labeled_capture() -> None:
    """Compare banked capture base/seed values through unique source anchors.

    Not fingerprints from new members. Declared capture method:
    ``fi_native_xml_static_seed_capture_v1``. Source-selection/horizon
    qualification remains unproved (residual labeled).
    """
    from lawvm.core.ir import IRNode
    from lawvm.core.ir_helpers import irnode_from_dict
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.finland.independent_predecessor_capture import (
        CorrespondenceStatus,
        read_banked_capture,
    )
    from lawvm.finland.statute import StatuteContext

    CAPTURE_PROFILE = "fi_native_xml_static_seed_capture_v1"
    SOURCE_BASIS_RESIDUAL = (
        "supplied_exact_source_request_not_maintained_selector_horizon_binding"
    )

    def _sections_by_unique_eid(node: IRNode) -> dict[str, IRNode]:
        found: dict[str, list[IRNode]] = {}

        def walk(cur: IRNode) -> None:
            eid = cur.attrs.get("eId") if cur.attrs else None
            if cur.kind is IRNodeKind.SECTION and eid:
                found.setdefault(eid, []).append(cur)
            for child in cur.children:
                walk(child)

        walk(node)
        return {eid: nodes[0] for eid, nodes in found.items() if len(nodes) == 1}

    def _attrs_map(node: IRNode) -> dict[str, str]:
        return dict(node.attrs) if node.attrs else {}

    def _classify_subtree_delta(*, old_node: IRNode, new_node: IRNode) -> list[str]:
        """Complete bounded-subtree classification (not selected fields only)."""
        deltas: list[str] = []
        if old_node.kind is not new_node.kind:
            deltas.append("kind")
        if old_node.label != new_node.label:
            deltas.append("label")
        if old_node.text != new_node.text:
            deltas.append("text")
        if _attrs_map(old_node) != _attrs_map(new_node):
            deltas.append("attributes")
        if len(old_node.children) != len(new_node.children):
            deltas.append("child_multiplicity")
        # Ordered structure: compare kinds/labels at each index, then recurse.
        for index, (old_child, new_child) in enumerate(
            zip(old_node.children, new_node.children, strict=False)
        ):
            if old_child.kind is not new_child.kind:
                deltas.append(f"ordered_kind@{index}")
            if old_child.label != new_child.label:
                deltas.append(f"ordered_label@{index}")
            deltas.extend(
                _classify_subtree_delta(old_node=old_child, new_node=new_child)
            )
        if len(old_node.children) > len(new_node.children):
            deltas.append("old_only_children")
        if len(new_node.children) > len(old_node.children):
            deltas.append("new_only_children")
        return deltas

    def _classify_section_delta(*, old_section: IRNode, new_contribution) -> dict:
        new_value = new_contribution.section_value
        deltas = _classify_subtree_delta(old_node=old_section, new_node=new_value)
        # Source eId correspondence is deliberate attribute evidence.
        if _attrs_map(old_section).get("eId") != new_contribution.source_section_eid:
            deltas.append("source_attribute_eid")
        return {
            "contribution_key": new_contribution.contribution_key,
            "source_section_eid": new_contribution.source_section_eid,
            "delta_classes": tuple(sorted(set(deltas))),
            "in_scope_match": not deltas,
        }

    comparisons: list[dict] = []
    for work_id in ("2023/127", "2024/716"):
        bss, payload, revision_id = _bss_and_bytes_for_work(work_id)
        request, computation = _genesis_for_produced_bss(bss, payload, revision_id)
        bank = computation.bounded_plain_section_content_bank
        assert bank.contributions

        capture = read_banked_capture(work_id)
        assert capture.capture_profile == CAPTURE_PROFILE
        assert capture.old_base_product.kind == "captured"
        assert capture.old_base_product.payload is not None
        assert capture.old_seed_product.row_count == len(capture.old_seed_product.rows)
        assert capture.old_seed_product.row_count > 0

        # Compare against actual captured base payload (not an unbound live read).
        captured_ir = irnode_from_dict(capture.old_base_product.payload)
        # Any separate live value must match the captured base before use.
        live_ir = StatuteContext.from_xml(payload).base_ir
        assert live_ir.to_jsonable_dict() == capture.old_base_product.payload
        assert live_ir == captured_ir
        old_by_eid = _sections_by_unique_eid(captured_ir)

        # Bind seed-row content_root / identity_root through unique anchors.
        section_anchors = [
            anchor
            for anchor in capture.correspondence.anchors
            if anchor.node_kind == "section" and anchor.source_eid is not None
        ]
        eid_anchor_counts: dict[str, int] = {}
        for anchor in section_anchors:
            assert anchor.source_eid is not None
            eid_anchor_counts[anchor.source_eid] = (
                eid_anchor_counts.get(anchor.source_eid, 0) + 1
            )
        unique_anchor_eids = {
            eid for eid, count in eid_anchor_counts.items() if count == 1
        }
        seed_by_eid: dict[str, object] = {}
        for anchor in section_anchors:
            assert anchor.source_eid is not None
            if (
                anchor.source_eid not in unique_anchor_eids
                or anchor.anchor_status is not CorrespondenceStatus.EXACT_ANCHOR
            ):
                continue
            seed_row = capture.old_seed_product.rows[anchor.seed_row_index]
            assert isinstance(seed_row, dict)
            assert seed_row.get("content_root") == anchor.content_root
            assert (
                capture.old_seed_product.row_identity_roots[anchor.seed_row_index]
                == anchor.identity_root
            )
            seed_by_eid[anchor.source_eid] = seed_row

        contribution_deltas = []
        for row in bank.contributions:
            eid = row.source_section_eid
            assert eid in unique_anchor_eids, f"non-unique or missing anchor for {eid}"
            assert eid in seed_by_eid
            assert eid in old_by_eid, f"captured IR missing unique eId {eid}"
            contribution_deltas.append(
                _classify_section_delta(
                    old_section=old_by_eid[eid],
                    new_contribution=row,
                )
            )

        old_section_eids = set(old_by_eid)
        new_eids = {row.source_section_eid for row in bank.contributions}
        old_only = old_section_eids - new_eids
        assert old_only  # unsupported siblings / attachments outside bank scope

        # Adversarial completeness: injected attrs + extra CONTENT must classify.
        poisoned = {
            eid: _replace_section_with_injection(section)
            for eid, section in old_by_eid.items()
        }
        poisoned_deltas = [
            _classify_section_delta(
                old_section=poisoned[row.source_section_eid],
                new_contribution=row,
            )
            for row in bank.contributions
        ]
        assert poisoned_deltas
        assert any(delta["delta_classes"] for delta in poisoned_deltas)

        comparisons.append(
            {
                "work_id": work_id,
                "capture_profile": CAPTURE_PROFILE,
                "seed_row_count": capture.old_seed_product.row_count,
                "bank_contribution_count": len(bank.contributions),
                "contribution_deltas": contribution_deltas,
                "old_only_section_eids": sorted(old_only),
                "source_basis_residual": SOURCE_BASIS_RESIDUAL,
            }
        )

    assert len(comparisons) == 2
    assert comparisons[0]["seed_row_count"] != comparisons[1]["seed_row_count"]
    for comparison in comparisons:
        assert len(comparison["contribution_deltas"]) == comparison[
            "bank_contribution_count"
        ]
        for delta in comparison["contribution_deltas"]:
            assert isinstance(delta["delta_classes"], tuple)


def _replace_section_with_injection(section):
    """Inject an unwitnessed attribute and an extra CONTENT child into a section."""
    from dataclasses import replace

    from lawvm.core.frozen_values import FrozenDict
    from lawvm.core.ir import IRNode
    from lawvm.core.semantic_types import IRNodeKind

    attrs = dict(section.attrs) if section.attrs else {}
    attrs["unwitnessed_attribute"] = "injected"
    return replace(
        section,
        attrs=FrozenDict(attrs),
        children=(
            *section.children,
            IRNode(
                kind=IRNodeKind.CONTENT,
                text="UNCLASSIFIED EXTRA CONTENT",
            ),
        ),
    )


# --- Body-fragment composition (fi_plain_section_body_fragment_origin_composition_v1)


def test_native_body_fragment_composition_primary_and_replica() -> None:
    """Honest native subject: cut-2/3 Produced; cut-4 withholds without temporal owner."""
    from lawvm.finland.enactment_genesis import (
        FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1,
        FragmentCompositionOutcome,
        FragmentElaborationOutcome,
        FragmentTemporalClaimKind,
        ContributionConstructionOutcome,
        ProgrammeClosureOutcome,
        check_finland_body_fragment_composition,
        compute_finland_body_fragment_composition,
        observation_wrapper_is_insufficient_for_composition,
    )

    results = []
    for work_id in ("2023/127", "2024/716"):
        bss, payload, revision_id = _bss_and_bytes_for_work(work_id)
        request, genesis = _genesis_for_produced_bss(bss, payload, revision_id)
        assert observation_wrapper_is_insufficient_for_composition(request, genesis)
        composition = compute_finland_body_fragment_composition(
            request, observation_genesis=genesis
        )
        assert composition.outcome is FragmentCompositionOutcome.WITHHELD
        assert composition.cut2.outcome is FragmentElaborationOutcome.PRODUCED
        assert composition.cut3.outcome is ContributionConstructionOutcome.PRODUCED
        assert composition.cut4.outcome is ProgrammeClosureOutcome.WITHHELD
        assert composition.composition_profile_id == (
            FI_PLAIN_SECTION_BODY_FRAGMENT_ORIGIN_COMPOSITION_V1
        )
        assert composition.composition_root is None
        assert composition.account.checked_finland_base_origin is None
        assert composition.account.checked_fragment_reference is None
        assert composition.account.legal_state_value is None
        assert composition.account.base_history_origin is None
        assert composition.cut2.account.qualifying_carrier_count == 1
        assert composition.cut2.account.unresolved_external_placement_cleared
        assert composition.cut3.product is not None
        assert composition.cut3.product.occupancy_asserted is False
        assert composition.cut3.product.unresolved_temporal_applicability is True
        assert composition.cut4.commitment is not None
        assert len(composition.cut4.commitment.members) == len(
            composition.cut2.account.ordered_contribution_keys
        )
        assert all(
            row.claim_kind is FragmentTemporalClaimKind.MISSING_SEMANTICS
            for row in composition.cut4.commitment.temporal_claims
        )
        # Structural denominator conserved (not shrunk to Int-P successes).
        assert composition.cut2.account.structural_occurrence_count == len(
            genesis.elaboration.account.structural_occurrence_rows
        )
        assert composition.cut2.account.int_p_contribution_count == len(
            genesis.bounded_plain_section_content_bank.contributions
        )
        assert check_finland_body_fragment_composition(request, composition) == ()
        results.append(composition)

    assert results[0].claim_root != results[1].claim_root
    product_a = results[0].cut3.product
    product_b = results[1].cut3.product
    assert product_a is not None and product_b is not None
    assert product_a.legal_value_root != product_b.legal_value_root


def test_native_unbound_scope_temporal_fields_rejected() -> None:
    """Native subjects: unbound cut-3 scope/temporal fields refuse."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
        compute_finland_body_fragment_composition,
    )

    for work_id in ("2023/127", "2024/716"):
        bss, payload, revision_id = _bss_and_bytes_for_work(work_id)
        request, genesis = _genesis_for_produced_bss(bss, payload, revision_id)
        composition = compute_finland_body_fragment_composition(
            request, observation_genesis=genesis
        )
        assert check_finland_body_fragment_composition(request, composition) == ()
        assert composition.cut3.product is not None
        product = replace(
            composition.cut3.product,
            claimed_scope="full_work",
            contribution_keys=(),
            unresolved_temporal_applicability=False,
        )
        hostile = replace(
            composition, cut3=replace(composition.cut3, product=product)
        )
        violations = check_finland_body_fragment_composition(request, hostile)
        assert (
            FragmentCompositionCheckViolation.CONTRIBUTION_PRODUCT_MISMATCH
            in violations
        )
        assert hostile.account.checked_fragment_reference is None


def test_native_unevidenced_empty_temporal_claim_rejected() -> None:
    """Native dangling unevidenced empty/N/A temporal claims must refuse."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        FragmentTemporalClaimKind,
        check_finland_body_fragment_composition,
        compute_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        fragment_temporal_claim_root_for,
    )

    for work_id in ("2023/127", "2024/716"):
        bss, payload, revision_id = _bss_and_bytes_for_work(work_id)
        request, genesis = _genesis_for_produced_bss(bss, payload, revision_id)
        composition = compute_finland_body_fragment_composition(
            request, observation_genesis=genesis
        )
        assert composition.cut4.commitment is not None
        bad_claims = tuple(
            replace(
                row,
                member_id="missing:member",
                claim_kind=FragmentTemporalClaimKind.EVIDENCED_EMPTY_NA,
                evidence_root=None,
                claim_root=fragment_temporal_claim_root_for(
                    member_id="missing:member",
                    claim_kind=FragmentTemporalClaimKind.EVIDENCED_EMPTY_NA,
                    evidence_root=None,
                ),
            )
            for row in composition.cut4.commitment.temporal_claims
        )
        hostile = replace(
            composition,
            cut4=replace(
                composition.cut4,
                commitment=replace(
                    composition.cut4.commitment, temporal_claims=bad_claims
                ),
            ),
        )
        violations = check_finland_body_fragment_composition(request, hostile)
        assert (
            FragmentCompositionCheckViolation.TEMPORAL_EMPTY_UNEVIDENCED in violations
            or FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING in violations
            or FragmentCompositionCheckViolation.CUT4_CHECK_FAILED in violations
        )
        assert hostile.account.checked_fragment_reference is None


def test_native_invented_temporal_evidence_and_crosswalk_rejected() -> None:
    """Native: invented evidence hashes and unbound crosswalks refuse at join."""
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        FragmentTemporalClaimKind,
        check_finland_body_fragment_composition,
        compute_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        enactment_genesis_programme_exact_root_for,
        fragment_programme_crosswalk_root_for,
        fragment_temporal_claim_root_for,
    )

    def _reseal(commitment):
        return replace(
            commitment,
            enactment_genesis_programme_exact_root=enactment_genesis_programme_exact_root_for(
                programme_profile_id=commitment.programme_profile_id,
                member_roots=tuple(row.member_root for row in commitment.members),
                crosswalk_roots=tuple(
                    row.crosswalk_root for row in commitment.crosswalk
                ),
                temporal_claim_roots=tuple(
                    row.claim_root for row in commitment.temporal_claims
                ),
                grouping_dependency_disposition=(
                    commitment.grouping_dependency_disposition
                ),
                grouping_dependency_evidence_root=(
                    commitment.grouping_dependency_evidence_root
                ),
                genesis_contribution_legal_value_root=(
                    commitment.genesis_contribution_legal_value_root
                ),
                genesis_contribution_binding_root=(
                    commitment.genesis_contribution_binding_root
                ),
                cut3_check_result_root=commitment.cut3_check_result_root,
                bss_claim_root=commitment.bss_claim_root,
                bss_source_set_root=commitment.bss_source_set_root,
                observation_account_root=commitment.observation_account_root,
            ),
        )

    for work_id in ("2023/127", "2024/716"):
        bss, payload, revision_id = _bss_and_bytes_for_work(work_id)
        request, genesis = _genesis_for_produced_bss(bss, payload, revision_id)
        composition = compute_finland_body_fragment_composition(
            request, observation_genesis=genesis
        )
        assert composition.cut4.commitment is not None
        commitment = composition.cut4.commitment

        invented = tuple(
            replace(
                row,
                claim_kind=FragmentTemporalClaimKind.EVIDENCED_EMPTY_NA,
                evidence_root="ab" * 32,
                claim_root=fragment_temporal_claim_root_for(
                    member_id=row.member_id,
                    claim_kind=FragmentTemporalClaimKind.EVIDENCED_EMPTY_NA,
                    evidence_root="ab" * 32,
                ),
            )
            for row in commitment.temporal_claims
        )
        invented_hostile = replace(
            composition,
            cut4=replace(
                composition.cut4,
                commitment=_reseal(replace(commitment, temporal_claims=invented)),
            ),
        )
        invented_v = check_finland_body_fragment_composition(
            request, invented_hostile
        )
        assert (
            FragmentCompositionCheckViolation.EVIDENCE_ROOT_MISMATCH in invented_v
            or FragmentCompositionCheckViolation.CUT4_CHECK_FAILED in invented_v
        )

        foreign_row = replace(
            commitment.crosswalk[0],
            source_section_occurrence_id="missing:source",
            contribution_key="missing:contribution",
            crosswalk_root=fragment_programme_crosswalk_root_for(
                source_section_occurrence_id="missing:source",
                member_id=commitment.crosswalk[0].member_id,
                contribution_key="missing:contribution",
            ),
        )
        foreign_hostile = replace(
            composition,
            cut4=replace(
                composition.cut4,
                commitment=_reseal(
                    replace(
                        commitment,
                        crosswalk=(foreign_row, *commitment.crosswalk[1:]),
                    )
                ),
            ),
        )
        foreign_v = check_finland_body_fragment_composition(request, foreign_hostile)
        assert (
            FragmentCompositionCheckViolation.PROGRAMME_CROSSWALK in foreign_v
            or FragmentCompositionCheckViolation.CUT4_CHECK_FAILED in foreign_v
        )
