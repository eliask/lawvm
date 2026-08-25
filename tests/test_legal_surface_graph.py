"""Phase-0 gate for the Legal Surface Graph core skeleton.

Covers the Phase-0 legal-surface graph contract:
  (1) node_id stable under rerun
  (2) payload_hash changes when payload changes
  (3) edge endpoint validation (edge to a non-existent node -> error)
  (4) no effect_execution_authorization surface nodes (assembler refuses)
  (5) deterministic graph_id under permuted lens output
"""
from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.legal_surface_assembler import (
    AuthorityFirewallError,
    SurfaceAssemblyError,
    _enforce_edge_firewall,
    _enforce_node_firewall,
    assemble_surface_graph,
    compute_payload_hash,
)
from lawvm.core.legal_surface_graph import (
    SCHEMA_TAG,
    SourceSpanRef,
    SourceUnitRef,
    SurfaceEdge,
    SurfaceGraphSubject,
    SurfaceLensRun,
    SurfaceDiagnostic,
    LegalSurfaceGraph,
    SurfaceNode,
)
from lawvm.core.legal_surface_lens import (
    SurfaceEdgeSeed,
    SurfaceLensResult,
    SurfaceNodeSeed,
)

# ── Fixtures / builders ──────────────────────────────────────────────────────

def _subject() -> SurfaceGraphSubject:
    return SurfaceGraphSubject(
        jurisdiction="fi",
        work_id="fi:act:301/2004",
        scope={"kind": "whole_work"},
        surface_time="2026-01-01",
        source_bundle_hash="bundlehash0",
        language="fi",
    )


def _span(start: int = 10, end: int = 20) -> SourceSpanRef:
    return SourceSpanRef(
        source_unit_id="su1",
        source_hash="srchash0",
        work_id="fi:act:301/2004",
        address="section:5",
        char_start=start,
        char_end=end,
        text_hash="texthash0",
    )


def _ref_expr_seed(payload: dict[str, object] | None = None) -> SurfaceNodeSeed:
    return SurfaceNodeSeed(
        node_kind="reference_expr",
        source_ref=_span(),
        local_discriminator="ref:laki 301/2004:citation",
        rule_id="fi.references.v0",
        node_status="resolved",
        payload=payload if payload is not None else {"surface_text": "lain 301/2004 5 §"},
    )


def _work_entity_seed() -> SurfaceNodeSeed:
    return SurfaceNodeSeed(
        node_kind="legal_work_entity",
        source_ref=None,
        local_discriminator="work:fi:act:301/2004",
        rule_id="fi.entity.v0",
        node_status="present",
        payload={"work_id": "fi:act:301/2004"},
        authority_role="entity_handle",
    )


def _lens_result(
    node_seeds: tuple[SurfaceNodeSeed, ...],
    edge_seeds: tuple[SurfaceEdgeSeed, ...] = (),
    lens_id: str = "fi.references.v0",
) -> SurfaceLensResult:
    return SurfaceLensResult(
        lens_id=lens_id,
        node_seeds=node_seeds,
        edge_seeds=edge_seeds,
        residuals=(),
        diagnostics=(),
        coverage={},
    )


def _source_units() -> tuple[SourceUnitRef, ...]:
    return (
        SourceUnitRef(
            source_unit_id="su1",
            work_id="fi:act:301/2004",
            address="section:5",
            source_hash="srchash0",
        ),
    )


def _assemble(lens_results: tuple[SurfaceLensResult, ...]):
    return assemble_surface_graph(
        subject=_subject(),
        source_units=_source_units(),
        lens_results=lens_results,
    )


def test_subject_and_lens_run_snapshot_mapping_evidence() -> None:
    scope = {"nested": {"values": [1]}}
    subject = SurfaceGraphSubject(
        jurisdiction="fi",
        work_id="fi:act:301/2004",
        scope=scope,
        surface_time="2026-01-01",
        source_bundle_hash="bundlehash0",
        language="fi",
    )
    scope["nested"]["values"].append(2)

    assert isinstance(subject.scope, FrozenDict)
    assert subject.scope["nested"]["values"] == (1,)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        FrozenDict.__setitem__(subject.scope, "new", "blocked")

    coverage = {"nested": {"seen": 1}}
    run = SurfaceLensRun(
        lens_id="fi.test.v0",
        schema_version="v0",
        jurisdiction="fi",
        produced_node_kinds=(),
        produced_edge_kinds=(),
        coverage=coverage,
    )
    coverage["nested"]["seen"] = 2

    assert isinstance(run.coverage, FrozenDict)
    assert run.coverage["nested"]["seen"] == 1
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        FrozenDict.__setitem__(run.coverage, "new", "blocked")


def test_surface_lens_run_coverage_default_is_frozen_dict() -> None:
    run = SurfaceLensRun(
        lens_id="fi.test.v0",
        schema_version="v0",
        jurisdiction="fi",
        produced_node_kinds=(),
        produced_edge_kinds=(),
    )
    assert type(run.coverage) is FrozenDict
    assert run.coverage == FrozenDict()
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        cast(Any, run.coverage)["injected"] = True

def test_graph_node_index_is_a_snapshot() -> None:
    node = SurfaceNode(
        node_id="n1",
        node_kind="reference_expr",
        authority_role="surface_fact",
        jurisdiction="fi",
        source_ref=_span(),
        lens_id="fi.test.v0",
        rule_id="fi.test.v0",
        node_status="resolved",
        payload_hash="payload-hash",
        payload={},
    )
    nodes = {node.node_id: node}
    graph = LegalSurfaceGraph(
        schema="lawvm.legal_surface_graph.v0",
        graph_id="graph-id",
        subject=_subject(),
        source_units=_source_units(),
        lens_runs=(),
        nodes=nodes,
        edges=(),
        build_diagnostics=(),
    )
    nodes["n2"] = node

    assert isinstance(graph.nodes, FrozenDict)
    assert tuple(graph.nodes) == ("n1",)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        FrozenDict.__setitem__(graph.nodes, "n2", node)


def test_surface_graph_mapping_boundaries_reject_non_string_keys() -> None:
    with pytest.raises(
        TypeError,
        match=r"SurfaceGraphSubject\.scope keys must be strings; "
        r"rule_id=legal_surface_graph\.subject_scope_mapping",
    ):
        replace(_subject(), scope=cast(Any, {1: "malformed"}))

    run = SurfaceLensRun(
        lens_id="fi.test.v0",
        schema_version="v0",
        jurisdiction="fi",
        produced_node_kinds=(),
        produced_edge_kinds=(),
        coverage={"owned": 1},
    )
    with pytest.raises(
        TypeError,
        match=r"SurfaceLensRun\.coverage keys must be strings; "
        r"rule_id=legal_surface_graph\.lens_run_coverage_mapping",
    ):
        replace(run, coverage=cast(Any, {1: "malformed"}))

    graph = _assemble((_lens_result((_ref_expr_seed(),)),))
    node = next(iter(graph.nodes.values()))
    with pytest.raises(
        TypeError,
        match=r"LegalSurfaceGraph\.nodes keys must be strings; "
        r"rule_id=legal_surface_graph\.nodes_mapping",
    ):
        replace(graph, nodes=cast(Any, {1: node}))


def test_source_refs_reject_invalid_identity_and_spans() -> None:
    with pytest.raises(ValueError, match="source_unit_id"):
        replace(_span(), source_unit_id="")
    with pytest.raises(ValueError, match="source_hash"):
        replace(_span(), source_hash="")
    with pytest.raises(ValueError, match="text_hash"):
        replace(_span(), text_hash="")
    with pytest.raises(ValueError, match="char_start"):
        replace(_span(), char_start=-1)
    with pytest.raises(ValueError, match="char_end"):
        replace(_span(), char_start=20, char_end=19)

    valid_unit = _source_units()[0]
    with pytest.raises(ValueError, match="source_unit_id"):
        replace(valid_unit, source_unit_id="")
    with pytest.raises(ValueError, match="work_id"):
        replace(valid_unit, work_id="")
    with pytest.raises(ValueError, match="source_hash"):
        replace(valid_unit, source_hash="")

    # A zero-width span remains valid for a typed, unlocatable witness.
    assert replace(_span(), char_start=4, char_end=4).char_end == 4


def test_surface_diagnostic_rejects_unowned_fields() -> None:
    with pytest.raises(ValueError, match="code"):
        SurfaceDiagnostic(code=" ", severity="info", message="details")
    with pytest.raises(ValueError, match="severity"):
        SurfaceDiagnostic(code="surface.test", severity="fatal", message="details")
    with pytest.raises(ValueError, match="message"):
        SurfaceDiagnostic(code="surface.test", severity="info", message="\t")

    diagnostic = SurfaceDiagnostic(
        code="surface.test",
        severity="warning",
        message="details",
    )
    assert diagnostic.code == "surface.test"


# ── (1) node_id stable under rerun ───────────────────────────────────────────


def test_node_id_stable_under_rerun() -> None:
    g1 = _assemble((_lens_result((_ref_expr_seed(),)),))
    g2 = _assemble((_lens_result((_ref_expr_seed(),)),))
    assert set(g1.nodes) == set(g2.nodes)
    assert len(g1.nodes) == 1
    [nid] = list(g1.nodes)
    assert g1.nodes[nid].node_id == g2.nodes[nid].node_id


def test_node_id_unchanged_when_only_payload_changes() -> None:
    # The stable node_id must NOT change when payload details improve.
    g1 = _assemble((_lens_result((_ref_expr_seed({"surface_text": "v1"}),)),))
    g2 = _assemble((_lens_result((_ref_expr_seed({"surface_text": "v2 improved"}),)),))
    assert set(g1.nodes) == set(g2.nodes)


def test_entity_node_id_is_canonical() -> None:
    g = _assemble((_lens_result((_work_entity_seed(),)),))
    assert "entity:work:fi:act:301/2004" in g.nodes


# ── (2) payload_hash changes when payload changes ────────────────────────────


def test_payload_hash_changes_when_payload_changes() -> None:
    g1 = _assemble((_lens_result((_ref_expr_seed({"surface_text": "v1"}),)),))
    g2 = _assemble((_lens_result((_ref_expr_seed({"surface_text": "v2"}),)),))
    [nid] = list(g1.nodes)
    assert nid in g2.nodes  # same stable id
    assert g1.nodes[nid].payload_hash != g2.nodes[nid].payload_hash


def test_payload_hash_stable_for_identical_payload() -> None:
    assert compute_payload_hash({"a": 1, "b": 2}) == compute_payload_hash({"b": 2, "a": 1})


# ── (3) edge endpoint validation ─────────────────────────────────────────────


def test_edge_to_nonexistent_node_errors() -> None:
    expr = _ref_expr_seed()
    bad_edge = SurfaceEdgeSeed(
        edge_kind="refers_to",
        src_local=expr.local_discriminator,
        dst_local="ghost:does-not-exist",
        rule_id="fi.references.v0",
        surface_edge_status="asserted",
        payload={},
    )
    with pytest.raises(SurfaceAssemblyError, match="does not resolve to any node"):
        _assemble((_lens_result((expr,), (bad_edge,)),))


def test_edge_between_existing_nodes_resolves() -> None:
    expr = _ref_expr_seed()
    work = _work_entity_seed()
    edge = SurfaceEdgeSeed(
        edge_kind="refers_to",
        src_local=expr.local_discriminator,
        dst_local=work.local_discriminator,
        rule_id="fi.references.v0",
        surface_edge_status="asserted",
        payload={},
    )
    g = _assemble((_lens_result((expr, work), (edge,)),))
    assert len(g.edges) == 1
    [e] = g.edges
    assert e.src in g.nodes
    assert e.dst in g.nodes


# ── (4) no effect_execution_authorization surface nodes (assembler refuses) ───────────────


def test_assembler_refuses_effect_execution_authorization_node() -> None:
    bad_node = SurfaceNode(
        node_id="n1",
        node_kind="reference_expr",
        authority_role="surface_fact",
        jurisdiction="fi",
        source_ref=_span(),
        lens_id="fi.references.v0",
        rule_id="fi.references.v0",
        node_status="resolved",
        payload_hash="ph",
        payload={},
        effect_execution_authorization=True,
    )
    with pytest.raises(AuthorityFirewallError, match="effect_execution_authorization=True"):
        _enforce_node_firewall(bad_node)


def test_assembler_refuses_non_surface_only_node() -> None:
    bad_node = SurfaceNode(
        node_id="n1",
        node_kind="reference_expr",
        authority_role="surface_fact",
        jurisdiction="fi",
        source_ref=_span(),
        lens_id="fi.references.v0",
        rule_id="fi.references.v0",
        node_status="resolved",
        payload_hash="ph",
        payload={},
        surface_only=False,
    )
    with pytest.raises(AuthorityFirewallError, match="surface_only=False"):
        _enforce_node_firewall(bad_node)


def test_assembler_refuses_effect_execution_authorization_edge() -> None:
    bad_edge = SurfaceEdge(
        edge_id="e1",
        edge_kind="refers_to",
        src="n1",
        dst="n2",
        rule_id="r",
        surface_edge_status="asserted",
        payload_hash="ph",
        payload={},
        effect_execution_authorization=True,
    )
    with pytest.raises(AuthorityFirewallError, match="effect_execution_authorization=True"):
        _enforce_edge_firewall(bad_edge)


def test_default_nodes_are_firewall_safe() -> None:
    g = _assemble((_lens_result((_ref_expr_seed(),)),))
    for node in g.nodes.values():
        assert node.surface_only is True
        assert node.effect_execution_authorization is False


# ── (5) deterministic graph_id under permuted lens output ────────────────────


def test_graph_id_invariant_under_permuted_lens_output() -> None:
    a = _lens_result((_ref_expr_seed(),), lens_id="fi.references.v0")
    b = _lens_result((_work_entity_seed(),), lens_id="fi.entities.v0")
    g_ab = _assemble((a, b))
    g_ba = _assemble((b, a))
    assert g_ab.graph_id == g_ba.graph_id
    assert g_ab.schema == SCHEMA_TAG


def test_graph_id_changes_when_payload_changes() -> None:
    g1 = _assemble((_lens_result((_ref_expr_seed({"surface_text": "v1"}),)),))
    g2 = _assemble((_lens_result((_ref_expr_seed({"surface_text": "v2"}),)),))
    assert g1.graph_id != g2.graph_id


def test_graph_id_changes_when_node_set_changes() -> None:
    g1 = _assemble((_lens_result((_ref_expr_seed(),)),))
    g2 = _assemble((_lens_result((_ref_expr_seed(), _work_entity_seed())),))
    assert g1.graph_id != g2.graph_id


# ── Fail-loud seed validation ────────────────────────────────────────────────


def test_unknown_node_kind_rejected() -> None:
    bad = SurfaceNodeSeed(
        node_kind="not_a_real_kind",
        source_ref=_span(),
        local_discriminator="x",
        rule_id="r",
        node_status="resolved",
        payload={},
    )
    with pytest.raises(SurfaceAssemblyError, match="unknown node_kind"):
        _assemble((_lens_result((bad,)),))


def test_unknown_status_rejected() -> None:
    bad = SurfaceNodeSeed(
        node_kind="reference_expr",
        source_ref=_span(),
        local_discriminator="x",
        rule_id="r",
        node_status="totally_invalid_status",
        payload={},
    )
    with pytest.raises(SurfaceAssemblyError, match="unknown node status"):
        _assemble((_lens_result((bad,)),))


def test_source_fact_seed_requires_source_ref() -> None:
    bad = SurfaceNodeSeed(
        node_kind="reference_expr",
        source_ref=None,
        local_discriminator="x",
        rule_id="r",
        node_status="resolved",
        payload={},
    )
    with pytest.raises(SurfaceAssemblyError, match="requires a source_ref"):
        _assemble((_lens_result((bad,)),))


def test_node_id_collision_with_divergent_payload_rejected() -> None:
    # Two seeds with identical identity tuple but different payloads -> error.
    s1 = _ref_expr_seed({"surface_text": "a"})
    s2 = _ref_expr_seed({"surface_text": "b"})
    with pytest.raises(SurfaceAssemblyError, match="divergent payload"):
        _assemble((_lens_result((s1, s2)),))


def test_identical_duplicate_seed_dedups() -> None:
    s1 = _ref_expr_seed({"surface_text": "same"})
    s2 = _ref_expr_seed({"surface_text": "same"})
    g = _assemble((_lens_result((s1, s2)),))
    assert len(g.nodes) == 1
