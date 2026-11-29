"""Maintained replay caller constructs selected-family process handoff."""

import copy
from dataclasses import dataclass, field
from typing import Any, cast

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.phase_result import PhaseResult
from lawvm.core.semantic_types import IRNodeKind
from lawvm.corpus_store import CorpusStore
from lawvm.finland.compiler_source_selection import (
    CompilerSourceInputOutcome,
    SelectedCompilerSourceCompilationAccount,
    SelectedSourceCompilationOutcome,
    construct_selected_compiler_source_process_handoff,
    maintained_selected_family_requirement_set,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.ops import ReplayProfile
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import (
    FinlandProcessPhaseResult,
    ProcessAmendmentSinks,
)
from lawvm.finland.replay_pipeline import ReplayPlan, execute_replay_plan
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.strict_profile import default_finland_strict_profile


def _replay_profile() -> ReplayProfile:
    return ReplayProfile(
        mode="legal_pit",
        synthesize_repeal_placeholders=False,
        replace_same_numbered_section_insert=False,
        replace_same_numbered_container_insert=False,
        normalize_replay_text=False,
    )


def _source_record(
    statute_id: str,
    parent_id: str,
    *,
    effective_date: str = "2026-01-01",
) -> dict[str, str]:
    return {
        "statute_id": statute_id,
        "effective_date": effective_date,
        "source_parent_id": parent_id,
        "edge_kind": "oracle_amendedBy",
    }


def _parent_context(parent_id: str) -> StatuteContext:
    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    if parent_xml is None:
        pytest.skip(f"parent {parent_id} not present in local farchive")
    return StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)


def _plan_for(*, amendment_id: str, parent_id: str) -> ReplayPlan:
    ctx = _parent_context(parent_id)
    return ReplayPlan(
        parent_id=parent_id,
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=ctx,
        initial_state=ReplayState(ir=copy.deepcopy(ctx.base_ir)),
        amendment_records=[_source_record(amendment_id, parent_id)],
        amendment_ids=[amendment_id],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )


def _instrument_semantic_amendment_reads(
    monkeypatch: pytest.MonkeyPatch,
    *,
    parent_id: str,
) -> dict[str, list[str]]:
    """Count staged/raw reads of every non-parent artifact id."""
    corpus = get_corpus()
    seen: dict[str, list[str]] = {"staged": [], "raw": []}
    original_staged = corpus.read_source_staged
    original_raw = corpus.read_source

    def counted_staged(artifact_id: str, *args: Any, **kwargs: Any) -> Any:
        if artifact_id != parent_id:
            seen["staged"].append(artifact_id)
        return original_staged(artifact_id, *args, **kwargs)

    def counted_raw(artifact_id: str, *args: Any, **kwargs: Any) -> Any:
        if artifact_id != parent_id:
            seen["raw"].append(artifact_id)
        return original_raw(artifact_id, *args, **kwargs)

    monkeypatch.setattr(corpus, "read_source_staged", counted_staged)
    monkeypatch.setattr(corpus, "read_source", counted_raw)
    return seen


def _deny_illicit_reads_during_compiler_extent(
    monkeypatch: pytest.MonkeyPatch,
    *,
    parent_id: str,
    selected_amendment_id: str,
    foreign_amendment_id: str,
) -> dict[str, Any]:
    """Deny illicit semantic readers once process enters the compiler extent.

    Pre-process admit of the selected id remains allowed. Any staged/raw read
    during process — including a foreign amendment id — raises.
    """
    corpus = get_corpus()
    state: dict[str, Any] = {
        "compiler_extent": False,
        "foreign_staged_attempts": 0,
        "foreign_raw_attempts": 0,
        "extent_staged": [],
        "extent_raw": [],
    }
    original_staged = corpus.read_source_staged
    original_raw = corpus.read_source

    def guarded_staged(artifact_id: str, *args: Any, **kwargs: Any) -> Any:
        if artifact_id == foreign_amendment_id:
            state["foreign_staged_attempts"] += 1
        if state["compiler_extent"]:
            # Parent setup may still touch the parent id; amendment semantic
            # readers (selected or foreign) are denied inside the extent.
            if artifact_id == parent_id:
                return original_staged(artifact_id, *args, **kwargs)
            state["extent_staged"].append(artifact_id)
            raise RuntimeError(
                f"illicit staged semantic read during compiler extent: {artifact_id}"
            )
        if artifact_id not in {parent_id, selected_amendment_id}:
            raise RuntimeError(
                f"unexpected pre-process staged read of {artifact_id}"
            )
        return original_staged(artifact_id, *args, **kwargs)

    def guarded_raw(artifact_id: str, *args: Any, **kwargs: Any) -> Any:
        if artifact_id == foreign_amendment_id:
            state["foreign_raw_attempts"] += 1
        if state["compiler_extent"]:
            if artifact_id == parent_id:
                return original_raw(artifact_id, *args, **kwargs)
            state["extent_raw"].append(artifact_id)
            raise RuntimeError(
                f"illicit raw semantic read during compiler extent: {artifact_id}"
            )
        if artifact_id not in {parent_id, selected_amendment_id}:
            raise RuntimeError(f"unexpected pre-process raw read of {artifact_id}")
        return original_raw(artifact_id, *args, **kwargs)

    monkeypatch.setattr(corpus, "read_source_staged", guarded_staged)
    monkeypatch.setattr(corpus, "read_source", guarded_raw)
    return state


def _wrap_process_entering_extent(
    real_process: Any,
    extent_state: dict[str, Any],
) -> Any:
    def wrapped(
        request: ProcessAmendmentRequest,
        sinks: ProcessAmendmentSinks | None = None,
    ) -> PhaseResult[ReplayState]:
        extent_state["compiler_extent"] = True
        try:
            return real_process(request, sinks)
        finally:
            extent_state["compiler_extent"] = False

    return wrapped


def _noop_seed(
    ir: Any,
    _mids: Any,
    _corpus: Any,
    diagnostics_out: Any = None,
    ingest_findings_out: Any = None,
) -> tuple[Any, set[Any]]:
    return ir, set()


@dataclass(slots=True)
class _MaintainedCallerCapture:
    request: ProcessAmendmentRequest | None = None
    accounts: tuple[SelectedCompilerSourceCompilationAccount, ...] = field(
        default_factory=tuple
    )


def _run_maintained_execute_replay_plan(
    *,
    amendment_id: str,
    parent_id: str,
    process_fn: Any = process_muutoslaki,
) -> tuple[
    ReplayState,
    list[SelectedSourceCompilationOutcome],
    ProcessAmendmentRequest | None,
]:
    plan = _plan_for(amendment_id=amendment_id, parent_id=parent_id)
    captured = _MaintainedCallerCapture()

    def capturing_process(
        request: ProcessAmendmentRequest,
        sinks: ProcessAmendmentSinks | None = None,
    ) -> PhaseResult[ReplayState]:
        captured.request = request
        result = process_fn(request, sinks)
        if type(result) is FinlandProcessPhaseResult:
            captured.accounts = result.selected_compiler_source_compilation_accounts
        return result

    final_state = execute_replay_plan(
        plan,
        corpus=get_corpus(),
        process_muutoslaki=capturing_process,
        seed_missing_chapters=_noop_seed,
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=lambda ir: [],
        strict_profile=default_finland_strict_profile(),
    )
    outcomes = [row.outcome for row in captured.accounts]
    return final_state, outcomes, captured.request


def test_requirement_set_lookup_is_profile_claim_not_bare_allowlist() -> None:
    primary = maintained_selected_family_requirement_set(
        amendment_id="2026/87",
        parent_id="2023/127",
    )
    replication = maintained_selected_family_requirement_set(
        amendment_id="2026/100",
        parent_id="2024/716",
    )
    assert primary is not None
    assert primary.claim.profile_id == "fi_amendment_instruction_w3a_primary_v0"
    assert replication is not None
    assert replication.claim.profile_id == "fi_amendment_instruction_w3a_replication_v0"
    # Wrong parent for a known amending id is unbound — not statute-id alone.
    assert (
        maintained_selected_family_requirement_set(
            amendment_id="2026/87",
            parent_id="2024/716",
        )
        is None
    )
    assert (
        maintained_selected_family_requirement_set(
            amendment_id="2099/1",
            parent_id="2023/127",
        )
        is None
    )


def test_construct_handoff_primary_consumable() -> None:
    handoff = construct_selected_compiler_source_process_handoff(
        get_corpus(),
        amendment_id="2026/87",
        parent_id="2023/127",
    )
    if handoff is None:
        pytest.skip("primary selected-family handoff unavailable")
    admission = handoff.staged_admission
    assert admission.input_computation.outcome is CompilerSourceInputOutcome.CONSUMABLE
    assert handoff.selection_computation.selected_set is not None


def test_construct_handoff_unbound_returns_none() -> None:
    assert (
        construct_selected_compiler_source_process_handoff(
            get_corpus(),
            amendment_id="2099/1",
            parent_id="2023/127",
        )
        is None
    )


@pytest.mark.parametrize(
    ("amendment_id", "parent_id"),
    [
        ("2026/87", "2023/127"),
        ("2026/100", "2024/716"),
    ],
)
def test_maintained_caller_consumed_zero_inprocess_amendment_reads(
    monkeypatch: pytest.MonkeyPatch,
    amendment_id: str,
    parent_id: str,
) -> None:
    seen = _instrument_semantic_amendment_reads(monkeypatch, parent_id=parent_id)
    _final_state, outcomes, request = _run_maintained_execute_replay_plan(
        amendment_id=amendment_id,
        parent_id=parent_id,
    )
    assert request is not None
    assert request.compiler_source_handoff is not None
    assert outcomes == [SelectedSourceCompilationOutcome.CONSUMED]
    # Pre-process admit may stage-read the selected id once; in-process must not
    # reread selected or any other amendment.
    assert seen["staged"].count(amendment_id) == 1
    assert amendment_id not in seen["raw"]
    foreign = [sid for sid in seen["staged"] if sid != amendment_id]
    assert foreign == []
    assert seen["raw"] == []


def test_foreign_amendment_reader_denied_during_compiler_extent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    amendment_id = "2026/87"
    parent_id = "2023/127"
    foreign_id = "2026/100"
    extent = _deny_illicit_reads_during_compiler_extent(
        monkeypatch,
        parent_id=parent_id,
        selected_amendment_id=amendment_id,
        foreign_amendment_id=foreign_id,
    )
    wrapped = _wrap_process_entering_extent(process_muutoslaki, extent)
    _final_state, outcomes, request = _run_maintained_execute_replay_plan(
        amendment_id=amendment_id,
        parent_id=parent_id,
        process_fn=wrapped,
    )
    assert request is not None
    assert request.compiler_source_handoff is not None
    assert outcomes == [SelectedSourceCompilationOutcome.CONSUMED]
    assert extent["extent_staged"] == []
    assert extent["extent_raw"] == []
    assert extent["foreign_staged_attempts"] == 0
    assert extent["foreign_raw_attempts"] == 0


def test_unbound_execute_replay_plan_still_uses_incumbent_waist1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """handoff is None for unbound pairs; incumbent staged acquire remains."""
    # Use a synthetic parent/amendment that is not a maintained selected-family
    # claim, with a stub process that records whether handoff was None and
    # whether the request still names the amendment for unbound acquire.
    parent_id = "2009/1"
    amendment_id = "2010/1"
    seen_handoffs: list[Any] = []

    plan = ReplayPlan(
        parent_id=parent_id,
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id=parent_id,
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record(amendment_id, parent_id)],
        amendment_ids=[amendment_id],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )

    class StubCorpus:
        def read_source_staged(self, sid: str) -> Any:
            raise AssertionError(
                "unbound construct must not stage-read before process"
            )

        def read_source(self, sid: str) -> bytes | None:
            return b"<akomaNtoso><act><body/></act></akomaNtoso>"

    def fake_process(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks | None = None,
    ) -> PhaseResult[ReplayState]:
        seen_handoffs.append(request.compiler_source_handoff)
        return PhaseResult(output=request.state)

    execute_replay_plan(
        plan,
        corpus=cast(CorpusStore, StubCorpus()),
        process_muutoslaki=fake_process,
        seed_missing_chapters=_noop_seed,
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=lambda ir: [],
        strict_profile=default_finland_strict_profile(),
    )
    assert seen_handoffs == [None]


def test_direct_process_unbound_still_reads_staged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside pair without handoff retains incumbent WAIST #1 staged read.

    Maintained pairs without a complete handoff refuse early (typed missing
    binding); they are not evidence that optional custody omission is outside.
    """
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        maintained_selected_family_requirement_set,
    )
    from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
        MAINTAINED_BINDING_MISSING_FINDING_KIND,
    )

    outside_amendment = "2019/222"
    outside_parent = "2004/699"
    assert (
        maintained_selected_family_requirement_set(
            amendment_id=outside_amendment, parent_id=outside_parent
        )
        is None
    )
    context = _parent_context(outside_parent)
    seen = _instrument_semantic_amendment_reads(
        monkeypatch, parent_id=outside_parent
    )
    outside_result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id=outside_amendment,
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id=outside_parent,
            corpus=get_corpus(),
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=None,
        )
    )
    assert outside_amendment in seen["staged"]
    from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
        OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND,
    )

    assert OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND in {
        finding.kind for finding in outside_result.findings()
    }

    # Maintained pair without complete handoff: typed refusal, no staged restore.
    maintained_ctx = _parent_context("2023/127")
    maintained_seen = _instrument_semantic_amendment_reads(
        monkeypatch, parent_id="2023/127"
    )
    maintained_result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(maintained_ctx.base_ir)),
            ctx=maintained_ctx,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=get_corpus(),
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=None,
        )
    )
    assert MAINTAINED_BINDING_MISSING_FINDING_KIND in {
        finding.kind for finding in maintained_result.findings()
    }
    assert "2026/87" not in maintained_seen["staged"]
