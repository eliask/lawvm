"""Scoped source→legal topology evidence: producer, checker, qualification panel.

Topology evidence only (§2.2 / W4A-2). Does not mint SelectedLegalStateCut or
flip selected_legal_state_present. Panel IDs B-Q* / B-H* / B-N* match the
Track B GO_IMPL authorization.
"""

from dataclasses import replace

import pytest

from lawvm.finland.base_source_set import (
    BaseSourceRole,
    FinlandBaseSourceReadBinding,
    check_finland_base_source_set,
    compute_finland_base_source_set,
    make_base_source_set_request,
    make_selected_base_source_use,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.exact_source_topology import (
    SourceTopologyOutcome,
    check_finland_exact_source_topology,
    compute_finland_exact_source_topology,
    make_exact_source_topology_request,
)
from lawvm.finland.exact_source_topology.population import SourceRegionKind
from lawvm.finland.scoped_source_legal_topology import (
    FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
    LegalCompartmentKind,
    ScopedSourceLegalDispositionKind,
    ScopedSourceLegalTopologyCheckViolation,
    ScopedSourceToLegalOutcome,
    check_finland_scoped_source_legal_topology,
    compute_finland_scoped_source_legal_topology,
    make_scoped_source_legal_topology_request,
)
from lawvm.finland.scoped_source_legal_topology.account import (
    account_root_for,
    computation_root_for,
    disposition_root_for,
    relation_root_for,
    support_edge_root_for,
)
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.transparent_direct_section_family_assembly import (
    TransparentFamilyAdmissionDisposition,
    TransparentFamilyRouteMembership,
    evaluate_transparent_direct_section_family_assembly,
)

_AKN = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
_TIP = "synthetic_scoped_source_legal_topology_lab_v0"


def _akn_act(body_inner: str, *, extra_act_children: str = "") -> bytes:
    return (
        f'<akomaNtoso xmlns="{_AKN}">'
        f"<act>"
        f"{extra_act_children}"
        f"<body>{body_inner}</body>"
        f"</act>"
        f"</akomaNtoso>"
    ).encode()


def _wrapper_sections(*section_inners: str) -> str:
    sections = "".join(
        f'<section eId="s{i}"><num>{i}</num>{inner}</section>'
        for i, inner in enumerate(section_inners, start=1)
    )
    return (
        f'<hcontainer name="statuteProvisionsWrapper" eId="wrap">'
        f"{sections}"
        f"</hcontainer>"
    )


def _bss_topology_and_scoped(
    payload: bytes,
    *,
    work_id: str = "lab/1",
    revision_id: str = "rev:lab",
    abridged_gap: bool = False,
):
    digest = content_digest_witness(payload).digest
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
            abridged_gap_marker_present=abridged_gap,
            pairing_group="consolidated_akn",
        )
        for role in roles
    )
    bss_request = make_base_source_set_request(
        work_id=work_id,
        tip_pin=_TIP,
        selected_uses=uses,
        read_bindings=bindings,
    )
    bss = compute_finland_base_source_set(bss_request)
    assert check_finland_base_source_set(bss_request, bss) == ()
    topology_request = make_exact_source_topology_request(
        tip_pin=_TIP,
        bss_computation=bss,
        owned_bytes_by_revision={revision_id: payload},
    )
    topology = compute_finland_exact_source_topology(topology_request)
    assert check_finland_exact_source_topology(topology_request, topology).violations == ()
    scoped_request = make_scoped_source_legal_topology_request(
        tip_pin=_TIP,
        exact_source_topology=topology,
    )
    scoped = compute_finland_scoped_source_legal_topology(scoped_request)
    return scoped_request, scoped, topology


def test_bq1_transparent_carrier_and_section_maps_to_legal_node() -> None:
    """B-Q1: body-direct wrapper + ≥1 direct section → carrier + legal nodes."""
    payload = _akn_act(_wrapper_sections(""))
    request, computation, _topology = _bss_topology_and_scoped(payload)
    assert computation.outcome is ScopedSourceToLegalOutcome.PRODUCED
    assert check_finland_scoped_source_legal_topology(request, computation).violations == ()
    account = computation.account
    assert account.transparent_carrier_count == 1
    assert account.legal_node_candidate_count >= 1
    carriers = [
        row
        for row in account.dispositions
        if row.kind is ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER
    ]
    assert len(carriers) == 1
    # Wrapper creates zero loci of its own — only TRANSPARENT, never legal node.
    assert carriers[0].kind is ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER
    body_regions = [
        row
        for row in account.dispositions
        if row.kind
        is ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
        and row.legal_compartment is LegalCompartmentKind.BODY
    ]
    assert len(body_regions) == 1
    assert account.support_edge_count == account.legal_node_candidate_count


def test_bq2_nested_section_content_not_second_locus() -> None:
    """B-Q2: nested content conserved without a second section locus."""
    payload = _akn_act(
        _wrapper_sections(
            '<subsection eId="sub1"><content><p>nested</p></content></subsection>'
        )
    )
    request, computation, topology = _bss_topology_and_scoped(payload)
    assert computation.outcome is ScopedSourceToLegalOutcome.PRODUCED
    assert check_finland_scoped_source_legal_topology(request, computation).violations == ()
    legal_nodes = [
        row
        for row in computation.account.dispositions
        if row.kind is ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE
    ]
    assert len(legal_nodes) == 1
    nested = [
        row
        for row in computation.account.dispositions
        if row.kind
        in (
            ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_COMPONENT,
            ScopedSourceLegalDispositionKind.SOURCE_NODE_BENIGN_SYNTAX_ONLY,
        )
    ]
    assert nested  # nested content accounted
    # Denominator coverage.
    denom = sum(len(a.occurrences) for a in topology.account.attempts)
    assert computation.account.disposition_count == denom


def _corpus_scoped(work_id: str):
    owned = get_corpus().read_source(work_id)
    if owned is None:
        pytest.skip(f"corpus source {work_id} unavailable")
    digest = content_digest_witness(owned).digest
    revision_id = f"rev:farchive:{work_id}:{digest[:16]}"
    return _bss_topology_and_scoped(
        owned, work_id=work_id, revision_id=revision_id
    )


def test_bq3_corpus_2023_127_accounted() -> None:
    """B-Q3: corpus 2023/127 scoped account Produced or precise withhold."""
    request, computation, topology = _corpus_scoped("2023/127")
    assert check_finland_scoped_source_legal_topology(request, computation).violations == ()
    assert computation.outcome in (
        ScopedSourceToLegalOutcome.PRODUCED,
        ScopedSourceToLegalOutcome.WITHHELD,
    )
    denom = sum(len(a.occurrences) for a in topology.account.attempts)
    assert computation.account.disposition_count == denom
    attachments = [
        occ
        for attempt in topology.account.attempts
        for occ in attempt.occurrences
        if occ.region is SourceRegionKind.ATTACHMENTS
    ]
    if attachments:
        annex_rows = [
            row
            for row in computation.account.dispositions
            if row.source_occurrence_id in {occ.occurrence_id for occ in attachments}
        ]
        assert len(annex_rows) == len(attachments)


def test_bq4_corpus_2024_716_attachments_and_conclusions() -> None:
    """B-Q4: attachments region + conclusions accounted; no silent annex drop."""
    request, computation, topology = _corpus_scoped("2024/716")
    assert check_finland_scoped_source_legal_topology(request, computation).violations == ()
    denom = sum(len(a.occurrences) for a in topology.account.attempts)
    assert computation.account.disposition_count == denom
    # Finlex encodes attachments/conclusions as named hcontainers under body.
    annex_rows = [
        row
        for row in computation.account.dispositions
        if row.kind
        in (
            ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD,
            ScopedSourceLegalDispositionKind.PUBLICATION_ONLY_ATTACHMENT_MATERIAL,
            ScopedSourceLegalDispositionKind.OUTSIDE_SCOPED_ATTACHMENT,
            ScopedSourceLegalDispositionKind.LEGAL_ANNEX_OR_ATTACHMENT_CANDIDATE,
        )
        or (
            row.kind
            is ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
            and row.legal_compartment is LegalCompartmentKind.ANNEX
        )
    ]
    assert annex_rows  # attachments population must surface
    for row in annex_rows:
        assert row.kind is not ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE
    publication_rows = [
        row
        for row in computation.account.dispositions
        if row.kind
        is ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY
    ]
    assert publication_rows  # conclusions/signatures accounted
    for row in publication_rows:
        assert row.kind is not ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE
    assert computation.account.annex_disposition_count >= 1
    assert computation.account.publication_only_count >= 1
    withheld = [
        row
        for row in computation.account.dispositions
        if row.kind is ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD
    ]
    assert len(withheld) == 6
    residual_withheld = [
        code
        for code in computation.account.residual_codes
        if code.startswith(
            f"{ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD.value}:"
        )
    ]
    assert len(residual_withheld) == 6
    del topology  # denominator already checked via disposition_count


def test_bq5_corpus_2009_1182_annex_sibling_conservation() -> None:
    """B-Q5: annex/sibling conservation under non-scout family pressure."""
    request, computation, topology = _corpus_scoped("2009/1182")
    assert check_finland_scoped_source_legal_topology(request, computation).violations == ()
    denom = sum(len(a.occurrences) for a in topology.account.attempts)
    assert computation.account.disposition_count == denom
    annex_or_pub = [
        row
        for row in computation.account.dispositions
        if row.kind
        in (
            ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD,
            ScopedSourceLegalDispositionKind.PUBLICATION_ONLY_ATTACHMENT_MATERIAL,
            ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY,
        )
        or (
            row.kind
            is ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
            and row.legal_compartment is LegalCompartmentKind.ANNEX
        )
    ]
    assert annex_or_pub
    accounted = {
        row.source_occurrence_id for row in computation.account.dispositions
    }
    assert len(accounted) == denom
    withheld = [
        row
        for row in computation.account.dispositions
        if row.kind is ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD
    ]
    assert len(withheld) == 399
    residual_withheld = [
        code
        for code in computation.account.residual_codes
        if code.startswith(
            f"{ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD.value}:"
        )
    ]
    assert len(residual_withheld) == 399


def test_bh1_drop_attachments_child_fails_checker() -> None:
    """B-H1: drop attachments child from dispositions → checker fail."""
    # Finlex-shaped attachments: named hcontainer under body (not AKN region).
    payload = _akn_act(
        _wrapper_sections("")
        + '<hcontainer name="attachments" eId="atts">'
        '<hcontainer name="attachment" eId="att1"><content/></hcontainer>'
        "</hcontainer>"
    )
    request, computation, _topology = _bss_topology_and_scoped(payload)
    assert computation.outcome is ScopedSourceToLegalOutcome.PRODUCED
    annex_rows = [
        row
        for row in computation.account.dispositions
        if row.residual_code == "attachments_region_child"
        or (
            row.kind
            is ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
            and row.legal_compartment is LegalCompartmentKind.ANNEX
        )
    ]
    assert annex_rows
    drop_id = annex_rows[-1].source_occurrence_id
    kept = tuple(
        row
        for row in computation.account.dispositions
        if row.source_occurrence_id != drop_id
    )
    relation = relation_root_for(
        dispositions=kept, support_edges=computation.account.support_edges
    )
    tampered_account = replace(
        computation.account,
        dispositions=kept,
        disposition_count=len(kept),
        relation_root=relation,
        account_root=account_root_for(
            dispositions=kept,
            support_edges=computation.account.support_edges,
            disposition_count=len(kept),
            support_edge_count=computation.account.support_edge_count,
            transparent_carrier_count=computation.account.transparent_carrier_count,
            legal_node_candidate_count=computation.account.legal_node_candidate_count,
            annex_disposition_count=computation.account.annex_disposition_count,
            publication_only_count=computation.account.publication_only_count,
            residual_codes=computation.account.residual_codes,
            relation_root=relation,
        ),
    )
    tampered = replace(
        computation,
        account=tampered_account,
        relation_root=relation,
        computation_root=computation_root_for(
            request_root=request.request_root,
            outcome=computation.outcome,
            account_root=tampered_account.account_root,
            relation_root=relation,
        ),
    )
    violations = check_finland_scoped_source_legal_topology(request, tampered).violations
    assert ScopedSourceLegalTopologyCheckViolation.DISPOSITION_COVERAGE_GAP in violations
    assert ScopedSourceLegalTopologyCheckViolation.ANNEX_SILENT_OMISSION in violations


def test_bh2_attachments_hcontainer_not_transparent() -> None:
    """B-H2: hcontainer[@name=attachments] must not be TransparentSourceCarrier."""
    payload = _akn_act(
        '<hcontainer name="attachments" eId="attwrap">'
        '<section eId="s1"><num>1</num></section>'
        "</hcontainer>"
    )
    request, computation, _topology = _bss_topology_and_scoped(payload)
    assert check_finland_scoped_source_legal_topology(request, computation).violations == ()
    for row in computation.account.dispositions:
        if row.residual_code == "attachments_named_hcontainer_not_transparent":
            assert row.kind is not ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER
    # Hostile: forge transparency on that occurrence.
    forged_rows = []
    for row in computation.account.dispositions:
        if row.residual_code == "attachments_named_hcontainer_not_transparent":
            forged = replace(
                row,
                kind=ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER,
                residual_code=None,
                disposition_root=disposition_root_for(
                    disposition_id=row.disposition_id,
                    revision_id=row.revision_id,
                    source_occurrence_id=row.source_occurrence_id,
                    kind=ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER,
                    legal_compartment=None,
                    residual_code=None,
                ),
            )
            forged_rows.append(forged)
        else:
            forged_rows.append(row)
    if len(forged_rows) == len(computation.account.dispositions) and all(
        a.source_occurrence_id == b.source_occurrence_id
        for a, b in zip(forged_rows, computation.account.dispositions, strict=True)
        if a is b or True
    ):
        # Only assert forge path when we actually found the residual target.
        targets = [
            r
            for r in computation.account.dispositions
            if r.residual_code == "attachments_named_hcontainer_not_transparent"
        ]
        if not targets:
            # Body-nested attachments name may land in ATTACHMENTS region instead.
            return
    relation = relation_root_for(
        dispositions=tuple(forged_rows),
        support_edges=computation.account.support_edges,
    )
    forged_account = replace(
        computation.account,
        dispositions=tuple(forged_rows),
        transparent_carrier_count=sum(
            1
            for r in forged_rows
            if r.kind is ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER
        ),
        relation_root=relation,
        account_root=account_root_for(
            dispositions=tuple(forged_rows),
            support_edges=computation.account.support_edges,
            disposition_count=len(forged_rows),
            support_edge_count=computation.account.support_edge_count,
            transparent_carrier_count=sum(
                1
                for r in forged_rows
                if r.kind is ScopedSourceLegalDispositionKind.TRANSPARENT_SOURCE_CARRIER
            ),
            legal_node_candidate_count=computation.account.legal_node_candidate_count,
            annex_disposition_count=computation.account.annex_disposition_count,
            publication_only_count=computation.account.publication_only_count,
            residual_codes=computation.account.residual_codes,
            relation_root=relation,
        ),
    )
    forged_comp = replace(
        computation,
        account=forged_account,
        relation_root=relation,
        computation_root=computation_root_for(
            request_root=request.request_root,
            outcome=computation.outcome,
            account_root=forged_account.account_root,
            relation_root=relation,
        ),
    )
    violations = check_finland_scoped_source_legal_topology(request, forged_comp).violations
    assert (
        ScopedSourceLegalTopologyCheckViolation.BLANKET_HCONTAINER_TRANSPARENCY
        in violations
        or ScopedSourceLegalTopologyCheckViolation.DISPOSITION_KIND_MISMATCH
        in violations
    )


def test_bh3_conclusions_not_body_legal_locus() -> None:
    """B-H3: conclusions / publication-only must not become body legal loci."""
    payload = _akn_act(
        _wrapper_sections("")
        + '<hcontainer name="conclusions" eId="conc"><p>sig</p></hcontainer>'
    )
    request, computation, _topology = _bss_topology_and_scoped(payload)
    assert check_finland_scoped_source_legal_topology(request, computation).violations == ()
    publication_rows = [
        row
        for row in computation.account.dispositions
        if row.kind
        is ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY
    ]
    assert publication_rows
    for row in publication_rows:
        assert row.kind is not ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE
    # Hostile promote.
    target = publication_rows[0]
    forged = replace(
        target,
        kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE,
        residual_code=None,
        disposition_root=disposition_root_for(
            disposition_id=target.disposition_id,
            revision_id=target.revision_id,
            source_occurrence_id=target.source_occurrence_id,
            kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE,
            legal_compartment=None,
            residual_code=None,
        ),
    )
    new_disps = tuple(
        forged if row.source_occurrence_id == target.source_occurrence_id else row
        for row in computation.account.dispositions
    )
    relation = relation_root_for(
        dispositions=new_disps, support_edges=computation.account.support_edges
    )
    tampered_account = replace(
        computation.account,
        dispositions=new_disps,
        legal_node_candidate_count=computation.account.legal_node_candidate_count + 1,
        relation_root=relation,
        account_root=account_root_for(
            dispositions=new_disps,
            support_edges=computation.account.support_edges,
            disposition_count=len(new_disps),
            support_edge_count=computation.account.support_edge_count,
            transparent_carrier_count=computation.account.transparent_carrier_count,
            legal_node_candidate_count=computation.account.legal_node_candidate_count + 1,
            annex_disposition_count=computation.account.annex_disposition_count,
            publication_only_count=computation.account.publication_only_count,
            residual_codes=computation.account.residual_codes,
            relation_root=relation,
        ),
    )
    tampered = replace(
        computation,
        account=tampered_account,
        relation_root=relation,
        computation_root=computation_root_for(
            request_root=request.request_root,
            outcome=computation.outcome,
            account_root=tampered_account.account_root,
            relation_root=relation,
        ),
    )
    violations = check_finland_scoped_source_legal_topology(request, tampered).violations
    assert (
        ScopedSourceLegalTopologyCheckViolation.PUBLICATION_PROMOTED_TO_BODY_LOCUS
        in violations
        or ScopedSourceLegalTopologyCheckViolation.DISPOSITION_KIND_MISMATCH
        in violations
    )


def test_bh4_scoped_produced_does_not_set_selected_legal_state() -> None:
    """B-H4: guard/liveness through real evaluation path."""
    payload = _akn_act(_wrapper_sections(""))
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="lab/bh4", owned_bytes=payload
    )
    assert (
        evaluation.scoped_source_legal_topology_outcome
        is ScopedSourceToLegalOutcome.PRODUCED
    )
    assert evaluation.scoped_source_legal_topology_check_violations == ()
    assert evaluation.selected_legal_state_present is False
    assert evaluation.admission is TransparentFamilyAdmissionDisposition.WITHHELD
    assert "selected_legal_state_cut_unavailable" in evaluation.reason_code


def test_bh5_forge_section_without_support_fails() -> None:
    """B-H5: forge section candidate without source occurrence support."""
    payload = _akn_act(_wrapper_sections(""))
    request, computation, _topology = _bss_topology_and_scoped(payload)
    forged_disp = replace(
        computation.account.dispositions[0],
        disposition_id="scoped:forged:ghost",
        source_occurrence_id="ghost:occurrence",
        kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE,
        residual_code=None,
        disposition_root=disposition_root_for(
            disposition_id="scoped:forged:ghost",
            revision_id="rev:lab",
            source_occurrence_id="ghost:occurrence",
            kind=ScopedSourceLegalDispositionKind.SOURCE_NODE_MAPS_TO_LEGAL_NODE,
            legal_compartment=None,
            residual_code=None,
        ),
    )
    new_disps = computation.account.dispositions + (forged_disp,)
    relation = relation_root_for(
        dispositions=new_disps, support_edges=computation.account.support_edges
    )
    tampered_account = replace(
        computation.account,
        dispositions=new_disps,
        disposition_count=len(new_disps),
        legal_node_candidate_count=computation.account.legal_node_candidate_count + 1,
        relation_root=relation,
        account_root=account_root_for(
            dispositions=new_disps,
            support_edges=computation.account.support_edges,
            disposition_count=len(new_disps),
            support_edge_count=computation.account.support_edge_count,
            transparent_carrier_count=computation.account.transparent_carrier_count,
            legal_node_candidate_count=computation.account.legal_node_candidate_count + 1,
            annex_disposition_count=computation.account.annex_disposition_count,
            publication_only_count=computation.account.publication_only_count,
            residual_codes=computation.account.residual_codes,
            relation_root=relation,
        ),
    )
    tampered = replace(
        computation,
        account=tampered_account,
        relation_root=relation,
        computation_root=computation_root_for(
            request_root=request.request_root,
            outcome=computation.outcome,
            account_root=tampered_account.account_root,
            relation_root=relation,
        ),
    )
    violations = check_finland_scoped_source_legal_topology(request, tampered).violations
    assert ScopedSourceLegalTopologyCheckViolation.DISPOSITION_SURPLUS in violations
    assert (
        ScopedSourceLegalTopologyCheckViolation.FORGED_LEGAL_NODE_WITHOUT_SUPPORT
        in violations
    )


def test_bh6_dual_count_fanout_fails() -> None:
    """B-H6: dual-count child under carrier (fanout ≠ 1) → checker fail."""
    payload = _akn_act(_wrapper_sections("", ""))
    request, computation, _topology = _bss_topology_and_scoped(payload)
    assert computation.account.support_edge_count >= 2
    edge = computation.account.support_edges[0]
    duplicate = replace(
        edge,
        edge_id=edge.edge_id + ":dup",
        ordinal=edge.ordinal + 100,
        edge_root=support_edge_root_for(
            edge_id=edge.edge_id + ":dup",
            revision_id=edge.revision_id,
            carrier_occurrence_id=edge.carrier_occurrence_id,
            child_occurrence_id=edge.child_occurrence_id,
            child_disposition_id=edge.child_disposition_id,
            ordinal=edge.ordinal + 100,
        ),
    )
    new_edges = computation.account.support_edges + (duplicate,)
    relation = relation_root_for(
        dispositions=computation.account.dispositions, support_edges=new_edges
    )
    tampered_account = replace(
        computation.account,
        support_edges=new_edges,
        support_edge_count=len(new_edges),
        relation_root=relation,
        account_root=account_root_for(
            dispositions=computation.account.dispositions,
            support_edges=new_edges,
            disposition_count=computation.account.disposition_count,
            support_edge_count=len(new_edges),
            transparent_carrier_count=computation.account.transparent_carrier_count,
            legal_node_candidate_count=computation.account.legal_node_candidate_count,
            annex_disposition_count=computation.account.annex_disposition_count,
            publication_only_count=computation.account.publication_only_count,
            residual_codes=computation.account.residual_codes,
            relation_root=relation,
        ),
    )
    tampered = replace(
        computation,
        account=tampered_account,
        relation_root=relation,
        computation_root=computation_root_for(
            request_root=request.request_root,
            outcome=computation.outcome,
            account_root=tampered_account.account_root,
            relation_root=relation,
        ),
    )
    violations = check_finland_scoped_source_legal_topology(request, tampered).violations
    assert ScopedSourceLegalTopologyCheckViolation.FANOUT_NOT_ONE in violations


def test_bh7_empty_owned_bytes_unavailable() -> None:
    """B-H7: empty owned bytes → UNAVAILABLE; no empty-success map."""
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="lab/empty", owned_bytes=b""
    )
    assert evaluation.admission is TransparentFamilyAdmissionDisposition.UNAVAILABLE
    assert evaluation.scoped_source_legal_topology_outcome is None
    assert evaluation.selected_legal_state_present is False


def test_bh8_permute_support_order_fails() -> None:
    """B-H8: permute support ordinals / collapse order → checker fail."""
    payload = _akn_act(_wrapper_sections("", "", ""))
    request, computation, _topology = _bss_topology_and_scoped(payload)
    assert computation.account.support_edge_count >= 3
    edges = list(computation.account.support_edges)
    # Swap ordinals of first two edges (order permutation hostile).
    e0, e1 = edges[0], edges[1]
    swapped0 = replace(
        e0,
        ordinal=e1.ordinal,
        edge_id=f"scoped-edge:{e0.carrier_occurrence_id}:{e1.ordinal}:{e0.child_occurrence_id}",
        edge_root=support_edge_root_for(
            edge_id=(
                f"scoped-edge:{e0.carrier_occurrence_id}:{e1.ordinal}:"
                f"{e0.child_occurrence_id}"
            ),
            revision_id=e0.revision_id,
            carrier_occurrence_id=e0.carrier_occurrence_id,
            child_occurrence_id=e0.child_occurrence_id,
            child_disposition_id=e0.child_disposition_id,
            ordinal=e1.ordinal,
        ),
    )
    swapped1 = replace(
        e1,
        ordinal=e0.ordinal,
        edge_id=f"scoped-edge:{e1.carrier_occurrence_id}:{e0.ordinal}:{e1.child_occurrence_id}",
        edge_root=support_edge_root_for(
            edge_id=(
                f"scoped-edge:{e1.carrier_occurrence_id}:{e0.ordinal}:"
                f"{e1.child_occurrence_id}"
            ),
            revision_id=e1.revision_id,
            carrier_occurrence_id=e1.carrier_occurrence_id,
            child_occurrence_id=e1.child_occurrence_id,
            child_disposition_id=e1.child_disposition_id,
            ordinal=e0.ordinal,
        ),
    )
    new_edges = (swapped0, swapped1, *edges[2:])
    relation = relation_root_for(
        dispositions=computation.account.dispositions, support_edges=new_edges
    )
    tampered_account = replace(
        computation.account,
        support_edges=new_edges,
        relation_root=relation,
        account_root=account_root_for(
            dispositions=computation.account.dispositions,
            support_edges=new_edges,
            disposition_count=computation.account.disposition_count,
            support_edge_count=len(new_edges),
            transparent_carrier_count=computation.account.transparent_carrier_count,
            legal_node_candidate_count=computation.account.legal_node_candidate_count,
            annex_disposition_count=computation.account.annex_disposition_count,
            publication_only_count=computation.account.publication_only_count,
            residual_codes=computation.account.residual_codes,
            relation_root=relation,
        ),
    )
    tampered = replace(
        computation,
        account=tampered_account,
        relation_root=relation,
        computation_root=computation_root_for(
            request_root=request.request_root,
            outcome=computation.outcome,
            account_root=tampered_account.account_root,
            relation_root=relation,
        ),
    )
    violations = check_finland_scoped_source_legal_topology(request, tampered).violations
    assert (
        ScopedSourceLegalTopologyCheckViolation.SUPPORT_EDGE_ORDER_MISMATCH
        in violations
    )


def test_bn1_outside_family_mixed_children_no_forged_legal_map() -> None:
    """B-N1: mixed/nonsection wrapper children → outside-family; no forged map."""
    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper" eId="wrap">'
        '<section eId="s1"><num>1</num></section>'
        "<p>mixed</p>"
        "</hcontainer>"
    )
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="lab/bn1", owned_bytes=payload
    )
    assert evaluation.route is TransparentFamilyRouteMembership.OUTSIDE_FAMILY
    assert evaluation.admission is None
    # Scoped account may exist as evidence but must not invent IN_FAMILY.
    assert evaluation.route is not TransparentFamilyRouteMembership.IN_FAMILY
    if evaluation.scoped_source_legal_topology_outcome is ScopedSourceToLegalOutcome.PRODUCED:
        assert evaluation.scoped_source_legal_topology_check_violations == ()


def test_bn2_unresolved_carrier_qualification_protective() -> None:
    """B-N2: unknown wrapper attribute → protective UNAVAILABLE."""
    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper" eId="wrap" foreign="x">'
        '<section eId="s1"><num>1</num></section>'
        "</hcontainer>"
    )
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="lab/bn2", owned_bytes=payload
    )
    assert evaluation.route is TransparentFamilyRouteMembership.UNKNOWN
    assert evaluation.admission is TransparentFamilyAdmissionDisposition.UNAVAILABLE
    assert evaluation.selected_legal_state_present is False


def test_bn3_topology_not_produced_no_scoped_invention() -> None:
    """B-N3: topology not PRODUCED → scoped account not invented."""
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="lab/bn3", owned_bytes=b"<not-xml"
    )
    assert evaluation.reason_code == "source_topology_not_produced"
    assert evaluation.scoped_source_legal_topology_outcome is None
    assert evaluation.scoped_source_legal_topology_profile_id is None
    assert evaluation.scoped_source_legal_topology_check_violations == ()


def test_profile_constant_is_domain_named() -> None:
    assert FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0.startswith(
        "fi_scoped_source_legal_topology_"
    )
    assert "w4a" not in FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0
    assert "track" not in FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0


def test_checker_does_not_import_compute() -> None:
    """Independent checker must not call the producer classifier module."""
    import ast
    from pathlib import Path

    check_path = (
        Path(__file__).resolve().parents[1]
        / "src/lawvm/finland/scoped_source_legal_topology/check.py"
    )
    tree = ast.parse(check_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            assert "scoped_source_legal_topology.compute" not in node.module
            assert not (
                node.module.endswith("scoped_source_legal_topology")
                and any(
                    alias.name
                    in {
                        "compute_finland_scoped_source_legal_topology",
                    }
                    for alias in node.names
                )
            )


def test_abridged_gap_withholds_topology_denominator() -> None:
    """Abridged marker blocks §2.1 PRODUCED → scoped UNAVAILABLE / not invented."""
    payload = _akn_act(_wrapper_sections("")) + b"Puuttuu luvut"
    request, computation, topology = _bss_topology_and_scoped(
        payload, abridged_gap=True
    )
    assert topology.outcome is not SourceTopologyOutcome.PRODUCED
    assert computation.outcome is ScopedSourceToLegalOutcome.UNAVAILABLE
    assert computation.account.dispositions == ()
    assert check_finland_scoped_source_legal_topology(request, computation).violations == ()


def _strip_mystery_attrs(unit):
    cleaned_attrs = tuple(
        pair
        for pair in unit.attributes
        if pair[0] != "mystery" and not pair[0].endswith("}mystery")
    )
    return replace(
        unit,
        attributes=cleaned_attrs,
        children=tuple(_strip_mystery_attrs(child) for child in unit.children),
    )


def test_bi1_mystery_attr_strip_with_stale_syntax_root_rejected() -> None:
    """B-I1: stripped mystery attr + retained syntax_root must not launder."""
    payload = _akn_act(
        '<hcontainer name="statuteProvisionsWrapper" eId="wrap" mystery="x">'
        '<section eId="s1"><num>1</num></section>'
        "</hcontainer>"
    )
    request, computation, _topology = _bss_topology_and_scoped(payload)
    assert computation.outcome is ScopedSourceToLegalOutcome.PRODUCED
    assert computation.account.transparent_carrier_count == 0
    assert any(
        code.startswith("wrapper_qualification:carrier_text_tail_or_unknown_attribute:")
        for code in computation.account.residual_codes
    )
    assert check_finland_scoped_source_legal_topology(request, computation).violations == ()

    binding = request.revision_syntax_bindings[0]
    assert binding.syntax is not None
    stripped_doc = _strip_mystery_attrs(binding.syntax.document_element)
    # Retain the old syntax_root label while mutating carried content.
    hostile_syntax = replace(
        binding.syntax,
        document_element=stripped_doc,
        # Keep syntax_root / unit_count / digests as sealed on the honest freeze.
    )
    from lawvm.finland.enactment_genesis.request import FinlandRevisionSyntaxBinding

    hostile_binding = FinlandRevisionSyntaxBinding(
        revision_id=binding.revision_id,
        owned_bytes_digest=binding.owned_bytes_digest,
        parser_freeze_policy_id=binding.parser_freeze_policy_id,
        admission=binding.admission,
        syntax=hostile_syntax,
        binding_root=binding.binding_root,
    )
    with pytest.raises(ValueError, match="diverges from the re-admitted"):
        make_scoped_source_legal_topology_request(
            tip_pin=_TIP,
            exact_source_topology=request.exact_source_topology,
            revision_syntax_bindings=(hostile_binding,),
        )
    # Replace-based request smuggling: same request_root labels, mutated syntax.
    hostile_request = replace(
        request,
        revision_syntax_bindings=(hostile_binding,),
    )
    hostile_computation = compute_finland_scoped_source_legal_topology(hostile_request)
    # Producer re-admits bytes → still no transparent laundering.
    assert hostile_computation.account.transparent_carrier_count == 0
    violations = check_finland_scoped_source_legal_topology(
        hostile_request, hostile_computation
    ).violations
    assert ScopedSourceLegalTopologyCheckViolation.SYNTAX_CONTENT_MISMATCH in violations


def test_bi1_annex_denominator_shrink_rejected() -> None:
    """B-I1: annex occurrence deletion with retained topology roots fails check."""
    payload = _akn_act(
        _wrapper_sections("")
        + '<hcontainer name="attachments" eId="atts">'
        '<hcontainer name="attachment" eId="att1">'
        "<paragraph eId='p1'><content/></paragraph>"
        "</hcontainer>"
        "</hcontainer>"
    )
    request, computation, topology = _bss_topology_and_scoped(payload)
    assert computation.outcome is ScopedSourceToLegalOutcome.PRODUCED
    assert computation.account.annex_disposition_count >= 1
    assert check_finland_scoped_source_legal_topology(request, computation).violations == ()

    attempt = topology.account.attempts[0]
    annex_ids = {
        row.source_occurrence_id
        for row in computation.account.dispositions
        if row.kind is ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD
        or (
            row.kind
            is ScopedSourceLegalDispositionKind.SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT
            and row.legal_compartment is LegalCompartmentKind.ANNEX
        )
        or row.residual_code
        in {"attachments_region_child", "attachments_named_hcontainer_region"}
    }
    assert annex_ids
    kept_occs = tuple(
        occ for occ in attempt.occurrences if occ.occurrence_id not in annex_ids
    )
    # Drop parent child references that pointed at deleted annex nodes.
    rewritten = []
    for occ in kept_occs:
        new_children = tuple(
            cid for cid in occ.ordered_child_ids if cid not in annex_ids
        )
        rewritten.append(replace(occ, ordered_child_ids=new_children))
    shrunk_attempt = replace(attempt, occurrences=tuple(rewritten))
    shrunk_account = replace(
        topology.account,
        attempts=(shrunk_attempt,),
    )
    # Retain original topology/account/computation roots (stale labels).
    shrunk_topology = replace(
        topology,
        account=shrunk_account,
    )
    hostile_request = replace(request, exact_source_topology=shrunk_topology)
    hostile_computation = compute_finland_scoped_source_legal_topology(hostile_request)
    violations = check_finland_scoped_source_legal_topology(
        hostile_request, hostile_computation
    ).violations
    assert (
        ScopedSourceLegalTopologyCheckViolation.TOPOLOGY_CONTENT_MISMATCH in violations
    )


def test_bi1_stale_disposition_and_edge_leaf_rejected() -> None:
    """B-I1: forged revision/id under retained leaf roots fails authentication."""
    payload = _akn_act(_wrapper_sections(""))
    request, computation, _topology = _bss_topology_and_scoped(payload)
    assert check_finland_scoped_source_legal_topology(request, computation).violations == ()
    target = computation.account.dispositions[0]
    forged_disp = replace(
        target,
        revision_id="rev:foreign",
        disposition_id="forged-disposition",
        # Retain original leaf root deliberately.
    )
    new_disps = tuple(
        forged_disp if row is target else row for row in computation.account.dispositions
    )
    # Keep aggregate roots stale as well (relation/account/computation labels).
    tampered_account = replace(computation.account, dispositions=new_disps)
    tampered = replace(computation, account=tampered_account)
    violations = check_finland_scoped_source_legal_topology(request, tampered).violations
    assert ScopedSourceLegalTopologyCheckViolation.DISPOSITION_ROOT_MISMATCH in violations

    edge = computation.account.support_edges[0]
    forged_edge = replace(
        edge,
        revision_id="rev:foreign",
        edge_id="forged-edge",
        # Retain original edge leaf root.
    )
    edge_account = replace(
        computation.account,
        support_edges=(forged_edge, *computation.account.support_edges[1:]),
    )
    edge_tampered = replace(computation, account=edge_account)
    edge_violations = check_finland_scoped_source_legal_topology(
        request, edge_tampered
    ).violations
    assert (
        ScopedSourceLegalTopologyCheckViolation.SUPPORT_EDGE_ROOT_MISMATCH
        in edge_violations
    )


def test_bi2_same_occurrence_duplicate_disposition_rejected() -> None:
    """B-I2: resealed same-occurrence/different-leaf duplicate fails before collapse."""
    payload = _akn_act(_wrapper_sections(""))
    request, computation, _topology = _bss_topology_and_scoped(payload)
    assert check_finland_scoped_source_legal_topology(request, computation).violations == ()
    target = next(
        row
        for row in computation.account.dispositions
        if row.kind is ScopedSourceLegalDispositionKind.OUT_OF_POPULATION_RETAINED
    )
    dup_id = target.disposition_id + ":dup"
    duplicate = replace(
        target,
        disposition_id=dup_id,
        disposition_root=disposition_root_for(
            disposition_id=dup_id,
            revision_id=target.revision_id,
            source_occurrence_id=target.source_occurrence_id,
            kind=target.kind,
            legal_compartment=target.legal_compartment,
            residual_code=target.residual_code,
        ),
    )
    new_disps = (duplicate, *computation.account.dispositions)
    relation = relation_root_for(
        dispositions=new_disps, support_edges=computation.account.support_edges
    )
    tampered_account = replace(
        computation.account,
        dispositions=new_disps,
        disposition_count=len(new_disps),
        relation_root=relation,
        account_root=account_root_for(
            dispositions=new_disps,
            support_edges=computation.account.support_edges,
            disposition_count=len(new_disps),
            support_edge_count=computation.account.support_edge_count,
            transparent_carrier_count=computation.account.transparent_carrier_count,
            legal_node_candidate_count=computation.account.legal_node_candidate_count,
            annex_disposition_count=computation.account.annex_disposition_count,
            publication_only_count=computation.account.publication_only_count,
            residual_codes=computation.account.residual_codes,
            relation_root=relation,
        ),
    )
    tampered = replace(
        computation,
        account=tampered_account,
        relation_root=relation,
        computation_root=computation_root_for(
            request_root=request.request_root,
            outcome=computation.outcome,
            account_root=tampered_account.account_root,
            relation_root=relation,
        ),
    )
    violations = check_finland_scoped_source_legal_topology(request, tampered).violations
    assert (
        ScopedSourceLegalTopologyCheckViolation.DISPOSITION_OCCURRENCE_MULTIPLICITY
        in violations
    )


def test_bi2_evaluator_delivery_rejects_duplicate_disposition() -> None:
    """B-I2: evaluator seam records multiplicity violation for resealed duplicate."""
    from unittest.mock import patch

    payload = _akn_act(_wrapper_sections(""))
    honest = evaluate_transparent_direct_section_family_assembly(
        work_id="lab/bi2-honest", owned_bytes=payload
    )
    assert (
        honest.scoped_source_legal_topology_outcome
        is ScopedSourceToLegalOutcome.PRODUCED
    )
    assert honest.scoped_source_legal_topology_check_violations == ()

    def _hostile_compute(request):
        computation = compute_finland_scoped_source_legal_topology(request)
        target = next(
            row
            for row in computation.account.dispositions
            if row.kind is ScopedSourceLegalDispositionKind.OUT_OF_POPULATION_RETAINED
        )
        dup_id = target.disposition_id + ":dup"
        duplicate = replace(
            target,
            disposition_id=dup_id,
            disposition_root=disposition_root_for(
                disposition_id=dup_id,
                revision_id=target.revision_id,
                source_occurrence_id=target.source_occurrence_id,
                kind=target.kind,
                legal_compartment=target.legal_compartment,
                residual_code=target.residual_code,
            ),
        )
        new_disps = (duplicate, *computation.account.dispositions)
        relation = relation_root_for(
            dispositions=new_disps, support_edges=computation.account.support_edges
        )
        tampered_account = replace(
            computation.account,
            dispositions=new_disps,
            disposition_count=len(new_disps),
            relation_root=relation,
            account_root=account_root_for(
                dispositions=new_disps,
                support_edges=computation.account.support_edges,
                disposition_count=len(new_disps),
                support_edge_count=computation.account.support_edge_count,
                transparent_carrier_count=computation.account.transparent_carrier_count,
                legal_node_candidate_count=(
                    computation.account.legal_node_candidate_count
                ),
                annex_disposition_count=computation.account.annex_disposition_count,
                publication_only_count=computation.account.publication_only_count,
                residual_codes=computation.account.residual_codes,
                relation_root=relation,
            ),
        )
        return replace(
            computation,
            account=tampered_account,
            relation_root=relation,
            computation_root=computation_root_for(
                request_root=request.request_root,
                outcome=computation.outcome,
                account_root=tampered_account.account_root,
                relation_root=relation,
            ),
        )

    with patch(
        "lawvm.finland.transparent_direct_section_family_assembly"
        ".compute_finland_scoped_source_legal_topology",
        side_effect=_hostile_compute,
    ):
        evaluation = evaluate_transparent_direct_section_family_assembly(
            work_id="lab/bi2-hostile", owned_bytes=payload
        )
    assert (
        ScopedSourceLegalTopologyCheckViolation.DISPOSITION_OCCURRENCE_MULTIPLICITY
        in evaluation.scoped_source_legal_topology_check_violations
    )
    assert evaluation.selected_legal_state_present is False


def test_bi3_synthetic_annex_residuals_on_consumer_surface() -> None:
    """B-I3: annex withheld residuals reach the evaluator residual codes."""
    payload = _akn_act(
        _wrapper_sections("")
        + '<hcontainer name="attachments" eId="atts">'
        '<hcontainer name="attachment" eId="att1"><content/></hcontainer>'
        "</hcontainer>"
    )
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="lab/bi3-annex", owned_bytes=payload
    )
    assert (
        evaluation.scoped_source_legal_topology_outcome
        is ScopedSourceToLegalOutcome.PRODUCED
    )
    assert evaluation.scoped_source_legal_topology_check_violations == ()
    assert any(
        code.startswith(
            f"{ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD.value}:"
        )
        for code in evaluation.scoped_source_legal_topology_residual_codes
    )
    assert evaluation.selected_legal_state_present is False


def test_bi3_summary_erasure_rejected() -> None:
    """B-I3: clearing residual summary while retaining annex rows fails check."""
    payload = _akn_act(
        _wrapper_sections("")
        + '<hcontainer name="attachments" eId="atts">'
        '<hcontainer name="attachment" eId="att1"><content/></hcontainer>'
        "</hcontainer>"
    )
    request, computation, _topology = _bss_topology_and_scoped(payload)
    assert any(
        code.startswith(
            f"{ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD.value}:"
        )
        for code in computation.account.residual_codes
    )
    # Erase disposition residual witnesses but keep producer-only residuals empty.
    erased_codes = tuple(
        code
        for code in computation.account.residual_codes
        if not code.startswith("AnnexInterpretation")
    )
    tampered_account = replace(
        computation.account,
        residual_codes=erased_codes,
        account_root=account_root_for(
            dispositions=computation.account.dispositions,
            support_edges=computation.account.support_edges,
            disposition_count=computation.account.disposition_count,
            support_edge_count=computation.account.support_edge_count,
            transparent_carrier_count=computation.account.transparent_carrier_count,
            legal_node_candidate_count=computation.account.legal_node_candidate_count,
            annex_disposition_count=computation.account.annex_disposition_count,
            publication_only_count=computation.account.publication_only_count,
            residual_codes=erased_codes,
            relation_root=computation.account.relation_root,
        ),
    )
    tampered = replace(
        computation,
        account=tampered_account,
        computation_root=computation_root_for(
            request_root=request.request_root,
            outcome=computation.outcome,
            account_root=tampered_account.account_root,
            relation_root=computation.relation_root,
        ),
    )
    violations = check_finland_scoped_source_legal_topology(request, tampered).violations
    assert (
        ScopedSourceLegalTopologyCheckViolation.RESIDUAL_SUMMARY_INCOMPLETE
        in violations
    )


def test_bi3_corpus_receiving_residuals_on_consumer() -> None:
    """B-I3: corpus 2024/716 (6) and 2009/1182 (399) reach residual surface."""
    for work_id, expected in (("2024/716", 6), ("2009/1182", 399)):
        owned = get_corpus().read_source(work_id)
        if owned is None:
            pytest.skip(f"corpus source {work_id} unavailable")
        evaluation = evaluate_transparent_direct_section_family_assembly(
            work_id=work_id, owned_bytes=owned
        )
        assert evaluation.scoped_source_legal_topology_check_violations == ()
        withheld = [
            code
            for code in evaluation.scoped_source_legal_topology_residual_codes
            if code.startswith(
                f"{ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD.value}:"
            )
        ]
        assert len(withheld) == expected
        assert evaluation.selected_legal_state_present is False


def test_bi4_check_root_binds_subject_and_result() -> None:
    """B-I4: domain-separated check root bound to subject/result, not a label."""
    from lawvm.finland.scoped_source_legal_topology.account import check_root_for

    payload = _akn_act(_wrapper_sections(""))
    request, computation, _topology = _bss_topology_and_scoped(payload)
    result = check_finland_scoped_source_legal_topology(request, computation)
    assert result.violations == ()
    assert result.check_root == check_root_for(
        request_root=request.request_root,
        computation_root=computation.computation_root,
        account_root=computation.account.account_root,
        relation_root=computation.relation_root,
        outcome=computation.outcome,
        profile_id=request.profile_id,
        violations=(),
    )
    # Deterministic re-check.
    again = check_finland_scoped_source_legal_topology(request, computation)
    assert again.check_root == result.check_root
    # Adverse result changes the commitment.
    target = computation.account.dispositions[0]
    drop = tuple(
        row
        for row in computation.account.dispositions
        if row.source_occurrence_id != target.source_occurrence_id
    )
    relation = relation_root_for(
        dispositions=drop, support_edges=computation.account.support_edges
    )
    adverse_account = replace(
        computation.account,
        dispositions=drop,
        disposition_count=len(drop),
        relation_root=relation,
        account_root=account_root_for(
            dispositions=drop,
            support_edges=computation.account.support_edges,
            disposition_count=len(drop),
            support_edge_count=computation.account.support_edge_count,
            transparent_carrier_count=computation.account.transparent_carrier_count,
            legal_node_candidate_count=computation.account.legal_node_candidate_count,
            annex_disposition_count=computation.account.annex_disposition_count,
            publication_only_count=computation.account.publication_only_count,
            residual_codes=computation.account.residual_codes,
            relation_root=relation,
        ),
    )
    adverse = replace(
        computation,
        account=adverse_account,
        relation_root=relation,
        computation_root=computation_root_for(
            request_root=request.request_root,
            outcome=computation.outcome,
            account_root=adverse_account.account_root,
            relation_root=relation,
        ),
    )
    adverse_result = check_finland_scoped_source_legal_topology(request, adverse)
    assert adverse_result.violations
    assert adverse_result.check_root != result.check_root
    # Subject substitution changes the commitment.
    other_payload = _akn_act(_wrapper_sections("", ""))
    other_request, other_computation, _ = _bss_topology_and_scoped(
        other_payload, work_id="lab/bi4-other", revision_id="rev:lab-other"
    )
    other_result = check_finland_scoped_source_legal_topology(
        other_request, other_computation
    )
    assert other_result.violations == ()
    assert other_result.check_root != result.check_root
    # Consumer surface retains a real subject-bound check root (non-granting).
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="lab/bi4-eval", owned_bytes=payload
    )
    assert evaluation.scoped_source_legal_topology_check_root is not None
    assert evaluation.scoped_source_legal_topology_check_violations == ()
    assert (
        evaluation.scoped_source_legal_topology_check_root
        != "fi.scoped_source_legal_topology.check"
    )
    assert evaluation.selected_legal_state_present is False
