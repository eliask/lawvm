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
from lawvm.contracts import WireValue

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


@requires_eu
def test_json_distinguishes_checked_archive_from_unavailable_archive(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    from lawvm.tools.cli import main

    for name in ("real", "ee", "uk", "eu", "nz", "no", "se", "us"):
        monkeypatch.setattr(gate, f"{name}_anchor_corpus_available", lambda: False)

    def report(available: bool):
        lane = gate._UnaccountedLane("eu", lambda: available, lambda: ("32008R0402",))
        monkeypatch.setattr(gate, "_unaccounted_lanes", lambda: {"european_union": lane})
        monkeypatch.setattr("sys.argv", ["lawvm", "ctsf-gate", "--json"])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 0
        return json.loads(capsys.readouterr().out)

    checked = report(True)
    absent = report(False)
    assert checked["unaccounted_amendments"] == absent["unaccounted_amendments"] == []
    assert checked["amendment_coverage"]["european_union"]["coverage_status"] == "checked"
    [row] = checked["amendment_coverage"]["european_union"]["anchors"]
    assert row["anchor"] == "32008R0402"
    assert row["amending_acts"]
    assert absent["amendment_coverage"]["european_union"] == {
        "coverage_status": "archive_unavailable", "anchors": [],
    }


def test_checked_empty_amending_population_is_a_checked_anchor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def dump(target: str) -> op_diff.TargetDump:
        return op_diff.build_target_dump(target, (), {}, {})

    monkeypatch.setitem(
        op_diff.ADAPTERS, "fake", op_diff.FrontendAdapter(population=lambda t: (), dump=dump),
    )
    _only_lane(monkeypatch, "fake", ("statute/9",))
    report: dict[str, WireValue] = {}
    assert gate._fold_unaccounted_into_rc(0, json_mode=True, json_report=report) == 0
    assert report["amendment_coverage"] == {
        "test_jurisdiction": {
            "coverage_status": "checked",
            "anchors": [{"anchor": "statute/9", "coverage_status": "checked", "amending_acts": []}],
        },
    }


@requires_uk
@pytest.mark.parametrize("hide_feed", [False, True])
def test_uk_coverage_distinguishes_a_missing_feed_from_a_published_empty_feed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], hide_feed: bool,
) -> None:
    from farchive import Farchive

    from lawvm.tools.cli import main

    work = "ukpga/2020/1" if hide_feed else "uksi/2012/1206"
    original_get = Farchive.get
    hidden = set()

    def get_feed(archive, locator, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
        if f"/changes/affected/{work}/" in locator:
            hidden.add(locator)
            return None
        return original_get(archive, locator, *args, **kwargs)

    if hide_feed:
        monkeypatch.setattr(Farchive, "get", get_feed)
    for name in ("real", "ee", "uk", "eu", "nz", "no", "se", "us"):
        monkeypatch.setattr(gate, f"{name}_anchor_corpus_available", lambda: False)
    _only_lane(monkeypatch, "uk", (work,))
    monkeypatch.setattr("sys.argv", ["lawvm", "ctsf-gate", "--json"])
    with pytest.raises(SystemExit) as exc:
        main()
    report = json.loads(capsys.readouterr().out)
    coverage = report["amendment_coverage"]["test_jurisdiction"]
    assert report["unaccounted_amendments"] == []
    if hide_feed:
        assert len(hidden) == 5
        assert exc.value.code == 1
        assert coverage["coverage_status"] == "incomplete"
        row, = coverage["anchors"]
        assert row["anchor"] == work and row["coverage_status"] == "unavailable"
        assert "payload bytes were missing" in row["reason"]
    else:
        assert exc.value.code == 0
        assert coverage == {
            "coverage_status": "checked",
            "anchors": [{"anchor": work, "coverage_status": "checked", "amending_acts": []}],
        }


@pytest.mark.skipif(not (_DATA / "ee_riigiteataja.farchive").exists(), reason="EE archive absent")
@pytest.mark.parametrize(
    ("sid", "original", "original_day", "consolidated", "as_of", "act", "has_oracle_body", "later"),
    [
        ("1000509", "115032011010", "2011-03-18", "101092011004", "2011-09-04", "101092011002", True, None),
        ("1000509", "115032011010", "2011-03-18", "101092011004", "2011-09-04", "101092011002", False, None),
        ("1022254", "110052014034", "2014-05-10", "102092014007", "2014-09-05", "102092014005", True,
         ("125112014029", "2014-11-28", "125112014022")),
    ],
)
def test_estonian_coverage_is_bound_to_the_actual_scoring_attempt(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    sid: str, original: str, original_day: str, consolidated: str, as_of: str,
    act: str, has_oracle_body: bool, later: tuple[str, str, str] | None,
) -> None:
    from dataclasses import replace

    from lawvm.core.ctsf_corpus_cache import clear_all_corpus_caches
    from lawvm.estonia import replay
    from lawvm.tools import ee_anchor_manifest
    from lawvm.tools.cli import main

    anchor = f"{original}@{as_of}@{consolidated}"
    # Keep the published group and its original–consolidation comparisons independent of the returned plan.
    refs = [
        ee_anchor_manifest.EEAnchorRef(sid, original, original_day, has_body=True),
        ee_anchor_manifest.EEAnchorRef(sid, consolidated, as_of, has_body=has_oracle_body),
    ]
    if later:
        refs.append(ee_anchor_manifest.EEAnchorRef(sid, later[0], later[1], has_body=True))
    monkeypatch.setattr(ee_anchor_manifest, "_build_anchor_index", lambda archive: {sid: refs})
    monkeypatch.setattr(gate, "REAL_ANCHOR_EE_CORPUS_SIDS", (sid,))
    monkeypatch.setattr(gate, "load_ee_baseline", lambda path=None: {sid: {}})
    for name in ("real", "ee", "uk", "eu", "nz", "no", "se", "us"):
        monkeypatch.setattr(
            gate, f"{name}_anchor_corpus_available", lambda name=name: name == "ee",
        )

    attempts = []
    native = replay.replay_ee_to_pit

    def omit_amendment(base_id, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
        result = native(base_id, *args, **kwargs)
        attempts.append((base_id, result.as_of, result.oracle_id))
        if result.oracle_id != consolidated:
            return result
        assert result.pair_plan is not None
        result.pair_plan = replace(result.pair_plan, amendments_to_apply=(), oracle_refs=())
        result.compiled_ops = ()
        result.adjudications.clear()
        result.apply_filter_result = None
        return result

    monkeypatch.setattr(replay, "replay_ee_to_pit", omit_amendment)
    monkeypatch.setattr("sys.argv", ["lawvm", "ctsf-gate", "--json"])
    clear_all_corpus_caches()
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 1
        report = json.loads(capsys.readouterr().out)
    finally:
        clear_all_corpus_caches()

    coverage = report["amendment_coverage"]["estonia"]
    if has_oracle_body:
        expected_attempts = [(original, as_of, consolidated)]
        expected_anchors = [{"anchor": anchor, "coverage_status": "missing_amendments", "amending_acts": [f"ee/{act}"]}]
        if later:
            later_oracle, later_day, later_act = later
            expected_attempts.append((original, later_day, later_oracle))
            expected_anchors.append({
                "anchor": f"{original}@{later_day}@{later_oracle}", "coverage_status": "checked",
                "amending_acts": [f"ee/{act}", f"ee/{later_act}"],
            })
        assert attempts == expected_attempts
        assert coverage == {
            "coverage_status": "missing_amendments",
            "anchors": expected_anchors,
        }
        assert [row["amendment"] for row in report["unaccounted_amendments"]] == [f"ee/{act}"]
    else:
        assert attempts == []
        assert coverage["coverage_status"] == "incomplete"
        assert [(row["anchor"], row["coverage_status"]) for row in coverage["anchors"]] == [
            (anchor, "unscorable"), (sid, "unavailable"),
        ]
        assert report["unaccounted_amendments"] == []


@pytest.mark.skipif(not (_DATA / "ee_riigiteataja.farchive").exists(), reason="EE archive absent")
@pytest.mark.parametrize(
    "change", ["skip", "duplicate_score", "foreign_score", "unbound_score", "duplicate_attempt"],
)
def test_estonian_coverage_reconciles_every_declared_window(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], change: str,
) -> None:
    from dataclasses import replace

    from lawvm.core.ctsf_corpus_cache import clear_all_corpus_caches
    from lawvm.tools import ee_anchor_manifest
    from lawvm.tools.cli import main

    sid, base = "1022254", "110052014034"
    first, last = "102092014007", "125112014029"
    first_day, last_day = "2014-09-05", "2014-11-28"
    refs = [
        ee_anchor_manifest.EEAnchorRef(sid, base, "2014-05-10", has_body=True),
        ee_anchor_manifest.EEAnchorRef(sid, first, first_day, has_body=True),
        ee_anchor_manifest.EEAnchorRef(sid, last, last_day, has_body=True),
    ]
    monkeypatch.setattr(ee_anchor_manifest, "_build_anchor_index", lambda archive: {sid: refs})
    monkeypatch.setattr(gate, "REAL_ANCHOR_EE_CORPUS_SIDS", (sid,))
    monkeypatch.setattr(gate, "load_ee_baseline", lambda path=None: {sid: {}})
    for name in ("real", "ee", "uk", "eu", "nz", "no", "se", "us"):
        monkeypatch.setattr(
            gate, f"{name}_anchor_corpus_available", lambda name=name: name == "ee",
        )

    native = ee_anchor_manifest._attribute_anchor_refs

    def alter_scores(grupi_id, declared, *, archive, observe_replay):  # noqa: ANN001, ANN202
        if change == "skip":
            return native(
                grupi_id, [ref for ref in declared if ref.akt_viide != first],
                archive=archive, observe_replay=observe_replay,
            )

        def capture(ref, attempt, score):  # noqa: ANN001, ANN202
            observe_replay(ref, attempt, score)
            if change == "duplicate_attempt" and ref.akt_viide == first:
                observe_replay(ref, attempt, score)

        attribution = native(grupi_id, declared, archive=archive, observe_replay=capture)
        early, late = attribution.anchors
        if change == "duplicate_score":
            return replace(attribution, anchors=(early, early, late))
        if change == "foreign_score":
            return replace(attribution, anchors=(replace(early, version_tag="130092020007"), late))
        if change == "unbound_score":
            return replace(attribution, anchors=(replace(early, replay_text=late.replay_text), late))
        return attribution

    monkeypatch.setattr(ee_anchor_manifest, "_attribute_anchor_refs", alter_scores)
    monkeypatch.setattr("sys.argv", ["lawvm", "ctsf-gate", "--json"])
    clear_all_corpus_caches()
    try:
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 1
        report = json.loads(capsys.readouterr().out)
    finally:
        clear_all_corpus_caches()

    coverage = report["amendment_coverage"]["estonia"]
    assert coverage["coverage_status"] == "incomplete"
    early, late, *extra = coverage["anchors"]
    assert early["anchor"] == f"{base}@{first_day}@{first}"
    assert early["coverage_status"] == "unavailable"
    assert late == {
        "anchor": f"{base}@{last_day}@{last}", "coverage_status": "checked",
        "amending_acts": ["ee/102092014005", "ee/125112014022"],
    }
    if change == "foreign_score":
        assert [(row["anchor"], row["coverage_status"]) for row in extra] == [
            (f"{base}@{first_day}@130092020007", "unavailable"),
        ]
    else:
        assert not extra
