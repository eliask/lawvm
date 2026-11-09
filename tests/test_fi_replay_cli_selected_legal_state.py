"""The FI replay CLI emits a value served by the selected-state cut whole.

When the replay products carry the cut owner's completed outcome, the CLI
reads that value's own title, attachments and value root; ``result.ir`` is
only its body projection. A replay without one keeps the legacy fields.
"""

import json
from types import SimpleNamespace

import pytest

from lawvm.core.address_closed_legal_state import (
    AddressClosedClosureProduced,
    AddressClosedForestInput,
    AttachmentCompleteness,
    LegalStateScope,
    LegalTitleText,
    close_address_closed_legal_state,
)
from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline
from lawvm.core.semantic_types import IRNodeKind
from lawvm.tools import cli


def _value():
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        attrs={"eId": "sec_1"},
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                text="Checked body text.",
            ),
        ),
    )
    attachment = IRNode(
        kind=IRNodeKind.APPENDIX,
        label="Liite 1",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="1",
                text="Checked attachment text.",
            ),
        ),
    )
    closed = close_address_closed_legal_state(
        AddressClosedForestInput(
            work_reference="2099/1",
            expression_reference="2099/1@original",
            scope=LegalStateScope.FULL_WORK,
            title=LegalTitleText(text="Checked title of the served value"),
            body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
            attachments=(attachment,),
            attachment_completeness=AttachmentCompleteness.COMPLETE,
            documentary=(),
        )
    )
    assert type(closed) is AddressClosedClosureProduced
    return closed.value


def _run(monkeypatch, capsys, result, flags):
    monkeypatch.setattr(
        "lawvm.finland.replay_entrypoint.replay_xml",
        lambda *, request, sinks=None: result,
    )
    monkeypatch.setattr(
        "sys.argv",
        ["lawvm", "replay", "2099/1", "--as-of", "2023-02-01", *flags],
    )
    cli.main()
    return capsys.readouterr().out


def _result(value, *, served, cut=None):
    address = LegalAddress(path=(("section", "1"),))
    products = SimpleNamespace(
        selected_legal_state=SimpleNamespace(value=value, cut=cut) if served else None
    )
    return SimpleNamespace(
        title="Title of the replay parse",
        ir=value.body,
        timelines={address: ProvisionTimeline(address=address, versions=())},
        products=products,
    )


def test_json_output_carries_the_served_values_title_attachments_and_binding(
    monkeypatch, capsys
):
    value = _value()
    cut = SimpleNamespace(
        request_root="sha256:" + "1" * 64,
        base_value_root="sha256:" + "2" * 64,
        cut_root="sha256:" + "3" * 64,
    )
    payload = json.loads(
        _run(monkeypatch, capsys, _result(value, served=True, cut=cut), ["--json"])
    )
    assert payload["title"] == "Checked title of the served value"
    served = payload["selected_legal_state"]
    assert served["value_root"] == value.value_root
    assert served["work_reference"] == "2099/1"
    assert served["scope"] == LegalStateScope.FULL_WORK.value
    assert [row["label"] for row in served["attachments"]] == ["Liite 1"]
    assert served["body"]["children"][0]["label"] == "1"
    assert served["body"]["children"][0]["children"][0]["text"] == (
        "Checked body text."
    )
    assert served["attachments"][0]["body"]["children"][0]["text"] == (
        "Checked attachment text."
    )
    assert [row["label"] for row in payload["sections"]] == ["1"]
    assert payload["selected_legal_state_cut"] == {
        "instant": "2023-02-01",
        "request_root": cut.request_root,
        "base_value_root": cut.base_value_root,
        "cut_root": cut.cut_root,
    }


def test_text_output_names_the_served_value(monkeypatch, capsys):
    value = _value()
    out = _run(monkeypatch, capsys, _result(value, served=True), [])
    assert "Title: Checked title of the served value" in out
    assert f"Selected legal state: {value.value_root}" in out
    assert "Attachments: 1" in out


def test_replay_without_a_served_value_keeps_the_legacy_fields(
    monkeypatch, capsys
):
    payload = json.loads(
        _run(monkeypatch, capsys, _result(_value(), served=False), ["--json"])
    )
    assert payload["title"] == "Title of the replay parse"
    assert "selected_legal_state" not in payload


def test_served_value_body_mismatch_refuses_to_render(monkeypatch, capsys):
    value = _value()
    result = _result(value, served=True)
    result.ir = IRNode(kind=IRNodeKind.BODY)

    with pytest.raises(SystemExit):
        _run(monkeypatch, capsys, result, ["--json"])

    assert "LAWVM_REPLAY_SELECTED_STATE_BODY_MISMATCH" in capsys.readouterr().err


def test_text_replay_renders_real_selected_state_without_canonical_timelines(
    monkeypatch, capsys
) -> None:
    """2023/127 serves a checked value whose product carries no timelines."""
    monkeypatch.setattr(
        "sys.argv",
        [
            "lawvm",
            "replay",
            "2023/127",
            "--as-of",
            "2100-01-01",
            "--strict",
            "--show-text",
        ],
    )

    cli.main()

    out = capsys.readouterr().out
    assert "Selected legal state:" in out
    assert "Sections: 9" in out
    assert "3 §" in out
    assert "4 §" in out
