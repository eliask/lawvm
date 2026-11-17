"""Tests for the corpus-wide reconcile sweep (Q2 self-audit).

These exercise selection ranking, per-statute aggregation, worst-first ranking
and report emission WITHOUT running the (slow) real replay — the replay/oracle
seam is monkeypatched so the test stays fast and deterministic.
"""
from pathlib import Path
from types import SimpleNamespace

from lawvm.tools import reconcile_sweep as rs


# ---------------------------------------------------------------------------
# Selection ranking
# ---------------------------------------------------------------------------


def test_select_ranks_by_amendment_count(monkeypatch) -> None:
    monkeypatch.setattr(
        rs,
        "_amendment_counts",
        lambda: {"a/1": 5, "b/2": 50, "c/3": 1, "d/4": 20},
    )
    chosen, log = rs.select_statutes(sample=2, min_amendments=1)
    assert [sid for sid, _ in chosen] == ["b/2", "d/4"]
    assert log["selected"] == 2
    assert log["skipped_lower_ranked"] == 2
    assert log["selection_floor_amendments"] == 20


def test_select_respects_min_amendments(monkeypatch) -> None:
    monkeypatch.setattr(
        rs, "_amendment_counts", lambda: {"a/1": 5, "b/2": 50, "c/3": 1}
    )
    chosen, log = rs.select_statutes(sample=None, min_amendments=10)
    assert [sid for sid, _ in chosen] == ["b/2"]
    assert log["eligible_count"] == 1


def test_select_keeps_explicit_zero_sample_and_minimum(monkeypatch) -> None:
    monkeypatch.setattr(
        rs,
        "_amendment_counts",
        lambda: {"a/1": 0, "b/2": 2, "c/3": 1},
    )

    chosen, log = rs.select_statutes(sample=0, min_amendments=0)

    assert chosen == []
    assert log["eligible_count"] == 3
    assert log["selected"] == 0
    assert log["skipped_lower_ranked"] == 3


def test_select_explicit_ids(monkeypatch) -> None:
    monkeypatch.setattr(rs, "_amendment_counts", lambda: {"x/9": 3})
    chosen, log = rs.select_statutes(
        sample=None, explicit_ids=["x/9", "y/8"]
    )
    assert dict(chosen) == {"x/9": 3, "y/8": 0}
    assert log["mode"] == "explicit"


# ---------------------------------------------------------------------------
# Ranking + report emission
# ---------------------------------------------------------------------------


def _result(sid, amendments, diverging, replay_error=""):
    r = rs.StatuteSweepResult(
        statute_id=sid, amendment_count=amendments, as_of="2026-06-01"
    )
    r.sections_checked = 10
    r.diverging = diverging
    r.replay_error = replay_error
    return r


def test_rank_puts_data_defect_first() -> None:
    a = _result("a/1", 100, [{"divergence_class": "editorial"}] * 5)
    b = _result("b/2", 10, [], replay_error="boom")
    c = _result("c/3", 50, [{"divergence_class": "temporal"}])
    ranked = rs.rank_results([a, b, c])
    assert ranked[0].statute_id == "b/2"  # data_defect ranks worst-first


def test_class_counts_includes_replay_error() -> None:
    r = _result("a/1", 1, [{"divergence_class": "editorial"}], replay_error="x")
    cc = r.class_counts
    assert cc["editorial"] == 1
    assert cc["data_defect"] == 1


def test_write_reports_emits_csv_and_md(tmp_path: Path) -> None:
    results = [
        _result(
            "a/1",
            100,
            [
                {
                    "statute_id": "a/1",
                    "locator": "section:1",
                    "verdict": "DISAGREE",
                    "divergence_class": "temporal",
                    "agree_ratio": 0.7,
                    "detail": "",
                }
            ],
        ),
        _result("b/2", 10, [], replay_error="FileNotFoundError: missing"),
    ]
    log = {"mode": "ranked_by_amendment_count", "selected": 2}
    csv_path, md_path = rs.write_reports(
        results, log, label="t", out_dir=str(tmp_path)
    )
    assert csv_path.exists() and md_path.exists()
    csv_text = csv_path.read_text(encoding="utf-8")
    assert "temporal" in csv_text
    assert "data_defect" in csv_text  # replay-error row
    md_text = md_path.read_text(encoding="utf-8")
    assert "Reconcile Sweep" in md_text
    assert "temporal" in md_text
    assert "data_defect" in md_text


# ---------------------------------------------------------------------------
# reconcile_statute classifies a replay failure as data_defect
# ---------------------------------------------------------------------------


def test_reconcile_statute_replay_error_is_data_defect(monkeypatch) -> None:
    import lawvm.finland.replay_entrypoint as replay_entrypoint

    def _boom(*a, **k):
        raise FileNotFoundError("Statute z/9 not found in corpus")

    monkeypatch.setattr(replay_entrypoint, "replay_xml", _boom)
    r = rs.reconcile_statute("z/9", 3, as_of="2026-06-01")
    assert r.replay_error
    assert "data_defect" in r.class_counts


def test_reconcile_statute_compiles_once_and_accounts_section_errors(monkeypatch) -> None:
    addresses = [
        "chapter:3/section:1",
        "chapter:3/section:1/subsection:1",
        "chapter:4/section:2",
    ]
    runtime = object()
    replay_requests = []
    compile_requests = []
    reconcile_calls = []

    def fake_roster(replay, *, request):
        replay_requests.append(request)
        return SimpleNamespace(timelines=addresses)

    def fake_compile(*, statute_id, status_stream):
        compile_requests.append((statute_id, status_stream))
        return runtime

    def fake_reconcile(**kwargs):
        reconcile_calls.append(kwargs)
        if kwargs["selector"] == addresses[1]:
            raise LookupError("selector unavailable")
        return SimpleNamespace(
            locator=kwargs["selector"],
            verdict="AGREE",
            divergence_class=None,
            agree_ratio=1.0,
        )

    monkeypatch.setattr("lawvm.finland.replay_request.call_replay_xml", fake_roster)
    monkeypatch.setattr(rs, "compile_provision_state_runtime", fake_compile)
    monkeypatch.setattr(rs, "reconcile_provision", fake_reconcile)

    result = rs.reconcile_statute("2011/805", 3, as_of="2026-06-09")

    assert len(replay_requests) == 1
    assert len(compile_requests) == 1
    assert compile_requests[0][0] == "2011/805"
    assert compile_requests[0][1] is not None
    assert [call["selector"] for call in reconcile_calls] == addresses
    assert all(call["runtime"] is runtime for call in reconcile_calls)
    assert result.sections_checked == len(addresses)
    assert result.divergence_count == 1
    assert result.diverging[0]["locator"] == addresses[1]
    assert result.diverging[0]["verdict"] == "ERROR"
    assert result.failures[0].stage == "reconcile_section"
    assert result.failures[0].rule_id == "lawvm_reconcile_sweep_section_failed"
    assert result.failures[0].detail == "LookupError: selector unavailable"


def test_reconcile_statute_shared_compile_failure_accounts_every_selector(monkeypatch) -> None:
    addresses = ["chapter:3/section:1", "chapter:4/section:2"]
    reconcile_calls = []

    def fake_roster(replay, *, request):
        return SimpleNamespace(timelines=addresses)

    def fake_compile(*, statute_id, status_stream):
        raise RuntimeError("runtime unavailable")

    def fake_reconcile(**kwargs):
        reconcile_calls.append(kwargs)
        raise AssertionError("per-selector reconcile must not run after compile failure")

    monkeypatch.setattr("lawvm.finland.replay_request.call_replay_xml", fake_roster)
    monkeypatch.setattr(rs, "compile_provision_state_runtime", fake_compile)
    monkeypatch.setattr(rs, "reconcile_provision", fake_reconcile)

    result = rs.reconcile_statute("2011/805", 3, as_of="2026-06-09")

    assert reconcile_calls == []
    assert result.replay_error == ""
    assert result.sections_checked == len(addresses)
    assert result.divergence_count == len(addresses)
    assert [row["locator"] for row in result.diverging] == addresses
    assert all(row["verdict"] == "ERROR" for row in result.diverging)
    assert [failure.locator for failure in result.failures] == addresses
    assert all(failure.stage == "reconcile_section" for failure in result.failures)
    assert all(
        failure.rule_id == "lawvm_reconcile_sweep_section_failed"
        for failure in result.failures
    )
    assert all(failure.detail == "RuntimeError: runtime unavailable" for failure in result.failures)


def test_reconcile_statute_empty_and_zero_limit_skip_runtime(monkeypatch) -> None:
    compile_calls = []
    rosters = [[], ["chapter:3/section:1"]]

    def fake_roster(replay, *, request):
        return SimpleNamespace(timelines=rosters.pop(0))

    def fake_compile(*, statute_id, status_stream):
        compile_calls.append(statute_id)
        raise AssertionError("empty selected population must not compile")

    monkeypatch.setattr("lawvm.finland.replay_request.call_replay_xml", fake_roster)
    monkeypatch.setattr(rs, "compile_provision_state_runtime", fake_compile)

    empty = rs.reconcile_statute("2011/805", 3, as_of="2026-06-09")
    zero = rs.reconcile_statute("2011/805", 3, as_of="2026-06-09", max_sections=0)

    for result in (empty, zero):
        assert result.sections_checked == 0
        assert result.diverging == []
        assert result.failures == []
    assert compile_calls == []


def test_main_forwards_explicit_zero_numeric_options(monkeypatch) -> None:
    captured = {}

    def fake_run_sweep(**kwargs):
        captured.update(kwargs)
        return [], {"selected": 0}

    monkeypatch.setattr(rs, "run_sweep", fake_run_sweep)
    monkeypatch.setattr(
        rs,
        "write_reports",
        lambda *args, **kwargs: (Path("zero.csv"), Path("zero.md")),
    )

    rs.main(
        SimpleNamespace(
            as_of="2026-06-09",
            query_type="in_force",
            sample=0,
            min_amendments=0,
            max_sections=0,
            label="zero",
            out_dir="reports",
            verbose=False,
            statute=[],
            all=False,
        )
    )

    assert captured["sample"] == 0
    assert captured["min_amendments"] == 0
    assert captured["max_sections"] == 0


def test_main_uses_omitted_numeric_defaults(monkeypatch) -> None:
    captured = {}

    def fake_run_sweep(**kwargs):
        captured.update(kwargs)
        return [], {"selected": 0}

    monkeypatch.setattr(rs, "run_sweep", fake_run_sweep)
    monkeypatch.setattr(
        rs,
        "write_reports",
        lambda *args, **kwargs: (Path("default.csv"), Path("default.md")),
    )

    rs.main(
        SimpleNamespace(
            as_of="2026-06-09",
            query_type="in_force",
            label="defaults",
            out_dir="reports",
            verbose=False,
            statute=[],
            all=True,
        )
    )

    assert captured["sample"] is None
    assert captured["min_amendments"] == 1
    assert captured["max_sections"] is None
