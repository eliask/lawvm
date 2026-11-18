"""Native, read-only evidence for the Finland sparse projection seam.

The tests in this module deliberately observe the production replay call.  The
observer never replaces a guard, adapter, sanitizer, or receiver.  Hostile
values are made only after the real run and are passed to the maintained FI or
Core checker, so a green test still proves checker liveness rather than a
monkeypatched production path.

The run is opt-in because the cache-only corpus replay is multi-minute on a
clean tree.  Use ``LAWVM_RUN_NATIVE_EVIDENCE=1`` under the bounded 8G runner.

Observation uses temporary call-through wraps on exact production callables
only — never process-wide ``sys.setprofile`` (that made a single fixture setup
exceed twenty CPU-minutes).
"""

import json
import os
import re
import traceback
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

import pytest
from farchive import Farchive

from lawvm.core import timeline_results as core
from lawvm.core import tree_ops
from lawvm.core.ir import IRNode
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.timeline import TimelineCheckedHistoryCompositionRefusal
from lawvm.finland import checked_transition_history_ingress_check as ingress
from lawvm.finland import process_pipeline
from lawvm.finland import replay_entrypoint
from lawvm.finland import replay_product_assembly
from lawvm.finland import replay_products
from lawvm.finland import sparse_emission_projection as sparse
from lawvm.finland.expression_lane import FinlandExpressionLane
from lawvm.finland.apply_loop_state import AppliedGroupMemberEvidence
from lawvm.finland.process_call import ResolvedProcessAmendmentCall
from lawvm.finland.process_result_builder import FinlandCompositionProcessEvidence
from lawvm.finland.replay_history_emission import (
    FiAppliedMemberEmissionCapture,
    FiUnassignedSparsePreserveProjection,
)
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.subsection_context_account import (
    SubsectionReplaceContextResidualCode,
    check_subsection_replace_member_occurrence,
)
from lawvm.finland._receipt_path_norm import _qualify_canonical_receipt_storage_path
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.finland.checked_transition_history_ingress_check import (
    FinlandParentReceivingFinding,
    FinlandParentSourceProcessTerminal,
)

FiProjectedSparseMemberEmissionCapture = sparse.FiProjectedSparseMemberEmissionCapture

# Capture production callables before any test-time wrap so post-run Core/FI
# probes never accidentally invoke a leftover observer wrapper.
_REAL_PROCESS_MUUTOSLAKI = process_pipeline.process_muutoslaki_resolved
_REAL_ADAPTER = ingress.adapt_finland_parent_receiving_to_core_input
_REAL_BUILD_REPLAY_PRODUCTS = replay_products.build_replay_products
_REAL_BUILD_REPLAY_PRODUCTS_ASSEMBLY = replay_product_assembly.build_replay_products
_REAL_FI_ORIGINAL_COPY = ingress.check_finland_parent_neutral_original_copy
_REAL_CORE_MEMBER_RELATIONS = core.check_timeline_parent_member_emission_relations
_REAL_CORE_RECEIVING = core.check_timeline_parent_composition_receiving
_REAL_CORE_PROJECTED_ACCOUNT = core._check_projected_sparse_process_account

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

# Opt-in skip lives on the session ``native_evidence`` fixture so ``--affected``
# still collects the always-on wrap-restore probe (no empty shard / no ``--run-slow``
# requirement for that probe). Archive replay remains gated by
# ``LAWVM_RUN_NATIVE_EVIDENCE=1``.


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
    """Call-through observation of exact production seams (no setprofile)."""

    process_returns: list[_ProcessReturn]
    adapter_calls: list[object]
    adapter_returns: list[_AdapterReturn]
    adapter_exceptions: list[_AdapterException]
    replay_products_calls: list[_ReplayProductsCall]
    checker_calls: dict[str, int]

    @classmethod
    def create(cls) -> _ProfileCapture:
        return cls([], [], [], [], [], {})


def _install_native_observers(observer: _ProfileCapture) -> Callable[[], None]:
    """Wrap exact production callables; return a restore callback.

    ``build_replay_products`` is rebound on the owning module and on
    ``replay_product_assembly`` (the module-level import ``replay_xml`` uses).
    Adapter / FI original-copy wraps sit on ``ingress`` so late local imports
    inside ``build_replay_products`` observe them.  Every wrapper calls through
    to the real function — none replace a guard or adapter.
    """

    def process_wrapper(*args: Any, **kwargs: Any) -> object:
        process_call = kwargs.get("process_call")
        if type(process_call) is not ResolvedProcessAmendmentCall and args:
            maybe = args[0]
            if type(maybe) is ResolvedProcessAmendmentCall:
                process_call = maybe
        result = _REAL_PROCESS_MUUTOSLAKI(*args, **kwargs)
        if type(process_call) is ResolvedProcessAmendmentCall:
            observer.process_returns.append(_ProcessReturn(process_call, result))
        return result

    def adapter_wrapper(*args: Any, **kwargs: Any) -> object:
        receiver = args[0] if args else kwargs.get("disagreement")
        observer.adapter_calls.append(receiver)
        try:
            returned = _REAL_ADAPTER(*args, **kwargs)
        except BaseException as error:
            observer.adapter_exceptions.append(
                _AdapterException(0, _snapshot_exception(error))
            )
            raise
        projection = (
            returned if type(returned) is ingress.FiParentNeutralProjection else None
        )
        observer.adapter_returns.append(
            _AdapterReturn(receiver, returned, projection, 0)
        )
        return returned

    def build_wrapper(*args: Any, **kwargs: Any) -> object:
        try:
            return _REAL_BUILD_REPLAY_PRODUCTS(*args, **kwargs)
        finally:
            parent_input = kwargs.get("parent_composition_receiving_input")
            checked_input = kwargs.get("checked_transition_history_input")
            parent_output = kwargs.get("parent_receiving_input_out")
            check_output = kwargs.get("parent_receiving_check_result_out")
            observer.replay_products_calls.append(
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

    def fi_copy_wrapper(*args: Any, **kwargs: Any) -> object:
        observer.checker_calls["fi_original_copy"] = (
            observer.checker_calls.get("fi_original_copy", 0) + 1
        )
        return _REAL_FI_ORIGINAL_COPY(*args, **kwargs)

    def core_member_wrapper(*args: Any, **kwargs: Any) -> object:
        observer.checker_calls["core_member_relations"] = (
            observer.checker_calls.get("core_member_relations", 0) + 1
        )
        return _REAL_CORE_MEMBER_RELATIONS(*args, **kwargs)

    def core_receiving_wrapper(*args: Any, **kwargs: Any) -> object:
        observer.checker_calls["core_receiving"] = (
            observer.checker_calls.get("core_receiving", 0) + 1
        )
        return _REAL_CORE_RECEIVING(*args, **kwargs)

    # Assign through Any modules so ty accepts temporary call-through wraps
    # without setattr (ruff B010) or invalid-assignment diagnostics.
    process_mod = cast(Any, process_pipeline)
    ingress_mod = cast(Any, ingress)
    products_mod = cast(Any, replay_products)
    assembly_mod = cast(Any, replay_product_assembly)
    core_mod = cast(Any, core)
    process_mod.process_muutoslaki_resolved = process_wrapper
    ingress_mod.adapt_finland_parent_receiving_to_core_input = adapter_wrapper
    products_mod.build_replay_products = build_wrapper
    assembly_mod.build_replay_products = build_wrapper
    ingress_mod.check_finland_parent_neutral_original_copy = fi_copy_wrapper
    core_mod.check_timeline_parent_member_emission_relations = core_member_wrapper
    core_mod.check_timeline_parent_composition_receiving = core_receiving_wrapper

    def restore() -> None:
        process_mod.process_muutoslaki_resolved = _REAL_PROCESS_MUUTOSLAKI
        ingress_mod.adapt_finland_parent_receiving_to_core_input = _REAL_ADAPTER
        products_mod.build_replay_products = _REAL_BUILD_REPLAY_PRODUCTS
        assembly_mod.build_replay_products = _REAL_BUILD_REPLAY_PRODUCTS_ASSEMBLY
        ingress_mod.check_finland_parent_neutral_original_copy = _REAL_FI_ORIGINAL_COPY
        core_mod.check_timeline_parent_member_emission_relations = (
            _REAL_CORE_MEMBER_RELATIONS
        )
        core_mod.check_timeline_parent_composition_receiving = _REAL_CORE_RECEIVING

    return restore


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
    restore_observers = _install_native_observers(observer)
    replay_result: object | None = None
    raised: BaseException | None = None
    try:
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
        restore_observers()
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
    if not _RUN_NATIVE_EVIDENCE:
        pytest.skip("set LAWVM_RUN_NATIVE_EVIDENCE=1 for the bounded native replay")
    return _run_native_replay()


def test_native_wrap_observers_restore_production_callables() -> None:
    """Always-on: call-through wraps install and restore exact production attrs."""

    observer = _ProfileCapture.create()
    restore = _install_native_observers(observer)
    assert process_pipeline.process_muutoslaki_resolved is not _REAL_PROCESS_MUUTOSLAKI
    assert ingress.adapt_finland_parent_receiving_to_core_input is not _REAL_ADAPTER
    assert replay_products.build_replay_products is not _REAL_BUILD_REPLAY_PRODUCTS
    assert (
        replay_product_assembly.build_replay_products
        is not _REAL_BUILD_REPLAY_PRODUCTS_ASSEMBLY
    )
    restore()
    assert process_pipeline.process_muutoslaki_resolved is _REAL_PROCESS_MUUTOSLAKI
    assert ingress.adapt_finland_parent_receiving_to_core_input is _REAL_ADAPTER
    assert replay_products.build_replay_products is _REAL_BUILD_REPLAY_PRODUCTS
    assert (
        replay_product_assembly.build_replay_products
        is _REAL_BUILD_REPLAY_PRODUCTS_ASSEMBLY
    )
    assert ingress.check_finland_parent_neutral_original_copy is _REAL_FI_ORIGINAL_COPY
    assert (
        core.check_timeline_parent_member_emission_relations
        is _REAL_CORE_MEMBER_RELATIONS
    )
    assert core.check_timeline_parent_composition_receiving is _REAL_CORE_RECEIVING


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
    terminal: core.TimelineParentCompositionProcessTerminal,
) -> list[tuple[str, str, str]]:
    """Run member-emission relations with the actual process terminal supplied.

    ``terminal=None`` is forbidden for family-qualification positives and
    hostiles; empty-interval proofs and process/state joins require the
    retained terminal object.
    """

    if not core.is_timeline_parent_process_terminal(terminal):
        raise TypeError("family Core checks require the actual process terminal")
    refusals: list[tuple[str, str, str]] = []

    def refuse(code: object, path: str, detail: str) -> None:
        refusals.append((getattr(code, "value", str(code)), path, detail))

    _REAL_CORE_MEMBER_RELATIONS(
        execution,
        path="native_test.execution_evidence",
        refuse=refuse,
        terminal=terminal,
    )
    return refusals


def _terminal_emission_bindings(
    projection: ingress.FiParentNeutralProjection,
    process: FinlandCompositionProcessEvidence,
) -> tuple[ingress.FiNeutralMemberEmissionBinding, ...]:
    process_captures = process.member_emission_captures
    return tuple(
        binding
        for binding in projection.emission_bindings
        if any(binding.original_capture is capture for capture in process_captures)
    )


def _source_binding_for(
    projection: ingress.FiParentNeutralProjection,
    source_work_id: str,
) -> ingress.FiNeutralSourceCompilationBinding:
    matches = tuple(
        binding
        for binding in projection.source_bindings
        if binding.original_terminal.source_work_id == source_work_id
    )
    assert len(matches) == 1, f"expected one source binding for {source_work_id}"
    return matches[0]


def _capture_kind(capture: object) -> str:
    if type(capture) is FiAppliedMemberEmissionCapture:
        return "direct"
    if type(capture) is FiProjectedSparseMemberEmissionCapture:
        return "projected"
    return type(capture).__name__


def _member_capture_count(
    process: FinlandCompositionProcessEvidence,
    member: AppliedGroupMemberEvidence,
) -> int:
    return sum(
        1
        for capture in process.member_emission_captures
        if _capture_original(capture).applied_member is member
    )


@pytest.mark.skipif(not _RUN_NATIVE_EVIDENCE, reason="requires native archive replay")
def test_native_anchored_sparse_replacement_requires_complete_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.corpus_pin_helpers import replay_xml_for_test

    checked_projection = sparse.check_finland_emission_projection
    expected = {
        ("2020/1021", "op_0"): {(1, False)},
        ("2018/287", "op_0"): {(1, False)},
        ("2023/497", "op_16"): {(1, False)},
        ("2023/497", "op_18"): {(1, False)},
        ("2025/133", "op_2"): {(1, False)},
        ("2025/201", "op_12"): {(1, False)},
        ("2025/201", "op_15"): {(1, False)},
        ("2025/933", "op_9"): {(1, False)},
        ("2025/933", "op_11"): {(1, False)},
        ("2025/933", "op_12"): {(1, False)},
        ("2025/933", "op_15"): {(1, False)},
    }
    historical_key = ("2021/730", "op_3")
    section = (("part", "2"), ("chapter", "4"), ("section", "26a"))
    physical_target = (*section, ("subsection", "1"))
    expected[historical_key] = {(1, False)}
    observations = {key: set[tuple[int, bool]]() for key in expected}
    observed_history: list[FiAppliedMemberEmissionCapture] = []

    def observe(process: FinlandCompositionProcessEvidence) -> tuple[sparse.FiSparseProjectionResidual, ...]:
        residuals = checked_projection(process)
        for member in process.applied_members:
            operation = member.rop.op.lo
            if operation is None or operation.source is None:
                continue
            key = (operation.source.statute_id, operation.op_id)
            if key not in observations:
                continue
            missing_original = any(
                residual.operation is operation
                and residual.reason.value == "absent_originals"
                for residual in residuals
            )
            observations[key].add(
                (_member_capture_count(process, member), missing_original)
            )
            if key == historical_key:
                (capture,) = (
                    _capture_original(candidate)
                    for candidate in process.member_emission_captures
                    if _capture_original(candidate).applied_member is member
                )
                if all(prior is not capture for prior in observed_history):
                    observed_history.append(capture)
        return residuals

    monkeypatch.setattr(ingress, "check_finland_emission_projection", observe)
    with pytest.raises(
        replay_entrypoint.FinlandParentCompositionReceivingOutcomeRefusal
    ) as refusal:
        replay_xml_for_test("2013/588", as_of="2020-01-01", mode="legal_pit", quiet=True)

    assert observations == expected
    disagreement = refusal.value.finland_disagreement
    findings = disagreement.findings
    assert any(finding.path.endswith("member_emission_captures.emitted_operation") for finding in findings)
    assert any(finding.path.endswith("complete_section_replace_audit_refinement.riders") for finding in findings)
    assert not any(finding.path.endswith("member_emission_captures.historical_occurrence") for finding in findings)

    (capture,) = observed_history
    member = capture.applied_member
    authored_target = physical_target[1:]
    assert type(capture.projection) is FiUnassignedSparsePreserveProjection
    assert capture.projection.target_path == physical_target
    assert capture.source_operation.target.path == authored_target
    assert capture.normalized_operation.target.path == authored_target
    assert capture.emitted_operation.target.path == physical_target
    assert capture.emitted_operation.op_id == "exact_descendant_timeline_op_3"
    assert member.exact_target_state is not None
    assert member.exact_target_state.path == physical_target
    assert member.write_receipt is not None
    assert member.write_receipt.replaced_paths == ((*physical_target, ("content", "")),)
    assert member.full_tree_before is not None
    assert member.full_tree_after is not None
    assert member.source_rop is not None and member.source_rop.target_version_statute_id == "2017/590"
    assert capture.source_operation is member.source_rop.op.lo
    assert capture.normalized_operation is member.rop.op.lo
    assert not check_subsection_replace_member_occurrence(member)

    terminal = _terminal(disagreement.candidate.source_terminals, "2021/730")
    process = _process_evidence(terminal)
    assert sum(op is capture.emitted_operation for op in process.emitted_operations) == 1
    assert sum(op is capture.emitted_operation for op in process.candidate_admission.input_items) == 1
    neutral = _REAL_ADAPTER(disagreement)
    neutral_terminal = _neutral_terminal(neutral.receiving_input.source_terminals, "2021/730")
    execution = neutral_terminal.execution_evidence
    assert execution is not None
    (neutral_member,) = (
        row for row in execution.applied_members
        if row.source_operation is capture.source_operation
        and row.normalized_operation is capture.normalized_operation
    )
    assert all(row.original_capture is not capture for row in neutral.emission_bindings)
    assert all(row.member is not neutral_member for row in execution.member_emission_relations)
    unresolved = execution.unresolved_member_emission_population
    assert unresolved is not None
    assert unresolved.reason is core.TimelineParentUnresolvedMemberEmissionReason.UNSUPPORTED_PAYLOAD_PROFILE

    profile = ingress.finland_parent_unassigned_sparse_subsection_member_emission_profile_supported
    for rop in (member.source_rop, member.rop):
        assert not ingress._finland_parent_original_member_emission_profile_supported_either(rop)
        assert profile(rop, member=member)
    assert ingress._finland_parent_storage_root_prefix_from_original_capture(capture) is None
    prefix, route_path, _detail = ingress._finland_parent_original_capture_storage_route(
        capture=capture, captured_member=member, exact_target=member.exact_target_state,
    )
    assert prefix is None and route_path is not None and route_path.endswith(".original_route")

    # Send the original references and measured physical rows to the Core
    # member receiver to test what would happen if the adapter proposed them.
    storage_prefix = (("hcontainer", ""),)
    storage_path = storage_prefix + physical_target
    assert _qualify_canonical_receipt_storage_path(member.full_tree_before, physical_target) == storage_path
    assert _qualify_canonical_receipt_storage_path(member.full_tree_after, physical_target) == storage_path
    labels = ("2", "3", "4", "5", "6", "7")
    slots = ("2:2", "3:3", "4:4", "5:5", "6:6", "7:7")
    assert tuple(row.slot_token for row in capture.projection.rows) == slots
    assert tuple(row.enclosing_section_path for row in capture.projection.rows) == (section,) * len(labels)
    carried_paths = tuple((*section, ("subsection", label)) for label in labels)
    assert tuple(row.carried_canonical_path for row in capture.projection.rows) == carried_paths
    assert tuple(row.carried_storage_path for row in capture.projection.rows) == tuple(
        storage_prefix + path for path in carried_paths
    )
    relation = core.TimelineParentMemberEmissionRelation(
        member=neutral_member,
        emitted_operation=capture.emitted_operation,
        storage_root_prefix=storage_prefix,
        payload_correspondence=core.UnassignedSparseSiblingPreserveCorrespondence(
            payload_completeness=capture.projection.payload_completeness,
            leftover_tokens=slots,
            rows=capture.projection.rows,
        ),
    )
    relation_index = len(execution.member_emission_relations)
    proposal = replace(
        execution, member_emission_relations=(*execution.member_emission_relations, relation),
    )
    assert (
        core.TimelineParentCompositionRefusalCode.PROCESS_JOIN.value,
        f"native_test.execution_evidence.member_emission_relations[{relation_index}].transport",
        "emitted target differs from the normalized typed target",
    ) in _core_refusals(proposal, neutral_terminal)

    context = member.subsection_replace_context_account
    assert context is not None
    preparation, validation = context.preparation, context.validation
    assert preparation is not None and validation is not None
    history = preparation.historical_replay_prefix
    assert history is not None and validation.historical_replay_prefix is history
    (insertion,) = (terminal for terminal in history.terminals if terminal.source_work_id == "2017/590")
    (receipt,) = (receipt for receipt in insertion.write_receipts if receipt.created_paths == (section,))
    assert insertion.process_evidence is not None
    (insert_member,) = (step for step in insertion.process_evidence.applied_members if step.write_receipt is receipt)
    assert insert_member.full_tree_after is not None
    storage = _qualify_canonical_receipt_storage_path(insert_member.full_tree_after, section)
    assert storage is not None
    inserted = tree_ops.resolve(insert_member.full_tree_after, storage)
    current_storage = _qualify_canonical_receipt_storage_path(member.full_tree_before, section)
    assert inserted is not None and current_storage is not None
    assert tree_ops.resolve(member.full_tree_before, current_storage) is inserted

    def assert_refused(
        terminals: tuple[FinlandParentSourceProcessTerminal, ...],
        *,
        substituted_tree: IRNode = member.full_tree_before,
    ) -> None:
        # Both operands share the supplied prefix so the receiver must examine
        # the insertion and continuity, rather than just detect a custody mismatch.
        invalid_history = replace(history, terminals=terminals)
        invalid_account = replace(
            context,
            preparation=replace(preparation, historical_replay_prefix=invalid_history),
            validation=replace(
                validation, historical_replay_prefix=invalid_history, before_tree=substituted_tree,
            ),
        )
        invalid_member = replace(
            member, subsection_replace_context_account=invalid_account, full_tree_before=substituted_tree,
        )
        (residual,) = check_subsection_replace_member_occurrence(invalid_member)
        assert residual.code is SubsectionReplaceContextResidualCode.TARGET_STORAGE_PATH_UNRESOLVED
        assert "does not retain the cited insertion occurrence" in residual.message
        invalid_capture = replace(capture, applied_member=invalid_member)
        members = tuple(invalid_member if row is member else row for row in process.applied_members)
        invalid_process = replace(
            process,
            applied_members=members,
            member_emission_captures=tuple(
                invalid_capture if row is capture else row for row in process.member_emission_captures
            ),
            unjoined_emission_population=replace(process.unjoined_emission_population, applied_members=members),
        )
        position = terminal.order_index
        invalid_candidate = replace(
            disagreement.candidate,
            source_terminals=(
                *terminals,
                replace(terminal, process_evidence=invalid_process),
                *disagreement.candidate.source_terminals[position + 1:],
            ),
        )
        invalid_result = replace(disagreement, candidate=invalid_candidate)
        projected = _REAL_ADAPTER(invalid_result)
        assert all(row.original_capture is not invalid_capture for row in projected.emission_bindings)
        invalid_terminal = _neutral_terminal(projected.receiving_input.source_terminals, "2021/730")
        assert invalid_terminal.execution_evidence is not None
        assert all(
            row.member.source_operation is not capture.source_operation
            for row in invalid_terminal.execution_evidence.member_emission_relations
        )
        receiver_findings = _REAL_FI_ORIGINAL_COPY(
            expected_population=invalid_result.expected_population,
            candidate=invalid_candidate,
            receiver_result=invalid_result,
            prepared_input_relation=invalid_result.prepared_input_relation,
            proposed_input=projected.receiving_input,
            emission_bindings=projected.emission_bindings,
            source_bindings=projected.source_bindings,
        )
        assert any(
            finding.path.endswith("member_emission_captures.historical_occurrence")
            for finding in receiver_findings
        )

    for receipts in (
        tuple(row for row in insertion.write_receipts if row is not receipt),
        tuple(replace(row) if row is receipt else row for row in insertion.write_receipts),
    ):
        assert_refused(
            tuple(replace(row, write_receipts=receipts) if row is insertion else row for row in history.terminals)
        )

    distinct_host = replace(inserted)
    assert distinct_host is not inserted
    assert_refused(
        history.terminals,
        substituted_tree=tree_ops.replace_at_required(member.full_tree_before, current_storage, distinct_host),
    )

    # A removal between the cited write and replacement breaks continuity even
    # if the same node object is present again at the same address in the final input.
    intervening = history.terminals[insertion.order_index + 1]
    removal = replace(
        receipt,
        action="repeal",
        created_paths=(),
        consumed_paths=(section,),
    )
    assert_refused(tuple(
        replace(row, write_receipts=(*row.write_receipts, removal, receipt))
        if row is intervening else row
        for row in history.terminals
    ))


_SOURCE_BINDING_PATH_RE = re.compile(
    r"^neutral_original_copy\.source_bindings\[(\d+)\](?:\.|$)"
)
_EMISSION_BINDING_PATH_RE = re.compile(
    r"^neutral_original_copy\.emission_bindings\[(\d+)\](?:\.|$)"
)


def _native_evidence_report_dir() -> Path:
    report_dir = os.environ.get("LAWVM_NATIVE_EVIDENCE_DIR")
    if not report_dir:
        pytest.skip("LAWVM_NATIVE_EVIDENCE_DIR must point to a native evidence report")
    return Path(report_dir)


def _emission_binding_indices_for_process(
    projection: ingress.FiParentNeutralProjection,
    process: FinlandCompositionProcessEvidence,
) -> frozenset[int]:
    process_captures = process.member_emission_captures
    return frozenset(
        index
        for index, binding in enumerate(projection.emission_bindings)
        if any(binding.original_capture is capture for capture in process_captures)
    )


def _source_binding_index_for(
    projection: ingress.FiParentNeutralProjection,
    source_work_id: str,
) -> int:
    for index, binding in enumerate(projection.source_bindings):
        if binding.original_terminal.source_work_id == source_work_id:
            return index
    raise AssertionError(f"no source binding for {source_work_id}")


def _parent_finding_terminal_scope(
    finding: FinlandParentReceivingFinding,
    *,
    source_binding_index: int,
    emission_binding_indices: frozenset[int],
    projection_residual_paths: frozenset[str],
) -> str:
    """Classify a parent FI finding as this terminal, another, or unclassified."""

    path = finding.path
    binding_match = _SOURCE_BINDING_PATH_RE.match(path)
    if binding_match is not None:
        index = int(binding_match.group(1))
        return "this_terminal" if index == source_binding_index else "other_terminal"
    emission_match = _EMISSION_BINDING_PATH_RE.match(path)
    if emission_match is not None:
        index = int(emission_match.group(1))
        return (
            "this_terminal"
            if index in emission_binding_indices
            else "other_terminal"
        )
    if path.startswith("neutral_original_copy.source_terminals."):
        suffix = path.removeprefix("neutral_original_copy.source_terminals.")
        if suffix in projection_residual_paths:
            return "this_terminal"
        return "other_terminal"
    if path.startswith("neutral_original_copy.emission_bindings"):
        return "other_terminal"
    if path.startswith("neutral_original_copy.source_bindings"):
        return "other_terminal"
    return "unclassified"


def _parent_findings_attributable_to_process(
    findings: tuple[FinlandParentReceivingFinding, ...],
    process: FinlandCompositionProcessEvidence,
    *,
    projection: ingress.FiParentNeutralProjection,
    source_work_id: str,
) -> tuple[FinlandParentReceivingFinding, ...]:
    """Parent FI findings that invalidate this terminal's sparse qualification.

    Projection residuals are matched exactly.  Source-binding and emission-binding
    paths are scoped to this terminal's indices.  Unclassified findings remain
    blocking rather than being erased when local projection is clean.
    """

    residuals = sparse.check_finland_emission_projection(process)
    residual_paths = frozenset(residual.path for residual in residuals)
    source_binding_index = _source_binding_index_for(projection, source_work_id)
    emission_binding_indices = _emission_binding_indices_for_process(
        projection,
        process,
    )
    attributed: list[FinlandParentReceivingFinding] = []
    for finding in findings:
        if any(
            finding.detail.startswith(f"{residual.reason.value}:")
            and finding.path
            == f"neutral_original_copy.source_terminals.{residual.path}"
            for residual in residuals
        ):
            attributed.append(finding)
            continue
        scope = _parent_finding_terminal_scope(
            finding,
            source_binding_index=source_binding_index,
            emission_binding_indices=emission_binding_indices,
            projection_residual_paths=residual_paths,
        )
        if scope == "this_terminal" or scope == "unclassified":
            attributed.append(finding)
    return tuple(attributed)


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

    _REAL_CORE_PROJECTED_ACCOUNT(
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


def test_native_sparse_family_qualifies_complete_2013_910_terminal(
    native_evidence: _NativeEvidence,
) -> None:
    """SCOPE_NARROW: whole ``2013/910`` FI+Core process/state positive.

    Parent FI original-copy findings are retained (siblings may refuse).  Family
    acceptance is the empty FI projection residual set on this terminal plus
    empty Core member-relation and full process-account refusals with the
    actual terminal supplied — not empty parent findings, not ``terminal=None``.
    """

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
    # Complete parent denominator retained; genuine sibling refusal expected.
    assert fi_findings, "expected retained parent FI original-copy findings"
    parent_fi_finding_count = len(fi_findings)

    source_terminal = _terminal(receiver.candidate.source_terminals, "2013/910")
    process = _process_evidence(source_terminal)
    assert len(process.applied_members) == 3
    assert len(process.member_emission_captures) == 3
    capture_kinds = tuple(
        _capture_kind(capture) for capture in process.member_emission_captures
    )
    assert capture_kinds.count("projected") == 2
    assert capture_kinds.count("direct") == 1
    for member in process.applied_members:
        assert _member_capture_count(process, member) == 1

    projection_residuals = sparse.check_finland_emission_projection(process)
    assert not projection_residuals, projection_residuals
    attributed = _parent_findings_attributable_to_process(
        fi_findings,
        process,
        projection=projection,
        source_work_id="2013/910",
    )
    assert not attributed, (
        "parent FI findings invalidate 2013/910 projection bindings: "
        + _format_findings(attributed)
    )

    source_binding = _source_binding_for(projection, "2013/910")
    neutral_terminal = _neutral_terminal(
        projection.receiving_input.source_terminals,
        "2013/910",
    )
    assert source_binding.original_terminal is source_terminal
    assert source_binding.neutral_terminal is neutral_terminal
    emission_bindings = _terminal_emission_bindings(projection, process)
    assert len(emission_bindings) == len(process.member_emission_captures)
    for binding in emission_bindings:
        assert any(
            binding.original_capture is capture
            for capture in process.member_emission_captures
        )

    execution = neutral_terminal.execution_evidence  # type: ignore[attr-defined]
    assert type(execution) is core.TimelineParentProcessExecutionEvidence
    assert type(execution.projected_sparse_process_account) is (
        core.TimelineParentProjectedSparseProcessAccount
    )
    assert len(execution.applied_members) == len(process.applied_members)
    assert len(execution.emitted_operations) == len(process.emitted_operations)
    assert len(execution.member_emission_relations) == 3

    for _source_work_id, target_path in _CONTROL_PATHS[:2]:
        member = _member_at(process, target_path)
        relations = tuple(
            relation
            for relation in execution.member_emission_relations
            if type(relation) is core.TimelineParentProjectedSparseMemberEmissionRelation
            and relation.member.exact_target_state is not None
            and relation.member.exact_target_state.path == target_path
        )
        assert len(relations) == 1, target_path
        relation = relations[0]
        assert relation.original_candidate is not relation.final_operation
        assert member.exact_target_state is not None
        assert relation.member.exact_target_state is not None
        assert relation.member.exact_target_state.path == member.exact_target_state.path

    direct_relations = tuple(
        relation
        for relation in execution.member_emission_relations
        if type(relation) is core.TimelineParentMemberEmissionRelation
    )
    assert len(direct_relations) == 1

    member_refusals = _core_refusals(execution, neutral_terminal)
    assert not member_refusals, member_refusals
    account_refusals = _core_projection_account_refusals(execution, neutral_terminal)
    assert not account_refusals, account_refusals

    checker_calls = dict(native_evidence.checker_calls)
    assert checker_calls.get("fi_original_copy", 0) >= 1
    # Production Core receiving stays unreached while parent FI refuses.
    assert checker_calls.get("core_receiving", 0) == 0
    assert native_evidence.raised is None or isinstance(
        native_evidence.raised,
        _EXPECTED_PARENT_REFUSALS,
    )
    # Surface retained parent count for the land note without claiming clearance.
    assert parent_fi_finding_count == len(fi_findings)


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
    legacy_refusals = _core_refusals(legacy_execution, neutral_terminal)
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
    assert not _core_refusals(original_g_execution, neutral_terminal)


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
    baseline = ingress.check_finland_parent_neutral_original_copy(
        expected_population=receiver.expected_population,
        candidate=receiver.candidate,
        receiver_result=receiver,
        prepared_input_relation=receiver.prepared_input_relation,
        proposed_input=projection.receiving_input,
        emission_bindings=bindings,
        source_bindings=projection.source_bindings,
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
    if attack == "omit":
        # Under retained parent absent_originals, omit may surface on projection
        # capture paths rather than emission_bindings.*; still must differ from
        # the unaltered binding set or name emission_bindings explicitly.
        baseline_keys = {(finding.path, finding.detail) for finding in baseline}
        hostile_keys = {(finding.path, finding.detail) for finding in findings}
        assert hostile_keys != baseline_keys or any(
            "emission_bindings" in finding.path for finding in findings
        ), findings
    else:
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
    # ImmutableIRStateSnapshot is construct-only (no dataclass replace of
    # private canonical JSON); rebuild from the forged exclusive root.
    returned = ImmutableIRStateSnapshot(
        exclusively_owned_root=tree_ops.replace_at_required(
            account.returned_state.to_ir_node(),
            target_path,
            forged_payload,
        )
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


def _rebond_member_on_captures(
    captures: tuple[object, ...],
    *,
    old_member: AppliedGroupMemberEvidence,
    new_member: AppliedGroupMemberEvidence,
) -> tuple[object, ...]:
    """Keep capture→member occurrence joins when a hostile rebinds one member."""

    rebound: list[object] = []
    for capture in captures:
        if type(capture) is FiAppliedMemberEmissionCapture:
            rebound.append(
                replace(capture, applied_member=new_member)
                if capture.applied_member is old_member
                else capture
            )
            continue
        if type(capture) is FiProjectedSparseMemberEmissionCapture:
            if capture.original_capture.applied_member is old_member:
                rebound.append(
                    replace(
                        capture,
                        original_capture=replace(
                            capture.original_capture,
                            applied_member=new_member,
                        ),
                    )
                )
            else:
                rebound.append(capture)
            continue
        rebound.append(capture)
    return tuple(rebound)


def test_native_fi_rejects_hostile_source_assignment_occurrence(
    native_evidence: _NativeEvidence,
) -> None:
    """Post-positive FI check rejects a forged source/normalized assignment join."""

    process, _neutral_terminal, _execution, account = _native_projected_control(
        native_evidence
    )
    assert type(account) is sparse.FiProcessEmissionProjectionAccount
    member = next(
        item
        for item in process.applied_members
        if item.source_rop is not None and item.source_rop.source_lo_transport is not None
    )
    source_rop = member.source_rop
    assert source_rop is not None
    transport = source_rop.source_lo_transport
    assert transport is not None
    preparation = transport.preparation
    assert preparation is not None
    forged = replace(
        transport,
        preparation=replace(
            preparation,
            slot_assignment_occurrence=object(),
        ),
    )
    member_rop = member.rop
    assert member_rop is not None
    hostile_member = replace(
        member,
        source_rop=replace(source_rop, source_lo_transport=forged),
        rop=replace(member_rop, source_lo_transport=forged),
    )
    hostile_captures = _rebond_member_on_captures(
        process.member_emission_captures,
        old_member=member,
        new_member=hostile_member,
    )
    # Identity map only — capture carriers are unhashable (nested ResolvedOp).
    capture_pairs = tuple(
        (old, new)
        for old, new in zip(
            process.member_emission_captures,
            hostile_captures,
            strict=True,
        )
        if old is not new
    )

    def _rebond_region_capture(
        capture: object,
    ) -> object:
        for old, new in capture_pairs:
            if capture is old:
                return new
        return capture

    hostile_account = replace(
        account,
        regions=tuple(
            replace(region, capture=_rebond_region_capture(region.capture))
            if any(region.capture is old for old, _new in capture_pairs)
            else region
            for region in account.regions
        ),
    )
    hostile_process = replace(
        process,
        applied_members=tuple(
            hostile_member if item is member else item for item in process.applied_members
        ),
        member_emission_captures=hostile_captures,
        emission_projection_account=hostile_account,
    )
    residuals = sparse.check_finland_emission_projection(hostile_process)
    assert residuals
    assert any(
        residual.path == "projection.policy.source_lo_transport"
        for residual in residuals
    ), residuals


def test_native_fi_rejects_hostile_original_capture_population(
    native_evidence: _NativeEvidence,
) -> None:
    """Omitting or duplicating an original projected capture remains FI-visible."""

    process, _neutral_terminal, _execution, account = _native_projected_control(
        native_evidence
    )
    assert type(account) is sparse.FiProcessEmissionProjectionAccount
    captures = process.member_emission_captures
    projected = tuple(
        item
        for item in captures
        if type(item) is FiProjectedSparseMemberEmissionCapture
    )
    assert projected
    capture = projected[0]
    for attack, hostile_captures in (
        ("omit", tuple(item for item in captures if item is not capture)),
        ("duplicate", (*captures, capture)),
    ):
        hostile_process = _replace_native_process_projection(
            process,
            account=account,
            captures=hostile_captures,
        )
        residuals = sparse.check_finland_emission_projection(hostile_process)
        assert residuals, attack
        assert any(
            residual.path.startswith("projection.capture")
            or residual.reason
            in {
                sparse.FiSparseProjectionReason.PAIR_MISSING,
                sparse.FiSparseProjectionReason.ENDPOINT_MISMATCH,
                sparse.FiSparseProjectionReason.POPULATION,
                core.TimelineParentUnresolvedMemberEmissionReason.ABSENT_ORIGINALS,
                core.TimelineParentUnresolvedMemberEmissionReason.AMBIGUOUS_OCCURRENCE_JOIN,
            }
            for residual in residuals
        ), (attack, residuals)


def test_native_core_rejects_hostile_process_operation_populations(
    native_evidence: _NativeEvidence,
) -> None:
    """Coalescence, admission, and emitted populations stay occurrence-exact."""

    _process, neutral_terminal, execution, _fi_account = _native_projected_control(
        native_evidence
    )
    core_account = execution.projected_sparse_process_account
    assert type(core_account) is core.TimelineParentProjectedSparseProcessAccount
    emitted = execution.emitted_operations
    assert emitted
    operation = emitted[0]
    duplicate_emitted = (*emitted, operation)
    # Leave the Core projected account unchanged so population cardinality
    # refuses against the duplicated process occurrence populations.
    hostile_execution = replace(
        execution,
        coalescence_input_operations=duplicate_emitted,
        coalesced_candidate_operations=duplicate_emitted,
        admission_input_operations=duplicate_emitted,
        admission_accepted_operations=duplicate_emitted,
        emitted_operations=duplicate_emitted,
    )
    refusals = _core_projection_account_refusals(
        hostile_execution,
        neutral_terminal,
        account=core_account,
    )
    assert refusals
    assert any(
        "projection.population" in path for _code, path, _detail in refusals
    ), refusals


def test_native_source_binding_partition_invalidates_qualification_attribution(
    native_evidence: _NativeEvidence,
) -> None:
    """Original-copy source-binding findings remain attributable on a clean projection."""

    row = _selected_adapter(native_evidence)
    receiver = _receiver(row)
    projection = _projection(row)
    source_terminal = _terminal(receiver.candidate.source_terminals, "2013/910")
    process = _process_evidence(source_terminal)
    source_binding = _source_binding_for(projection, "2013/910")
    binding_index = _source_binding_index_for(projection, "2013/910")
    partition = source_binding.original_parser_operation_partition_results
    assert len(partition) == 1
    foreign = replace(partition[0])
    assert foreign == partition[0] and foreign is not partition[0]
    hostile_bindings = tuple(
        replace(binding, original_parser_operation_partition_results=(foreign,))
        if index == binding_index
        else binding
        for index, binding in enumerate(projection.source_bindings)
    )
    findings = ingress.check_finland_parent_neutral_original_copy(
        expected_population=receiver.expected_population,
        candidate=receiver.candidate,
        receiver_result=receiver,
        prepared_input_relation=receiver.prepared_input_relation,
        proposed_input=projection.receiving_input,
        emission_bindings=projection.emission_bindings,
        source_bindings=hostile_bindings,
    )
    assert findings
    attributed = _parent_findings_attributable_to_process(
        findings,
        process,
        projection=projection,
        source_work_id="2013/910",
    )
    assert attributed
    assert any(
        finding.path.startswith(
            f"neutral_original_copy.source_bindings[{binding_index}]"
        )
        for finding in attributed
    ), attributed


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
        rejected_operation = replace(
            pair.candidate_operation,
            op_id=f"{pair.candidate_operation.op_id}_rejected",
        )
        rejection = core.TimelineParentCandidateRejection(
            candidate_position=0,
            reason_code="native_hostile_admission_rejection",
            operation=rejected_operation,
        )
        accepted_operations = tuple(execution.admission_accepted_operations)
        coalescence_input = (rejected_operation, *accepted_operations)
        hostile_execution = replace(
            execution,
            coalescence_input_operations=coalescence_input,
            coalesced_candidate_operations=coalescence_input,
            admission_input_operations=coalescence_input,
            admission_rejections=(rejection,),
            admission_accepted_operations=accepted_operations,
            emitted_operations=accepted_operations,
        )
        rejected_pair = replace(
            pair,
            candidate_operation=rejected_operation,
            payload_delta=None,
            provenance_before=rejected_operation.provenance_tags,
            provenance_after=rejected_operation.provenance_tags,
        )
        hostile_account = replace(
            account,
            pairs=tuple(rejected_pair if item is pair else item for item in account.pairs),
        )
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
        assert attack == "state_region"
        returned_ir = account.returned_state.to_ir_node()
        region_paths = {region.storage_path for region in account.target_regions}

        def _path_outside_regions(
            path: tuple[tuple[str, str], ...],
        ) -> bool:
            return not any(
                path[: len(region_path)] == region_path
                or region_path[: len(path)] == path
                for region_path in region_paths
            )

        corrupt_path: tuple[tuple[str, str], ...] | None = None
        stack: list[tuple[object, tuple[tuple[str, str], ...]]] = [
            (returned_ir, ())
        ]
        while stack and corrupt_path is None:
            node, path = stack.pop()
            children = getattr(node, "children", ())
            if path and _path_outside_regions(path) and not children:
                corrupt_path = path
                break
            for child in children:
                kind_value = getattr(child.kind, "value", child.kind)
                if type(kind_value) is not str:
                    continue
                label = child.label if type(child.label) is str else ""
                stack.append((child, (*path, (kind_value, label))))
        assert corrupt_path is not None, "native returned tree lacks an outside-region leaf"
        corrupt_node = tree_ops.resolve_required(returned_ir, corrupt_path)
        hostile_returned_ir = tree_ops.replace_at_required(
            returned_ir,
            corrupt_path,
            replace(corrupt_node, text=f"{corrupt_node.text or ''} hostile"),
        )
        hostile_returned = ImmutableIRStateSnapshot(
            exclusively_owned_root=hostile_returned_ir,
        )
        # Keep account↔terminal snapshot identity so the refusal is the
        # returned_body reconstruction guard, not an earlier snapshot mismatch.
        hostile_account = replace(account, returned_state=hostile_returned)
        hostile_terminal = replace(
            neutral_terminal,
            process_returned_state=hostile_returned,
            returned_state=hostile_returned,
        )
        hostile_execution = execution
        refusals = _core_projection_account_refusals(
            hostile_execution,
            hostile_terminal,
            account=hostile_account,
        )
        assert refusals, attack
        assert any("returned_body" in path for _code, path, _detail in refusals), refusals
        assert not any(
            (
                path.endswith("state_regions.before_apply")
                or path.endswith("state_regions.returned")
                or path.endswith("state_regions.attempted")
            )
            and "returned_body" not in path
            for _code, path, _detail in refusals
        ), refusals
        return
    refusals = _core_projection_account_refusals(
        hostile_execution,
        neutral_terminal,
        account=hostile_account,
    )
    assert refusals, attack
    if attack == "rejected_pair":
        assert any(
            "pairs.rejections" in path for _code, path, _detail in refusals
        ), refusals
    else:
        assert any("projection" in path for _code, path, _detail in refusals), refusals


@pytest.mark.parametrize("attack", ["omit_relation", "duplicate_relation", "crossed_pair"])
def test_native_core_member_relations_reject_hostile_with_actual_terminal(
    native_evidence: _NativeEvidence,
    attack: str,
) -> None:
    """Core member-emission hostiles use the actual terminal, not ``None``."""

    _process, neutral_terminal, execution, _account = _native_projected_control(
        native_evidence
    )
    projected = tuple(
        relation
        for relation in execution.member_emission_relations
        if type(relation) is core.TimelineParentProjectedSparseMemberEmissionRelation
    )
    assert len(projected) >= 2
    target = projected[0]
    if attack == "omit_relation":
        hostile_relations = tuple(
            relation
            for relation in execution.member_emission_relations
            if relation is not target
        )
    elif attack == "duplicate_relation":
        hostile_relations = (*execution.member_emission_relations, target)
    else:
        foreign = projected[1]
        crossed = replace(target, operation_pair=foreign.operation_pair)
        hostile_relations = tuple(
            crossed if relation is target else relation
            for relation in execution.member_emission_relations
        )
    hostile_execution = replace(
        execution,
        member_emission_relations=hostile_relations,
    )
    refusals = _core_refusals(hostile_execution, neutral_terminal)
    assert refusals, attack


def test_native_core_process_account_rejects_foreign_terminal_snapshots(
    native_evidence: _NativeEvidence,
) -> None:
    """Foreign terminal snapshot/revision identity refuses at process-account."""

    _process, neutral_910, execution_910, _account = _native_projected_control(
        native_evidence
    )
    row = _selected_adapter(native_evidence)
    projection = _projection(row)
    foreign_terminal = _neutral_terminal(
        projection.receiving_input.source_terminals,
        "2013/1193",
    )
    assert foreign_terminal is not neutral_910
    refusals = _core_projection_account_refusals(execution_910, foreign_terminal)
    assert refusals
    assert any(
        "projection.state_regions" in path or "snapshots" in path
        for _code, path, _detail in refusals
    ), refusals


def _operation_occurrence_ref(
    operation: object,
    *,
    population: str,
    index: int,
) -> dict[str, object]:
    op_id = getattr(operation, "op_id", None)
    return {
        "population": population,
        "index": index,
        "op_id": op_id,
        "occurrence_ref": f"{population}[{index}]@{op_id}",
    }


def _operation_occurrence_ref_in_population(
    operation: object,
    population: tuple[object, ...],
    *,
    population_name: str,
) -> dict[str, object]:
    for index, candidate in enumerate(population):
        if candidate is operation:
            return _operation_occurrence_ref(
                operation,
                population=population_name,
                index=index,
            )
    op_id = getattr(operation, "op_id", None)
    return {
        "population": population_name,
        "index": None,
        "op_id": op_id,
        "occurrence_ref": f"{population_name}[unresolved]@{op_id}",
        "coordinate_unresolved": True,
    }


def _capture_population_emitted_operation(capture: object) -> object:
    """Emitted occurrence that belongs in ``process.emitted_operations``.

    Direct captures store that object on the capture.  Projected captures store
    the sanitizer *candidate* on ``original_capture.emitted_operation``; the
    population member is ``sanitizer_pair.emitted_operation``.
    """

    if type(capture) is FiProjectedSparseMemberEmissionCapture:
        return capture.sanitizer_pair.emitted_operation
    return _capture_original(capture).emitted_operation


def _member_blocker_set(
    process: FinlandCompositionProcessEvidence,
    member: AppliedGroupMemberEvidence,
    *,
    execution: core.TimelineParentProcessExecutionEvidence | None,
    neutral: core.TimelineParentCompositionProcessTerminal | None,
) -> dict[str, object]:
    failures: list[str] = []
    if _member_capture_count(process, member) != 1:
        failures.append("exact_one_original_capture")
    if member.subsection_replace_context_account is None or not (
        member.subsection_replace_context_account.accounted
    ):
        failures.append("subsection_replace_context_accounted")
    source_rop = member.source_rop
    transport = (
        None if source_rop is None else source_rop.source_lo_transport
    )
    if transport is None:
        failures.append("source_lo_transport_absent")
    elif member.rop is not None:
        from lawvm.finland import checked_transition_history_ingress_check as ingress_check

        if not ingress_check.finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(
            member.rop
        ):
            failures.append("sparse_profile_unsupported_member_rop")
    if execution is not None and neutral is not None:
        member_refusals = _core_refusals(execution, neutral)
        if member_refusals:
            failures.append("core_member_relations")
        if execution.projected_sparse_process_account is not None or any(
            type(relation) is core.TimelineParentProjectedSparseMemberEmissionRelation
            for relation in execution.member_emission_relations
        ):
            if _core_projection_account_refusals(execution, neutral):
                failures.append("core_projected_process_account")
    first_failure = failures[0] if failures else None
    independent_failures = failures[1:]
    return {
        "first_failure": first_failure,
        "independent_failures": independent_failures,
        "all_failures_ordered": failures,
    }


def _historical_profile_bucket_reconciliation(
    member_rows: list[dict[str, object]],
) -> dict[str, object]:
    profile_only: list[str] = []
    null_lo_only: list[str] = []
    overlap: list[str] = []
    unclassified: list[str] = []
    for row in member_rows:
        key = str(row.get("occurrence_ref"))
        raw_hints = row.get("historical_bucket_hints")
        hints: dict[str, object] = (
            cast(dict[str, object], raw_hints) if type(raw_hints) is dict else {}
        )
        profile_hint = bool(hints.get("approximate_profile_bucket"))
        null_hint = bool(hints.get("approximate_null_lo_bucket"))
        if profile_hint and null_hint:
            overlap.append(key)
        elif profile_hint:
            profile_only.append(key)
        elif null_hint:
            null_lo_only.append(key)
        else:
            unclassified.append(key)
    return {
        "status": "approximate_not_a_partition",
        "note": (
            "Historical profile/null buckets are diagnostic only; current rows "
            "may satisfy both hints or neither without implying disjointness."
        ),
        "approximate_profile_only": profile_only,
        "approximate_null_lo_only": null_lo_only,
        "overlapping_hints": overlap,
        "unclassified_current_rows": unclassified,
    }


def test_native_occurrence_ledger_covers_complete_populations(
    native_evidence: _NativeEvidence,
) -> None:
    """One-run occurrence ledger retains terminals, members, captures, and rejects."""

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
    parent_fi_finding_rows = [
        {
            "path": finding.path,
            "code": finding.code.value,
            "detail": finding.detail,
        }
        for finding in fi_findings
    ]
    terminals: list[dict[str, object]] = []
    for terminal_order, source_terminal in enumerate(receiver.candidate.source_terminals):
        process = source_terminal.process_evidence
        row_data: dict[str, object] = {
            "source_work_id": source_terminal.source_work_id,
            "terminal_order": terminal_order,
            "process_present": type(process) is FinlandCompositionProcessEvidence,
        }
        if type(process) is FinlandCompositionProcessEvidence:
            account = process.emission_projection_account
            residuals = (
                sparse.check_finland_emission_projection(process)
                if account is not None or process.member_emission_captures
                else ()
            )
            rejected = process.candidate_admission.rejected_items
            fi_residual_rows = [
                {
                    "path": residual.path,
                    "reason": getattr(residual.reason, "value", str(residual.reason)),
                    "detail": residual.detail,
                }
                for residual in residuals
            ]
            capture_rows: list[dict[str, object]] = []
            for capture_index, capture in enumerate(process.member_emission_captures):
                original = _capture_original(capture)
                applied_member = original.applied_member
                capture_rows.append(
                    {
                        "occurrence_ref": (
                            f"capture[{capture_index}]@"
                            f"{source_terminal.source_work_id}"
                        ),
                        "capture_index": capture_index,
                        "capture_kind": _capture_kind(capture),
                        "applied_member_index": next(
                            (
                                member_index
                                for member_index, member in enumerate(
                                    process.applied_members
                                )
                                if member is applied_member
                            ),
                            None,
                        ),
                        "member_target_path": (
                            None
                            if applied_member.exact_target_state is None
                            else list(applied_member.exact_target_state.path)
                        ),
                        "emitted_operation": _operation_occurrence_ref_in_population(
                            _capture_population_emitted_operation(capture),
                            process.emitted_operations,
                            population_name="emitted_operations",
                        ),
                    }
                )
            pair_rows: list[dict[str, object]] = []
            if account is not None:
                for pair_index, pair in enumerate(account.pairs):
                    pair_rows.append(
                        {
                            "pair_index": pair_index,
                            "occurrence_ref": f"pair[{pair_index}]",
                            "candidate": _operation_occurrence_ref(
                                pair.candidate_operation,
                                population="admission_accepted_operations",
                                index=pair_index,
                            ),
                            "emitted": _operation_occurrence_ref_in_population(
                                pair.emitted_operation,
                                process.emitted_operations,
                                population_name="emitted_operations",
                            ),
                        }
                    )
            rejected_rows = [
                {
                    "rejection_index": rejection_index,
                    "candidate_position": rejection.candidate_position,
                    "reason_code": rejection.reason_code,
                    "operation": _operation_occurrence_ref(
                        rejection.item,
                        population="admission_input_operations",
                        index=rejection.candidate_position,
                    ),
                }
                for rejection_index, rejection in enumerate(rejected)
            ]
            neutral = _neutral_terminal(
                projection.receiving_input.source_terminals,
                source_terminal.source_work_id,
            )
            execution = neutral.execution_evidence  # type: ignore[attr-defined]
            core_member_refusal_rows: list[dict[str, str]] = []
            core_account_refusal_rows: list[dict[str, str]] = []
            member_rows: list[dict[str, object]] = []
            if type(execution) is core.TimelineParentProcessExecutionEvidence:
                for code, path, detail in _core_refusals(execution, neutral):
                    core_member_refusal_rows.append(
                        {"code": str(code), "path": path, "detail": detail}
                    )
                if (
                    execution.projected_sparse_process_account is not None
                    or any(
                        type(relation)
                        is core.TimelineParentProjectedSparseMemberEmissionRelation
                        for relation in execution.member_emission_relations
                    )
                ):
                    for code, path, detail in _core_projection_account_refusals(
                        execution,
                        neutral,
                    ):
                        core_account_refusal_rows.append(
                            {"code": str(code), "path": path, "detail": detail}
                        )
            for member_index, member in enumerate(process.applied_members):
                lo = member.rop.op.lo if member.rop is not None else None
                profile_supported = (
                    ingress.finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(
                        member.rop
                    )
                    if member.rop is not None
                    else False
                )
                member_rows.append(
                    {
                        "occurrence_ref": (
                            f"member[{member_index}]@{source_terminal.source_work_id}"
                        ),
                        "member_index": member_index,
                        "target_path": (
                            None
                            if member.exact_target_state is None
                            else list(member.exact_target_state.path)
                        ),
                        "capture_count": _member_capture_count(process, member),
                        "capture_joins": [
                            row["occurrence_ref"]
                            for row in capture_rows
                            if row.get("applied_member_index") == member_index
                        ],
                        "source_lo_transport_present": (
                            member.source_rop is not None
                            and member.source_rop.source_lo_transport is not None
                        ),
                        "sparse_profile_supported": profile_supported,
                        "normalized_lo_witness_present": (
                            lo is not None and lo.witness_rule_id is not None
                        ),
                        "historical_bucket_hints": {
                            "approximate_profile_bucket": not profile_supported,
                            "approximate_null_lo_bucket": lo is None,
                        },
                        "blockers": _member_blocker_set(
                            process,
                            member,
                            execution=(
                                execution
                                if type(execution)
                                is core.TimelineParentProcessExecutionEvidence
                                else None
                            ),
                            neutral=neutral,
                        ),
                    }
                )
            row_data.update(
                {
                    "applied_member_count": len(process.applied_members),
                    "emitted_operation_count": len(process.emitted_operations),
                    "capture_count": len(process.member_emission_captures),
                    "captures": capture_rows,
                    "pairs": pair_rows,
                    "admission_rejections": rejected_rows,
                    "admission_rejections_empty": not rejected_rows,
                    "unjoined_member_count": len(
                        process.unjoined_emission_population.applied_members
                    ),
                    "unjoined_emission_count": len(
                        process.unjoined_emission_population.emitted_operations
                    ),
                    "fi_projection_residuals": fi_residual_rows,
                    "core_member_refusals": core_member_refusal_rows,
                    "core_account_refusals": core_account_refusal_rows,
                    "members": member_rows,
                    "coalescence_population": [
                        _operation_occurrence_ref(operation, population="coalescence", index=index)
                        for index, operation in enumerate(
                            execution.coalescence_input_operations
                        )
                    ]
                    if type(execution) is core.TimelineParentProcessExecutionEvidence
                    else [],
                    "emitted_population": [
                        _operation_occurrence_ref(
                            operation,
                            population="emitted_operations",
                            index=index,
                        )
                        for index, operation in enumerate(process.emitted_operations)
                    ],
                }
            )
        terminals.append(row_data)

    process_ids = [row.call.amendment_id for row in native_evidence.process_returns]
    assert "2013/910" in process_ids
    assert "2013/1193" in process_ids
    assert "2025/827" in process_ids
    assert "2010/76" not in process_ids

    terminal_910 = next(
        entry for entry in terminals if entry["source_work_id"] == "2013/910"
    )
    all_member_rows: list[dict[str, object]] = []
    for entry in terminals:
        if entry.get("process_present"):
            all_member_rows.extend(
                cast(list[dict[str, object]], entry.get("members") or [])
            )
    ledger = {
        "git_head": "a9e120117ff6af7997aabf63eb476bb9dbd5eab1",
        "parent_id": _PARENT_ID,
        "process_amendments": process_ids,
        "process_return_count": len(process_ids),
        "parent_fi_original_copy_findings": parent_fi_finding_rows,
        "parent_fi_original_copy_finding_count": len(fi_findings),
        "parent_fi_finding_detail_prefixes": sorted(
            {finding.detail.split(":")[0] for finding in fi_findings}
        ),
        "checker_calls": dict(native_evidence.checker_calls),
        "core_receiving_reached": dict(native_evidence.checker_calls).get(
            "core_receiving", 0
        )
        >= 1,
        "raised_type": (
            None
            if native_evidence.raised is None
            else type(native_evidence.raised).__name__
        ),
        "historical_profile_null_bucket_reconciliation": (
            _historical_profile_bucket_reconciliation(all_member_rows)
        ),
        "terminals": terminals,
    }
    assert ledger["parent_fi_original_copy_finding_count"] > 0
    assert ledger["core_receiving_reached"] is False
    assert terminal_910["fi_projection_residuals"] == []
    assert terminal_910["core_member_refusals"] == []
    assert terminal_910["core_account_refusals"] == []
    assert terminal_910["applied_member_count"] == 3
    assert terminal_910["capture_count"] == 3
    captures_910 = cast(list[dict[str, object]], terminal_910.get("captures") or [])
    assert len(captures_910) == 3
    # Projected captures must coordinate the sanitizer *successor* in
    # emitted_operations (not the candidate stored on original_capture).
    projected_910 = [
        row for row in captures_910 if row.get("capture_kind") == "projected"
    ]
    assert len(projected_910) == 2
    for row in projected_910:
        emitted_ref = cast(dict[str, object], row["emitted_operation"])
        assert emitted_ref.get("coordinate_unresolved") is not True, row
        assert emitted_ref.get("index") in {1, 2}, row
    assert {cast(dict[str, object], row["emitted_operation"])["index"] for row in projected_910} == {
        1,
        2,
    }

    terminal_1193 = next(
        entry for entry in terminals if entry["source_work_id"] == "2013/1193"
    )
    captures_1193 = cast(list[dict[str, object]], terminal_1193.get("captures") or [])
    assert captures_1193
    first_projected_1193 = next(
        row for row in captures_1193 if row.get("capture_kind") == "projected"
    )
    emitted_1193 = cast(
        dict[str, object], first_projected_1193["emitted_operation"]
    )
    assert emitted_1193.get("coordinate_unresolved") is not True, first_projected_1193
    assert emitted_1193.get("index") == 1, first_projected_1193
    assert emitted_1193.get("op_id") == "exact_descendant_timeline_op_1"

    unresolved_projected = [
        (entry["source_work_id"], row)
        for entry in terminals
        for row in cast(list[dict[str, object]], entry.get("captures") or [])
        if row.get("capture_kind") == "projected"
        and cast(dict[str, object], row["emitted_operation"]).get(
            "coordinate_unresolved"
        )
    ]
    assert not unresolved_projected, unresolved_projected

    report_dir = _native_evidence_report_dir()
    report_dir.mkdir(parents=True, exist_ok=True)
    ledger_path = report_dir / "exact_head_native_account_a9e120117ff6.json"
    ledger_path.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")
    assert ledger_path.is_file()


def test_native_twenty_proposals_have_individual_dispositions(
    native_evidence: _NativeEvidence,
) -> None:
    """Each census retain proposal is demonstrated, unresolved, or outside-family."""

    census = json.loads(
        Path("tests/data/fi_population_disposition_census_excerpt.json").read_text(
            encoding="utf-8"
        )
    )
    proposals: list[dict[str, object]] = []
    for list_position, terminal in enumerate(census["terminals"]):
        members = terminal.get("members") or []
        if not isinstance(members, list):
            continue
        terminal_index = terminal.get("index", list_position)
        source = terminal.get("source")
        for member_index, member in enumerate(members):
            if not isinstance(member, dict):
                continue
            species = member.get("relation_species") or []
            if int(member.get("sparse_captures") or 0) < 1:
                continue
            if "UnassignedSparseSiblingPreserveCorrespondence" not in species:
                continue
            proposals.append(
                {
                    "terminal_index": terminal_index,
                    "member_index": member_index,
                    "source": source,
                    "target_path": tuple(
                        tuple(level) for level in (member.get("target") or ())
                    ),
                }
            )
    assert len(proposals) == 20

    row = _selected_adapter(native_evidence)
    receiver = _receiver(row)
    projection = _projection(row)
    dispositions: list[dict[str, object]] = []
    for proposal in proposals:
        source = str(proposal["source"])
        target_path = cast(tuple[tuple[str, str], ...], proposal["target_path"])
        missing_relations: list[str] = []
        source_terminal = _terminal(receiver.candidate.source_terminals, source)
        process = source_terminal.process_evidence
        if type(process) is not FinlandCompositionProcessEvidence:
            missing_relations.append("process_evidence_absent")
            dispositions.append(
                {
                    **proposal,
                    "disposition": "unresolved",
                    "missing_relations": missing_relations,
                    "missing_relation": missing_relations[0],
                }
            )
            continue
        members = tuple(
            member
            for member in process.applied_members
            if member.exact_target_state is not None
            and member.exact_target_state.path == target_path
        )
        if len(members) != 1:
            missing_relations.append("exact_target_member_join")
        member = members[0] if len(members) == 1 else None
        capture_count = (
            _member_capture_count(process, member) if member is not None else 0
        )
        residuals = sparse.check_finland_emission_projection(process)
        neutral = _neutral_terminal(
            projection.receiving_input.source_terminals,
            source,
        )
        execution = neutral.execution_evidence  # type: ignore[attr-defined]
        core_ok = False
        if type(execution) is core.TimelineParentProcessExecutionEvidence:
            member_refusals = _core_refusals(execution, neutral)
            account_refusals = (
                _core_projection_account_refusals(execution, neutral)
                if (
                    execution.projected_sparse_process_account is not None
                    or any(
                        type(relation)
                        is core.TimelineParentProjectedSparseMemberEmissionRelation
                        for relation in execution.member_emission_relations
                    )
                )
                else []
            )
            core_ok = not member_refusals and not account_refusals
            if member_refusals:
                missing_relations.append("core_member_relations")
            if account_refusals:
                missing_relations.append("core_projected_process_account")
        else:
            missing_relations.append("core_process_state_with_actual_terminal")
        zero_capture_siblings = sum(
            1
            for sibling in process.applied_members
            if _member_capture_count(process, sibling) == 0
        )
        if capture_count != 1:
            missing_relations.append("exact_one_original_capture")
        if residuals:
            missing_relations.append("fi_emission_projection_empty")
        if zero_capture_siblings:
            missing_relations.append("complete_terminal_capture_population")
        demonstrated = (
            source == "2013/910"
            and capture_count == 1
            and not residuals
            and core_ok
            and zero_capture_siblings == 0
            and not missing_relations
        )
        if demonstrated:
            dispositions.append(
                {
                    **proposal,
                    "disposition": "demonstrated",
                    "scope": "whole_terminal_2013_910_process_state",
                    "missing_relations": [],
                }
            )
        else:
            if (
                not missing_relations
                and source != "2013/910"
            ):
                missing_relations.append(
                    "family_scope_not_extended_to_sibling_terminal"
                )
            if not missing_relations:
                missing_relations.append(
                    "family_scope_not_extended_to_sibling_terminal"
                )
            dispositions.append(
                {
                    **proposal,
                    "disposition": "unresolved",
                    "missing_relations": missing_relations,
                    "missing_relation": missing_relations[0],
                    **(
                        {
                            "residual_reasons": sorted(
                                {residual.reason.value for residual in residuals}
                            )
                        }
                        if residuals
                        else {}
                    ),
                    **(
                        {"zero_capture_siblings": zero_capture_siblings}
                        if zero_capture_siblings
                        else {}
                    ),
                }
            )

    special_controls = [
        {
            "source": "2013/1193",
            "target_path": list((("chapter", "3"), ("section", "6"), ("subsection", "2"))),
            "disposition": "unresolved",
            "missing_relations": ["complete_terminal_capture_population"],
            "missing_relation": "complete_terminal_capture_population",
        },
        {
            "source": "2025/827",
            "disposition": "excluded_no_process",
            "missing_relations": ["local_no_process_evidence"],
            "missing_relation": "local_no_process_evidence",
        },
        {
            "source": "2010/76",
            "disposition": "evidence_unavailable",
            "missing_relations": ["parent_2010_76_complete_ordered_six_terminal_set"],
            "missing_relation": "parent_2010_76_complete_ordered_six_terminal_set",
        },
    ]
    report_dir = _native_evidence_report_dir()
    report_dir.mkdir(parents=True, exist_ok=True)
    dispositions_path = report_dir / "native_twenty_proposal_dispositions_a9e120117ff6.json"
    dispositions_path.write_text(
        json.dumps(
            {
                "git_head": "a9e120117ff6af7997aabf63eb476bb9dbd5eab1",
                "proposal_dispositions": dispositions,
                "special_control_dispositions": special_controls,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    ledger_path = report_dir / "exact_head_native_account_a9e120117ff6.json"
    if ledger_path.is_file():
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        ledger["proposal_dispositions"] = dispositions
        ledger["special_control_dispositions"] = special_controls
        ledger_path.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")

    assert len(dispositions) == 20
    demonstrated = [
        row for row in dispositions if row["disposition"] == "demonstrated"
    ]
    assert len(demonstrated) == 2
    assert {row["source"] for row in demonstrated} == {"2013/910"}
    assert all(
        row["disposition"] != "demonstrated" or row["source"] == "2013/910"
        for row in dispositions
    )
    unresolved = [row for row in dispositions if row["disposition"] == "unresolved"]
    assert len(unresolved) == 18
    assert all("missing_relation" in row for row in unresolved)
    assert all(
        row.get("missing_relations") and len(cast(list[str], row["missing_relations"])) >= 1
        for row in unresolved
    )
    assert dispositions_path.is_file()


def test_native_2013_1193_control_has_explicit_unresolved_disposition(
    native_evidence: _NativeEvidence,
) -> None:
    """``2013/1193`` ch3 §6 m2 capture ≠ whole-terminal process/state acceptance."""

    row = _selected_adapter(native_evidence)
    receiver = _receiver(row)
    projection = _projection(row)
    source_terminal = _terminal(receiver.candidate.source_terminals, "2013/1193")
    process = _process_evidence(source_terminal)
    control_path = (("chapter", "3"), ("section", "6"), ("subsection", "2"))
    member = _member_at(process, control_path)
    assert _member_capture_count(process, member) == 1
    assert len(process.applied_members) == 7
    zero_capture = sum(
        1
        for sibling in process.applied_members
        if _member_capture_count(process, sibling) == 0
    )
    assert zero_capture == 2
    # Local control capture is present, but the terminal population is incomplete.
    disposition = {
        "source": "2013/1193",
        "target_path": control_path,
        "disposition": "unresolved",
        "missing_relation": "complete_terminal_capture_population",
        "control_capture_count": 1,
        "applied_member_count": len(process.applied_members),
        "zero_capture_siblings": zero_capture,
    }
    assert disposition["disposition"] == "unresolved"
    neutral = _neutral_terminal(
        projection.receiving_input.source_terminals,
        "2013/1193",
    )
    execution = neutral.execution_evidence  # type: ignore[attr-defined]
    assert type(execution) is core.TimelineParentProcessExecutionEvidence
    # Do not claim Core whole-terminal acceptance for 2013/1193.
    assert len(process.member_emission_captures) < len(process.applied_members)


def test_native_2025_827_remains_local_no_process_exclusion(
    native_evidence: _NativeEvidence,
) -> None:
    """``2025/827`` stays a local no-process exclusion without invented execution."""

    process_ids = {row.call.amendment_id for row in native_evidence.process_returns}
    assert "2025/827" in process_ids
    row = _selected_adapter(native_evidence)
    receiver = _receiver(row)
    source_terminal = _terminal(receiver.candidate.source_terminals, "2025/827")
    assert source_terminal.process_evidence is None
    projection = _projection(row)
    neutral = _neutral_terminal(
        projection.receiving_input.source_terminals,
        "2025/827",
    )
    assert neutral.execution_evidence is None
    assert neutral.process_evidence_present is False


def test_native_2010_76_current_attribution_remains_unavailable(
    native_evidence: _NativeEvidence,
) -> None:
    """Current ``2011/587`` native footing does not carry ``2010/76`` attribution."""

    process_ids = {row.call.amendment_id for row in native_evidence.process_returns}
    assert "2010/76" not in process_ids
    assert "2020/85" not in process_ids
    row = _selected_adapter(native_evidence)
    receiver = _receiver(row)
    terminal_ids = {
        terminal.source_work_id for terminal in receiver.candidate.source_terminals
    }
    assert "2010/76" not in terminal_ids
    # Retain the census evidence-unavailable footing; do not invent rows.
    attribution = {
        "gap": "parent_2010_76_complete_ordered_six_terminal_set",
        "status": "evidence_unavailable",
        "current_parent_id": _PARENT_ID,
        "present_on_current_native_subject": False,
        "known_selected": ("2010/76", "2020/85"),
    }
    assert attribution["present_on_current_native_subject"] is False
    assert attribution["status"] == "evidence_unavailable"
