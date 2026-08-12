"""Fail-loud ownership tests for the Estonia anchor manifest lane."""

from __future__ import annotations

import pytest

from lawvm.tools import ee_anchor_manifest as manifest


def _ref() -> manifest.EEAnchorRef:
    return manifest.EEAnchorRef(
        grupi_id="gid-1",
        akt_viide="akt-1",
        as_of="2024-01-01",
        has_body=True,
    )


def test_build_manifest_retains_anchor_fetch_failure(monkeypatch) -> None:
    ref = _ref()
    monkeypatch.setattr(manifest, "enumerate_ee_anchors", lambda _gid, archive: [ref])

    def _raise(*_args, **_kwargs):
        raise OSError("RT archive unavailable")

    monkeypatch.setattr("lawvm.estonia.fetch.fetch_rt_xml", _raise)

    result = manifest.build_statute_manifest("gid-1", archive=object())

    assert result.anchors[0].artifact_hash == ""
    assert result.anchors[0].reason == "error:OSError: RT archive unavailable"


def test_score_anchor_replay_failure_is_typed(monkeypatch) -> None:
    def _raise(*_args, **_kwargs):
        raise RuntimeError("replay unavailable")

    monkeypatch.setattr("lawvm.estonia.replay.replay_ee_to_pit", _raise)
    result = manifest.score_anchor("gid-1", "base-1", _ref(), archive=object())

    assert result.struct_sim == -1.0
    assert result.status == "ERROR:RuntimeError: replay unavailable"


def test_replay_structure_failure_raises_typed_projection_error(monkeypatch) -> None:
    monkeypatch.setattr(
        "lawvm.tools.section_keys.extract_ir_sections",
        lambda _body: {"section:1": object()},
    )

    def _raise(_node):
        raise ValueError("shape unavailable")

    monkeypatch.setattr(manifest, "_ir_structure_signature", _raise)

    with pytest.raises(manifest.EEAnchorProjectionError) as caught:
        manifest._replay_section_structure(object())
    assert caught.value.section_key == "section:1"
    assert "shape unavailable" in str(caught.value)
