"""Typed derivation-edge classifier — the four DISTINCT kinds are never conflated.

This is the proof for the FI-layer transclusion / typed-derivation-edge frontier
capability. It demonstrates, on REAL Finnish witnesses, that the four
categorically-different ways one provision relates to another are emitted as
DISTINCT, separately-typed ``lawvm.legal_relation_edge.v0`` edges — textual ≠
citation ≠ conformance ≠ model-code — honouring the relation-edge rule:

    "deduplication is not authority; shared bytes do not prove shared legal
    origin."

Run:
    uv run pytest tests/test_fi_derivation_edges.py -v

Witnesses:
* TEXTUAL — the standard Finnish ``voimaantulo`` (entry-into-force) clause, which
  is reproduced VERBATIM across thousands of FI acts. Shared bytes, byte-replayable
  — but deliberately NOT a lineage claim (it is boilerplate, not modelling). This
  is precisely the case where conflating textual with model-code would be wrong.
* CONFORMANCE — a real FI transposition declaration of the EU industrial-emissions
  directive (CELEX 32010L0075), extracted by the PRODUCTION
  ``recognize_transposition_claims`` extractor.
* CITATION — a real FI cross-reference surface ("siten kuin 5 §:ssä säädetään").
* MODEL_CODE — a near-copy that resembles but does NOT byte-replay → a
  typed-UNKNOWN resemblance + a residual, NEVER a fabricated derivation.
"""

from __future__ import annotations

from collections.abc import Mapping
import importlib
from pathlib import Path
from typing import Callable, cast

import pytest

from lawvm.finland.references.derivation_edges import (
    DerivationKind,
    EditOp,
    EditScript,
    FiProvision,
    build_textual_edge,
    classify_relationships,
    classify_textual,
    compute_edit_script,
)
from lawvm.finland.references.eu_transposition import (
    TranspositionStatus,
    recognize_transposition_claims,
)
from lawvm.substrate.relation_edge import (
    AuthorityPlane,
    DeltaVerificationAssessment,
    DerivationEvidenceRelation,
    RelationKind,
    edge_authority_violation,
    recompute_edge_id,
)

CV = "fi-derivation-edges:test"


def _scope(edge: Mapping[str, object]) -> Mapping[str, object]:
    """Narrow an edge's ``effective_scope`` to a mapping so nested keys are typed."""
    scope = edge["effective_scope"]
    assert isinstance(scope, dict)
    return cast("Mapping[str, object]", scope)


def _str_list(value: object) -> list[object]:
    """Narrow a ``does_not_imply`` value to a list for membership checks."""
    assert isinstance(value, list)
    return cast("list[object]", value)

# --- Real FI voimaantulo boilerplate, reproduced verbatim across two acts. ---
# This exact clause shape appears byte-identically in thousands of Finnish acts.
_VOIMAANTULO = "Tämä laki tulee voimaan 1 päivänä tammikuuta 2014."

# Two acts with an identically-TITLED "Soveltamisala" (scope) section whose
# BODIES diverge entirely — a same-titled section is a classic model-code
# resemblance, but the bodies share too few bytes to be a verbatim copy. This is
# precisely the case the honesty boundary protects: a heading resemblance is NOT
# a lineage proof.
_SOVELTAMISALA_HEADER = "1 § Soveltamisala"
_SCOPE_BODY_A = (
    "Tätä lakia sovelletaan ympäristön pilaantumisen vaaraa aiheuttavaan "
    "toimintaan sekä tällaisen toiminnan sijoittumiseen ja valvontaan."
)
_SCOPE_BODY_B = (
    "Tätä lakia sovelletaan rahanpesun ja terrorismin rahoittamisen "
    "estämiseen ilmoitusvelvollisten harjoittamassa liiketoiminnassa."
)

# A real FI transposition declaration of the industrial-emissions directive.
_TRANSPOSITION_PROSE = (
    "Tällä lailla pannaan täytäntöön teollisuuspäästödirektiivin "
    "III luvun säännösten täytäntöönpanemiseksi tarvittavat toimet."
)


def _act_a_voimaantulo() -> FiProvision:
    return FiProvision(work_id="2014/527", address="40 §", text=_VOIMAANTULO)


def _act_b_voimaantulo() -> FiProvision:
    # A DIFFERENT act reproducing the SAME entry-into-force clause verbatim.
    return FiProvision(work_id="2014/903", address="22 §", text=_VOIMAANTULO)


def _act_a_scope() -> FiProvision:
    return FiProvision(
        work_id="2014/527", address="1 §", text=_SCOPE_BODY_A, header=_SOVELTAMISALA_HEADER
    )


def _act_b_scope() -> FiProvision:
    # SAME heading ("Soveltamisala"), DIFFERENT body — a resemblance, not a copy.
    return FiProvision(
        work_id="2017/444", address="1 §", text=_SCOPE_BODY_B, header=_SOVELTAMISALA_HEADER
    )


# --------------------------------------------------------------------------- #
# (1) The four kinds are emitted DISTINCTLY from real witnesses.              #
# --------------------------------------------------------------------------- #


def _conformance_claims_from_real_extractor() -> list[tuple[str, str | None, str, str]]:
    claims = recognize_transposition_claims(
        _TRANSPOSITION_PROSE, citing_engine_id="2014/527"
    )
    # Keep the RESOLVED industrial-emissions claim (the demonstrative witness).
    out: list[tuple[str, str | None, str, str]] = []
    for c in claims:
        if c.transposition_status is TranspositionStatus.RESOLVED:
            out.append(
                (c.citing_engine_id, c.directive_celex, c.directive_surface, c.transposition_status.value)
            )
    assert out, "real extractor must bind the industrial-emissions directive"
    return out


def test_four_distinct_kinds_from_real_witnesses() -> None:
    citing = _act_a_voimaantulo()
    edges = classify_relationships(
        # Verbatim voimaantulo → textual; same-titled diverging scope → model_code.
        textual_candidates=[
            (_act_a_voimaantulo(), _act_b_voimaantulo()),
            (_act_a_scope(), _act_b_scope()),
        ],
        conformance_claims=_conformance_claims_from_real_extractor(),
        citations=[(citing, "fi-provision:2014/527#5 §", True)],
        corpus_version=CV,
    )

    # Each kind landed in its OWN list — non-conflation by construction.
    assert len(edges.textual) == 1, edges.textual
    assert len(edges.model_code) == 1, edges.model_code
    assert len(edges.citation) == 1, edges.citation
    # Conformance = TWO distinct edges: the act's CLAIM + the absence-of-assessment.
    assert len(edges.conformance) == 2, edges.conformance

    # All FOUR distinct kinds are present, and every emitted edge classifies back
    # to EXACTLY one kind.
    kinds = {edges.kind_of(e) for e in edges.all_edges()}
    assert kinds == {
        DerivationKind.TEXTUAL,
        DerivationKind.MODEL_CODE,
        DerivationKind.CONFORMANCE,
        DerivationKind.CITATION,
    }, kinds


def test_textual_relation_is_evidence_plane_and_byte_reproducible() -> None:
    edges = classify_relationships(
        textual_candidates=[(_act_a_voimaantulo(), _act_b_voimaantulo())],
        corpus_version=CV,
    )
    (edge,) = edges.textual
    assert edge["relation_kind"] == RelationKind.VERIFIED_TEXTUAL_DERIVATION.value
    assert edge["authority_plane"] == AuthorityPlane.EVIDENCE.value
    assert edge["verification_level"] == "delta_verified"
    assert edge["effect_execution_authorization"] is False
    scope = _scope(edge)
    assert scope["derivation_kind"] == DerivationKind.TEXTUAL.value
    assert scope["assessment_id"]
    assert scope["relation_id"]
    assert scope["basis_value_root"]
    assert scope["derived_value_root"]
    assert scope["means"] == "independently_checked_derivation_relation"
    assert "mutation_permission" in _str_list(scope["does_not_imply"])
    assert len(edges.assessments) == 1
    assert edges.assessments[0].is_verified
    assert len(edges.relations) == 1


def test_textual_positive_rejects_replay_equivalent_noncanonical_script() -> None:
    """A positive delta is tied to the deterministic producer lowering."""
    import lawvm.finland.references.derivation_edges as module
    from lawvm.substrate.roots import leaf_hash

    source = FiProvision(work_id="canonical:source", address="1 §", text="abc")
    target = FiProvision(work_id="canonical:target", address="1 §", text="abc")
    canonical = compute_edit_script(source.normalized_text, target.normalized_text)
    candidate = EditScript(
        ops=(EditOp("copy", 0, 1), EditOp("copy", 1, 3)),
        source_text_hash=canonical.source_text_hash,
        target_text_hash=canonical.target_text_hash,
        copy_coverage=canonical.copy_coverage,
        edit_script_id="",
    )
    candidate = EditScript(
        ops=candidate.ops,
        source_text_hash=candidate.source_text_hash,
        target_text_hash=candidate.target_text_hash,
        copy_coverage=candidate.copy_coverage,
        edit_script_id=leaf_hash(module._DOMAIN_EDIT_SCRIPT, module._edit_script_body(candidate)),
    )
    with pytest.raises(ValueError, match="DERIVATION_SCRIPT_NONCANONICAL"):
        build_textual_edge(
            source=source,
            target=target,
            source_text=source.normalized_text,
            target_text=target.normalized_text,
            script=candidate,
            corpus_version=CV,
        )


def test_relation_projection_rejects_stale_nested_assessment() -> None:
    result = classify_textual(
        source=_act_a_voimaantulo(), target=_act_b_voimaantulo(), corpus_version=CV
    )
    (relation,) = result.relations
    object.__setattr__(relation.assessment, "checker_id", "tampered-checker")
    with pytest.raises(TypeError, match="producer seam"):
        relation.to_edge_body(corpus_version=CV)


def test_direct_textual_edge_builder_rejects_unverified_script() -> None:
    """The verified-relation builder must verify a caller-supplied script itself."""
    source = _act_a_voimaantulo()
    target = _act_b_voimaantulo()
    source_text = source.normalized_text
    target_text = target.normalized_text
    script = compute_edit_script(source_text, target_text)
    corrupted_ops = list(script.ops)
    for index, op in enumerate(corrupted_ops):
        if op.op == "copy" and op.end - op.start > 1:
            corrupted_ops[index] = EditOp(
                op="copy", start=op.start, end=op.end - 1
            )
            break
    corrupted = EditScript(
        ops=tuple(corrupted_ops),
        source_text_hash=script.source_text_hash,
        target_text_hash=script.target_text_hash,
        copy_coverage=script.copy_coverage,
        edit_script_id=script.edit_script_id,
    )

    with pytest.raises(ValueError, match="DERIVATION_SCRIPT_ID_MISMATCH"):
        build_textual_edge(
            source=source,
            target=target,
            source_text=source_text,
            target_text=target_text,
            script=corrupted,
            corpus_version=CV,
        )


def test_copy_coverage_uses_utf8_bytes_not_code_points() -> None:
    script = compute_edit_script("åå", "åå§§")
    assert script.copy_coverage == pytest.approx(4 / 8)


def test_checked_replay_witness_does_not_accept_raw_commitments() -> None:
    from lawvm.finland.references import derivation_edges as module

    with pytest.raises(TypeError, match="unexpected keyword argument"):
        cast(Callable[..., object], module._checked_replay_witness)(basis_ref="fake")


def test_direct_textual_builder_rejects_text_not_bound_to_endpoint() -> None:
    source = _act_a_voimaantulo()
    target = _act_b_voimaantulo()
    forged_source = "forged source"
    forged_target = "forged target"
    script = compute_edit_script(forged_source, forged_target)
    with pytest.raises(ValueError, match="DERIVATION_ENDPOINT_TEXT_MISMATCH"):
        build_textual_edge(
            source=source,
            target=target,
            source_text=forged_source,
            target_text=forged_target,
            script=script,
            corpus_version=CV,
        )


def test_provision_ref_components_cannot_collide_or_be_blank() -> None:
    with pytest.raises(ValueError, match="WORK_ID_INVALID"):
        FiProvision(work_id="work#split", address="1 §", text="text")
    with pytest.raises(ValueError, match="ADDRESS_INVALID"):
        FiProvision(work_id="work", address="", text="text")


def test_malformed_textual_candidate_is_retained_as_assessment_residual(monkeypatch) -> None:
    """An unknown candidate op cannot escape the classifier without accounting."""
    from lawvm.finland.references import derivation_edges as module

    source = _act_a_scope()
    target = _act_b_scope()
    candidate = EditScript(
        ops=(EditOp(op="evil"),),
        source_text_hash=module._text_hash(source.normalized_text),
        target_text_hash=module._text_hash(target.normalized_text),
        copy_coverage=0.0,
        edit_script_id="",
    )
    bogus = EditScript(
        ops=candidate.ops,
        source_text_hash=candidate.source_text_hash,
        target_text_hash=candidate.target_text_hash,
        copy_coverage=candidate.copy_coverage,
        edit_script_id=module.leaf_hash(
            module._DOMAIN_EDIT_SCRIPT, module._edit_script_body(candidate)
        ),
    )
    monkeypatch.setattr(module, "compute_edit_script", lambda _source, _target: bogus)
    result = classify_textual(source=source, target=target, corpus_version=CV)
    assert len(result.assessments) == 1
    assert not result.assessments[0].is_verified
    assert result.assessments[0].residual_code == "DERIVATION_EDIT_OP_UNKNOWN"


def test_stale_script_id_keeps_script_residual_not_coverage_residual(monkeypatch) -> None:
    from dataclasses import replace
    from lawvm.finland.references import derivation_edges as module

    source = _act_a_scope()
    target = _act_b_scope()
    real_compute = module.compute_edit_script
    script = real_compute(source.normalized_text, target.normalized_text)
    monkeypatch.setattr(
        module,
        "compute_edit_script",
        lambda _source, _target: replace(script, edit_script_id="stale-script-id"),
    )
    result = classify_textual(source=source, target=target, corpus_version=CV)
    assert result.assessments[0].residual_code == "DERIVATION_SCRIPT_ID_MISMATCH"
    assert result.residuals[0].kind == "fi_derivation_textual_assessment_residual"
    assert "coverage" not in result.residuals[0].detail


def test_citation_is_surface_plane_never_verified_derivation() -> None:
    citing = _act_a_voimaantulo()
    edges = classify_relationships(
        citations=[(citing, "fi-provision:2014/527#5 §", True)],
        corpus_version=CV,
    )
    (edge,) = edges.citation
    assert edge["relation_kind"] == RelationKind.CITATION.value
    assert edge["authority_plane"] == AuthorityPlane.SURFACE.value
    assert edge["effect_execution_authorization"] is False
    scope = _scope(edge)
    # A pointer says NOTHING about shared wording or lineage.
    dni = _str_list(scope["does_not_imply"])
    assert "shared_wording" in dni
    assert "model_code_lineage" in dni


def test_conformance_pair_records_claim_and_absence_of_assessment() -> None:
    edges = classify_relationships(
        conformance_claims=_conformance_claims_from_real_extractor(),
        corpus_version=CV,
    )
    by_kind = {e["relation_kind"]: e for e in edges.conformance}
    claim = by_kind[RelationKind.SOURCE_CLAIMED_TRANSPOSITION.value]
    absence = by_kind[RelationKind.CONFORMANCE_ASSESSMENT.value]

    # The act's CLAIM is source-asserted evidence — never a verified conformance.
    assert claim["authority_plane"] == AuthorityPlane.EVIDENCE.value
    assert claim["target_set"] == ["eu-directive:32010L0075"]
    assert _scope(claim)["claim"] == "act_declares_transposition"

    # The absence edge records that NO assessment exists — status open.
    assert absence["authority_plane"] == AuthorityPlane.OVERLAY.value
    assert absence["edge_status"] == "open"
    assert _scope(absence)["assessment_present"] is False
    assert _scope(absence)["means"] == "conformance_not_assessed"


# --------------------------------------------------------------------------- #
# (2) The honesty boundary — shared bytes never become a lineage claim.       #
# --------------------------------------------------------------------------- #


def test_shared_bytes_do_not_become_model_code_lineage() -> None:
    """Two acts share the voimaantulo clause verbatim. They get a TEXTUAL edge —
    NOT a model-code lineage edge. Shared bytes ≠ shared legal origin."""
    edges = classify_relationships(
        textual_candidates=[(_act_a_voimaantulo(), _act_b_voimaantulo())],
        corpus_version=CV,
    )
    assert len(edges.textual) == 1
    # NO model-code edge was fabricated from the byte match.
    assert edges.model_code == []


def test_same_titled_diverging_body_is_typed_unknown_resemblance_plus_residual() -> None:
    """Two acts share a section heading ("Soveltamisala") but their bodies diverge
    entirely. A textual-axis test does NOT byte-replay → owned as a model-code
    RESEMBLANCE (lineage typed-UNKNOWN) + a typed residual, never a fabricated
    textual derivation. A heading resemblance is not a lineage proof."""
    result = classify_textual(
        source=_act_a_scope(),
        target=_act_b_scope(),
        corpus_version=CV,
    )
    # No verified textual edge — bodies are not a verbatim copy.
    assert result.textual == []
    # Exactly one resemblance edge, typed-UNKNOWN as to lineage.
    (edge,) = result.model_code
    assert edge["relation_kind"] == RelationKind.KINSHIP.value
    assert edge["authority_plane"] == AuthorityPlane.OVERLAY.value
    scope = _scope(edge)
    assert scope["derivation_kind"] == DerivationKind.MODEL_CODE.value
    assert scope["lineage_decided"] is False
    assert scope["lineage_basis"] == "bytes_only_not_lineage"
    # And a self-evidencing residual was recorded — nothing dropped silently.
    assert len(result.residuals) == 1
    assert len(result.assessments) == 1
    assert not result.assessments[0].is_verified
    assert result.assessments[0].residual_code
    assert result.relations == []


def test_model_code_resemblance_never_claims_verified_derivation() -> None:
    result = classify_textual(
        source=_act_a_scope(),
        target=_act_b_scope(),
        corpus_version=CV,
    )
    (edge,) = result.model_code
    assert "verified_textual_derivation" in _str_list(_scope(edge)["does_not_imply"])


def test_derivation_relation_is_not_reachable_from_structural_admission() -> None:
    """The structural apply owner has no relation/verdict import or branch."""
    apply_source = Path("src/lawvm/finland/apply_resolved_op.py").read_text(
        encoding="utf-8"
    )
    assert "DeltaVerificationAssessment" not in apply_source
    assert "DerivationEvidenceRelation" not in apply_source
    apply_module = importlib.import_module("lawvm.finland.apply_resolved_op")
    from lawvm.finland.ops import ResolvedOp
    from lawvm.finland.statute import ReplayState, StatuteContext
    # Drive the production module's live namespace, not only source text: a
    # renamed import/alias must not smuggle either evidence carrier into the
    # structural admission owner.
    assert all(
        value is not DeltaVerificationAssessment
        and value is not DerivationEvidenceRelation
        for value in vars(apply_module).values()
    )
    relation = classify_relationships(
        textual_candidates=[(_act_a_voimaantulo(), _act_b_voimaantulo())],
        corpus_version=CV,
    ).relations[0]
    with pytest.raises(TypeError, match="OP_CARRIER_INVALID"):
        apply_module.ApplyResolvedOpRequest(
            state=cast(ReplayState, object()),
            ctx=cast(StatuteContext, object()),
            rop=cast(ResolvedOp, relation),
            amendment_id="test",
            replay_mode="legal_pit",
        )


# --------------------------------------------------------------------------- #
# (3) Every edge is matrix-legal (§25.3) and content-addressed.               #
# --------------------------------------------------------------------------- #


def test_every_emitted_edge_is_matrix_legal() -> None:
    edges = classify_relationships(
        textual_candidates=[(_act_a_voimaantulo(), _act_b_voimaantulo())],
        conformance_claims=_conformance_claims_from_real_extractor(),
        citations=[(_act_a_voimaantulo(), "fi-provision:2014/527#5 §", True)],
        corpus_version=CV,
    )
    for edge in edges.all_edges():
        assert edge_authority_violation(edge) is None, edge


def test_every_edge_id_recomputes() -> None:
    edges = classify_relationships(
        textual_candidates=[(_act_a_voimaantulo(), _act_b_voimaantulo())],
        conformance_claims=_conformance_claims_from_real_extractor(),
        citations=[(_act_a_voimaantulo(), "fi-provision:2014/527#5 §", True)],
        corpus_version=CV,
    )
    for edge in edges.all_edges():
        assert edge["edge_id"] == recompute_edge_id(edge), edge


def test_a_kinship_edge_can_never_pose_as_verified_derivation() -> None:
    """The matrix guard physically forbids a model-code resemblance from being
    minted as a verified derivation — the non-conflation has teeth."""
    result = classify_textual(
        source=_act_a_scope(),
        target=_act_b_scope(),
        corpus_version=CV,
    )
    (edge,) = result.model_code
    forged = dict(edge)
    forged["authority_plane"] = AuthorityPlane.LEGAL_STATE.value
    # Forging a resemblance into the verified relation class is a matrix violation.
    assert edge_authority_violation(forged) is not None
