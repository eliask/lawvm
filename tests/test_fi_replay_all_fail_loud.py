"""Fail-loud witnesses for replay-all per-statute accounting."""
from __future__ import annotations

from argparse import Namespace

from lawvm.tools import replay_all


def test_main_retains_typed_replay_failure(monkeypatch, capsys) -> None:
    monkeypatch.setattr(replay_all, "_enumerate_statute_ids", lambda: ["2020/1"])
    monkeypatch.setattr(replay_all, "_replay_one", lambda sid, mode: (sid, False, "boom"))
    import lawvm.finland.transparent_store as store

    monkeypatch.setattr(store, "is_known_missing_source", lambda sid: False)
    args = Namespace(
        workers=1,
        limit=None,
        mode="official_consolidation",
        jurisdiction="fi",
    )

    assert replay_all.main(args) == 0

    err = capsys.readouterr().err
    assert "typed failures: 1" in err
    assert "boom" in err


def test_failure_witness_fields_are_bounded() -> None:
    failure = replay_all.ReplayAllFailure("s" * 500, "t" * 200, "d" * 600, "r" * 200)

    assert len(failure.statute_id) == 200
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert len(failure.rule_id) == 120
