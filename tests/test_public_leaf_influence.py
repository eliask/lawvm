"""Public exact, descendant, and suffix reads must not outrun active influence.

Core PIT already withholds when required-effect influence is active for the
whole work. These routes used to serve selected text anyway. Classification
uses the original requested path and, when it differs, the bound address.
An inactive or proved-disjoint account still serves. Composite and missing
subjects keep the existing materialization refusal.
"""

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
from lawvm.provision_state_response import build_provision_state_response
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
