"""CTSF unaccounted-amendment check.

An amending act that a parser-independent list names for an anchor statute,
and that contributes no operation and no typed residual to it, fails the gate
with no baseline; observation rows the compiler emits whatever happened do not
count. The frozen EU closure for 32012R0923 includes a corrigendum with no
account. The accession amendment of 32008R0402 has a blocking grammar
diagnostic that accounts for the amendment even though it contributes no
operation.
"""
import json
from pathlib import Path

import pytest

from lawvm.tools import ctsf_gate_corpus as gate
from lawvm.tools import op_diff

_DATA = Path(__file__).resolve().parents[1] / "data"
requires_eu = pytest.mark.skipif(
    not (_DATA / "eu_cellar.farchive").exists(), reason="EU archive absent"
)
requires_uk = pytest.mark.skipif(
    not (_DATA / "uk_legislation.farchive").exists(), reason="UK archive absent"
)


def _only_lane(monkeypatch: pytest.MonkeyPatch, frontend: str, anchors: tuple[str, ...]) -> None:
    lane = gate._UnaccountedLane(frontend, lambda: True, lambda: anchors)
    monkeypatch.setattr(gate, "_unaccounted_lanes", lambda: {"test_jurisdiction": lane})


def test_every_data_backed_frontend_with_a_list_has_a_lane() -> None:
    lanes = gate._unaccounted_lanes()
    assert {lane.frontend for lane in lanes.values()} == {"fi", "ee", "uk", "nz", "no", "se", "eu"}
    for lane in lanes.values():
        assert lane.frontend in op_diff.ADAPTERS


def test_synthetic_unaccounted_act_fails_the_fold(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def dump(target: str) -> op_diff.TargetDump:
        return op_diff.build_target_dump(target, ["act/1", "act/2"], {"act/1": [{"a": 1}]}, {})

    monkeypatch.setitem(
        op_diff.ADAPTERS, "fake", op_diff.FrontendAdapter(population=lambda t: (), dump=dump)
    )
    _only_lane(monkeypatch, "fake", ("statute/9",))
    assert gate._fold_unaccounted_into_rc(0, json_mode=False) == 1
    out = capsys.readouterr().out
    assert "verdict: FAIL" in out
    assert "statute/9: act/2" in out
    assert "act/1" not in out


def test_residual_alone_accounts_for_an_act(monkeypatch: pytest.MonkeyPatch) -> None:
    def dump(target: str) -> op_diff.TargetDump:
        return op_diff.build_target_dump(target, ["act/1"], {}, {"act/1": [{"rule_id": "r"}]})

    monkeypatch.setitem(
        op_diff.ADAPTERS, "fake", op_diff.FrontendAdapter(population=lambda t: (), dump=dump)
    )
    _only_lane(monkeypatch, "fake", ("statute/9",))
    assert gate._fold_unaccounted_into_rc(0, json_mode=True) == 0


@requires_eu
def test_real_dropped_eu_amendment_fails_through_the_gate_fold(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    found = gate.unaccounted_amendments("european_union", anchors=["32012R0923"])
    assert [(r.anchor, r.amendment) for r in found] == [("32012R0923", "32012R0923R(24)")]
    _only_lane(monkeypatch, "eu", ("32012R0923",))
    assert gate._fold_unaccounted_into_rc(0, json_mode=False) == 1
    assert "32012R0923: 32012R0923R(24)" in capsys.readouterr().out


@requires_eu
def test_public_json_gate_names_the_real_missing_amendment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from lawvm.tools.cli import main

    for name in (
        "real", "ee", "uk", "eu", "nz", "no", "se", "us",
    ):
        monkeypatch.setattr(gate, f"{name}_anchor_corpus_available", lambda: False)
    lane = gate._UnaccountedLane("eu", lambda: True, lambda: ("32012R0923",))
    monkeypatch.setattr(gate, "_unaccounted_lanes", lambda: {"european_union": lane})
    monkeypatch.setattr("sys.argv", ["lawvm", "ctsf-gate", "--json"])

    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    report = json.loads(capsys.readouterr().out)
    assert report["verdict"] == "PASS"
    assert report["verdict_jurisdiction"] == "finland"
    assert report["command_exit_code"] == exc.value.code
    assert report["unaccounted_amendments"] == [
        {
            "rule_id": "ctsf.unaccounted_amendment",
            "jurisdiction": "european_union",
            "anchor": "32012R0923",
            "amendment": "32012R0923R(24)",
        }
    ]


@requires_eu
@pytest.mark.parametrize("anchor", ["32008R0402", "32009R0754"])
def test_accounted_eu_base_passes(monkeypatch: pytest.MonkeyPatch, anchor: str) -> None:
    assert gate.unaccounted_amendments("european_union", anchors=[anchor]) == ()
    _only_lane(monkeypatch, "eu", (anchor,))
    assert gate._fold_unaccounted_into_rc(0, json_mode=True) == 0


@requires_uk
def test_silently_emptied_uk_lowering_fails_through_the_gate_fold(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Every effect of one affecting act lowers to [] with no recorded reason.
    # compile_ops_for_statute then emits only the no-ops backstop and an
    # unclassified manual-frontier row for each, which account for nothing.
    import lawvm.uk_legislation.uk_amendment_replay as uk_replay

    dropped = "uksi/2022/357"
    real = uk_replay.compile_effect_to_ir_ops

    def lowering(effect, *args, **kwargs):  # noqa: ANN001, ANN202
        if effect.affecting_act_id == dropped:
            return []
        return real(effect, *args, **kwargs)

    monkeypatch.setattr(uk_replay, "compile_effect_to_ir_ops", lowering)
    found = gate.unaccounted_amendments("united_kingdom", anchors=["ukpga/2020/1"])
    assert [(r.anchor, r.amendment) for r in found] == [("ukpga/2020/1", dropped)]
    _only_lane(monkeypatch, "uk", ("ukpga/2020/1",))
    assert gate._fold_unaccounted_into_rc(0, json_mode=False) == 1
    assert f"ukpga/2020/1: {dropped}" in capsys.readouterr().out


@requires_uk
def test_source_range_expansion_cannot_account_for_missing_operations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline

    target, amender = "ukpga/1971/38", "ukpga/2022/35"
    adapter = op_diff.ADAPTERS["uk"]
    unit = op_diff.unit_id(target, amender)
    before = adapter.dump(target).units[unit]
    assert len(before.ops) == 2
    assert any(
        row["rule_id"] == "uk_effect_source_payload_sibling_range_expanded"
        for row in before.observations
    )
    assert not before.residuals

    compile_ops = UKReplayPipeline.compile_ops_for_statute

    def omit_amender(self, *args, **kwargs):
        return [
            op for op in compile_ops(self, *args, **kwargs)
            if op.source is None or op.source.statute_id != amender
        ]

    monkeypatch.setattr(UKReplayPipeline, "compile_ops_for_statute", omit_amender)
    missing = gate.unaccounted_amendments("united_kingdom", anchors=[target])
    assert amender in {row.amendment for row in missing}


@requires_uk
def test_unmodified_uk_anchor_passes() -> None:
    assert gate.unaccounted_amendments("united_kingdom", anchors=["ukpga/2020/1"]) == ()
