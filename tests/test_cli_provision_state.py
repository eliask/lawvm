"""Archive-free provision-state CLI tests at the replay boundary."""

import json
from types import SimpleNamespace
from typing import Never

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.checked_transition_history_ingress import (
    FinlandParentCompositionReceivingCandidate,
    FinlandParentCompositionReceivingDisagreement,
    FinlandParentFinalizationObservation,
    FinlandParentReceivingFinding,
    FinlandParentReceivingFindingCode,
    FinlandParentSourcePlanSlot,
    FinlandParentSourcePopulation,
    FinlandParentSourceProcessTerminal,
    FinlandParentSourceTerminalKind,
)
from lawvm.finland.checked_transition_history_ingress_check import (
    adapt_finland_parent_receiving_to_core_input,
)
from lawvm.finland.replay_entrypoint import FinlandParentCompositionReceivingOutcomeRefusal
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.provision_state import resolve_provision_state
from lawvm.provision_state_response import build_provision_state_response
from lawvm.tools import cli


@pytest.fixture
def dated_read_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "sys.argv",
        ["lawvm", "provision-state", "2000/1", "--provision", "section:1", "--as-of", "2021-01-01"],
    )


def _refusal(
    code: FinlandParentReceivingFindingCode, path: str
) -> FinlandParentCompositionReceivingOutcomeRefusal:
    body = IRNode(kind=IRNodeKind.BODY, label="")
    state = ImmutableIRStateSnapshot(exclusively_owned_root=body)
    slots = tuple(
        FinlandParentSourcePlanSlot(
            source_work_id=sid,
            order_index=index,
            source_parent_id="2000/1",
            effective_date="2020-01-01",
            edge_kind="amends",
            source_formula_request=None,
        )
        for index, sid in enumerate(("2019/10", "2019/20"))
    )
    population = FinlandParentSourcePopulation(
        parent_id="2000/1",
        replay_mode="official_consolidation",
        cutoff_date="",
        base_date="2000-01-01",
        synthesize_repeal_placeholders=False,
        replace_same_numbered_section_insert=False,
        replace_same_numbered_container_insert=False,
        normalize_replay_text=False,
        allows_context_dependent_anchor_resolution=False,
        source_slots=slots,
        selection_residuals=(),
        initial_state=state,
        initial_revision=0,
    )
    terminals = tuple(
        FinlandParentSourceProcessTerminal(
            source_work_id=slot.source_work_id,
            order_index=slot.order_index,
            terminal_kind=kind,
            source_formula_request_present=False,
            input_state=state,
            input_revision=0,
            returned_state=None,
            returned_revision=None,
            process_evidence=None,
            expected_source_wave=None,
            checked_wave_evidence=None,
            source_formula_occurrence_result=None,
            operations=(),
            mutation_events=(),
            write_audits=(),
            write_receipts=(),
            temporal_events=(),
            migration_events=(),
        )
        for slot, kind in zip(
            slots,
            (FinlandParentSourceTerminalKind.UNRESOLVED, FinlandParentSourceTerminalKind.REJECTED),
            strict=True,
        )
    )
    candidate = FinlandParentCompositionReceivingCandidate(
        base=IRStatute(statute_id="2000/1", title="Test act", body=body),
        source_terminals=terminals,
        pre_process_state=state,
        pre_process_revision=0,
        finalization=FinlandParentFinalizationObservation(
            before_state=state,
            before_revision=0,
            returned_state=state,
            returned_revision=0,
            installed_state=state,
            installed_revision=0,
            raw_parent_return=state,
            raw_parent_return_revision=0,
            replay_mode=population.replay_mode,
            normalize_replay_text=False,
            invocation_count=1,
            operations_before=(),
            operations_after=(),
            temporal_events_before=(),
            temporal_events_after=(),
            migration_events_before=(),
            migration_events_after=(),
            write_receipts_before=(),
            write_receipts_after=(),
            mutation_events_before=(),
            mutation_events_after=(),
            write_audits_before=(),
            write_audits_after=(),
        ),
    )
    disagreement = FinlandParentCompositionReceivingDisagreement(
        expected_population=population,
        candidate=candidate,
        findings=(FinlandParentReceivingFinding(code=code, path=path, detail="test refusal"),),
    )
    return FinlandParentCompositionReceivingOutcomeRefusal(
        finland_disagreement=disagreement,
        parent_receiving_input=adapt_finland_parent_receiving_to_core_input(disagreement).receiving_input,
    )


def _inject_stock_replay(
    monkeypatch: pytest.MonkeyPatch, *, outcome: Exception | None
) -> list[ReplayXmlRequest]:
    """Replace the dated attempt's replay call, keeping its request visible."""
    requests: list[ReplayXmlRequest] = []

    def replay(*, request: ReplayXmlRequest) -> object:
        requests.append(request)
        if outcome is not None:
            raise outcome
        return None

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", replay)
    return requests


def _assert_stock_request(request: ReplayXmlRequest) -> None:
    """The CLI probe reached the stock direct-section read, not a fallback."""
    from lawvm.finland.replay_request import _StockSectionRead

    assert request.parent_id == "2000/1"
    assert request.mode == "legal_pit"
    assert request.as_of == "2021-01-01"
    stock_read = request._stock_section_read
    assert isinstance(stock_read, _StockSectionRead)
    assert stock_read.work_id == "2000/1"
    assert stock_read.instant == "2021-01-01"
    assert str(stock_read.address) == "section:1"


@pytest.mark.usefixtures("dated_read_cli")
@pytest.mark.parametrize(
    ("code", "path", "attributed"),
    [
        pytest.param(
            FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED,
            "source_terminals[1].terminal_kind",
            True,
            id="cites-one-of-two-nonadmitted-terminals",
        ),
        pytest.param(
            FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE,
            "source_terminals.source_compilation_history_account.zero_wave_retained_account_count",
            False,
            id="population-level",
        ),
        pytest.param(
            FinlandParentReceivingFindingCode.SOURCE_TERMINAL_MISSING,
            "source_terminals[2].terminal_kind",
            False,
            id="no-retained-terminal-at-path",
        ),
    ],
)
def test_checked_refusal_diagnostic(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    code: FinlandParentReceivingFindingCode,
    path: str,
    attributed: bool,
) -> None:
    refusal = _refusal(code, path)

    def refuse(**_kwargs: object) -> Never:
        raise refusal

    with monkeypatch.context() as programmatic_patch:
        programmatic_patch.setattr("lawvm.provision_state.compile_provision_state_runtime", refuse)
        with pytest.raises(FinlandParentCompositionReceivingOutcomeRefusal) as programmatic:
            resolve_provision_state(statute_id="2000/1", provision="section:1", as_of="2021-01-01")
        assert programmatic.value is refusal

    requests = _inject_stock_replay(monkeypatch, outcome=refusal)
    with pytest.raises(SystemExit) as cli_exit:
        cli.main()
    captured = capsys.readouterr()
    assert len(requests) == 1
    _assert_stock_request(requests[0])
    assert cli_exit.value.code == 1
    assert captured.out == ""
    assert "Traceback" not in captured.err
    for text in ("2000/1", "section:1", "2021-01-01", code.value, "test refusal"):
        assert text in captured.err
    assert "2019/10" not in captured.err
    if attributed:
        assert "2019/20 (rejected)" in captured.err
    else:
        assert "2019/20" not in captured.err
        assert "source attribution unavailable" in captured.err.lower()


@pytest.mark.usefixtures("dated_read_cli")
def test_wrapped_parent_refusal_keeps_its_diagnostic_and_attribution(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The transparent-family wrapper carries the parent refusal as its cause."""
    from lawvm.finland.transparent_direct_section_family_assembly import (
        TransparentDirectSectionFamilyAssemblyRefusal,
        _declared_binding,
        _protective_unavailable,
    )

    parent = _refusal(
        FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED,
        "source_terminals[1].terminal_kind",
    )
    evaluation = _protective_unavailable(
        binding=_declared_binding(work_id="2000/1", payload=b"<fixture/>"),
        reason_code="synthetic_wrapped_parent",
        detail="synthetic wrapped parent",
    )
    wrapper = TransparentDirectSectionFamilyAssemblyRefusal(evaluation=evaluation)
    requests: list[ReplayXmlRequest] = []

    def replay(*, request: ReplayXmlRequest) -> Never:
        requests.append(request)
        try:
            raise parent
        except FinlandParentCompositionReceivingOutcomeRefusal as cause:
            raise wrapper from cause

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", replay)
    with pytest.raises(SystemExit) as cli_exit:
        cli.main()
    captured = capsys.readouterr()
    assert len(requests) == 1
    _assert_stock_request(requests[0])
    assert cli_exit.value.code == 1
    assert captured.out == ""
    assert "lawvm provision-state: cannot establish the requested text of 2000/1" in captured.err
    assert "synthetic_wrapped_parent" in captured.err
    assert "test refusal" in captured.err
    assert "2019/20 (rejected)" in captured.err


def test_dated_attempt_api_still_withholds_the_parent_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The API's own dated attempt logs and withholds; only the stock reader re-raises."""
    from lawvm.finland import replay_entrypoint
    from lawvm.finland.replay_request import ReplayXmlRequest

    refusal = _refusal(
        FinlandParentReceivingFindingCode.COMPOSITION_UNREPRESENTABLE,
        "source_terminals.source_compilation_history_account.zero_wave_retained_account_count",
    )
    requests = _inject_stock_replay(monkeypatch, outcome=refusal)
    monkeypatch.setattr(
        "lawvm.corpus_store.get_corpus_store",
        lambda **_kwargs: SimpleNamespace(close=lambda: None),
    )
    request = ReplayXmlRequest(parent_id="2000/1", mode="legal_pit", as_of="2021-01-01", quiet=True)
    assert replay_entrypoint._attempt_checked_dated_replay(request=request) is None
    assert len(requests) == 1


@pytest.mark.usefixtures("dated_read_cli")
def test_stock_checked_read_unavailable_still_withholds(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unavailable checked read still answers with withheld JSON, without compatibility."""
    requests = _inject_stock_replay(monkeypatch, outcome=None)

    def never_call_compatibility(**_kwargs: object) -> Never:
        raise AssertionError("checked unavailable fell back to the compatibility runtime")

    monkeypatch.setattr("lawvm.provision_state.compile_provision_state_runtime", never_call_compatibility)
    cli.main()
    captured = capsys.readouterr()
    assert len(requests) == 1
    _assert_stock_request(requests[0])
    payload = json.loads(captured.out)
    assert payload["text"]["available"] is False
    assert payload["text"]["rendered"] == ""
    assert payload["materialization_integrity"]["value_disposition"] == "withheld"
    assert captured.err == ""


@pytest.mark.parametrize(
    ("command", "replay_call", "expected_subject"),
    [
        ("show", "lawvm.tools.show.call_replay_xml", "2000/1 as of 2021-01-01"),
        ("ops", "lawvm.finland.replay_request.call_replay_xml", "2000/1"),
    ],
)
def test_command_prints_the_cited_amendment_and_reason_on_refusal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    command: str, replay_call: str, expected_subject: str,
) -> None:
    refusal = _refusal(
        FinlandParentReceivingFindingCode.SOURCE_TERMINAL_UNRESOLVED,
        "source_terminals[1].terminal_kind",
    )

    def refuse(*args: object, **kwargs: object) -> Never:
        raise refusal

    monkeypatch.setattr(replay_call, refuse)
    monkeypatch.setattr("sys.argv", ["lawvm", command, "2000/1", "--as-of", "2021-01-01"])
    with pytest.raises(SystemExit) as exited:
        cli.main()
    assert exited.value.code == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert f"lawvm {command}: replay refused for {expected_subject} (" in output.err
    assert "test refusal" in output.err
    assert "2019/20 (rejected)" in output.err


@pytest.mark.usefixtures("dated_read_cli")
def test_successful_dated_read_prints_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    address = LegalAddress(path=(("section", "1"),))
    version = ProvisionVersion(
        effective="2020-01-01",
        content=IRNode(kind=IRNodeKind.SECTION, label="1", text="A provision duty."),
    )
    payload = build_provision_state_response(
        timelines={address: ProvisionTimeline(address=address, versions=(version,))},
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
    )
    monkeypatch.setattr("lawvm.provision_state.resolve_provision_state", lambda **_kwargs: payload)

    cli.main()
    captured = capsys.readouterr()
    emitted = json.loads(captured.out)
    assert emitted["schema"] == "lawvm.provision_state.v1"
    assert emitted["provision_status"] == "selected"
    assert emitted["text"]["rendered"] == "A provision duty."
    assert captured.err == ""


@pytest.mark.usefixtures("dated_read_cli")
def test_unrelated_value_error_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    failure = ValueError("unrelated replay failure")

    requests = _inject_stock_replay(monkeypatch, outcome=failure)
    with pytest.raises(ValueError) as raised:
        cli.main()
    assert len(requests) == 1
    _assert_stock_request(requests[0])
    assert raised.value is failure
