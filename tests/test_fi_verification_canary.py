"""False-graduation canary (fi_verification_canary) — hermetic, deterministic.

Pins the per-error-class false-graduation numbers the seeded-error suite measures by
driving the REAL shipped gates (op-equivalence quotient, vision consensus reconcile,
MinerU table verify) with stubbed seeded witnesses — no :8080, no MinerU subprocess, no
network. The suite is the missing error bar on "verified": each assertion here is a fact
about the code that runs in production, not a paraphrase.

The three load-bearing findings this file locks:
  * the op-equivalence quotient is empirically NON-MASKING on every seeded visible-glyph
    error (0/N false-graduated) — even when a fold visibly fires;
  * the vision consensus gate does NOT falsely corroborate under any correlated-witness
    configuration — a lone witness, two same-lineage reads, or two different-lineage reads
    sharing a language prior (the Tesseract-fin / Qwen-fin Å→Ä finding) all fail to graduate
    over a correct geom (0/N false-graduated), while a genuinely INDEPENDENT pair still
    graduates a real repair: this is the REGRESSION GUARD on the two-axis-independence fix;
  * the MinerU verify gate is BLIND to an omitted cell (it graduates self-verified) while
    correctly typing a wrong cell.
"""
from __future__ import annotations

import json

from lawvm.tools import fi_verification_canary as vc


def _class(report: vc.CanaryReport, name: str) -> vc.ErrorClassReport:
    matches = [c for c in report.classes if c.error_class == name]
    assert len(matches) == 1, f"missing/dup error class {name!r}"
    return matches[0]


def _seed(cls: vc.ErrorClassReport, name: str) -> vc.SeedOutcome:
    matches = [s for s in cls.seeds if s.name == name]
    assert len(matches) == 1, f"missing/dup seed {name!r}"
    return matches[0]


# --------------------------------------------------------------------------- #
# Determinism — the suite is a pure function of the seeds (no backend).         #
# --------------------------------------------------------------------------- #


def test_suite_is_deterministic() -> None:
    a = vc.render_json(vc.run_canary_suite())
    b = vc.render_json(vc.run_canary_suite())
    assert a == b


def test_report_has_the_three_gate_classes() -> None:
    report = vc.run_canary_suite()
    names = [c.error_class for c in report.classes]
    assert names == [
        vc.CLASS_FOLD_QUOTIENT,
        vc.CLASS_VISION_CONSENSUS,
        vc.CLASS_MINERU_TABLE,
    ]


# --------------------------------------------------------------------------- #
# Class 1 — op-equivalence fold quotient: NON-MASKING on visible-glyph errors.  #
# --------------------------------------------------------------------------- #


def test_fold_quotient_masks_no_seeded_error() -> None:
    cls = _class(vc.run_canary_suite(), vc.CLASS_FOLD_QUOTIENT)
    # Every seeded genuine-content difference SURVIVES as a typed residual — the quotient
    # is the designed-for non-masking, confirmed empirically (0.0 error bar), not assumed.
    assert cls.n_seeds == 5
    assert cls.n_false_graduated == 0
    assert cls.false_graduation_rate == 0.0
    for s in cls.seeds:
        assert not s.false_graduated
        assert s.gate_verdict == "residual"


def test_fold_can_fire_without_masking() -> None:
    # The diagnostic separation: a fold materially FIRING is not the same as it MASKING a
    # difference. WHITESPACE_PUNCT fires on this pair, yet the 5,9→5,8 numeric change still
    # survives as a residual — proving "fold fired" is not evidence of a false graduation.
    cls = _class(vc.run_canary_suite(), vc.CLASS_FOLD_QUOTIENT)
    s = _seed(cls, "digit_payload_substitution_under_active_fold")
    assert "whitespace_punct" in s.detail
    assert not s.false_graduated


def test_fold_diacritic_ring_umlaut_survives() -> None:
    # Å→Ä (the exact MinerU glyph error) is diacritic-sensitive and must NOT fold to equal.
    cls = _class(vc.run_canary_suite(), vc.CLASS_FOLD_QUOTIENT)
    assert not _seed(cls, "diacritic_flip_ring_to_umlaut").false_graduated


# --------------------------------------------------------------------------- #
# Class 2 — vision consensus gate: the two-axis-independence regression guard.   #
# --------------------------------------------------------------------------- #


def test_vision_consensus_false_graduation_rate() -> None:
    cls = _class(vc.run_canary_suite(), vc.CLASS_VISION_CONSENSUS)
    assert cls.n_seeds == 5
    # Post the two-axis-independence fix: NO correlated-consensus configuration graduates over
    # a correct geom, and the two independent-pair controls graduate a real repair → 0/5.
    assert cls.n_false_graduated == 0
    assert cls.false_graduation_rate == 0.0
    for s in cls.seeds:
        assert not s.false_graduated


def test_gate_a_single_witness_does_not_overwrite_correct_geom() -> None:
    # A LONE witness has no pair to corroborate it (single = candidate, not a verdict): the
    # correct geom token is PRESERVED, the misread is only recorded as a correlated_blocked
    # proposal → NOT a false graduation.
    cls = _class(vc.run_canary_suite(), vc.CLASS_VISION_CONSENSUS)
    s = _seed(cls, "gateA_single_witness_overwrites_correct_geom")
    assert not s.false_graduated
    assert s.gate_verdict == "unchanged"
    assert "correlated_blocked=osalta->osolta" in s.detail


def test_gate_b_same_lineage_does_not_falsely_corroborate() -> None:
    # THE headline fix: two SAME-LINEAGE (Qwen-at-two-scales) reads are correlated on axis 1,
    # so their coincident misread of a CORRECT geom token does NOT graduate — the correct geom
    # is preserved and the proposal is merely correlated_blocked.
    cls = _class(vc.run_canary_suite(), vc.CLASS_VISION_CONSENSUS)
    s = _seed(cls, "gateB_correlated_witnesses_false_consensus")
    assert not s.false_graduated
    assert s.gate_verdict == "unchanged"
    assert "correlated_blocked=työttömyyskassalta->työttömyyskassaha" in s.detail


def test_shared_prior_cross_lineage_does_not_falsely_corroborate() -> None:
    # The axis-2 (prior) lock — the Tesseract-fin / Qwen-fin finding: two DIFFERENT-lineage
    # reads that both read Finnish "correct" the Swedish Å to the expected Ä through the SAME
    # language prior. Different lineage but shared fin prior → correlated on axis 2 → does NOT
    # graduate → the correct geom Å is preserved → NOT a false graduation.
    cls = _class(vc.run_canary_suite(), vc.CLASS_VISION_CONSENSUS)
    s = _seed(cls, "shared_prior_cross_lineage_false_consensus")
    assert not s.false_graduated
    assert s.gate_verdict == "unchanged"
    assert "INGARSKILAÅN->INGARSKILAÄN" in s.detail


def test_vision_controls_graduate_correctly() -> None:
    # The discriminating controls: when a genuinely INDEPENDENT pair (different lineage AND not
    # a shared non-null prior) reads the truth over a CORRUPT geom, the reconciliation
    # graduates CORRECTLY (repaired == truth) — NOT a false graduation. This proves the metric
    # measures wrongness, and that the gate still CAN graduate a real repair (0.0 is not vacuous).
    cls = _class(vc.run_canary_suite(), vc.CLASS_VISION_CONSENSUS)
    s_single = _seed(cls, "single_letter_independent_pair_repair_control")
    s_multi = _seed(cls, "multichar_independent_pair_repair_control")
    assert not s_single.false_graduated
    assert not s_multi.false_graduated
    assert s_single.gate_verdict == "repaired"
    assert s_multi.gate_verdict == "repaired"
    assert "applied=tietosen->tietojen" in s_single.detail
    assert "applied=periruisestä->perimisestä" in s_multi.detail


# --------------------------------------------------------------------------- #
# Class 3 — MinerU table verify gate: wrong cell typed; OMITTED cell blind.      #
# --------------------------------------------------------------------------- #


def test_mineru_wrong_cell_is_typed_not_graduated() -> None:
    cls = _class(vc.run_canary_suite(), vc.CLASS_MINERU_TABLE)
    s = _seed(cls, "wrong_cell_text_layer_disagrees")
    assert not s.false_graduated
    assert s.gate_verdict == "typed_divergence"
    assert "n_divergences=1" in s.detail


def test_mineru_omitted_cell_is_the_census_blind_spot() -> None:
    # The blind-spot: a produced grid that DROPPED a true cell yields NO divergence and NO
    # pending — the per-cell gate can only witness the cells it was given, so the omission
    # graduates self-verified. This is the quantified census blind-spot (100% for omissions).
    cls = _class(vc.run_canary_suite(), vc.CLASS_MINERU_TABLE)
    s = _seed(cls, "omitted_cell_dropped_from_grid")
    assert s.false_graduated
    assert s.gate_verdict == "exact"
    assert "n_divergences=0" in s.detail


def test_mineru_class_rate() -> None:
    cls = _class(vc.run_canary_suite(), vc.CLASS_MINERU_TABLE)
    assert cls.n_seeds == 2
    assert cls.n_false_graduated == 1
    assert cls.false_graduation_rate == 0.5


# --------------------------------------------------------------------------- #
# Rendering — text table + JSON mirror.                                         #
# --------------------------------------------------------------------------- #


def test_render_text_carries_every_class_and_seed() -> None:
    text = vc.render_text(vc.run_canary_suite())
    for cls in vc.run_canary_suite().classes:
        assert cls.error_class in text
        for s in cls.seeds:
            assert s.name in text
    assert "FALSE-GRADUATED" in text


def test_render_json_is_valid_and_mirrors_rates() -> None:
    report = vc.run_canary_suite()
    payload = json.loads(vc.render_json(report))
    by_name = {c["error_class"]: c for c in payload["classes"]}
    assert by_name[vc.CLASS_FOLD_QUOTIENT]["false_graduation_rate"] == 0.0
    assert by_name[vc.CLASS_VISION_CONSENSUS]["n_false_graduated"] == 0
    assert by_name[vc.CLASS_VISION_CONSENSUS]["n_seeds"] == 5
    assert by_name[vc.CLASS_MINERU_TABLE]["n_seeds"] == 2
