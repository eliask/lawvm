"""Tests for the hidden accepted-unit audit harness (roadmap T2.1).

Covers the generic harness (:mod:`lawvm.tools.accepted_unit_audit`) and the FI HE projection
(:mod:`lawvm.tools.fi_he_accepted_audit`): deterministic row-order-independent sampling, the
LEAK-FREE blind queue, the report-only Clopper–Pearson / rule-of-three bounds, and the
adversarial "never fabricate a bound" discipline. Hermetic — no farchive, no geom.
"""
from __future__ import annotations

import json
import random
from typing import cast

import pytest

from lawvm.tools.accepted_unit_audit import (
    AcceptanceClass,
    AcceptedAuditUnit,
    Adjudication,
    AuditStratum,
    BlindAuditRow,
    FontClass,
    Modality,
    QualityBand,
    ScriptClass,
    StratumBound,
    Verdict,
    aggregate_bound,
    build_blind_queue,
    compute_stratum_bounds,
    stratified_sample,
)
from lawvm.tools.fi_appendix_vision_eval import clopper_pearson_upper
from lawvm.tools.fi_he_accepted_audit import (
    build_bounds_report,
    project_units,
    resolve_sample_sizes,
    write_audit,
)
from lawvm.tools.fi_he_ir_compare import (
    AcceptedPayloadUnit,
    HEFlatOp,
    _assemble_accepted_units,
    _PayloadExact,
)

_STRAT = AuditStratum(
    modality=Modality.BORN_DIGITAL,
    font_class=FontClass.LATIN,
    script_class=ScriptClass.LATIN,
    quality_band=QualityBand.CLEAN,
)


def _unit(cid: str, acceptance: AcceptanceClass) -> AcceptedAuditUnit:
    return AcceptedAuditUnit(
        claim_id=cid,
        he_id=f"HE {cid}",
        source_locator=f"loc/{cid}",
        candidate_op=f"replace {cid}\nbody {cid}",
        stratum=_STRAT,
        acceptance=acceptance,
    )


def _population(n_ind: int, n_shared: int) -> list[AcceptedAuditUnit]:
    units = [_unit(f"i{i:04d}", AcceptanceClass.INDEPENDENT) for i in range(n_ind)]
    units += [_unit(f"s{i:04d}", AcceptanceClass.SHARED_ONLY) for i in range(n_shared)]
    return units


# --------------------------------------------------------------------------- #
# Deterministic, row-order-independent sampling.                              #
# --------------------------------------------------------------------------- #


def test_sampling_is_row_order_independent():
    units = _population(30, 50)
    ind_cell = (_STRAT.key(), "independent")
    shared_cell = (_STRAT.key(), "shared_only")
    sizes = {ind_cell: 7, shared_cell: 11}

    a = stratified_sample(units, sizes, seed=0)
    shuffled = list(units)
    random.Random(1234).shuffle(shuffled)
    b = stratified_sample(shuffled, sizes, seed=0)

    assert tuple(u.claim_id for u in a) == tuple(u.claim_id for u in b)
    # Queue bytes are stable across the permutation, too.
    qa = [r.to_json() for r in build_blind_queue(a)]
    qb = [r.to_json() for r in build_blind_queue(b)]
    assert qa == qb


def test_sampling_seed_changes_draw_but_not_size():
    units = _population(40, 40)
    ind_cell = (_STRAT.key(), "independent")
    shared_cell = (_STRAT.key(), "shared_only")
    sizes = {ind_cell: 10, shared_cell: 10}
    s0 = {u.claim_id for u in stratified_sample(units, sizes, seed=0)}
    s1 = {u.claim_id for u in stratified_sample(units, sizes, seed=1)}
    assert len(s0) == len(s1) == 20
    assert s0 != s1  # a different seed re-draws


def test_no_unit_sampled_twice_and_strata_disjoint():
    units = _population(20, 25)
    ind_cell = (_STRAT.key(), "independent")
    shared_cell = (_STRAT.key(), "shared_only")
    sample = stratified_sample(units, {ind_cell: 20, shared_cell: 25}, seed=3)
    ids = [u.claim_id for u in sample]
    assert len(ids) == len(set(ids)) == 45  # no unit twice
    ind_ids = {u.claim_id for u in sample if u.acceptance is AcceptanceClass.INDEPENDENT}
    shared_ids = {u.claim_id for u in sample if u.acceptance is AcceptanceClass.SHARED_ONLY}
    assert ind_ids.isdisjoint(shared_ids)
    assert len(ind_ids) == 20 and len(shared_ids) == 25


def test_sample_size_clamped_to_population():
    units = _population(5, 5)
    ind_cell = (_STRAT.key(), "independent")
    shared_cell = (_STRAT.key(), "shared_only")
    sample = stratified_sample(units, {ind_cell: 999, shared_cell: 999}, seed=0)
    assert len(sample) == 10  # cannot sample more than the population


# --------------------------------------------------------------------------- #
# Leak-free blind queue.                                                       #
# --------------------------------------------------------------------------- #


def test_blind_queue_row_is_leak_free():
    unit = _unit("x001", AcceptanceClass.INDEPENDENT)
    row = build_blind_queue([unit])[0]
    serialized = row.to_json()
    # EXACTLY the three leak-free fields.
    assert set(serialized) == {"audit_id", "source_locator", "candidate_op"}
    # No reference op, no equivalence verdict, no acceptance path/strength — by name and by value.
    blob = json.dumps(serialized)
    for forbidden in (
        "independent",
        "shared_only",
        "acceptance",
        "reference",
        "xml_op",
        "verdict",
        "equivalent",
        "reference_exact",
        "stratum",
    ):
        assert forbidden not in blob, f"blind row leaked {forbidden!r}: {blob}"


def test_blind_row_dataclass_has_no_reference_fields():
    # The type itself carries only the three fields (a structural leak-freedom guarantee).
    assert set(BlindAuditRow.__dataclass_fields__) == {
        "audit_id",
        "source_locator",
        "candidate_op",
    }


# --------------------------------------------------------------------------- #
# Report-only Clopper–Pearson / rule-of-three bounds.                          #
# --------------------------------------------------------------------------- #


def test_rule_of_three_zero_failures():
    units = _population(0, 1000)
    shared_cell = (_STRAT.key(), "shared_only")
    adjuds = [Adjudication(u.claim_id, Verdict.CORRECT) for u in units]
    bounds = compute_stratum_bounds(units, units, adjudications=adjuds, confidence_level=0.95)
    b = bounds[shared_cell]
    assert b.adjudicated_n == 1000 and b.false_accepts == 0
    # Exact rule-of-three reduction: 1 - alpha**(1/n) at alpha = 1 - confidence_level.
    assert b.cp_upper == pytest.approx(1 - 0.05 ** (1 / 1000))
    assert b.cp_upper == pytest.approx(clopper_pearson_upper(0, 1000, 0.05))
    # ~3/n order of magnitude.
    assert b.cp_upper is not None
    assert 0.0025 < b.cp_upper < 0.0035


def test_known_clopper_pearson_vector():
    units = _population(0, 100)
    shared_cell = (_STRAT.key(), "shared_only")
    adjuds = [Adjudication(units[i].claim_id, Verdict.CORRECT) for i in range(100)]
    # Inject two genuine false accepts.
    adjuds[0] = Adjudication(units[0].claim_id, Verdict.FALSE_ACCEPT)
    adjuds[1] = Adjudication(units[1].claim_id, Verdict.FALSE_ACCEPT)
    bounds = compute_stratum_bounds(units, units, adjuds, confidence_level=0.95)
    b = bounds[shared_cell]
    assert b.adjudicated_n == 100 and b.false_accepts == 2
    assert b.cp_upper == pytest.approx(clopper_pearson_upper(2, 100, 0.05))
    assert b.cp_upper == pytest.approx(0.06156, abs=1e-4)


def test_unadjudicated_stratum_is_bound_unavailable_never_zero():
    units = _population(10, 10)
    ind_cell = (_STRAT.key(), "independent")
    shared_cell = (_STRAT.key(), "shared_only")
    # Adjudicate ONLY the shared stratum; the independent stratum has zero adjudications.
    adjuds = [
        Adjudication(u.claim_id, Verdict.CORRECT)
        for u in units
        if u.acceptance is AcceptanceClass.SHARED_ONLY
    ]
    bounds = compute_stratum_bounds(units, units, adjuds, confidence_level=0.95)
    assert bounds[ind_cell].adjudicated_n == 0
    assert bounds[ind_cell].cp_upper is None  # NEVER 0 / benign / nearly-100%
    assert bounds[ind_cell].available is False
    assert bounds[shared_cell].cp_upper is not None
    # The aggregate is unavailable while any populated stratum is unbounded (conservative).
    assert aggregate_bound(bounds) is None


def test_empty_adjudications_all_unavailable():
    units = _population(5, 5)
    bounds = compute_stratum_bounds(units, units, adjudications=(), confidence_level=0.95)
    assert all(b.cp_upper is None for b in bounds.values())
    assert aggregate_bound(bounds) is None
    # to_json states the sentinel explicitly, never a number.
    for b in bounds.values():
        assert b.to_json()["bound_status"] == "bound_unavailable"
        assert b.to_json()["cp_upper"] is None


def test_unadjudicable_missing_duplicate_foreign_never_enter_n():
    units = _population(0, 4)
    shared_cell = (_STRAT.key(), "shared_only")
    ids = [u.claim_id for u in units]
    adjuds = [
        Adjudication(ids[0], Verdict.CORRECT),
        Adjudication(ids[1], Verdict.UNADJUDICABLE),  # excluded from n
        Adjudication(ids[2], Verdict.CORRECT),
        Adjudication(ids[2], Verdict.FALSE_ACCEPT),  # DUPLICATE id → id excluded entirely
        Adjudication("FOREIGN-not-in-population", Verdict.FALSE_ACCEPT),  # foreign → excluded
        # ids[3] is MISSING (never adjudicated) → not in n
    ]
    bounds = compute_stratum_bounds(units, units, adjuds, confidence_level=0.95)
    b = bounds[shared_cell]
    # Only ids[0] survives: unadjudicable, duplicate, foreign, and missing all excluded.
    assert b.adjudicated_n == 1
    assert b.false_accepts == 0
    assert b.population_n == 4
    assert b.cp_upper == pytest.approx(clopper_pearson_upper(0, 1, 0.05))


def test_false_accept_lifts_the_bound():
    units = _population(0, 50)
    shared_cell = (_STRAT.key(), "shared_only")
    adjuds = [Adjudication(u.claim_id, Verdict.CORRECT) for u in units]
    adjuds[0] = Adjudication(units[0].claim_id, Verdict.FALSE_ACCEPT)
    b = compute_stratum_bounds(units, units, adjuds, confidence_level=0.95)[shared_cell]
    assert b.false_accepts == 1
    assert b.cp_upper == pytest.approx(clopper_pearson_upper(1, 50, 0.05))
    assert b.cp_upper is not None
    assert b.cp_upper > clopper_pearson_upper(0, 50, 0.05)  # a failure widens the bound


def test_aggregate_is_population_weighted_not_pooled():
    ind_cell = (_STRAT.key(), "independent")
    shared_cell = (_STRAT.key(), "shared_only")
    # Two cells with DIFFERENT bounds; the aggregate must be the population-weighted mean, not
    # the naive pooled CP over the combined k/n.
    b_ind = StratumBound(population_n=100, adjudicated_n=100, false_accepts=0, cp_upper=0.02)
    b_shared = StratumBound(population_n=300, adjudicated_n=100, false_accepts=1, cp_upper=0.05)
    agg = aggregate_bound({ind_cell: b_ind, shared_cell: b_shared})
    assert agg is not None
    expected = (100 / 400) * 0.02 + (300 / 400) * 0.05
    assert agg.cp_upper == pytest.approx(expected)
    assert agg.population_n == 400


def test_confidence_must_be_a_level():
    units = _population(1, 1)
    with pytest.raises(ValueError):
        compute_stratum_bounds(units, units, adjudications=(), confidence_level=1.5)


# --------------------------------------------------------------------------- #
# FI HE projection.                                                            #
# --------------------------------------------------------------------------- #


def _payload_unit(he, ref, action, body, independent) -> AcceptedPayloadUnit:
    return AcceptedPayloadUnit(
        he_id=he,
        target_ref=ref,
        action=action,
        candidate_body=body,
        independent=independent,
        source_locator=f"akn/.../{he}/main.pdf#{ref}",
    )


def test_fi_projection_types_and_dedup_strata():
    accepted = [
        _payload_unit("HE 1", "1/2000/1", "replace", "aaa", True),
        _payload_unit("HE 1", "1/2000/2", "replace", "bbb", False),
        _payload_unit("HE 2", "9/1999/3", "repeal", "", True),  # body-less independent
    ]
    units = project_units(accepted)
    ind = [u for u in units if u.acceptance is AcceptanceClass.INDEPENDENT]
    shared = [u for u in units if u.acceptance is AcceptanceClass.SHARED_ONLY]
    assert len(ind) == 2 and len(shared) == 1  # stronger stratum wins; disjoint
    # content-addressed claim_id is stable and unique per op.
    assert len({u.claim_id for u in units}) == 3


def test_fi_projection_claim_id_is_content_addressed_and_stable():
    u = _payload_unit("HE 5", "3/2011/7", "replace", "text", False)
    a = project_units([u])[0].claim_id
    b = project_units([u])[0].claim_id
    assert a == b  # stable
    # A change in the candidate body re-keys the claim.
    u2 = _payload_unit("HE 5", "3/2011/7", "replace", "text CHANGED", False)
    assert project_units([u2])[0].claim_id != a


def test_fi_candidate_op_carries_source_body_not_reference():
    u = _payload_unit("HE 5", "3/2011/7", "replace", "the source body", False)
    au = project_units([u])[0]
    assert "the source body" in au.candidate_op  # source reading present
    assert au.candidate_op.startswith("replace 3/2011/7")
    # Structural (body-less) op: candidate is just the op head.
    r = _payload_unit("HE 6", "9/1999/3", "repeal", "", True)
    assert project_units([r])[0].candidate_op == "repeal 9/1999/3"


def test_resolve_sample_sizes_defaults_to_full_population():
    pop = {(_STRAT.key(), "independent"): 156, (_STRAT.key(), "shared_only"): 431}
    # No explicit allocation → audit the whole population (mechanism-neutral default).
    full = resolve_sample_sizes(pop, {"independent": None, "shared_only": None})
    assert full == pop
    # Explicit smaller allocation is honoured and clamped.
    part = resolve_sample_sizes(pop, {"independent": 30, "shared_only": 9999})
    assert part[(_STRAT.key(), "independent")] == 30
    assert part[(_STRAT.key(), "shared_only")] == 431


def test_write_audit_no_adjudications_emits_manifest_and_queue_only(tmp_path):
    accepted = [
        _payload_unit("HE 1", "1/2000/1", "replace", "aaa", True),
        _payload_unit("HE 1", "1/2000/2", "replace", "bbb", False),
        _payload_unit("HE 2", "9/1999/3", "repeal", "", True),
    ]
    out = tmp_path / "audit"
    manifest = write_audit(str(out), accepted, seed=0, requested_sizes={
        "independent": None, "shared_only": None,
    })
    assert (out / "manifest.json").exists()
    assert (out / "queue.jsonl").exists()
    assert not (out / "bounds.json").exists()  # no bounds without adjudications
    bounds_note = manifest["bounds"]
    assert isinstance(bounds_note, str) and "bound_unavailable" in bounds_note
    # The fail-closed residual diagnostic is surfaced (0 for these genuine PDF-source units).
    diagnostics = cast(dict, manifest["diagnostics"])
    assert diagnostics["accepted_unit_pdf_source_unresolved"] == 0
    # Every queue row is leak-free.
    for line in (out / "queue.jsonl").read_text().splitlines():
        assert set(json.loads(line)) == {"audit_id", "source_locator", "candidate_op"}


def test_write_audit_queue_bytes_stable_across_input_permutation(tmp_path):
    accepted = [
        _payload_unit(f"HE {i}", f"{i}/2000/{i}", "replace", f"body{i}", i % 2 == 0)
        for i in range(20)
    ]
    out_a = tmp_path / "a"
    out_b = tmp_path / "b"
    write_audit(str(out_a), accepted, seed=7, requested_sizes={
        "independent": 5, "shared_only": 5,
    })
    permuted = list(accepted)
    random.Random(99).shuffle(permuted)
    write_audit(str(out_b), permuted, seed=7, requested_sizes={
        "independent": 5, "shared_only": 5,
    })
    assert (out_a / "queue.jsonl").read_bytes() == (out_b / "queue.jsonl").read_bytes()
    assert (out_a / "manifest.json").read_bytes() == (out_b / "manifest.json").read_bytes()


def test_fi_bounds_report_with_adjudications(tmp_path):
    accepted = [
        _payload_unit("HE 1", "1/2000/1", "replace", "aaa", True),
        _payload_unit("HE 1", "1/2000/2", "replace", "bbb", True),
        _payload_unit("HE 2", "2/2000/1", "replace", "ccc", False),
        _payload_unit("HE 2", "2/2000/2", "replace", "ddd", False),
    ]
    units = project_units(accepted)
    adjuds = [Adjudication(u.claim_id, Verdict.CORRECT) for u in units]
    report = build_bounds_report(units, units, adjuds, confidence_level=0.95)
    # Two strata, each with a real (report-only) bound now that all are adjudicated.
    strata = cast(list, report["strata"])
    statuses = {
        cast(dict, cast(dict, s)["cell"])["acceptance"]: cast(dict, s)["bound_status"]
        for s in strata
    }
    assert statuses == {"independent": "available", "shared_only": "available"}
    aggregate = cast(dict, report["aggregate"])
    assert aggregate["bound_status"] == "available"

    # Once adjudications are provided, write_audit emits bounds.json.
    out = tmp_path / "audit"
    write_audit(
        str(out), accepted, seed=0,
        requested_sizes={"independent": None, "shared_only": None},
        adjudications=adjuds,
    )
    assert (out / "bounds.json").exists()


# --------------------------------------------------------------------------- #
# Adversarial regressions (the 3 review defects).                             #
# --------------------------------------------------------------------------- #


def test_defect1_unsampled_adjudication_never_enters_n():
    # DEFECT 1: an adjudication for a POPULATION-but-not-SAMPLED audit_id must be FOREIGN —
    # validating against the full population would inflate n/k and fabricate a smaller bound.
    units = _population(0, 10)
    shared_cell = (_STRAT.key(), "shared_only")
    sample = stratified_sample(units, {shared_cell: 3}, seed=0)
    sampled_ids = {u.claim_id for u in sample}
    unsampled = [u for u in units if u.claim_id not in sampled_ids]
    assert len(sample) == 3 and unsampled  # a genuine population/sample split

    adjuds = [
        Adjudication(sample[0].claim_id, Verdict.CORRECT),  # sampled → enters n
        # An UNSAMPLED unit adjudicated a false-accept: MUST be excluded (foreign to the queue).
        Adjudication(unsampled[0].claim_id, Verdict.FALSE_ACCEPT),
    ]
    b = compute_stratum_bounds(units, sample, adjuds, confidence_level=0.95)[shared_cell]
    # Only the SAMPLED adjudication enters n; the unsampled false-accept is discarded.
    assert b.adjudicated_n == 1
    assert b.false_accepts == 0
    assert b.population_n == 10  # coverage still reports the full population
    assert b.cp_upper == pytest.approx(clopper_pearson_upper(0, 1, 0.05))
    # The bug would have produced n=2, k=1 (a fabricated, larger-denominator bound).


def _homograph_key(ref: str) -> str:
    from lawvm.tools.fi_he_ir_compare import _canon_ordinal_homograph_key

    return _canon_ordinal_homograph_key(ref)


def test_defect2_blind_queue_shows_pdf_source_not_xml_reference():
    # DEFECT 2: for a homograph match (XML arabic `11` vs PDF capital-`I` `II`), the accepted
    # unit's candidate/locator must carry the PDF SOURCE target `II`, never the XML-normalized
    # reference `11` — disclosing `11` would leak/correct the answer toward the reference.
    xml_ref = "1062/1979/luku_11"
    pdf_src = "1062/1979/luku_II"
    assert _homograph_key(xml_ref) == _homograph_key(pdf_src)  # they fold to one match key

    exact = (_PayloadExact(target_ref=xml_ref, action="replace", candidate_body="the body"),)
    matched_source_ops = (HEFlatOp(action="replace", target_ref=pdf_src),)
    disp_by_key = {_homograph_key(xml_ref): "reference_exact"}

    units, unresolved = _assemble_accepted_units(
        "HE 233/1998 vp", "akn/.../main.pdf", exact, matched_source_ops, disp_by_key
    )
    assert len(units) == 1 and unresolved == 0
    u = units[0]
    # The accepted unit carries the PDF `II`, NOT the XML `11`.
    assert u.target_ref == pdf_src
    assert u.source_locator.endswith(f"#{pdf_src}")
    assert "luku_11" not in u.source_locator

    # And the leak-free blind queue row exposes the PDF `II`, never the reference `11`.
    row = build_blind_queue(project_units([u]))[0]
    blob = json.dumps(row.to_json())
    assert "luku_II" in blob
    assert "luku_11" not in blob


def test_defect2_residual_fail_closed_when_no_pdf_source_op():
    # RESIDUAL of DEFECT 2: when _matched_pdf_source_ops yields NO PDF op for a payload accepted
    # unit's key, the unit MUST NOT be emitted with the XML target (a reference leak) — it fails
    # CLOSED: excluded from the audit population and counted in the pdf_source_unresolved residual.
    xml_ref = "1062/1979/luku_11"
    exact = (_PayloadExact(target_ref=xml_ref, action="replace", candidate_body="the body"),)
    matched_source_ops: tuple = ()  # the pairing failed → NO PDF source op for the key
    disp_by_key: dict = {}

    units, unresolved = _assemble_accepted_units(
        "HE 233/1998 vp", "akn/.../main.pdf", exact, matched_source_ops, disp_by_key
    )
    # Fails-before (with the `or u.target_ref` fallback): one unit emitted carrying "luku_11".
    # Passes-after: no unit emitted; the exclusion is counted.
    assert units == ()
    assert unresolved == 1
    # In NO case does an emitted unit carry the XML reference target.
    for u in units:
        assert "luku_11" not in u.source_locator
        assert "luku_11" not in u.target_ref


def test_defect3_no_adjudication_run_removes_stale_bounds(tmp_path):
    # DEFECT 3: a no-adjudication rerun into an existing dir must NOT leave a prior numeric
    # bounds.json behind (which would contradict the manifest's bound_unavailable).
    accepted = [
        _payload_unit("HE 1", "1/2000/1", "replace", "aaa", True),
        _payload_unit("HE 2", "2/2000/1", "replace", "bbb", False),
    ]
    out = tmp_path / "audit"
    units = project_units(accepted)
    adjuds = [Adjudication(u.claim_id, Verdict.CORRECT) for u in units]
    # First: an ADJUDICATED run writes bounds.json.
    write_audit(
        str(out), accepted, seed=0,
        requested_sizes={"independent": None, "shared_only": None},
        adjudications=adjuds,
    )
    assert (out / "bounds.json").exists()

    # Then: a NO-adjudication rerun into the SAME dir must leave NO numeric bounds.json.
    manifest = write_audit(
        str(out), accepted, seed=0,
        requested_sizes={"independent": None, "shared_only": None},
    )
    assert not (out / "bounds.json").exists()
    assert "bound_unavailable" in cast(str, manifest["bounds"])
