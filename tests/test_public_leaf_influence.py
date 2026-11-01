"""Public exact, descendant, and suffix reads must not outrun active influence.

Core PIT already withholds when required-effect influence is active for the
whole work. These routes used to serve selected text anyway. Classification
uses the original requested path and, when it differs, the bound address.
An inactive or proved-disjoint account still serves. Composite and missing
subjects keep the existing materialization refusal.
"""

import inspect
import json
from types import SimpleNamespace

from lxml import etree

from lawvm.api.domain import check_state_payload_status_relations
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline import compile_timelines_ex
from lawvm.core.timeline_results import (
    ExactInfluenceScope,
    KnownEffectiveInstant,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineHistoryInputSourceTerminalKind,
)
from lawvm.provision_state_response import (
    build_provision_state_response,
    build_statute_dump_response,
)
from lawvm.tools import dump
from tests.test_timeline_history_input_account import (
    _AFFECTED,
    _K,
    _account,
    _unresolved,
)

_AS_OF = "2026-01-26"
_RULE = "timeline.required_effect_influence_active"


def _statute(*, nested: bool = False, chapter: bool = False, extra_section: bool = False) -> IRStatute:
    section_text = "Section introduction" if nested else "Retained base text"
    children: tuple[IRNode, ...] = ()
    if nested:
        children = (IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Subsection text"),)
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text=section_text,
        children=children,
    )
    nodes: list[IRNode] = [section]
    if extra_section:
        nodes.append(IRNode(kind=IRNodeKind.SECTION, label="2", text="Other section"))
    body_children: tuple[IRNode, ...]
    if chapter:
        body_children = (IRNode(kind=IRNodeKind.CHAPTER, label="1", children=tuple(nodes)),)
    else:
        body_children = tuple(nodes)
    return IRStatute(
        statute_id=_AFFECTED,
        title="Public leaf influence",
        body=IRNode(kind=IRNodeKind.BODY, children=body_children),
    )


def _compile(base: IRStatute, account: TimelineCheckedTransitionHistoryInputAccount | None):
    return compile_timelines_ex(
        base,
        [],
        checked_transition_history_input=account,
    )


def _unknown_account() -> TimelineCheckedTransitionHistoryInputAccount:
    return _account((_unresolved(_K.W2A_NON_POSITIVE_MEMBER),), ())


def _scoped_account(section: str, activation: str) -> TimelineCheckedTransitionHistoryInputAccount:
    terminal = _unresolved(
        TimelineHistoryInputSourceTerminalKind.REPLACE_ATTEMPT_WITHHELD,
        tag=f"{section}-{activation}",
        overrides={
            "scope": ExactInfluenceScope(
                write_region=(("section", section),),
                dependency_paths=(),
            ),
            "activation": KnownEffectiveInstant(value=activation),
        },
    )
    return _account((terminal,), ())


def _read(
    base: IRStatute,
    account: TimelineCheckedTransitionHistoryInputAccount | None,
    provision: str,
    *,
    as_of: str = _AS_OF,
):
    compiled = _compile(base, account)
    payload = build_provision_state_response(
        timelines=compiled.timelines,
        statute_id=base.statute_id,
        jurisdiction="fi",
        provision=provision,
        as_of=as_of,
        base=base,
        admission_context=compiled.absence_admission_context,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    check_state_payload_status_relations(payload)
    return payload


def _assert_withheld(payload: dict) -> None:
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["version"] is None
    assert payload["text"]["available"] is False
    assert payload["text"]["rendered"] == ""
    causes = payload["materialization_integrity"]["blocking_causes"]
    assert any(cause["rule_id"] == _RULE for cause in causes)


def _assert_selected(payload: dict, text: str) -> None:
    assert payload["provision_status"] == "selected"
    assert payload["text"]["available"] is True
    assert text in payload["text"]["rendered"]
    assert payload.get("materialization_integrity") is None


def test_active_unknown_influence_blocks_exact_descendant_and_suffix() -> None:
    account = _unknown_account()
    exact = _read(_statute(), account, "section:1")
    _assert_withheld(exact)
    assert exact["address_match"]["mode"] == "exact"

    descendant = _read(_statute(nested=True), account, "section:1/subsection:1")
    _assert_withheld(descendant)
    assert descendant["address_match"]["mode"] == "exact"

    suffix = _read(_statute(chapter=True), account, "section:1")
    _assert_withheld(suffix)
    assert suffix["address_match"]["mode"] == "unique_suffix"


def test_proved_disjoint_locus_still_serves_text() -> None:
    account = _scoped_account("2", "2020-01-01")
    base = _statute(extra_section=True)
    kept = _read(base, account, "section:1")
    _assert_selected(kept, "Retained base text")
    blocked = _read(base, account, "section:2")
    _assert_withheld(blocked)


def test_known_future_influence_still_serves_before_activation() -> None:
    account = _scoped_account("1", "2027-01-01")
    base = _statute()
    before = _read(base, account, "section:1", as_of="2026-01-26")
    _assert_selected(before, "Retained base text")
    at_activation = _read(base, account, "section:1", as_of="2027-01-01")
    _assert_withheld(at_activation)


def test_ordinary_leaf_without_influence_stays_selected() -> None:
    payload = _read(_statute(), None, "section:1")
    _assert_selected(payload, "Retained base text")


def test_composite_and_missing_subject_refusals_stay() -> None:
    account = _unknown_account()
    composite = _read(_statute(nested=True), account, "section:1")
    _assert_withheld(composite)
    missing = _read(_statute(), account, "section:2")
    _assert_withheld(missing)
    assert missing["resolved_address"] is None


def _dump_master(base: IRStatute, compiled, *, stale_xml: bytes) -> SimpleNamespace:
    return SimpleNamespace(
        ir=base.body,
        tree=etree.fromstring(stale_xml),
        title=base.title,
        timelines=compiled.timelines,
        products=SimpleNamespace(
            required_effect_influence_account=compiled.required_effect_influence_account,
            absence_admission_context=compiled.absence_admission_context,
        ),
        ctx=SimpleNamespace(attachment_supplements=(), base_ir=base.body),
        base=base,
    )


def _assert_same_refusal(response: dict, refusal: dict) -> None:
    assert refusal["provision_status"] == response["provision_status"] == "materialization_unverified"
    assert refusal["rule_id"] == _RULE
    assert any(cause["rule_id"] == _RULE for cause in response["materialization_integrity"]["blocking_causes"])
    assert refusal["version"] is None
    assert refusal["version"] == response["version"]
    assert refusal["text"] == response["text"]
    assert refusal["text"]["available"] is False
    assert refusal["text"]["rendered"] == ""


def test_dump_readers_share_the_provision_influence_refusal(monkeypatch, capsys) -> None:
    base = _statute()
    compiled = _compile(base, _unknown_account())
    response = build_provision_state_response(
        timelines=compiled.timelines,
        statute_id=base.statute_id,
        jurisdiction="fi",
        provision="section:1",
        as_of=_AS_OF,
        base=base,
        admission_context=compiled.absence_admission_context,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    _assert_withheld(response)
    payload = build_statute_dump_response(
        timelines=compiled.timelines,
        statute_id=base.statute_id,
        jurisdiction="fi",
        as_of=_AS_OF,
        title=base.title,
        base=base,
        admission_context=compiled.absence_admission_context,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    assert payload["schema"] == "lawvm.dump.v1"
    assert payload["section_count"] == len(payload["sections"])
    assert all("Retained base text" not in section["text"] for section in payload["sections"])
    refusals = {item["address"]["text"]: item for item in payload["refusals"]}
    _assert_same_refusal(response, refusals["section:1"])
    assert "Retained base text" not in json.dumps(payload)
    assert "ORIGINAL-XML-STALE" not in json.dumps(payload)

    stale = (
        "<act><body><section><num>1 §</num>"
        "<content><p>ORIGINAL-XML-STALE</p></content></section></body></act>"
    ).encode()
    master = _dump_master(base, compiled, stale_xml=stale)
    monkeypatch.setattr(dump, "replay_xml", lambda *args, **kwargs: master)

    dump._dump_apply_json(base.statute_id, "section:1", as_of=_AS_OF)
    json_doc = json.loads(capsys.readouterr().out)
    json_refusals = {item["address"]["text"]: item for item in json_doc["refusals"]}
    _assert_same_refusal(response, json_refusals["section:1"])
    assert all("Retained base text" not in section["text"] for section in json_doc["sections"])

    dump._dump_apply_hashes(base.statute_id, "section:1", as_of=_AS_OF)
    hash_out = capsys.readouterr().out
    assert response["provision_status"] in hash_out
    assert _RULE in hash_out
    assert "Retained base text" not in hash_out
    assert "ORIGINAL-XML-STALE" not in hash_out

    dump._dump_apply(base.statute_id, "section:1", as_of=_AS_OF)
    text_out = capsys.readouterr().out
    assert response["provision_status"] in text_out
    assert _RULE in text_out
    assert "text.available: False" in text_out
    assert "Retained base text" not in text_out
    assert "ORIGINAL-XML-STALE" not in text_out

    visible = build_statute_dump_response(
        timelines=compiled.timelines,
        statute_id=base.statute_id,
        jurisdiction="fi",
        as_of=_AS_OF,
        base=base,
        admission_context=compiled.absence_admission_context,
        required_effect_influence_account=compiled.required_effect_influence_account,
        enforce_required_effect_influence=False,
    )
    assert "refusals" not in visible
    assert any("Retained base text" in section["text"] for section in visible["sections"])
    dump._dump_apply(base.statute_id, "section:1", as_of=_AS_OF, influence_check=False)
    disabled = capsys.readouterr().out
    assert "Retained base text" in disabled
    assert "ORIGINAL-XML-STALE" not in disabled


def test_dump_readers_keep_disjoint_and_preactivation_text(monkeypatch, capsys) -> None:
    base = _statute(extra_section=True)
    compiled = _compile(base, _scoped_account("2", "2020-01-01"))
    kept = build_provision_state_response(
        timelines=compiled.timelines,
        statute_id=base.statute_id,
        jurisdiction="fi",
        provision="section:1",
        as_of=_AS_OF,
        base=base,
        admission_context=compiled.absence_admission_context,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    blocked = build_provision_state_response(
        timelines=compiled.timelines,
        statute_id=base.statute_id,
        jurisdiction="fi",
        provision="section:2",
        as_of=_AS_OF,
        base=base,
        admission_context=compiled.absence_admission_context,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    _assert_selected(kept, "Retained base text")
    _assert_withheld(blocked)
    payload = build_statute_dump_response(
        timelines=compiled.timelines,
        statute_id=base.statute_id,
        jurisdiction="fi",
        as_of=_AS_OF,
        base=base,
        admission_context=compiled.absence_admission_context,
        required_effect_influence_account=compiled.required_effect_influence_account,
    )
    served = {section["address"]["text"]: section["text"] for section in payload["sections"]}
    refused = {item["address"]["text"]: item for item in payload["refusals"]}
    assert "Retained base text" in served["section:1"]
    assert "section:2" not in served
    _assert_same_refusal(blocked, refused["section:2"])

    stale = (
        "<act><body><section><num>1 §</num><content><p>ORIGINAL-XML-STALE</p></content></section>"
        "<section><num>2 §</num><content><p>ORIGINAL-XML-STALE</p></content></section></body></act>"
    ).encode()
    monkeypatch.setattr(
        dump,
        "replay_xml",
        lambda *args, **kwargs: _dump_master(base, compiled, stale_xml=stale),
    )
    dump._dump_apply(base.statute_id, "section:1", as_of=_AS_OF)
    kept_out = capsys.readouterr().out
    assert "Retained base text" in kept_out
    assert "materialization_unverified" not in kept_out
    dump._dump_apply(base.statute_id, "section:2", as_of=_AS_OF)
    blocked_out = capsys.readouterr().out
    assert blocked["provision_status"] in blocked_out
    assert _RULE in blocked_out
    assert "Other section" not in blocked_out
    assert "ORIGINAL-XML-STALE" not in blocked_out

    early_base = _statute()
    early = _compile(early_base, _scoped_account("1", "2027-01-01"))
    before = build_statute_dump_response(
        timelines=early.timelines,
        statute_id=early_base.statute_id,
        jurisdiction="fi",
        as_of="2026-01-26",
        base=early_base,
        admission_context=early.absence_admission_context,
        required_effect_influence_account=early.required_effect_influence_account,
    )
    assert "refusals" not in before
    assert any("Retained base text" in section["text"] for section in before["sections"])
    at_activation = build_statute_dump_response(
        timelines=early.timelines,
        statute_id=early_base.statute_id,
        jurisdiction="fi",
        as_of="2027-01-01",
        base=early_base,
        admission_context=early.absence_admission_context,
        required_effect_influence_account=early.required_effect_influence_account,
    )
    assert all("Retained base text" not in section["text"] for section in at_activation["sections"])
    activated_refusals = {item["address"]["text"]: item for item in at_activation["refusals"]}
    assert activated_refusals["section:1"]["rule_id"] == _RULE
    monkeypatch.setattr(
        dump,
        "replay_xml",
        lambda *args, **kwargs: _dump_master(early_base, early, stale_xml=stale),
    )
    dump._dump_apply(early_base.statute_id, "section:1", as_of="2026-01-26")
    assert "Retained base text" in capsys.readouterr().out
    dump._dump_apply_hashes(early_base.statute_id, "section:1", as_of="2027-01-01")
    activated = capsys.readouterr().out
    assert _RULE in activated
    assert "Retained base text" not in activated


def _nested_influenced_statute(*, disjoint: bool = False) -> IRStatute:
    """Chapter 1 section 1 carries the suffix-bound text the IR finder serves."""

    nodes = [
        IRNode(kind=IRNodeKind.SECTION, label="1", text="Nested section text"),
    ]
    chapter = IRNode(kind=IRNodeKind.CHAPTER, label="1", children=tuple(nodes))
    body: list[IRNode] = [chapter]
    if disjoint:
        body.append(IRNode(kind=IRNodeKind.SECTION, label="2", text="Disjoint section text"))
    return IRStatute(
        statute_id=_AFFECTED,
        title="Nested influence",
        body=IRNode(kind=IRNodeKind.BODY, children=tuple(body)),
    )


def _chapter_section_influence(activation: str = "2020-01-01"):
    terminal = _unresolved(
        TimelineHistoryInputSourceTerminalKind.REPLACE_ATTEMPT_WITHHELD,
        tag=f"chapter-section-{activation}",
        overrides={
            "scope": ExactInfluenceScope(
                write_region=(("chapter", "1"), ("section", "1")),
                dependency_paths=(),
            ),
            "activation": KnownEffectiveInstant(value=activation),
        },
    )
    return _account((terminal,), ())


def _assert_apply_refusal(text: str) -> None:
    assert "provision_status: materialization_unverified" in text
    assert f"rule_id: {_RULE}" in text
    assert "version: None" in text
    assert "text.available: False" in text
    assert "text.rendered:" in text
    rendered = text.split("text.rendered:", 1)[1].strip()
    assert rendered == ""
    assert "Nested section text" not in text


def test_addressed_apply_refuses_the_suffix_the_ir_finder_serves(monkeypatch, capsys) -> None:
    """``section:1`` is the suffix of ``chapter:1/section:1`` and must not print."""

    base = _nested_influenced_statute(disjoint=True)
    compiled = _compile(base, _chapter_section_influence())
    stale = (
        "<act><body><section><num>1 §</num>"
        "<content><p>ORIGINAL-XML-STALE</p></content></section></body></act>"
    ).encode()
    monkeypatch.setattr(
        dump,
        "replay_xml",
        lambda *args, **kwargs: _dump_master(base, compiled, stale_xml=stale),
    )

    dump._dump_apply(base.statute_id, "section:1", as_of=_AS_OF)
    _assert_apply_refusal(capsys.readouterr().out)

    dump._dump_apply(base.statute_id, "chapter:1/section:1", as_of=_AS_OF)
    _assert_apply_refusal(capsys.readouterr().out)

    dump._dump_apply(base.statute_id, "section:2", as_of=_AS_OF)
    disjoint = capsys.readouterr().out
    assert "Disjoint section text" in disjoint
    assert "materialization_unverified" not in disjoint
    assert "ORIGINAL-XML-STALE" not in disjoint

    early = _compile(base, _chapter_section_influence("2027-01-01"))
    monkeypatch.setattr(
        dump,
        "replay_xml",
        lambda *args, **kwargs: _dump_master(base, early, stale_xml=stale),
    )
    dump._dump_apply(base.statute_id, "section:1", as_of=_AS_OF)
    before = capsys.readouterr().out
    assert "Nested section text" in before
    assert "materialization_unverified" not in before
    assert "ORIGINAL-XML-STALE" not in before


def test_no_address_apply_tree_omits_influenced_section_text(monkeypatch, capsys) -> None:
    """The full apply tree does not print a section with active influence."""

    base = _nested_influenced_statute(disjoint=True)
    compiled = _compile(base, _chapter_section_influence())
    stale = b"<act/>"
    monkeypatch.setattr(
        dump,
        "replay_xml",
        lambda *args, **kwargs: _dump_master(base, compiled, stale_xml=stale),
    )
    dump._dump_apply(base.statute_id, None, as_of=_AS_OF)
    withheld = capsys.readouterr().out
    assert "Nested section text" not in withheld
    assert "Disjoint section text" in withheld
    assert "ORIGINAL-XML-STALE" not in withheld

    early = _compile(base, _chapter_section_influence("2027-01-01"))
    monkeypatch.setattr(
        dump,
        "replay_xml",
        lambda *args, **kwargs: _dump_master(base, early, stale_xml=stale),
    )
    dump._dump_apply(base.statute_id, None, as_of=_AS_OF)
    before = capsys.readouterr().out
    assert "Nested section text" in before
    assert "Disjoint section text" in before

    influence_check = inspect.signature(dump._dump_apply).parameters["influence_check"]
    assert influence_check.default is True
    assert "influence_check=False" not in inspect.getsource(dump.dump_apply)
    assert "influence_check=False" not in inspect.getsource(dump.main)
    assert "enforce_required_effect_influence=False" not in inspect.getsource(dump.main)
