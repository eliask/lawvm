"""Process WAIST #1 selected-compiler-source handoff qualification."""

import copy
from dataclasses import replace
from typing import Any

import pytest

from lawvm.core.source_read_result import SourceReadProduced
from lawvm.finland.compiler_source_selection import (
    CompilerSourceInputOutcome,
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0,
    PinnedUniverseMember,
    SelectedCompilerSourceCompilationFailure,
    SelectedSourceCompilationOutcome,
    admit_selected_compiler_source_from_staged_store,
    build_pinned_candidate_universe,
    make_selected_source_read_request,
    primary_selected_use,
    reviewed_farchive_revision_id,
    select_compiler_sources,
)
from lawvm.finland.corpus import get_corpus, get_corpus_store
from lawvm.finland.expression_lane import (
    FinlandExpressionSourceGap,
    FinlandExpressionSourcePair,
    _digest,
)
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.language import FinlandExpressionLanguage
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import (
    FinlandProcessPhaseResult,
    ProcessAmendmentSinks,
)
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.strict_profile import default_finland_strict_profile


def _admit(amendment_id: str, requirement_set: Any) -> Any:
    """Bare staged admission (forge surface). Wrap via ``_complete_handoff`` for process."""
    store = get_corpus_store()
    staged = store.read_source_staged(amendment_id)
    if not isinstance(staged.value, SourceReadProduced):
        pytest.skip(f"{amendment_id} not present in local farchive")
    digest = content_digest_witness(staged.value.data).digest
    tip = requirement_set.claim.tip_pin
    member = PinnedUniverseMember(
        amendment_id=amendment_id,
        edge_kind="amends",
        archive_present=True,
        revision_id=reviewed_farchive_revision_id(digest),
        content_digest=digest,
        expression_language="fi",
    )
    universe = build_pinned_candidate_universe(
        requirement_set,
        members=(member,),
        tip_pin=tip,
    )
    selection = select_compiler_sources(universe)
    assert selection.selected_set is not None
    use = primary_selected_use(selection.selected_set)
    return admit_selected_compiler_source_from_staged_store(
        store, make_selected_source_read_request(use)
    )


def _complete_handoff(
    handoff: Any,
    *,
    amendment_id: str,
    parent_id: str,
) -> Any:
    """Promote bare staged admission to complete maintained bundle custody.

    Custody is completed for the source-owned affected work carried by the
    staged admission. The receiving process request may still carry a
    deliberately wrong parent_id; that disagreement is owned by the handoff
    gate (READ_CONTRADICTED), not by skipping for an unregistered receiving
    pair.
    """
    from lawvm.finland.compiler_source_selection.admit_staged_input import (
        StagedCompilerSourceAdmission,
    )
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        construct_selected_compiler_source_process_handoff,
    )
    from lawvm.finland.source_compilation_plan.handoff_bundle import (
        FinlandSelectedFamilyProcessHandoffBundle,
    )

    if handoff is None:
        return None
    if type(handoff) is FinlandSelectedFamilyProcessHandoffBundle:
        return handoff
    if type(handoff) is not StagedCompilerSourceAdmission:
        return handoff
    store = get_corpus_store()
    bundle = construct_selected_compiler_source_process_handoff(
        store,
        amendment_id=amendment_id,
        parent_id=parent_id,
    )
    if bundle is None:
        selected_input = handoff.input_computation.input
        owned_parent = selected_input.selected_use.work_binding_affected
        if owned_parent and owned_parent != parent_id:
            bundle = construct_selected_compiler_source_process_handoff(
                store,
                amendment_id=amendment_id,
                parent_id=owned_parent,
            )
    if bundle is None:
        pytest.skip(f"no selected-family bundle for {amendment_id}->{parent_id}")
    return replace(bundle, staged_admission=handoff)


def _parent_context(parent_id: str) -> StatuteContext:
    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    if parent_xml is None:
        pytest.skip(f"parent {parent_id} not present in local farchive")
    return StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)


def _instrument_amendment_reads(
    monkeypatch: pytest.MonkeyPatch, *, amendment_id: str
) -> dict[str, int]:
    """Count only in-process reads of the selected amendment (not parent load)."""
    corpus = get_corpus()
    counts = {"staged": 0, "raw": 0}
    original_staged = corpus.read_source_staged
    original_raw = corpus.read_source

    def counted_staged(artifact_id: str, *args: Any, **kwargs: Any) -> Any:
        if artifact_id == amendment_id:
            counts["staged"] += 1
        return original_staged(artifact_id, *args, **kwargs)

    def counted_raw(artifact_id: str, *args: Any, **kwargs: Any) -> Any:
        if artifact_id == amendment_id:
            counts["raw"] += 1
        return original_raw(artifact_id, *args, **kwargs)

    monkeypatch.setattr(corpus, "read_source_staged", counted_staged)
    monkeypatch.setattr(corpus, "read_source", counted_raw)
    store = get_corpus_store()
    if store is not corpus:
        store_staged = store.read_source_staged
        store_raw = store.read_source

        def counted_store_staged(artifact_id: str, *args: Any, **kwargs: Any) -> Any:
            if artifact_id == amendment_id:
                counts["staged"] += 1
            return store_staged(artifact_id, *args, **kwargs)

        def counted_store_raw(artifact_id: str, *args: Any, **kwargs: Any) -> Any:
            if artifact_id == amendment_id:
                counts["raw"] += 1
            return store_raw(artifact_id, *args, **kwargs)

        monkeypatch.setattr(store, "read_source_staged", counted_store_staged)
        monkeypatch.setattr(store, "read_source", counted_store_raw)
    return counts


def _run_bound(
    *,
    amendment_id: str,
    parent_id: str,
    handoff: Any,
    monkeypatch: pytest.MonkeyPatch,
    strict_profile: Any = ...,
    expression_source_pair: Any = None,
    expression_source_gap: Any = None,
    sinks: ProcessAmendmentSinks | None = None,
    ctx: StatuteContext | None = None,
) -> tuple[Any, dict[str, int]]:
    context = ctx if ctx is not None else _parent_context(parent_id)
    counts = _instrument_amendment_reads(monkeypatch, amendment_id=amendment_id)
    profile = (
        default_finland_strict_profile()
        if strict_profile is ...
        else strict_profile
    )
    request = ProcessAmendmentRequest(
        amendment_id=amendment_id,
        state=ReplayState(ir=copy.deepcopy(context.base_ir)),
        ctx=context,
        replay_mode="legal_pit",
        parent_id=parent_id,
        corpus=get_corpus(),
        strict_profile=profile,
        compiler_source_handoff=_complete_handoff(
            handoff, amendment_id=amendment_id, parent_id=parent_id
        ),
        expression_source_pair=expression_source_pair,
        expression_source_gap=expression_source_gap,
    )
    result = process_muutoslaki(request, sinks)
    return result, counts


def test_bound_primary_witness_consumed_zero_inprocess_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    assert admission.input_computation.outcome is CompilerSourceInputOutcome.CONSUMABLE
    pre_staged = 1  # admission itself
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=admission,
        monkeypatch=monkeypatch,
    )
    assert type(result) is FinlandProcessPhaseResult
    assert len(result.selected_compiler_source_compilation_accounts) == 1
    account = result.selected_compiler_source_compilation_accounts[0]
    assert account.outcome is SelectedSourceCompilationOutcome.CONSUMED
    assert counts["staged"] == 0
    assert counts["raw"] == 0
    _ = pre_staged


def test_bound_replication_witness_consumed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/100", FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0)
    assert admission.input_computation.outcome is CompilerSourceInputOutcome.CONSUMABLE
    result, counts = _run_bound(
        amendment_id="2026/100",
        parent_id="2024/716",
        handoff=admission,
        monkeypatch=monkeypatch,
    )
    assert type(result) is FinlandProcessPhaseResult
    assert len(result.selected_compiler_source_compilation_accounts) == 1
    assert (
        result.selected_compiler_source_compilation_accounts[0].outcome
        is SelectedSourceCompilationOutcome.CONSUMED
    )
    assert counts["staged"] == 0
    assert counts["raw"] == 0


def test_wrong_parent_id_refuses_before_acquire(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2099/1",
        handoff=admission,
        monkeypatch=monkeypatch,
        ctx=_parent_context("2023/127"),
    )
    assert type(result) is FinlandProcessPhaseResult
    account = result.selected_compiler_source_compilation_accounts[0]
    assert account.outcome is SelectedSourceCompilationOutcome.READ_CONTRADICTED
    assert counts["staged"] == 0
    assert counts["raw"] == 0


def test_mismatched_statute_context_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    # Honest parent_id string, but context is a different statute.
    foreign_ctx = _parent_context("2024/716")
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=admission,
        monkeypatch=monkeypatch,
        ctx=foreign_ctx,
    )
    assert type(result) is FinlandProcessPhaseResult
    account = result.selected_compiler_source_compilation_accounts[0]
    assert account.outcome is SelectedSourceCompilationOutcome.READ_CONTRADICTED
    assert counts["staged"] == 0
    assert counts["raw"] == 0


def test_bound_pair_refuses_sinkless(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    op = b"<fi>op</fi>"
    payload = b"<sv>payload-different</sv>"
    pair = FinlandExpressionSourcePair(
        statute_id="2026/87",
        operation_language=FinlandExpressionLanguage.FI,
        payload_language=FinlandExpressionLanguage.SV,
        operation_bytes=op,
        payload_bytes=payload,
        operation_digest=_digest(op),
        payload_digest=_digest(payload),
    )
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=admission,
        monkeypatch=monkeypatch,
        expression_source_pair=pair,
    )
    assert type(result) is FinlandProcessPhaseResult
    assert (
        result.selected_compiler_source_compilation_accounts[0].outcome
        is SelectedSourceCompilationOutcome.COMPILATION_WITHHELD
    )
    assert counts["staged"] == 0
    assert counts["raw"] == 0


def test_bound_gap_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    digest = "a" * 64
    gap = FinlandExpressionSourceGap(
        statute_id="2026/87",
        operation_language=FinlandExpressionLanguage.FI,
        payload_language=FinlandExpressionLanguage.SV,
        missing_language=FinlandExpressionLanguage.SV,
        operation_digest=digest,
    )
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=admission,
        monkeypatch=monkeypatch,
        expression_source_gap=gap,
    )
    assert type(result) is FinlandProcessPhaseResult
    assert (
        result.selected_compiler_source_compilation_accounts[0].outcome
        is SelectedSourceCompilationOutcome.COMPILATION_WITHHELD
    )
    assert counts["staged"] == 0


def test_bound_strict_profile_none_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=admission,
        monkeypatch=monkeypatch,
        strict_profile=None,
    )
    assert type(result) is FinlandProcessPhaseResult
    assert (
        result.selected_compiler_source_compilation_accounts[0].outcome
        is SelectedSourceCompilationOutcome.COMPILATION_WITHHELD
    )
    assert counts["staged"] == 0


def test_bound_pair_and_gap_resolve_failure_sinkless(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    op = b"<fi>op</fi>"
    payload = b"<sv>x</sv>"
    pair = FinlandExpressionSourcePair(
        statute_id="2026/87",
        operation_language=FinlandExpressionLanguage.FI,
        payload_language=FinlandExpressionLanguage.SV,
        operation_bytes=op,
        payload_bytes=payload,
        operation_digest=_digest(op),
        payload_digest=_digest(payload),
    )
    gap = FinlandExpressionSourceGap(
        statute_id="2026/87",
        operation_language=FinlandExpressionLanguage.FI,
        payload_language=FinlandExpressionLanguage.SV,
        missing_language=FinlandExpressionLanguage.SV,
        operation_digest="b" * 64,
    )
    context = _parent_context("2023/127")
    counts = _instrument_amendment_reads(monkeypatch, amendment_id="2026/87")
    with pytest.raises(SelectedCompilerSourceCompilationFailure) as raised:
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=ReplayState(ir=copy.deepcopy(context.base_ir)),
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=get_corpus(),
                strict_profile=default_finland_strict_profile(),
                compiler_source_handoff=_complete_handoff(
                    admission, amendment_id="2026/87", parent_id="2023/127"
                ),
                expression_source_pair=pair,
                expression_source_gap=gap,
            )
        )
    failure = raised.value
    assert (
        failure.account.outcome
        is SelectedSourceCompilationOutcome.COMPILATION_WITHHELD
    )
    assert failure.staged_result is admission.staged_result
    assert counts["staged"] == 0
    assert counts["raw"] == 0


def test_envelope_blocking_residual_splice_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    assert admission.input_computation.input is not None
    # Substitute owned_bytes on the envelope while leaving nominal input intact.
    forged = replace(admission, owned_bytes=b"<forged/>")
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=forged,
        monkeypatch=monkeypatch,
    )
    assert type(result) is FinlandProcessPhaseResult
    assert (
        result.selected_compiler_source_compilation_accounts[0].outcome
        is SelectedSourceCompilationOutcome.READ_CONTRADICTED
    )
    assert counts["staged"] == 0


def test_consumable_with_none_input_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    forged_comp = replace(
        admission.input_computation,
        outcome=CompilerSourceInputOutcome.CONSUMABLE,
        input=None,
    )
    forged = replace(admission, input_computation=forged_comp)
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=forged,
        monkeypatch=monkeypatch,
    )
    assert type(result) is FinlandProcessPhaseResult
    assert result.selected_compiler_source_compilation_accounts[0].outcome in (
        SelectedSourceCompilationOutcome.READ_CONTRADICTED,
        SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
    )
    assert counts["staged"] == 0


def test_non_consumable_terminal_zero_reread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    forged_comp = replace(
        admission.input_computation,
        outcome=CompilerSourceInputOutcome.WITHHELD,
        input=None,
    )
    forged = replace(admission, input_computation=forged_comp)
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=forged,
        monkeypatch=monkeypatch,
    )
    assert type(result) is FinlandProcessPhaseResult
    assert (
        result.selected_compiler_source_compilation_accounts[0].outcome
        is SelectedSourceCompilationOutcome.COMPILATION_WITHHELD
    )
    assert counts["staged"] == 0
    assert counts["raw"] == 0


def test_unbound_incumbent_still_reads_staged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Outside unbound pair retains incumbent staged read; maintained refuses."""
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        maintained_selected_family_requirement_set,
    )
    from lawvm.finland.source_compilation_plan.amendment_vertical_unavailable import (
        MAINTAINED_BINDING_MISSING_FINDING_KIND,
        OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND,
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
    counts = _instrument_amendment_reads(monkeypatch, amendment_id=outside_amendment)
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
            explicit_outside_selected_family_compatibility=True,
        )
    )
    assert counts["staged"] >= 1
    assert OUTSIDE_SELECTED_FAMILY_COMPATIBILITY_FINDING_KIND in {
        finding.kind for finding in outside_result.findings()
    }

    maintained_ctx = _parent_context("2023/127")
    maintained_counts = _instrument_amendment_reads(
        monkeypatch, amendment_id="2026/87"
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
    assert maintained_counts["staged"] == 0


def test_sink_mirror_matches_return_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    sink_rows: list[Any] = []
    result, _counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=admission,
        monkeypatch=monkeypatch,
        sinks=ProcessAmendmentSinks(
            selected_compiler_source_compilation_accounts_out=sink_rows
        ),
    )
    assert type(result) is FinlandProcessPhaseResult
    assert len(result.selected_compiler_source_compilation_accounts) == 1
    assert len(sink_rows) == 1
    assert sink_rows[0] == result.selected_compiler_source_compilation_accounts[0]


def test_malformed_selected_bytes_typed_failure_sinkless(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    assert admission.input_computation.input is not None
    bad_bytes = b"<not-well-formed"
    bad_input = replace(
        admission.input_computation.input,
        owned_bytes=bad_bytes,
        observed_content_digest=content_digest_witness(bad_bytes).digest,
        expected_content_digest=content_digest_witness(bad_bytes).digest,
    )
    # Keep selected use digest aligned so the gate reaches acquire.
    bad_use = replace(
        bad_input.selected_use,
        content_digest=bad_input.observed_content_digest,
    )
    # selected_use_root will fail checker — expect refuse before acquire.
    bad_input2 = replace(bad_input, selected_use=bad_use)
    bad_comp = replace(admission.input_computation, input=bad_input2)
    bad = replace(
        admission,
        owned_bytes=bad_bytes,
        input_computation=bad_comp,
    )
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=bad,
        monkeypatch=monkeypatch,
    )
    assert type(result) is FinlandProcessPhaseResult
    assert len(result.selected_compiler_source_compilation_accounts) == 1
    assert counts["staged"] == 0
    assert counts["raw"] == 0


def test_retained_staged_blocking_residual_refuses_before_pac(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.core.stage_result import Residual

    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    staged = admission.staged_result
    altered = replace(
        staged,
        account=replace(
            staged.account,
            residuals=(
                Residual(
                    kind="typed_residual",
                    reason="hostile blocking source witness",
                    blocking=True,
                ),
            ),
        ),
    )
    hostile = replace(admission, staged_result=altered)
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=hostile,
        monkeypatch=monkeypatch,
    )
    assert type(result) is FinlandProcessPhaseResult
    account = result.selected_compiler_source_compilation_accounts[0]
    assert account.outcome is SelectedSourceCompilationOutcome.READ_CONTRADICTED
    assert account.staged_result is altered
    assert counts["staged"] == 0
    assert counts["raw"] == 0


def test_retained_staged_wrong_producer_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    staged = admission.staged_result
    altered = replace(
        staged,
        producer=replace(staged.producer, producer_revision="hostile_wrong_revision"),
    )
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=replace(admission, staged_result=altered),
        monkeypatch=monkeypatch,
    )
    assert (
        result.selected_compiler_source_compilation_accounts[0].outcome
        is SelectedSourceCompilationOutcome.READ_CONTRADICTED
    )
    assert counts["staged"] == 0


def test_retained_staged_foreign_witness_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    staged = admission.staged_result
    altered = replace(
        staged,
        account=replace(
            staged.account,
            evidence=replace(
                staged.account.evidence,
                witnesses=(replace(admission.source_witness, artifact_id="2099/1"),),
            ),
        ),
    )
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=replace(admission, staged_result=altered),
        monkeypatch=monkeypatch,
    )
    assert (
        result.selected_compiler_source_compilation_accounts[0].outcome
        is SelectedSourceCompilationOutcome.READ_CONTRADICTED
    )
    assert counts["staged"] == 0


def test_retained_staged_non_admitted_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    staged = admission.staged_result
    assert admission.source_admission is not None
    altered = replace(
        staged,
        account=replace(
            staged.account,
            authority=replace(
                staged.account.authority,
                source_admission=replace(admission.source_admission, admitted=False),
            ),
        ),
    )
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=replace(admission, staged_result=altered),
        monkeypatch=monkeypatch,
    )
    assert (
        result.selected_compiler_source_compilation_accounts[0].outcome
        is SelectedSourceCompilationOutcome.READ_CONTRADICTED
    )
    assert counts["staged"] == 0


def test_retained_staged_unavailable_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.core.source_read_result import SourceReadDisposition, SourceReadResult

    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    staged = admission.staged_result
    unavailable = SourceReadResult.unavailable_for(
        request_id=staged.claim.request_id,
        disposition=SourceReadDisposition.SOURCE_NOT_PRESENT,
        reason="hostile unavailable",
        provider_profile_id=staged.claim.provider_profile_id,
        producer_id=staged.producer.producer_id,
        producer_revision=staged.producer.producer_revision,
        locator=staged.claim.locator,
        source_lane=staged.claim.source_lane,
    )
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=replace(admission, staged_result=unavailable),
        monkeypatch=monkeypatch,
    )
    assert (
        result.selected_compiler_source_compilation_accounts[0].outcome
        is SelectedSourceCompilationOutcome.READ_UNAVAILABLE
    )
    assert counts["staged"] == 0


def test_consumable_with_contradictory_refusal_flags_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    contradiction = replace(
        admission,
        staged_result_produced=False,
        refusal_kind="hostile_withheld",
        refusal_detail="do not consume",
    )
    result, counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=contradiction,
        monkeypatch=monkeypatch,
    )
    assert (
        result.selected_compiler_source_compilation_accounts[0].outcome
        is SelectedSourceCompilationOutcome.READ_CONTRADICTED
    )
    assert counts["staged"] == 0


def test_compiler_exception_one_terminal_wrapper_and_direct(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.process_pipeline as pipeline
    from lawvm.finland.process_call import resolve_process_amendment_call

    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    context = _parent_context("2023/127")

    def _forced(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("hostile forced compiler failure")

    monkeypatch.setattr(pipeline, "parse_clause", _forced)

    for direct in (False, True):
        for mirror in (False, True):
            counts = _instrument_amendment_reads(monkeypatch, amendment_id="2026/87")
            sink: list[Any] = []
            sinks = (
                ProcessAmendmentSinks(
                    selected_compiler_source_compilation_accounts_out=sink
                )
                if mirror
                else None
            )
            request = ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=ReplayState(ir=copy.deepcopy(context.base_ir)),
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=get_corpus(),
                strict_profile=default_finland_strict_profile(),
                compiler_source_handoff=_complete_handoff(
                    admission, amendment_id="2026/87", parent_id="2023/127"
                ),
            )
            with pytest.raises(SelectedCompilerSourceCompilationFailure) as raised:
                if direct:
                    call = resolve_process_amendment_call(request, sinks)
                    pipeline.process_muutoslaki_resolved(call)
                else:
                    pipeline.process_muutoslaki(request, sinks)
            failure = raised.value
            assert (
                failure.account.outcome
                is SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE
            )
            assert type(failure.__cause__) is RuntimeError
            assert failure.staged_result is admission.staged_result
            assert failure.read_account is admission.input_computation.read_account
            assert counts["staged"] == 0
            assert counts["raw"] == 0
            if mirror:
                assert len(sink) == 1
                assert sink[0] == failure.account
            else:
                assert sink == []


def test_malformed_xml_typed_failure_direct_and_wrapper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import dataclass as _dataclass
    from lxml.etree import XMLSyntaxError
    import lawvm.finland.process_pipeline as pipeline
    from lawvm.finland.process_call import resolve_process_amendment_call
    from lawvm.core.source_read_result import SourceReadResult as _SRR
    from lawvm.finland.compiler_source_selection import (
        admit_selected_compiler_source_from_staged_store,
        make_selected_source_read_request,
    )

    @_dataclass(frozen=True, slots=True)
    class _HostileStore:
        result: _SRR

        def read_source_staged(self, sid: str) -> _SRR:
            return self.result

    honest = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    bad_bytes = b"<akn><broken></akn>"
    digest = content_digest_witness(bad_bytes).digest
    bad_use = replace(
        honest.input_computation.read_account.request.selected_use,
        content_digest=digest,
    )
    # Keep selected_use_root consistent with digest fields used by admission.
    from lawvm.substrate.roots import leaf_hash

    bad_use = replace(
        bad_use,
        selected_use_root=leaf_hash(
            "fi.w3a.selected_use",
            {
                "requirement_id": bad_use.requirement_id,
                "selected_amendment_id": bad_use.selected_amendment_id,
                "selected_revision_id": bad_use.selected_revision_id,
                "content_digest": digest,
                "expression_language": bad_use.expression_language,
                "source_unit_scope": bad_use.source_unit_scope,
                "role": bad_use.role,
                "amending": bad_use.work_binding_amending,
                "affected": bad_use.work_binding_affected,
                "policy": "fi_amendment_instruction_w3a_select_exact_revision_v1",
            },
        ),
    )
    bad_witness = replace(
        honest.source_witness, digest=content_digest_witness(bad_bytes)
    )
    bad_staged = replace(
        honest.staged_result,
        value=SourceReadProduced(data=bad_bytes),
        account=replace(
            honest.staged_result.account,
            evidence=replace(
                honest.staged_result.account.evidence, witnesses=(bad_witness,)
            ),
        ),
    )
    bad = admit_selected_compiler_source_from_staged_store(
        _HostileStore(bad_staged), make_selected_source_read_request(bad_use)
    )
    assert bad.input_computation.outcome is CompilerSourceInputOutcome.CONSUMABLE
    context = _parent_context("2023/127")
    for direct in (False, True):
        counts = _instrument_amendment_reads(monkeypatch, amendment_id="2026/87")
        sink: list[Any] = []
        request = ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=get_corpus(),
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=_complete_handoff(
                bad, amendment_id="2026/87", parent_id="2023/127"
            ),
        )
        with pytest.raises(SelectedCompilerSourceCompilationFailure) as raised:
            if direct:
                call = resolve_process_amendment_call(
                    request,
                    ProcessAmendmentSinks(
                        selected_compiler_source_compilation_accounts_out=sink
                    ),
                )
                pipeline.process_muutoslaki_resolved(call)
            else:
                pipeline.process_muutoslaki(
                    request,
                    ProcessAmendmentSinks(
                        selected_compiler_source_compilation_accounts_out=sink
                    ),
                )
        failure = raised.value
        assert isinstance(failure.__cause__, XMLSyntaxError)
        assert failure.staged_result is bad_staged
        assert failure.read_account is bad.input_computation.read_account
        assert len(sink) == 1
        assert counts["staged"] == 0


def test_consumed_binds_source_expression_occurrence_population(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland import process_pipeline as pp
    from lawvm.finland.compiler_source_selection.selected_compilation_account import (
        SelectedSourceParseFooting,
        complete_occurrence_population_from_source_expression_population,
        recompute_occurrence_population_root,
    )
    from lawvm.finland.johtolause.source_expression_population import (
        SourceExpressionPopulation,
    )

    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    captured: dict[str, Any] = {}
    original_parse = pp.parse_clause

    def _capture_parse(*args: Any, **kwargs: Any) -> Any:
        parse_result = original_parse(*args, **kwargs)
        captured["population"] = parse_result.source_expression_population
        captured["parse_result"] = parse_result
        return parse_result

    monkeypatch.setattr(pp, "parse_clause", _capture_parse)
    result, _counts = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=admission,
        monkeypatch=monkeypatch,
    )
    population = captured["population"]
    parse_result = captured["parse_result"]
    assert type(population) is SourceExpressionPopulation
    from lawvm.finland.johtolause.surface_model import SurfaceTargetRef

    surface = parse_result.surface_clause
    assert surface is not None
    profile_labels = tuple(
        node.label
        for node in surface.verb_groups[0].nodes
        if type(node) is SurfaceTargetRef
    )
    from lawvm.finland.johtolause.source_expression_denominator import (
        SourceExpressionDenominatorAccount,
    )

    retained_denominator = parse_result.source_expression_denominator
    assert type(retained_denominator) is SourceExpressionDenominatorAccount
    footing = SelectedSourceParseFooting(
        selected_amendment_id="2026/87",
        parser_input_text=parse_result.parser_input_text,
        surface_profile_labels=profile_labels,
        retained_denominator=retained_denominator,
    )
    commitment = complete_occurrence_population_from_source_expression_population(
        population,
        parse_footing=footing,
    )
    account = result.selected_compiler_source_compilation_accounts[0]
    assert account.outcome is SelectedSourceCompilationOutcome.CONSUMED
    assert account.occurrence_population_kind == "complete"
    assert account.occurrence_owner_commitment_root == population.observation_root
    assert (
        account.occurrence_owner_commitment_root == commitment.owner_commitment_root
    )
    assert account.occurrence_ids == commitment.occurrence_ids
    assert account.occurrence_count == population.coverage.owned
    assert account.occurrence_count == len(population.expressions)
    assert account.occurrence_population_root == commitment.population_root
    assert account.occurrence_population_root == recompute_occurrence_population_root(
        commitment.occurrence_ids,
        owner_commitment_root=commitment.owner_commitment_root,
    )
    use = admission.input_computation.read_account.request.selected_use
    assert account.occurrence_ids != (use.selected_use_root,)
    assert account.staged_result is admission.staged_result
    assert account.read_account is admission.input_computation.read_account


def test_consumed_rejects_substituted_occurrence_owner_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Same occurrence ids with a foreign owner commitment must not construct."""
    from lawvm.finland.compiler_source_selection.selected_compilation_account import (
        SelectedCompilerSourceCompilationAccount,
        recompute_occurrence_population_root,
    )

    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    result, _ = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=admission,
        monkeypatch=monkeypatch,
    )
    account = result.selected_compiler_source_compilation_accounts[0]
    assert account.outcome is SelectedSourceCompilationOutcome.CONSUMED
    foreign_owner = "sha256:" + ("b" * 64)
    foreign_root = recompute_occurrence_population_root(
        account.occurrence_ids,
        owner_commitment_root=foreign_owner,
    )
    assert foreign_root != account.occurrence_population_root
    # Keep honest ids + count; substitute only the owner-bound population root.
    with pytest.raises(ValueError, match="occurrence_population_root"):
        SelectedCompilerSourceCompilationAccount(
            outcome=account.outcome,
            selected_amendment_id=account.selected_amendment_id,
            parent_id=account.parent_id,
            input_root=account.input_root,
            read_account_root=account.read_account_root,
            effective_policy_fingerprint=account.effective_policy_fingerprint,
            occurrence_population_kind=account.occurrence_population_kind,
            occurrence_count=account.occurrence_count,
            occurrence_population_root=foreign_root,
            occurrence_owner_commitment_root=account.occurrence_owner_commitment_root,
            occurrence_ids=account.occurrence_ids,
            detail=account.detail,
            account_root="bogus",
        )


def test_effective_policy_changes_nominal_input_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    base = default_finland_strict_profile()
    flipped = replace(base, allows_word_substitution=not base.allows_word_substitution)
    result_a, _ = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=admission,
        monkeypatch=monkeypatch,
        strict_profile=base,
    )
    result_b, _ = _run_bound(
        amendment_id="2026/87",
        parent_id="2023/127",
        handoff=admission,
        monkeypatch=monkeypatch,
        strict_profile=flipped,
    )
    account_a = result_a.selected_compiler_source_compilation_accounts[0]
    account_b = result_b.selected_compiler_source_compilation_accounts[0]
    assert account_a.outcome is SelectedSourceCompilationOutcome.CONSUMED
    assert account_b.outcome is SelectedSourceCompilationOutcome.CONSUMED
    assert account_a.effective_policy_fingerprint != account_b.effective_policy_fingerprint
    assert account_a.input_root != account_b.input_root


def test_pair_gap_failure_retains_original_read_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    op = b"<fi>op</fi>"
    payload = b"<sv>x</sv>"
    pair = FinlandExpressionSourcePair(
        statute_id="2026/87",
        operation_language=FinlandExpressionLanguage.FI,
        payload_language=FinlandExpressionLanguage.SV,
        operation_bytes=op,
        payload_bytes=payload,
        operation_digest=_digest(op),
        payload_digest=_digest(payload),
    )
    gap = FinlandExpressionSourceGap(
        statute_id="2026/87",
        operation_language=FinlandExpressionLanguage.FI,
        payload_language=FinlandExpressionLanguage.SV,
        missing_language=FinlandExpressionLanguage.SV,
        operation_digest="b" * 64,
    )
    context = _parent_context("2023/127")
    counts = _instrument_amendment_reads(monkeypatch, amendment_id="2026/87")
    with pytest.raises(SelectedCompilerSourceCompilationFailure) as raised:
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=ReplayState(ir=copy.deepcopy(context.base_ir)),
                ctx=context,
                replay_mode="legal_pit",
                parent_id="2023/127",
                corpus=get_corpus(),
                strict_profile=default_finland_strict_profile(),
                compiler_source_handoff=_complete_handoff(
                    admission, amendment_id="2026/87", parent_id="2023/127"
                ),
                expression_source_pair=pair,
                expression_source_gap=gap,
            )
        )
    failure = raised.value
    assert failure.staged_result is admission.staged_result
    assert failure.read_account is admission.input_computation.read_account
    assert failure.account.read_account is admission.input_computation.read_account
    assert counts["staged"] == 0


def test_shared_sink_preserves_prior_attempts_across_work_and_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Attempt-identity mirror keeps unrelated rows; policy toggle does not truncate."""
    from lawvm.finland import process_pipeline as pp

    admission_a = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    admission_b = _admit("2026/100", FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0)
    contexts = {
        "2023/127": _parent_context("2023/127"),
        "2024/716": _parent_context("2024/716"),
    }
    base_profile = default_finland_strict_profile()
    toggled = replace(
        base_profile,
        allows_word_substitution=not base_profile.allows_word_substitution,
    )
    sink: list[Any] = []
    sinks = ProcessAmendmentSinks(
        selected_compiler_source_compilation_accounts_out=sink
    )
    snapshots: list[tuple[tuple[str, str], ...]] = []

    def _request(admission: Any, parent_id: str, profile: Any) -> ProcessAmendmentRequest:
        amendment_id = (
            admission.input_computation.read_account.request.selected_use.selected_amendment_id
        )
        return ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=ReplayState(ir=copy.deepcopy(contexts[parent_id].base_ir)),
            ctx=contexts[parent_id],
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=get_corpus(),
            strict_profile=profile,
            compiler_source_handoff=_complete_handoff(
                admission, amendment_id=amendment_id, parent_id=parent_id
            ),
        )

    results: list[FinlandProcessPhaseResult] = []
    for admission, parent_id, profile in (
        (admission_a, "2023/127", base_profile),
        (admission_b, "2024/716", base_profile),
        (admission_a, "2023/127", toggled),
    ):
        result = pp.process_muutoslaki(_request(admission, parent_id, profile), sinks)
        assert type(result) is FinlandProcessPhaseResult
        results.append(result)
        snapshots.append(
            tuple(
                (row.selected_amendment_id, row.outcome.value)
                for row in sink
            )
        )

    assert snapshots[0] == (("2026/87", "SelectedSourceConsumedByCompiler"),)
    assert snapshots[1] == (
        ("2026/87", "SelectedSourceConsumedByCompiler"),
        ("2026/100", "SelectedSourceConsumedByCompiler"),
    )
    assert snapshots[2] == (
        ("2026/87", "SelectedSourceConsumedByCompiler"),
        ("2026/100", "SelectedSourceConsumedByCompiler"),
        ("2026/87", "SelectedSourceConsumedByCompiler"),
    )
    assert len(sink) == 3
    assert all(
        len(result.selected_compiler_source_compilation_accounts) == 1
        for result in results
    )
    assert (
        results[0].selected_compiler_source_compilation_accounts[0].effective_policy_fingerprint
        != results[2].selected_compiler_source_compilation_accounts[0].effective_policy_fingerprint
    )


@pytest.mark.parametrize("direct", [False, True])
def test_finalization_failure_does_not_publish_then_revise_consumed(
    monkeypatch: pytest.MonkeyPatch,
    direct: bool,
) -> None:
    """Finish raise completes the open attempt once; sink never saw Consumed."""
    from lawvm.finland import process_pipeline as pp
    from lawvm.finland.process_call import resolve_process_amendment_call

    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    context = _parent_context("2023/127")
    sink: list[Any] = []
    sinks = ProcessAmendmentSinks(
        selected_compiler_source_compilation_accounts_out=sink
    )
    request = ProcessAmendmentRequest(
        amendment_id="2026/87",
        state=ReplayState(ir=copy.deepcopy(context.base_ir)),
        ctx=context,
        replay_mode="legal_pit",
        parent_id="2023/127",
        corpus=get_corpus(),
        strict_profile=default_finland_strict_profile(),
        compiler_source_handoff=_complete_handoff(
            admission, amendment_id="2026/87", parent_id="2023/127"
        ),
    )
    before_raise: list[Any] = []

    def _fail_finish(*_args: Any, **_kwargs: Any) -> Any:
        before_raise.extend(list(sink))
        raise RuntimeError("final result build failure")

    monkeypatch.setattr(pp, "_finish_process_amendment", _fail_finish)
    with pytest.raises(SelectedCompilerSourceCompilationFailure) as raised:
        if direct:
            pp.process_muutoslaki_resolved(
                resolve_process_amendment_call(request, sinks)
            )
        else:
            pp.process_muutoslaki(request, sinks)
    failure = raised.value
    assert before_raise == []
    assert len(sink) == 1
    assert sink[0] is failure.account
    assert (
        failure.account.outcome
        is SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE
    )
    assert isinstance(failure.__cause__, RuntimeError)
    assert failure.staged_result is admission.staged_result
    assert failure.read_account is admission.input_computation.read_account


def test_consumed_rejects_foreign_source_expression_population(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Coherent foreign SEP (same count / rewritten statute) must not consume."""
    from lawvm.finland import process_pipeline as pp

    admission_a = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    admission_b = _admit("2026/100", FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0)
    contexts = {
        "2023/127": _parent_context("2023/127"),
        "2024/716": _parent_context("2024/716"),
    }
    pops: list[Any] = []
    original_parse = pp.parse_clause
    capture_patch = pytest.MonkeyPatch()

    def _capture(*args: Any, **kwargs: Any) -> Any:
        parse_result = original_parse(*args, **kwargs)
        pops.append(parse_result.source_expression_population)
        return parse_result

    try:
        capture_patch.setattr(pp, "parse_clause", _capture)
        honest_a, _ = _run_bound(
            amendment_id="2026/87",
            parent_id="2023/127",
            handoff=admission_a,
            monkeypatch=monkeypatch,
            ctx=contexts["2023/127"],
        )
        honest_b, _ = _run_bound(
            amendment_id="2026/100",
            parent_id="2024/716",
            handoff=admission_b,
            monkeypatch=monkeypatch,
            ctx=contexts["2024/716"],
        )
    finally:
        capture_patch.undo()
    foreign = pops[1]
    foreign_same_subject = replace(
        foreign,
        request=replace(foreign.request, statute_id="2026/87"),
    )
    honest_account = honest_a.selected_compiler_source_compilation_accounts[0]
    assert honest_account.outcome is SelectedSourceCompilationOutcome.CONSUMED
    assert (
        honest_b.selected_compiler_source_compilation_accounts[0].outcome
        is SelectedSourceCompilationOutcome.CONSUMED
    )

    for label, population in (
        ("foreign", foreign),
        ("same_subject_foreign", foreign_same_subject),
        ("omitted", None),
    ):
        counts = _instrument_amendment_reads(monkeypatch, amendment_id="2026/87")

        def _substitute(
            *args: Any,
            _population: Any = population,
            **kwargs: Any,
        ) -> Any:
            return replace(
                original_parse(*args, **kwargs),
                source_expression_population=_population,
            )

        monkeypatch.setattr(pp, "parse_clause", _substitute)
        with pytest.raises(SelectedCompilerSourceCompilationFailure) as raised:
            process_muutoslaki(
                ProcessAmendmentRequest(
                    amendment_id="2026/87",
                    state=ReplayState(
                        ir=copy.deepcopy(contexts["2023/127"].base_ir)
                    ),
                    ctx=contexts["2023/127"],
                    replay_mode="legal_pit",
                    parent_id="2023/127",
                    corpus=get_corpus(),
                    strict_profile=default_finland_strict_profile(),
                    compiler_source_handoff=_complete_handoff(
                        admission_a, amendment_id="2026/87", parent_id="2023/127"
                    ),
                )
            )
        failure = raised.value
        assert (
            failure.account.outcome
            is SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE
        )
        assert counts == {"staged": 0, "raw": 0}
        assert label in {"foreign", "same_subject_foreign", "omitted"}
        monkeypatch.setattr(pp, "parse_clause", original_parse)


@pytest.mark.parametrize("direct", [False, True])
def test_consumed_rejects_same_label_foreign_token_span_population(
    monkeypatch: pytest.MonkeyPatch,
    direct: bool,
) -> None:
    """Same labels/count/request with a foreign token span must not consume.

    Independently parse ``muutetaan 3 ja 4 § seuraavasti:`` under statute
    ``2026/87`` (span (1, 6)); splice only that SEP onto the unchanged real
    ``2026/87`` selected input (honest span (2, 7)). Both public entry points
    must refuse with typed COMPILATION_UNAVAILABLE.
    """
    from lawvm.finland import process_pipeline as pp
    from lawvm.finland.johtolause.api import parse_clause
    from lawvm.finland.johtolause.source_expression_population import (
        SourceExpressionPopulation,
    )
    from lawvm.finland.process_call import resolve_process_amendment_call

    admission = _admit("2026/87", FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0)
    context = _parent_context("2023/127")
    original_parse = pp.parse_clause
    honest_pop: list[Any] = []

    def _capture(*args: Any, **kwargs: Any) -> Any:
        parse_result = original_parse(*args, **kwargs)
        honest_pop.append(parse_result.source_expression_population)
        return parse_result

    capture_patch = pytest.MonkeyPatch()
    try:
        capture_patch.setattr(pp, "parse_clause", _capture)
        honest, _ = _run_bound(
            amendment_id="2026/87",
            parent_id="2023/127",
            handoff=admission,
            monkeypatch=monkeypatch,
            ctx=context,
        )
    finally:
        capture_patch.undo()
    assert (
        honest.selected_compiler_source_compilation_accounts[0].outcome
        is SelectedSourceCompilationOutcome.CONSUMED
    )
    honest_population = honest_pop[0]
    assert isinstance(honest_population, SourceExpressionPopulation)
    assert honest_population.expressions[0].span == (2, 7)
    honest_labels = tuple(
        member.label for member in honest_population.expressions[0].members
    )
    assert honest_labels == ("3", "4")

    synthetic = parse_clause(
        "muutetaan 3 ja 4 § seuraavasti:",
        statute_id="2026/87",
    )
    foreign_population = synthetic.source_expression_population
    assert isinstance(foreign_population, SourceExpressionPopulation)
    assert foreign_population.request == honest_population.request
    assert foreign_population.coverage == honest_population.coverage
    assert tuple(
        member.label for member in foreign_population.expressions[0].members
    ) == ("3", "4")
    assert foreign_population.expressions[0].span == (1, 6)
    assert (
        foreign_population.observation_root
        != honest_population.observation_root
    )

    counts = _instrument_amendment_reads(monkeypatch, amendment_id="2026/87")

    def _substitute(*args: Any, **kwargs: Any) -> Any:
        return replace(
            original_parse(*args, **kwargs),
            source_expression_population=foreign_population,
        )

    monkeypatch.setattr(pp, "parse_clause", _substitute)
    sink: list[Any] = []
    sinks = ProcessAmendmentSinks(
        selected_compiler_source_compilation_accounts_out=sink
    )
    request = ProcessAmendmentRequest(
        amendment_id="2026/87",
        state=ReplayState(ir=copy.deepcopy(context.base_ir)),
        ctx=context,
        replay_mode="legal_pit",
        parent_id="2023/127",
        corpus=get_corpus(),
        strict_profile=default_finland_strict_profile(),
        compiler_source_handoff=_complete_handoff(
            admission, amendment_id="2026/87", parent_id="2023/127"
        ),
    )
    with pytest.raises(SelectedCompilerSourceCompilationFailure) as raised:
        if direct:
            pp.process_muutoslaki_resolved(
                resolve_process_amendment_call(request, sinks)
            )
        else:
            pp.process_muutoslaki(request, sinks)
    failure = raised.value
    assert (
        failure.account.outcome
        is SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE
    )
    assert counts == {"staged": 0, "raw": 0}
    assert len(sink) == 1
    assert sink[0] is failure.account
    monkeypatch.setattr(pp, "parse_clause", original_parse)
