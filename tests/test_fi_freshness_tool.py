from __future__ import annotations

import logging

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.tools import freshness


def test_replay_section_count_replays_quietly(monkeypatch) -> None:
    seen: dict[str, object] = {}

    class DummyMaster:
        ir = IRNode(kind=IRNodeKind.SECTION)

    def fake_replay_xml(sid: str, **kwargs):
        seen["sid"] = sid
        seen.update(kwargs)
        return DummyMaster()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    count, err = freshness._replay_section_count("2000/1")

    assert err == ""
    assert seen["sid"] == "2000/1"
    assert seen["quiet"] is True


def test_replay_section_count_suppresses_raw_replay_chatter_for_1978_38(monkeypatch, capsys) -> None:
    class DummyMaster:
        ir = IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.SECTION, label="1"),),
        )

    def fake_replay_xml(_sid: str, **_kwargs):
        print("Master 1978/38 rehydrated.")
        print("Applying 57 muutoslait...")
        return DummyMaster()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    count, err = freshness._replay_section_count("1978/38")
    out = capsys.readouterr().out

    assert err == ""
    assert count == 1
    assert "Master 1978/38 rehydrated." not in out
    assert "Applying 57 muutoslait..." not in out


def test_replay_section_count_suppresses_replay_warning_logs(monkeypatch, caplog) -> None:
    class DummyMaster:
        ir = IRNode(kind=IRNodeKind.SECTION)

    def fake_replay_xml(_sid: str, **_kwargs):
        logging.getLogger("lawvm.finland.uncovered_body_recovery").warning("should stay hidden")
        return DummyMaster()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)

    with caplog.at_level(logging.WARNING):
        count, err = freshness._replay_section_count("2000/1")

    assert err == ""
    assert "should stay hidden" not in caplog.text


def test_pit_version_discovery_failure_is_typed(monkeypatch) -> None:
    def _raise(*_args, **_kwargs):
        raise OSError("directory unavailable")

    monkeypatch.setattr(freshness.urllib.request, "urlopen", _raise)

    with pytest.raises(freshness.FreshnessFetchError) as caught:
        freshness._discover_pit_versions_fallback("2020", "1")
    assert caught.value.rule_id == "fi_freshness_pit_version_discovery_failed"
    assert "directory unavailable" in caught.value.detail


def test_api_fallback_preserves_typed_fetch_failure(monkeypatch) -> None:
    monkeypatch.setattr(freshness, "_fetch_latest_pit_xml_api", None)
    monkeypatch.setattr(
        freshness,
        "_discover_pit_versions_fallback",
        lambda _year, _num: ["20200101"],
    )

    def _raise(*_args, **_kwargs):
        raise freshness.FreshnessFetchError(
            "fi_freshness_pit_xml_fetch_failed", "synthetic XML fetch failure"
        )

    monkeypatch.setattr(freshness, "_fetch_pit_xml_fallback", _raise)
    count, version, error = freshness._api_section_count("2020/1")

    assert (count, version) == (-1, "20200101")
    assert error.startswith("fi_freshness_pit_xml_fetch_failed:")
    assert "synthetic XML fetch failure" in error


def test_html_fallback_preserves_typed_fetch_failure(monkeypatch) -> None:
    monkeypatch.setattr(
        freshness,
        "_fetch_html_raw",
        lambda _url: (_ for _ in ()).throw(
            freshness.FreshnessFetchError(
                "fi_freshness_html_fetch_failed", "synthetic HTML failure"
            )
        ),
    )

    count, error = freshness._html_section_count_fallback("2020/1")

    assert count == -1
    assert error.startswith("fi_freshness_html_fetch_failed:")
    assert "synthetic HTML failure" in error
