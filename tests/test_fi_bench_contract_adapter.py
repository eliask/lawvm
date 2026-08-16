"""Finland bench comparator → unified contract BenchUnitResult."""

from __future__ import annotations

from collections import Counter
from types import SimpleNamespace

import pytest

from lawvm.core.bench_comparator_registry import (
    get_bench_comparator,
    has_bench_comparator,
)
from lawvm.core.bench_contract import (
    BenchStatus,
    check_residue_reconciliation,
)
from lawvm.finland.effect_terminal_account import FiSvEffectTerminalCoverage
from lawvm.tools import bench


class _DummyReplay:
    def serialize_text(self) -> str:
        return "foo"


def _patch_replay(monkeypatch) -> None:
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda *a, **k: (_DummyReplay(), Counter()),
    )
    monkeypatch.setattr(bench, "is_known_missing_source", lambda _sid: False)


def test_fi_comparator_registered() -> None:
    assert has_bench_comparator("fi")
    assert get_bench_comparator("fi") is bench.fi_bench_unit_result


def test_fi_adapter_scored_maps_axes_and_residue(monkeypatch) -> None:
    _patch_replay(monkeypatch)
    monkeypatch.setattr(
        bench,
        "_semantic_section_score",
        lambda *a, **k: bench._BenchSemanticScore(
            structural_similarity=0.8,
            adjusted_levenshtein_similarity=0.95,
            event_counts=Counter({"unit_missing_left": 3, "facet_removed": 1}),
            penalized_event_counts=Counter({"unit_missing_left": 2}),
        ),
    )

    result = bench.fi_bench_unit_result("2000/1")

    assert result.bench_unit_status is BenchStatus.SCORED
    assert result.structural_err == pytest.approx(0.2)
    assert result.text_err == pytest.approx(0.05)
    # Residue comes from the PENALIZED events, not all events.
    assert dict(result.residue_buckets) == {"unit_missing_left": 2}
    assert result.headline_error() == pytest.approx(0.2)  # worst-of
    check_residue_reconciliation(result)


def test_fi_adapter_scored_preserves_checkpoint_witnesses(monkeypatch) -> None:
    from lawvm.replay_adjudication import OracleCommensurabilityStatus

    monkeypatch.setattr(bench, "is_known_missing_source", lambda _sid: False)
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda *a, **k: (
            SimpleNamespace(
                source_adjudication=SimpleNamespace(
                    oracle_suspect="",
                    commensurability=SimpleNamespace(
                        language="fi",
                        status=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
                        checkpoint_proof=SimpleNamespace(
                            proof_id="fi.oracle_checkpoint.proof.v1:2000/1:test"
                        ),
                    ),
                )
            ),
            Counter(),
        ),
    )
    monkeypatch.setattr(
        bench,
        "_semantic_section_score",
        lambda *a, **k: bench._BenchSemanticScore(
            structural_similarity=1.0,
            adjusted_levenshtein_similarity=1.0,
            event_counts=Counter(),
            penalized_event_counts=Counter(),
        ),
    )

    result = bench.fi_bench_unit_result("2000/1")

    assert result.bench_unit_status is BenchStatus.SCORED
    assert (
        "oracle_commensurability:EXACT_COMMENSURATE" in result.witnesses
    )
    assert (
        "oracle_checkpoint_proof:fi.oracle_checkpoint.proof.v1:2000/1:test"
        in result.witnesses
    )


def test_fi_adapter_perfect_has_empty_residue(monkeypatch) -> None:
    _patch_replay(monkeypatch)
    monkeypatch.setattr(
        bench,
        "_semantic_section_score",
        lambda *a, **k: bench._BenchSemanticScore(
            structural_similarity=1.0,
            adjusted_levenshtein_similarity=1.0,
            event_counts=Counter({"facet_removed": 1}),  # neutralized — not penalized
            penalized_event_counts=Counter(),
        ),
    )

    result = bench.fi_bench_unit_result("2000/1")
    assert result.structural_err == 0.0
    assert dict(result.residue_buckets) == {}
    check_residue_reconciliation(result)  # no phantom residue


def test_fi_adapter_no_text_score_leaves_text_axis_unattempted(monkeypatch) -> None:
    _patch_replay(monkeypatch)
    monkeypatch.setattr(
        bench,
        "_semantic_section_score",
        lambda *a, **k: bench._BenchSemanticScore(
            structural_similarity=0.9,
            adjusted_levenshtein_similarity=-1.0,  # not computed
            event_counts=Counter(),
            penalized_event_counts=Counter({"wording_text_changed": 1}),
        ),
    )

    result = bench.fi_bench_unit_result("2000/1")
    assert result.structural_err == pytest.approx(0.1)
    assert result.text_err is None
    assert result.headline_error() == pytest.approx(0.1)


def test_fi_adapter_fast_path_has_no_structural_axis(monkeypatch) -> None:
    _patch_replay(monkeypatch)
    monkeypatch.setattr(bench, "_lev_sim_fast", lambda _sid, _master, *, lang="fi": 0.9)

    result = bench.fi_bench_unit_result("2000/1", fast=True)
    assert result.bench_unit_status is BenchStatus.SCORED
    assert result.structural_err is None
    assert result.text_err == pytest.approx(0.1)


def test_fi_adapter_no_truth_is_non_scored(monkeypatch) -> None:
    _patch_replay(monkeypatch)
    monkeypatch.setattr(
        bench,
        "_semantic_section_score",
        lambda *a, **k: bench._BenchSemanticScore(
            structural_similarity=-1.0,
            adjusted_levenshtein_similarity=-1.0,
            event_counts=Counter(),
            penalized_event_counts=Counter(),
        ),
    )
    result = bench.fi_bench_unit_result("2000/1")
    assert result.bench_unit_status is BenchStatus.NO_TRUTH
    assert result.structural_err is None


def test_fi_adapter_source_unavailable(monkeypatch) -> None:
    monkeypatch.setattr(bench, "is_known_missing_source", lambda _sid: True)
    result = bench.fi_bench_unit_result("1987/182")
    assert result.bench_unit_status is BenchStatus.SOURCE_UNAVAILABLE


def test_fi_adapter_crash_is_failure(monkeypatch) -> None:
    monkeypatch.setattr(bench, "is_known_missing_source", lambda _sid: False)

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(bench, "_run_replay_with_bench_warning_capture", boom)
    result = bench.fi_bench_unit_result("2000/1")
    assert result.bench_unit_status is BenchStatus.CRASH
    assert result.is_failure
    assert result.witnesses == ("boom",)


def test_fi_adapter_typed_selection_blocker_is_non_scored(monkeypatch) -> None:
    from lawvm.core.bench_contract import BenchStatus
    from lawvm.finland.amendment_selection import AmendmentSourcePathology
    from lawvm.finland.replay_pipeline import BlockingAmendmentSelectionResiduals

    residual = AmendmentSourcePathology(
        rule_id="fi_cross_act_commencement_target_unqualified",
        family="temporal_recovery",
        phase="acquisition",
        reason="annex target is not source-qualified",
        amendment_id="2000/588",
        blocking=True,
        source_snippet="liitteen 3 kohdan 1 voimaantulosäännös",
    )
    blocker = BlockingAmendmentSelectionResiduals((residual,))
    monkeypatch.setattr(bench, "is_known_missing_source", lambda _sid: False)
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda *args, **kwargs: (_ for _ in ()).throw(blocker),
    )

    result = bench.fi_bench_unit_result("1998/238")

    assert result.bench_unit_status is BenchStatus.BLOCKED_RESIDUAL
    assert not result.is_failure
    assert result.witnesses == (
        "bench_blocked_residual:fi_cross_act_commencement_target_unqualified",
    )


def test_fi_adapter_section_diff_flag_residue(monkeypatch) -> None:
    """A penalized section with no events still gets typed residue (no silent error)."""
    _patch_replay(monkeypatch)
    monkeypatch.setattr(
        bench,
        "_semantic_section_score",
        lambda *a, **k: bench._BenchSemanticScore(
            structural_similarity=0.5,
            adjusted_levenshtein_similarity=-1.0,
            event_counts=Counter(),
            penalized_event_counts=Counter({"section_diff_structural": 1}),
        ),
    )
    result = bench.fi_bench_unit_result("2000/1")
    assert result.structural_err == pytest.approx(0.5)
    assert dict(result.residue_buckets) == {"section_diff_structural": 1}
    check_residue_reconciliation(result)


def test_fi_adapter_sv_passes_expression_language_to_replay_and_score(monkeypatch) -> None:
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(bench, "is_known_missing_source", lambda _sid: False)

    def replay(*args, **kwargs):
        calls.append(("replay", kwargs["lang"]))
        return _DummyReplay(), Counter()

    monkeypatch.setattr(bench, "_run_replay_with_bench_warning_capture", replay)

    def score(*args, **kwargs):
        calls.append(("score", kwargs["lang"]))
        return bench._BenchSemanticScore(
            structural_similarity=1.0,
            adjusted_levenshtein_similarity=1.0,
            event_counts=Counter(),
            penalized_event_counts=Counter(),
        )

    monkeypatch.setattr(bench, "_semantic_section_score", score)

    result = bench.fi_bench_unit_result("2000/1", lang="sv")

    assert result.bench_unit_status is BenchStatus.SCORED
    assert calls == [("replay", "sv"), ("score", "sv")]


def test_fi_adapter_sv_maps_uncommensurate_checkpoint_to_non_score(monkeypatch) -> None:
    _patch_replay(monkeypatch)
    monkeypatch.setattr(
        bench,
        "_sv_oracle_commensurability",
        lambda _master, diagnostics: (
            "SV_ORACLE_OLDER",
            Counter({"oracle_commensurability:SV_ORACLE_OLDER": 1}),
        ),
    )

    result = bench.fi_bench_unit_result("2000/1", lang="sv")

    assert result.bench_unit_status is BenchStatus.ORACLE_STALE
    assert result.structural_err is None


def test_fi_adapter_sv_rejects_incomplete_terminal_coverage(monkeypatch) -> None:
    coverage = FiSvEffectTerminalCoverage(
        expected_occurrence_count=2,
        terminal_row_count=1,
        source_occurrence_count=2,
        rejected_occurrence_count=0,
        orphan_audit_count=0,
        rejected_terminal_count=0,
        orphan_terminal_count=0,
        closed_status_count=1,
        duplicate_source_keys=(),
        duplicate_terminal_keys=(),
        missing_source_keys=("effect:2",),
        complete=False,
    )
    master = SimpleNamespace(
        products=SimpleNamespace(fi_sv_effect_terminal_coverage=coverage),
    )
    monkeypatch.setattr(bench, "is_known_missing_source", lambda _sid: False)
    monkeypatch.setattr(
        bench,
        "_run_replay_with_bench_warning_capture",
        lambda *args, **kwargs: (master, Counter()),
    )
    monkeypatch.setattr(
        bench,
        "_semantic_section_score",
        lambda *args, **kwargs: pytest.fail("incomplete coverage must gate before scoring"),
    )

    result = bench.fi_bench_unit_result("2000/1", lang="sv")

    assert result.bench_unit_status is BenchStatus.NO_TRUTH
    assert any("fi_sv_terminal_coverage:incomplete" in witness for witness in result.witnesses)


def test_sv_terminal_coverage_rollup_exposes_typed_status_partition() -> None:
    from lawvm.finland.effect_terminal_account import FiSvEffectTerminalStatus

    coverage = FiSvEffectTerminalCoverage(
        expected_occurrence_count=2,
        terminal_row_count=2,
        source_occurrence_count=2,
        rejected_occurrence_count=0,
        orphan_audit_count=0,
        rejected_terminal_count=0,
        orphan_terminal_count=0,
        closed_status_count=2,
        duplicate_source_keys=(),
        duplicate_terminal_keys=(),
        missing_source_keys=(),
        complete=True,
        status_counts=(
            (FiSvEffectTerminalStatus.APPLIED_PAYLOAD_FREE, 1),
            (FiSvEffectTerminalStatus.APPLIED_WITH_EXACT_SV_PAYLOAD, 1),
        ),
    )

    status, diagnostics = bench._sv_terminal_coverage(
        SimpleNamespace(
            products=SimpleNamespace(fi_sv_effect_terminal_coverage=coverage)
        ),
        Counter(),
    )

    assert status is None
    assert diagnostics["fi_sv_terminal_status:APPLIED_PAYLOAD_FREE"] == 1
    assert diagnostics["fi_sv_terminal_status:APPLIED_WITH_EXACT_SV_PAYLOAD"] == 1
