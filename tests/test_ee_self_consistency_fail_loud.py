"""Production-path witnesses for Estonia self-consistency failures."""

from lawvm.tools import ee_self_consistency as ee_sc


def test_oracle_date_failure_is_retained_as_typed_error(monkeypatch) -> None:
    monkeypatch.setattr(
        "lawvm.estonia.fetch.fetch_rt_xml",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("date fetch unavailable")),
    )

    rows, errors = ee_sc._project_ee_pair("g1", "base1", "oracle1", object())

    assert rows == []
    assert errors[0]["rule_id"] == "lawvm_ee_self_consistency_oracle_date_failed"
    assert errors[0]["stage"] == "oracle_date"
    assert "date fetch unavailable" in errors[0]["detail"]
    assert "oracle-date" in errors[0]["error"]


def test_replay_failure_is_retained_as_signal_and_error(monkeypatch) -> None:
    monkeypatch.setattr("lawvm.estonia.fetch.fetch_rt_xml", lambda *_args, **_kwargs: b"<xml/>")
    monkeypatch.setattr("lawvm.estonia.fetch.extract_effective_date", lambda _xml: "2020-01-01")
    monkeypatch.setattr(
        "lawvm.estonia.replay.replay_ee_to_pit",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("replay unavailable")),
    )

    rows, errors = ee_sc._project_ee_pair("g1", "base1", "oracle1", object())

    assert rows[0]["signal_type"] == "invariant_violation"
    assert errors[0]["rule_id"] == "lawvm_ee_self_consistency_replay_failed"
    assert errors[0]["stage"] == "replay"
    assert "replay unavailable" in errors[0]["detail"]


def test_ee_self_consistency_failure_witness_is_bounded() -> None:
    failure = ee_sc.EESelfConsistencyFailure("s" * 500, "b" * 500, "t" * 200, "d" * 500)

    assert len(failure.statute_id) == 200
    assert len(failure.base_id) == 200
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert failure.to_dict()["rule_id"] == "lawvm_ee_self_consistency_failure"
