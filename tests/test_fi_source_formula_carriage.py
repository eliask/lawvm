"""Tests for the opt-in carriage of the fixed Finland source account."""

import copy
import dataclasses
from dataclasses import FrozenInstanceError, fields, replace
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Callable, Never, cast

import pytest

from lawvm.finland.corpus import get_corpus
from lawvm.corpus_store import CorpusStore
from lawvm.core.ir import LegalOperation
from lawvm.core.provenance import MigrationEvent
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.temporal import TemporalEvent
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_call import resolve_process_amendment_call
from lawvm.finland.ops import FailedOp
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.amendment_member_effect import FinlandAmendmentMemberEffectPopulation
from lawvm.core.source_read_result import SourceReadDisposition, SourceReadResult
from lawvm.finland.source_formula_carriage import (
    FI_SOURCE_FORMULA_SINK_ALIAS,
    FinlandSourceFormulaAccountInvalid,
    FinlandSourceFormulaAccountStaleRoot,
    FinlandSourceFormulaInvalidAnchor,
    FinlandSourceFormulaOccurrenceRequest,
    FinlandSourceFormulaOccurrenceResult,
    bounded_exception_type_and_message,
    build_finland_source_formula_occurrence_result,
    _source_formula_result_from_checked_subject,
    validate_finland_source_formula_occurrence_account,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionCoverage,
    SourceExpressionTerminal,
    SourceExpressionTerminalCode,
    SourceExpressionPopulationStatus,
)
from lawvm.finland.johtolause.api import ClauseParseResult
from lawvm.finland.source_coordinate_provenance import FinlandSourceCoordinateCoverage
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    FinlandSourceFormulaOccurrenceProfile,
    build_finland_source_formula_occurrence,
    build_finland_source_formula_occurrence_terminal_account,
)
from lawvm.finland.source_verb import SourceVerb
from lawvm.finland.expression_lane import (
    FinlandExpressionSourceGap,
    FinlandExpressionSourcePair,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionPopulationRequest,
)
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.parser_denominator_receiving_check import (
    FinlandParserDenominatorReceivingAgreement,
)
from tests.test_fi_parser_denominator_eligibility import (
    capture_checked_subject_products,
)

def _request() -> FinlandSourceFormulaOccurrenceRequest:
    return FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127()


def _terminal(
    disposition: FinlandPhysicalOccurrenceDisposition = (
        FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    ),
):
    return build_finland_source_formula_occurrence_terminal_account(
        disposition=disposition,
        detail="typed terminal for carriage test",
    )


@pytest.mark.parametrize("observe", (False, True))
@pytest.mark.parametrize("disposition", (
    FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD,
    FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH,
))
def test_process_retains_producer_formula_negative_without_observer(
    monkeypatch: pytest.MonkeyPatch,
    observe: bool,
    disposition: FinlandPhysicalOccurrenceDisposition,
) -> None:
    """A controlled helper refusal tests carriage, not real source-negative history."""
    import dataclasses
    from lawvm.finland import process_pipeline as pipeline
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult

    corpus, context = _parent_context()
    actual = _terminal(disposition)
    real_helper = pipeline._route_checked_subject_member_effect_compile_inputs

    def blocked_helper(**kwargs: Any) -> Any:
        result = real_helper(**kwargs)
        return dataclasses.replace(result, formula_account=actual)

    monkeypatch.setattr(pipeline, "_route_checked_subject_member_effect_compile_inputs", blocked_helper)
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    populations: list[FinlandAmendmentMemberEffectPopulation] = []
    result = _process_with_request(
        corpus=corpus,
        context=context,
        request=_request() if observe else None,
        rows=rows if observe else None,
        populations=populations,
    )
    assert type(result) is FinlandProcessPhaseResult
    assert len(result.source_formula_construction_accounts) == 1
    assert result.source_formula_construction_accounts[0] is actual
    assert result.expected_source_waves == ()
    assert result.checked_transition_history_evidence == ()
    assert result.output.ir == context.base_ir
    assert populations == []
    assert actual.coverage.owned == 0
    if observe:
        assert len(rows) == 1
        assert rows[0].account is actual
    else:
        assert rows == []


def test_request_free_formula_construction_fault_preserves_original_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland import process_pipeline as pipeline
    corpus, context = _parent_context()
    fault = RuntimeError("formula construction fault witness")

    def fail_helper(**_kwargs: Any) -> Any:
        raise fault

    monkeypatch.setattr(pipeline, "_route_checked_subject_member_effect_compile_inputs", fail_helper)
    with pytest.raises(RuntimeError) as raised:
        _process_with_request(corpus=corpus, context=context)
    assert raised.value is fault


def test_process_result_merge_preserves_all_construction_accounts() -> None:
    from lawvm.core.ir import IRNode
    from lawvm.core.semantic_types import IRNodeKind
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult

    state = ReplayState(ir=IRNode(kind=IRNodeKind.BODY))
    first = _terminal()
    second = _terminal(FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH)
    left = FinlandProcessPhaseResult(
        output=state,
        expected_source_waves=(),
        checked_transition_history_evidence=(),
        source_formula_construction_accounts=(first,),
    )
    right = FinlandProcessPhaseResult(
        output=state,
        expected_source_waves=(),
        checked_transition_history_evidence=(),
        source_formula_construction_accounts=(second,),
    )
    merged = left.merge(right)
    assert len(merged.source_formula_construction_accounts) == 2
    assert merged.source_formula_construction_accounts[0] is first
    assert merged.source_formula_construction_accounts[1] is second


def test_primary_request_factory_and_family_generic_consistency() -> None:
    request = _request()
    assert request.source_expression_request.expected_action is SourceVerb.MUUTTAA
    assert request.source_expression_request.expected_labels == ("3", "4")
    assert request.profile.source_artifact_id == "2026/87"
    assert request.matches_route(amendment_id="2026/87", parent_id="2023/127")
    assert not request.matches_route(amendment_id="2026/87", parent_id="2023/128")

    # Family-generic: a distinct route with matching profile/statute is valid.
    second = FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id="2026/100",
        affected_work_id="2024/716",
        labels=("1",),
    )
    assert second.source_expression_request.expected_labels == ("1",)
    assert second.matches_route(amendment_id="2026/100", parent_id="2024/716")

    with pytest.raises(ValueError, match="source expression request action"):
        replace(
            request,
            source_expression_request=SourceExpressionPopulationRequest(
                statute_id="2026/87",
                expected_action=SourceVerb.KUMOTA,
                expected_labels=("3", "4"),
            ),
        )
    with pytest.raises(ValueError, match="source artifact id"):
        replace(
            request,
            profile=replace(request.profile, source_artifact_id="2026/88"),
        )
    with pytest.raises(ValueError, match="must remain distinct"):
        replace(request, affected_work_id=request.affecting_work_id)


def test_result_has_only_request_and_existing_account() -> None:
    request = _request()
    result = FinlandSourceFormulaOccurrenceResult(request, _terminal())
    assert tuple(field.name for field in fields(result)) == ("request", "account")
    assert copy.deepcopy(result) == result
    assert hash(copy.deepcopy(request)) == hash(request)
    with pytest.raises(FrozenInstanceError):
        result.account = _terminal()  # ty: ignore[invalid-assignment]
    assert result == FinlandSourceFormulaOccurrenceResult(request, _terminal())


def test_terminal_constructor_cannot_manufacture_verified_row() -> None:
    with pytest.raises(ValueError, match="cannot be verified"):
        build_finland_source_formula_occurrence_terminal_account(
            disposition=FinlandPhysicalOccurrenceDisposition.VERIFIED,
            detail="forged",
        )
    account = _terminal(FinlandPhysicalOccurrenceDisposition.SOURCE_PROFILE_INVALID)
    assert account.occurrence is None
    assert account.coverage.total == 1
    assert account.coverage.owned == 0
    assert account.coverage.residual == 1


def test_result_builder_withheld_inputs_are_one_typed_result() -> None:
    request = _request()
    result = build_finland_source_formula_occurrence_result(
        request=request,
        amendment_id="2026/87",
        parent_id="2023/127",
        raw_bytes=None,
        source_witness=None,
        selection=None,
        parser_evidence=None,
        source_expression_population=None,
    )
    assert type(result) is FinlandSourceFormulaOccurrenceResult
    assert result.request == request
    assert result.account.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_UNAVAILABLE
    assert result.account.coverage.residual == 1


def test_result_builder_rejects_route_forgery_without_reusing_the_account() -> None:
    request = _request()
    result = build_finland_source_formula_occurrence_result(
        request=request,
        amendment_id="2026/87",
        parent_id="2023/128",
        raw_bytes=b"ignored",
        source_witness=None,
        selection=None,
        parser_evidence=None,
        source_expression_population=None,
    )
    assert result.request == request
    assert result.account.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_PROFILE_INVALID
    assert result.account.occurrence is None


def test_process_call_rejects_explicit_request_without_typed_sink() -> None:
    # The request boundary is intentionally not silently downgraded to an
    # unobservable side effect when the caller did not provide its result sink.
    with pytest.raises(ValueError, match="SINK_REQUIRED"):
        resolve_process_amendment_call(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=cast(ReplayState, object()),
                ctx=cast(StatuteContext, object()),
                parent_id="2023/127",
                source_formula_occurrence_request=_request(),
            )
        )


def test_process_boundary_preserves_exception_and_completes_one_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    corpus = object()

    def fail(_call: object) -> object:
        raise RuntimeError("staged source profile")

    monkeypatch.setattr(
        "lawvm.finland.process_pipeline.process_muutoslaki_resolved",
        fail,
    )
    with pytest.raises(RuntimeError, match="staged source profile"):
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=cast(ReplayState, object()),
                ctx=cast(StatuteContext, object()),
                parent_id="2023/127",
                corpus=cast(CorpusStore, corpus),
                source_formula_occurrence_request=request,
            ),
            ProcessAmendmentSinks(source_formula_occurrence_results_out=rows),
        )
    assert len(rows) == 1
    assert rows[0].request == request
    assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD


def test_resolver_failure_after_request_validation_keeps_seeded_result() -> None:
    request = _request()
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    with pytest.raises(ValueError, match="PAIR_GAP_CONFLICT"):
        resolve_process_amendment_call(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=cast(ReplayState, object()),
                ctx=cast(StatuteContext, object()),
                parent_id="2023/127",
                expression_source_pair=cast(FinlandExpressionSourcePair, object()),
                expression_source_gap=cast(FinlandExpressionSourceGap, object()),
                source_formula_occurrence_request=request,
            ),
            ProcessAmendmentSinks(source_formula_occurrence_results_out=rows),
        )
    assert len(rows) == 1
    assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_NOT_COMPUTED


def test_resolver_constructor_failure_re_raises_after_seeding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    rows: list[FinlandSourceFormulaOccurrenceResult] = []

    def fail(**_kwargs: object) -> object:
        raise RuntimeError("resolver constructor failed")

    monkeypatch.setattr(
        "lawvm.finland.process_call.ResolvedProcessAmendmentCall",
        fail,
    )
    with pytest.raises(RuntimeError, match="resolver constructor failed"):
        resolve_process_amendment_call(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=cast(ReplayState, object()),
                ctx=cast(StatuteContext, object()),
                parent_id="2023/127",
                source_formula_occurrence_request=request,
            ),
            ProcessAmendmentSinks(source_formula_occurrence_results_out=rows),
        )
    assert len(rows) == 1
    assert rows[0].request == request
    assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_NOT_COMPUTED


def test_process_boundary_closes_resolver_failure_after_seed() -> None:
    request = _request()
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    with pytest.raises(ValueError, match="PAIR_GAP_CONFLICT"):
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=cast(ReplayState, object()),
                ctx=cast(StatuteContext, object()),
                parent_id="2023/127",
                expression_source_pair=cast(FinlandExpressionSourcePair, object()),
                expression_source_gap=cast(FinlandExpressionSourceGap, object()),
                source_formula_occurrence_request=request,
            ),
            ProcessAmendmentSinks(source_formula_occurrence_results_out=rows),
        )
    assert len(rows) == 1
    assert (
        rows[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    )


def test_process_boundary_alias_rejection_does_not_seed() -> None:
    request = _request()
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    sinks = ProcessAmendmentSinks(source_formula_occurrence_results_out=rows)
    object.__setattr__(sinks, "compiled_ops_out", rows)
    with pytest.raises(ValueError, match=FI_SOURCE_FORMULA_SINK_ALIAS):
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=cast(ReplayState, object()),
                ctx=cast(StatuteContext, object()),
                parent_id="2023/127",
                source_formula_occurrence_request=request,
            ),
            sinks,
        )
    assert rows == []


_SOURCE_FORMULA_ALIAS_SINK_NAMES = (
    "compiled_ops_out",
    "lo_ops_out",
    "failed_ops_out",
    "source_pathologies_out",
    "elaboration_observations_out",
    "sparse_slot_bindings_out",
    "sparse_leftovers_out",
    "regex_recognition_coverage_out",
    "commencement_expiry_overrides_out",
    "mutation_events_out",
    "mutation_invariant_reports_out",
    "write_audits_out",
    "write_receipts_out",
    "migration_events_out",
    "temporal_events_out",
    "restructure_plans_out",
    "canonical_op_stages",
    "source_group_binding_results_out",
    "ordinary_candidate_dossiers_out",
    "fi_member_slot_accounts_out",
    "source_witness_projections_out",
    "source_read_results_out",
    "draft_occurrence_scopes_out",
    "draft_target_cue_accounts_out",
    "draft_candidate_accounts_out",
    "draft_closed_label_accounts_out",
    "draft_label_attestation_verifications_out",
    "draft_candidate_population_qualifications_out",
    "draft_candidate_apply_joins_out",
    "draft_repeated_shadows_out",
    "promotion_dossier_projection_results_out",
    "draft_admitted_attempts_out",
    "draft_local_transition_commits_out",
    "draft_main_fold_publications_out",
    "draft_authorization_assessments_out",
    "promotion_apply_occurrences_out",
    "ordinary_apply_subject_crosswalk_rejections_out",
    "promotion_apply_terminal_residuals_out",
    "fi_creation_observations_out",
    "fi_creation_canonical_members_out",
    "member_effect_populations_out",
)


@pytest.mark.parametrize("sink_name", _SOURCE_FORMULA_ALIAS_SINK_NAMES)
def test_resolver_rejects_source_formula_sink_alias_before_seeding(
    sink_name: str,
) -> None:
    request = _request()
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    sinks = ProcessAmendmentSinks(source_formula_occurrence_results_out=rows)
    object.__setattr__(sinks, sink_name, rows)

    with pytest.raises(ValueError, match=FI_SOURCE_FORMULA_SINK_ALIAS):
        resolve_process_amendment_call(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=cast(ReplayState, object()),
                ctx=cast(StatuteContext, object()),
                parent_id="2023/127",
                source_formula_occurrence_request=request,
            ),
            sinks,
        )
    assert rows == []


def test_request_revalidation_rejects_post_construction_nested_tampering() -> None:
    mutations: tuple[Callable[[FinlandSourceFormulaOccurrenceRequest], None], ...] = (
        lambda request: object.__setattr__(
            request, "affecting_work_id", "2026/88"
        ),
        lambda request: object.__setattr__(
            request.source_expression_request, "statute_id", "2026/88"
        ),
        lambda request: object.__setattr__(
            request.source_expression_request,
            "expected_action",
            SourceVerb.KUMOTA,
        ),
        lambda request: object.__setattr__(
            request.source_expression_request,
            "expected_labels",
            (),
        ),
        lambda request: object.__setattr__(
            request.source_expression_request,
            "expected_labels",
            ("3", "3"),
        ),
        lambda request: object.__setattr__(
            request.profile, "source_artifact_id", "2026/88"
        ),
    )
    for mutate in mutations:
        request = _request()
        mutate(request)
        rows: list[FinlandSourceFormulaOccurrenceResult] = []
        with pytest.raises((TypeError, ValueError), match="FI_SOURCE_FORMULA"):
            resolve_process_amendment_call(
                ProcessAmendmentRequest(
                    amendment_id="2026/87",
                    state=cast(ReplayState, object()),
                    ctx=cast(StatuteContext, object()),
                    parent_id="2023/127",
                    source_formula_occurrence_request=request,
                ),
                ProcessAmendmentSinks(
                    source_formula_occurrence_results_out=rows,
                ),
            )
        assert rows == []


def test_result_and_builder_revalidate_post_construction_request_tampering() -> None:
    request = _request()
    object.__setattr__(request.profile, "source_artifact_id", "2026/88")
    with pytest.raises(ValueError, match="FI_SOURCE_FORMULA_REQUEST_INVALID"):
        FinlandSourceFormulaOccurrenceResult(request, _terminal())
    with pytest.raises(ValueError, match="FI_SOURCE_FORMULA_REQUEST_INVALID"):
        build_finland_source_formula_occurrence_result(
            request=request,
            amendment_id="2026/87",
            parent_id="2023/127",
            raw_bytes=None,
            source_witness=None,
            selection=None,
            parser_evidence=None,
            source_expression_population=None,
        )


def test_request_revalidation_rejects_tampered_profile_construction_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    monkeypatch.setattr(
        FinlandSourceFormulaOccurrenceProfile,
        "construction_family",
        "tampered_family",
    )
    with pytest.raises(ValueError, match="construction family"):
        request.matches_route(amendment_id="2026/87", parent_id="2023/127")


def test_cleanup_failure_does_not_mask_upstream_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    rows: list[FinlandSourceFormulaOccurrenceResult] = []

    def fail_process(_call: object) -> object:
        raise RuntimeError("upstream process failure")

    def fail_cleanup(
        _sink: object,
        _request: object,
        *,
        detail: str,
    ) -> None:
        del detail
        raise ValueError("cleanup failure")

    monkeypatch.setattr(
        "lawvm.finland.process_pipeline.process_muutoslaki_resolved",
        fail_process,
    )
    monkeypatch.setattr(
        "lawvm.finland.source_formula_carriage._FinlandSourceFormulaOccurrenceSink.ensure_terminal",
        fail_cleanup,
    )
    with pytest.raises(RuntimeError, match="upstream process failure") as error:
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=cast(ReplayState, object()),
                ctx=cast(StatuteContext, object()),
                parent_id="2023/127",
                source_formula_occurrence_request=request,
            ),
            ProcessAmendmentSinks(
                source_formula_occurrence_results_out=rows,
            ),
        )
    assert any(
        "FI_SOURCE_FORMULA_CLEANUP_FAILURE" in note
        and "cleanup failure" in note
        for note in (error.value.__notes__ or ())
    )
    assert len(rows) == 1


def _real_verified_result() -> FinlandSourceFormulaOccurrenceResult:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI account path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(source_formula_occurrence_results_out=rows),
    )
    assert len(rows) == 1
    assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
    return rows[0]


def test_result_rejects_stale_account_root() -> None:
    result = _real_verified_result()
    account = copy.deepcopy(result.account)
    object.__setattr__(account, "detail", "tampered account detail")
    with pytest.raises(ValueError, match="STALE_ROOT"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)


def test_result_rejects_altered_occurrence_identity() -> None:
    result = _real_verified_result()
    account = copy.deepcopy(result.account)
    assert account.occurrence is not None
    object.__setattr__(account.occurrence, "physical_occurrence_id", "sha256:" + "0" * 64)
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(ValueError, match="OCCURRENCE_ID_MISMATCH"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)


def test_result_rejects_occurrence_profile_mismatch() -> None:
    result = _real_verified_result()
    account = copy.deepcopy(result.account)
    assert account.occurrence is not None
    object.__setattr__(account.occurrence, "construction_family", "tampered_family")
    object.__setattr__(
        account.occurrence,
        "physical_occurrence_id",
        account.occurrence.recompute_physical_occurrence_id(),
    )
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(ValueError, match="PROFILE_MISMATCH"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)


def test_result_rejects_occurrence_source_artifact_mismatch() -> None:
    result = _real_verified_result()
    account = copy.deepcopy(result.account)
    assert account.occurrence is not None
    assert account.occurrence.source_anchor is not None
    object.__setattr__(account.occurrence.source_anchor, "source_artifact_id", "2026/88")
    object.__setattr__(
        account.occurrence,
        "physical_occurrence_id",
        account.occurrence.recompute_physical_occurrence_id(),
    )
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(ValueError, match="SOURCE_ARTIFACT_MISMATCH"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)


def _farchive_available() -> bool:
    configured = os.environ.get("LAWVM_FARCHIVE_DB")
    if configured:
        return Path(configured).exists()
    configured_root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if configured_root:
        return Path(configured_root, "data/finlex.farchive").exists()
    return Path("data/finlex.farchive").exists()


def test_selector_failure_withholds_one_row_without_changing_phase_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI observer path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    def fail_selector(_tree: object) -> object:
        raise RuntimeError("selector observer failed")

    monkeypatch.setattr(
        "lawvm.finland.process_acquisition.get_johtolause_source_selection",
        fail_selector,
    )
    original_ir = copy.deepcopy(context.base_ir)
    baseline = _process_with_request(corpus=corpus, context=context)
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    observed = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(source_formula_occurrence_results_out=rows),
    )

    assert observed == baseline
    assert observed.output.ir == baseline.output.ir
    assert observed.findings() == baseline.findings()
    assert observed.temporal_events == baseline.temporal_events
    assert observed.migration_events == baseline.migration_events
    assert context.base_ir == original_ir
    assert len(rows) == 1
    assert rows[0].request == _request()
    assert rows[0].account.occurrence is None
    assert rows[0].account.coverage.owned == 0
    assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    assert "RuntimeError" in rows[0].account.detail
    assert "selector observer failed" in rows[0].account.detail


def test_builder_failure_fails_loud_and_closes_requested_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()
    failure = RuntimeError("builder observer failed")

    def fail_builder(**_kwargs: object) -> object:
        raise failure

    monkeypatch.setattr(
        "lawvm.finland.source_formula_carriage.build_finland_source_formula_occurrence_result",
        fail_builder,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    with pytest.raises(RuntimeError, match="builder observer failed") as error:
        _process_with_request(
            corpus=corpus, context=context, request=_request(), rows=rows
        )
    assert error.value is failure
    assert len(rows) == 1
    assert rows[0].request == _request()
    assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    assert rows[0].account.occurrence is None
    assert rows[0].account.detail == (
        "source formula occurrence was not produced by the completed process path"
    )


def test_typed_population_owns_residual_decision_over_raw_residual_dict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI observer path")
    import lawvm.finland.process_pipeline as process_pipeline_module

    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    original_parse = cast(
        Callable[..., ClauseParseResult], process_pipeline_module.parse_clause
    )

    def parse_with_raw_residual(*args: object, **kwargs: object) -> ClauseParseResult:
        result = original_parse(*args, **kwargs)
        if result.source_expression_population is not None:
            result.residuals.append({"kind": "raw-only-disagreement"})
        return result

    monkeypatch.setattr(process_pipeline_module, "parse_clause", parse_with_raw_residual)
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(source_formula_occurrence_results_out=rows),
    )
    assert len(rows) == 1
    assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED


@pytest.mark.parametrize("tamper_mode", ("valid_withheld", "stale_root", "nested"))
def test_typed_population_withheld_terminal_blocks_verified_occurrence(
    monkeypatch: pytest.MonkeyPatch,
    tamper_mode: str,
) -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI observer path")
    import lawvm.finland.process_pipeline as process_pipeline_module

    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    original_parse = cast(
        Callable[..., ClauseParseResult], process_pipeline_module.parse_clause
    )

    def parse_with_typed_withheld(*args: object, **kwargs: object) -> ClauseParseResult:
        result = original_parse(*args, **kwargs)
        population = result.source_expression_population
        if population is not None:
            if tamper_mode == "valid_withheld":
                cast(Any, result).source_expression_population = (
                    replace(
                        population,
                        expressions=(),
                        population_status=SourceExpressionPopulationStatus.WITHHELD,
                        terminals=(
                            SourceExpressionTerminal(
                                code=SourceExpressionTerminalCode.PARSER_RESULT_RESIDUAL,
                                detail="typed source-expression residual terminal",
                            ),
                        ),
                        coverage=SourceExpressionCoverage(1, 0, 1, 0, 0),
                    ),
                )
            elif tamper_mode == "stale_root":
                object.__setattr__(
                    population,
                    "observation_root",
                    "sha256:" + "0" * 64,
                )
            else:
                object.__setattr__(
                    population.observed_expressions[0],
                    "chapter_scope",
                    object(),
                )
        return result

    monkeypatch.setattr(
        process_pipeline_module,
        "parse_clause",
        parse_with_typed_withheld,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(source_formula_occurrence_results_out=rows),
    )
    assert len(rows) == 1
    assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH


@pytest.mark.skipif(
    not _farchive_available(),
    reason="data/finlex.farchive not present; skipping real FI carriage path",
)
def test_real_process_path_carries_one_verified_formula_account() -> None:
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    amendment_xml = corpus.read_source("2026/87")
    assert parent_xml is not None
    assert amendment_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)

    baseline_compiled: list[dict[str, object]] = []
    baseline_ops: list[LegalOperation] = []
    baseline_receipts: list[WriteReceipt] = []
    baseline_audits: list[ObservedWriteAudit] = []
    baseline_mutations: list[ApplyMutationEvent] = []
    baseline_temporal: list[TemporalEvent] = []
    baseline_migrations: list[MigrationEvent] = []
    baseline_failed: list[FailedOp] = []
    baseline = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
        ),
        ProcessAmendmentSinks(
            compiled_ops_out=baseline_compiled,
            lo_ops_out=baseline_ops,
            write_receipts_out=baseline_receipts,
            write_audits_out=baseline_audits,
            mutation_events_out=baseline_mutations,
            temporal_events_out=baseline_temporal,
            migration_events_out=baseline_migrations,
            failed_ops_out=baseline_failed,
        ),
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    observed_compiled: list[dict[str, object]] = []
    observed_ops: list[LegalOperation] = []
    observed_receipts: list[WriteReceipt] = []
    observed_audits: list[ObservedWriteAudit] = []
    observed_mutations: list[ApplyMutationEvent] = []
    observed_temporal: list[TemporalEvent] = []
    observed_migrations: list[MigrationEvent] = []
    observed_failed: list[FailedOp] = []
    observed = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(
            compiled_ops_out=observed_compiled,
            lo_ops_out=observed_ops,
            source_formula_occurrence_results_out=rows,
            write_receipts_out=observed_receipts,
            write_audits_out=observed_audits,
            mutation_events_out=observed_mutations,
            temporal_events_out=observed_temporal,
            migration_events_out=observed_migrations,
            failed_ops_out=observed_failed,
        ),
    )

    # Sealed consumer fold conserves final IR root vs ordinary apply; revision
    # counters and selected-family projection lists are not required equal after
    # ResolvedOp deletion on the source-formula route.
    baseline_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=baseline.output.ir
    ).snapshot_root
    observed_root = ImmutableIRStateSnapshot(
        exclusively_owned_root=observed.output.ir
    ).snapshot_root
    assert observed_root == baseline_root
    assert observed.effect_relations == baseline.effect_relations
    assert observed.migration_events == baseline.migration_events
    assert observed_migrations == baseline_migrations
    assert observed_failed == baseline_failed
    assert observed_ops == []
    assert len(rows) == 1
    account = rows[0].account
    assert account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
    assert account.coverage.total == 1
    assert account.coverage.owned == 1
    assert account.coverage.residual == 0
    assert account.occurrence is not None
    assert account.occurrence.source_anchor is not None
    anchor = account.occurrence.source_anchor
    assert (anchor.byte_offset, anchor.byte_len) == (3938, 9)
    quoted = amendment_xml[anchor.byte_offset : anchor.byte_offset + anchor.byte_len]
    assert quoted == b"3 ja 4 " + bytes((0xC2, 0xA7))
    assert anchor.quote_hash == "sha256:" + hashlib.sha256(quoted).hexdigest()
    assert account.source_witness_record_leaf_hash is not None
    assert account.coordinate_observation_root is not None
    assert account.evidence_root == account.recompute_evidence_root()


@pytest.mark.skipif(
    not _farchive_available(),
    reason="data/finlex.farchive not present; skipping real FI member-effect path",
)
def test_member_effect_builder_runs_on_source_formula_route_without_external_sink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verified formula route builds member-effect population without an opt-in sink."""

    import lawvm.finland.amendment_member_effect as member_effect

    calls = 0
    original_builder = member_effect.build_finland_amendment_member_effect_population

    def recording_builder(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        return original_builder(*args, **kwargs)

    monkeypatch.setattr(
        member_effect,
        "build_finland_amendment_member_effect_population",
        recording_builder,
    )
    corpus, context = _parent_context()
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=rows,
    )

    assert len(rows) == 1
    assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
    assert calls == 1

    calls = 0
    _process_with_request(corpus=corpus, context=context)
    assert calls == 1


def _parent_context():
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI process path")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    return corpus, StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)


def _process_with_request(
    *,
    corpus: CorpusStore,
    context: StatuteContext,
    request: FinlandSourceFormulaOccurrenceRequest | None = None,
    rows: list[FinlandSourceFormulaOccurrenceResult] | None = None,
    compiled_ops: list[dict[str, object]] | None = None,
    operations: list[LegalOperation] | None = None,
    receipts: list[WriteReceipt] | None = None,
    audits: list[ObservedWriteAudit] | None = None,
    mutations: list[ApplyMutationEvent] | None = None,
    populations: list[FinlandAmendmentMemberEffectPopulation] | None = None,
):
    sinks = ProcessAmendmentSinks(
        compiled_ops_out=compiled_ops,
        lo_ops_out=operations,
        source_formula_occurrence_results_out=rows,
        write_receipts_out=receipts,
        write_audits_out=audits,
        mutation_events_out=mutations,
        member_effect_populations_out=populations,
    )
    return process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=request,
        ),
        sinks,
    )


def test_source_unavailable_successful_return_closes_seeded_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()
    unavailable = SourceReadResult.unavailable_for(
        request_id="2026/87",
        disposition=SourceReadDisposition.SOURCE_NOT_PRESENT,
        reason="synthetic source missing for carriage terminalization",
        provider_profile_id="lawvm.corpus_store.read_source_staged.v1",
        producer_id="CorpusStore.read_source_staged",
        producer_revision="lawvm.corpus_store.read_source_staged.v1",
    )
    original = corpus.read_source_staged

    def staged(sid: str) -> object:
        if sid == "2026/87":
            return unavailable
        return original(sid)

    monkeypatch.setattr(corpus, "read_source_staged", staged)
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    receipts: list[WriteReceipt] = []
    audits: list[ObservedWriteAudit] = []
    mutations: list[ApplyMutationEvent] = []
    result = _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=rows,
        receipts=receipts,
        audits=audits,
        mutations=mutations,
    )
    assert result.output is not None
    assert len(rows) == 1
    assert rows[0].request == _request()
    assert (
        rows[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    )
    assert "not produced by the completed process path" in rows[0].account.detail
    assert receipts == []
    assert audits == []
    assert mutations == []


def test_key_error_successful_return_closes_seeded_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()

    def staged(_sid: str) -> object:
        raise KeyError("2026/87")

    monkeypatch.setattr(corpus, "read_source_staged", staged)
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    result = _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=rows,
    )
    assert result is not None
    assert len(rows) == 1
    assert (
        rows[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    )
    assert "not produced by the completed process path" in rows[0].account.detail


class _HostileStrError(RuntimeError):
    def __str__(self) -> str:
        raise ValueError("hostile __str__")


class _HostileAddNoteError(RuntimeError):
    def add_note(self, note: str) -> None:
        raise RuntimeError("hostile add_note")


def test_hostile_str_on_cleanup_preserves_upstream_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    rows: list[FinlandSourceFormulaOccurrenceResult] = []

    def fail_process(_call: object) -> object:
        raise RuntimeError("upstream process failure")

    def fail_cleanup(
        _sink: object,
        _request: object,
        *,
        detail: str,
    ) -> None:
        del detail
        raise _HostileStrError("cleanup")

    monkeypatch.setattr(
        "lawvm.finland.process_pipeline.process_muutoslaki_resolved",
        fail_process,
    )
    monkeypatch.setattr(
        "lawvm.finland.source_formula_carriage._FinlandSourceFormulaOccurrenceSink.ensure_terminal",
        fail_cleanup,
    )
    with pytest.raises(RuntimeError, match="upstream process failure") as error:
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=cast(ReplayState, object()),
                ctx=cast(StatuteContext, object()),
                parent_id="2023/127",
                source_formula_occurrence_request=request,
            ),
            ProcessAmendmentSinks(source_formula_occurrence_results_out=rows),
        )
    notes = error.value.__notes__ or ()
    assert any("FI_SOURCE_FORMULA_CLEANUP_FAILURE" in note for note in notes)
    assert any("_HostileStrError" in note for note in notes)
    assert not any("hostile __str__" in note for note in notes)


def test_hostile_add_note_cannot_replace_upstream_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    rows: list[FinlandSourceFormulaOccurrenceResult] = []

    def fail_process(_call: object) -> object:
        raise _HostileAddNoteError("upstream process failure")

    def fail_cleanup(
        _sink: object,
        _request: object,
        *,
        detail: str,
    ) -> None:
        del detail
        raise ValueError("cleanup failure")

    monkeypatch.setattr(
        "lawvm.finland.process_pipeline.process_muutoslaki_resolved",
        fail_process,
    )
    monkeypatch.setattr(
        "lawvm.finland.source_formula_carriage._FinlandSourceFormulaOccurrenceSink.ensure_terminal",
        fail_cleanup,
    )
    with pytest.raises(_HostileAddNoteError, match="upstream process failure"):
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=cast(ReplayState, object()),
                ctx=cast(StatuteContext, object()),
                parent_id="2023/127",
                source_formula_occurrence_request=request,
            ),
            ProcessAmendmentSinks(source_formula_occurrence_results_out=rows),
        )
    assert len(rows) == 1


def test_hostile_str_selector_withholds_without_escaping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()

    def fail_selector(_xml_bytes: object) -> object:
        raise _HostileStrError("selector")

    monkeypatch.setattr(
        "lawvm.finland.process_acquisition.get_johtolause_source_selection",
        fail_selector,
    )
    original_ir = copy.deepcopy(context.base_ir)
    baseline = _process_with_request(corpus=corpus, context=context)
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    observed = _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=rows,
    )
    assert observed == baseline
    assert observed.output.ir == baseline.output.ir
    assert observed.findings() == baseline.findings()
    assert observed.temporal_events == baseline.temporal_events
    assert observed.migration_events == baseline.migration_events
    assert context.base_ir == original_ir
    assert len(rows) == 1
    assert rows[0].request == _request()
    assert rows[0].account.occurrence is None
    assert rows[0].account.coverage.owned == 0
    assert (
        rows[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    )
    assert "_HostileStrError" in rows[0].account.detail
    assert "hostile __str__" not in rows[0].account.detail


def test_bounded_exception_helper_uses_type_only_fallback() -> None:
    exception_type, message = bounded_exception_type_and_message(_HostileStrError())
    assert exception_type == "_HostileStrError"
    assert message == ""


class _HostileKeyboardStr(RuntimeError):
    def __str__(self) -> str:
        raise KeyboardInterrupt("hostile keyboard str")


class _HostileSystemExitNote(RuntimeError):
    def add_note(self, note: str) -> None:
        raise SystemExit("hostile system-exit add_note")


def test_hostile_baseexception_str_cannot_replace_upstream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    rows: list[FinlandSourceFormulaOccurrenceResult] = []

    def fail_process(_call: object) -> object:
        raise RuntimeError("upstream process failure")

    def fail_cleanup(
        _sink: object,
        _request: object,
        *,
        detail: str,
    ) -> None:
        del detail
        raise _HostileKeyboardStr("cleanup")

    monkeypatch.setattr(
        "lawvm.finland.process_pipeline.process_muutoslaki_resolved",
        fail_process,
    )
    monkeypatch.setattr(
        "lawvm.finland.source_formula_carriage._FinlandSourceFormulaOccurrenceSink.ensure_terminal",
        fail_cleanup,
    )
    with pytest.raises(RuntimeError, match="upstream process failure") as error:
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=cast(ReplayState, object()),
                ctx=cast(StatuteContext, object()),
                parent_id="2023/127",
                source_formula_occurrence_request=request,
            ),
            ProcessAmendmentSinks(source_formula_occurrence_results_out=rows),
        )
    assert error.value is not None
    assert type(error.value) is RuntimeError


def test_hostile_baseexception_add_note_cannot_replace_upstream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _request()
    rows: list[FinlandSourceFormulaOccurrenceResult] = []

    def fail_process(_call: object) -> object:
        raise _HostileSystemExitNote("upstream process failure")

    def fail_cleanup(
        _sink: object,
        _request: object,
        *,
        detail: str,
    ) -> None:
        del detail
        raise ValueError("cleanup failure")

    monkeypatch.setattr(
        "lawvm.finland.process_pipeline.process_muutoslaki_resolved",
        fail_process,
    )
    monkeypatch.setattr(
        "lawvm.finland.source_formula_carriage._FinlandSourceFormulaOccurrenceSink.ensure_terminal",
        fail_cleanup,
    )
    with pytest.raises(_HostileSystemExitNote, match="upstream process failure"):
        process_muutoslaki(
            ProcessAmendmentRequest(
                amendment_id="2026/87",
                state=cast(ReplayState, object()),
                ctx=cast(StatuteContext, object()),
                parent_id="2023/127",
                source_formula_occurrence_request=request,
            ),
            ProcessAmendmentSinks(source_formula_occurrence_results_out=rows),
        )


def test_mutate_then_raise_selector_leaves_observer_off_phase_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()
    original_ir = copy.deepcopy(context.base_ir)

    def mutate_then_raise(tree: Any) -> object:
        for element in tree.iter():
            if element.text:
                element.text = "MUTATED-SELECTOR-TREE"
            if element.tail:
                element.tail = "MUTATED-SELECTOR-TREE"
        raise RuntimeError("mutate-then-raise selector")

    monkeypatch.setattr(
        "lawvm.finland.metadata.get_johtolause_source_selection_from_tree",
        mutate_then_raise,
    )
    baseline = _process_with_request(corpus=corpus, context=context)
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    observed = _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=rows,
    )
    assert observed == baseline
    assert observed.output.ir == baseline.output.ir
    assert observed.findings() == baseline.findings()
    assert observed.temporal_events == baseline.temporal_events
    assert observed.migration_events == baseline.migration_events
    assert context.base_ir == original_ir
    assert "MUTATED-SELECTOR-TREE" not in repr(observed.output.ir)
    assert len(rows) == 1
    assert rows[0].request == _request()
    assert rows[0].account.occurrence is None
    assert rows[0].account.coverage.owned == 0
    assert "mutate-then-raise selector" in rows[0].account.detail
    assert (
        rows[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    )


def test_wrong_carrier_builder_fails_loud_and_closes_requested_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()

    def wrong_carrier(**_kwargs: object) -> object:
        return object()

    monkeypatch.setattr(
        "lawvm.finland.source_formula_carriage.build_finland_source_formula_occurrence_result",
        wrong_carrier,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    with pytest.raises(TypeError) as error:
        _process_with_request(
            corpus=corpus, context=context, request=_request(), rows=rows
        )
    assert str(error.value) == (
        "checked-subject formula builder must return exactly "
        "FinlandSourceFormulaOccurrenceResult"
    )
    assert len(rows) == 1
    assert rows[0].request == _request()
    assert rows[0].account.occurrence is None
    assert rows[0].account.detail == (
        "source formula occurrence was not produced by the completed process path"
    )
    assert (
        rows[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    )


def test_success_path_cleanup_failure_does_not_drop_phase_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()

    def fail_complete(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("success-path cleanup")

    monkeypatch.setattr(
        "lawvm.finland.process_pipeline.complete_finland_source_formula_occurrence_slot",
        fail_complete,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    result = _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=rows,
    )
    assert result.output is not None
    assert result.output.ir is not None
    from lawvm.finland.process_result_builder import FinlandProcessPhaseResult
    assert type(result) is FinlandProcessPhaseResult
    assert len(result.source_formula_construction_accounts) == 1
    assert result.source_formula_construction_accounts[0] is rows[0].account
    cleanup_findings = [
        finding
        for finding in result.findings()
        if finding.detail.get("rule_id") == "FI_SOURCE_FORMULA_CLEANUP_FAILURE"
    ]
    assert len(cleanup_findings) == 1
    assert cleanup_findings[0].detail["exception_type"] == "RuntimeError"
    assert cleanup_findings[0].detail["replay_authorized"] is False


def test_process_path_route_mismatch_is_profile_invalid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()
    calls = {"selector": 0, "builder": 0}
    original_selector = __import__(
        "lawvm.finland.metadata",
        fromlist=["get_johtolause_source_selection"],
    ).get_johtolause_source_selection

    def spy_selector(xml_bytes: bytes) -> object:
        calls["selector"] += 1
        return original_selector(xml_bytes)

    def spy_builder(**kwargs: Any) -> object:
        calls["builder"] += 1
        raise AssertionError("builder must not run on a route mismatch")

    monkeypatch.setattr(
        "lawvm.finland.process_acquisition.get_johtolause_source_selection",
        spy_selector,
    )
    monkeypatch.setattr(
        "lawvm.finland.source_formula_carriage.build_finland_source_formula_occurrence",
        spy_builder,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    receipts: list[WriteReceipt] = []
    audits: list[ObservedWriteAudit] = []
    mutations: list[ApplyMutationEvent] = []
    result = process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="1999/1",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_request(),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=rows,
            write_receipts_out=receipts,
            write_audits_out=audits,
            mutation_events_out=mutations,
        ),
    )
    assert result.output is not None
    assert len(rows) == 1
    assert (
        rows[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_PROFILE_INVALID
    )
    # Process receiving owns one request-independent structural selection;
    # the mismatched optional request still cannot enter its formula builder.
    assert calls == {"selector": 1, "builder": 0}
    assert receipts == []
    assert audits == []
    assert mutations == []


def test_forged_verified_builder_result_fails_loud_and_closes_requested_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()
    forged_account = _terminal()
    object.__setattr__(
        forged_account,
        "disposition",
        FinlandPhysicalOccurrenceDisposition.VERIFIED,
    )
    object.__setattr__(
        forged_account,
        "coverage",
        FinlandSourceCoordinateCoverage(1, 1, 0),
    )
    object.__setattr__(
        forged_account,
        "evidence_root",
        forged_account.recompute_evidence_root(),
    )
    forged = FinlandSourceFormulaOccurrenceResult(_request(), _terminal())
    object.__setattr__(forged, "account", forged_account)

    def return_forged(**_kwargs: object) -> object:
        return forged

    monkeypatch.setattr(
        "lawvm.finland.source_formula_carriage.build_finland_source_formula_occurrence_result",
        return_forged,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    with pytest.raises(
        FinlandSourceFormulaAccountInvalid,
        match="verified formula account must own its physical occurrence",
    ):
        _process_with_request(
            corpus=corpus, context=context, request=_request(), rows=rows
        )
    assert len(rows) == 1
    assert rows[0].request == _request()
    assert rows[0].account.occurrence is None
    assert rows[0].account.detail == (
        "source formula occurrence was not produced by the completed process path"
    )
    assert (
        rows[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    )


def test_wrong_projection_builder_fails_loud_and_closes_requested_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()

    def wrong_projection(**_kwargs: object) -> object:
        return type("WrongProjection", (), {"account": "not-an-account"})()

    monkeypatch.setattr(
        "lawvm.finland.source_formula_carriage.build_finland_source_formula_occurrence_result",
        wrong_projection,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    with pytest.raises(TypeError) as error:
        _process_with_request(
            corpus=corpus, context=context, request=_request(), rows=rows
        )
    assert str(error.value) == (
        "checked-subject formula builder must return exactly "
        "FinlandSourceFormulaOccurrenceResult"
    )
    assert len(rows) == 1
    assert rows[0].request == _request()
    assert rows[0].account.occurrence is None
    assert rows[0].account.detail == (
        "source formula occurrence was not produced by the completed process path"
    )
    assert (
        rows[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    )


def test_result_rejects_rerooted_verified_account_without_occurrence() -> None:
    account = _terminal()
    object.__setattr__(
        account,
        "disposition",
        FinlandPhysicalOccurrenceDisposition.VERIFIED,
    )
    object.__setattr__(account, "coverage", FinlandSourceCoordinateCoverage(1, 1, 0))
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="physical occurrence"):
        FinlandSourceFormulaOccurrenceResult(_request(), account)


def test_result_rejects_terminal_with_positive_coverage() -> None:
    account = _terminal()
    object.__setattr__(account, "coverage", FinlandSourceCoordinateCoverage(1, 1, 0))
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="residual unit"):
        FinlandSourceFormulaOccurrenceResult(_request(), account)


def test_result_rejects_invalid_anchor() -> None:
    result = _real_verified_result()
    account = copy.deepcopy(result.account)
    assert account.occurrence is not None
    assert account.occurrence.source_anchor is not None
    object.__setattr__(account.occurrence.source_anchor, "byte_offset", -1)
    object.__setattr__(
        account.occurrence,
        "physical_occurrence_id",
        account.occurrence.recompute_physical_occurrence_id(),
    )
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(FinlandSourceFormulaInvalidAnchor, match="INVALID_ANCHOR"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)


def test_result_rejects_malformed_detail_and_hash() -> None:
    result = _real_verified_result()
    account = copy.deepcopy(result.account)
    object.__setattr__(account, "detail", "")
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="detail"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)

    account = copy.deepcopy(result.account)
    object.__setattr__(account, "detail", "x" * 401)
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="detail"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)

    account = copy.deepcopy(result.account)
    object.__setattr__(account, "evidence_root", "not-a-hash")
    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="evidence_root"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)

    account = copy.deepcopy(result.account)
    object.__setattr__(
        account,
        "source_witness_record_leaf_hash",
        "sha256:" + ("g" * 64),
    )
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="source_witness"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)


def test_result_rejects_nested_occurrence_tampering() -> None:
    result = _real_verified_result()
    account = copy.deepcopy(result.account)
    assert account.occurrence is not None
    assert account.occurrence.source_anchor is not None
    object.__setattr__(
        account.occurrence.source_anchor,
        "quote_hash",
        "sha256:" + ("z" * 64),
    )
    object.__setattr__(
        account.occurrence,
        "physical_occurrence_id",
        account.occurrence.recompute_physical_occurrence_id(),
    )
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(FinlandSourceFormulaInvalidAnchor, match="INVALID_ANCHOR"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)

    account = copy.deepcopy(result.account)
    assert account.occurrence is not None
    assert account.occurrence.source_anchor is not None
    object.__setattr__(account.occurrence.source_anchor, "byte_len", 0)
    object.__setattr__(
        account.occurrence,
        "physical_occurrence_id",
        account.occurrence.recompute_physical_occurrence_id(),
    )
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(FinlandSourceFormulaInvalidAnchor, match="INVALID_ANCHOR"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)


def test_result_rejects_rerooted_well_formed_evidence_ref_mismatch() -> None:
    result = _real_verified_result()
    other_hash = "sha256:" + ("ab" * 32)
    account = copy.deepcopy(result.account)
    object.__setattr__(account, "source_witness_record_leaf_hash", other_hash)
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="witness leaf"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)

    account = copy.deepcopy(result.account)
    object.__setattr__(account, "coordinate_observation_root", other_hash)
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="coordinate root"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)

    account = copy.deepcopy(result.account)
    assert account.occurrence is not None
    object.__setattr__(
        account.occurrence,
        "source_evidence_refs",
        (other_hash, other_hash),
    )
    object.__setattr__(
        account.occurrence,
        "physical_occurrence_id",
        account.occurrence.recompute_physical_occurrence_id(),
    )
    object.__setattr__(account, "evidence_root", account.recompute_evidence_root())
    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="evidence ref"):
        FinlandSourceFormulaOccurrenceResult(result.request, account)


def test_default_route_does_not_pass_source_expression_request_to_parser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Requested process parse stays request-independent (no profile forwarding)."""

    corpus, context = _parent_context()
    import lawvm.finland.process_pipeline as process_pipeline_module

    original = process_pipeline_module.parse_clause

    def spy(text: str, **kwargs: Any) -> object:
        assert "source_expression_request" not in kwargs
        return original(text, **kwargs)

    monkeypatch.setattr(process_pipeline_module, "parse_clause", spy)
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    observed = _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=rows,
    )
    assert observed is not None
    assert len(rows) == 1
    assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED


def test_default_route_obtains_selection_and_checked_formula_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Request-free process selects source and builds checked formula evidence."""

    corpus, context = _parent_context()
    calls = {"selector": 0, "builder": 0}
    original_selector = __import__(
        "lawvm.finland.metadata",
        fromlist=["get_johtolause_source_selection"],
    ).get_johtolause_source_selection
    original_builder = build_finland_source_formula_occurrence

    def spy_selector(xml_bytes: bytes) -> object:
        calls["selector"] += 1
        return original_selector(xml_bytes)

    def spy_builder(**kwargs: Any) -> object:
        calls["builder"] += 1
        return original_builder(**kwargs)

    monkeypatch.setattr(
        "lawvm.finland.process_acquisition.get_johtolause_source_selection",
        spy_selector,
    )
    monkeypatch.setattr(
        "lawvm.finland.source_formula_carriage.build_finland_source_formula_occurrence",
        spy_builder,
    )
    observed = _process_with_request(corpus=corpus, context=context)
    assert observed is not None
    assert calls == {"selector": 1, "builder": 1}


def test_production_path_calls_the_existing_formula_builder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()
    from lawvm.finland.source_revision_physical_occurrence import (
        build_finland_source_formula_occurrence as producer_builder,
    )
    import lawvm.finland.source_formula_carriage as carriage
    import lawvm.finland.process_pipeline as process_pipeline_module

    assert carriage.build_finland_source_formula_occurrence is producer_builder
    calls: list[object] = []

    def spy(**kwargs: Any) -> object:
        calls.append(kwargs)
        return producer_builder(**kwargs)

    monkeypatch.setattr(
        carriage,
        "build_finland_source_formula_occurrence",
        spy,
    )
    monkeypatch.setattr(
        process_pipeline_module,
        "build_finland_source_formula_occurrence",
        spy,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=rows,
    )
    # Standalone physical builder may run for checked-subject construction and
    # the original-input revalidation; do not claim a single invocation.
    assert len(calls) >= 1
    assert len(rows) == 1
    assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED


def test_production_path_calls_checked_subject_member_helper_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()
    import lawvm.finland.process_pipeline as process_pipeline_module

    real_helper = (
        process_pipeline_module._route_checked_subject_member_effect_compile_inputs
    )
    calls: list[dict[str, Any]] = []

    def spy(**kwargs: Any) -> object:
        calls.append(dict(kwargs))
        return real_helper(**kwargs)

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        spy,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=rows,
    )
    assert len(calls) == 1
    assert len(rows) == 1
    assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED


def test_process_route_cannot_call_deleted_direct_formula_constructors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()
    import inspect
    import lawvm.finland.process_pipeline as process_pipeline_module
    import lawvm.finland.source_formula_carriage as carriage

    route_source = inspect.getsource(process_pipeline_module.process_muutoslaki_resolved)
    assert "observe_finland_source_formula_occurrence_into_sink" not in route_source
    assert "member_effect_compile_inputs_from_formula_products" not in route_source
    assert "_route_checked_subject_member_effect_compile_inputs" in route_source
    assert "observe_finland_source_formula_occurrence_into_sink" not in (
        process_pipeline_module.__dict__
    )
    kwdefaults = (
        process_pipeline_module
        ._route_checked_subject_member_effect_compile_inputs_impl
        .__kwdefaults__
    )
    assert kwdefaults is not None
    assert (
        kwdefaults["_compile_inputs"]
        is process_pipeline_module._member_effect_compile_inputs_from_checked_subject
    )

    def forbidden_observe(**_kwargs: Any) -> Never:
        raise AssertionError("deleted direct formula observer must stay unreachable")
    monkeypatch.setattr(
        carriage,
        "observe_finland_source_formula_occurrence_into_sink",
        forbidden_observe,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=rows,
    )
    assert len(rows) == 1
    assert rows[0].account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED


def test_request_free_process_invokes_source_owned_checked_member_helper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()
    import lawvm.finland.process_pipeline as process_pipeline_module

    calls: list[dict[str, Any]] = []
    real_helper = process_pipeline_module._route_checked_subject_member_effect_compile_inputs

    def recording_helper(**kwargs: Any) -> Any:
        calls.append(dict(kwargs))
        return real_helper(**kwargs)

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        recording_helper,
    )
    baseline = _process_with_request(corpus=corpus, context=context)
    observed = _process_with_request(corpus=corpus, context=context)
    assert len(calls) == 2
    assert [call["selected_terminal"].subject.profile.target_labels for call in calls] == [
        ("3", "4"), ("3", "4"),
    ]
    assert observed == baseline
    assert observed.output is not None


def test_opted_in_carriage_is_repeatable() -> None:
    corpus, context = _parent_context()
    first_rows: list[FinlandSourceFormulaOccurrenceResult] = []
    second_rows: list[FinlandSourceFormulaOccurrenceResult] = []
    first = _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=first_rows,
    )
    second = _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=second_rows,
    )
    assert first == second
    assert first_rows == second_rows
    assert first_rows[0].account.evidence_root == second_rows[0].account.evidence_root
    assert first_rows[0].account.evidence_root == first_rows[0].account.recompute_evidence_root()


def test_opted_in_account_does_not_retain_parser_trees() -> None:
    result = _real_verified_result()
    account = result.account
    assert account.occurrence is not None
    payload = account.to_canonical_dict()
    serialized = repr(payload) + repr(account) + repr(result.request)
    assert "lxml" not in serialized
    assert "_Element" not in serialized
    assert "etree" not in serialized
    assert not hasattr(account, "raw_bytes")
    assert not hasattr(account.occurrence, "raw_bytes")
    assert not hasattr(account, "source_tree")
    assert type(account.occurrence.source_anchor).__name__ == "SourceAnchor"


def test_hash_seed_does_not_change_formula_account_root() -> None:
    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping real FI hash-seed path")
    script = r"""
import copy
import os
from lawvm.finland.corpus import get_corpus
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.source_formula_carriage import FinlandSourceFormulaOccurrenceRequest
from lawvm.finland.statute import ReplayState, StatuteContext
corpus = get_corpus()
parent_xml = corpus.read_source("2023/127")
context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
rows = []
process_muutoslaki(
    ProcessAmendmentRequest(
        amendment_id="2026/87",
        state=ReplayState(ir=copy.deepcopy(context.base_ir)),
        ctx=context,
        replay_mode="legal_pit",
        parent_id="2023/127",
        corpus=corpus,
        source_formula_occurrence_request=FinlandSourceFormulaOccurrenceRequest.exact_2026_87_to_2023_127(),
    ),
    ProcessAmendmentSinks(source_formula_occurrence_results_out=rows),
)
print("ROOT", rows[0].account.evidence_root)
"""
    roots: list[str] = []
    for seed in ("0", "1"):
        env = dict(os.environ)
        env["PYTHONHASHSEED"] = seed
        env["LAWVM_CANONICAL_DATA_ROOT"] = os.environ.get(
            "LAWVM_CANONICAL_DATA_ROOT",
            str(Path(__file__).resolve().parents[1]),
        )
        process = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(Path(__file__).resolve().parents[1]),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert process.returncode == 0, process.stderr
        printed = [line for line in process.stdout.splitlines() if line.startswith("ROOT ")]
        assert len(printed) == 1, process.stdout
        roots.append(printed[0].split(" ", 1)[1])
    assert roots[0] == roots[1]
    assert roots[0].startswith("sha256:")


def test_checked_subject_coherent_reroot_does_not_excuse_foreign_parse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    second = capture_checked_subject_products(
        monkeypatch, "2026/100", "2024/716", ("1",)
    )
    # Coherent second-pair agreements remain valid alone, but cannot authorize
    # the first pair's original acquisition/parse products.
    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="correspond|join"):
        _source_formula_result_from_checked_subject(
            amendment_id=first.amendment_id,
            parent_id=first.parent_id,
            acquisition=first.acquisition,
            parse_result=first.parse_result,
            receiving_agreement=second.receiving_agreement,
            eligibility_agreement=second.eligibility_agreement,
            selected_terminal=second.selected_terminal,
        )


def test_checked_subject_foreign_expression_terminal_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    second = capture_checked_subject_products(
        monkeypatch, "2026/100", "2024/716", ("1",)
    )
    with pytest.raises(
        FinlandSourceFormulaAccountInvalid,
        match="membership|join|correspond",
    ):
        _source_formula_result_from_checked_subject(
            amendment_id=first.amendment_id,
            parent_id=first.parent_id,
            acquisition=first.acquisition,
            parse_result=first.parse_result,
            receiving_agreement=first.receiving_agreement,
            eligibility_agreement=first.eligibility_agreement,
            selected_terminal=second.selected_terminal,
        )


def test_checked_subject_authored_receiving_agreement_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    authored = FinlandParserDenominatorReceivingAgreement(
        relation=dataclasses.replace(
            capture.receiving_agreement.relation,
            affecting_work_id="authored-affecting/1",
            affected_work_id="authored-affected/1",
        )
    )
    assert type(authored) is FinlandParserDenominatorReceivingAgreement
    with pytest.raises(FinlandSourceFormulaAccountInvalid, match="correspond"):
        _source_formula_result_from_checked_subject(
            amendment_id=capture.amendment_id,
            parent_id=capture.parent_id,
            acquisition=capture.acquisition,
            parse_result=capture.parse_result,
            receiving_agreement=authored,
            eligibility_agreement=capture.eligibility_agreement,
            selected_terminal=capture.selected_terminal,
        )


def test_checked_subject_population_swap_keeps_control_products_valid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    second = capture_checked_subject_products(
        monkeypatch, "2026/100", "2024/716", ("1",)
    )
    swapped = dataclasses.replace(
        first.parse_result,
        source_expression_population=second.parse_result.source_expression_population,
    )
    formula = _source_formula_result_from_checked_subject(
        amendment_id=first.amendment_id,
        parent_id=first.parent_id,
        acquisition=first.acquisition,
        parse_result=swapped,
        receiving_agreement=first.receiving_agreement,
        eligibility_agreement=first.eligibility_agreement,
        selected_terminal=first.selected_terminal,
    )
    assert formula.account.disposition is (
        FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
    )
    control = _source_formula_result_from_checked_subject(
        amendment_id=first.amendment_id,
        parent_id=first.parent_id,
        acquisition=first.acquisition,
        parse_result=first.parse_result,
        receiving_agreement=first.receiving_agreement,
        eligibility_agreement=first.eligibility_agreement,
        selected_terminal=first.selected_terminal,
    )
    assert control.account.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED


def test_checked_subject_missing_selection_is_formula_account_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    from lawvm.finland.parser_denominator_receiving import (
        FinlandParserDenominatorSelectionUnavailable,
    )

    acquisition = dataclasses.replace(
        capture.acquisition,
        operative_clause_selection=(
            FinlandParserDenominatorSelectionUnavailable.from_diagnostic(
                exception_type="RuntimeError",
                detail="synthetic selection absence for checked-subject negative",
            )
        ),
    )
    # Missing selection facts needed to re-establish receiving must error, not
    # manufacture a request-bearing positive.
    with pytest.raises(
        FinlandSourceFormulaAccountInvalid,
        match="receiving|correspond|recheck",
    ):
        _source_formula_result_from_checked_subject(
            amendment_id=capture.amendment_id,
            parent_id=capture.parent_id,
            acquisition=acquisition,
            parse_result=capture.parse_result,
            receiving_agreement=capture.receiving_agreement,
            eligibility_agreement=capture.eligibility_agreement,
            selected_terminal=capture.selected_terminal,
        )


def test_checked_subject_missing_evidence_is_receiving_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    parse_without_evidence = dataclasses.replace(
        capture.parse_result,
        parser_evidence=None,
    )
    # Missing parser evidence must fail the receiving boundary, not an
    # unreachable later formula disposition.
    with pytest.raises(
        FinlandSourceFormulaAccountInvalid,
        match="receiving|correspond|recheck",
    ):
        _source_formula_result_from_checked_subject(
            amendment_id=capture.amendment_id,
            parent_id=capture.parent_id,
            acquisition=capture.acquisition,
            parse_result=parse_without_evidence,
            receiving_agreement=capture.receiving_agreement,
            eligibility_agreement=capture.eligibility_agreement,
            selected_terminal=capture.selected_terminal,
        )


def test_hostile_checked_helper_foreign_positive_refuses_before_member_compilation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()
    import lawvm.finland.process_pipeline as process_pipeline_module
    from lawvm.finland.amendment_member_effect import (
        FinlandMemberEffectCompileInputs,
        _member_effect_compile_inputs_from_checked_subject,
    )

    foreign = capture_checked_subject_products(
        monkeypatch, "2026/100", "2024/716", ("1",)
    )
    foreign_inputs = _member_effect_compile_inputs_from_checked_subject(
        amendment_id=foreign.amendment_id,
        parent_id=foreign.parent_id,
        acquisition=foreign.acquisition,
        parse_result=foreign.parse_result,
        receiving_agreement=foreign.receiving_agreement,
        eligibility_agreement=foreign.eligibility_agreement,
        selected_terminal=foreign.selected_terminal,
    )
    assert (
        foreign_inputs.formula_account.disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    assert type(foreign_inputs) is FinlandMemberEffectCompileInputs

    helper_calls = {"count": 0}

    def hostile_foreign(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        helper_calls["count"] += 1
        original_population = kwargs["parse_result"].source_expression_population
        return FinlandMemberEffectCompileInputs(
            request=foreign_inputs.request,
            formula_account=foreign_inputs.formula_account,
            source_expression_population=original_population,
            coordinate_observation=foreign_inputs.coordinate_observation,
        )

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        hostile_foreign,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    populations: list[FinlandAmendmentMemberEffectPopulation] = []
    _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=rows,
        populations=populations,
    )
    assert helper_calls["count"] == 1
    assert len(rows) == 1
    assert rows[0].request == _request()
    assert (
        rows[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
    )
    assert "does not match the producer-owned eligible subject" in rows[0].account.detail
    assert populations == []


def test_hostile_checked_helper_stale_account_fails_before_member_compilation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()
    import lawvm.finland.process_pipeline as process_pipeline_module
    from lawvm.finland.amendment_member_effect import (
        FinlandMemberEffectCompileInputs,
        _member_effect_compile_inputs_from_checked_subject,
    )

    capture = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    positive = _member_effect_compile_inputs_from_checked_subject(
        amendment_id=capture.amendment_id,
        parent_id=capture.parent_id,
        acquisition=capture.acquisition,
        parse_result=capture.parse_result,
        receiving_agreement=capture.receiving_agreement,
        eligibility_agreement=capture.eligibility_agreement,
        selected_terminal=capture.selected_terminal,
    )
    assert (
        positive.formula_account.disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    stale_account = copy.deepcopy(positive.formula_account)
    object.__setattr__(stale_account, "evidence_root", "sha256:" + "0" * 64)

    def hostile_stale(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        original_population = kwargs["parse_result"].source_expression_population
        return FinlandMemberEffectCompileInputs(
            request=positive.request,
            formula_account=stale_account,
            source_expression_population=original_population,
            coordinate_observation=positive.coordinate_observation,
        )

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        hostile_stale,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    populations: list[FinlandAmendmentMemberEffectPopulation] = []
    with pytest.raises(
        FinlandSourceFormulaAccountStaleRoot,
        match="FI_SOURCE_FORMULA_ACCOUNT_STALE_ROOT",
    ):
        _process_with_request(
            corpus=corpus,
            context=context,
            request=_request(),
            rows=rows,
            populations=populations,
        )
    assert len(rows) == 1
    assert rows[0].request == _request()
    assert (
        rows[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    )
    assert rows[0].account.occurrence is None
    assert rows[0].account.detail == (
        "source formula occurrence was not produced by the completed process path"
    )
    assert populations == []


def test_hostile_checked_helper_population_substitution_fails_loud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus, context = _parent_context()
    import lawvm.finland.process_pipeline as process_pipeline_module
    from lawvm.finland.amendment_member_effect import (
        FinlandMemberEffectCompileInputs,
        _member_effect_compile_inputs_from_checked_subject,
    )

    first = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    second = capture_checked_subject_products(
        monkeypatch, "2026/100", "2024/716", ("1",)
    )
    positive = _member_effect_compile_inputs_from_checked_subject(
        amendment_id=first.amendment_id,
        parent_id=first.parent_id,
        acquisition=first.acquisition,
        parse_result=first.parse_result,
        receiving_agreement=first.receiving_agreement,
        eligibility_agreement=first.eligibility_agreement,
        selected_terminal=first.selected_terminal,
    )
    substituted = FinlandMemberEffectCompileInputs(
        request=positive.request,
        formula_account=positive.formula_account,
        source_expression_population=(
            second.parse_result.source_expression_population
        ),
        coordinate_observation=positive.coordinate_observation,
    )

    def hostile_population(**_kwargs: Any) -> FinlandMemberEffectCompileInputs:
        return substituted

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        hostile_population,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    populations: list[FinlandAmendmentMemberEffectPopulation] = []
    with pytest.raises(TypeError, match="original source_expression_population identity"):
        _process_with_request(
            corpus=corpus,
            context=context,
            request=_request(),
            rows=rows,
            populations=populations,
        )
    assert len(rows) == 1
    assert rows[0].request == _request()
    assert (
        rows[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD
    )
    assert rows[0].account.occurrence is None
    assert rows[0].account.detail == (
        "source formula occurrence was not produced by the completed process path"
    )
    assert populations == []


def test_hostile_same_request_foreign_revision_blocked_by_original_input_rebuild(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Same-request foreign account/coordinate with original population hits rebuild."""

    corpus, context = _parent_context()
    import lawvm.finland.process_pipeline as process_pipeline_module
    from lawvm.finland.amendment_member_effect import (
        FinlandMemberEffectCompileInputs,
        _member_effect_compile_inputs_from_checked_subject,
    )
    from lawvm.finland.source_coordinate_provenance import (
        FinlandSourceCoordinateObservation,
        FinlandSourceCoordinateStatus,
        build_finland_source_coordinate_provenance,
    )
    from lawvm.finland.johtolause.api import ClauseParserEvidenceTape
    from lawvm.finland.johtolause.source_expression_population import (
        SourceExpressionPopulation,
    )
    from lawvm.finland.metadata import FinlandOperativeClauseSelection

    current = capture_checked_subject_products(
        monkeypatch, "2026/87", "2023/127", ("3", "4")
    )
    current_positive = _member_effect_compile_inputs_from_checked_subject(
        amendment_id=current.amendment_id,
        parent_id=current.parent_id,
        acquisition=current.acquisition,
        parse_result=current.parse_result,
        receiving_agreement=current.receiving_agreement,
        eligibility_agreement=current.eligibility_agreement,
        selected_terminal=current.selected_terminal,
    )
    assert (
        current_positive.formula_account.disposition
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )
    validate_finland_source_formula_occurrence_account(
        current_positive.formula_account,
        request=current_positive.request,
    )
    from tests.test_fi_source_coordinate_provenance import _witness

    original_bytes = current.acquisition.source_model.source_bytes
    selection = current.acquisition.operative_clause_selection
    parser_evidence = current.parse_result.parser_evidence
    assert type(original_bytes) is bytes
    assert type(selection) is FinlandOperativeClauseSelection
    assert type(parser_evidence) is ClauseParserEvidenceTape
    # An XML comment after the document element creates a distinct synthetic
    # raw-byte revision while preserving the selected formula's byte span.
    foreign_bytes = original_bytes + b"\n<!-- inert synthetic revision -->\n"
    foreign_witness = _witness(
        foreign_bytes,
        statute_id=current_positive.request.profile.source_artifact_id,
    )
    current_coordinate = current_positive.coordinate_observation
    assert type(current_coordinate) is FinlandSourceCoordinateObservation

    def hostile_foreign_revision(**kwargs: Any) -> FinlandMemberEffectCompileInputs:
        original_population = kwargs["parse_result"].source_expression_population
        assert type(original_population) is SourceExpressionPopulation
        # Same-request/same-work/labels foreign-revision evidence built with
        # existing witness, coordinate, and formula owners, retaining the
        # original live population identity.
        foreign_coordinate = build_finland_source_coordinate_provenance(
            raw_bytes=foreign_bytes,
            statute_id=current_positive.request.profile.source_artifact_id,
            source_witness=foreign_witness,
            selection=selection,
            parser_evidence=parser_evidence,
            source_expression_population=original_population,
        )
        assert (
            foreign_coordinate.observation_status
            is FinlandSourceCoordinateStatus.VERIFIED
        )
        assert foreign_coordinate.provenance is not None
        assert current_coordinate.provenance is not None
        assert (
            foreign_coordinate.provenance.expression_source_byte_span
            == current_coordinate.provenance.expression_source_byte_span
        )
        foreign_revision_hash = "sha256:" + hashlib.sha256(
            foreign_bytes
        ).hexdigest()
        assert (
            foreign_coordinate.provenance.source_revision_id
            == foreign_revision_hash
        )
        assert current_positive.formula_account.occurrence is not None
        assert (
            foreign_revision_hash
            != current_positive.formula_account.occurrence.source_revision_id
        )
        foreign_account = build_finland_source_formula_occurrence(
            profile=current_positive.request.profile,
            source_witness=foreign_witness,
            coordinate_observation=foreign_coordinate,
            raw_bytes=foreign_bytes,
            selection=selection,
            parser_evidence=parser_evidence,
            source_expression_population=original_population,
        )
        assert (
            foreign_account.disposition
            is FinlandPhysicalOccurrenceDisposition.VERIFIED
        )
        assert foreign_account.occurrence is not None
        assert (
            foreign_account.occurrence.source_revision_id
            == foreign_revision_hash
        )
        assert (
            foreign_account.coordinate_observation_root
            == foreign_coordinate.evidence_root
        )
        validate_finland_source_formula_occurrence_account(
            foreign_account,
            request=current_positive.request,
        )
        return FinlandMemberEffectCompileInputs(
            request=current_positive.request,
            formula_account=foreign_account,
            source_expression_population=original_population,
            coordinate_observation=foreign_coordinate,
        )

    monkeypatch.setattr(
        process_pipeline_module,
        "_route_checked_subject_member_effect_compile_inputs",
        hostile_foreign_revision,
    )
    rows: list[FinlandSourceFormulaOccurrenceResult] = []
    populations: list[FinlandAmendmentMemberEffectPopulation] = []
    _process_with_request(
        corpus=corpus,
        context=context,
        request=_request(),
        rows=rows,
        populations=populations,
    )
    assert len(rows) == 1
    assert rows[0].request == _request()
    assert (
        rows[0].account.disposition
        is FinlandPhysicalOccurrenceDisposition.SOURCE_FORMULA_PROFILE_MISMATCH
    )
    assert "physical reconstruction from original acquired inputs" in (
        rows[0].account.detail
    )
    assert populations == []
