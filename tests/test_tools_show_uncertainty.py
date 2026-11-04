"""Controlled Core/FI product uncertainty at the actual show CLI entry.

The source setup is synthetic. These are reader receiving witnesses, not a
native checked-original, origin or completed-state qualification.
"""

import copy
from dataclasses import replace

import pytest

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.timeline_occurrence import TimelineTargetBindingMethod
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_results import (
    ExactInfluenceScope,
    TimelineHistoryInputSourceTerminalKind,
    TimelineInfluenceActivation,
    UnknownEffectiveInstant,
    UnknownInfluenceScope,
)
from lawvm.finland.replay_products import build_replay_products
from lawvm.finland.statute import ReplayResult, ReplayState, StatuteContext
from lawvm.tools import show
from lawvm.tools.cli import _build_parser
from tests.test_timeline_history_input_account import _account, _unresolved

WORK = "2023/127"
ACTIVE = "2026-01-26"
BEFORE = "2026-01-25"
AFFECTED = "RETAINED AFFECTED BASE WORDING"
DISJOINT = "PROVED DISJOINT BASE WORDING"


def _master(as_of=ACTIVE, *, influence=True, scope=None, activation=None,
            stored_label="9", disjoint_label="10",
            terminal_kind=TimelineHistoryInputSourceTerminalKind.REPLACE_ATTEMPT_REJECTED):
    body = IRNode(IRNodeKind.BODY, children=tuple(
        IRNode(IRNodeKind.SECTION, label=label,
               children=(IRNode(IRNodeKind.CONTENT, text=text),))
        for label, text in ((stored_label, AFFECTED), (disjoint_label, DISJOINT))
    ))
    ctx = StatuteContext(id=WORK, title="Controlled show uncertainty",
                        base_ir=body, base_xml_bytes=b"<body/>")
    overrides = {}
    if scope is not None:
        overrides["scope"] = scope
    if activation is not None:
        overrides["activation"] = activation
    account = _account((_unresolved(terminal_kind, overrides=overrides),), ()) if influence else None
    products = build_replay_products(
        ctx=ctx, statute_id=WORK, replay_fold_state=ReplayState(ir=body),
        lo_ops_out=[], as_of=as_of, checked_transition_history_input=account,
    )
    return ReplayResult(ctx=ctx, products=products)


def _invoke(monkeypatch, master, *, as_of=ACTIVE, address="section:9", json=False):
    # The actual parser/main and replay adapter run; only the returned replay
    # subject is supplied at this bounded producer-to-reader seam.
    def replay(_parent_id, **_kwargs):
        return master

    monkeypatch.setattr(show, "replay_xml", replay)
    argv = ["show", WORK, "--hyperlinks", "never"]
    if as_of:
        argv += ["--as-of", as_of]
    if address:
        argv += ["--address", address]
    if json:
        argv += ["--json"]
    show.main(_build_parser().parse_args(argv))


@pytest.mark.parametrize("json", (False, True))
@pytest.mark.parametrize("address", ("", "section:9"))
def test_actual_show_refuses_active_uncertainty_before_print(monkeypatch, capsys, json, address):
    master = _master()
    assert any(issue.kind == "required_effect_influence_active"
               for issue in master.products.materialization_issues)
    with pytest.raises(SystemExit) as caught:
        _invoke(monkeypatch, master, json=json, address=address)
    assert caught.value.code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "timeline.required_effect_influence_active" in output.err
    assert AFFECTED not in output.err


@pytest.mark.parametrize("json", (False, True))
@pytest.mark.parametrize("case,address", (
    ("before", ""), ("before", "section:9"), ("disjoint", "section:10"),
    ("no_account", ""), ("no_account", "section:9"),
))
def test_actual_show_preserves_supported_read_bytes(monkeypatch, capsys, json, case, address):
    as_of = BEFORE if case == "before" else ACTIVE
    master = _master(as_of, influence=case != "no_account")
    _invoke(monkeypatch, master, as_of=as_of, address=address, json=json)
    intact = capsys.readouterr()
    assert intact.err == ""
    assert (DISJOINT if case == "disjoint" else AFFECTED) in intact.out
    with monkeypatch.context() as local:
        local.setattr(show, "_require_influence_safe_show_subject", lambda *a, **k: None)
        _invoke(local, master, as_of=as_of, address=address, json=json)
    predecessor = capsys.readouterr()
    assert intact == predecessor


@pytest.mark.parametrize("json", (False, True))
def test_actual_deciding_classifier_is_live(monkeypatch, capsys, json):
    master = _master()
    real = show.classify_timeline_required_effect_influence_account
    calls = []

    def disabled(**kwargs):
        classified = real(**kwargs)
        calls.append(classified)
        return replace(classified, active_influence_roots=(),
                       activation=TimelineInfluenceActivation.INACTIVE)

    monkeypatch.setattr(show, "classify_timeline_required_effect_influence_account", disabled)
    _invoke(monkeypatch, master, json=json)
    output = capsys.readouterr()
    assert len(calls) == 1
    assert calls[0].activation is TimelineInfluenceActivation.ACTIVE
    assert AFFECTED in output.out and output.err == ""


@pytest.mark.parametrize("variation", ("unknown_scope", "unknown_instant", "opaque_dependency"))
def test_unknown_influence_does_not_gain_a_disjoint_or_before_escape(monkeypatch, capsys, variation):
    scope = (UnknownInfluenceScope() if variation == "unknown_scope" else
             ExactInfluenceScope(write_region=(("section", "9"),), dependency_paths=("opaque",))
             if variation == "opaque_dependency" else None)
    kind = (TimelineHistoryInputSourceTerminalKind.W2A_NON_POSITIVE_MEMBER
            if variation == "unknown_scope" else
            TimelineHistoryInputSourceTerminalKind.UNAVAILABLE_FIXED_DATE_FACT
            if variation == "unknown_instant" else
            TimelineHistoryInputSourceTerminalKind.REPLACE_ATTEMPT_REJECTED)
    master = _master(BEFORE, scope=scope, terminal_kind=kind,
                     activation=UnknownEffectiveInstant() if variation == "unknown_instant" else None)
    # Unknown instant activates before the known fixture date; unknown scope
    # and opaque dependencies activate the otherwise disjoint section.
    if variation != "unknown_instant":
        master = _master(ACTIVE, scope=scope, terminal_kind=kind)
    with pytest.raises(SystemExit):
        _invoke(monkeypatch, master, as_of=BEFORE if variation == "unknown_instant" else ACTIVE,
                address="section:9" if variation == "unknown_instant" else "section:10")
    output = capsys.readouterr()
    assert output.out == "" and "timeline.required_effect_influence_active" in output.err


def test_actual_resolved_print_subject_is_checked(monkeypatch, capsys):
    master = _master()
    # A wrong binding would print affected section9 for a disjoint request.
    # The actual bound subject must be guarded, not only the request string.
    monkeypatch.setattr(show, "_find_show_address", lambda *_: (("section", "9"),))
    with pytest.raises(SystemExit):
        _invoke(monkeypatch, master, address="section:10")
    output = capsys.readouterr()
    assert output.out == "" and "lawvm.show.required_effect_subject_unavailable" in output.err


@pytest.mark.parametrize("mutation", ("missing_spec", "foreign_work", "wrong_date", "invalid_date", "invalid_mode"))
def test_carried_subject_cannot_be_cleaned_by_relabelling(monkeypatch, capsys, mutation):
    master = _master()
    if mutation == "foreign_work":
        master = replace(master, ctx=replace(master.ctx, id="2023/128"))
    elif mutation != "wrong_date":
        products = copy.copy(master.products)
        spec = master.products.materialization_spec
        object.__setattr__(products, "materialization_spec",
                           None if mutation == "missing_spec" else replace(spec,
                           **({"as_of": "invalid"} if mutation == "invalid_date" else {"query_type": "invalid"})))
        master = replace(master, products=products)
    with pytest.raises(SystemExit):
        _invoke(monkeypatch, master, as_of=BEFORE if mutation == "wrong_date" else ACTIVE)
    output = capsys.readouterr()
    assert output.out == "" and "lawvm.show.required_effect_subject_unavailable" in output.err


def test_omitted_cli_date_uses_the_actual_materialization_horizon(monkeypatch, capsys):
    master = _master("9999-12-31")
    with pytest.raises(SystemExit):
        _invoke(monkeypatch, master, as_of="")
    output = capsys.readouterr()
    assert output.out == "" and "at 9999-12-31" in output.err


@pytest.mark.parametrize("json", (False, True))
@pytest.mark.parametrize("decoration", (" §", "."))
def test_same_printed_node_canonical_and_decorated_requests_both_refuse(monkeypatch, capsys, json, decoration):
    master = _master(stored_label="9" + decoration)
    assert master.products.materialization_spec.label_normalizer == "fi_label_norm_v1"
    assert LegalAddress(path=(("section", "9"),)) in master.products.timelines
    canonical = show._find_show_address(master.ir, [("section", "9")])
    alias = show._find_show_address(master.ir, [("section", "9" + decoration)])
    assert canonical == alias == (("section", "9" + decoration),)
    assert show._tops.resolve(master.ir, canonical) is show._tops.resolve(master.ir, alias)
    for request in ("9", "9" + decoration):
        with pytest.raises(SystemExit) as caught:
            _invoke(monkeypatch, master, address="section:" + request, json=json)
        assert caught.value.code == 2
        output = capsys.readouterr()
        assert output.out == "" and "timeline.required_effect_influence_active" in output.err


@pytest.mark.parametrize("json", (False, True))
@pytest.mark.parametrize("decoration", (" §", "."))
@pytest.mark.parametrize("case", ("before", "disjoint"))
def test_decorated_supported_reads_preserve_predecessor_bytes(monkeypatch, capsys, json, decoration, case):
    as_of = BEFORE if case == "before" else ACTIVE
    master = _master(as_of, stored_label="9" + decoration, disjoint_label="10" + decoration)
    address = "section:" + ("9" if case == "before" else "10") + decoration
    _invoke(monkeypatch, master, as_of=as_of, address=address, json=json)
    actual = capsys.readouterr()
    assert actual.err == "" and (AFFECTED if case == "before" else DISJOINT) in actual.out
    with monkeypatch.context() as local:
        local.setattr(show, "_require_influence_safe_show_subject", lambda *a, **k: None)
        _invoke(local, master, as_of=as_of, address=address, json=json)
    assert capsys.readouterr() == actual


@pytest.mark.parametrize("case", ("unknown_normalizer", "adjusted_input", "missing_timelines", "unsupported_case"))
def test_active_scoped_unknown_transfer_is_unavailable_but_before_read_survives(monkeypatch, capsys, case):
    for instant in (ACTIVE, BEFORE):
        master = _master(instant, stored_label="9A" if case == "unsupported_case" else "9 §")
        products = copy.copy(master.products)
        spec = products.materialization_spec
        if case == "unknown_normalizer":
            object.__setattr__(products, "materialization_spec", replace(spec, label_normalizer="unknown"))
        elif case == "adjusted_input":
            object.__setattr__(products, "materialization_spec", replace(spec, pit_input_adjustment="oracle_reflected_section_versions"))
        elif case == "missing_timelines":
            object.__setattr__(products, "timelines", None)
        master = replace(master, products=products)
        request = "section:9a" if case == "unsupported_case" else "section:9 §"
        if instant == ACTIVE:
            with pytest.raises(SystemExit):
                _invoke(monkeypatch, master, as_of=instant, address=request)
            output = capsys.readouterr()
            assert output.out == "" and "lawvm.show.required_effect_subject_unavailable" in output.err
        else:
            _invoke(monkeypatch, master, as_of=instant, address=request)
            output = capsys.readouterr()
            assert AFFECTED in output.out and output.err == ""


@pytest.mark.parametrize("json", (False, True))
def test_actual_print_binding_owner_is_live(monkeypatch, capsys, json):
    master = _master(stored_label="9 §")
    real = show.bind_timeline_named_source_target
    calls = []

    def disabled(*args, **kwargs):
        actual = real(*args, **kwargs)
        calls.append(actual)
        return replace(actual, bound_target=LegalAddress(path=(("section", "10"),)),
                       method=TimelineTargetBindingMethod.NORMALIZED)

    monkeypatch.setattr(show, "bind_timeline_named_source_target", disabled)
    _invoke(monkeypatch, master, address="section:9 §", json=json)
    output = capsys.readouterr()
    assert len(calls) == 1 and calls[0].bound_target == LegalAddress(path=(("section", "9"),))
    assert AFFECTED in output.out and output.err == ""


def test_scope_checks_share_the_selected_path_without_rebuilding_products(monkeypatch, capsys):
    master = _master(stored_label="9 §", disjoint_label="10 §")
    real_classifier = show.classify_timeline_required_effect_influence_account
    real_binding = show.bind_timeline_named_source_target
    queries = []
    bindings = []

    def classify(**kwargs):
        queries.append(kwargs["query"].requested_path)
        return real_classifier(**kwargs)

    def bind(*args, **kwargs):
        assert kwargs["owned_addresses"] is master.products.timelines
        bindings.append(args[0])
        return real_binding(*args, **kwargs)

    monkeypatch.setattr(show, "classify_timeline_required_effect_influence_account", classify)
    monkeypatch.setattr(show, "bind_timeline_named_source_target", bind)
    _invoke(monkeypatch, master, address="section:10 §")
    assert DISJOINT in capsys.readouterr().out
    assert queries == [None, (("section", "10"),)]
    assert bindings == [LegalAddress(path=(("section", "10 §"),))]
