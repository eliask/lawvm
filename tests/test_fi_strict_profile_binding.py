"""Strict FI consumers bind and verify the profile their result names."""

from types import SimpleNamespace

import pytest

from lawvm.core.compile_result import StrictProfile
from lawvm.finland._compile import compile_fi_facade
from lawvm.finland import oracle_classify_impl
from lawvm.finland.strict_profile import (
    FINLAND_INGESTION_V1,
    default_finland_strict_profile,
)
from lawvm.tools import evidence as evidence_tool


def test_strict_compile_request_carries_the_profile_and_temporal_authority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = []

    class Captured(BaseException):
        pass

    def capture(*, request, sinks):
        requests.append(request)
        raise Captured()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", capture)
    with pytest.raises(Captured):
        compile_fi_facade("2009/953", compile_mode="strict")

    (request,) = requests
    assert request.strict_profile == default_finland_strict_profile()
    assert request.strict_johto_temporal is True


def test_supplied_strict_profile_is_the_profile_replay_receives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    supplied = StrictProfile(name="supplied_strict")
    requests = []

    class Captured(BaseException):
        pass

    def capture(*, request, sinks):
        requests.append(request)
        raise Captured()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", capture)
    with pytest.raises(Captured):
        compile_fi_facade("2009/953", compile_mode="strict", strict_profile=supplied)

    (request,) = requests
    assert request.strict_profile is supplied


def test_quirks_compile_keeps_unprofiled_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = []

    class Captured(BaseException):
        pass

    def capture(*, request, sinks):
        requests.append(request)
        raise Captured()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", capture)
    with pytest.raises(Captured):
        compile_fi_facade("2009/953", compile_mode="quirks")

    (request,) = requests
    assert request.strict_profile is None
    assert request.strict_johto_temporal is False


def test_classify_request_declares_its_ingestion_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = []

    def capture(_entry, *, request, sinks):
        requests.append(request)
        raise RuntimeError("request captured")

    monkeypatch.setattr(oracle_classify_impl, "call_replay_xml", capture)
    result = oracle_classify_impl._classify_statute("2023/127", "legal_pit")

    assert result is not None
    assert result.error is not None and "request captured" in result.error
    (request,) = requests
    assert request.strict_profile is FINLAND_INGESTION_V1


def test_classify_rejects_a_supplied_replay_without_the_declared_fingerprint() -> None:
    result = oracle_classify_impl._classify_statute(
        "2023/127",
        "legal_pit",
        replay_result=SimpleNamespace(run_account=None),
    )

    assert result is not None
    assert result.error is not None
    assert result.error.startswith("fi_oracle_check_replay_profile_unbound:")
    assert result.section_results == []


def test_evidence_bundle_replay_request_matches_its_strict_dossier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = []

    class Captured(BaseException):
        pass

    def capture(_entry, *, request, sinks):
        requests.append(request)
        raise Captured()

    monkeypatch.setattr(evidence_tool, "_audit_html_one", lambda _statute_id: None)
    monkeypatch.setattr(evidence_tool, "get_ground_truth_tree", lambda _statute_id: None)
    monkeypatch.setattr(
        evidence_tool,
        "get_consolidated_oracle_suspect_cache_only",
        lambda _statute_id: (None, False),
    )
    monkeypatch.setattr(evidence_tool, "call_replay_xml", capture)

    with pytest.raises(Captured):
        evidence_tool.build_evidence_bundle("2023/127", compile_metadata=object())

    (request,) = requests
    assert request.strict_profile == default_finland_strict_profile()
    assert request.strict_johto_temporal is True
