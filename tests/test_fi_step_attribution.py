from pathlib import Path
from types import SimpleNamespace

from lawvm.core.phase_result import Finding
from lawvm.tools.step_attribution import (
    StepAttributionFailure,
    StepAttributionResult,
    _print_single,
    _run_corpus,
    _run_single,
    _save_corpus_csv,
    _section_keys_from_recovery_findings,
)

def test_section_keys_from_recovery_findings_uses_section_scoped_detail() -> None:
    findings = [
        SimpleNamespace(
            kind="APPLY.UNCOVERED_BODY_RECOVERY",
            detail={
                "target_unit_kind": "section",
                "target_norm": "14",
                "target_chapter": "5",
            },
        ),
        SimpleNamespace(
            kind="APPLY.FALLBACK_WHOLE_SECTION_REPLACE",
            detail={
                "target_unit_kind": "section",
                "target_norm": "21 a",
            },
        ),
    ]

    assert _section_keys_from_recovery_findings(findings) == {
        "chapter:5/section:14",
        "section:21a",
    }


def test_section_keys_from_recovery_findings_ignores_nonsection_and_unknown() -> None:
    findings = [
        SimpleNamespace(
            kind="APPLY.UNCOVERED_BODY_RECOVERY",
            detail={
                "target_unit_kind": "chapter",
                "target_norm": "5",
            },
        ),
        SimpleNamespace(
            kind="APPLY.LEGACY_DISPATCH_FALLBACK",
            detail={
                "target_unit_kind": "section",
                "target_norm": "14",
            },
        ),
    ]

    assert _section_keys_from_recovery_findings(findings) == set()


def test_run_single_attributes_frozen_recovery_detail_on_production_path(monkeypatch) -> None:
    """The full attribution path must retain a typed finding's section key."""
    finding = Finding(
        kind="APPLY.UNCOVERED_BODY_RECOVERY",
        role="obligation",
        stage="apply",
        detail={
            "target_unit_kind": "section",
            "target_norm": "14",
            "target_chapter": "5",
        },
        source_statute="2020/100",
        blocking=True,
    )
    fake_master = SimpleNamespace(
        source_adjudication=None,
        findings=(finding,),
        materialized_state=SimpleNamespace(ir=object()),
    )

    def _fake_call_replay_xml(*_args, **_kwargs):
        return fake_master

    monkeypatch.setattr(
        "lawvm.finland.replay_request.call_replay_xml",
        _fake_call_replay_xml,
    )
    monkeypatch.setattr("lawvm.finland.corpus.get_ground_truth_tree", lambda _sid: object())
    monkeypatch.setattr(
        "lawvm.tools.step_attribution._extract_replay_sections",
        lambda _ir: {},
    )
    monkeypatch.setattr(
        "lawvm.tools.step_attribution._extract_oracle_sections",
        lambda _root: {"chapter:5/section:14": object()},
    )
    monkeypatch.setattr(
        "lawvm.tools.step_attribution.reconcile_unique_unscoped_aliases",
        lambda replay, oracle: (replay, oracle),
    )

    result = _run_single("2020/100", verbose=True)

    assert result.error == ""
    assert result.attr_extraction_pct == 100.0
    assert result.section_results[0].has_recovery_finding is True


def test_print_single_omits_recovered_split(capsys) -> None:
    result = StepAttributionResult(
        statute_id="2000/1",
        n_amendments=1,
        n_compiled_ops=3,
        n_canonical_ops=3,
        n_failed_ops=1,
        n_sections_match=2,
        n_content_drift=1,
        n_replay_extra=0,
        n_replay_missing=0,
        n_sections_total=3,
        overall_score=0.9,
        attr_extraction_pct=100.0,
        attr_application_pct=0.0,
        attr_oracle_pct=0.0,
        attr_unknown_pct=0.0,
    )

    _print_single(result, verbose=False)
    out = capsys.readouterr().out

    assert "Compilation   : 3 canonical  1 failed" in out
    assert "recovered" not in out


def test_save_corpus_csv_omits_n_recovered_ops(tmp_path: Path) -> None:
    result = StepAttributionResult(
        statute_id="2000/1",
        n_amendments=1,
        n_compiled_ops=3,
        n_canonical_ops=3,
        n_failed_ops=1,
        n_sections_match=2,
        n_content_drift=1,
        n_replay_extra=0,
        n_replay_missing=0,
        n_sections_total=3,
        overall_score=0.9,
        attr_extraction_pct=100.0,
        attr_application_pct=0.0,
        attr_oracle_pct=0.0,
        attr_unknown_pct=0.0,
    )
    path = tmp_path / "step_attr.csv"

    _save_corpus_csv([result], path)

    header = path.read_text().splitlines()[0]
    assert "n_recovered_ops" not in header


def test_step_attribution_failure_is_bounded_and_serializable() -> None:
    failure = StepAttributionFailure("s" * 500, "t" * 200, "d" * 600, "r" * 200)

    assert len(failure.statute_id) == 200
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert len(failure.rule_id) == 120
    assert failure.to_dict()["detail"] == "d" * 400


def test_run_single_retains_typed_failure_witness(monkeypatch) -> None:
    def _raise(*_args, **_kwargs):
        raise RuntimeError("replay unavailable")

    monkeypatch.setattr("lawvm.finland.replay_request.call_replay_xml", _raise)

    result = _run_single("2099/1")

    assert result.error.startswith("RuntimeError: replay unavailable")
    assert result.failure is not None
    assert result.failure.rule_id == "lawvm_step_attribution_single_failed"
    assert result.failure.stage == "single_statute"
    assert result.failure.detail == "RuntimeError: replay unavailable"


def test_run_corpus_retains_process_worker_failure(monkeypatch, capsys) -> None:
    class _Future:
        def result(self):
            raise RuntimeError("worker unavailable")

    class _Pool:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def submit(self, *_args):
            return _Future()

    monkeypatch.setattr("lawvm.tools.step_attribution._load_bench_corpus", lambda: ["2099/1"])
    monkeypatch.setattr(
        "lawvm.tools.step_attribution.ProcessPoolExecutor",
        lambda **_kwargs: _Pool(),
    )
    monkeypatch.setattr(
        "lawvm.tools.step_attribution.as_completed",
        lambda futures: tuple(futures),
    )

    _run_corpus(top=0, workers=2, label=None)
    out = capsys.readouterr().out

    assert "lawvm_step_attribution_worker_failed" in out
    assert "stage=corpus_worker" in out
    assert "worker unavailable" in out


def test_save_corpus_csv_persists_failure_witness(tmp_path: Path) -> None:
    failure = StepAttributionFailure(
        statute_id="2099/1",
        stage="single_statute",
        detail="RuntimeError: unavailable",
        rule_id="lawvm_step_attribution_single_failed",
    )
    result = StepAttributionResult(
        statute_id="2099/1",
        n_amendments=0,
        n_compiled_ops=0,
        n_canonical_ops=0,
        n_failed_ops=0,
        n_sections_match=0,
        n_content_drift=0,
        n_replay_extra=0,
        n_replay_missing=0,
        n_sections_total=0,
        overall_score=0.0,
        attr_extraction_pct=0.0,
        attr_application_pct=0.0,
        attr_oracle_pct=0.0,
        attr_unknown_pct=0.0,
        error=failure.detail[:120],
        failure=failure,
    )
    path = tmp_path / "step_attr.csv"

    _save_corpus_csv([result], path)

    row = path.read_text().splitlines()[1].split(",")
    assert row[-3:] == [
        "lawvm_step_attribution_single_failed",
        "single_statute",
        "RuntimeError: unavailable",
    ]


def test_run_single_prefers_typed_source_adjudication_over_conflicting_replay_meta(monkeypatch) -> None:
    fake_master = SimpleNamespace(
        source_adjudication=SimpleNamespace(
            lineage=(
                {"statute_id": "1993/805", "included": True, "effective_date": "1993-01-01"},
            )
        ),
        findings=(),
        materialized_state=SimpleNamespace(ir=object()),
    )

    monkeypatch.setattr(
        "lawvm.finland.replay_entrypoint.replay_xml",
        lambda statute_id, mode="official_consolidation", compiled_ops_out=None, replay_meta_out=None, lo_ops_out=None, failed_ops_out=None: (
            replay_meta_out.update(
                {"lineage": [{"statute_id": "2000/999", "included": False, "effective_date": ""}]}
            ) if replay_meta_out is not None else None,
            fake_master,
        )[-1],
    )
    monkeypatch.setattr("lawvm.finland.corpus.get_ground_truth_tree", lambda statute_id: object())
    monkeypatch.setattr("lawvm.tools.step_attribution._extract_replay_sections", lambda _ir: {})
    monkeypatch.setattr("lawvm.tools.step_attribution._extract_oracle_sections", lambda _root: {})
    monkeypatch.setattr("lawvm.tools.step_attribution.reconcile_unique_unscoped_aliases", lambda a, b: (a, b))

    result = _run_single("1990/1295")

    assert result.error == ""
    assert result.n_amendments == 1


def test_run_single_hydrates_source_adjudication_from_replay_meta(monkeypatch) -> None:
    fake_master = SimpleNamespace(
        source_adjudication=None,
        findings=(),
        materialized_state=SimpleNamespace(ir=object()),
    )

    monkeypatch.setattr(
        "lawvm.finland.replay_entrypoint.replay_xml",
        lambda statute_id, mode="official_consolidation", compiled_ops_out=None, replay_meta_out=None, lo_ops_out=None, failed_ops_out=None: (
            replay_meta_out.update(
                {
                    "lineage": [
                        {"statute_id": "1993/805", "included": True, "effective_date": "1993-01-01"},
                        {"statute_id": "1994/1000", "included": False, "effective_date": ""},
                    ],
                    "oracle_version_amendment_id": "raw-mid",
                }
            ) if replay_meta_out is not None else None,
            fake_master,
        )[-1],
    )
    monkeypatch.setattr("lawvm.finland.corpus.get_ground_truth_tree", lambda statute_id: object())
    monkeypatch.setattr("lawvm.tools.step_attribution._extract_replay_sections", lambda _ir: {})
    monkeypatch.setattr("lawvm.tools.step_attribution._extract_oracle_sections", lambda _root: {})
    monkeypatch.setattr("lawvm.tools.step_attribution.reconcile_unique_unscoped_aliases", lambda a, b: (a, b))

    result = _run_single("1990/1295")

    assert result.error == ""
    assert result.n_amendments == 2
