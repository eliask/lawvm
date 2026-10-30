"""Tests for the read verb: selector routing, render, JSON passthrough."""

import json
from typing import Any

import pytest

from lawvm.tools import read_provision as rp

class _Args:
    def __init__(self, **kwargs: Any) -> None:
        self.statute_id = ""
        self.selector = ""
        self.as_of = "2026-06-09"
        self.query_type = "in_force"
        self.territory = None
        self.include_ir = False
        self.raw = False
        self.xml = False
        self.json = False
        self.temporal_labels = False
        self.subsections = False
        self.jurisdiction = "fi"
        for k, v in kwargs.items():
            setattr(self, k, v)


_PAYLOAD = {
    "schema": "lawvm.provision_state.v1",
    "statute_id": "2011/805",
    "title": "Esitutkintalaki",
    "provision_status": "selected",
    "query": {"provision": "chapter:3/section:1", "as_of": "2026-06-09",
              "query_type": "in_force"},
    "version": {"effective": "2026-04-14", "content_state": "live"},
    "source": {"statute_id": "2026/222"},
    "text": {"rendered": "1 § some in-force text", "available": True},
}


def _patch_replay(monkeypatch, payload=_PAYLOAD):
    captured = {}

    def fake_resolve(**kwargs):
        captured.update(kwargs)
        return payload

    monkeypatch.setattr("lawvm.provision_state.resolve_provision_state", fake_resolve)
    return captured


class TestSelectorRouting:
    def test_section_selector_lowered_to_locator(self, monkeypatch):
        captured = _patch_replay(monkeypatch)
        rp.main(_Args(statute_id="2011/805", selector="§3:1"))
        assert captured["provision"] == "chapter:3/section:1"

    def test_momentti_selector_lowered(self, monkeypatch):
        captured = _patch_replay(monkeypatch)
        rp.main(_Args(statute_id="2011/805", selector="§3:1.2"))
        assert captured["provision"] == "chapter:3/section:1/subsection:2"

    def test_legacy_locator_passthrough(self, monkeypatch):
        captured = _patch_replay(monkeypatch)
        rp.main(_Args(statute_id="2011/805", selector="chapter:3/section:1"))
        assert captured["provision"] == "chapter:3/section:1"

    def test_lettered_section_selectors_lower_to_compact_locator(self, monkeypatch):
        for selector in ("§2d", "§2 d", "2 d §", "section:2 d"):
            captured = _patch_replay(monkeypatch)
            rp.main(_Args(statute_id="2021/728", selector=selector))
            assert captured["provision"] == "section:2d"


class TestHumanRender:
    def test_render_uses_typed_selector(self, monkeypatch, capsys):
        _patch_replay(monkeypatch)
        rp.main(_Args(statute_id="2011/805", selector="§3:1"))
        out = capsys.readouterr().out
        assert "2011/805 §3:1" in out  # typed selector, not lowered locator
        assert "in-force text" in out
        assert "eff 2026-04-14" in out
        assert "src 2026/222" in out

    def test_governing_header_matches_footer_from_returned_payload(
        self, monkeypatch, capsys
    ):
        # Synthetic consumer stub: presentation must follow RETURNED query
        # context, not argv. Governing header/footer must agree.
        payload = dict(_PAYLOAD)
        payload["query"] = {
            "provision": "chapter:3/section:1",
            "as_of": "2026-06-09",
            "query_type": "governing",
        }
        captured = _patch_replay(monkeypatch, payload)
        rp.main(
            _Args(
                statute_id="2011/805",
                selector="§3:1",
                query_type="governing",
                as_of="2025-01-01",
            )
        )
        out = capsys.readouterr().out
        assert captured["query_type"] == "governing"
        assert captured["as_of"] == "2025-01-01"
        assert "(governing @ 2026-06-09)" in out
        assert "query governing" in out
        assert "in force @" not in out

    def test_in_force_header_unchanged(self, monkeypatch, capsys):
        captured = _patch_replay(monkeypatch)
        rp.main(_Args(statute_id="2011/805", selector="§3:1", query_type="in_force"))
        out = capsys.readouterr().out
        assert captured["query_type"] == "in_force"
        assert "(in force @ 2026-06-09)" in out
        assert "query in_force" in out
        assert "governing @" not in out

    def test_refused_payload_governing_caption_from_returned_query(
        self, monkeypatch, capsys
    ):
        payload = {
            "statute_id": "2011/805",
            "title": "",
            "provision_status": "address_not_found",
            "query": {
                "provision": "chapter:9/section:9",
                "as_of": "2026-06-09",
                "query_type": "governing",
            },
            "address_candidates": [],
        }
        captured = _patch_replay(monkeypatch, payload)
        rp.main(
            _Args(
                statute_id="2011/805",
                selector="§9:9",
                query_type="governing",
            )
        )
        out = capsys.readouterr().out
        assert captured["query_type"] == "governing"
        assert "address_not_found" in out
        assert "(governing @ 2026-06-09)" in out
        assert "in force @" not in out

    def test_no_date_omits_typed_caption(self, monkeypatch, capsys):
        payload = dict(_PAYLOAD)
        payload["query"] = {
            "provision": "chapter:3/section:1",
            "as_of": "",
            "query_type": "in_force",
        }
        _patch_replay(monkeypatch, payload)
        rp.main(_Args(statute_id="2011/805", selector="§3:1", as_of="2026-06-09"))
        out = capsys.readouterr().out
        assert "in force @" not in out
        assert "governing @" not in out

    def test_unknown_query_type_is_not_false_in_force_claim(
        self, monkeypatch, capsys
    ):
        # Nearby invalid/unknown returned context must not mint an in-force
        # (or governing) caption. Synthetic consumer evidence only.
        payload = dict(_PAYLOAD)
        payload["query"] = {
            "provision": "chapter:3/section:1",
            "as_of": "2026-06-09",
            "query_type": "not_a_real_query_type",
        }
        _patch_replay(monkeypatch, payload)
        rp.main(_Args(statute_id="2011/805", selector="§3:1"))
        out = capsys.readouterr().out
        assert "in force @" not in out
        assert "governing @" not in out

    def test_missing_query_type_is_not_false_in_force_claim(
        self, monkeypatch, capsys
    ):
        payload = dict(_PAYLOAD)
        payload["query"] = {
            "provision": "chapter:3/section:1",
            "as_of": "2026-06-09",
        }
        _patch_replay(monkeypatch, payload)
        rp.main(_Args(statute_id="2011/805", selector="§3:1"))
        out = capsys.readouterr().out
        assert "in force @" not in out
        assert "governing @" not in out

    def test_tombstone_render(self, monkeypatch, capsys):
        payload = dict(_PAYLOAD)
        payload["version"] = {"effective": "2026-04-14", "content_state": "tombstone"}
        payload["text"] = {"rendered": "", "available": False}
        _patch_replay(monkeypatch, payload)
        rp.main(_Args(statute_id="2011/805", selector="§3:1"))
        out = capsys.readouterr().out
        assert "tombstone" in out

    def test_unresolved_render(self, monkeypatch, capsys):
        payload = {
            "statute_id": "2011/805", "title": "", "provision_status": "address_not_found",
            "query": {"provision": "chapter:9/section:9", "as_of": "2026-06-09",
                      "query_type": "in_force"},
            "address_candidates": [],
        }
        _patch_replay(monkeypatch, payload)
        rp.main(_Args(statute_id="2011/805", selector="§9:9"))
        out = capsys.readouterr().out
        assert "address_not_found" in out


class TestJsonPassthrough:
    def test_json_is_provision_state_pin(self, monkeypatch, capsys):
        _patch_replay(monkeypatch)
        rp.main(_Args(statute_id="2011/805", selector="§3:1", json=True))
        out = capsys.readouterr().out
        parsed = json.loads(out)
        # display_selector must NOT leak into the JSON pin (MeVM contract).
        assert "display_selector" not in parsed
        assert parsed["schema"] == "lawvm.provision_state.v1"
        assert parsed["text"]["rendered"] == "1 § some in-force text"

    def test_json_governing_exact_unchanged_no_display_selector(
        self, monkeypatch, capsys
    ):
        payload = dict(_PAYLOAD)
        payload["query"] = {
            "provision": "chapter:3/section:1",
            "as_of": "2026-06-09",
            "query_type": "governing",
        }
        captured = _patch_replay(monkeypatch, payload)
        rp.main(
            _Args(
                statute_id="2011/805",
                selector="§3:1",
                query_type="governing",
                json=True,
            )
        )
        out = capsys.readouterr().out
        assert captured["query_type"] == "governing"
        parsed = json.loads(out)
        assert parsed == payload
        assert "display_selector" not in parsed

    def test_json_invalid_selector_preserves_payload_and_exits_2(self, monkeypatch, capsys):
        payload = {
            "schema": "lawvm.provision_state.v1",
            "provision_status": "invalid_address",
            "statute_id": "1992/1535",
            "query": {"provision": "section:127 a §"},
            "diagnostic": {
                "code": "FI_PROVISION_SELECTOR_MALFORMED_HYBRID",
                "message": "LawVM legal-address selectors are kind:label paths without the Finnish § sign",
                "suggestions": ["section:127a"],
            },
        }
        _patch_replay(monkeypatch, payload)

        with pytest.raises(SystemExit) as raised:
            rp.main(_Args(statute_id="1992/1535", selector="section:127 a §", json=True))

        captured = capsys.readouterr()
        assert raised.value.code == 2
        parsed = json.loads(captured.out)
        assert parsed == payload
        assert "ERROR: invalid --provision 'section:127 a §'" in captured.err
        assert "help: try 'section:127a'" in captured.err

    def test_human_invalid_selector_exits_2_with_diagnostic(self, monkeypatch, capsys):
        payload = {
            "schema": "lawvm.provision_state.v1",
            "provision_status": "invalid_address",
            "statute_id": "1992/1535",
            "title": "",
            "query": {"provision": "section:127 a §", "as_of": "2024-06-01"},
            "diagnostic": {
                "code": "FI_PROVISION_SELECTOR_MALFORMED_HYBRID",
                "message": "LawVM legal-address selectors are kind:label paths without the Finnish § sign",
                "suggestions": ["section:127a"],
            },
            "address_candidates": [],
        }
        _patch_replay(monkeypatch, payload)

        with pytest.raises(SystemExit) as raised:
            rp.main(_Args(statute_id="1992/1535", selector="section:127 a §", json=False))

        captured = capsys.readouterr()
        assert raised.value.code == 2
        assert "[invalid_address]" in captured.out
        assert "ERROR: invalid --provision 'section:127 a §'" in captured.err


def _raw_bundle() -> dict[str, Any]:
    return {
        "statute_id": "2011/805",
        "locator": "finlex://snapshot",
        "at_amendment": "",
        "section_filter": "",
        "found": True,
        "full_text": "RAW_SNAPSHOT_TEXT",
        "full_text_length": 17,
        "subsection_count": 0,
        "subsections": [],
        "temporal_spans": [],
        "section_has_temporal_markers": False,
    }


@pytest.mark.parametrize(
    ("selector", "json_mode"),
    [
        ("§3:1", False),
        ("", False),
        ("§3:1", True),
        ("", True),
    ],
)
def test_raw_as_of_reports_unsupported_date_for_selected_and_unselected_text_or_json(
    monkeypatch, capsys, selector: str, json_mode: bool
) -> None:
    captured: dict[str, Any] = {}
    bundle = _raw_bundle()

    def fake_bundle(statute_id: str, **kwargs: Any) -> dict[str, Any]:
        captured["statute_id"] = statute_id
        captured.update(kwargs)
        return bundle

    monkeypatch.setattr("lawvm.tools.oracle_text.build_oracle_text_bundle", fake_bundle)
    rp.main(
        _Args(
            statute_id="2011/805",
            selector=selector,
            as_of="2025-12-31",
            raw=True,
            json=json_mode,
        )
    )

    result = capsys.readouterr()
    assert rp.READ_RAW_AS_OF_UNSUPPORTED in result.err
    assert "Remove --raw" in result.err
    assert "oracle-text --at-amendment ID" in result.err
    assert captured["section_filter"] == (
        "chapter:3/section:1" if selector else ""
    )
    assert captured["at_amendment"] == ""
    if json_mode:
        assert json.loads(result.out) == bundle
    else:
        assert "RAW_SNAPSHOT_TEXT" in result.out


def test_raw_without_as_of_has_no_date_warning(monkeypatch, capsys) -> None:
    def fake_bundle(_statute_id: str, **_kwargs: Any) -> dict[str, Any]:
        return _raw_bundle()

    monkeypatch.setattr(
        "lawvm.tools.oracle_text.build_oracle_text_bundle",
        fake_bundle,
    )

    rp.main(
        _Args(
            statute_id="2011/805",
            raw=True,
            as_of="",
        )
    )

    assert capsys.readouterr().err == ""


def test_raw_temporal_labels_use_unsegmented_source_formatter(monkeypatch, capsys) -> None:
    bundle = _raw_bundle()
    bundle["temporal_spans"] = [
        {"label": "CURRENT", "text": "RAW_SNAPSHOT_TEXT", "version": ""}
    ]
    bundle["section_has_temporal_markers"] = False
    captured: dict[str, Any] = {}

    def fake_bundle(statute_id: str, **kwargs: Any) -> dict[str, Any]:
        captured["statute_id"] = statute_id
        captured.update(kwargs)
        return bundle

    monkeypatch.setattr("lawvm.tools.oracle_text.build_oracle_text_bundle", fake_bundle)
    rp.main(
        _Args(
            statute_id="2011/805",
            selector="§3:1",
            as_of="",
            raw=True,
            temporal_labels=True,
        )
    )

    output = capsys.readouterr().out
    assert captured["temporal_labels"] is True
    assert captured["section_filter"] == "chapter:3/section:1"
    assert "[SELECTED SOURCE — UNSEGMENTED]" in output
    assert "[CURRENT]" not in output


def test_nonraw_pit_read_keeps_as_of_and_emits_no_raw_warning(monkeypatch, capsys) -> None:
    captured = _patch_replay(monkeypatch)

    rp.main(
        _Args(
            statute_id="2011/805",
            selector="§3:1",
            as_of="2025-12-31",
        )
    )

    result = capsys.readouterr()
    assert captured["as_of"] == "2025-12-31"
    assert rp.READ_RAW_AS_OF_UNSUPPORTED not in result.err
    assert "in force @ 2026-06-09" in result.out
