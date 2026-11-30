"""Per-amendment op dump and diff (``lawvm.tools.op_diff``).

Synthetic cases pin the bucket relation; the corpus cases drive the real FI,
UK and EU compile entries. Corpus cases skip when the archive is absent, which
is not corpus qualification.
"""
import json
from pathlib import Path

import pytest

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.ir import LegalAddress
from lawvm.tools import op_diff
from lawvm.tools.op_diff import (
    UnitRecord,
    build_target_dump,
    classify_unit,
    diff_dumps,
    to_wire,
    unit_id,
)

_REPO = Path(__file__).resolve().parents[1]
_UK_ARCHIVE = _REPO / "data" / "uk_legislation.farchive"
_FI_ARCHIVE = _REPO / "data" / "finlex.farchive"
_EU_ARCHIVE = _REPO / "data" / "eu_cellar.farchive"
_EE_ARCHIVE = _REPO / "data" / "ee_riigiteataja.farchive"

_OP_A = {"action": "repeal", "target": [["section", "1"]]}
_OP_B = {"action": "replace", "target": [["section", "2"]]}
_RES = {"rule_id": "x_rejected", "reason": "no target"}
_OBS = {"rule_id": "x_stage_receipt"}
_OP_EFFECT_A = {**_OP_A, "effect_id": "effect-a"}
_OP_EFFECT_B = {**_OP_B, "effect_id": "effect-b"}
_RES_EFFECT_C = {"effect_id": "effect-c", "rule_id": "x_rejected", "reason": "no target"}


def _rec(ops=(), residuals=(), unit="t|a", observations=()) -> UnitRecord:
    return UnitRecord(
        unit=unit, ops=tuple(ops), residuals=tuple(residuals), observations=tuple(observations)
    )


class TestBuckets:
    def test_same_ops_and_residuals_are_equal(self) -> None:
        assert classify_unit(_rec([_OP_A], [_RES]), _rec([_OP_A], [_RES])) == "equal"

    def test_unbound_residual_does_not_account_for_dropped_op(self) -> None:
        assert classify_unit(_rec([_OP_A, _OP_B]), _rec([_OP_A], [_RES])) == "differ"

    def test_residual_for_another_effect_does_not_account_for_dropped_op(self) -> None:
        assert classify_unit(
            _rec([_OP_EFFECT_A, _OP_EFFECT_B]),
            _rec([_OP_EFFECT_A], [_RES_EFFECT_C]),
        ) == "differ"

    def test_residual_added_with_ops_kept(self) -> None:
        assert classify_unit(_rec([_OP_A]), _rec([_OP_A], [_RES])) == "new_residual"

    def test_new_residual_preserves_prior_residuals_and_operations(self) -> None:
        old_residual = {"rule_id": "x_old", "reason": "existing"}
        new_residual = {"rule_id": "x_new", "reason": "additional"}
        assert classify_unit(
            _rec([_OP_A], [old_residual]),
            _rec([_OP_A], [old_residual, new_residual]),
        ) == "new_residual"

    def test_new_residual_does_not_hide_lost_prior_residual(self) -> None:
        old_residual = {"rule_id": "x_old", "reason": "existing"}
        new_residual = {"rule_id": "x_new", "reason": "unrelated"}
        assert classify_unit(
            _rec([_OP_A], [old_residual]),
            _rec([_OP_A], [new_residual]),
        ) == "differ"

    def test_head_accepts_more(self) -> None:
        assert classify_unit(_rec([_OP_A]), _rec([_OP_A, _OP_B])) == "new_only"

    def test_new_only_does_not_hide_lost_residual(self) -> None:
        assert classify_unit(
            _rec([_OP_A], [_RES]),
            _rec([_OP_A, _OP_B]),
        ) == "differ"

    def test_silently_dropped_op_is_differ(self) -> None:
        # Fewer ops and no new residual: a drop the head does not account for.
        assert classify_unit(_rec([_OP_A, _OP_B]), _rec([_OP_A])) == "differ"

    def test_changed_op_is_differ(self) -> None:
        changed = {**_OP_A, "target": [["section", "9"]]}
        assert classify_unit(_rec([_OP_A]), _rec([changed], [_RES])) == "differ"

    def test_lost_residual_with_same_ops_is_differ(self) -> None:
        assert classify_unit(_rec([_OP_A], [_RES]), _rec([_OP_A])) == "differ"

    def test_duplicate_ops_count_as_a_multiset(self) -> None:
        assert classify_unit(_rec([_OP_A, _OP_A]), _rec([_OP_A], [_RES])) == "differ"
        assert classify_unit(_rec([_OP_A]), _rec([_OP_A, _OP_A])) == "new_only"

    def test_op_turned_into_an_observation_is_differ(self) -> None:
        # An observation row names a drop; it does not account for it.
        assert classify_unit(_rec([_OP_A, _OP_B]), _rec([_OP_A], observations=[_OBS])) == "differ"

    def test_observation_change_alone_is_not_equal(self) -> None:
        assert classify_unit(_rec([_OP_A]), _rec([_OP_A], observations=[_OBS])) == "differ"

    def test_absent_side_is_missing(self) -> None:
        assert classify_unit(None, _rec()) == "missing"
        assert classify_unit(_rec(), None) == "missing"


class TestPopulation:
    def test_every_population_unit_gets_one_bucket(self) -> None:
        base = {"t|a": _rec([_OP_A], unit="t|a"), "t|b": _rec([_OP_B], unit="t|b")}
        head = {"t|a": _rec([_OP_A], unit="t|a"), "t|x": _rec([_OP_A], unit="t|x")}
        result = diff_dumps(["t|a", "t|b", "t|c"], base, head)
        assert [(d.unit, d.bucket) for d in result.deltas] == [
            ("t|a", "equal"),
            ("t|b", "missing"),
            ("t|c", "missing"),
        ]
        assert result.deltas[1].missing_from == ("head",)
        assert result.deltas[2].missing_from == ("base", "head")
        assert [(d.unit, d.bucket) for d in result.outside_deltas] == [("t|x", "missing")]
        assert result.counts() == {
            "equal": 1, "new_residual": 0, "new_only": 0, "differ": 0, "missing": 2,
        }
        assert not result.complete

    def test_outside_population_units_are_compared(self) -> None:
        unattributed = "t|<unattributed>"
        base = {"t|a": _rec([_OP_A]), unattributed: _rec([_OP_A], unit=unattributed)}
        head = {"t|a": _rec([_OP_A]), unattributed: _rec([_OP_A, _OP_B], unit=unattributed)}
        result = diff_dumps(["t|a"], base, head)
        assert result.counts()["equal"] == 1
        assert [(d.unit, d.bucket) for d in result.outside_deltas] == [(unattributed, "new_only")]
        assert not result.complete

    def test_equal_outside_units_keep_the_diff_complete(self) -> None:
        unattributed = "t|<unattributed>"
        both = {"t|a": _rec([_OP_A]), unattributed: _rec([_OP_B], unit=unattributed)}
        assert diff_dumps(["t|a"], both, both).complete

    def test_in_population_difference_is_complete_measurement(self) -> None:
        result = diff_dumps(["t|a"], {"t|a": _rec([_OP_A])}, {"t|a": _rec([_OP_B])})
        assert result.counts()["differ"] == 1
        assert result.complete

    def test_differ_reports_both_sides(self) -> None:
        result = diff_dumps(["t|a"], {"t|a": _rec([_OP_A, _OP_B])}, {"t|a": _rec([_OP_A])})
        (delta,) = result.deltas
        assert delta.bucket == "differ"
        assert delta.base_only_ops == (_OP_B,)
        assert delta.head_only_ops == ()

    def test_listed_act_with_nothing_is_unaccounted(self) -> None:
        dump = build_target_dump(
            "t", ["a", "b"], {"a": [_OP_A], "z": [_OP_B]}, {}
        )
        assert set(dump.units) == {"t|a", "t|b", "t|z"}
        assert dump.unaccounted() == ("b",)

    def test_observations_alone_do_not_account(self) -> None:
        dump = build_target_dump("t", ["a", "b"], {}, {"b": [_RES]}, {"a": [_OBS]})
        assert dump.unaccounted() == ("a",)


class TestWire:
    def test_frozen_mapping_projects_as_a_plain_mapping(self) -> None:
        assert to_wire(FrozenDict({"b": 1, "a": (2,)})) == {"a": [2], "b": 1}

    def test_dataclass_fields_are_projected(self) -> None:
        wire = to_wire(LegalAddress(path=(("section", "1"),)))
        assert wire["path"] == [["section", "1"]]

    def test_unknown_object_fails_loud(self) -> None:
        with pytest.raises(TypeError):
            to_wire(object())


class TestCli:
    def test_failed_target_preserves_the_complete_dump(self, tmp_path: Path) -> None:
        output = tmp_path / "dump.jsonl"
        complete = build_target_dump("t", ["a"], {"a": [_OP_A]}, {})
        op_diff.write_dump(output, "uk", [complete])
        previous = output.read_bytes()

        def interrupted():
            yield build_target_dump("t", ["b"], {"b": [_OP_B]}, {})
            raise ValueError("archive target unreadable")

        with pytest.raises(ValueError, match="archive target unreadable"):
            op_diff.write_dump(output, "uk", interrupted())
        assert output.read_bytes() == previous
        assert list(tmp_path.iterdir()) == [output]

    def test_dump_files_round_trip_through_diff(self, tmp_path: Path) -> None:
        base = build_target_dump("t", ["a", "b"], {"a": [_OP_A], "b": [_OP_A]}, {})
        head = build_target_dump("t", ["a", "b"], {"a": [_OP_A], "b": [_OP_A]}, {"a": [_RES]})
        op_diff.write_dump(tmp_path / "base.jsonl", "uk", [base])
        op_diff.write_dump(tmp_path / "head.jsonl", "uk", [head])
        (tmp_path / "pop.txt").write_text("t|a\nt|b\n", encoding="utf-8")
        rc = op_diff.main(
            [
                "diff",
                "--population", str(tmp_path / "pop.txt"),
                "--out", str(tmp_path / "diff.json"),
                str(tmp_path / "base.jsonl"),
                str(tmp_path / "head.jsonl"),
            ]
        )
        report = json.loads((tmp_path / "diff.json").read_text(encoding="utf-8"))
        assert rc == 0
        assert report["buckets"]["new_residual"] == 1
        assert report["buckets"]["equal"] == 1
        assert [u["unit"] for u in report["units"]] == ["t|a"]

    def test_cli_reports_unbound_cross_effect_drop_as_differ(self, tmp_path: Path) -> None:
        base = build_target_dump(
            "t", ["a"], {"a": [_OP_EFFECT_A, _OP_EFFECT_B]}, {}
        )
        head = build_target_dump("t", ["a"], {"a": [_OP_EFFECT_A]}, {"a": [_RES_EFFECT_C]})
        op_diff.write_dump(tmp_path / "base.jsonl", "uk", [base])
        op_diff.write_dump(tmp_path / "head.jsonl", "uk", [head])
        (tmp_path / "pop.txt").write_text("t|a\n", encoding="utf-8")

        rc = op_diff.main(
            [
                "diff",
                "--population", str(tmp_path / "pop.txt"),
                "--out", str(tmp_path / "diff.json"),
                str(tmp_path / "base.jsonl"),
                str(tmp_path / "head.jsonl"),
            ]
        )
        report = json.loads((tmp_path / "diff.json").read_text(encoding="utf-8"))
        (delta,) = report["units"]
        assert rc == 0
        assert report["buckets"]["differ"] == 1
        assert report["buckets"]["new_residual"] == 0
        assert delta["base_only_ops"] == [_OP_EFFECT_B]
        assert delta["head_only_residuals"] == [_RES_EFFECT_C]

    def test_cli_rejects_concatenated_dump_headers(self, tmp_path: Path) -> None:
        base = build_target_dump("t", ["a"], {"a": [_OP_A]}, {})
        op_diff.write_dump(tmp_path / "base.jsonl", "uk", [base])
        head_path = tmp_path / "head.jsonl"
        op_diff.write_dump(head_path, "uk", [base])
        with head_path.open("a", encoding="utf-8") as stream:
            stream.write(
                json.dumps(
                    {
                        "kind": "header",
                        "frontend": "uk",
                        "source_root": "/another/checkout",
                        "commit": "another-commit",
                    }
                )
                + "\n"
            )
        (tmp_path / "pop.txt").write_text("t|a\n", encoding="utf-8")

        with pytest.raises(ValueError, match="exactly one leading header"):
            op_diff.main(
                [
                    "diff",
                    "--population", str(tmp_path / "pop.txt"),
                    "--out", str(tmp_path / "diff.json"),
                    str(tmp_path / "base.jsonl"),
                    str(head_path),
                ]
            )
        assert not (tmp_path / "diff.json").exists()

    def test_dump_rejects_non_unit_records_after_header(self, tmp_path: Path) -> None:
        dump = tmp_path / "dump.jsonl"
        op_diff.write_dump(dump, "uk", [])
        with dump.open("a", encoding="utf-8") as stream:
            stream.write(
                json.dumps(
                    {
                        "unit": "t|a",
                        "ops": [],
                        "residuals": [],
                        "observations": [],
                    }
                )
                + "\n"
            )

        with pytest.raises(ValueError, match="expected an explicit unit row"):
            op_diff.read_dump(dump)

    def test_changed_outside_unit_fails_the_diff(self, tmp_path: Path) -> None:
        base = build_target_dump("t", ["a"], {"a": [_OP_A], "<unattributed>": [_OP_A]}, {})
        head = build_target_dump("t", ["a"], {"a": [_OP_A], "<unattributed>": [_OP_B]}, {})
        op_diff.write_dump(tmp_path / "base.jsonl", "uk", [base])
        op_diff.write_dump(tmp_path / "head.jsonl", "uk", [head])
        (tmp_path / "pop.txt").write_text("t|a\n", encoding="utf-8")
        rc = op_diff.main(
            ["diff", "--population", str(tmp_path / "pop.txt"), "--out", str(tmp_path / "o.json"),
             str(tmp_path / "base.jsonl"), str(tmp_path / "head.jsonl")]
        )
        report = json.loads((tmp_path / "o.json").read_text(encoding="utf-8"))
        assert rc == 1
        assert report["buckets"]["equal"] == 1
        assert report["outside_population_buckets"]["differ"] == 1

    def test_missing_population_unit_fails_the_diff(self, tmp_path: Path) -> None:
        dump = build_target_dump("t", ["a"], {"a": [_OP_A]}, {})
        op_diff.write_dump(tmp_path / "d.jsonl", "uk", [dump])
        (tmp_path / "pop.txt").write_text("t|a\nt|never\n", encoding="utf-8")
        rc = op_diff.main(
            ["diff", "--population", str(tmp_path / "pop.txt"), "--out", str(tmp_path / "o.json"),
             str(tmp_path / "d.jsonl"), str(tmp_path / "d.jsonl")]
        )
        assert rc == 1


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK archive absent")
class TestUkProductionEntry:
    def test_feed_population_is_compiled_and_accounted(self) -> None:
        target = "ukpga/2020/1"
        population = op_diff.ADAPTERS["uk"].population(target)
        dump = op_diff.ADAPTERS["uk"].dump(target)
        assert population and set(population) <= set(dump.units)
        assert all(u.startswith(f"{target}|") for u in population)
        assert dump.unaccounted() == ()
        ops = [op for rec in dump.units.values() for op in rec.ops]
        assert ops and all("sequence" not in op for op in ops)
        rows = [r for rec in dump.units.values() for r in rec.residuals]
        assert not any(r.get("rule_id") == "uk_effect_source_pathology_classified" for r in rows)
        assert not any(
            r.get("rule_id") == "uk_manual_compile_frontier_classified"
            and r.get("manual_compile_status") == "unclassified_frontier"
            for r in rows
        )

    def test_silently_emptied_effects_leave_their_act_unaccounted(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The lowering returns [] and records nothing for every effect of one
        # affecting act. Replay then emits only the no-ops backstop and an
        # unclassified frontier row per effect; neither is an account.
        import lawvm.uk_legislation.uk_amendment_replay as uk_replay

        dropped = "uksi/2022/357"
        real = uk_replay.compile_effect_to_ir_ops

        def lowering(effect, *args, **kwargs):  # noqa: ANN001, ANN202
            if effect.affecting_act_id == dropped:
                return []
            return real(effect, *args, **kwargs)

        monkeypatch.setattr(uk_replay, "compile_effect_to_ir_ops", lowering)
        dump = op_diff.ADAPTERS["uk"].dump("ukpga/2020/1")
        assert dump.unaccounted() == (dropped,)
        record = dump.units[unit_id("ukpga/2020/1", dropped)]
        assert {r["rule_id"] for r in record.observations} >= {
            "uk_effect_lowering_no_ops_rejected",
            "uk_manual_compile_frontier_classified",
        }

    def test_two_dumps_of_one_revision_are_all_equal(self) -> None:
        target = "ukpga/2020/1"
        a = op_diff.ADAPTERS["uk"].dump(target)
        b = op_diff.ADAPTERS["uk"].dump(target)
        result = diff_dumps(op_diff.ADAPTERS["uk"].population(target), a.units, b.units)
        assert result.counts()["equal"] == len(result.population) > 0


def test_eu_dump_and_population_refuse_a_target_outside_the_frozen_closure() -> None:
    for read in (op_diff.ADAPTERS["eu"].dump, op_diff.ADAPTERS["eu"].population):
        with pytest.raises(ValueError, match="no frozen amendment closure"):
            read("32007R1547")


@pytest.mark.skipif(not _EU_ARCHIVE.exists(), reason="EU archive absent")
class TestEuProductionEntry:
    def test_accession_act_without_operations_retains_its_blocking_residual(self) -> None:
        dump = op_diff.ADAPTERS["eu"].dump("32008R0402")
        assert dump.population == ("32013R0519",)
        record = dump.units[unit_id("32008R0402", "32013R0519")]
        assert not record.ops
        assert [(r["rule_id"], r["blocking"]) for r in record.residuals] == [
            ("eu_fmx4_grammar_unclassified_provision", True)
        ]
        assert dump.unaccounted() == ()

    def test_lowered_closure_is_accounted(self) -> None:
        dump = op_diff.ADAPTERS["eu"].dump("32009R0754")
        assert dump.population and dump.unaccounted() == ()
        assert unit_id("32009R0754", dump.population[0]) in dump.units


@pytest.mark.skipif(not _FI_ARCHIVE.exists(), reason="Finlex archive absent")
class TestFiProductionEntry:
    def test_checked_structural_replace_is_the_amendments_operation(self) -> None:
        # 2011/1287 <- 2012/232 "muutetaan ... 5 \u00a7" is installed by the checked
        # structural route, which emits no LegalOperation.
        dump = op_diff.ADAPTERS["fi"].dump("2011/1287")
        record = dump.units[unit_id("2011/1287", "2012/232")]
        assert [op["sink"] for op in record.ops] == ["checked_member"]
        assert dump.unaccounted() == ()
        assert all(r.get("role") != "observation" for r in record.residuals)
        assert record.observations

    def test_typed_whole_statute_refusal_withholds_every_listed_amendment(self) -> None:
        dump = op_diff.ADAPTERS["fi"].dump("1999/731")
        assert dump.population
        assert dump.unaccounted() == ()
        for act in dump.population:
            refusals = [
                r for r in dump.units[unit_id("1999/731", act)].residuals
                if r["sink"] == "replay_refused"
            ]
            assert [r["refusal"] for r in refusals] == [
                "FinlandParentOutsideCompositionOutcomeRefusal"
            ]


class TestEeArchiveOnlyAccess:
    def test_access_is_restored_after_the_window(self) -> None:
        import lawvm.estonia.acquisition.rt_defaults  # noqa: F401
        from lawvm.estonia.rt_source_access import get_rt_source_access

        before = get_rt_source_access()
        with op_diff._ee_archive_only_access():
            assert get_rt_source_access() is not before
        assert get_rt_source_access() is before

    def test_access_is_restored_when_the_window_raises(self) -> None:
        import lawvm.estonia.acquisition.rt_defaults  # noqa: F401
        from lawvm.estonia.rt_source_access import get_rt_source_access

        before = get_rt_source_access()
        with pytest.raises(RuntimeError):
            with op_diff._ee_archive_only_access():
                raise RuntimeError("replay failed")
        assert get_rt_source_access() is before

    def test_a_miss_raises_instead_of_fetching(self) -> None:
        from lawvm.estonia.rt_source_access import fetch_rt_xml

        class EmptyArchive:
            def get(self, _url: str) -> None:
                return None

        with op_diff._ee_archive_only_access():
            with pytest.raises(RuntimeError, match="archive-only"):
                fetch_rt_xml("123", EmptyArchive())


@pytest.mark.skipif(not _EE_ARCHIVE.exists(), reason="Riigi Teataja archive absent")
def test_ee_cli_population_reads_the_cited_acts_before_replay(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from lawvm.estonia import replay
    from lawvm.tools.cli import main

    target = "184444@2002-09-01@184444"
    targets = tmp_path / "targets.txt"
    targets.write_text(target + "\n", encoding="utf-8")
    population = tmp_path / "population.txt"

    def unavailable_replay(*_args: str, **_kwargs: str) -> None:
        raise AssertionError("population reached replay")

    monkeypatch.setattr(replay, "replay_ee_to_pit", unavailable_replay)
    monkeypatch.setattr(
        "sys.argv",
        ["lawvm", "op-diff", "population", "--frontend", "ee", "--targets", str(targets),
         "--out", str(population)],
    )

    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 0
    assert population.read_text(encoding="utf-8").splitlines() == [
        f"{target}|ee/171515",
        f"{target}|ee/177120",
    ]


@pytest.mark.skipif(not _EE_ARCHIVE.exists(), reason="Riigi Teataja archive absent")
def test_ee_gate_retains_listed_acts_when_the_returned_replay_omits_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace

    from farchive import Farchive

    from lawvm.estonia import replay
    from lawvm.tools.ctsf_gate_corpus import unaccounted_amendments

    native = replay.replay_ee_to_pit

    def lose_amendments(
        base: str, *, as_of: str, archive: Farchive, oracle_id: str,
    ) -> replay.EEPitResult:
        result = native(base, as_of=as_of, archive=archive, oracle_id=oracle_id)
        assert result.pair_plan is not None
        result.pair_plan = replace(result.pair_plan, amendments_to_apply=(), oracle_refs=())
        result.compiled_ops = ()
        result.adjudications.clear()
        result.apply_filter_result = None
        return result

    target = "184444@2002-09-01@184444"
    assert unaccounted_amendments("estonia", anchors=[target]) == ()
    monkeypatch.setattr(replay, "replay_ee_to_pit", lose_amendments)
    assert [row.amendment for row in unaccounted_amendments("estonia", anchors=[target])] == [
        "ee/171515", "ee/177120",
    ]
