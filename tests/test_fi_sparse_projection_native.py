"""Native, read-only evidence for the Finland sparse projection seam.

The tests in this module deliberately observe the production replay call.  The
observer never replaces a guard, adapter, sanitizer, or receiver.  Hostile
values are made only after the real run and are passed to the maintained FI or
Core checker, so a green test still proves checker liveness rather than a
monkeypatched production path.

The run is opt-in because the cache-only corpus replay is several minutes on a
clean tree.  Use ``LAWVM_RUN_NATIVE_EVIDENCE=1`` under the bounded 8G runner.
"""

import json
import inspect
import os
import sys
import traceback
from dataclasses import dataclass, replace
from pathlib import Path
from types import FrameType
from typing import cast

import pytest
from farchive import Farchive

from lawvm.core import timeline_results as core
from lawvm.core import tree_ops
from lawvm.core.timeline import TimelineCheckedHistoryCompositionRefusal
from lawvm.finland import checked_transition_history_ingress_check as ingress
from lawvm.finland import process_pipeline
from lawvm.finland import replay_entrypoint
from lawvm.finland import replay_products
from lawvm.finland import sparse_emission_projection as sparse
from lawvm.finland.expression_lane import FinlandExpressionLane
from lawvm.finland.apply_loop_state import AppliedGroupMemberEvidence
from lawvm.finland.process_call import ResolvedProcessAmendmentCall
from lawvm.finland.process_result_builder import FinlandCompositionProcessEvidence
from lawvm.finland.replay_history_emission import (
    FiAppliedMemberEmissionCapture,
)
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.subsection_context_account import (
    check_subsection_replace_member_occurrence,
)
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.finland.checked_transition_history_ingress_check import (
    FinlandParentReceivingFinding,
    FinlandParentSourceProcessTerminal,
)

FiProjectedSparseMemberEmissionCapture = sparse.FiProjectedSparseMemberEmissionCapture

_PROCESS_MUUTOSLAKI_CODE = inspect.unwrap(
    process_pipeline.process_muutoslaki_resolved
).__code__
_ADAPTER_CODE = inspect.unwrap(
    ingress.adapt_finland_parent_receiving_to_core_input
).__code__
_BUILD_REPLAY_PRODUCTS_CODE = inspect.unwrap(
    replay_products.build_replay_products
).__code__


_RUN_NATIVE_EVIDENCE = os.environ.get("LAWVM_RUN_NATIVE_EVIDENCE") == "1"
_PARENT_ID = "2011/587"
_CONTROL_PATHS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "2013/910",
        (("chapter", "17"), ("section", "6"), ("subsection", "1")),
    ),
    (
        "2013/910",
        (("chapter", "17"), ("section", "11"), ("subsection", "1")),
    ),
    (
        "2013/1193",
        (("chapter", "3"), ("section", "6"), ("subsection", "2")),
    ),
)

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        not _RUN_NATIVE_EVIDENCE,
        reason="set LAWVM_RUN_NATIVE_EVIDENCE=1 for the bounded native replay",
    ),
]


@dataclass(frozen=True, slots=True)
class _ProcessReturn:
    call: ResolvedProcessAmendmentCall
    result: object


@dataclass(frozen=True, slots=True)
class _AdapterReturn:
    receiver: object
    returned: object
    projection: ingress.FiParentNeutralProjection | None
    frame_lineno: int


@dataclass(frozen=True, slots=True)
class _ExceptionSnapshot:
    exception_type: str
    message: str
    cause: str | None
    context: str | None
    chain: tuple[str, ...]
    traceback_text: str


@dataclass(frozen=True, slots=True)
class _AdapterException:
    frame_lineno: int
    snapshot: _ExceptionSnapshot


@dataclass(frozen=True, slots=True)
class _ReplayProductsCall:
    parent_input_present: bool
    checked_input_present: bool
    parent_input_out_count: int
    parent_check_out_count: int


@dataclass(slots=True)
class _ProfileCapture:
    process_returns: list[_ProcessReturn]
    adapter_calls: list[object]
    adapter_returns: list[_AdapterReturn]
    adapter_exceptions: list[_AdapterException]
    replay_products_calls: list[_ReplayProductsCall]
    checker_calls: dict[str, int]
    _process_frames: dict[int, ResolvedProcessAmendmentCall]
    _adapter_frames: dict[int, object]
    _replay_products_frames: set[int]

    @classmethod
    def create(cls) -> _ProfileCapture:
        return cls([], [], [], [], [], {}, {}, {}, set())

    def trace_adapter_exception(
        self,
        frame: FrameType,
        event: str,
        arg: object,
    ) -> object:
        """Capture only exception events raised by the real adapter body.

        ``sys.settrace`` is intentionally narrower than the profile observer:
        it returns a local trace function only for the unwrapped adapter code
        object.  The callback records the exception object and never changes
        the frame, locals, or return value.
        """

        if frame.f_code is not _ADAPTER_CODE:
            return None
        if event == "exception" and isinstance(arg, tuple) and len(arg) == 3:
            exception = arg[1]
            if isinstance(exception, BaseException):
                self.adapter_exceptions.append(
                    _AdapterException(frame.f_lineno, _snapshot_exception(exception))
                )
        return self.trace_adapter_exception

    def callback(self, frame: FrameType, event: str, arg: object) -> None:
        # ``sys.setprofile`` supplies a frame object with these attributes;
        # code-object identity keeps the observer on exact production seams.
        code = frame.f_code
        if event == "call":
            if code is _PROCESS_MUUTOSLAKI_CODE:
                candidate = frame.f_locals.get("process_call")
                if type(candidate) is ResolvedProcessAmendmentCall:
                    self._process_frames[id(frame)] = candidate
            elif code is _ADAPTER_CODE:
                receiver = frame.f_locals.get("disagreement")
                self._adapter_frames[id(frame)] = receiver
                self.adapter_calls.append(receiver)
            elif code is _BUILD_REPLAY_PRODUCTS_CODE:
                self._replay_products_frames.add(id(frame))
            elif code is ingress.check_finland_parent_neutral_original_copy.__code__:
                self.checker_calls["fi_original_copy"] = (
                    self.checker_calls.get("fi_original_copy", 0) + 1
                )
            elif code is core.check_timeline_parent_member_emission_relations.__code__:
                self.checker_calls["core_member_relations"] = (
                    self.checker_calls.get("core_member_relations", 0) + 1
                )
            elif code is core.check_timeline_parent_composition_receiving.__code__:
                self.checker_calls["core_receiving"] = (
                    self.checker_calls.get("core_receiving", 0) + 1
                )
            return
        if event != "return":
            return
        process_call = self._process_frames.pop(id(frame), None)
        if process_call is not None:
            self.process_returns.append(_ProcessReturn(process_call, arg))
        receiver = self._adapter_frames.pop(id(frame), None)
        if receiver is not None:
            # A profile ``return`` event also carries ``None`` when the
            # observed function raised.  Never let the observer turn that
            # production refusal into a new exception or alter control flow.
            projection = arg if type(arg) is ingress.FiParentNeutralProjection else None
            self.adapter_returns.append(
                _AdapterReturn(receiver, arg, projection, frame.f_lineno)
            )
        if id(frame) in self._replay_products_frames:
            self._replay_products_frames.remove(id(frame))
            parent_input = frame.f_locals.get("parent_composition_receiving_input")
            checked_input = frame.f_locals.get("checked_transition_history_input")
            parent_output = frame.f_locals.get("parent_receiving_input_out")
            check_output = frame.f_locals.get("parent_receiving_check_result_out")
            self.replay_products_calls.append(
                _ReplayProductsCall(
                    parent_input_present=parent_input is not None,
                    checked_input_present=checked_input is not None,
                    parent_input_out_count=(
                        len(parent_output) if type(parent_output) is list else -1
                    ),
                    parent_check_out_count=(
                        len(check_output) if type(check_output) is list else -1
                    ),
                )
            )


@dataclass(frozen=True, slots=True)
class _NativeEvidence:
    process_returns: tuple[_ProcessReturn, ...]
    adapter_calls: tuple[object, ...]
    adapter_returns: tuple[_AdapterReturn, ...]
    adapter_exceptions: tuple[_AdapterException, ...]
    replay_products_calls: tuple[_ReplayProductsCall, ...]
    checker_calls: tuple[tuple[str, int], ...]
    replay_result: object | None
    raised: BaseException | None


_EXPECTED_PARENT_REFUSALS = (
    TimelineCheckedHistoryCompositionRefusal,
    ingress.FinlandParentOutsideOrdinaryCompositionOutcomeRefusal,
    replay_entrypoint.FinlandParentCompositionReceivingOutcomeRefusal,
    replay_entrypoint.FinlandParentCompositionReceivingRefusal,
)


def _exception_label(exception: BaseException | None) -> str | None:
    if exception is None:
        return None
    return f"{type(exception).__module__}.{type(exception).__qualname__}: {exception}"


def _exception_chain(exception: BaseException | None) -> tuple[str, ...]:
    chain: list[str] = []
    seen: set[int] = set()
    current = exception
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        label = _exception_label(current)
        assert label is not None
        chain.append(label)
        cause = current.__cause__
        current = cause if cause is not None else current.__context__
    return tuple(chain)


def _snapshot_exception(exception: BaseException) -> _ExceptionSnapshot:
    return _ExceptionSnapshot(
        exception_type=(
            f"{type(exception).__module__}.{type(exception).__qualname__}"
        ),
        message=str(exception),
        cause=_exception_label(exception.__cause__),
        context=_exception_label(exception.__context__),
        chain=_exception_chain(exception),
        traceback_text="".join(traceback.format_exception(exception)),
    )


def _run_native_replay() -> _NativeEvidence:
    observer = _ProfileCapture.create()
    store = TransparentCorpusStore(
        Farchive("data/finlex.farchive", readonly=True),
        cache_only=True,
    )
    previous_profile = sys.getprofile()
    previous_trace = sys.gettrace()
    replay_result: object | None = None
    raised: BaseException | None = None
    try:
        sys.setprofile(observer.callback)
        sys.settrace(observer.trace_adapter_exception)
        replay_result = replay_xml(
            request=ReplayXmlRequest(
                parent_id=_PARENT_ID,
                mode="official_consolidation",
                corpus=store,
                quiet=True,
                build_full_products=True,
                expression_lane=FinlandExpressionLane.fi_johtolause_sv_body(),
            )
        )
    except _EXPECTED_PARENT_REFUSALS as error:
        raised = error
    except RuntimeError as error:
        if str(error) != "Outside-ordinary parent arm requires exactly one Core receiving input":
            raise
        raised = error
    finally:
        sys.settrace(previous_trace)
        sys.setprofile(previous_profile)
        store.close()
    evidence = _NativeEvidence(
        process_returns=tuple(observer.process_returns),
        adapter_calls=tuple(observer.adapter_calls),
        adapter_returns=tuple(observer.adapter_returns),
        adapter_exceptions=tuple(observer.adapter_exceptions),
        replay_products_calls=tuple(observer.replay_products_calls),
        checker_calls=tuple(sorted(observer.checker_calls.items())),
        replay_result=replay_result,
        raised=raised,
    )
    raised_snapshot = (
        None if evidence.raised is None else _snapshot_exception(evidence.raised)
    )
    report_path = Path(
        os.environ.get(
            "LAWVM_NATIVE_EVIDENCE_REPORT",
            "/tmp/fi_sparse_projection_native.json",
        )
    )
    report_path.write_text(
        json.dumps(
            {
                "parent_id": _PARENT_ID,
                "process_return_count": len(evidence.process_returns),
                "process_amendments": [
                    row.call.amendment_id for row in evidence.process_returns
                ],
                "adapter_call_count": len(evidence.adapter_calls),
                "adapter_return_count": len(evidence.adapter_returns),
                "receiver_types": [
                    type(row.receiver).__name__ for row in evidence.adapter_returns
                ],
                "adapter_return_types": [
                    type(row.returned).__name__ for row in evidence.adapter_returns
                ],
                "adapter_returns": [
                    {
                        "receiver_type": type(row.receiver).__name__,
                        "returned_type": type(row.returned).__name__,
                        "frame_lineno": row.frame_lineno,
                    }
                    for row in evidence.adapter_returns
                ],
                "adapter_exceptions": [
                    {
                        "frame_lineno": row.frame_lineno,
                        "exception_type": row.snapshot.exception_type,
                        "message": row.snapshot.message,
                        "cause": row.snapshot.cause,
                        "context": row.snapshot.context,
                        "chain": list(row.snapshot.chain),
                        "traceback": row.snapshot.traceback_text,
                    }
                    for row in evidence.adapter_exceptions
                ],
                "replay_products_calls": [
                    {
                        "parent_input_present": row.parent_input_present,
                        "checked_input_present": row.checked_input_present,
                        "parent_input_out_count": row.parent_input_out_count,
                        "parent_check_out_count": row.parent_check_out_count,
                    }
                    for row in evidence.replay_products_calls
                ],
                "checker_calls": dict(evidence.checker_calls),
                "replay_result_type": (
                    None if evidence.replay_result is None else type(evidence.replay_result).__name__
                ),
                "raised_type": None if evidence.raised is None else type(evidence.raised).__name__,
                "raised_exception": (
                    None
                    if raised_snapshot is None
                    else {
                        "exception_type": raised_snapshot.exception_type,
                        "message": raised_snapshot.message,
                        "cause": raised_snapshot.cause,
                        "context": raised_snapshot.context,
                        "chain": list(raised_snapshot.chain),
                        "traceback": raised_snapshot.traceback_text,
                    }
                ),
            },
            indent=2,
        )
        + "\n"
    )
    return evidence


@pytest.fixture(scope="session")
def native_evidence() -> _NativeEvidence:
    return _run_native_replay()


def _selected_adapter(evidence: _NativeEvidence) -> _AdapterReturn:
    for row in evidence.adapter_returns:
        receiver = cast(
            ingress.FinlandParentCompositionReceivingAgreement
            | ingress.FinlandParentCompositionReceivingDisagreement
            | ingress.FinlandParentOutsideOrdinaryCompositionAgreement,
            row.receiver,
        )
        ids = {terminal.source_work_id for terminal in receiver.candidate.source_terminals}
        if (
            {source for source, _path in _CONTROL_PATHS} <= ids
            and row.projection is not None
        ):
            return row
    pytest.fail("actual adapter returned no candidate containing all native controls")


def _receiver(row: _AdapterReturn) -> (
    ingress.FinlandParentCompositionReceivingAgreement
    | ingress.FinlandParentCompositionReceivingDisagreement
    | ingress.FinlandParentOutsideOrdinaryCompositionAgreement
):
    return cast(
        ingress.FinlandParentCompositionReceivingAgreement
        | ingress.FinlandParentCompositionReceivingDisagreement
        | ingress.FinlandParentOutsideOrdinaryCompositionAgreement,
        row.receiver,
    )


def _projection(row: _AdapterReturn) -> ingress.FiParentNeutralProjection:
    projection = row.projection
    assert type(projection) is ingress.FiParentNeutralProjection
    return projection


def _terminal(
    source_terminals: tuple[FinlandParentSourceProcessTerminal, ...],
    source_work_id: str,
) -> FinlandParentSourceProcessTerminal:
    matches = tuple(
        terminal
        for terminal in source_terminals
        if terminal.source_work_id == source_work_id
    )
    assert len(matches) == 1, f"expected one terminal for {source_work_id}, got {len(matches)}"
    return matches[0]


def _neutral_terminal(
    source_terminals: tuple[core.TimelineParentCompositionProcessTerminal, ...],
    source_work_id: str,
) -> core.TimelineParentCompositionProcessTerminal:
    matches = tuple(
        terminal
        for terminal in source_terminals
        if terminal.source_work_id == source_work_id
    )
    assert len(matches) == 1, f"expected one neutral terminal for {source_work_id}, got {len(matches)}"
    return matches[0]


def _process_evidence(terminal: FinlandParentSourceProcessTerminal) -> FinlandCompositionProcessEvidence:
    process = terminal.process_evidence
    assert type(process) is FinlandCompositionProcessEvidence
    return process


def _capture_original(capture: object) -> FiAppliedMemberEmissionCapture:
    if type(capture) is FiAppliedMemberEmissionCapture:
        return capture
    if type(capture) is FiProjectedSparseMemberEmissionCapture:
        return capture.original_capture
    raise TypeError(f"unexpected native capture type: {type(capture).__name__}")


def _member_at(
    process: FinlandCompositionProcessEvidence,
    target_path: tuple[tuple[str, str], ...],
) -> AppliedGroupMemberEvidence:
    matches = tuple(
        member
        for member in process.applied_members
        if member.exact_target_state is not None
        and member.exact_target_state.path == target_path
    )
    assert len(matches) == 1, f"expected one applied member for {target_path}, got {len(matches)}"
    return matches[0]


def _core_refusals(
    execution: core.TimelineParentProcessExecutionEvidence,
) -> list[tuple[str, str, str]]:
    refusals: list[tuple[str, str, str]] = []

    def refuse(code: object, path: str, detail: str) -> None:
        refusals.append((getattr(code, "value", str(code)), path, detail))

    core.check_timeline_parent_member_emission_relations(
        execution,
        path="native_test.execution_evidence",
        refuse=refuse,
        terminal=None,
    )
    return refusals


def _core_projection_account_refusals(
    execution: core.TimelineParentProcessExecutionEvidence,
    terminal: core.TimelineParentCompositionProcessTerminal,
    *,
    account: core.TimelineParentProjectedSparseProcessAccount | None = None,
) -> list[tuple[str, str, str]]:
    """Run the maintained Core state-account checker on retained evidence."""

    actual_account = execution.projected_sparse_process_account if account is None else account
    refusals: list[tuple[str, str, str]] = []

    def refuse(code: object, path: str, detail: str) -> None:
        refusals.append((getattr(code, "value", str(code)), path, detail))

    core._check_projected_sparse_process_account(
        actual_account,
        execution,
        terminal,
        path="native_test.execution_evidence",
        refuse=refuse,
    )
    return refusals


def _native_projected_control(
    evidence: _NativeEvidence,
) -> tuple[
    FinlandCompositionProcessEvidence,
    core.TimelineParentCompositionProcessTerminal,
    core.TimelineParentProcessExecutionEvidence,
    sparse.FiProcessEmissionProjectionAccount,
]:
    """Return one actual projected §6/§11 process and its neutral account."""

    row = _selected_adapter(evidence)
    projection = _projection(row)
    source_terminal = _terminal(_receiver(row).candidate.source_terminals, "2013/910")
    process = _process_evidence(source_terminal)
    neutral_terminal = _neutral_terminal(
        projection.receiving_input.source_terminals,
        "2013/910",
    )
    execution = neutral_terminal.execution_evidence
    assert type(execution) is core.TimelineParentProcessExecutionEvidence
    account = process.emission_projection_account
    assert type(account) is sparse.FiProcessEmissionProjectionAccount
    assert type(execution.projected_sparse_process_account) is core.TimelineParentProjectedSparseProcessAccount
    return process, neutral_terminal, execution, account


def _replace_native_process_projection(
    process: FinlandCompositionProcessEvidence,
    *,
    account: sparse.FiProcessEmissionProjectionAccount,
    captures: tuple[object, ...] | None = None,
    emitted_operations: tuple[object, ...] | None = None,
    returned_state: object | None = None,
) -> FinlandCompositionProcessEvidence:
    """Keep the process carrier internally joined while forging post-run evidence."""

    values: dict[str, object] = {"emission_projection_account": account}
    if captures is not None:
        values["member_emission_captures"] = captures
    if emitted_operations is not None:
        values["emitted_operations"] = emitted_operations
        values["unjoined_emission_population"] = replace(
            process.unjoined_emission_population,
            emitted_operations=emitted_operations,
        )
    if returned_state is not None:
        values["returned_state"] = returned_state
    return replace(process, **values)


def _format_findings(findings: tuple[FinlandParentReceivingFinding, ...]) -> str:
    return "; ".join(
        f"{finding.path}: {finding.detail}"
        for finding in findings
    )


def test_native_observer_retains_actual_process_adapter_and_receiver(
    native_evidence: _NativeEvidence,
) -> None:
    """The observer retains both controls without replacing any production call."""

    process_ids = {row.call.amendment_id for row in native_evidence.process_returns}
    assert {"2013/910", "2013/1193"} <= process_ids
    assert native_evidence.adapter_calls
    row = _selected_adapter(native_evidence)
    receiver = _receiver(row)
    projection = _projection(row)
    assert len(receiver.candidate.source_terminals) == len(
        projection.receiving_input.source_terminals
    )
    assert tuple(
        terminal.source_work_id for terminal in receiver.candidate.source_terminals
    ) == tuple(
        terminal.source_work_id
        for terminal in projection.receiving_input.source_terminals
    )
    assert native_evidence.raised is None or isinstance(
        native_evidence.raised,
        _EXPECTED_PARENT_REFUSALS,
    )


def test_native_observer_retains_replay_product_branch_activity(
    native_evidence: _NativeEvidence,
) -> None:
    """The observer records both replay-product receiving inputs and outputs."""

    assert native_evidence.replay_products_calls
    assert all(
        call.parent_input_out_count >= 0
        and call.parent_check_out_count >= 0
        for call in native_evidence.replay_products_calls
    )


def test_native_controls_retain_fi_accounts_and_identity_population(
    native_evidence: _NativeEvidence,
) -> None:
    """Both §6/§11 and the 2013/1193 control remain actual FI members."""

    row = _selected_adapter(native_evidence)
    receiver = _receiver(row)
    for source_work_id, target_path in _CONTROL_PATHS:
        source_terminal = _terminal(receiver.candidate.source_terminals, source_work_id)
        process = _process_evidence(source_terminal)
        projection = _projection(row)
        neutral_terminal = _neutral_terminal(
            projection.receiving_input.source_terminals,
            source_work_id,
        )
        execution = neutral_terminal.execution_evidence  # type: ignore[attr-defined]
        assert type(execution) is core.TimelineParentProcessExecutionEvidence
        member = _member_at(process, target_path)
        account = member.subsection_replace_context_account
        assert account is not None and account.accounted
        assert not check_subsection_replace_member_occurrence(member)
        captures = tuple(
            capture
            for capture in process.member_emission_captures
            if _capture_original(capture).applied_member is member
        )
        assert len(captures) <= 1
        assert len(execution.applied_members) == len(process.applied_members)
        assert len(execution.emitted_operations) == len(process.emitted_operations)


def test_native_connected_projection_passes_actual_fi_and_core_checkers(
    native_evidence: _NativeEvidence,
) -> None:
    """Connected candidates must pass the maintained FI and Core checkers."""

    row = _selected_adapter(native_evidence)
    receiver = _receiver(row)
    projection = _projection(row)
    fi_findings = ingress.check_finland_parent_neutral_original_copy(
        expected_population=receiver.expected_population,
        candidate=receiver.candidate,
        receiver_result=receiver,
        prepared_input_relation=receiver.prepared_input_relation,
        proposed_input=projection.receiving_input,
        emission_bindings=projection.emission_bindings,
        source_bindings=projection.source_bindings,
    )
    assert not fi_findings, _format_findings(fi_findings)

    projected_count = 0
    for source_work_id, target_path in _CONTROL_PATHS[:2]:
        source_terminal = _terminal(receiver.candidate.source_terminals, source_work_id)
        process = _process_evidence(source_terminal)
        if source_work_id != "2013/910":
            continue
        projection_residuals = sparse.check_finland_emission_projection(process)
        assert not projection_residuals, projection_residuals
        neutral_terminal = _neutral_terminal(
            projection.receiving_input.source_terminals,
            source_work_id,
        )
        execution = neutral_terminal.execution_evidence  # type: ignore[attr-defined]
        assert type(execution) is core.TimelineParentProcessExecutionEvidence
        member = _member_at(process, target_path)
        relations = tuple(
            relation
            for relation in execution.member_emission_relations
            if type(relation) is core.TimelineParentProjectedSparseMemberEmissionRelation
            and relation.member.exact_target_state is not None
            and relation.member.exact_target_state.path == target_path
        )
        assert len(relations) == 1
        relation = relations[0]
        assert relation.original_candidate is not relation.final_operation
        assert relation.member.exact_target_state is not None
        assert member.exact_target_state is not None
        assert relation.member.exact_target_state.path == member.exact_target_state.path
        refusals = _core_refusals(execution)
        assert not refusals, refusals
        projected_count += 1
    assert projected_count == 2
    checker_calls = dict(native_evidence.checker_calls)
    assert checker_calls.get("fi_original_copy", 0) >= 1
    assert checker_calls.get("core_member_relations", 0) >= 1


def test_native_fi_original_copy_guard_rejects_hostile_retained_values(
    native_evidence: _NativeEvidence,
) -> None:
    """Replacing retained FI input after the run remains visibly rejectable."""

    row = _selected_adapter(native_evidence)
    receiver = _receiver(row)
    projection = _projection(row)
    hostile_input = replace(
        projection.receiving_input,
        source_terminals=tuple(reversed(projection.receiving_input.source_terminals)),
    )
    findings = ingress.check_finland_parent_neutral_original_copy(
        expected_population=receiver.expected_population,
        candidate=receiver.candidate,
        receiver_result=receiver,
        prepared_input_relation=receiver.prepared_input_relation,
        proposed_input=hostile_input,
        emission_bindings=projection.emission_bindings,
        source_bindings=projection.source_bindings,
    )
    assert findings
    assert any("source_terminals" in finding.path for finding in findings)

    assert len(projection.emission_bindings) >= 2
    hostile_bindings = tuple(reversed(projection.emission_bindings))
    binding_findings = ingress.check_finland_parent_neutral_original_copy(
        expected_population=receiver.expected_population,
        candidate=receiver.candidate,
        receiver_result=receiver,
        prepared_input_relation=receiver.prepared_input_relation,
        proposed_input=projection.receiving_input,
        emission_bindings=hostile_bindings,
        source_bindings=projection.source_bindings,
    )
    assert binding_findings
    assert any("emission_bindings" in finding.path for finding in binding_findings)


def test_native_core_accepts_original_g_but_rejects_legacy_f_hold(
    native_evidence: _NativeEvidence,
) -> None:
    """The incumbent direct relation still proves ``g``; it cannot hold ``f``."""

    row = _selected_adapter(native_evidence)
    receiver = _receiver(row)
    projection = _projection(row)
    neutral_terminal = _neutral_terminal(
        projection.receiving_input.source_terminals,
        "2013/910",
    )
    execution = neutral_terminal.execution_evidence  # type: ignore[attr-defined]
    assert type(execution) is core.TimelineParentProcessExecutionEvidence
    projected = tuple(
        relation
        for relation in execution.member_emission_relations
        if type(relation) is core.TimelineParentProjectedSparseMemberEmissionRelation
    )
    assert projected

    legacy_final_relations = tuple(
        core.TimelineParentMemberEmissionRelation(
            member=relation.member,
            emitted_operation=relation.final_operation,
            payload_correspondence=relation.payload_correspondence,
            storage_root_prefix=relation.storage_root_prefix,
        )
        if type(relation) is core.TimelineParentProjectedSparseMemberEmissionRelation
        else relation
        for relation in execution.member_emission_relations
    )
    legacy_execution = replace(
        execution,
        member_emission_relations=legacy_final_relations,
    )
    legacy_refusals = _core_refusals(legacy_execution)
    assert legacy_refusals
    assert any(
        "emitted_operation" in path or "coalescence" in detail
        for _code, path, detail in legacy_refusals
    )

    direct_candidate_relations = tuple(
        core.TimelineParentMemberEmissionRelation(
            member=relation.member,
            emitted_operation=(
                relation.original_candidate
                if type(relation)
                is core.TimelineParentProjectedSparseMemberEmissionRelation
                else relation.emitted_operation
            ),
            payload_correspondence=relation.payload_correspondence,
            storage_root_prefix=relation.storage_root_prefix,
        )
        if type(relation) is core.TimelineParentProjectedSparseMemberEmissionRelation
        else relation
        for relation in execution.member_emission_relations
    )
    direct_candidates = tuple(
        relation.original_candidate
        if type(relation) is core.TimelineParentProjectedSparseMemberEmissionRelation
        else relation.emitted_operation
        for relation in execution.member_emission_relations
    )
    original_g_execution = replace(
        execution,
        coalescence_input_operations=direct_candidates,
        coalesced_candidate_operations=direct_candidates,
        admission_input_operations=direct_candidates,
        admission_accepted_operations=direct_candidates,
        emitted_operations=direct_candidates,
        member_emission_relations=direct_candidate_relations,
        projected_sparse_process_account=None,
        unresolved_member_emission_population=None,
    )
    assert not _core_refusals(original_g_execution)


@pytest.mark.parametrize("attack", ["omit", "duplicate", "foreign", "rejected"])
def test_native_fi_projection_rejects_false_pair_population(
    native_evidence: _NativeEvidence,
    attack: str,
) -> None:
    """Actual FI pair custody rejects omission, duplication, and false candidates."""

    process, _neutral_terminal, _execution, account = _native_projected_control(
        native_evidence
    )
    nonidentity = tuple(
        pair
        for pair in account.pairs
        if pair.candidate_operation is not pair.emitted_operation
    )
    assert nonidentity, "native control did not retain a non-identity sanitizer pair"
    pair = nonidentity[0]
    if attack == "omit":
        hostile_pairs = tuple(
            item for item in account.pairs if item is not pair
        )
    elif attack == "duplicate":
        hostile_pairs = (*account.pairs, pair)
    elif attack == "foreign":
        foreign = replace(pair)
        hostile_pairs = tuple(
            foreign if item is pair else item
            for item in account.pairs
        )
    else:
        # A final operation is not an admitted candidate occurrence.  Retain
        # it as a structurally typed pair so the FI checker must reject the
        # false candidate rather than treating its value as authority.
        rejected = replace(
            pair,
            candidate_operation=pair.emitted_operation,
            payload_delta=None,
            provenance_before=pair.emitted_operation.provenance_tags,
        )
        hostile_pairs = tuple(
            rejected if item is pair else item
            for item in account.pairs
        )
    hostile_account = replace(account, pairs=hostile_pairs)
    hostile_process = _replace_native_process_projection(
        process,
        account=hostile_account,
    )
    residuals = sparse.check_finland_emission_projection(hostile_process)
    assert residuals, attack
    assert any(
        residual.reason
        in {
            sparse.FiSparseProjectionReason.PAIR_MISSING,
            sparse.FiSparseProjectionReason.ENDPOINT_MISMATCH,
            sparse.FiSparseProjectionReason.POPULATION,
            sparse.FiSparseProjectionReason.DELTA_MISMATCH,
        }
        for residual in residuals
    ), residuals


@pytest.mark.parametrize("attack", ["omit", "duplicate", "foreign"])
def test_native_fi_original_copy_rejects_false_emission_bindings(
    native_evidence: _NativeEvidence,
    attack: str,
) -> None:
    """The FI receiving checker retains binding conservation after the run."""

    row = _selected_adapter(native_evidence)
    receiver = _receiver(row)
    projection = _projection(row)
    bindings = projection.emission_bindings
    assert bindings
    if attack == "omit":
        hostile_bindings = bindings[:-1]
    elif attack == "duplicate":
        hostile_bindings = (bindings[0], *bindings)
    else:
        compatible = next(
            (
                candidate
                for candidate in bindings[1:]
                if type(candidate.original_capture) is type(bindings[0].original_capture)
                and type(candidate.neutral_emission) is type(bindings[0].neutral_emission)
            ),
            None,
        )
        assert compatible is not None, "native bindings lack a same-species foreign endpoint"
        hostile_bindings = (
            replace(bindings[0], original_capture=compatible.original_capture),
            *bindings[1:],
        )
    findings = ingress.check_finland_parent_neutral_original_copy(
        expected_population=receiver.expected_population,
        candidate=receiver.candidate,
        receiver_result=receiver,
        prepared_input_relation=receiver.prepared_input_relation,
        proposed_input=projection.receiving_input,
        emission_bindings=hostile_bindings,
        source_bindings=projection.source_bindings,
    )
    assert findings, attack
    assert any("emission_bindings" in finding.path for finding in findings), findings


def test_native_fi_rejects_coherent_unapproved_attribute_deletion(
    native_evidence: _NativeEvidence,
) -> None:
    """A coherent non-marker deletion remains outside the FI permission set."""

    process, _neutral_terminal, _execution, account = _native_projected_control(
        native_evidence
    )
    candidates = tuple(
        (pair, region)
        for pair in account.pairs
        if pair.candidate_operation is not pair.emitted_operation
        for region in account.regions
        if region.capture.sanitizer_pair is pair
    )
    assert candidates, "native control lacks a projected pair/region join"
    pair, region = candidates[0]
    payload = pair.emitted_operation.payload
    assert payload is not None
    removed_name = next(
        (
            name
            for name in (
                "source_note",
                "lawvm_source_positional_label",
                "lawvm_expression_payload_source_positional_witness",
            )
            if name in payload.attrs
        ),
        None,
    )
    assert removed_name is not None, "native payload lacks a retained unapproved attribute"
    attrs = dict(payload.attrs)
    del attrs[removed_name]
    forged_payload = replace(payload, attrs=attrs)
    forged_final = replace(pair.emitted_operation, payload=forged_payload)
    candidate_payload = pair.candidate_operation.payload
    assert candidate_payload is not None
    forged_pair = replace(
        pair,
        emitted_operation=forged_final,
        payload_delta=sparse.capture_node_delta(candidate_payload, forged_payload),
    )
    forged_capture = replace(region.capture, sanitizer_pair=forged_pair)
    forged_region = replace(region, capture=forged_capture)
    target_path = region.storage_root_prefix + forged_capture.original_capture.projection.target_path
    returned = replace(
        account.returned_state,
        exclusively_owned_root=tree_ops.replace_at_required(
            account.returned_state.to_ir_node(),
            target_path,
            forged_payload,
        ),
    )
    forged_account = replace(
        account,
        pairs=tuple(forged_pair if item is pair else item for item in account.pairs),
        regions=tuple(forged_region if item is region else item for item in account.regions),
        returned_state=returned,
    )
    captures = tuple(
        forged_capture if item is region.capture else item
        for item in process.member_emission_captures
    )
    emitted = tuple(
        forged_final if item is pair.emitted_operation else item
        for item in process.emitted_operations
    )
    hostile_process = _replace_native_process_projection(
        replace(process, returned_state=returned),
        account=forged_account,
        captures=captures,
        emitted_operations=emitted,
        returned_state=returned,
    )
    residuals = sparse.check_finland_emission_projection(hostile_process)
    assert residuals
    assert any(
        residual.reason
        in {
            sparse.FiSparseProjectionReason.DELTA_MISMATCH,
            sparse.FiSparseProjectionReason.POLICY_UNSUPPORTED,
        }
        for residual in residuals
    ), residuals


@pytest.mark.parametrize(
    "attack",
    ["omit", "duplicate", "foreign_endpoint", "rejected_pair", "disconnect", "state_region"],
)
def test_native_core_projected_account_rejects_false_state_and_pair_links(
    native_evidence: _NativeEvidence,
    attack: str,
) -> None:
    """Core's maintained projected-account checker stays live on native evidence."""

    _process, neutral_terminal, execution, _fi_account = _native_projected_control(
        native_evidence
    )
    account = execution.projected_sparse_process_account
    assert type(account) is core.TimelineParentProjectedSparseProcessAccount
    projected_pairs = tuple(
        pair
        for pair in account.pairs
        if pair.final_operation is not pair.candidate_operation
    )
    assert projected_pairs
    pair = projected_pairs[0]
    if attack == "omit":
        hostile_account = replace(
            account,
            pairs=tuple(item for item in account.pairs if item is not pair),
        )
        hostile_execution = execution
    elif attack == "duplicate":
        hostile_account = replace(account, pairs=(*account.pairs, pair))
        hostile_execution = execution
    elif attack == "foreign_endpoint":
        foreign = next(
            (item for item in account.pairs if item is not pair),
            replace(pair),
        )
        hostile_account = replace(
            account,
            pairs=tuple(foreign if item is pair else item for item in account.pairs),
        )
        hostile_execution = execution
    elif attack == "rejected_pair":
        rejected = replace(
            pair,
            candidate_operation=pair.final_operation,
            payload_delta=None,
            provenance_before=pair.final_operation.provenance_tags,
        )
        hostile_account = replace(
            account,
            pairs=tuple(rejected if item is pair else item for item in account.pairs),
        )
        hostile_execution = execution
    elif attack == "disconnect":
        hostile_account = account
        removed_relation = next(
            relation
            for relation in execution.member_emission_relations
            if type(relation) is core.TimelineParentProjectedSparseMemberEmissionRelation
            and relation.operation_pair is pair
        )
        hostile_execution = replace(
            execution,
            member_emission_relations=tuple(
                relation
                for relation in execution.member_emission_relations
                if relation is not removed_relation
            ),
        )
    else:
        hostile_account = replace(
            account,
            returned_state=account.before_apply_state,
            returned_revision=account.before_apply_revision,
        )
        hostile_execution = execution
    refusals = _core_projection_account_refusals(
        hostile_execution,
        neutral_terminal,
        account=hostile_account,
    )
    assert refusals, attack
    assert any("projection" in path for _code, path, _detail in refusals), refusals
