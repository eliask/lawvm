"""Tests for the typed source-first UK causal baseline manifest."""

from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.tools.uk_causal_baseline import (
    UKBaselineResourceWitness,
    UKCausalBaselineEntry,
    UKCausalBaselineEntryStatus,
    build_uk_causal_baseline_run,
)
from lawvm.tools.uk_divergence_account import (
    UKDivergenceSourceStatus,
    UKDivergenceSourceWitness,
    build_uk_divergence_account_for_snapshots,
)
from lawvm.tools.uk_replay_regime import UKReplayLane, UKReplayRegime

_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]
_DB_PATH = _UK_ARCHIVE

def _account(statute_id: str):
    statute = IRStatute(
        statute_id=statute_id,
        title="Test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="same"),),
        ),
    )
    source = UKDivergenceSourceWitness(
        statute_id=statute_id,
        status=UKDivergenceSourceStatus.PARSED_NONEMPTY,
        locator=f"source:{statute_id}",
    )
    return build_uk_divergence_account_for_snapshots(
        statute,
        statute,
        source=source,
        effect_account=None,
        commensurability=None,
    )

def test_replay_regime_names_source_first_and_legacy_lanes() -> None:
    assert UKReplayRegime.source_first().lane is UKReplayLane.SOURCE_FIRST
    assert UKReplayRegime.source_first().assurance_eligible is True
    assert (
        UKReplayRegime.legacy_diagnostic_v1().lane
        is UKReplayLane.LEGACY_DIAGNOSTIC_V1
    )
    assert UKReplayRegime.legacy_diagnostic_v1().assurance_eligible is False

def test_causal_baseline_is_blocked_when_coordinate_or_effect_account_is_missing(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "uk.farchive"
    archive.write_bytes(b"fixture")
    account = _account("ukpga/test/one")
    run = build_uk_causal_baseline_run(
        statute_ids=("ukpga/test/one",),
        entries=(
            UKCausalBaselineEntry(
                statute_id="ukpga/test/one",
                status=UKCausalBaselineEntryStatus.ACCOUNTED,
                account=account,
            ),
        ),
        resource=UKBaselineResourceWitness.from_path(archive),
    )

    assert run.assurance_eligible is False
    assert "ukpga/test/one:coordinate_noncommensurate" in run.assurance_blockers
    assert "ukpga/test/one:effect_account_incomplete" in run.assurance_blockers
    assert run.to_dict()["run_root"] == run.run_root

def test_causal_baseline_root_is_independent_of_statute_input_order(tmp_path: Path) -> None:
    archive = tmp_path / "uk.farchive"
    archive.write_bytes(b"fixture")
    one = _account("ukpga/test/one")
    two = _account("ukpga/test/two")
    resource = UKBaselineResourceWitness.from_path(archive)
    first = build_uk_causal_baseline_run(
        statute_ids=("ukpga/test/two", "ukpga/test/one"),
        entries=(
            UKCausalBaselineEntry("ukpga/test/two", UKCausalBaselineEntryStatus.ACCOUNTED, two),
            UKCausalBaselineEntry("ukpga/test/one", UKCausalBaselineEntryStatus.ACCOUNTED, one),
        ),
        resource=resource,
        command_line="baseline --ids one two",
    )
    second = build_uk_causal_baseline_run(
        statute_ids=("ukpga/test/one", "ukpga/test/two"),
        entries=(
            UKCausalBaselineEntry("ukpga/test/one", UKCausalBaselineEntryStatus.ACCOUNTED, one),
            UKCausalBaselineEntry("ukpga/test/two", UKCausalBaselineEntryStatus.ACCOUNTED, two),
        ),
        resource=resource,
        command_line="baseline --ids one two",
    )

    assert first.run_root == second.run_root
    assert first.statute_ids == ("ukpga/test/one", "ukpga/test/two")

def test_source_first_collector_drives_v2_production_review(monkeypatch, tmp_path: Path) -> None:
    import scripts.uk_source_first_causal_baseline as baseline

    archive = tmp_path / "uk.farchive"
    archive.write_bytes(b"fixture")
    account = _account("ukpga/test/one")
    calls: list[dict[str, object]] = []

    def fake_dump(statute_id: str, **kwargs: object) -> str:
        calls.append(
            {
                "statute_id": statute_id,
                **{
                    key: ("sink" if key == "divergence_account_out" else value)
                    for key, value in kwargs.items()
                },
            }
        )
        sink = kwargs["divergence_account_out"]
        assert isinstance(sink, list)
        sink.append(account)
        return "review-output"

    monkeypatch.setattr(baseline, "dump_uk_statute", fake_dump)
    run = baseline.collect_source_first_baseline(
        ("ukpga/test/one",),
        db_path=archive,
    )

    assert run.regime.lane is UKReplayLane.SOURCE_FIRST
    assert calls == [
        {
            "statute_id": "ukpga/test/one",
            "compact": True,
            "db_path": archive,
            "comparison_version": "v2",
            "divergence_account_out": "sink",
        }
    ]
    assert run.entries[0].status is UKCausalBaselineEntryStatus.ACCOUNTED

@pytest.mark.skipif(
    not _DB_PATH.exists(), reason="uk_legislation.farchive not present"
)
@pytest.mark.slow
def test_source_first_causal_baseline_real_canary_is_total_and_coordinate_blocked() -> None:
    from scripts.uk_source_first_causal_baseline import collect_source_first_baseline

    run = collect_source_first_baseline(("ukpga/1978/30",), db_path=_DB_PATH)

    assert run.regime.lane is UKReplayLane.SOURCE_FIRST
    assert len(run.entries) == 1
    assert run.entries[0].status is UKCausalBaselineEntryStatus.ACCOUNTED
    assert run.entries[0].account is not None
    assert run.entries[0].account.conservation.partition_ok
    assert run.assurance_eligible is False
    assert "ukpga/1978/30:coordinate_noncommensurate" in run.assurance_blockers
