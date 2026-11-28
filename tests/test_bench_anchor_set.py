"""Tests for BenchAnchorSet + the residual-set diff report (task T7).

The module under test is EXPERIMENTAL report-only, NOT a correctness/merge gate
(Sol wave review 2026-07-16 §T7). These tests exercise the report's typed
partitioning behaviour; a ``passed`` result is a telemetry signal, never a
benign-change certification or merge/replay authority.
"""

import json
from pathlib import Path

import pytest

from lawvm.core.bench_anchor_set import (
    BenchAnchorSet,
    MovementAdjudication,
    ResidualSet,
    StateLossAdjudication,
    UnitResidualRecord,
    diff_residual_sets,
)
from lawvm.tools.bench_residual_gate import (
    parse_adjudications,
    parse_residual_set,
    render_report,
    run_gate,
)

def _anchor(**overrides: object) -> BenchAnchorSet:
    base: dict[str, object] = dict(
        source_bundle_hash="sb-hash-1",
        oracle_manifestation_hash="om-hash-1",
        oracle_zip_id="finlex-2026-07-15",
        statute_ids=("1978/734", "1889/39"),
        pit_queries=("1978/734@2026-01-01", "1889/39@2026-01-01"),
        scorer_profile="ctsf-v0",
        code_revision="deadbeef",
        source_snapshot="src-snap-1",
        selection_horizon="latest",
        authority_regime="fi-strict",
        policy_fingerprint="policy-1",
        profile_fingerprint="profile-1",
        denominators={"scored": 2},
        exclusions=("no_truth:9999/1",),
        diagnostic_registry_root="reg-root-1",
    )
    base.update(overrides)
    return BenchAnchorSet(**base)  # ty: ignore[invalid-argument-type]


def _rec(sid: str, *, verdict: dict[str, int] | None = None, live: int = 3, structural: float | None = 0.0) -> UnitResidualRecord:
    return UnitResidualRecord(
        sid=sid,
        verdict=verdict or {},
        live_state_count=live,
        structural_err=structural,
    )


# --------------------------------------------------------------------------
# BenchAnchorSet identity
# --------------------------------------------------------------------------


def test_anchor_set_id_is_deterministic_and_order_independent() -> None:
    a = _anchor(statute_ids=("1978/734", "1889/39"))
    b = _anchor(statute_ids=("1889/39", "1978/734"))  # reordered
    assert a.anchor_set_id() == b.anchor_set_id()
    assert a.anchor_set_id().startswith("anchor:")


def test_anchor_set_id_changes_when_any_coordinate_moves() -> None:
    base = _anchor()
    for field, value in (
        ("oracle_manifestation_hash", "om-hash-2"),
        ("oracle_zip_id", "finlex-2026-07-22"),
        ("source_snapshot", "src-snap-2"),
        ("authority_regime", "fi-lenient"),
        ("diagnostic_registry_root", "reg-root-2"),
    ):
        moved = _anchor(**{field: value})
        assert moved.anchor_set_id() != base.anchor_set_id(), field


def test_anchor_set_rejects_missing_identity_field() -> None:
    with pytest.raises(ValueError, match="missing required identity field"):
        _anchor(oracle_zip_id="  ")


def test_anchor_set_rejects_empty_and_duplicate_statutes() -> None:
    with pytest.raises(ValueError, match="non-empty"):
        _anchor(statute_ids=())
    with pytest.raises(ValueError, match="duplicates"):
        _anchor(statute_ids=("x", "x"))


# --------------------------------------------------------------------------
# Report signal: failure families
# --------------------------------------------------------------------------


def test_new_replay_bug_fails() -> None:
    anchor = _anchor(statute_ids=("s1",), pit_queries=())
    base = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={"replay_bug": 0}),))
    head = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={"replay_bug": 1}),))
    diff = diff_residual_sets(base, head)
    assert not diff.passed()
    assert [f.reason for f in diff.failures] == ["replay_bug"]


def test_new_unknown_fails() -> None:
    anchor = _anchor(statute_ids=("s1",), pit_queries=())
    base = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={"unknown": 0}),))
    head = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={"unknown": 2}),))
    diff = diff_residual_sets(base, head)
    assert not diff.passed()
    assert diff.failures[0].reason == "unknown"


# --------------------------------------------------------------------------
# Report signal: Sol §C — a benign movement with no source witness is still `unknown`
# --------------------------------------------------------------------------


def test_unwitnessed_benign_movement_is_unknown_failure() -> None:
    anchor = _anchor(statute_ids=("s1",), pit_queries=())
    base = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={"oracle_editorial_pathology": 0}),))
    head = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={"oracle_editorial_pathology": 1}),))
    diff = diff_residual_sets(base, head)  # no adjudication
    assert not diff.passed()
    assert diff.failures[0].reason == "unwitnessed_movement"


def test_witnessed_benign_movement_passes_as_typed_movement() -> None:
    anchor = _anchor(statute_ids=("s1",), pit_queries=())
    base = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={"oracle_editorial_pathology": 0}),))
    head = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={"oracle_editorial_pathology": 1}),))
    diff = diff_residual_sets(
        base,
        head,
        movement_adjudications=(
            MovementAdjudication(
                sid="s1",
                family="oracle_editorial_pathology",
                label="oracle_newer",
                source_witness="oracle version 2026/178 eff 2026-04-01 > as-of",
            ),
        ),
    )
    assert diff.passed()
    assert len(diff.movements) == 1
    assert diff.movements[0].label == "oracle_newer"


# --------------------------------------------------------------------------
# Report signal: over-repeal — legal state disappearing is forbidden by default
# --------------------------------------------------------------------------


def test_over_repeal_fails_even_with_no_new_replay_bug() -> None:
    anchor = _anchor(statute_ids=("s1",), pit_queries=())
    base = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={}, live=5),))
    head = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={}, live=3),))  # 2 units vanished
    diff = diff_residual_sets(base, head)
    assert not diff.passed()
    assert diff.failures[0].reason == "over_repeal"


def test_over_repeal_passes_with_witnessed_repeal() -> None:
    anchor = _anchor(statute_ids=("s1",), pit_queries=())
    base = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={}, live=5),))
    head = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={}, live=3),))
    diff = diff_residual_sets(
        base,
        head,
        state_loss_adjudications=(
            StateLossAdjudication(sid="s1", source_witness="act 2026/12 §3 repeals §§4-5"),
        ),
    )
    assert diff.passed()


def test_over_retention_is_safe() -> None:
    # Live state GROWING (over-retention) is the safe wrong — never a failure.
    anchor = _anchor(statute_ids=("s1",), pit_queries=())
    base = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={}, live=3),))
    head = ResidualSet(anchor_set=anchor, records=(_rec("s1", verdict={}, live=5),))
    diff = diff_residual_sets(base, head)
    assert diff.passed()


# --------------------------------------------------------------------------
# Report signal: frozen-anchor discipline
# --------------------------------------------------------------------------


def test_anchor_set_mismatch_fails_closed() -> None:
    base = ResidualSet(anchor_set=_anchor(oracle_zip_id="z1"), records=(_rec("1978/734"), _rec("1889/39")))
    head = ResidualSet(anchor_set=_anchor(oracle_zip_id="z2"), records=(_rec("1978/734"), _rec("1889/39")))
    diff = diff_residual_sets(base, head)
    assert not diff.passed()
    assert diff.failures[0].reason == "anchor_set_mismatch"


def test_coverage_mismatch_against_frozen_population_fails() -> None:
    anchor = _anchor()  # statute_ids = 2 units
    base = ResidualSet(anchor_set=anchor, records=(_rec("1978/734"), _rec("1889/39")))
    head = ResidualSet(anchor_set=anchor, records=(_rec("1978/734"),))  # dropped a unit
    diff = diff_residual_sets(base, head)
    assert not diff.passed()
    assert any(f.reason == "anchor_coverage_mismatch" for f in diff.failures)


# --------------------------------------------------------------------------
# THE headline fixture: scalar WORSENS but gate PASSES (drift robustness)
# --------------------------------------------------------------------------


def test_scalar_worsens_but_only_witnessed_oracle_movement_passes() -> None:
    """The johtolause-style case: the number goes UP (worse) against a drifted
    oracle, but the only residual movement is a witnessed oracle-newer / editorial
    residual — no new replay_bug, no over-repeal — so the experimental report is
    PASS (report-only; not a benign-change certification)."""
    anchor = _anchor(statute_ids=("1978/734", "1889/39"), pit_queries=())
    base = ResidualSet(
        anchor_set=anchor,
        records=(
            _rec("1978/734", verdict={"oracle_editorial_pathology": 1}, live=10, structural=0.0466),
            _rec("1889/39", verdict={}, live=8, structural=0.0),
        ),
    )
    head = ResidualSet(
        anchor_set=anchor,
        records=(
            # structural error rose 0.0466 -> 0.1200 (WORSE) and a second editorial
            # residual appeared — but it is oracle-newer content, witnessed below.
            _rec("1978/734", verdict={"oracle_editorial_pathology": 2}, live=10, structural=0.1200),
            _rec("1889/39", verdict={}, live=8, structural=0.0),
        ),
    )
    diff = diff_residual_sets(
        base,
        head,
        movement_adjudications=(
            MovementAdjudication(
                sid="1978/734",
                family="oracle_editorial_pathology",
                label="oracle_newer",
                source_witness="oracle rezip 2026-07-22 embedded newer 2026/178 wording",
            ),
        ),
    )
    assert diff.passed(), [f.detail for f in diff.failures]
    # scalar telemetry proves the number WORSENED while the gate still passed
    assert diff.scalar_telemetry.delta_err is not None
    assert diff.scalar_telemetry.delta_err > 0
    assert "1978/734" in diff.scalar_telemetry.worsened_units
    assert len(diff.movements) == 1


# --------------------------------------------------------------------------
# Validation of the adjudication carriers
# --------------------------------------------------------------------------


def test_movement_adjudication_rejects_failure_family() -> None:
    with pytest.raises(ValueError, match="benign movement family"):
        MovementAdjudication(sid="s1", family="replay_bug", label="editorial", source_witness="x")


def test_movement_adjudication_rejects_empty_witness() -> None:
    with pytest.raises(ValueError, match="empty"):
        MovementAdjudication(
            sid="s1", family="oracle_editorial_pathology", label="editorial", source_witness=" "
        )


def test_unit_record_rejects_family_outside_taxonomy() -> None:
    with pytest.raises(ValueError, match="outside the unified taxonomy"):
        UnitResidualRecord(sid="s1", verdict={"made_up_family": 1}, live_state_count=1)


# --------------------------------------------------------------------------
# The CLI tool (JSON round-trip + exit codes)
# --------------------------------------------------------------------------


def _anchor_json() -> dict[str, object]:
    return {
        "source_bundle_hash": "sb-hash-1",
        "oracle_manifestation_hash": "om-hash-1",
        "oracle_zip_id": "finlex-2026-07-15",
        "statute_ids": ["s1"],
        "pit_queries": [],
        "scorer_profile": "ctsf-v0",
        "code_revision": "deadbeef",
        "source_snapshot": "src-snap-1",
        "selection_horizon": "latest",
        "authority_regime": "fi-strict",
        "policy_fingerprint": "policy-1",
        "profile_fingerprint": "profile-1",
        "denominators": {"scored": 1},
        "exclusions": [],
        "diagnostic_registry_root": "reg-root-1",
    }


def test_parse_residual_set_round_trip() -> None:
    payload = {
        "anchor_set": _anchor_json(),
        "records": [
            {"sid": "s1", "verdict": {"replay_bug": 1}, "live_state_count": 3, "structural_err": 0.1}
        ],
    }
    rset = parse_residual_set(payload)
    assert rset.records[0].count("replay_bug") == 1
    assert rset.records[0].structural_err == pytest.approx(0.1)


def test_parse_adjudications_empty() -> None:
    movements, losses = parse_adjudications(None)
    assert movements == ()
    assert losses == ()


def test_run_gate_pass_and_fail(tmp_path: Path) -> None:
    base_payload = {
        "anchor_set": _anchor_json(),
        "records": [{"sid": "s1", "verdict": {"replay_bug": 0}, "live_state_count": 3}],
    }
    head_pass = {
        "anchor_set": _anchor_json(),
        "records": [{"sid": "s1", "verdict": {"replay_bug": 0}, "live_state_count": 3}],
    }
    head_fail = {
        "anchor_set": _anchor_json(),
        "records": [{"sid": "s1", "verdict": {"replay_bug": 1}, "live_state_count": 3}],
    }
    base_file = tmp_path / "base.json"
    base_file.write_text(json.dumps(base_payload), encoding="utf-8")
    pass_file = tmp_path / "pass.json"
    pass_file.write_text(json.dumps(head_pass), encoding="utf-8")
    fail_file = tmp_path / "fail.json"
    fail_file.write_text(json.dumps(head_fail), encoding="utf-8")

    assert run_gate(base_file, pass_file, None) == 0
    assert run_gate(base_file, fail_file, None) == 1


def test_render_report_marks_scalar_telemetry_only() -> None:
    anchor = _anchor(statute_ids=("s1",), pit_queries=())
    base = ResidualSet(anchor_set=anchor, records=(_rec("s1", structural=0.01),))
    head = ResidualSet(anchor_set=anchor, records=(_rec("s1", structural=0.20),))
    diff = diff_residual_sets(base, head)
    lines = render_report(diff)
    assert any("TELEMETRY ONLY" in line for line in lines)
    assert any(line == "RESULT: PASS" for line in lines)


def test_render_report_leads_with_experimental_report_only_banner() -> None:
    # Claim boundary (Sol §T7): the printed report must state up-front that it is
    # experimental report-only and a PASS is NOT a benign-change certification /
    # merge authority. This is a report, not a correctness gate.
    anchor = _anchor(statute_ids=("s1",), pit_queries=())
    base = ResidualSet(anchor_set=anchor, records=(_rec("s1", structural=0.01),))
    head = ResidualSet(anchor_set=anchor, records=(_rec("s1", structural=0.20),))
    lines = render_report(diff_residual_sets(base, head))
    assert "EXPERIMENTAL report-only" in lines[0]
    assert "NOT a correctness/merge gate" in lines[0]


def test_repairs_needed_ledger_records_the_five_sol_defects() -> None:
    # The typed-residual defect ledger is what keeps this module report-only; it
    # must remain present (and complete) until the bindings are repaired.
    from lawvm.core.bench_anchor_set import REPAIRS_NEEDED

    ids = {entry["id"] for entry in REPAIRS_NEEDED}
    assert ids == {"a", "b", "c", "d", "e"}
    assert all(entry["defect"] and entry["detail"] for entry in REPAIRS_NEEDED)
