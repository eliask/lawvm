"""Production-path liveness for tool-level typed failure carriers."""
from __future__ import annotations


def test_bitemporal_worker_retains_typed_failure(monkeypatch) -> None:
    from lawvm.tools import bitemporal_refs

    monkeypatch.setattr(
        bitemporal_refs,
        "_get_store",
        lambda: object(),
    )

    def boom(*_args, **_kwargs):
        raise RuntimeError("synthetic bitemporal failure")

    monkeypatch.setattr(bitemporal_refs, "scan_one_statute", boom)
    result = bitemporal_refs._scan_one("2099/1")
    assert result.error is not None
    assert result.error.startswith("fi.bitemporal_refs.scan_failed 2099/1:")
    assert "synthetic bitemporal failure" in result.error


def test_gap_discovery_retains_source_store_failure(monkeypatch, capsys) -> None:
    from lawvm.finland import corpus
    from lawvm.tools import cmd_propose_claims

    def boom():
        raise OSError("synthetic HE store failure")

    monkeypatch.setattr(corpus, "get_corpus_store", boom)
    rows = cmd_propose_claims._discover_gaps_from_he(
        "HE/2099/1",
        "/tmp/unused-gap-discovery-data",
        "fi.v1.INLINE_STATUTE_RESOLUTION",
    )
    assert rows == []
    warning = capsys.readouterr().err
    assert "fi.gap_discovery.he_source_unavailable" in warning
    assert "synthetic HE store failure" in warning
