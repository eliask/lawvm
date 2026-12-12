"""Maintained-process tests for parser-denominator source/work receiving."""

import copy
import dataclasses
from dataclasses import dataclass
import datetime as dt
import hashlib
import sys
from typing import Any, cast
from xml.etree import ElementTree

import pytest
from lxml import etree

from lawvm.core import tree_ops
from lawvm.core.compile_result import SourcePathology, StrictProfile, strict_fail_reasons_from_finding_ledger
from lawvm.core.insert_order import InsertOrder
from lawvm.core.clause_ast import LabelAction, LabelAmend, RefAmend
from lawvm.core.ir import IRNode, IRNodeKind, LegalAddress, LegalOperation, OperationSource, StructuralAction
from lawvm.core.ir_helpers import irnode_to_text, structural_subtree_hash
from lawvm.core.mutation_events import mutation_event_touched_paths
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.core.semantic_types import FacetKind
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.finland.process_result_builder import (
    FinlandProcessPhaseResult,
    ProcessAmendmentSinks,
    ProcessCompatSinks,
    ProcessResultBuilder,
    ProcessSignalBuffers,
)
from lawvm.core.source_read_result import SourceReadProduced, SourceReadResult
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.stage_result import StageResult
from lawvm.finland import (
    apply_ops_executor,
    apply_subsection_dispatch,
    process_acquisition,
    process_frontend_normalization,
    process_pipeline,
)
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks
from lawvm.finland.apply_resolved_op import (
    ApplyResolvedOpRequest,
    ApplyResolvedOpResult,
    ApplyResolvedOpSinks,
    apply_resolved_op_with_audit,
)
from lawvm.finland.apply_structure_ops import _apply_whole_section_op
from lawvm.finland.checked_transition_history_ingress import (
    FinlandParentSourcePlanSlot,
    FinlandParentSourceTerminalKind,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.effect_lowering import UNSUPPORTED_META_CLAUSE_RULE_ID
from lawvm.finland.fi_candidate_account import FiCandidateAccountRejection
from lawvm.finland.fi_candidate_qualification import (
    FiCandidatePopulationQualificationRejection,
)
from lawvm.finland.fi_dry_run_admission_assessment import (
    FiAuthorizationAssessmentRejected,
)
from lawvm.finland.fi_dry_run_shadow import (
    FiRepeatedShadowRejected,
    FiRepeatedShadowRejectionCode,
)
from lawvm.finland.frontend_compile import (
    FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND,
    FiOriginalOperationCaptureDenominatorHashUnbound,
    FiOriginalOperationCaptureRefusalCustody,
    _LegalOperationProduct,
    _amendment_op_value_root,
    _capture_legal_operation_product,
    normalize_and_compile_ops,
)
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.amendment_payload_lookup import (
    InlineAttachmentPayloadBinding,
    InlineAttachmentPayloadCode,
    InlineAttachmentPayloadRefusal,
    observe_inline_attachment_payloads,
    receive_inline_attachment_payloads,
)
from lawvm.finland.johtolause import extract_law_level_text_patch_los
from lawvm.finland.johtolause.api import (
    ClauseParserEvidenceTape,
    parse_clause,
)
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAbsence,
    SourceExpressionDenominatorAccount,
)
from lawvm.finland.process_acquisition import ProcessAcquisitionResult
from lawvm.finland.johtolause.source_expression_denominator_check import (
    SourceExpressionDenominatorAgreement,
    SourceExpressionDenominatorDisagreement,
)
from lawvm.finland.metadata import (
    FINLAND_COMPOSED_ENACTING_CLAUSE_RULE_ID,
    FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
    FinlandEnactingBlockRole,
    FinlandOperativeClauseSelection,
    FinlandOperativeClauseSelectionStatus,
    _commencement_expiry_override,
    get_johtolause_source_selection,
)
from lawvm.finland.ops import (
    AmendmentOp, FailedOp, OpType, ResolvedOp, ScopeConfidence, TargetSelectorCodecV1, _lo_target_record,
    get_replay_profile,
)
from lawvm.finland.parser_denominator_receiving import (
    FinlandParserDenominatorAccountCheckUnavailable,
    FinlandParserDenominatorParseFacts,
    FinlandParserDenominatorSelectionDisposition,
    FinlandParserDenominatorSelectionUnavailable,
    retain_finland_parser_denominator_emitted_account_check,
    snapshot_finland_parser_denominator_parse_result,
)
from lawvm.finland.parser_denominator_receiving_check import (
    FinlandParserDenominatorReceivingAgreement,
    FinlandParserDenominatorReceivingDisagreement,
    FinlandParserDenominatorReceivingDisagreementCode,
    FinlandParserDenominatorReceivingResult,
    check_finland_parser_denominator_receiving,
)
from lawvm.finland.parser_denominator_eligibility import EligibleExactWholeSectionReplace
from lawvm.finland.parser_denominator_eligibility_check import (
    FinlandParserDenominatorEligibilityAgreement,
)
from lawvm.finland.parser_operation_partition import propose_parser_operation_partition
from lawvm.finland.parser_operation_partition_check import (
    OriginalLegalOperationCheckAgreement,
    ParserOperationOutsideFamilyAgreement,
    ParserOperationPartitionCheckCode,
    ParserOperationPartitionDisagreement,
    check_parser_operation_partition,
    recheck_parser_operation_partition,
)
from lawvm.finland.process_call import resolve_process_amendment_call
from lawvm.finland.process_frontend_normalization import (
    FrontendNormalizationCapture,
    FrontendNormalizationResult,
    ProcessFrontendNormalizationContext,
)
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.sibling_heading_handoff import SiblingHeadingOffer
from lawvm.finland.source_revision_physical_occurrence import extract_xml_physical_spans
from lawvm.finland.scope import BASE_UNIQUE_DESCENDANT_SCOPE_TAG
from lawvm.finland.scoped_section_resolver import section_paths_for_label
from lawvm.finland.strict_profile import default_finland_strict_profile
from lawvm.finland.compiler_source_selection.selected_compilation_failure import (
    SelectedCompilerSourceCompilationFailure,
)
from lawvm.finland.process_temporal_postprocessing import (
    ProcessTemporalPostprocessContext,
)
from lawvm.finland.source_formula_carriage import (
    FinlandSourceFormulaOccurrenceRequest,
    FinlandSourceFormulaOccurrenceResult,
)
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.source_revision_physical_occurrence import FinlandSourceXmlPhysicalSpan
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.temporal_rewrites import _normalize_frontend_temporal_events


@dataclass(frozen=True, slots=True)
class _ExistingProcessSurface:
    result: PhaseResult[ReplayState]
    canonical_stages: tuple[StageResult[list[ResolvedOp]], ...]
    legal_operations: tuple[LegalOperation, ...]
    failed_operations: tuple[FailedOp, ...]
    mutation_events: tuple[ApplyMutationEvent, ...]


@dataclass(frozen=True, slots=True)
class _ProcessRun:
    surface: _ExistingProcessSurface
    receiving: tuple[FinlandParserDenominatorReceivingResult, ...]
    formula_results: tuple[FinlandSourceFormulaOccurrenceResult, ...]



def _maintained_process_handoff(amendment_id: str, parent_id: str):
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        construct_selected_compiler_source_process_handoff,
    )
    from lawvm.finland.corpus import get_corpus

    return construct_selected_compiler_source_process_handoff(
        get_corpus(), amendment_id=amendment_id, parent_id=parent_id
    )


def _formula_request(
    amendment_id: str,
    parent_id: str,
) -> FinlandSourceFormulaOccurrenceRequest:
    labels = ("3", "4") if amendment_id == "2026/87" else ("1",)
    return FinlandSourceFormulaOccurrenceRequest.exact_whole_section_replace(
        affecting_work_id=amendment_id,
        affected_work_id=parent_id,
        labels=labels,
    )


_ACTIONABLE_COMMENCEMENT_JOHTO = (
    "muutetaan 1 §. Tämä laki tulee voimaan 1 päivänä tammikuuta 2026."
)
_ACTIONABLE_COMMENCEMENT_WITH_UNSUPPORTED_META_JOHTO = (
    f"{_ACTIONABLE_COMMENCEMENT_JOHTO} "
    "Asetuksella voidaan antaa tarkempia säännöksiä."
)
_LAW_LEVEL_PATCH_JOHTO = (
    'sana "lupaviranomainen" korvataan sanalla "Lupa- ja valvontavirasto"'
)
_SYNTHETIC_PARSE_FINDING_RULE_ID = "SYNTHETIC_PARSE_FINDING_WITNESS"
_COMMENCEMENT_EXPIRY_OVERRIDE_XML = """
    <akomaNtoso>
      <act>
        <body>
          <hcontainer name="entryIntoForce">
            <content>
              <p>muutetaan sosiaalihuoltolain väliaikaisesta muuttamisesta annetun lain
              (1428/2004) voimaantulosäännös, sellaisena kuin se on laissa 1105/2008,
              seuraavasti: Tämä laki tulee voimaan 1 päivänä tammikuuta 2005 ja on
              voimassa 31 päivään joulukuuta 2014.</p>
            </content>
          </hcontainer>
        </body>
      </act>
    </akomaNtoso>
    """.encode()


def _install_foreign_account_parse(
    monkeypatch: pytest.MonkeyPatch,
    *,
    inject_synthetic_parse_finding: bool = False,
) -> None:
    original_parse = process_pipeline.parse_clause

    def substitute_account(text: str, **kwargs: Any) -> object:
        result = original_parse(text, **kwargs)
        other = parse_clause(text + " muu")
        other_account = other.source_expression_denominator
        assert type(other_account) is SourceExpressionDenominatorAccount
        result.source_expression_denominator = other_account
        if inject_synthetic_parse_finding:
            synthetic = Finding(
                kind="ELAB.SOURCE_PATHOLOGY",
                role="observation",
                stage="test_synthetic_parse_finding",
                source_statute="2026/87",
                blocking=False,
                detail={
                    "rule_id": _SYNTHETIC_PARSE_FINDING_RULE_ID,
                    "message": "registered parse finding for refusal custody",
                },
            )
            object.__setattr__(
                result,
                "findings",
                (*result.findings, synthetic),
            )
        return result

    monkeypatch.setattr(process_pipeline, "parse_clause", substitute_account)


def _install_acquired_johto(
    monkeypatch: pytest.MonkeyPatch,
    johto: str,
) -> None:
    from lawvm.finland.process_acquisition import ProcessAcquisitionContext

    original_acquire = ProcessAcquisitionContext.acquire

    def acquire_with_johto(
        self: ProcessAcquisitionContext,
    ) -> ProcessAcquisitionResult:
        acquired = original_acquire(self)
        return dataclasses.replace(acquired, johto=johto)

    monkeypatch.setattr(
        ProcessAcquisitionContext,
        "acquire",
        acquire_with_johto,
    )


def _install_actionable_commencement_johto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use the Astra REWORK3 empty-op commencement probe johto shape."""
    _install_acquired_johto(monkeypatch, _ACTIONABLE_COMMENCEMENT_JOHTO)


def _install_commencement_with_unsupported_meta_johto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_acquired_johto(
        monkeypatch,
        _ACTIONABLE_COMMENCEMENT_WITH_UNSUPPORTED_META_JOHTO,
    )


def _actionable_commencement_expiry_override_model() -> AmendmentSourceModel:
    tree = etree.fromstring(_COMMENCEMENT_EXPIRY_OVERRIDE_XML)
    override = _commencement_expiry_override(tree, "2010/1314")
    assert override is not None
    assert override.target_mid == "2004/1428"
    return AmendmentSourceModel.from_tree(tree, source_ref="2010/1314")


def _prior_history_op_affected_by_override() -> LegalOperation:
    return LegalOperation(
        op_id="prior-2004-1428",
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        source=OperationSource(
            statute_id="2004/1428",
            effective="2005-01-01",
            expires="2011-01-01",
        ),
    )


def _prior_history_event_affected_by_override(
    *,
    source: OperationSource,
) -> TemporalEvent:
    return TemporalEvent(
        event_id="prior-commence-2004-1428",
        kind="commence",
        scope=TemporalScope(target_statute="2004/1428"),
        effective="2005-01-01",
        expires="2011-01-01",
        group_id="finland-johto:prior-2004-1428",
        source=source,
    )


def _run_process(
    amendment_id: str,
    parent_id: str,
    *,
    request_present: bool = False,
    receiving_sink_present: bool = True,
    receiving_rows: (
        list[FinlandParserDenominatorReceivingResult] | None
    ) = None,
    prior_temporal_events: tuple[TemporalEvent, ...] = (),
    history_ops: list[LegalOperation] | None = None,
    history_temporal_events: list[TemporalEvent] | None = None,
    strict_profile: StrictProfile | None = None,
    draft_candidate_accounts_out: list[Any] | None = None,
    draft_candidate_population_qualifications_out: list[Any] | None = None,
    draft_authorization_assessments_out: list[Any] | None = None,
    draft_repeated_shadows_out: list[Any] | None = None,
    state: ReplayState | None = None,
    parent_source_slot: FinlandParentSourcePlanSlot | None = None,
    normalization_capture_out: list[FrontendNormalizationCapture] | None = None,
    write_receipts_out: list[WriteReceipt] | None = None,
) -> _ProcessRun:
    corpus = get_corpus()
    parent_xml = corpus.read_source(parent_id)
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    request = (
        _formula_request(amendment_id, parent_id)
        if request_present
        else None
    )
    formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    canonical_stages: list[StageResult[list[ResolvedOp]]] = []
    legal_operations = [] if history_ops is None else history_ops
    failed_operations: list[FailedOp] = []
    mutation_events: list[ApplyMutationEvent] = []
    replay_state = (
        state
        if state is not None
        else ReplayState(ir=copy.deepcopy(context.base_ir))
    )
    sinks = ProcessAmendmentSinks(
        source_formula_occurrence_results_out=(
            formula_results if request is not None else None
        ),
        canonical_op_stages=canonical_stages,
        lo_ops_out=legal_operations,
        failed_ops_out=failed_operations,
        mutation_events_out=mutation_events,
        write_receipts_out=write_receipts_out,
        temporal_events_out=history_temporal_events,
        draft_candidate_accounts_out=draft_candidate_accounts_out,
        draft_candidate_population_qualifications_out=(
            draft_candidate_population_qualifications_out
        ),
        draft_authorization_assessments_out=(
            draft_authorization_assessments_out
        ),
        draft_repeated_shadows_out=draft_repeated_shadows_out,
        normalization_capture_out=normalization_capture_out,
    )
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        construct_selected_compiler_source_process_handoff,
    )
    from lawvm.finland.strict_profile import default_finland_strict_profile

    handoff = construct_selected_compiler_source_process_handoff(
        corpus, amendment_id=amendment_id, parent_id=parent_id
    )
    process_call = resolve_process_amendment_call(
        ProcessAmendmentRequest(
            amendment_id=amendment_id,
            state=replay_state,
            ctx=context,
            replay_mode="legal_pit",
            parent_id=parent_id,
            corpus=corpus,
            source_formula_occurrence_request=request,
            prior_temporal_events=prior_temporal_events,
            strict_profile=(
                strict_profile
                if strict_profile is not None
                else default_finland_strict_profile()
            ),
            compiler_source_handoff=handoff,
            explicit_outside_selected_family_compatibility=handoff is None,
            parent_source_slot=parent_source_slot,
            retain_history_composition_process_evidence=parent_source_slot is not None,
        ),
        sinks,
    )
    receiving = [] if receiving_rows is None else receiving_rows
    result = process_pipeline.process_muutoslaki_resolved(
        process_call,
        parser_denominator_receiving_results_out=(
            receiving if receiving_sink_present else None
        ),
    )
    return _ProcessRun(
        surface=_ExistingProcessSurface(
            result=result,
            canonical_stages=tuple(canonical_stages),
            legal_operations=tuple(legal_operations),
            failed_operations=tuple(failed_operations),
            mutation_events=tuple(mutation_events),
        ),
        receiving=tuple(receiving),
        formula_results=tuple(formula_results),
    )


_REFUSAL_ASSESSMENT_CODE = (
    "fi_original_operation_capture_refusal_"
    "authorization_assessment_unavailable"
)


def _observe_dual_route_assessment_sinks(
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, Any]:
    """Capture distinct internal vs caller assessment sinks at body return.

    When ``draft_repeated_shadows_out`` is armed, production allocates a fresh
    internal assessment list and mirrors onto the caller output sink. Return-
    frame observation reads both locals so omitting either append fails.
    """

    observed: dict[str, Any] = {
        "internal_sink": None,
        "output_sink": None,
        "internal_snapshot": (),
    }
    real_body = process_pipeline._process_muutoslaki_resolved_body

    def wrapped(*args: Any, **kwargs: Any) -> Any:
        def tracer(frame: Any, event: str, arg: Any) -> Any:
            if event == "return" and frame.f_code is real_body.__code__:
                sink = frame.f_locals.get("draft_authorization_assessment_sink")
                output = frame.f_locals.get(
                    "draft_authorization_assessment_output_sink"
                )
                observed["internal_sink"] = sink
                observed["output_sink"] = output
                if type(sink) is list:
                    observed["internal_snapshot"] = tuple(sink)
            return tracer

        prior = sys.gettrace()
        sys.settrace(tracer)
        try:
            return real_body(*args, **kwargs)
        finally:
            sys.settrace(prior)

    monkeypatch.setattr(
        process_pipeline,
        "_process_muutoslaki_resolved_body",
        wrapped,
    )
    return observed


def _admit_primary_selected_handoff(amendment_id: str) -> Any:
    """Complete maintained handoff bundle for the primary selected-family pair."""
    from lawvm.finland.compiler_source_selection import (
        CompilerSourceInputOutcome,
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    )
    from lawvm.finland.compiler_source_selection.construct_process_handoff import (
        construct_selected_compiler_source_process_handoff,
    )
    from lawvm.finland.corpus import get_corpus_store

    parent_id = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.affected_work_id
    bundle = construct_selected_compiler_source_process_handoff(
        get_corpus_store(),
        amendment_id=amendment_id,
        parent_id=parent_id,
    )
    assert bundle is not None
    assert (
        bundle.staged_admission.input_computation.outcome
        is CompilerSourceInputOutcome.CONSUMABLE
    )
    return bundle


def _assert_capture_refusal_result(
    run: _ProcessRun,
    *,
    expect_receiving_rows: int | None = 1,
) -> FiOriginalOperationCaptureRefusalCustody:
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    assert len(result.original_operation_capture_refusal_accounts) == 1
    custody = result.original_operation_capture_refusal_accounts[0]
    assert type(custody) is FiOriginalOperationCaptureRefusalCustody
    assert type(custody.parse_result.source_expression_denominator) is (
        SourceExpressionDenominatorAccount
    )
    assert custody.capture_finding.kind == (
        FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
    )
    assert any(
        finding.kind == FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
        for finding in result.findings()
    )
    assert type(custody.receiving_result) is (
        FinlandParserDenominatorReceivingDisagreement
    )
    assert FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK in (
        finding.code for finding in custody.receiving_result.findings
    )
    if expect_receiving_rows is not None:
        assert len(run.receiving) == expect_receiving_rows
        if expect_receiving_rows:
            assert FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK in (
                _codes(run.receiving[0])
            )
    return custody


def _codes(
    result: FinlandParserDenominatorReceivingResult,
) -> tuple[FinlandParserDenominatorReceivingDisagreementCode, ...]:
    assert type(result) is FinlandParserDenominatorReceivingDisagreement
    return tuple(finding.code for finding in result.findings)


@pytest.mark.parametrize(
    ("amendment_id", "parent_id"),
    (("2026/87", "2023/127"), ("2026/100", "2024/716")),
)
def test_request_free_real_process_joins_selected_clause_account_and_work_pair(
    amendment_id: str,
    parent_id: str,
) -> None:
    run = _run_process(amendment_id, parent_id)
    assert len(run.receiving) == 1
    joined = run.receiving[0]
    assert type(joined) is FinlandParserDenominatorReceivingAgreement
    assert (
        joined.selection_disposition
        is FinlandParserDenominatorSelectionDisposition.SELECTED
    )
    assert joined.affecting_work_id == amendment_id
    assert joined.affected_work_id == parent_id
    assert type(joined.relation.received_denominator) is (
        SourceExpressionDenominatorAccount
    )
    assert (
        joined.account_root
        == joined.relation.received_denominator.account_root
    )
    assert type(joined.relation.emitted_account_check) is (
        SourceExpressionDenominatorAgreement
    )
    selection = joined.relation.selection
    assert type(selection) is FinlandOperativeClauseSelection
    assert selection.selection_status is (
        FinlandOperativeClauseSelectionStatus.SELECTED
    )
    assert selection.formula_xml_path
    assert selection.block_container_xml_path
    assert selection.block_xml_path
    assert not selection.composed_blocks


def _payload_span(span: FinlandSourceXmlPhysicalSpan) -> tuple[int, int]:
    return span.byte_offset, span.byte_offset + span.byte_len


def _with_staged_source_bytes(staged: SourceReadResult, data: bytes) -> SourceReadResult:
    assert type(staged.value) is SourceReadProduced
    (witness,) = staged.evidence.witnesses
    assert type(witness) is SourceWitness
    assert type(witness.digest) is DigestWitness
    changed_witness = dataclasses.replace(
        witness, digest=dataclasses.replace(witness.digest, digest=hashlib.sha256(data).hexdigest()),
    )
    return dataclasses.replace(
        staged,
        value=SourceReadProduced(data=data),
        account=dataclasses.replace(
            staged.account, evidence=dataclasses.replace(staged.evidence, witnesses=(changed_witness,)),
        ),
    )


@pytest.mark.parametrize(
    "variant, expected_code",
    [
        ("cross-heading", ParserOperationPartitionCheckCode.WITHHELD_SIBLING_HEADING),
        ("section 40", ParserOperationPartitionCheckCode.SIBLING_HEADING_ANCHOR),
        ("section title", ParserOperationPartitionCheckCode.SIBLING_HEADING_PAYLOAD),
        ("missing", ParserOperationPartitionCheckCode.SIBLING_HEADING_BINDING),
        ("malformed", ParserOperationPartitionCheckCode.SIBLING_HEADING_BINDING),
    ],
)
def test_archived_same_act_sibling_heading_is_checked_but_withheld(
    monkeypatch: pytest.MonkeyPatch,
    variant: str,
    expected_code: ParserOperationPartitionCheckCode,
) -> None:
    offer_candidates = process_frontend_normalization.propose_sibling_heading_offers
    if variant != "cross-heading":
        def offer_counterexample(*args: Any) -> tuple[SiblingHeadingOffer, ...]:
            if variant == "missing":
                return ()
            if variant == "malformed":
                return (cast(SiblingHeadingOffer, object()),)
            (offer,) = offer_candidates(*args)
            if variant == "section 40":
                (section_40,) = [op for op in args[1] if op.action is StructuralAction.INSERT
                                 and op.target.path == (("chapter", "6"), ("section", "40"))]
                return (dataclasses.replace(offer, placement=dataclasses.replace(
                    offer.placement, anchor_insertion=section_40,
                )),)
            ns = "{http://docs.oasis-open.org/legaldocml/ns/akn/3.0}"
            path = tuple((ns + name, ordinal) for name, ordinal in (
                ("akomaNtoso", "0"), ("act", "0"), ("body", "0"), ("hcontainer", "0"),
                ("chapter", "0"), ("section", "5"), ("heading", "0"),
            ))
            (section_title,) = extract_xml_physical_spans(args[2], xml_paths=frozenset({path}))
            start, end = _payload_span(section_title)
            assert "Päätös purkamisesta ja uusrakentamisesta" in args[2][start:end].decode()
            return (dataclasses.replace(offer, payload=section_title),)

        monkeypatch.setattr(process_frontend_normalization, "propose_sibling_heading_offers", offer_counterexample)

    strict = StrictProfile(name="strict")
    def forbid_ordinary_apply(*args: Any, **kwargs: Any) -> ReplayState:
        pytest.fail("the ordinary fold can reach both the facet and implicit section-insert writers")

    attempted: list[ResolvedOp] = []
    apply = process_pipeline._apply_ops_to_tree_typed

    def observe_apply(request: ApplyOpsRequest, sinks: ApplyOpsSinks) -> ReplayState:
        attempted.extend(request.resolved)
        return apply(request, sinks)

    if variant != "cross-heading":
        monkeypatch.setattr(process_pipeline, "_apply_ops_to_tree_typed", forbid_ordinary_apply)
    else:
        monkeypatch.setattr(process_pipeline, "_apply_ops_to_tree_typed", observe_apply)
    receipts: list[WriteReceipt] = []
    run = _run_process("2019/183", "2009/1599", strict_profile=strict, write_receipts_out=receipts)
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    if variant == "cross-heading":
        assert type(partition) is ParserOperationOutsideFamilyAgreement, (
            partition.findings if type(partition) is ParserOperationPartitionDisagreement else type(partition)
        )
    else:
        assert type(partition) is ParserOperationPartitionDisagreement
    (finding,) = partition.sibling_heading_findings
    assert finding.code is expected_code
    if variant not in {"missing", "malformed"}:
        assert finding.subject == "before chapter:6/section:39"
        assert "39 §:n edelle uusi väliotsikko" in finding.detail
    assert "Purkaminen ja uusrakentaminen" not in irnode_to_text(result.output.ir)
    if type(partition) is ParserOperationPartitionDisagreement:
        assert not run.surface.mutation_events
        assert not receipts
        assert not any(("section", "39") in op.target.path for op in run.surface.legal_operations)
        assert "ELAB.STRICT_REJECTED_OPERATION" in strict_fail_reasons_from_finding_ledger(
            strict, compiled_ops=(), canonical_ops=(), failures=(), findings=result.findings(),
        )
        assert not partition.checked_withheld_sibling_headings
        return

    (checked,) = partition.checked_withheld_sibling_headings
    inputs = partition.evidence.inputs
    raw = inputs.raw_source_bytes
    assert hashlib.sha256(raw).hexdigest() == "87877923a033f905c02e4e9c8f404e148a3d9a87ad35b3b4f99bd43393b13031"
    assert checked.offer.source_revision is inputs.source_revision
    assert checked.offer.placement.order is InsertOrder.BEFORE_ANCHOR
    original = inputs.normalization.original_legal_operation_product.operations
    assert checked.offer.placement.instruction is original[18]
    assert checked.offer.placement.anchor_insertion is original[11]
    assert original[11].action is StructuralAction.INSERT
    assert original[11].target.path == (("chapter", "6"), ("section", "39"))
    start, end = _payload_span(checked.offer.payload)
    assert raw[start:end] == b'<crossHeading eId="crossHeading">Purkaminen ja uusrakentaminen</crossHeading>'
    assert checked.payload_sha256 == hashlib.sha256(raw[start:end]).hexdigest()
    assert checked.chapter.local_name == "chapter" and checked.anchor.local_name == "section"
    assert checked.anchor.xml_path[:-1] == checked.chapter.xml_path == checked.offer.payload.xml_path[:-1]
    assert raw[end:checked.anchor.byte_offset].strip() == b""

    targets = tuple(LegalAddress(path=(("chapter", "6"), ("section", str(n)))) for n in range(38, 46))
    assert len(partition.normalized_operations) + 1 == len(partition.original_operations) == 20
    assert partition.normalized_operations is inputs.normalization.ops
    assert tuple(op.target for op in original[10:18]) == targets
    assert tuple(op.resolved_target_address for op in attempted if op.resolved_target_address in targets) == targets
    (attempt,) = [op for op in attempted if op.resolved_target_address == targets[1]]
    assert attempt.op.op_type is OpType.INSERT
    assert attempt.cross_ir is None
    assert not any(op.target_norm == "39" and op.resolved_target_address != targets[1] for op in attempted)
    assert not any(op.target == original[18].target for op in run.surface.legal_operations)
    assert any(f.kind == "ELAB.PRECEDING_CROSS_HEADING_UNCLAIMED_CONTEXT" and f.detail["target_norm"] == "39"
               for f in result.findings())
    (live_section_path,) = section_paths_for_label(result.output.provision_index, "39")
    assert live_section_path[-2:] == (("chapter", "6"), ("section", "39"))
    live_section = tree_ops.resolve(result.output.ir, live_section_path)
    assert live_section is not None
    assert "Päätös purkamisesta ja uusrakentamisesta" in irnode_to_text(live_section)
    canonical_path = (("part", "3"), ("chapter", "6"), ("section", "39"))
    assert any(receipt.op_id == attempt.op_id and receipt.landed_primary_path == canonical_path
               for receipt in receipts), (
        attempt.op_id, live_section_path,
        [(receipt.op_id, receipt.action, receipt.landed_primary_path) for receipt in receipts],
    )

    # Counterfactual controls on a scratch tree. These are the two writes the
    # ordinary apply boundary just excluded, not a live anchor qualification.
    context = inputs.descendant_context
    assert context is not None
    scratch = ReplayState(ir=context.base_ir)
    profile = get_replay_profile("legal_pit")
    source = AmendmentSourceModel.from_tree(etree.fromstring(raw), source_ref="2019/183")
    section_payload = source.lookup_payload_ir("section", "39")
    assert section_payload.payload_ir is not None
    (insert,) = [op for op in inputs.normalization.ops
                 if op.lo is not None and op.lo.action is StructuralAction.INSERT
                 and op.lo.target == original[11].target]
    cross_text = etree.fromstring(raw[start:end]).text
    assert cross_text is not None
    cross = section_payload.cross_heading_ir
    assert cross is not None and cross.kind is IRNodeKind.CROSS_HEADING and cross.text == cross_text
    inserted = _apply_whole_section_op(scratch, insert, None, section_payload.payload_ir, None, profile, "control")
    leaked_cross = _apply_whole_section_op(scratch, insert, None, section_payload.payload_ir, cross, profile, "control")
    assert inserted is not None and leaked_cross is not None
    assert cross_text not in irnode_to_text(inserted.ir)
    assert cross_text in irnode_to_text(leaked_cross.ir)

    (section_path,) = section_paths_for_label(inserted.provision_index, "39")
    section = tree_ops.resolve(inserted.ir, section_path)
    assert section is not None
    assert "Päätös purkamisesta ja uusrakentamisesta" in irnode_to_text(section)
    title_offer = AmendmentOp(
        op_id="facet-control", op_type=OpType.REPLACE, target_unit_kind="section",
        target_section="39", target_chapter="6", target_special="otsikko",
    )
    title = IRNode(kind=IRNodeKind.SECTION, label="39", children=(cross,))
    leaked_title = _apply_whole_section_op(inserted, title_offer, section_path, title, None, profile, "control")
    assert leaked_title is not None
    updated_section = tree_ops.resolve(leaked_title.ir, section_path)
    assert updated_section is not None
    assert any(child.kind is IRNodeKind.HEADING and child.text == cross_text for child in updated_section.children)


@pytest.mark.parametrize(("alteration", "subject"), (
    ("missing member", "operations"),
    ("retargeted member", "normalized_operations[12]"),
    ("restored title", "operations"),
))
def test_archived_sibling_partition_refuses_changed_executable_offer(
    monkeypatch: pytest.MonkeyPatch, alteration: str, subject: str,
) -> None:
    normalize = ProcessFrontendNormalizationContext.run

    def changed_offer(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
        stage = normalize(self)
        ops = list(stage.ops)
        match alteration:
            case "missing member":
                del ops[12]
            case "retargeted member":
                original = ops[12].lo
                assert original is not None
                target = LegalAddress(path=(("chapter", "6"), ("section", "46")))
                lo = dataclasses.replace(original, target=target)
                ops[12] = dataclasses.replace(
                    ops[12], lo=lo, target_selector=TargetSelectorCodecV1.from_legacy(_lo_target_record(lo)),
                )
            case "restored title":
                (offer,) = stage.sibling_heading_offers
                (title,) = AmendmentOp.from_lo(offer.placement.instruction, 18)
                ops.insert(18, title)
            case _:
                raise AssertionError(alteration)
        roots = tuple(map(_amendment_op_value_root, ops))
        # Even a producer that captured the retargeted offer cannot establish
        # that it corresponds to the independently reconstructed source member.
        if alteration == "retargeted member":
            capture_out = self.normalization_capture_out
            assert capture_out is not None
            (capture,) = capture_out
            capture_out[0] = dataclasses.replace(
                capture, operation_occurrences=tuple(op.lo if op.lo is not None else op for op in ops),
                operation_value_roots=roots,
            )
        return dataclasses.replace(stage, ops=tuple(ops), normalized_operation_value_roots=roots)

    def forbid_apply(*args: Any, **kwargs: Any) -> ReplayState:
        pytest.fail("replay accepted a mixed or incomplete sibling partition")

    monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", changed_offer)
    monkeypatch.setattr(process_pipeline, "_apply_ops_to_tree_typed", forbid_apply)
    run = _run_process("2019/183", "2009/1599", strict_profile=StrictProfile(name="strict"))
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    (finding,) = partition.findings
    assert finding.subject == subject
    assert finding.code is (
        ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
        if alteration == "retargeted member" else ParserOperationPartitionCheckCode.POPULATION
    )
    assert len(partition.checked_withheld_sibling_headings) == 1
    assert not run.surface.mutation_events


def test_archived_composed_enacting_clause_preserves_roles_and_blocks_unsupported_effects() -> None:
    strict = StrictProfile(name="strict")
    run = _run_process("2021/499", "2016/1397", strict_profile=strict)
    (joined,) = run.receiving
    assert type(joined) is FinlandParserDenominatorReceivingAgreement
    assert joined.selection_disposition is FinlandParserDenominatorSelectionDisposition.SELECTED
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    evidence = partition.evidence
    inputs = evidence.inputs

    raw = inputs.raw_source_bytes
    assert hashlib.sha256(raw).hexdigest() == (
        "33fbe0082c06b4208196bdb8ac0be9b1f8df24e8ed8da5b8eaae90943c24061c"
    ) == joined.relation.source_xml_hash
    selection = joined.relation.selection
    assert type(selection) is FinlandOperativeClauseSelection
    assert selection.rule_id == FINLAND_COMPOSED_ENACTING_CLAUSE_RULE_ID
    assert selection.composed_formula_byte_span == (3527, 4976)
    assert [(block.role, block.byte_span) for block in selection.composed_blocks] == [
        (FinlandEnactingBlockRole.SUBSTITUTIONS, (3670, 4384)),
        (FinlandEnactingBlockRole.ORIGINAL_CITATION, (4405, 4514)),
        (FinlandEnactingBlockRole.INSERTIONS, (4602, 4919)),
    ]
    assert b"163 \xc2\xa7:n otsikko laissa 844/2019" in raw[4405:4514]

    parsed = inputs.parse_result
    assert parsed.parser_lane == "grammar_owned"
    tape = parsed.parser_evidence
    assert type(tape) is ClauseParserEvidenceTape
    assert [
        (binding.target_labels, binding.cited_statute_id)
        for binding in parsed.target_version_bindings
    ] == [(("163",), "2019/844")]
    replacements, insertions = parsed.clause_ast.verb_groups
    assert (replacements.verb, insertions.verb) == (
        StructuralAction.REPLACE, StructuralAction.INSERT,
    )
    for label, token_span, byte_span in (
        ("116", (81, 83), (4239, 4245)),
        ("171", (103, 105), (4326, 4332)),
    ):
        (replacement,) = [
            node for node in replacements.nodes
            if type(node) is RefAmend and node.target == LegalAddress(path=(("section", label),))
        ]
        assert replacement.action is StructuralAction.REPLACE
        assert replacement.source_tokens == token_span
        start, end = token_span
        byte_start, byte_end = byte_span
        assert " ".join(token.text for token in tape.parser_tokens[start:end]) == (
            raw[byte_start:byte_end].decode()
        )
    assert [
        (node.action, str(node.target), node.source_tokens)
        for node in replacements.nodes
        if type(node) is LabelAmend
    ] == [(LabelAction.HEADING_REPLACE, "section:163/heading", (99, 102))]

    denominator = inputs.received_denominator
    assert type(denominator) is SourceExpressionDenominatorAccount
    assert (len(denominator.expressions), len(denominator.residuals)) == (19, 7)
    eligibility = evidence.eligibility_check
    assert type(eligibility) is FinlandParserDenominatorEligibilityAgreement
    assert [
        terminal.subject.profile.target_labels for terminal in eligibility.account.terminals
        if type(terminal) is EligibleExactWholeSectionReplace
    ] == [("116",), ("171",)]

    original_check = evidence.original_check
    assert type(original_check) is OriginalLegalOperationCheckAgreement
    assert len(original_check.operations) == 30
    operations = inputs.normalization.ops
    assert len(operations) == 28
    intro, item = operations[12:14]
    assert intro.lo is not None and item.lo is not None
    assert intro.lo.target == LegalAddress(
        path=(("part", "2"), ("chapter", "10"), ("section", "80"), ("subsection", "1")),
        special=FacetKind.INTRO,
    )
    assert item.lo.target == LegalAddress(path=(*intro.lo.target.path, ("item", "4")))
    original_heading = original_check.operations[20]
    heading = operations[20]
    assert original_heading.action is StructuralAction.HEADING_REPLACE
    assert original_heading.target == LegalAddress(path=(("section", "163"),), special=FacetKind.HEADING)
    assert heading.lo is not None
    assert heading.op_type is OpType.REPLACE and heading.lo.action is StructuralAction.REPLACE
    assert heading.lo.target == LegalAddress(
        path=(("chapter", "16"), ("section", "163")), special=FacetKind.HEADING,
    )
    assert heading.target_selector.special is FacetKind.HEADING
    assert heading.preserve_explicit_heading_facet
    assert heading.target_version_statute_id == "2019/844"
    assert heading.lo.target_version_dependency is None
    assert heading.lo.payload is original_heading.payload
    assert heading.lo.parse_witness is original_heading.parse_witness
    assert heading.lo.producer_occurrence_derivation is original_heading.producer_occurrence_derivation
    annex_operations = tuple(
        op
        for op in original_check.operations
        if op.target.path and op.target.path[0][0] == "appendix"
    )
    assert [(op.action, op.target.path) for op in annex_operations] == [
        (StructuralAction.REPLACE, (("appendix", "E"), ("item", "2"))),
        (StructuralAction.INSERT, (("appendix", "F"),)),
    ]
    e_row, f_wrapper = partition.checked_withheld_annex_effects
    assert (e_row.instruction.sequence, f_wrapper.instruction.sequence) == (22, 29)
    assert partition.checked_withheld_annex_effects is inputs.normalization.withheld_annex_effects
    assert [finding.subject for finding in partition.findings
            if finding.code is ParserOperationPartitionCheckCode.WITHHELD_ANNEX_EFFECT] == [
        "replace appendix:E/item:2", "insert appendix:F",
    ]
    assert all(finding.code is ParserOperationPartitionCheckCode.WITHHELD_ANNEX_EFFECT for finding in partition.findings)
    assert inputs.normalization_capture is not None
    capture = inputs.normalization_capture
    assert capture.context is inputs.descendant_context and capture.source_revision is inputs.source_revision
    for index, (part, chapter, path, span) in enumerate((
        ("2", "5", (("section", "49"), ("subsection", "3")), (113, 118)),
        ("2", "7", (("section", "60"), ("subsection", "1"), ("item", "8")), (119, 126)),
        ("2", "10", (("section", "81"), ("subsection", "5")), (127, 132)),
        ("3", "11", (("section", "101"), ("subsection", "3")), (133, 138)),
        ("4", "15", (("section", "143"), ("subsection", "1"), ("item", "15")), (139, 146)),
        ("4", "15", (("section", "143"), ("subsection", "1"), ("item", "16")), (139, 146)),
    ), start=22):
        before, after = original_check.operations[index + 1], operations[index]
        assert before.target == LegalAddress(path=path)
        lo = after.lo
        assert lo is not None and lo is capture.operation_occurrences[index]
        assert lo.sequence == before.sequence == index + 1
        assert lo.action is before.action is StructuralAction.INSERT and after.op_type is OpType.INSERT
        assert lo.target == LegalAddress(path=(("part", part), ("chapter", chapter), *path))
        selector = after.target_selector
        assert tuple((step.kind, step.label) for step in (*selector.scope.path, *selector.relative_path)) == lo.target.path
        assert lo.payload is before.payload and lo.parse_witness is before.parse_witness
        assert lo.producer_occurrence_derivation is before.producer_occurrence_derivation
        assert lo.parse_witness is not None and lo.parse_witness.source_span == span
    for binding, operation, block, token_span, byte_span, digest in (
        (e_row, annex_operations[0], selection.composed_blocks[0], (106, 110),
         (31884, 32826), "cd44bb70e9bbbcdcfe7afa43e2dff4df627aba7cbaad9d5db7fc73483b930b73"),
        (f_wrapper, annex_operations[1], selection.composed_blocks[2], (147, 151),
         (33088, 41449), "f40da823d057b7983904ed056a2536d93dae2bb57aaefb8f545a81fe7eb6fc40"),
    ):
        assert binding.source_revision.source_record.logical_key == "2021/499"
        assert binding.source_revision is inputs.source_revision
        assert binding.source_revision.manifestation.raw_witness_hash == f"sha256:{joined.relation.source_xml_hash}"
        assert binding.source_revision.manifestation.locator.value == "finlex://sd/2021/499/fin/main.xml"
        assert binding.instruction is operation
        assert operation.parse_witness is not None and operation.parse_witness.source_span == token_span
        assert binding.clause_block == block
        assert _payload_span(binding.payload) == byte_span
        start, end = byte_span
        assert binding.payload_sha256 == hashlib.sha256(raw[start:end]).hexdigest() == digest
    namespace = "{http://docs.oasis-open.org/legaldocml/ns/akn/3.0}"
    container_path = tuple((namespace + tag, ordinal) for tag, ordinal in (
        ("akomaNtoso", "0"), ("act", "0"), ("body", "0"), ("hcontainer", "4"),
    ))
    assert e_row.payload.xml_path == (*container_path, (namespace + "hcontainer", "0"),
                                      (namespace + "content", "0"), (namespace + "table", "0"),
                                      (namespace + "tr", "0"))
    assert [_payload_span(omission) for omission in e_row.omissions] == [(31679, 31805), (32884, 33010)]
    assert all(set((etree.fromstring(raw[start:end]).text or "").split()) == {"–"}
               for start, end in map(_payload_span, e_row.omissions))
    assert f_wrapper.payload == f_wrapper.attachment
    assert f_wrapper.payload.xml_path == (*container_path, (namespace + "hcontainer", "1"))
    assert not f_wrapper.omissions
    f_content = ElementTree.fromstring(raw[33088:41449])[0]
    assert "".join(f_content[0].itertext()).strip() == "Liite F"
    assert "Lain 116 §:ssä tarkoitetut" in "".join(f_content[1].itertext())
    assert ["".join(row.itertext()).strip().partition(")")[0] for row in f_content[2]] == [
        str(index) for index in range(1, 16)
    ]

    ordinary = AmendmentSourceModel.from_tree(etree.fromstring(raw), source_ref="2021/499").lookup_payload_ir("section", "116")
    assert ordinary.lookup_status == "unique" and ordinary.payload_ir is not None
    findings = result.findings()
    assert any(
        finding.blocking
        and finding.detail.get("strict_disposition") == "block"
        and finding.detail.get("reason") == "checked annex effects are withheld from replay"
        for finding in findings
    )
    assert {
        finding.detail["target_path"] for finding in findings
        if finding.blocking and finding.detail.get("reason_code") == "ELAB.UNSUPPORTED_TOP_LEVEL_TARGET"
    } == {(("appendix", "E"), ("item", "2")), (("appendix", "F"),)}
    assert "ELAB.STRICT_REJECTED_OPERATION" in strict_fail_reasons_from_finding_ledger(
        strict, compiled_ops=(), canonical_ops=(), failures=(), findings=findings,
    )
    assert not run.surface.mutation_events
    assert not run.surface.legal_operations

    # The detached source adds a block omitted by the compatibility text extractor.
    # Rebind the revision and enclosing span so the structural population is decisive.
    extra = b'<block name="unknown">kumotaan 146 pykala</block>'
    detached = raw[:4919] + extra + raw[4919:]
    assert not get_johtolause_source_selection(detached).selected
    forged_selection = dataclasses.replace(
        selection, composed_formula_byte_span=(3527, 4976 + len(extra)),
    )
    forged_relation = dataclasses.replace(
        joined.relation,
        source_xml_hash=hashlib.sha256(detached).hexdigest(),
        selection=forged_selection,
    )
    refusal = check_finland_parser_denominator_receiving(
        forged_relation,
        raw_source_bytes=detached,
        acquired_clause_text=inputs.acquired_clause_text,
        acquisition_raw_clause_text=inputs.acquisition_raw_clause_text,
        acquisition_preamble_text=inputs.acquisition_preamble_text,
        acquisition_selected_lane=inputs.acquisition_selected_lane,
        selection=forged_selection,
        received_denominator=denominator,
        parser_input_text=parsed.parser_input_text,
        normalized_parser_text=tape.parser_text,
        parser_tokens=tape.parser_tokens,
        normalization_rule_ids=tape.normalization_rule_ids,
        emitted_account_check=inputs.emitted_account_check,
        affecting_work_id="2021/499",
        affected_work_id="2016/1397",
    )
    assert _codes(refusal) == (FinlandParserDenominatorReceivingDisagreementCode.SELECTION,)


@pytest.mark.parametrize(
    ("facet", "facet_token", "change_address"),
    ((None, None, True), (FacetKind.HEADING, "otsikko", True), (None, None, False)),
    ids=("remove-intro", "substitute-heading", "remove-selector-facet"),
)
def test_partition_refuses_changed_intro_facet_on_fixed_original(
    monkeypatch: pytest.MonkeyPatch, facet: FacetKind | None, facet_token: str | None, change_address: bool,
) -> None:
    normalize = ProcessFrontendNormalizationContext.run

    def alter_intro(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
        result = normalize(self)
        intro = result.ops[12]
        original = result.original_legal_operation_product.operations[12]
        assert intro.lo is not None
        assert intro.lo.target.special is original.target.special is FacetKind.INTRO
        assert intro.lo.payload is original.payload
        assert intro.lo.parse_witness is original.parse_witness
        assert intro.lo.producer_occurrence_derivation is original.producer_occurrence_derivation
        offered = copy.copy(intro)
        if change_address:
            offered.lo = dataclasses.replace(intro.lo, target=dataclasses.replace(intro.lo.target, special=facet))
        offered.target_selector = dataclasses.replace(intro.target_selector, special=facet, special_raw=facet_token)
        operations = (*result.ops[:12], offered, *result.ops[13:])
        return dataclasses.replace(
            result, ops=operations,
            normalized_operation_value_roots=tuple(_amendment_op_value_root(op) for op in operations),
        )

    monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", alter_intro)
    run = _run_process("2021/499", "2016/1397", strict_profile=StrictProfile(name="strict"))
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    assert [finding.subject for finding in partition.findings
            if finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION] == [
        "normalized_operations[12]",
    ]
    assert len(partition.checked_withheld_annex_effects) == 2
    assert any(
        finding.stage == "parser_operation_partition" and finding.blocking
        and finding.detail.get("strict_disposition") == "block"
        for finding in result.findings()
    )
    assert not run.surface.legal_operations and not run.surface.mutation_events


def _alter_heading_offer(
    result: FrontendNormalizationResult, alteration: str,
) -> FrontendNormalizationResult:
    index = 12 if alteration == "transfer-flag-to-intro" else 20
    operation = result.ops[index]
    lo = operation.lo
    assert lo is not None
    offered = copy.copy(operation)
    match alteration:
        case "wrong-citation":
            offered.target_version_statute_id = "2019/845"
        case "missing-citation":
            offered.target_version_statute_id = None
        case "section" | "intro":
            facet = FacetKind.INTRO if alteration == "intro" else None
            offered.lo = dataclasses.replace(lo, target=dataclasses.replace(lo.target, special=facet))
            offered.target_selector = dataclasses.replace(
                operation.target_selector, special=facet, special_raw="johd" if facet else None,
            )
        case "wrong-chapter":
            assert operation.scope_confidence is not None
            offered.scope_confidence = dataclasses.replace(operation.scope_confidence, resolved_chapter="15")
            offered.lo = dataclasses.replace(
                lo, scope_confidence=offered.scope_confidence,
                target=dataclasses.replace(lo.target, path=(("chapter", "15"), ("section", "163"))),
            )
            offered.target_selector = dataclasses.replace(operation.target_selector, scope=dataclasses.replace(
                operation.target_selector.scope,
                path=tuple(dataclasses.replace(step, label="15") for step in operation.target_selector.scope.path),
            ))
        case "missing-flag":
            offered.preserve_explicit_heading_facet = False
        case "wrong-occurrence":
            unrelated = result.original_legal_operation_product.operations[12]
            assert unrelated.parse_witness is not lo.parse_witness
            offered.lo = dataclasses.replace(lo, parse_witness=unrelated.parse_witness)
        case "transfer-flag-to-intro":
            offered.preserve_explicit_heading_facet = result.ops[20].preserve_explicit_heading_facet
        case _:
            raise AssertionError(alteration)
    return dataclasses.replace(
        result, ops=(*result.ops[:index], offered, *result.ops[index + 1:]),
        normalized_operation_value_roots=(
            *result.normalized_operation_value_roots[:index],
            _amendment_op_value_root(offered),
            *result.normalized_operation_value_roots[index + 1:],
        ),
    )


@pytest.mark.parametrize(("alteration", "row", "diagnostic"), (
    ("wrong-citation", 20, "differs from the checked heading citation"),
    ("missing-citation", 20, "differs from the checked heading citation"),
    ("section", 20, "does not preserve the original and its checked base scope"),
    ("intro", 20, "does not preserve the original and its checked base scope"),
    ("wrong-chapter", 20, "does not preserve the original and its checked base scope"),
    ("missing-flag", 20, "preservation flag or scope metadata differs"),
    ("wrong-occurrence", 20, "does not retain the original occurrence and payload"),
    ("transfer-flag-to-intro", 12, "does not own a section heading replacement"),
))
def test_partition_refuses_changed_heading_offer_on_fixed_original(
    monkeypatch: pytest.MonkeyPatch, alteration: str, row: int, diagnostic: str,
) -> None:
    normalize = ProcessFrontendNormalizationContext.run
    honest: list[FrontendNormalizationResult] = []

    def alter(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
        honest.append(normalize(self))
        return _alter_heading_offer(honest[0], alteration)

    monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", alter)
    run = _run_process("2021/499", "2016/1397", strict_profile=StrictProfile(name="strict"))
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    assert type(partition.evidence.receiving_check) is FinlandParserDenominatorReceivingAgreement
    inputs = partition.evidence.inputs
    assert inputs.normalization.original_legal_operation_product is honest[0].original_legal_operation_product
    assert inputs.normalization_capture is not None
    assert inputs.normalization_capture.operation_occurrences[row] is honest[0].ops[row].lo
    assert inputs.normalization_capture.source_revision is inputs.source_revision
    assert inputs.normalization_capture.context is inputs.descendant_context
    findings = tuple(
        finding for finding in partition.findings if finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
    )
    assert [finding.subject for finding in findings] == [f"normalized_operations[{row}]"]
    assert diagnostic in findings[0].detail
    assert [effect.instruction.sequence for effect in partition.checked_withheld_annex_effects] == [22, 29]
    (block,) = (finding for finding in result.findings() if finding.stage == "parser_operation_partition")
    assert block.blocking and block.detail["strict_disposition"] == "block"
    assert not run.surface.legal_operations and not run.surface.mutation_events


def test_heading_partition_requires_the_callers_exact_normalization_capture() -> None:
    run = _run_process("2021/499", "2016/1397", strict_profile=StrictProfile(name="strict"))
    assert type(run.surface.result) is FinlandProcessPhaseResult
    (partition,) = run.surface.result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    evidence = partition.evidence
    capture = evidence.inputs.normalization_capture
    assert capture is not None
    assert check_parser_operation_partition(
        inputs=evidence.inputs, proposal=evidence.proposal, producer_capture=capture,
    ) == partition
    for wrong_capture in (None, dataclasses.replace(capture)):
        refused = check_parser_operation_partition(
            inputs=evidence.inputs, proposal=evidence.proposal, producer_capture=wrong_capture,
        )
        assert type(refused) is ParserOperationPartitionDisagreement
        assert refused.findings[7:] == partition.findings
        assert [finding.subject for finding in refused.findings[:7]] == [
            f"normalized_operations[{index}]" for index in (20, 22, 23, 24, 25, 26, 27)
        ]
        assert all(
            finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
            and "caller's exact normalization" in finding.detail
            for finding in refused.findings[:7]
        )


@pytest.mark.parametrize(("alteration", "rows", "diagnostic"), (
    ("replace", (22,), "offered action differs from the first-lowered Insert"),
    ("crossed-items", (26, 27), "does not retain the original occurrence and payload"),
    ("wrong-part", (22,), "differs from the checked section host"),
    ("wrong-selector", (22,), "differs from the checked section host"),
    ("copied-lo", (22,), "lacks the caller's exact normalization occurrence and value"),
))
def test_partition_refuses_changed_insert_offer_on_fixed_original(
    monkeypatch: pytest.MonkeyPatch, alteration: str, rows: tuple[int, ...], diagnostic: str,
) -> None:
    normalize = ProcessFrontendNormalizationContext.run
    honest: list[FrontendNormalizationResult] = []

    def alter(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
        stage = normalize(self)
        honest.append(stage)
        operations = list(stage.ops)
        if alteration == "crossed-items":
            originals = stage.original_legal_operation_product.operations
            assert originals[27].parse_witness is not None and originals[28].parse_witness is not None
            assert originals[27].parse_witness.source_span == originals[28].parse_witness.source_span == (139, 146)
            operations[26], operations[27] = operations[27], operations[26]
        else:
            offered = copy.copy(operations[22])
            lo = offered.lo
            assert lo is not None
            if alteration == "replace":
                offered.op_type = OpType.REPLACE
                offered.lo = dataclasses.replace(lo, action=StructuralAction.REPLACE)
            elif alteration in ("wrong-part", "wrong-selector"):
                if alteration == "wrong-part":
                    offered.lo = dataclasses.replace(lo, target=dataclasses.replace(
                        lo.target, path=(("part", "3"), *lo.target.path[1:]),
                    ))
                selector = offered.target_selector
                offered.target_selector = dataclasses.replace(selector, scope=dataclasses.replace(
                    selector.scope, path=(dataclasses.replace(selector.scope.path[0], label="3"), *selector.scope.path[1:]),
                ))
            else:
                offered.lo = dataclasses.replace(lo)
            operations[22] = offered
        return dataclasses.replace(
            stage, ops=tuple(operations),
            normalized_operation_value_roots=tuple(_amendment_op_value_root(op) for op in operations),
        )

    monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", alter)
    run = _run_process("2021/499", "2016/1397", strict_profile=StrictProfile(name="strict"))
    (receiving,) = run.receiving
    assert type(receiving) is FinlandParserDenominatorReceivingAgreement
    assert type(run.surface.result) is FinlandProcessPhaseResult
    (partition,) = run.surface.result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    (stage,) = honest
    inputs = partition.evidence.inputs
    capture = inputs.normalization_capture
    assert capture is not None and capture.context is inputs.descendant_context
    assert capture.source_revision is inputs.source_revision
    assert inputs.normalization.original_legal_operation_product is stage.original_legal_operation_product
    assert all(capture.operation_occurrences[row] is stage.ops[row].lo for row in rows)
    assert [(finding.code, finding.subject) for finding in partition.findings[:-2]] == [
        (ParserOperationPartitionCheckCode.NORMALIZED_OPERATION, f"normalized_operations[{row}]") for row in rows
    ]
    assert all(diagnostic in finding.detail for finding in partition.findings[:-2])
    assert [effect.instruction.sequence for effect in partition.checked_withheld_annex_effects] == [22, 29]
    (block,) = (f for f in run.surface.result.findings() if f.stage == "parser_operation_partition")
    assert block.blocking and block.detail["strict_disposition"] == "block"
    assert not run.surface.legal_operations and not run.surface.mutation_events


def test_partition_reproves_insert_section_host_from_base_and_live_input() -> None:
    run = _run_process("2021/499", "2016/1397", strict_profile=StrictProfile(name="strict"))
    assert type(run.surface.result) is FinlandProcessPhaseResult
    (partition,) = run.surface.result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    evidence = partition.evidence
    inputs = evidence.inputs
    context = inputs.descendant_context
    capture = inputs.normalization_capture
    assert context is not None and capture is not None
    state = ReplayState(ir=context.live_ir)
    (host_path,) = section_paths_for_label(state.provision_index, "49")
    host = state.resolve(host_path)
    assert host is not None and host.kind is IRNodeKind.SECTION
    (chapter_6,) = state.provision_index["chapter", "6"]
    (part_3,) = state.provision_index["part", "3"]
    chapter_5 = IRNode(kind=IRNodeKind.CHAPTER, label="5", children=(host,))
    without_host = tree_ops.remove_at_required(context.live_ir, host_path)
    for base, live in (
        (context.base_ir, tree_ops.insert_sorted_required(context.live_ir, host_path[:-1], host)),
        (context.base_ir, tree_ops.insert_sorted_required(without_host, chapter_6, host)),
        (context.base_ir, tree_ops.insert_sorted_required(without_host, part_3, chapter_5)),
        (context.base_ir, tree_ops.insert_sorted_required(context.live_ir, (), host)),
        (tree_ops.insert_sorted_required(context.base_ir, (), host), context.live_ir),
    ):
        altered_context = dataclasses.replace(context, base_ir=base, live_ir=live)
        # Supply coherent caller custody for each topology so that the host
        # proof itself must identify the defect.
        caller_capture = dataclasses.replace(capture, context=altered_context)
        refused = check_parser_operation_partition(
            inputs=dataclasses.replace(inputs, descendant_context=altered_context, normalization_capture=caller_capture),
            proposal=evidence.proposal, producer_capture=caller_capture,
        )
        assert type(refused) is ParserOperationPartitionDisagreement
        assert refused.checked_withheld_annex_effects == partition.checked_withheld_annex_effects
        host_finding, *annex_findings = refused.findings
        assert tuple(annex_findings) == partition.findings
        assert host_finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
        assert host_finding.subject == "normalized_operations[22]"
        assert "no unique section host in the immutable base and live input" in host_finding.detail


def test_archived_whole_subsection_replace_with_section_omission(monkeypatch: pytest.MonkeyPatch) -> None:
    parent = "2002/672"
    state = _run_process("2005/985", parent).surface.result.output
    for predecessor in ("2005/1206", "2005/1164"):
        state = _run_process(predecessor, parent, state=state).surface.result.output
    writes: list[ApplyResolvedOpResult] = []

    def apply(request: ApplyResolvedOpRequest, sinks: ApplyResolvedOpSinks) -> ApplyResolvedOpResult:
        result = apply_resolved_op_with_audit(request, sinks)
        writes.append(result)
        return result

    monkeypatch.setattr(apply_ops_executor, "apply_resolved_op_with_audit", apply)
    for amendment, chapter, section in (("2005/772", "3", "37"), ("2006/248", "1", "1")):
        target_path = (("chapter", chapter), ("section", section), ("subsection", "1"))
        host_path = state.find_section_path(section, chapter)
        assert host_path is not None
        actual_path = (*host_path, ("subsection", "1"))
        before = tree_ops.resolve_required(state.ir, actual_path)
        run = _run_process(amendment, parent, state=state)
        assert not run.surface.failed_operations
        (event,) = run.surface.mutation_events
        assert event.outcome == "applied" and event.resolved_target_path == actual_path
        (result,) = writes
        writes.clear()
        assert result.disposition == "APPLIED" and result.landed_evidence is not None
        after_state = run.surface.result.output
        after = tree_ops.resolve_required(after_state.ir, actual_path)
        assert after != before
        assert tree_ops.replace_at_required(after_state.ir, actual_path, before) == state.ir
        receipt = result.landed_evidence.receipt
        assert receipt.bound_target_path == target_path
        assert receipt.landed_primary_path == target_path or receipt.landed_primary_path == (*target_path, ("content", ""))
        assert receipt.replaced_paths == (receipt.landed_primary_path,)
        assert not receipt.recovery_rule_ids and not receipt.migration_rule_ids
        assert result.landed_evidence.audit.audit_status == "clean"
        landed = receipt.landed_primary_path
        assert landed is not None
        key = receipt_address_string(landed)
        actual_landed = (*actual_path, *landed[len(target_path):])
        assert receipt.pre_hashes[key] == structural_subtree_hash(tree_ops.resolve_required(state.ir, actual_landed))
        assert receipt.post_hashes[key] == structural_subtree_hash(tree_ops.resolve_required(after_state.ir, actual_landed))

        if amendment == "2005/772":
            assert "Sama tiedusteluvelvollisuus on poliisimiehellä" in irnode_to_text(before)
            raw = get_corpus().read_source(amendment)
            assert raw is not None
            source_nodes = etree.fromstring(raw).xpath(
                "//*[local-name()='section']/*[local-name()='subsection']/*[local-name()='content']/*[local-name()='p']"
            )
            assert isinstance(source_nodes, list)
            (source_node,) = source_nodes
            assert isinstance(source_node, etree._Element)
            source_text = source_node.xpath("string(.)")
            assert isinstance(source_text, str)
            assert irnode_to_text(after) == " ".join(source_text.split())
        else:
            assert [child.label for child in after.children if child.kind is IRNodeKind.PARAGRAPH] == [
                str(index) for index in range(1, 9)
            ]
        state = after_state


@pytest.fixture
def part_chapter_insert_host(monkeypatch: pytest.MonkeyPatch) -> None:
    # Keep the archived Insert source and exercise the Outside route with an
    # explicitly synthetic parent topology carrying its §4 under part/chapter.
    from_xml = StatuteContext.from_xml
    parent_xml = get_corpus().read_source("2020/87")
    assert parent_xml is not None

    def with_part_chapter(cls: type[StatuteContext], xml_bytes: bytes, *args: Any, **kwargs: Any) -> StatuteContext:
        context = from_xml(xml_bytes, *args, **kwargs)
        if xml_bytes != parent_xml:
            return context
        state = ReplayState(ir=context.base_ir)
        (host_path,) = section_paths_for_label(state.provision_index, "4")
        host = state.resolve(host_path)
        assert host is not None
        chapter = IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(host,))
        part = IRNode(kind=IRNodeKind.PART, label="1", children=(chapter,))
        return dataclasses.replace(context, base_ir=tree_ops.insert_sorted_required(
            tree_ops.remove_at_required(context.base_ir, host_path), (), part,
        ))

    monkeypatch.setattr(StatuteContext, "from_xml", classmethod(with_part_chapter))


@pytest.mark.usefixtures("part_chapter_insert_host")
def test_strict_subsection_insert_refuses_ambiguous_live_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    strict = StrictProfile(name="strict")
    requests: list[ApplyResolvedOpRequest] = []

    def record_apply(request: ApplyResolvedOpRequest, sinks: ApplyResolvedOpSinks) -> ApplyResolvedOpResult:
        requests.append(request)
        return apply_resolved_op_with_audit(request, sinks)

    monkeypatch.setattr(apply_ops_executor, "apply_resolved_op_with_audit", record_apply)
    _run_process("2020/326", "2020/87", strict_profile=strict)
    (request,) = requests
    target = LegalAddress(path=(("part", "1"), ("chapter", "1"), ("section", "4"), ("subsection", "2")))
    assert request.rop.resolved_target_address == target
    assert request.rop.resolved_action_type == "INSERT"
    archived_payload = request.rop.resolved_amend_sub_ir()
    assert archived_payload is not None
    archived_text = irnode_to_text(archived_payload)
    assert archived_text.startswith("Koekohtaista osallistumismaksua ei kuitenkaan peritä")
    (host_path,) = section_paths_for_label(request.state.provision_index, "4")
    host = tree_ops.resolve_required(request.state.ir, host_path)
    assert [child.label for child in host.children if child.kind is IRNodeKind.SUBSECTION] == ["1"]

    def with_occupants(*occupants: IRNode) -> ReplayState:
        section = tree_ops.with_children(host, (*host.children, *occupants))
        return request.state.with_ir(tree_ops.replace_at_required(request.state.ir, host_path, section))

    first = IRNode(
        kind=IRNodeKind.SUBSECTION, label="2",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="first competing fixture moment"),),
    )
    placeholder = IRNode(kind=IRNodeKind.SUBSECTION, label="2", attrs={"lawvm_repeal_placeholder": "1"})
    reason = "subsection_insert_target_ambiguous"

    def assert_failed_event(event: ApplyMutationEvent, reason_code: str) -> None:
        assert event.outcome == "failed" and event.reason_code == reason_code
        assert event.resolved_target_path == target.path
        assert not mutation_event_touched_paths(event)
        assert not event.replaced_coordinates and not event.declared_allowances

    for state, labels, recovery in (
        (request.state, ["1", "2"], None),
        (with_occupants(first), ["1", "2", "3"], "subsection_insert_renumber"),
        (with_occupants(placeholder), ["1", "2"], "subsection_insert_repeal_placeholder_replace"),
    ):
        events: list[ApplyMutationEvent] = []
        findings: list[Finding] = []
        pathologies: list[SourcePathology] = []
        sinks = ApplyResolvedOpSinks(
            failed_ops_out=[], findings_out=findings, mutation_events_out=events, source_pathologies_out=pathologies,
        )
        result = apply_resolved_op_with_audit(dataclasses.replace(request, state=state), sinks)
        written_host = tree_ops.resolve_required(result.state.ir, host_path)
        subsections = [child for child in written_host.children if child.kind is IRNodeKind.SUBSECTION]
        assert [child.label for child in subsections] == labels
        assert [p.detail["recovery_kind"] for p in pathologies] == ([recovery] if recovery else [])
        assert not result.migration_events
        (event,) = events
        if recovery == "subsection_insert_repeal_placeholder_replace":
            assert result.disposition == "APPLY_FAILED" and result.state.ir is state.ir
            assert result.landed_evidence is None
            assert not sinks.write_receipts_out and not sinks.write_audits_out
            assert_failed_event(event, "subsection_target_exists_apply_failed")
        else:
            assert result.disposition == "APPLIED" and result.landed_evidence is not None
            assert irnode_to_text(subsections[1]) == archived_text
            if recovery == "subsection_insert_renumber":
                assert irnode_to_text(subsections[2]) == irnode_to_text(first)
            assert len(sinks.write_receipts_out) == len(sinks.write_audits_out) == 1
            assert event.outcome == "applied"
            assert {f.kind for f in findings if f.blocking} >= {
                "EVID.REPLAY_AUTHORIZATION_PROOF_REQUIRED", "APPLY.RECOVERED_OP_REJECTED_IN_STRICT",
            }

    for raw_label in ("2", "2)"):
        second = IRNode(
            kind=IRNodeKind.SUBSECTION, label=raw_label,
            children=(IRNode(kind=IRNodeKind.CONTENT, text="second competing fixture moment"),),
        )
        state = with_occupants(first, second)
        attempt = dataclasses.replace(request, state=state)
        failures: list[FailedOp] = []
        events = []
        findings = []
        pathologies = []
        sinks = ApplyResolvedOpSinks(
            failed_ops_out=failures, findings_out=findings, mutation_events_out=events, source_pathologies_out=pathologies,
        )
        for outputs in (sinks, ApplyResolvedOpSinks()):
            result = apply_resolved_op_with_audit(attempt, outputs)
            assert result.disposition == "APPLY_FAILED" and result.state.ir is state.ir
            assert result.landed_evidence is None and result.rejected_landed_write is None
            assert not outputs.write_receipts_out and not outputs.write_audits_out and not result.migration_events
        (failed,) = failures
        assert failed.reason_code == reason and "2 direct subsection occurrences" in failed.reason
        (event,) = events
        assert_failed_event(event, reason)
        assert not pathologies and not findings

        run = _run_process("2020/326", "2020/87", strict_profile=strict, state=state)
        assert requests[-1].rop.resolved_target_address == target
        assert requests[-1].rop.resolved_amend_sub_ir() == archived_payload
        assert run.surface.result.output.ir is state.ir
        assert not run.surface.legal_operations and not run.surface.result.migration_events
        (failed,) = run.surface.failed_operations
        assert failed.reason_code == reason
        (event,) = run.surface.mutation_events
        assert_failed_event(event, reason)
        (finding,) = (f for f in run.surface.result.findings() if f.kind == "APPLY.FAILED_OPERATION")
        assert finding.blocking and finding.detail["reason_code"] == reason

    # Exercise a historical merge base with an empty target slot. The live
    # input, not that replacement base, still owns the occupancy decision.
    monkeypatch.setattr(apply_subsection_dispatch, "_expired_temporary_section_merge_base", lambda **_: host)
    rebased = apply_resolved_op_with_audit(attempt, ApplyResolvedOpSinks())
    assert rebased.disposition == "APPLY_FAILED" and rebased.state.ir is state.ir
    assert rebased.landed_evidence is None and not rebased.migration_events


def test_strict_item_insert_refuses_ambiguous_live_parent_or_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts: list[ApplyResolvedOpRequest] = []

    def observe(request: ApplyResolvedOpRequest, sinks: ApplyResolvedOpSinks) -> ApplyResolvedOpResult:
        if request.rop.is_insert_action:
            attempts.append(request)
        return apply_resolved_op_with_audit(request, sinks)

    monkeypatch.setattr(apply_ops_executor, "apply_resolved_op_with_audit", observe)
    strict = StrictProfile(name="strict")
    _run_process("2025/860", "2002/672", strict_profile=strict)
    (request,) = attempts
    target = LegalAddress(path=(("chapter", "1"), ("section", "1"), ("subsection", "2"), ("item", "60")))
    assert request.rop.resolved_target_address == target
    payload = request.rop.resolved_amend_sub_ir()
    assert payload is not None
    (host_path,) = section_paths_for_label(request.state.provision_index, "1")
    host = tree_ops.resolve_unique_raw_occurrence(request.state.ir, host_path)
    item = IRNode(kind=IRNodeKind.PARAGRAPH, label="1", text="existing item")
    vacancy = IRNode(kind=IRNodeKind.SUBSECTION, label="2", children=(item,))
    placeholder = IRNode(kind=IRNodeKind.PARAGRAPH, label="60", attrs={"lawvm_repeal_placeholder": "1"})
    other = IRNode(kind=IRNodeKind.PARAGRAPH, label="60)", text="competing item")
    for subsections, reason in (
        ((vacancy,), None),
        ((vacancy, dataclasses.replace(vacancy, label="2)")), "item_insert_parent_ambiguous"),
        ((tree_ops.with_children(vacancy, (item, placeholder, other)),), "item_insert_target_ambiguous"),
    ):
        section = tree_ops.with_children(host, (*host.children, *subsections))
        state = request.state.with_ir(tree_ops.replace_at_required(request.state.ir, host_path, section))
        attempts.clear()
        surface = _run_process("2025/860", "2002/672", strict_profile=strict, state=state).surface
        assert type(surface.result) is FinlandProcessPhaseResult
        (partition,) = surface.result.parser_operation_partition_results
        assert type(partition) is ParserOperationOutsideFamilyAgreement
        (_, checked_insert) = partition.normalized_operations
        assert checked_insert.lo is not None and checked_insert.lo.target == target
        (attempt,) = attempts
        assert attempt.state.ir is state.ir
        assert attempt.rop.resolved_target_address == target
        assert attempt.rop.resolved_amend_sub_ir() == payload
        if reason is None:
            (operation,) = surface.legal_operations
            assert operation.action is StructuralAction.INSERT
            assert operation.target == LegalAddress(path=(*target.path[:-1], ("paragraph", "60")))
            continue

        assert surface.result.output.ir is state.ir
        assert not surface.legal_operations and not surface.result.migration_events
        prior_failure, failure = surface.failed_operations
        assert prior_failure.target_item == "59" and prior_failure.reason_code == "item_label_gap"
        assert failure.target_item == "60" and failure.reason_code == reason
        _, event = surface.mutation_events
        assert event.outcome == "failed" and event.reason_code == reason
        assert not mutation_event_touched_paths(event)
        assert not event.replaced_coordinates and not event.declared_allowances
        (finding,) = (
            row for row in surface.result.findings()
            if row.kind == "APPLY.FAILED_OPERATION" and row.detail["reason_code"] == reason
        )
        assert finding.blocking


@pytest.mark.usefixtures("part_chapter_insert_host")
def test_outside_forwarding_checks_full_insert_host_with_caller_capture(monkeypatch: pytest.MonkeyPatch) -> None:
    strict = StrictProfile(name="strict")
    honest = _run_process("2020/326", "2020/87", strict_profile=strict)
    assert type(honest.surface.result) is FinlandProcessPhaseResult
    (agreement,) = honest.surface.result.parser_operation_partition_results
    assert type(agreement) is ParserOperationOutsideFamilyAgreement
    (operation,) = agreement.normalized_operations
    assert operation.lo is not None
    assert operation.lo.target == LegalAddress(path=(("part", "1"), ("chapter", "1"), ("section", "4"), ("subsection", "2")))
    (emitted,) = honest.surface.legal_operations
    assert emitted.action is StructuralAction.INSERT and emitted.target == operation.lo.target
    assert len(honest.surface.mutation_events) == 1

    inputs = agreement.evidence.inputs
    capture = inputs.normalization_capture
    assert capture is not None and capture.operation_occurrences[0] is operation.lo
    stage = inputs.normalization
    for ops, subject, detail in (
        ((), "original_operations[0]", "has no corresponding normalized occurrence"),
        ((operation, operation), "normalized_operations[1]", "repeats original occurrence 0"),
    ):
        offered = dataclasses.replace(
            stage, ops=ops, normalized_operation_value_roots=tuple(_amendment_op_value_root(op) for op in ops),
        )
        checked = check_parser_operation_partition(
            inputs=dataclasses.replace(inputs, normalization=offered),
            proposal=propose_parser_operation_partition(
                parse_result=inputs.parse_result, original_product=stage.original_legal_operation_product,
                normalized_operations=ops,
            ),
            producer_capture=capture,
        )
        assert type(checked) is ParserOperationPartitionDisagreement
        assert checked.evidence.original_check == agreement.evidence.original_check
        assert checked.evidence.receiving_check == agreement.evidence.receiving_check
        assert checked.evidence.eligibility_check == agreement.evidence.eligibility_check
        assert checked.evidence.inputs.descendant_context is inputs.descendant_context
        assert checked.evidence.inputs.normalization_capture is capture
        assert any(
            finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
            and finding.subject == subject and detail in finding.detail
            for finding in checked.findings
        )

    normalize = ProcessFrontendNormalizationContext.run

    def erase_scope(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
        stage = normalize(self)
        (offered,) = stage.ops
        lo = offered.lo
        assert lo is not None
        unscoped_lo = dataclasses.replace(
            lo, target=LegalAddress(path=(("section", "4"), ("subsection", "2"))),
            scope_confidence=None, provenance_tags=(),
        )
        unscoped = dataclasses.replace(
            offered, lo=unscoped_lo, target_selector=TargetSelectorCodecV1.from_legacy(_lo_target_record(unscoped_lo)),
            scope_confidence=None, scope_provenance_tags=(),
        )
        return dataclasses.replace(stage, ops=(unscoped,), normalized_operation_value_roots=(_amendment_op_value_root(unscoped),))

    monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", erase_scope)
    refused = _run_process("2020/326", "2020/87", strict_profile=strict)
    assert type(refused.surface.result) is FinlandProcessPhaseResult
    (partition,) = refused.surface.result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    (finding,) = partition.findings
    assert finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
    assert finding.subject == "normalized_operations[0]"
    assert "differs from the checked section host" in finding.detail
    assert not refused.surface.legal_operations and not refused.surface.mutation_events
    evidence = partition.evidence
    rechecked = check_parser_operation_partition(
        inputs=dataclasses.replace(evidence.inputs, normalization_capture=None),
        proposal=evidence.proposal,
    )
    assert type(rechecked) is ParserOperationPartitionDisagreement
    assert rechecked.findings == partition.findings


@pytest.mark.parametrize(("alteration", "diagnostic"), (
    (None, None),
    ("wrong-host", "differs from the checked section host"),
    ("wrong-citation", "differs from the checked Insert occurrence citation"),
))
def test_archived_section_host_insert_checks_cited_version_provenance(
    monkeypatch: pytest.MonkeyPatch, alteration: str | None, diagnostic: str | None,
) -> None:
    target = LegalAddress(path=(
        ("part", "1"), ("chapter", "1"), ("section", "3"), ("subsection", "1"), ("item", "5a"),
    ))
    if alteration is not None:
        normalize = ProcessFrontendNormalizationContext.run

        def alter(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
            stage = normalize(self)
            operations = list(stage.ops)
            offered = copy.copy(operations[7])
            assert offered.lo is not None and offered.lo.target == target
            if alteration == "wrong-host":
                offered.lo = dataclasses.replace(offered.lo, target=LegalAddress(path=(
                    ("part", "2"), *target.path[1:],
                )))
                offered.target_selector = TargetSelectorCodecV1.from_legacy(_lo_target_record(offered.lo))
            else:
                # A real act in the same chain, but not the source-last citation.
                offered.target_version_statute_id = "2014/1430"
            operations[7] = offered
            return dataclasses.replace(
                stage, ops=tuple(operations),
                normalized_operation_value_roots=tuple(_amendment_op_value_root(op) for op in operations),
            )

        monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", alter)

    run = _run_process("2021/730", "2013/588")
    (receiving,) = run.receiving
    assert type(receiving) is FinlandParserDenominatorReceivingAgreement
    assert type(run.surface.result) is FinlandProcessPhaseResult
    (partition,) = run.surface.result.parser_operation_partition_results
    if diagnostic is None:
        assert type(partition) is ParserOperationOutsideFamilyAgreement
        checked = partition.normalized_operations[7]
        assert checked.lo is not None and checked.lo.action is StructuralAction.INSERT
        assert checked.lo.target == target and checked.target_version_statute_id == "2019/108"
        assert checked.lo.target_version_dependency is None
        evidence = partition.evidence
        assert type(check_parser_operation_partition(
            inputs=evidence.inputs, proposal=evidence.proposal,
            producer_capture=evidence.inputs.normalization_capture,
        )) is ParserOperationOutsideFamilyAgreement
    else:
        assert type(partition) is ParserOperationPartitionDisagreement
        (finding,) = partition.findings
        assert finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
        assert finding.subject == "normalized_operations[7]" and diagnostic in finding.detail
        (block,) = (f for f in run.surface.result.findings() if f.stage == "parser_operation_partition")
        assert block.blocking and not run.surface.mutation_events


@pytest.mark.parametrize(("alteration", "diagnostic"), (
    (None, None),
    ("wrong-citation", "differs from the checked Insert occurrence citation"),
    ("ambiguous-citation", "has no unique binding on the checked Insert occurrence"),
    ("wrong-host", "differs from the checked section host"),
    ("dependency", "differs from the checked section host"),
    ("date", "differs from the checked section host"),
))
def test_archived_single_citation_insert_requires_exact_correspondence(
    monkeypatch: pytest.MonkeyPatch, alteration: str | None, diagnostic: str | None,
) -> None:
    from lawvm.core.ir import TargetVersionDependency
    from lawvm.finland import parser_operation_partition_check
    from lawvm.finland.johtolause.lexicon import Token
    from lawvm.finland.johtolause.surface_model import SurfaceTargetVersionBinding
    from lawvm.finland.source_language import FI_TARGET_VERSION_BINDING_RULE_ID

    target = LegalAddress(path=(
        ("part", "1"), ("chapter", "1"), ("section", "3"), ("subsection", "1"), ("item", "27a"),
    ))
    apply = process_pipeline._apply_ops_to_tree_typed
    apply_requests: list[ApplyOpsRequest] = []

    def observe_apply(request: ApplyOpsRequest, sinks: ApplyOpsSinks) -> ReplayState:
        apply_requests.append(request)
        return apply(request, sinks)

    monkeypatch.setattr(process_pipeline, "_apply_ops_to_tree_typed", observe_apply)
    if alteration == "ambiguous-citation":
        extract = parser_operation_partition_check.extract_target_version_bindings

        def ambiguous(tokens: list[Token]) -> tuple[SurfaceTargetVersionBinding, ...]:
            bindings = extract(tokens)
            (section_citation,) = (binding for binding in bindings if "3" in binding.target_labels)
            # Supply a second typed binding at the independent receiver. Leave the
            # archived acquisition and its original, singleton offer untouched.
            return (*bindings, dataclasses.replace(
                section_citation, cited_statute_id="2017/590", cited_statute_chain=("2017/590",),
            ))

        monkeypatch.setattr(parser_operation_partition_check, "extract_target_version_bindings", ambiguous)
    elif alteration is not None:
        normalize = ProcessFrontendNormalizationContext.run

        def alter(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
            stage = normalize(self)
            offered = copy.copy(stage.ops[8])
            lo = offered.lo
            assert lo is not None and lo.target == target and lo.source is not None
            assert offered.target_version_statute_id == "2014/1430" and lo.target_version_dependency is None
            if alteration == "wrong-citation":
                offered.target_version_statute_id = "2017/590"
            elif alteration == "wrong-host":
                offered.lo = dataclasses.replace(lo, target=LegalAddress(path=(("part", "2"), *target.path[1:])))
                offered.target_selector = TargetSelectorCodecV1.from_legacy(_lo_target_record(offered.lo))
            elif alteration == "dependency":
                offered.lo = dataclasses.replace(lo, target_version_dependency=TargetVersionDependency(
                    source_statute_id="2014/1430", target=LegalAddress(path=target.path[:3]),
                    rule_id=FI_TARGET_VERSION_BINDING_RULE_ID, source_span=(1, 2),
                ))
            else:
                assert alteration == "date"
                offered.lo = dataclasses.replace(lo, source=dataclasses.replace(lo.source, effective="2019-02-02"))
            ops = (*stage.ops[:8], offered, *stage.ops[9:])
            return dataclasses.replace(
                stage, ops=ops, normalized_operation_value_roots=tuple(_amendment_op_value_root(op) for op in ops),
            )

        monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", alter)

    run = _run_process("2019/108", "2013/588")
    (receiving,) = run.receiving
    assert type(receiving) is FinlandParserDenominatorReceivingAgreement
    assert type(run.surface.result) is FinlandProcessPhaseResult
    (partition,) = run.surface.result.parser_operation_partition_results
    if diagnostic is None:
        assert type(partition) is ParserOperationOutsideFamilyAgreement
        offered = partition.normalized_operations[8]
        lo = offered.lo
        assert lo is not None and lo.action is StructuralAction.INSERT and lo.target == target
        assert offered.target_version_statute_id == "2014/1430" and lo.target_version_dependency is None
        assert lo.source is not None and lo.source.effective == "2019-02-01"
        (request,) = apply_requests
        assert any(op is offered for op in request.ops)
        assert any(resolved.op_id == "op_8" for resolved in request.resolved)
    else:
        assert type(partition) is ParserOperationPartitionDisagreement
        (finding,) = partition.findings
        assert finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
        assert finding.subject == "normalized_operations[8]" and diagnostic in finding.detail
        (block,) = (f for f in run.surface.result.findings() if f.stage == "parser_operation_partition")
        assert block.blocking and block.detail["strict_disposition"] == "block"
        assert not apply_requests and not run.surface.legal_operations and not run.surface.mutation_events


@pytest.mark.usefixtures("part_chapter_insert_host")
def test_strict_outside_dispatch_blocks_missing_insert_after_normalization_capture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    normalize = ProcessFrontendNormalizationContext.run
    honest: list[FrontendNormalizationResult] = []
    captures: list[FrontendNormalizationCapture] = []

    def omit_insert(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
        stage = normalize(self)
        assert len(stage.ops) == len(stage.normalized_operation_value_roots) == 1
        honest.append(stage)
        return dataclasses.replace(stage, ops=(), normalized_operation_value_roots=())

    monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", omit_insert)
    run = _run_process(
        "2020/326", "2020/87", strict_profile=StrictProfile(name="strict"), normalization_capture_out=captures,
    )
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    assert type(partition.evidence.original_check) is OriginalLegalOperationCheckAgreement
    assert type(partition.evidence.receiving_check) is FinlandParserDenominatorReceivingAgreement
    assert type(partition.evidence.eligibility_check) is FinlandParserDenominatorEligibilityAgreement
    (stage,) = honest
    (capture,) = captures
    inputs = partition.evidence.inputs
    assert inputs.normalization.original_legal_operation_product is stage.original_legal_operation_product
    assert inputs.normalization_capture is capture
    assert capture.source_revision is inputs.source_revision and capture.context is inputs.descendant_context
    assert capture.operation_occurrences[0] is stage.ops[0].lo
    assert capture.operation_value_roots == stage.normalized_operation_value_roots
    assert inputs.normalization.ops == inputs.normalization.normalized_operation_value_roots == ()
    (missing,) = partition.findings
    assert (missing.code, missing.subject) == (
        ParserOperationPartitionCheckCode.NORMALIZED_OPERATION, "original_operations[0]",
    )
    assert "has no corresponding normalized occurrence for its checked section host" in missing.detail
    (block,) = (finding for finding in result.findings() if finding.stage == "parser_operation_partition")
    assert block.blocking and block.detail["strict_disposition"] == "block"
    assert "has no corresponding normalized occurrence" in block.detail["details"][0]
    assert not run.surface.legal_operations and not run.surface.mutation_events


def test_predecessor_citation_subject_distinguishes_heading_section_and_intro() -> None:
    from lawvm.finland.johtolause.lexer import tokenize
    from lawvm.finland.johtolause.scan import (
        extract_target_version_bindings,
        target_version_binding_names_section_heading,
    )

    for subject, names_heading in (
        ("7 b §:n otsikko", True), ("7 b §", False), ("7 b §:n johdantokappale", False),
    ):
        tokens = tokenize(f"sellaisena kuin se on {subject} laissa 844/2019, ja")
        (binding,) = extract_target_version_bindings(tokens)
        assert binding.target_labels == ("7b",) and binding.cited_statute_id == "2019/844"
        assert target_version_binding_names_section_heading(tokens, binding) is names_heading


def _recapture_descendant_chapter(
    stage: FrontendNormalizationResult, index: int, chapter: str,
) -> FrontendNormalizationResult:
    operation = stage.ops[index]
    assert operation.lo is not None and operation.scope_confidence is not None
    assert type(operation.lo.scope_confidence) is ScopeConfidence
    offered = copy.copy(operation)
    offered.lo = dataclasses.replace(
        operation.lo,
        target=dataclasses.replace(
            operation.lo.target,
            path=tuple(
                (kind, chapter if kind == "chapter" else label)
                for kind, label in operation.lo.target.path
            ),
        ),
        scope_confidence=dataclasses.replace(operation.lo.scope_confidence, resolved_chapter=chapter),
    )
    offered.scope_confidence = dataclasses.replace(operation.scope_confidence, resolved_chapter=chapter)
    offered.target_selector = dataclasses.replace(
        operation.target_selector,
        scope=dataclasses.replace(
            operation.target_selector.scope,
            path=tuple(
                dataclasses.replace(step, label=chapter) if step.kind == "chapter" else step
                for step in operation.target_selector.scope.path
            ),
        ),
    )
    roots = stage.normalized_operation_value_roots
    offered_root = _amendment_op_value_root(offered)
    assert offered_root != roots[index]
    return dataclasses.replace(
        stage, ops=(*stage.ops[:index], offered, *stage.ops[index + 1:]),
        normalized_operation_value_roots=(*roots[:index], offered_root, *roots[index + 1:]),
    )


def test_partition_refuses_coherent_wrong_descendant_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = get_corpus().read_source("2016/1397")
    assert base is not None
    chapters = etree.fromstring(base).xpath('//*[@eId="part_2__chp_9"]')
    assert isinstance(chapters, list) and len(chapters) == 1
    normalize = ProcessFrontendNormalizationContext.run
    originals: list[LegalOperation] = []

    def alter_scope(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
        stage = normalize(self)
        intro = stage.ops[12]
        original = stage.original_legal_operation_product.operations[12]
        assert intro.lo is not None
        assert intro.lo.target == LegalAddress(
            path=(("part", "2"), ("chapter", "10"), ("section", "80"), ("subsection", "1")),
            special=FacetKind.INTRO,
        )
        originals.append(original)
        return _recapture_descendant_chapter(stage, 12, "9")

    monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", alter_scope)
    run = _run_process("2021/499", "2016/1397", strict_profile=StrictProfile(name="strict"))
    (clause,) = run.receiving
    assert type(clause) is FinlandParserDenominatorReceivingAgreement
    assert clause.selection_disposition is FinlandParserDenominatorSelectionDisposition.SELECTED
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    stage = partition.evidence.inputs.normalization
    (original,) = originals
    assert stage.original_legal_operation_product.operations[12] is original
    offered = stage.ops[12]
    assert offered.lo is not None and offered.lo.action is original.action
    assert offered.lo.target.special is original.target.special is FacetKind.INTRO
    assert offered.lo.payload is original.payload
    assert offered.lo.parse_witness is original.parse_witness
    assert offered.lo.producer_occurrence_derivation is original.producer_occurrence_derivation
    assert [(finding.code, finding.subject) for finding in partition.findings] == [
        (ParserOperationPartitionCheckCode.NORMALIZED_OPERATION, "normalized_operations[12]"),
        (ParserOperationPartitionCheckCode.WITHHELD_ANNEX_EFFECT, "replace appendix:E/item:2"),
        (ParserOperationPartitionCheckCode.WITHHELD_ANNEX_EFFECT, "insert appendix:F"),
    ]
    assert len(stage.original_legal_operation_product.operations) == 30
    assert len(stage.ops) == 28
    assert [effect.instruction.sequence for effect in partition.checked_withheld_annex_effects] == [22, 29]
    (blocking,) = (f for f in result.findings() if f.stage == "parser_operation_partition")
    assert blocking.kind == "ELAB.STRICT_REJECTED_OPERATION"
    assert blocking.blocking and blocking.detail["strict_disposition"] == "block"
    assert not run.surface.legal_operations and not run.surface.mutation_events


@pytest.mark.parametrize("offer", ("marked", "metadata_free", "selector_only", "replacement_capture"))
def test_outside_forwarding_refuses_wrong_chapter_only_descendant_scope(
    monkeypatch: pytest.MonkeyPatch, offer: str,
) -> None:
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot

    strict = StrictProfile(name="strict")
    honest = _run_process("2022/1313", "2004/1287", strict_profile=strict)
    honest_result = honest.surface.result
    assert type(honest_result) is FinlandProcessPhaseResult
    (agreement,) = honest_result.parser_operation_partition_results
    assert type(agreement) is ParserOperationOutsideFamilyAgreement
    (operation,) = agreement.normalized_operations
    assert operation.lo is not None
    assert operation.lo.target == LegalAddress(path=(("chapter", "1"), ("section", "2"), ("subsection", "2")))
    normalize = ProcessFrontendNormalizationContext.run
    snapshots: list[tuple[ImmutableIRStateSnapshot, ImmutableIRStateSnapshot, int]] = []

    def alter_scope(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
        assert self.base_ir is not None
        snapshots.append((
            ImmutableIRStateSnapshot(exclusively_owned_root=self.base_ir),
            ImmutableIRStateSnapshot(exclusively_owned_root=self.state.ir),
            self.state.revision,
        ))
        honest_stage = normalize(self)
        stage = _recapture_descendant_chapter(honest_stage, 0, "2")
        (offered,) = stage.ops
        if offer == "selector_only":
            offered.lo = honest_stage.ops[0].lo
        if offer != "marked":
            assert offered.lo is not None
            offered.lo = dataclasses.replace(
                offered.lo,
                scope_confidence=None,
                provenance_tags=tuple(
                    tag for tag in offered.lo.provenance_tags if tag != BASE_UNIQUE_DESCENDANT_SCOPE_TAG
                ),
            )
            offered.scope_provenance_tags = ()
            offered.scope_confidence = None
        return dataclasses.replace(
            stage, normalized_operation_value_roots=(_amendment_op_value_root(offered),),
        )

    def forbidden_apply(*args: object, **kwargs: object) -> None:
        pytest.fail("process invoked apply after receiving the wrong chapter offer")

    monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", alter_scope)
    if offer == "replacement_capture":
        from lawvm.finland.parser_operation_partition import ParserOperationPartitionProposal
        from lawvm.finland.parser_operation_partition_check import (
            ParserOperationPartitionInputs,
            ParserOperationPartitionResult,
        )

        check = process_pipeline.check_parser_operation_partition

        def substitute_capture(
            *,
            inputs: ParserOperationPartitionInputs,
            proposal: ParserOperationPartitionProposal,
            producer_capture: FrontendNormalizationCapture | None,
        ) -> ParserOperationPartitionResult:
            assert producer_capture is not None and inputs.normalization_capture is producer_capture
            (op,) = inputs.normalization.ops
            assert op.lo is not None
            offered_capture = dataclasses.replace(
                producer_capture,
                operation_occurrences=(op.lo,),
                operation_value_roots=inputs.normalization.normalized_operation_value_roots,
            )
            return check(
                inputs=dataclasses.replace(inputs, normalization_capture=offered_capture),
                proposal=proposal,
                producer_capture=producer_capture,
            )

        monkeypatch.setattr(process_pipeline, "check_parser_operation_partition", substitute_capture)
    monkeypatch.setattr(process_pipeline, "_apply_ops_to_tree_typed", forbidden_apply)
    run = _run_process("2022/1313", "2004/1287", strict_profile=strict)
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    (finding,) = partition.findings
    assert finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
    assert finding.subject == "normalized_operations[0]"
    (blocking,) = (f for f in result.findings() if f.stage == "parser_operation_partition")
    assert blocking.kind == "ELAB.STRICT_REJECTED_OPERATION"
    assert blocking.blocking and blocking.detail["strict_disposition"] == "block"
    stage = partition.evidence.inputs.normalization
    (original,) = stage.original_legal_operation_product.operations
    (offered,) = stage.ops
    assert original.target == LegalAddress(path=(("section", "2"), ("subsection", "2")))
    assert offered.lo is not None
    assert offered.lo.payload is original.payload
    assert offered.lo.parse_witness is original.parse_witness
    assert offered.lo.producer_occurrence_derivation is original.producer_occurrence_derivation
    assert offered.lo.source == operation.lo.source
    ((base, live, revision),) = snapshots
    rechecked = recheck_parser_operation_partition(
        partition.evidence, base_state=base, input_state=live, input_revision=revision,
    )
    assert type(rechecked) is ParserOperationPartitionDisagreement
    assert rechecked.findings == partition.findings
    assert not run.surface.legal_operations and not run.surface.mutation_events


def test_outside_scope_witness_does_not_transfer_to_equal_occurrence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    normalize = ProcessFrontendNormalizationContext.run

    def substitute_occurrence(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
        stage = normalize(self)
        ordinary, *tail = stage.ops
        assert ordinary.lo is not None and ordinary.lo.parse_witness is not None
        assert ordinary.lo.target == LegalAddress(path=(("chapter", "3"), ("section", "21")))
        original = stage.original_legal_operation_product.operations[0]
        assert original.target == LegalAddress(path=(("section", "21"),))
        assert ordinary.lo.parse_witness is original.parse_witness
        offered = copy.copy(ordinary)
        different_occurrence = dataclasses.replace(ordinary.lo.parse_witness)
        assert different_occurrence is not original.parse_witness
        offered.lo = dataclasses.replace(ordinary.lo, parse_witness=different_occurrence)
        assert _amendment_op_value_root(offered) == stage.normalized_operation_value_roots[0]
        return dataclasses.replace(stage, ops=(offered, *tail))

    monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", substitute_occurrence)
    run = _run_process("2018/1359", "2004/1287", strict_profile=StrictProfile(name="strict"))
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    (finding,) = partition.findings
    assert finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
    assert finding.subject == "normalized_operations[0]"
    assert not run.surface.legal_operations and not run.surface.mutation_events


def test_outside_ordinary_scope_recheck_needs_this_attempts_normalizer_capture() -> None:
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot

    slot = FinlandParentSourcePlanSlot(
        source_work_id="2018/1359",
        order_index=0,
        source_parent_id="2004/1287",
        effective_date="2019-01-01",
        edge_kind="oracle_amendedBy",
        source_formula_request=None,
    )
    captures: list[FrontendNormalizationCapture] = []
    run = _run_process(
        slot.source_work_id, slot.source_parent_id,
        parent_source_slot=slot, normalization_capture_out=captures,
    )
    (capture,) = captures
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (agreement,) = result.parser_operation_partition_results
    assert type(agreement) is ParserOperationOutsideFamilyAgreement
    evidence = agreement.evidence
    assert evidence.inputs.normalization_capture is capture
    assert agreement.original_operations[0].target == LegalAddress(path=(("section", "21"),))
    operation = agreement.normalized_operations[0].lo
    assert operation is not None
    assert operation.target == LegalAddress(path=(("chapter", "3"), ("section", "21")))
    assert BASE_UNIQUE_DESCENDANT_SCOPE_TAG not in operation.provenance_tags

    other_captures: list[FrontendNormalizationCapture] = []
    _run_process(
        slot.source_work_id, slot.source_parent_id,
        parent_source_slot=slot, normalization_capture_out=other_captures,
    )
    (wrong_attempt,) = other_captures
    assert wrong_attempt.source_slot is slot
    assert wrong_attempt.source_revision == capture.source_revision
    assert wrong_attempt.operation_value_roots == capture.operation_value_roots
    assert wrong_attempt.original_product is not capture.original_product

    context = capture.context
    base = ImmutableIRStateSnapshot(exclusively_owned_root=context.base_ir)
    live = ImmutableIRStateSnapshot(exclusively_owned_root=context.live_ir)
    for expected in (capture, None, wrong_attempt):
        fresh = recheck_parser_operation_partition(
            evidence, base_state=base, input_state=live, input_revision=context.live_revision,
            source_slot=slot, producer_capture=expected,
        )
        if expected is capture:
            assert type(fresh) is ParserOperationOutsideFamilyAgreement
        else:
            assert type(fresh) is ParserOperationPartitionDisagreement
            assert (fresh.findings[0].code, fresh.findings[0].subject) == (
                ParserOperationPartitionCheckCode.NORMALIZED_OPERATION, "normalized_operations[0]",
            )


def test_outside_unscoped_output_without_original_occurrence_needs_capture() -> None:
    from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot

    captures: list[FrontendNormalizationCapture] = []
    run = _run_process("2020/326", "2020/87", normalization_capture_out=captures)
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (agreement,) = result.parser_operation_partition_results
    assert type(agreement) is ParserOperationOutsideFamilyAgreement
    (honest,) = agreement.normalized_operations
    assert honest.lo is not None
    assert honest.lo.target == LegalAddress(path=(("section", "4"), ("subsection", "2")))
    offered = copy.copy(honest)
    offered.lo = dataclasses.replace(honest.lo, sequence=honest.lo.sequence + 1)
    assert all(op.sequence != offered.lo.sequence for op in agreement.original_operations)

    evidence = agreement.evidence
    stage = dataclasses.replace(
        evidence.inputs.normalization,
        ops=(offered,), normalized_operation_value_roots=(_amendment_op_value_root(offered),),
    )
    offered_evidence = dataclasses.replace(
        evidence,
        inputs=dataclasses.replace(evidence.inputs, normalization=stage, normalization_capture=None),
        proposal=dataclasses.replace(evidence.proposal, normalized_operations=stage.ops),
    )
    (capture,) = captures
    context = capture.context
    refused = recheck_parser_operation_partition(
        offered_evidence,
        base_state=ImmutableIRStateSnapshot(exclusively_owned_root=context.base_ir),
        input_state=ImmutableIRStateSnapshot(exclusively_owned_root=context.live_ir),
        input_revision=context.live_revision,
    )
    assert type(refused) is ParserOperationPartitionDisagreement
    (finding,) = refused.findings
    assert (finding.code, finding.subject) == (
        ParserOperationPartitionCheckCode.NORMALIZED_OPERATION, "normalized_operations[0]",
    )


@pytest.mark.parametrize("alteration", ("selector", "citation", "missing-citation"))
def test_partition_refuses_changed_cited_scope_offer(
    monkeypatch: pytest.MonkeyPatch, alteration: str,
) -> None:
    normalize = ProcessFrontendNormalizationContext.run

    def alter_selector(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
        result = normalize(self)
        cited = result.ops[1]
        assert cited.lo is not None
        assert cited.lo.target == LegalAddress(path=(("chapter", "10"), ("section", "153")))
        assert cited.target_version_statute_id == "2016/69"
        assert cited.target_selector.source_rule_id is None
        offered = copy.copy(cited)
        if alteration == "selector":
            offered.target_selector = dataclasses.replace(cited.target_selector, source_rule_id="changed-offer")
        else:
            offered.target_version_statute_id = "2016/70" if alteration == "citation" else None
        operations = (result.ops[0], offered, *result.ops[2:])
        return dataclasses.replace(
            result, ops=operations,
            normalized_operation_value_roots=tuple(_amendment_op_value_root(op) for op in operations),
        )

    monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", alter_selector)
    run = _run_process("2016/945", "2006/395", strict_profile=StrictProfile(name="strict"))
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    (finding,) = partition.findings
    assert finding.code is ParserOperationPartitionCheckCode.NORMALIZED_OPERATION
    assert finding.subject == "normalized_operations[1]"
    assert "cited-version correspondence requires the caller's exact normalization occurrence" in finding.detail
    assert not run.surface.legal_operations and not run.surface.mutation_events


@pytest.mark.parametrize("alteration", ("crossed", "missing", "duplicate", "reordered", "scope_erased"))
def test_partition_checks_withheld_annexes_against_fixed_originals(
    monkeypatch: pytest.MonkeyPatch, alteration: str,
) -> None:
    normalize = ProcessFrontendNormalizationContext.run
    honest_results: list[FrontendNormalizationResult] = []

    def alter_withholding(self: ProcessFrontendNormalizationContext) -> FrontendNormalizationResult:
        result = normalize(self)
        honest_results.append(result)
        row, annex = result.withheld_annex_effects
        match alteration:
            case "crossed":
                offered = (dataclasses.replace(annex, instruction=row.instruction),
                           dataclasses.replace(row, instruction=annex.instruction))
            case "missing":
                offered = (annex,)
            case "duplicate":
                offered = (row, row)
            case "reordered":
                offered = (annex, row)
            case "scope_erased":
                offered = (dataclasses.replace(row, instruction=dataclasses.replace(
                    row.instruction, target=LegalAddress(path=(("item", "2"),)),
                )), annex)
            case _:
                raise AssertionError(alteration)
        return dataclasses.replace(result, withheld_annex_effects=offered)

    monkeypatch.setattr(ProcessFrontendNormalizationContext, "run", alter_withholding)
    run = _run_process("2021/499", "2016/1397", strict_profile=StrictProfile(name="strict"))
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    original_check = partition.evidence.original_check
    assert type(original_check) is OriginalLegalOperationCheckAgreement
    (honest,) = honest_results
    assert original_check.operations is honest.original_legal_operation_product.operations
    assert partition.evidence.inputs.normalization.ops is honest.ops
    assert (len(original_check.operations), len(honest.ops)) == (30, 28)
    assert not partition.checked_withheld_annex_effects
    (finding,) = partition.findings
    assert finding.code is ParserOperationPartitionCheckCode.WITHHELD_ANNEX_CORRESPONDENCE
    assert ("differ from the checked inline payloads" if alteration == "crossed"
            else "per original annex instruction in source order") in finding.detail
    assert any(
        found.blocking and found.detail.get("codes") == (finding.code.value,)
        for found in result.findings()
    )
    assert not run.surface.legal_operations and not run.surface.mutation_events


@pytest.mark.parametrize(
    ("alteration", "expected_code", "target"),
    (
        ("crossed_row", InlineAttachmentPayloadCode.CANDIDATE_MISMATCH, "appendix:E/item:2"),
        ("truncated_wrapper", InlineAttachmentPayloadCode.CANDIDATE_MISMATCH, "appendix:F"),
        ("missing", InlineAttachmentPayloadCode.MISSING_CANDIDATE, "appendix:E/item:2"),
        ("duplicate", InlineAttachmentPayloadCode.DUPLICATE_CANDIDATE, "appendix:E/item:2"),
        ("foreign_role", InlineAttachmentPayloadCode.CANDIDATE_MISMATCH, "appendix:E/item:2"),
        ("foreign_revision", InlineAttachmentPayloadCode.CANDIDATE_MISMATCH, "appendix:E/item:2"),
    ),
)
def test_archived_inline_attachment_receiver_withholds_mismatched_payload(
    monkeypatch: pytest.MonkeyPatch,
    alteration: str,
    expected_code: InlineAttachmentPayloadCode,
    target: str,
) -> None:
    propose = AmendmentSourceModel.select_inline_attachment_payloads

    def tamper(
        model: AmendmentSourceModel,
        *,
        source_revision: SourceWitnessRecord | None,
        clause: FinlandParserDenominatorReceivingAgreement,
        operations: tuple[LegalOperation, ...],
    ) -> tuple[InlineAttachmentPayloadBinding, ...]:
        e_row, f_wrapper = propose(
            model, source_revision=source_revision, clause=clause, operations=operations,
        )
        raw = model.source_bytes
        assert raw is not None
        if alteration == "crossed_row":
            start, end = 34399, 35376
            namespace = f_wrapper.attachment.xml_path[-1][0].removesuffix("hcontainer")
            cross = dataclasses.replace(
                e_row.payload,
                xml_path=(*f_wrapper.payload.xml_path, (namespace + "content", "0"),
                          (namespace + "table", "0"), (namespace + "tr", "1")),
                byte_offset=start,
                byte_len=end - start,
            )
            digest = hashlib.sha256(raw[start:end]).hexdigest()
            assert digest == "7150140fdbbf1515521dd281e187ce59e7e7513438b455560521f9ed2660476a"
            e_row = dataclasses.replace(
                e_row, attachment=f_wrapper.attachment, payload=cross, payload_sha256=digest,
            )
        elif alteration == "truncated_wrapper":
            start, end = 33088, 35376
            fragment = dataclasses.replace(f_wrapper.payload, byte_len=end - start)
            f_wrapper = dataclasses.replace(
                f_wrapper, payload=fragment, attachment=fragment,
                payload_sha256=hashlib.sha256(raw[start:end]).hexdigest(),
            )
        elif alteration == "missing":
            return (f_wrapper,)
        elif alteration == "duplicate":
            return e_row, e_row, f_wrapper
        elif alteration == "foreign_role":
            e_row = dataclasses.replace(e_row, clause_block=f_wrapper.clause_block)
        elif alteration == "foreign_revision":
            revision = e_row.source_revision
            e_row = dataclasses.replace(e_row, source_revision=dataclasses.replace(
                revision, manifestation=dataclasses.replace(revision.manifestation, fetched_at="other observation"),
            ))
        return e_row, f_wrapper

    monkeypatch.setattr(AmendmentSourceModel, "select_inline_attachment_payloads", tamper)
    run = _run_process("2021/499", "2016/1397", strict_profile=StrictProfile(name="strict"))
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert isinstance(partition, ParserOperationPartitionDisagreement)
    assert not partition.checked_withheld_annex_effects
    normalization = partition.evidence.inputs.normalization
    (refusal,) = normalization.inline_attachment_payload_refusals
    (honest,) = normalization.withheld_annex_effects
    assert str(honest.instruction.target) != target
    assert refusal.instruction is not None and str(refusal.instruction.target) == target
    assert refusal.code is expected_code
    (finding,) = partition.findings
    assert finding.code is ParserOperationPartitionCheckCode.INLINE_ATTACHMENT_PAYLOAD
    assert expected_code.value in finding.detail
    assert finding.detail.endswith(" liitteen E 2 kohta" if target == "appendix:E/item:2" else " lakiin uusi liite F")
    assert any(
        finding_row.blocking and finding_row.detail.get("details") == (finding.detail,)
        for finding_row in result.findings()
    )
    assert not run.surface.mutation_events
    assert not run.surface.legal_operations


@pytest.mark.parametrize(
    ("start", "end", "replacement", "expected_code", "target"),
    (
        (31313, 33071, b"", InlineAttachmentPayloadCode.MISSING_ATTACHMENT, "appendix:E/item:2"),
        (31313, 31313, (31313, 33071), InlineAttachmentPayloadCode.DUPLICATE_ATTACHMENT, "appendix:E/item:2"),
        (31884, 32826, b"", InlineAttachmentPayloadCode.MISSING_ROW, "appendix:E/item:2"),
        (31884, 31884, (31884, 32826), InlineAttachmentPayloadCode.DUPLICATE_ROW, "appendix:E/item:2"),
        (32884, 33010, b"", InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "appendix:E/item:2"),
        (34399, 35376, b"", InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "appendix:F"),
        (34399, 34399, (34399, 35376), InlineAttachmentPayloadCode.DUPLICATE_ROW, "appendix:F"),
        (33273, 33428, b"", InlineAttachmentPayloadCode.ATTACHMENT_SHAPE, "appendix:F"),
    ),
)
def test_inline_attachment_selection_accounts_for_changed_source_population(
    monkeypatch: pytest.MonkeyPatch,
    start: int,
    end: int,
    replacement: bytes | tuple[int, int],
    expected_code: InlineAttachmentPayloadCode,
    target: str,
) -> None:
    corpus = get_corpus()
    read_staged = corpus.read_source_staged

    def read_changed(source_id: str) -> SourceReadResult:
        staged = read_staged(source_id)
        if source_id != "2021/499":
            return staged
        assert type(staged.value) is SourceReadProduced
        raw = staged.value.data
        fragment = raw[replacement[0]:replacement[1]] if isinstance(replacement, tuple) else replacement
        return _with_staged_source_bytes(staged, raw[:start] + fragment + raw[end:])

    monkeypatch.setattr(corpus, "read_source_staged", read_changed)
    run = _run_process("2021/499", "2016/1397", strict_profile=StrictProfile(name="strict"))
    (received,) = run.receiving
    assert type(received) is FinlandParserDenominatorReceivingAgreement
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    assert not partition.checked_withheld_annex_effects
    (refusal,) = partition.evidence.inputs.normalization.inline_attachment_payload_refusals
    assert refusal.instruction is not None and str(refusal.instruction.target) == target
    assert refusal.code is expected_code
    assert not refusal.candidates
    (finding,) = partition.findings
    assert finding.code is ParserOperationPartitionCheckCode.INLINE_ATTACHMENT_PAYLOAD
    assert expected_code.value in finding.detail
    assert not run.surface.mutation_events and not run.surface.legal_operations


@dataclass(frozen=True, slots=True)
class _ComposedAnnexControl:
    raw: bytes
    revision: SourceWitnessRecord
    clause: FinlandParserDenominatorReceivingAgreement
    operations: tuple[LegalOperation, ...]
    annex: tuple[LegalOperation, ...]
    bindings: tuple[InlineAttachmentPayloadBinding, ...]


def _composed_annex_control() -> _ComposedAnnexControl:
    """The 2021/499 composed E/F annex population, as a detached control."""
    run = _run_process("2021/499", "2016/1397", strict_profile=StrictProfile(name="strict"))
    (joined,) = run.receiving
    assert type(joined) is FinlandParserDenominatorReceivingAgreement
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    inputs = partition.evidence.inputs
    assert inputs.source_revision is not None
    original_check = partition.evidence.original_check
    assert type(original_check) is OriginalLegalOperationCheckAgreement
    operations = original_check.operations
    annex = tuple(
        op for op in operations if op.target.path and op.target.path[0][0] == "appendix"
    )
    assert [(op.action, op.target.path) for op in annex] == [
        (StructuralAction.REPLACE, (("appendix", "E"), ("item", "2"))),
        (StructuralAction.INSERT, (("appendix", "F"),)),
    ]
    return _ComposedAnnexControl(
        raw=inputs.raw_source_bytes,
        revision=inputs.source_revision,
        clause=joined,
        operations=operations,
        annex=annex,
        bindings=partition.checked_withheld_annex_effects,
    )


def _withheld_composition(
    clause: FinlandParserDenominatorReceivingAgreement,
) -> FinlandParserDenominatorReceivingAgreement:
    """Replace the delivered composition with an ambiguous one at the same bytes."""
    selection = clause.relation.selection
    assert type(selection) is FinlandOperativeClauseSelection
    withheld = dataclasses.replace(
        selection,
        selection_status=FinlandOperativeClauseSelectionStatus.WITHHELD,
        rule_id=FINLAND_OPERATIVE_CLAUSE_SELECTION_RULE_ID,
        formula_xml_path=(),
        block_container_xml_path=(),
        block_xml_path=(),
        candidate_count=2,
        detail="operative substitutions block selection is ambiguous",
        composed_blocks=(),
        composed_formula_byte_span=None,
    )
    return dataclasses.replace(
        clause, relation=dataclasses.replace(clause.relation, selection=withheld),
    )


def test_withheld_composition_refuses_each_annex_instruction_in_source_order() -> None:
    control = _composed_annex_control()
    clause = _withheld_composition(control.clause)
    results = observe_inline_attachment_payloads(
        raw=control.raw,
        source_revision=control.revision,
        clause=clause,
        operations=control.operations,
    )

    assert [type(result) for result in results] == [InlineAttachmentPayloadRefusal] * 2
    e_refusal, f_refusal = results
    assert type(e_refusal) is InlineAttachmentPayloadRefusal
    assert type(f_refusal) is InlineAttachmentPayloadRefusal
    assert e_refusal.instruction is not None
    assert f_refusal.instruction is not None
    assert e_refusal.instruction is control.annex[0]
    assert f_refusal.instruction is control.annex[1]
    assert [e_refusal.instruction.sequence, f_refusal.instruction.sequence] == [22, 29]
    assert e_refusal.code is InlineAttachmentPayloadCode.COMPOSITION_UNAVAILABLE
    assert f_refusal.code is InlineAttachmentPayloadCode.COMPOSITION_UNAVAILABLE
    for refusal, span in zip((e_refusal, f_refusal), ((106, 110), (147, 151)), strict=True):
        instruction = refusal.instruction
        assert instruction is not None
        assert instruction.parse_witness is not None
        assert instruction.parse_witness.source_span == span
        assert "composition is withheld for 2 candidates" in refusal.detail
        assert "operative substitutions block selection is ambiguous" in refusal.detail
        assert refusal.detail.endswith(f"parser occurrence [{span[0]}, {span[1]})")
        assert not refusal.candidates


def test_withheld_composition_receiver_keeps_refusal_and_retains_contrary_candidates() -> None:
    control = _composed_annex_control()
    clause = _withheld_composition(control.clause)
    e_row, f_wrapper = control.bindings
    revision = e_row.source_revision
    wrong_revision = dataclasses.replace(
        e_row,
        source_revision=dataclasses.replace(
            revision,
            manifestation=dataclasses.replace(revision.manifestation, fetched_at="other observation"),
        ),
    )
    assert f_wrapper.instruction.parse_witness is not None
    wrong_occurrence = dataclasses.replace(
        f_wrapper,
        instruction=dataclasses.replace(
            f_wrapper.instruction,
            parse_witness=dataclasses.replace(
                f_wrapper.instruction.parse_witness, source_span=(0, 1),
            ),
        ),
    )

    results = receive_inline_attachment_payloads(
        raw=control.raw,
        source_revision=control.revision,
        clause=clause,
        operations=control.operations,
        candidates=(wrong_revision, wrong_occurrence),
    )

    assert [type(result) for result in results] == [InlineAttachmentPayloadRefusal] * 3
    e_refusal, f_refusal, foreign = results
    assert type(e_refusal) is InlineAttachmentPayloadRefusal
    assert type(f_refusal) is InlineAttachmentPayloadRefusal
    assert type(foreign) is InlineAttachmentPayloadRefusal
    assert e_refusal.instruction is control.annex[0]
    assert e_refusal.code is InlineAttachmentPayloadCode.COMPOSITION_UNAVAILABLE
    assert e_refusal.candidates == (wrong_revision,)
    assert f_refusal.instruction is control.annex[1]
    assert f_refusal.code is InlineAttachmentPayloadCode.COMPOSITION_UNAVAILABLE
    assert not f_refusal.candidates
    assert foreign.instruction is None
    assert foreign.code is InlineAttachmentPayloadCode.CANDIDATE_MISMATCH
    assert foreign.candidates == (wrong_occurrence,)


def test_withheld_composition_keeps_an_empty_annex_population_empty() -> None:
    control = _composed_annex_control()
    clause = _withheld_composition(control.clause)
    ordinary = tuple(
        op for op in control.operations
        if not (op.target.path and op.target.path[0][0] == "appendix")
    )
    assert len(ordinary) == len(control.operations) - 2

    assert observe_inline_attachment_payloads(
        raw=control.raw, source_revision=control.revision, clause=clause, operations=ordinary,
    ) == ()
    assert receive_inline_attachment_payloads(
        raw=control.raw, source_revision=control.revision, clause=clause,
        operations=ordinary, candidates=(),
    ) == ()

    run = _run_process("2019/183", "2009/1599", strict_profile=StrictProfile(name="strict"))
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert isinstance(
        partition,
        (ParserOperationPartitionDisagreement, ParserOperationOutsideFamilyAgreement),
    )
    normalization = partition.evidence.inputs.normalization
    assert normalization.inline_attachment_payload_refusals == ()
    assert normalization.withheld_annex_effects == ()


@pytest.mark.parametrize(
    ("amendment_id", "parent_id", "original_text", "mixed_text", "annex_sequence", "annex_span"),
    [
        (
            "2019/183", "2009/1599",
            "26 lukuun uusi 2 a § seuraavasti:",
            "26 lukuun uusi 2 a § sekä liite seuraavasti:",
            20, "[85, 86)",
        ),
        (
            "2025/414", "1995/974",
            "lakiin uusi 9 a, 9 b,",
            "2 lukuun uusi 9 a § ja 9 a §:n edelle uusi väliotsikko sekä lakiin uusi 9 b,",
            82, "[145, 146)",
        ),
    ],
    ids=("checked-withheld", "binding-refusal"),
)
def test_annex_refusal_accounts_for_independent_sibling_heading(
    monkeypatch: pytest.MonkeyPatch,
    amendment_id: str,
    parent_id: str,
    original_text: str,
    mixed_text: str,
    annex_sequence: int,
    annex_span: str,
) -> None:
    from lawvm.finland.transparent_store import TransparentCorpusStore

    corpus = get_corpus()
    assert isinstance(corpus, TransparentCorpusStore)
    read = corpus._read_source_bytes
    raw = read(amendment_id)
    original = original_text.encode()
    assert raw is not None and raw.count(original) == 1
    mixed = raw.replace(original, mixed_text.encode())

    def read_mixed_source(sid: str, lang: str = "fin") -> bytes | None:
        return mixed if sid == amendment_id and lang == "fin" else read(sid, lang)

    # Supply different bytes before acquisition so all downstream witnesses are
    # computed from the mixed source, not patched into a receiving result.
    monkeypatch.setattr(corpus, "_read_source_bytes", read_mixed_source)
    strict = StrictProfile(name="strict")
    receipts: list[WriteReceipt] = []
    run = _run_process(
        amendment_id, parent_id, strict_profile=strict,
        receiving_sink_present=False, write_receipts_out=receipts,
    )
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    evidence = partition.evidence
    assert evidence.inputs.raw_source_bytes == mixed
    assert type(evidence.original_check) is OriginalLegalOperationCheckAgreement
    assert type(evidence.receiving_check) is FinlandParserDenominatorReceivingAgreement
    assert type(evidence.eligibility_check) is FinlandParserDenominatorEligibilityAgreement
    (refusal,) = evidence.inputs.normalization.inline_attachment_payload_refusals
    assert refusal.code is InlineAttachmentPayloadCode.COMPOSITION_UNAVAILABLE
    assert refusal.instruction is evidence.original_check.operations[annex_sequence]
    assert refusal.detail.endswith(f"parser occurrence {annex_span}")
    annex_finding, *other_findings = partition.findings
    assert annex_finding.code is ParserOperationPartitionCheckCode.INLINE_ATTACHMENT_PAYLOAD
    assert annex_finding.subject == "insert appendix:"
    assert partition.checked_withheld_annex_effects == ()
    assert not run.surface.mutation_events and not receipts

    (sibling,) = partition.sibling_heading_findings
    if amendment_id == "2019/183":
        assert sibling.code is ParserOperationPartitionCheckCode.WITHHELD_SIBLING_HEADING
        assert sibling.subject == "before chapter:6/section:39"
        (checked,) = partition.checked_withheld_sibling_headings
        assert checked.offer is evidence.inputs.normalization.sibling_heading_offers[0]
        assert checked.offer.source_revision is evidence.inputs.source_revision
        start, end = _payload_span(checked.offer.payload)
        assert mixed[start:end] == b'<crossHeading eId="crossHeading">Purkaminen ja uusrakentaminen</crossHeading>'
        assert other_findings == []
        (pure_repeal,) = run.surface.legal_operations
        assert pure_repeal.op_id == "pure_subsec_repeal_37_3_2019/183"
    else:
        assert sibling.code is ParserOperationPartitionCheckCode.SIBLING_HEADING_BINDING
        assert sibling.detail == "expected one pre-conversion offer per same-act placement in the acquired revision"
        assert other_findings == [sibling]
        assert partition.checked_withheld_sibling_headings == ()
        assert run.surface.legal_operations == ()
    assert "ELAB.STRICT_REJECTED_OPERATION" in strict_fail_reasons_from_finding_ledger(
        strict, compiled_ops=(), canonical_ops=(), failures=(), findings=result.findings(),
    )


def test_archived_withheld_annex_composition_is_refused_without_a_diagnostic_sink() -> None:
    raw = get_corpus().read_source("2025/414")
    assert raw is not None
    assert hashlib.sha256(raw).hexdigest() == (
        "fbca97c57f5330d13161927b13171cb55acb1b92ef6b2ba45a7ab05fd56ade54"
    )

    run = _run_process(
        "2025/414", "1995/974",
        strict_profile=StrictProfile(name="strict"),
        receiving_sink_present=False,
    )
    assert not run.receiving
    result = run.surface.result
    assert type(result) is FinlandProcessPhaseResult
    (partition,) = result.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    assert partition.checked_withheld_annex_effects == ()

    normalization = partition.evidence.inputs.normalization
    (refusal,) = normalization.inline_attachment_payload_refusals
    assert refusal.instruction is not None
    assert refusal.instruction.target == LegalAddress(path=(("appendix", ""),))
    assert refusal.instruction.sequence == 81
    assert refusal.instruction is normalization.original_legal_operation_product.operations[81]
    assert refusal.instruction.parse_witness is not None
    assert refusal.instruction.parse_witness.source_span == (134, 135)
    assert refusal.code is InlineAttachmentPayloadCode.COMPOSITION_UNAVAILABLE
    assert "composition is withheld for 4 candidates" in refusal.detail
    assert "operative substitutions block selection is ambiguous" in refusal.detail
    assert refusal.detail.endswith("parser occurrence [134, 135)")
    assert not refusal.candidates

    (finding,) = partition.findings
    assert finding.code is ParserOperationPartitionCheckCode.INLINE_ATTACHMENT_PAYLOAD
    assert finding.subject == "insert appendix:"
    assert "fi.payload_binding.composed_inline_attachment.v1" in finding.detail
    assert "composition_unavailable" in finding.detail
    assert not run.surface.legal_operations and not run.surface.mutation_events
    findings = result.findings()
    assert any(
        row.blocking and row.detail.get("codes") == (finding.code.value,)
        for row in findings
    )
    assert "ELAB.STRICT_REJECTED_OPERATION" in strict_fail_reasons_from_finding_ledger(
        StrictProfile(name="strict"), compiled_ops=(), canonical_ops=(), failures=(),
        findings=findings,
    )


def test_archived_withheld_annex_composition_still_refuses_the_checked_parent_path() -> None:
    from lawvm.finland.replay_entrypoint import (
        FinlandParentCompositionReceivingOutcomeRefusal,
        replay_xml,
    )
    from lawvm.finland.replay_request import ReplayXmlRequest

    with pytest.raises(FinlandParentCompositionReceivingOutcomeRefusal) as raised:
        replay_xml(request=ReplayXmlRequest(
            parent_id="1995/974",
            mode="legal_pit",
            as_of="2026-01-01",
            quiet=True,
            strict_profile=StrictProfile(name="strict"),
        ))

    disagreement = raised.value.finland_disagreement
    (finding,) = [
        row for row in disagreement.findings
        if row.path == "source_terminals[7].terminal_kind"
    ]
    assert finding.code.value == "parent_source_terminal_unresolved"
    terminal = disagreement.candidate.source_terminals[7]
    assert terminal.source_work_id == "2025/414"
    assert terminal.terminal_kind is FinlandParentSourceTerminalKind.UNRESOLVED
    assert terminal.unresolved_detail == (
        "source process parser operation partition result is missing or disagreed"
    )
    assert terminal.operations == () and terminal.migration_events == ()
    (partition,) = terminal.parser_operation_partition_results
    assert type(partition) is ParserOperationPartitionDisagreement
    (annex_finding,) = partition.findings
    assert annex_finding.code is ParserOperationPartitionCheckCode.INLINE_ATTACHMENT_PAYLOAD
    assert "composition_unavailable" in annex_finding.detail
    assert "parser occurrence [134, 135)" in annex_finding.detail


def test_parse_snapshot_preserves_input_at_the_previous_text_boundary() -> None:
    prefix = "muutetaan"
    suffix = "3 §"
    text = prefix + " " * (100_000 - len(prefix) - len(suffix)) + suffix
    assert len(text) == 100_000
    parsed = parse_clause(text)
    facts = snapshot_finland_parser_denominator_parse_result(parsed)
    assert type(facts) is FinlandParserDenominatorParseFacts
    assert facts.parser_input_text == text
    assert facts.normalized_parser_text == "muutetaan 3 §"


def test_long_parser_input_preserves_ordinary_process_and_total_receiving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Long parser input survives on retained outside compatibility.

    Maintained tip-pinned selected custody refuses digest-disagreeing staged
    bytes before receiving; the outside pair keeps the production witness.
    """
    amendment_id = "2019/222"
    parent_id = "2004/699"
    corpus = get_corpus()
    original_read = corpus.read_source_staged
    original_bytes = corpus.read_source(amendment_id)
    assert original_bytes is not None
    if b"muutetaan" not in original_bytes:
        pytest.skip(f"{amendment_id} lacks muutetaan marker for long-input padding")
    changed_bytes = original_bytes.replace(
        b"muutetaan",
        b"muutetaan" + b" " * 100_001,
        1,
    )
    assert changed_bytes != original_bytes

    def read_with_long_parser_input(source_id: str):
        staged = original_read(source_id)
        if source_id != amendment_id:
            return staged
        return _with_staged_source_bytes(staged, changed_bytes)

    monkeypatch.setattr(
        corpus,
        "read_source_staged",
        read_with_long_parser_input,
    )
    run = _run_process(amendment_id, parent_id)
    assert type(run.surface.result) is FinlandProcessPhaseResult
    assert len(run.receiving) == 1
    joined = run.receiving[0]
    assert type(joined) is FinlandParserDenominatorReceivingAgreement
    parse_facts = joined.relation.parse_facts
    assert type(parse_facts) is FinlandParserDenominatorParseFacts
    assert len(parse_facts.parser_input_text) >= 100_000
    assert (
        parse_facts.parser_input_text
        == joined.relation.acquired_clause_text
    )
    assert len(parse_facts.normalized_parser_text) < 100_000
    assert parse_facts.normalized_parser_text.startswith("muutetaan ")


@pytest.mark.parametrize(
    ("amendment_id", "parent_id"),
    (("2026/87", "2023/127"), ("2026/100", "2024/716")),
)
def test_request_and_receiving_sink_do_not_change_join_or_existing_outputs(
    amendment_id: str,
    parent_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_free = _run_process(amendment_id, parent_id)
    observed_without_sink: list[FinlandParserDenominatorReceivingResult] = []
    original_check = (
        process_pipeline.check_finland_parser_denominator_receiving
    )

    def observe_without_sink(*args: Any, **kwargs: Any) -> object:
        result = original_check(*args, **kwargs)
        observed_without_sink.append(result)
        return result

    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_receiving",
        observe_without_sink,
    )
    without_sink = _run_process(
        amendment_id,
        parent_id,
        receiving_sink_present=False,
    )
    requested_without_sink = _run_process(
        amendment_id,
        parent_id,
        request_present=True,
        receiving_sink_present=False,
    )
    monkeypatch.setattr(
        process_pipeline,
        "check_finland_parser_denominator_receiving",
        original_check,
    )
    requested = _run_process(
        amendment_id,
        parent_id,
        request_present=True,
    )

    assert len(observed_without_sink) == 2
    assert all(
        type(result) is FinlandParserDenominatorReceivingAgreement
        for result in observed_without_sink
    )
    observed_request_free = observed_without_sink[0]
    observed_requested = observed_without_sink[1]
    request_free_join = request_free.receiving[0]
    requested_join = requested.receiving[0]
    assert type(observed_request_free) is (
        FinlandParserDenominatorReceivingAgreement
    )
    assert type(observed_requested) is (
        FinlandParserDenominatorReceivingAgreement
    )
    assert type(request_free_join) is (
        FinlandParserDenominatorReceivingAgreement
    )
    assert type(requested_join) is (
        FinlandParserDenominatorReceivingAgreement
    )
    assert (
        observed_request_free.relation_root
        == observed_requested.relation_root
        == request_free_join.relation_root
        == requested_join.relation_root
    )
    assert without_sink.receiving == ()
    assert requested_without_sink.receiving == ()
    assert request_free.surface == without_sink.surface
    assert requested_without_sink.surface == requested.surface
    assert request_free.formula_results == ()
    assert len(requested.formula_results) == 1


def test_selector_failure_is_typed_nonpositive_and_preserves_request_observer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_selector(_raw: bytes) -> FinlandOperativeClauseSelection:
        raise RuntimeError("synthetic selector boundary failure")

    monkeypatch.setattr(
        process_acquisition,
        "get_johtolause_source_selection",
        fail_selector,
    )
    request_free = _run_process("2026/87", "2023/127")
    requested = _run_process(
        "2026/87",
        "2023/127",
        request_present=True,
    )

    for run in (request_free, requested):
        joined = run.receiving[0]
        assert type(joined) is FinlandParserDenominatorReceivingAgreement
        assert (
            joined.selection_disposition
            is FinlandParserDenominatorSelectionDisposition.UNAVAILABLE
        )
        assert type(joined.relation.selection) is (
            FinlandParserDenominatorSelectionUnavailable
        )
        assert (
            joined.relation.selection.exception_type == "RuntimeError"
        )
        assert (
            joined.relation.selection.detail
            == "synthetic selector boundary failure"
        )
    assert request_free.formula_results == ()
    assert len(requested.formula_results) == 1
    assert (
        "synthetic selector boundary failure"
        in requested.formula_results[0].account.detail
    )


class _StatefulSelectorError(RuntimeError):
    def __init__(self) -> None:
        super().__init__()
        self.format_count = 0

    def __str__(self) -> str:
        self.format_count += 1
        return f"selector error {self.format_count}"


def test_selector_failure_is_formatted_once_for_both_observers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = _StatefulSelectorError()

    def fail_selector(_raw: bytes) -> FinlandOperativeClauseSelection:
        raise error

    monkeypatch.setattr(
        process_acquisition,
        "get_johtolause_source_selection",
        fail_selector,
    )
    run = _run_process(
        "2026/87",
        "2023/127",
        request_present=True,
    )
    joined = run.receiving[0]
    assert type(joined) is FinlandParserDenominatorReceivingAgreement
    selection = joined.relation.selection
    assert type(selection) is FinlandParserDenominatorSelectionUnavailable
    assert error.format_count == 1
    assert selection.detail == "selector error 1"
    assert run.formula_results[0].account.detail == (
        "FI_SOURCE_FORMULA_SELECTOR_FAILURE: "
        "_StatefulSelectorError: selector error 1"
    )


class _HostileSelectorFormattingError(RuntimeError):
    def __str__(self) -> str:
        raise ValueError("hostile selector formatting")


def test_hostile_selector_formatting_preserves_both_typed_observers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_selector(_raw: bytes) -> FinlandOperativeClauseSelection:
        raise _HostileSelectorFormattingError()

    monkeypatch.setattr(
        process_acquisition,
        "get_johtolause_source_selection",
        fail_selector,
    )
    run = _run_process(
        "2026/87",
        "2023/127",
        request_present=True,
    )
    joined = run.receiving[0]
    assert type(joined) is FinlandParserDenominatorReceivingAgreement
    selection = joined.relation.selection
    assert type(selection) is FinlandParserDenominatorSelectionUnavailable
    assert selection.detail == "<no exception message>"
    assert run.formula_results[0].account.detail == (
        "FI_SOURCE_FORMULA_SELECTOR_FAILURE: "
        "_HostileSelectorFormattingError: <no exception message>"
    )


def test_substituted_withheld_and_stale_selected_paths_are_disagreements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_selector = (
        process_acquisition.get_johtolause_source_selection
    )

    def substituted_withheld(
        raw: bytes,
    ) -> FinlandOperativeClauseSelection:
        selected = original_selector(raw)
        assert selected.candidate_count == 1
        return FinlandOperativeClauseSelection(
            selection_status=(
                FinlandOperativeClauseSelectionStatus.WITHHELD
            ),
            rule_id=selected.rule_id,
            candidate_count=0,
            detail="synthetic selected candidate was withheld",
        )

    monkeypatch.setattr(
        process_acquisition,
        "get_johtolause_source_selection",
        substituted_withheld,
    )
    withheld = _run_process("2026/87", "2023/127").receiving[0]
    assert _codes(withheld) == (
        FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
    )

    def stale_path(raw: bytes) -> FinlandOperativeClauseSelection:
        selected = original_selector(raw)
        return dataclasses.replace(
            selected,
            block_xml_path=(
                *selected.block_xml_path[:-1],
                (selected.block_xml_path[-1][0], "999"),
            ),
        )

    monkeypatch.setattr(
        process_acquisition,
        "get_johtolause_source_selection",
        stale_path,
    )
    stale = _run_process("2026/87", "2023/127").receiving[0]
    assert _codes(stale) == (
        FinlandParserDenominatorReceivingDisagreementCode.SELECTION,
    )


def test_different_parse_result_fails_parse_and_account_relations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def substitute_parse(_text: str, **kwargs: Any) -> object:
        return parse_clause(
            "kumotaan 99 §",
            statute_id=kwargs["statute_id"],
            totality_policy=kwargs["totality_policy"],
        )

    monkeypatch.setattr(process_pipeline, "parse_clause", substitute_parse)
    receiving: list[FinlandParserDenominatorReceivingResult] = []
    with pytest.raises(
        (
            ValueError,
            SelectedCompilerSourceCompilationFailure,
        ),
        match=(
            "FI_SOURCE_DESCENDANT_SCOPE_PARSE_SOURCE_MISMATCH|"
            "parser_input_text disagrees|"
            "SELECTED_COMPILER_SOURCE_COMPILATION_FAILED"
        ),
    ) as raised:
        _run_process(
            "2026/87",
            "2023/127",
            receiving_rows=receiving,
        )
    err = raised.value
    if type(err) is SelectedCompilerSourceCompilationFailure:
        # Selected custody refuses substituted parse footing before receiving.
        cause = err.__cause__
        assert cause is not None
        assert (
            "parser_input_text disagrees" in str(cause)
            or "FI_SOURCE_DESCENDANT_SCOPE_PARSE_SOURCE_MISMATCH" in str(cause)
        )
        assert receiving == []
        return
    result = receiving[0]
    assert set(_codes(result)) == {
        FinlandParserDenominatorReceivingDisagreementCode.PARSE_BINDING,
        FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK,
    }


def test_wrong_received_account_hash_fails_exact_account_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_foreign_account_parse(monkeypatch)
    run = _run_process("2019/222", "2004/699")
    custody = _assert_capture_refusal_result(run)
    assert len(custody.operations) >= 1
    assert run.surface.result.temporal_events == ()
    assert run.surface.result.effect_lifecycle_events == ()


@pytest.mark.parametrize(
    "field_name",
    ("acquired_clause_text", "source_xml_hash"),
)
def test_wrong_acquired_clause_or_xml_hash_fails_source_join(
    field_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_build = (
        process_pipeline.build_finland_parser_denominator_receiving_relation
    )

    def substitute_source_fact(**kwargs: Any) -> object:
        relation = original_build(**kwargs)
        wrong_value = (
            relation.acquired_clause_text + " synthetic mismatch"
            if field_name == "acquired_clause_text"
            else "0" * 64
        )
        return dataclasses.replace(relation, **{field_name: wrong_value})

    monkeypatch.setattr(
        process_pipeline,
        "build_finland_parser_denominator_receiving_relation",
        substitute_source_fact,
    )
    result = _run_process("2019/222", "2004/699").receiving[0]
    assert _codes(result) == (
        FinlandParserDenominatorReceivingDisagreementCode.SOURCE_ACQUISITION,
    )


def test_normalized_parser_offset_mismatch_is_typed_disagreement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_parse = process_pipeline.parse_clause

    def shift_offset(text: str, **kwargs: Any) -> object:
        result = original_parse(text, **kwargs)
        evidence = result.parser_evidence
        assert type(evidence) is ClauseParserEvidenceTape
        assert evidence.parser_tokens
        changed = list(evidence.parser_tokens)
        changed[0] = dataclasses.replace(
            changed[0],
            char_end=len(evidence.parser_text) + 1,
        )
        result.parser_evidence = dataclasses.replace(
            evidence,
            parser_tokens=changed,
        )
        return result

    monkeypatch.setattr(process_pipeline, "parse_clause", shift_offset)
    result = _run_process("2026/87", "2023/127").receiving[0]
    assert _codes(result) == (
        FinlandParserDenominatorReceivingDisagreementCode.PARSE_BINDING,
    )


@pytest.mark.parametrize(
    ("field_name", "wrong_value"),
    (
        ("affecting_work_id", "2026/999"),
        ("affected_work_id", "2023/999"),
    ),
)
def test_same_clause_with_substituted_work_binding_fails(
    field_name: str,
    wrong_value: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_build = (
        process_pipeline.build_finland_parser_denominator_receiving_relation
    )

    def substitute_work(**kwargs: Any) -> object:
        kwargs[field_name] = wrong_value
        return original_build(**kwargs)

    monkeypatch.setattr(
        process_pipeline,
        "build_finland_parser_denominator_receiving_relation",
        substitute_work,
    )
    result = _run_process("2026/87", "2023/127").receiving[0]
    assert _codes(result) == (
        FinlandParserDenominatorReceivingDisagreementCode.WORK_PAIR,
    )


def test_substituted_emitted_account_checker_result_is_detected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_check = process_pipeline.check_source_expression_denominator

    def substitute_check(*args: Any, **kwargs: Any) -> object:
        agreement = original_check(*args, **kwargs)
        assert type(agreement) is SourceExpressionDenominatorAgreement
        return dataclasses.replace(
            agreement,
            account_root="sha256:" + "0" * 64,
        )

    monkeypatch.setattr(
        process_pipeline,
        "check_source_expression_denominator",
        substitute_check,
    )
    result = _run_process("2026/87", "2023/127").receiving[0]
    assert _codes(result) == (
        FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK,
    )


@pytest.mark.parametrize(
    ("replacement", "expected_disposition"),
    (
        (
            None,
            FinlandParserDenominatorAccountCheckUnavailable
            .EMITTED_RESULT_MISSING,
        ),
        (
            True,
            FinlandParserDenominatorAccountCheckUnavailable
            .EMITTED_RESULT_SCALAR,
        ),
    ),
)
def test_missing_or_scalar_emitted_check_uses_typed_receiving_failure(
    replacement: object,
    expected_disposition: FinlandParserDenominatorAccountCheckUnavailable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def substitute_check(*_args: Any, **_kwargs: Any) -> object:
        return replacement

    monkeypatch.setattr(
        process_pipeline,
        "check_source_expression_denominator",
        substitute_check,
    )
    run = _run_process("2026/87", "2023/127")
    # Hash remains bound: capture must succeed (no original-operation refusal).
    # Tip-bank surface equality vs honest baseline remains tip debt; this land
    # pins the capture/refusal distinction only.
    assert type(run.surface.result) is FinlandProcessPhaseResult
    assert run.surface.result.original_operation_capture_refusal_accounts == ()
    assert not any(
        finding.kind == FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
        for finding in run.surface.result.findings()
    )
    assert len(run.receiving) == 1
    result = run.receiving[0]
    assert _codes(result) == (
        FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK,
    )
    assert type(result) is FinlandParserDenominatorReceivingDisagreement
    assert result.relation is not None
    assert result.relation.emitted_account_check is expected_disposition


def test_typed_emitted_check_disagreement_remains_in_receiving_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_check = process_pipeline.check_source_expression_denominator
    emitted: list[SourceExpressionDenominatorDisagreement] = []

    def substitute_check(
        account: SourceExpressionDenominatorAccount,
        *,
        parser_input_text: str,
    ) -> SourceExpressionDenominatorDisagreement:
        result = original_check(
            account,
            parser_input_text=parser_input_text + " mismatch",
        )
        assert type(result) is SourceExpressionDenominatorDisagreement
        emitted.append(result)
        return result

    monkeypatch.setattr(
        process_pipeline,
        "check_source_expression_denominator",
        substitute_check,
    )
    run = _run_process("2026/87", "2023/127")
    assert type(run.surface.result) is FinlandProcessPhaseResult
    assert run.surface.result.original_operation_capture_refusal_accounts == ()
    assert not any(
        finding.kind == FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
        for finding in run.surface.result.findings()
    )
    result = run.receiving[0]
    assert _codes(result) == (
        FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK,
    )
    assert type(result) is FinlandParserDenominatorReceivingDisagreement
    assert result.relation is not None
    assert result.relation.emitted_account_check is emitted[0]


def test_emitted_check_postcondition_rejects_non_scalar_objects() -> None:
    with pytest.raises(
        TypeError,
        match="unsupported non-scalar result",
    ):
        retain_finland_parser_denominator_emitted_account_check(
            object(),  # ty: ignore[invalid-argument-type]
        )


def test_receiving_capture_requires_an_exact_list() -> None:
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    process_call = resolve_process_amendment_call(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            parent_id="2023/127",
            corpus=corpus,
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=_maintained_process_handoff("2026/87", "2023/127"),
        )
    )
    with pytest.raises(
        (TypeError, SelectedCompilerSourceCompilationFailure),
        match="must be exactly list|SELECTED_COMPILER_SOURCE_COMPILATION_FAILED",
    ) as raised:
        process_pipeline.process_muutoslaki_resolved(
            process_call,
            parser_denominator_receiving_results_out=(),  # ty: ignore[invalid-argument-type]
        )
    err = raised.value
    if type(err) is SelectedCompilerSourceCompilationFailure:
        err = err.__cause__
    assert type(err) is TypeError
    assert "must be exactly list" in str(err)


def test_receiving_capture_rejects_source_formula_sink_alias() -> None:
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    formula_results: list[FinlandSourceFormulaOccurrenceResult] = []
    process_call = resolve_process_amendment_call(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            parent_id="2023/127",
            corpus=corpus,
            source_formula_occurrence_request=_formula_request(
                "2026/87",
                "2023/127",
            ),
            strict_profile=default_finland_strict_profile(),
            compiler_source_handoff=_maintained_process_handoff("2026/87", "2023/127"),
        ),
        ProcessAmendmentSinks(
            source_formula_occurrence_results_out=formula_results,
        ),
    )
    before = tuple(formula_results)
    with pytest.raises(
        (ValueError, SelectedCompilerSourceCompilationFailure),
        match="RECEIVING_SINK_ALIAS|SELECTED_COMPILER_SOURCE_COMPILATION_FAILED",
    ) as raised:
        process_pipeline.process_muutoslaki_resolved(
            process_call,
            parser_denominator_receiving_results_out=formula_results,  # ty: ignore[invalid-argument-type]
        )
    err = raised.value
    if type(err) is SelectedCompilerSourceCompilationFailure:
        err = err.__cause__
    assert type(err) is ValueError
    assert "RECEIVING_SINK_ALIAS" in str(err)
    assert tuple(formula_results) == before


def test_wrong_received_account_hash_refusal_without_receiving_sink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland import frontend_compile

    ordinary = _run_process("2019/222", "2004/699", receiving_sink_present=False)
    assert type(ordinary.surface.result) is FinlandProcessPhaseResult
    assert ordinary.surface.result.original_operation_capture_refusal_accounts == ()

    # Observe real capture inputs without replacing capture. Meta johto +
    # synthetic parse finding supply nonempty ops/diagnostics/findings so
    # truncation or erasure fails these exact-population assertions.
    capture_inputs: list[dict[str, Any]] = []
    original_capture = frontend_compile._capture_legal_operation_product

    def observe_capture(**kwargs: Any) -> object:
        capture_inputs.append(
            {
                "parse_result": kwargs["parse_result"],
                "operations": kwargs["operations"],
                "lowering_diagnostics": kwargs["lowering_diagnostics"],
            }
        )
        return original_capture(**kwargs)

    monkeypatch.setattr(
        frontend_compile,
        "_capture_legal_operation_product",
        observe_capture,
    )
    _install_foreign_account_parse(
        monkeypatch,
        inject_synthetic_parse_finding=True,
    )
    _install_commencement_with_unsupported_meta_johto(monkeypatch)
    run = _run_process(
        "2019/222",
        "2004/699",
        receiving_sink_present=False,
    )
    custody = _assert_capture_refusal_result(run, expect_receiving_rows=0)
    assert len(capture_inputs) == 1
    presented = capture_inputs[0]
    assert len(presented["operations"]) >= 1
    assert len(presented["lowering_diagnostics"]) >= 1
    assert len(presented["parse_result"].findings) >= 1
    assert any(
        finding.detail.get("rule_id") == _SYNTHETIC_PARSE_FINDING_RULE_ID
        for finding in presented["parse_result"].findings
    )
    # Exact population + canonical parse/receiving identity from returned
    # sink-absent custody alone (no exception locals).
    assert custody.operations == presented["operations"]
    assert custody.lowering_diagnostics == presented["lowering_diagnostics"]
    assert custody.parse_result is presented["parse_result"]
    assert custody.parse_result.findings == presented["parse_result"].findings
    assert type(custody.operations) is tuple
    assert type(custody.lowering_diagnostics) is tuple
    assert all(type(op) is LegalOperation for op in custody.operations)
    assert type(custody.parse_result.source_expression_denominator) is (
        SourceExpressionDenominatorAccount
    )
    parser_input_hash = hashlib.sha256(
        custody.parse_result.parser_input_text.encode("utf-8")
    ).hexdigest()
    foreign_account = custody.parse_result.source_expression_denominator
    assert foreign_account.source_hash != parser_input_hash
    assert type(custody.receiving_result) is (
        FinlandParserDenominatorReceivingDisagreement
    )
    assert FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK in (
        finding.code for finding in custody.receiving_result.findings
    )
    assert custody.capture_finding.kind == (
        FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
    )
    assert custody.parser_input_hash == parser_input_hash
    assert custody.account_source_hash == foreign_account.source_hash
    assert custody.account_root == foreign_account.account_root
    assert run.receiving == ()
    # Projected findings conserve capture Finding, synthetic parse observation,
    # and nonempty lowering diagnostics.
    ledger = run.surface.result.findings()
    assert any(
        finding.kind == FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
        for finding in ledger
    )
    assert any(
        finding.detail.get("rule_id") == _SYNTHETIC_PARSE_FINDING_RULE_ID
        for finding in ledger
    )
    projected_lowering = [
        finding
        for finding in ledger
        if finding.kind
        == "LOWER.CLAUSE_AST_NODE_UNSUPPORTED_GENERIC_LOWERING"
    ]
    assert len(projected_lowering) == len(custody.lowering_diagnostics)


def test_capture_denominator_hash_unbound_finding_is_constructible() -> None:
    finding = Finding(
        kind=FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND,
        role="obligation",
        stage="original_operation_capture",
        source_statute="2026/87",
        blocking=True,
        detail={
            "capture_code": FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND,
            "parser_input_hash": "0" * 64,
            "account_source_hash": "1" * 64,
            "account_root": "sha256:" + "2" * 64,
            "clause_text": "muutetaan 1 §",
            "corrective_action": "restore bound Account",
            "operation_count": 0,
            "lowering_diagnostic_count": 0,
            "strict_disposition": "block",
        },
    )
    assert finding.kind == FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
    with pytest.raises(ValueError):
        Finding(
            kind=FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND,
            role="violation",
            stage="original_operation_capture",
            source_statute="2026/87",
            blocking=True,
            detail={},
        )


def test_direct_capture_unbound_account_stays_loud() -> None:
    parse_result = parse_clause("muutetaan 1 §")
    foreign = parse_clause("muutetaan 1 § muu")
    foreign_account = foreign.source_expression_denominator
    assert type(foreign_account) is SourceExpressionDenominatorAccount
    parse_result.source_expression_denominator = foreign_account
    with pytest.raises(
        (FiOriginalOperationCaptureDenominatorHashUnbound, SelectedCompilerSourceCompilationFailure),
    ) as raised:
        _capture_legal_operation_product(
            parse_result=parse_result,
            operations=(),
            lowering_diagnostics=(),
        )
    err = raised.value
    if type(err) is SelectedCompilerSourceCompilationFailure:
        err = err.__cause__
    assert type(err) is FiOriginalOperationCaptureDenominatorHashUnbound
    assert err.account_source_hash == foreign_account.source_hash


def test_absence_denominator_capture_remains_distinct_from_unbound_account() -> None:
    parse_result = parse_clause("muutetaan 1 §")
    parse_result.source_expression_denominator = (
        SourceExpressionDenominatorAbsence.RESULT_NOT_FROM_MAINTAINED_PARSE
    )
    product = _capture_legal_operation_product(
        parse_result=parse_result,
        operations=(),
        lowering_diagnostics=(),
    )
    assert product.denominator_source_hash is None
    assert product.denominator_account_root is None


def test_capture_mismatch_with_receiving_agreement_stays_loud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Receiving remains Agreement on the honest parse; capture alone raises
    # the typed unbound refusal. Process must not divert into custody.
    from lawvm.finland import frontend_compile

    def raise_unbound(**kwargs: Any) -> object:
        parse_result = kwargs["parse_result"]
        parser_input_hash = hashlib.sha256(
            parse_result.parser_input_text.encode("utf-8")
        ).hexdigest()
        raise FiOriginalOperationCaptureDenominatorHashUnbound(
            parser_input_hash=parser_input_hash,
            account_source_hash="f" * 64,
            account_root="sha256:" + "e" * 64,
            clause_text=parse_result.parser_input_text[:400],
            corrective_action="restore bound Account",
            operations=kwargs["operations"],
            lowering_diagnostics=kwargs["lowering_diagnostics"],
        )

    monkeypatch.setattr(
        frontend_compile,
        "_capture_legal_operation_product",
        raise_unbound,
    )
    with pytest.raises(
        (FiOriginalOperationCaptureDenominatorHashUnbound, SelectedCompilerSourceCompilationFailure),
    ):
        _run_process("2019/222", "2004/699")


def test_refusal_under_strict_profile_surfaces_capture_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_foreign_account_parse(monkeypatch)
    run = _run_process(
        "2019/222",
        "2004/699",
        strict_profile=StrictProfile(name="strict"),
    )
    custody = _assert_capture_refusal_result(run)
    reasons = strict_fail_reasons_from_finding_ledger(
        StrictProfile(name="strict"),
        compiled_ops=(),
        canonical_ops=(),
        failures=(),
        findings=run.surface.result.findings(),
    )
    assert FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND in reasons
    assert custody.capture_finding.blocking is True


def test_empty_op_compile_temporal_events_parked_on_refusal_custody(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_foreign_account_parse(monkeypatch)
    _install_commencement_with_unsupported_meta_johto(monkeypatch)
    observed_normalized: list[tuple[TemporalEvent, ...]] = []
    original_project = (
        process_pipeline.project_process_compile_signals_without_temporal_authority
    )

    def observe_normalized(**kwargs: Any) -> tuple[TemporalEvent, ...]:
        expected = tuple(
            _normalize_frontend_temporal_events(
                kwargs["compile_result"].temporal_events,
                amendment_id=kwargs["amendment_id"],
                target_statute=kwargs["parent_id"],
            )
        )
        observed_normalized.append(expected)
        projected = original_project(**kwargs)
        assert projected == expected
        return projected

    monkeypatch.setattr(
        process_pipeline,
        "project_process_compile_signals_without_temporal_authority",
        observe_normalized,
    )
    history_ops: list[LegalOperation] = []
    history_events: list[TemporalEvent] = []
    parent_xml = get_corpus().read_source("2023/127")
    assert parent_xml is not None
    state = ReplayState(
        ir=copy.deepcopy(
            StatuteContext.from_xml(
                parent_xml,
                _fi_label_postprocessor,
            ).base_ir
        )
    )
    before_ir = state.ir
    before_ops = tuple(history_ops)
    before_events = tuple(history_events)
    run = _run_process(
        "2019/222",
        "2004/699",
        history_ops=history_ops,
        history_temporal_events=history_events,
        state=state,
    )
    custody = _assert_capture_refusal_result(run)
    assert observed_normalized
    assert custody.refused_compile_temporal_events == observed_normalized[0]
    assert len(custody.refused_compile_temporal_events) == 1
    assert custody.refused_compile_temporal_events[0].kind == "commence"
    assert custody.refused_compile_temporal_events[0].effective == "2026-01-01"
    assert any(
        finding.kind == UNSUPPORTED_META_CLAUSE_RULE_ID
        for finding in run.surface.result.findings()
    )
    # Refused compile events must not enter the executable amendment stream.
    assert run.surface.result.temporal_events == ()
    assert run.surface.result.effect_lifecycle_events == ()
    assert run.surface.mutation_events == ()
    assert tuple(history_ops) == before_ops
    assert tuple(history_events) == before_events
    assert run.surface.result.output.ir is before_ir


def test_refusal_preserves_prior_temporal_history(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    override_model = _actionable_commencement_expiry_override_model()
    prior_op = _prior_history_op_affected_by_override()
    assert prior_op.source is not None
    prior_event = _prior_history_event_affected_by_override(source=prior_op.source)
    history_ops = [prior_op]
    history_events = [prior_event]
    before_ops = tuple(history_ops)
    before_events = tuple(history_events)
    before_expires = prior_op.source.expires
    before_source_id = id(prior_op.source)
    before_event_expires = prior_event.expires

    # Positive control: ordinary temporal postprocessor rewrites the prior op
    # expiry and emits a lifecycle override note for the same typed override.
    control_ops = [
        LegalOperation(
            op_id=prior_op.op_id,
            sequence=prior_op.sequence,
            action=prior_op.action,
            target=prior_op.target,
            source=OperationSource(
                statute_id="2004/1428",
                effective="2005-01-01",
                expires="2011-01-01",
            ),
        )
    ]
    control_notes: list[Any] = []
    parent_xml = get_corpus().read_source("2023/127")
    assert parent_xml is not None
    control_context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    control = ProcessTemporalPostprocessContext(
        amendment_id="2010/1314",
        parent_id="2004/1428",
        ctx_id="2004/1428",
        source_title="",
        johto="",
        source_model=override_model,
        scoped_commencement=override_model.scoped_commencement_effective_overrides("2010/1314"),
        state=ReplayState(ir=copy.deepcopy(control_context.base_ir)),
        replay_mode="legal_pit",
        amendment_issue_date=dt.date(2010, 1, 1),
        amendment_effective_date=dt.date(2010, 1, 1),
        lo_ops_out=[],
        compiled_ops_out=[],
        amendment_temporal_events=[],
        commencement_expiry_override_notes=control_notes,
        process_findings=[],
        record_finding=cast(Any, lambda *_args, **_kwargs: None),
        replay_print=lambda *_args, **_kwargs: None,
        replay_history_ops=control_ops,
        replay_history_temporal_events=[],
    )
    control.apply_commencement_expiry_overrides()
    assert control_ops[0].source is not None
    assert control_ops[0].source.expires == "2015-01-01"
    assert control_ops[0].source.expires != before_expires
    assert len(control_notes) == 1

    original_override = AmendmentSourceModel.commencement_expiry_override

    def forced_override(
        self: AmendmentSourceModel,
        amendment_id: str,
        **kwargs: Any,
    ) -> object:
        del self, amendment_id, kwargs
        return original_override(override_model, "2010/1314")

    monkeypatch.setattr(
        AmendmentSourceModel,
        "commencement_expiry_override",
        forced_override,
    )
    _install_foreign_account_parse(monkeypatch)
    _install_actionable_commencement_johto(monkeypatch)
    state = ReplayState(ir=copy.deepcopy(control_context.base_ir))
    before_ir = state.ir
    run = _run_process(
        "2019/222",
        "2004/699",
        prior_temporal_events=(prior_event,),
        history_ops=history_ops,
        history_temporal_events=history_events,
        state=state,
    )
    _assert_capture_refusal_result(run)
    assert tuple(history_ops) == before_ops
    assert tuple(history_events) == before_events
    assert history_ops[0] is prior_op
    assert history_events[0] is prior_event
    assert prior_op.source is not None
    assert prior_op.source.expires == before_expires
    assert id(prior_op.source) == before_source_id
    assert prior_event.expires == before_event_expires
    assert run.surface.result.effect_lifecycle_events == ()
    assert run.surface.mutation_events == ()
    assert run.surface.result.temporal_events == ()
    assert run.surface.result.output.ir is before_ir


def test_refusal_does_not_append_law_level_patches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Positive control: ordinary production collector emits LegalOperation
    # patches onto lo_ops_out for a real unscoped law-level text-patch candidate.
    control_ops: list[LegalOperation] = []
    collector_patches = extract_law_level_text_patch_los(
        _LAW_LEVEL_PATCH_JOHTO,
        amendment_id="2026/87",
        effective="2026-01-01",
    )
    assert len(collector_patches) == 1
    assert collector_patches[0].text_patch is not None
    parent_xml = get_corpus().read_source("2023/127")
    assert parent_xml is not None
    control_context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    control_model = AmendmentSourceModel.from_tree(
        etree.fromstring(parent_xml),
        source_ref="2023/127",
    )
    control = ProcessTemporalPostprocessContext(
        amendment_id="2026/87",
        parent_id="2023/127",
        ctx_id="2023/127",
        source_title="",
        johto=_LAW_LEVEL_PATCH_JOHTO,
        source_model=control_model,
        scoped_commencement=control_model.scoped_commencement_effective_overrides("2026/87"),
        state=ReplayState(ir=copy.deepcopy(control_context.base_ir)),
        replay_mode="legal_pit",
        amendment_issue_date=dt.date(2026, 1, 1),
        amendment_effective_date=dt.date(2026, 1, 1),
        lo_ops_out=control_ops,
        compiled_ops_out=[],
        amendment_temporal_events=[],
        commencement_expiry_override_notes=[],
        process_findings=[],
        record_finding=cast(Any, lambda *_args, **_kwargs: None),
        replay_print=lambda *_args, **_kwargs: None,
    )
    control.collect_law_level_text_patches()
    assert len(control_ops) == 1
    assert control_ops[0].text_patch is not None
    assert control_ops[0].text_patch.selector.match_text == "lupaviranomainen"

    # Full-production positive control: honest process with the same collector
    # candidate forced onto the postprocessor johto appends patches to lo_ops_out.
    original_run = ProcessTemporalPostprocessContext.run

    def run_with_patch_candidate(
        self: ProcessTemporalPostprocessContext,
    ) -> None:
        self.johto = _LAW_LEVEL_PATCH_JOHTO
        return original_run(self)

    monkeypatch.setattr(ProcessTemporalPostprocessContext, "run", run_with_patch_candidate)
    honest_ops: list[LegalOperation] = []
    honest = _run_process("2019/222", "2004/699", history_ops=honest_ops)
    assert type(honest.surface.result) is FinlandProcessPhaseResult
    assert honest.surface.result.original_operation_capture_refusal_accounts == ()
    honest_patches = [op for op in honest_ops if op.text_patch is not None]
    assert len(honest_patches) >= 1
    monkeypatch.setattr(ProcessTemporalPostprocessContext, "run", original_run)

    # Refusal: foreign Account reaches capture refusal; postprocess (and therefore
    # the law-level patch collector) does not append to current/historical streams.
    # Structural+patch johto still fails before capture on an unrelated extractor
    # seam — do not repair that family here; the collector candidate above is the
    # law-level witness, and refusal bypasses the collector entirely.
    history_ops: list[LegalOperation] = []
    history_events: list[TemporalEvent] = []
    postprocess_calls = {"n": 0}

    def counting_run(self: ProcessTemporalPostprocessContext) -> None:
        postprocess_calls["n"] += 1
        self.johto = _LAW_LEVEL_PATCH_JOHTO
        return original_run(self)

    monkeypatch.setattr(ProcessTemporalPostprocessContext, "run", counting_run)
    _install_foreign_account_parse(monkeypatch)
    _install_actionable_commencement_johto(monkeypatch)
    run = _run_process(
        "2019/222",
        "2004/699",
        history_ops=history_ops,
        history_temporal_events=history_events,
    )
    custody = _assert_capture_refusal_result(run)
    assert postprocess_calls["n"] == 0
    assert history_ops == []
    assert history_events == []
    assert run.surface.mutation_events == ()
    assert run.surface.result.temporal_events == ()
    assert run.surface.result.effect_lifecycle_events == ()
    assert not any(op.text_patch is not None for op in custody.operations)


def test_other_account_check_hostiles_still_bind_matching_hash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Hash-bound Account with substituted emitted checker still captures;
    # do not divert into original-operation capture refusal. Prove successful
    # capture binding on the *returned product*, not only the receiving input.
    from lawvm.finland import frontend_compile

    baseline = _run_process("2019/222", "2004/699")
    assert type(baseline.surface.result) is FinlandProcessPhaseResult
    assert baseline.surface.result.original_operation_capture_refusal_accounts == ()
    original_check = process_pipeline.check_source_expression_denominator
    original_capture = frontend_compile._capture_legal_operation_product
    captured_products: list[_LegalOperationProduct] = []

    def substitute_check(*args: Any, **kwargs: Any) -> object:
        agreement = original_check(*args, **kwargs)
        assert type(agreement) is SourceExpressionDenominatorAgreement
        return dataclasses.replace(
            agreement,
            account_root="sha256:" + "0" * 64,
        )

    def observe_capture(**kwargs: Any) -> _LegalOperationProduct:
        product = original_capture(**kwargs)
        assert type(product) is _LegalOperationProduct
        captured_products.append(product)
        return product

    monkeypatch.setattr(
        process_pipeline,
        "check_source_expression_denominator",
        substitute_check,
    )
    monkeypatch.setattr(
        frontend_compile,
        "_capture_legal_operation_product",
        observe_capture,
    )
    run = _run_process("2019/222", "2004/699")
    assert type(run.surface.result) is FinlandProcessPhaseResult
    assert run.surface.result.original_operation_capture_refusal_accounts == ()
    assert not any(
        finding.kind == FI_ORIGINAL_OPERATION_CAPTURE_DENOMINATOR_HASH_UNBOUND
        for finding in run.surface.result.findings()
    )
    result = run.receiving[0]
    assert FinlandParserDenominatorReceivingDisagreementCode.ACCOUNT_CHECK in (
        _codes(result)
    )
    assert type(result) is FinlandParserDenominatorReceivingDisagreement
    assert result.relation is not None
    received = result.relation.received_denominator
    assert type(received) is SourceExpressionDenominatorAccount
    parse_facts = result.relation.parse_facts
    assert type(parse_facts) is FinlandParserDenominatorParseFacts
    parser_input_hash = hashlib.sha256(
        parse_facts.parser_input_text.encode("utf-8")
    ).hexdigest()
    assert received.source_hash == parser_input_hash
    assert type(result.relation.emitted_account_check) is (
        SourceExpressionDenominatorAgreement
    )
    assert result.relation.emitted_account_check.account_root != (
        received.account_root
    )
    # Product postcondition: hostile capture returns a bound product whose
    # denominator hash/root match the parser input (clearing them must fail).
    assert len(captured_products) >= 1
    product = captured_products[-1]
    assert type(product) is _LegalOperationProduct
    assert product.parser_input_hash == parser_input_hash
    assert product.denominator_source_hash == parser_input_hash
    assert product.denominator_source_hash == received.source_hash
    assert product.denominator_account_root == received.account_root
    assert product.denominator_account_root is not None
    assert len(product.operations) >= 1
    assert type(product.lowering_diagnostics) is tuple


def test_capture_mismatch_with_disagreement_without_account_check_stays_loud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Receiving SELECTION disagreement (no ACCOUNT_CHECK) + capture mismatch
    # must not divert into refusal custody.
    from lawvm.finland import frontend_compile

    original_selector = process_acquisition.get_johtolause_source_selection

    def stale_path(raw: bytes) -> FinlandOperativeClauseSelection:
        selected = original_selector(raw)
        return dataclasses.replace(
            selected,
            block_xml_path=(
                *selected.block_xml_path[:-1],
                (selected.block_xml_path[-1][0], "999"),
            ),
        )

    def raise_unbound(**kwargs: Any) -> object:
        parse_result = kwargs["parse_result"]
        parser_input_hash = hashlib.sha256(
            parse_result.parser_input_text.encode("utf-8")
        ).hexdigest()
        raise FiOriginalOperationCaptureDenominatorHashUnbound(
            parser_input_hash=parser_input_hash,
            account_source_hash="f" * 64,
            account_root="sha256:" + "e" * 64,
            clause_text=parse_result.parser_input_text[:400],
            corrective_action="restore bound Account",
            operations=kwargs["operations"],
            lowering_diagnostics=kwargs["lowering_diagnostics"],
        )

    monkeypatch.setattr(
        process_acquisition,
        "get_johtolause_source_selection",
        stale_path,
    )
    monkeypatch.setattr(
        frontend_compile,
        "_capture_legal_operation_product",
        raise_unbound,
    )
    with pytest.raises(
        (FiOriginalOperationCaptureDenominatorHashUnbound, SelectedCompilerSourceCompilationFailure),
    ):
        _run_process("2019/222", "2004/699")


def test_unrelated_phase2_value_error_not_swallowed_under_account_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.finland import frontend_compile

    _install_foreign_account_parse(monkeypatch)

    def raise_unrelated(**_kwargs: Any) -> object:
        raise ValueError("synthetic unrelated phase-2 ValueError")

    monkeypatch.setattr(
        frontend_compile,
        "_capture_legal_operation_product",
        raise_unrelated,
    )
    with pytest.raises(ValueError, match="synthetic unrelated phase-2 ValueError"):
        _run_process("2019/222", "2004/699")


def test_unknown_denominator_species_stays_type_error_at_capture() -> None:
    parse_result = parse_clause("muutetaan 1 §")
    parse_result.source_expression_denominator = object()  # ty: ignore[invalid-assignment]
    with pytest.raises(TypeError, match="unknown denominator state"):
        _capture_legal_operation_product(
            parse_result=parse_result,
            operations=(),
            lowering_diagnostics=(),
        )


def test_precomputed_product_recapture_rejects_foreign_and_stale_binding() -> None:
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    amendment_xml = corpus.read_source("2026/87")
    assert parent_xml is not None
    assert amendment_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    master = ReplayState(ir=copy.deepcopy(context.base_ir))
    muutos_tree = etree.fromstring(amendment_xml)
    source_model = AmendmentSourceModel.from_tree(muutos_tree, source_ref="2026/87")
    honest_parse = parse_clause("muutetaan 1 §")
    product = _capture_legal_operation_product(
        parse_result=honest_parse,
        operations=(),
        lowering_diagnostics=(),
    )
    foreign_parse = parse_clause("muutetaan 1 §")
    foreign_account = parse_clause("muutetaan 1 § muu").source_expression_denominator
    assert type(foreign_account) is SourceExpressionDenominatorAccount
    foreign_parse.source_expression_denominator = foreign_account
    with pytest.raises(
        (FiOriginalOperationCaptureDenominatorHashUnbound, SelectedCompilerSourceCompilationFailure),
    ):
        normalize_and_compile_ops(
            johto="muutetaan 1 §",
            muutos_tree=muutos_tree,
            master=master,
            amendment_id="2026/87",
            source_title="t",
            used_preamble_body_fallback=False,
            parent_id="2023/127",
            parse_result=foreign_parse,
            source_model=source_model,
            precomputed_legal_operation_product=product,
            legal_operation_product_out=[],
        )
    with pytest.raises(
        ValueError,
        match="precomputed original legal operation snapshot is absent or changed",
    ):
        normalize_and_compile_ops(
            johto="kumotaan 99 §",
            muutos_tree=muutos_tree,
            master=master,
            amendment_id="2026/87",
            source_title="t",
            used_preamble_body_fallback=False,
            parent_id="2023/127",
            parse_result=parse_clause("kumotaan 99 §"),
            source_model=source_model,
            precomputed_legal_operation_product=product,
            legal_operation_product_out=[],
        )


def test_refusal_observer_sinks_receive_nonpositive_terminals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import lawvm.finland.fi_candidate_account as fi_candidate_account

    _install_foreign_account_parse(monkeypatch)
    # Observe the real internal assessment list allocated when repeated-shadow
    # output forces a distinct sink from the caller assessment output list.
    observed_routes = _observe_dual_route_assessment_sinks(monkeypatch)
    candidate_accounts: list[Any] = []
    qualifications: list[Any] = []
    assessments: list[Any] = []
    repeated_shadows: list[Any] = []
    # Arm repeated-shadow output so process_pipeline uses a distinct internal
    # assessment sink and mirrors onto the caller assessment output sink.
    positive_builder_calls = {"n": 0}

    def refuse_positive_builder(*_args: Any, **_kwargs: Any) -> object:
        positive_builder_calls["n"] += 1
        raise AssertionError(
            "positive candidate builder must not run under capture refusal"
        )

    monkeypatch.setattr(
        fi_candidate_account,
        "build_fi_2000_1021_candidate_account",
        refuse_positive_builder,
    )
    run = _run_process(
        "2000/1021",
        "1995/283",
        draft_candidate_accounts_out=candidate_accounts,
        draft_candidate_population_qualifications_out=qualifications,
        draft_authorization_assessments_out=assessments,
        draft_repeated_shadows_out=repeated_shadows,
    )
    _assert_capture_refusal_result(run)
    assert len(candidate_accounts) == 1
    assert type(candidate_accounts[0]) is FiCandidateAccountRejection
    assert len(qualifications) == 1
    assert type(qualifications[0]) is FiCandidatePopulationQualificationRejection
    assert len(assessments) == 1
    assert type(assessments[0]) is FiAuthorizationAssessmentRejected
    assert assessments[0].rejection_code == _REFUSAL_ASSESSMENT_CODE
    # Dual-route conservation: exact rejection on both internal and caller sinks.
    assert observed_routes["output_sink"] is assessments
    assert observed_routes["internal_sink"] is not None
    assert observed_routes["internal_sink"] is not assessments
    internal_assessments = observed_routes["internal_snapshot"]
    assert len(internal_assessments) == 1
    assert type(internal_assessments[0]) is FiAuthorizationAssessmentRejected
    assert internal_assessments[0].rejection_code == _REFUSAL_ASSESSMENT_CODE
    assert internal_assessments[0] is assessments[0]
    assert len(repeated_shadows) == 1
    assert type(repeated_shadows[0]) is FiRepeatedShadowRejected
    assert repeated_shadows[0].code is (
        FiRepeatedShadowRejectionCode.INPUT_MISMATCH
    )
    assert positive_builder_calls["n"] == 0


def test_refusal_only_builder_merge_and_reconstruction_forward_custody(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refusal-only FI constructor/builder, merge, and reconstruction forwarding."""

    # Honest selected account first (before foreign-account parse) so the outer
    # process_muutoslaki reconstruction branch can install retained context.
    from lawvm.finland.strict_profile import default_finland_strict_profile

    admission = _admit_primary_selected_handoff("2026/87")
    corpus = get_corpus()
    parent_xml = corpus.read_source("2023/127")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    strict_profile = default_finland_strict_profile()
    honest_selected = process_pipeline.process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            strict_profile=strict_profile,
            compiler_source_handoff=admission,
        ),
    )
    assert type(honest_selected) is FinlandProcessPhaseResult
    honest_fi = honest_selected
    assert len(honest_fi.selected_compiler_source_compilation_accounts) == 1
    selected_account = honest_fi.selected_compiler_source_compilation_accounts[0]

    _install_foreign_account_parse(monkeypatch)
    # Foreign-account capture refusal stays on retained outside compatibility;
    # maintained complete custody refuses substituted parse footing earlier.
    run = _run_process("2019/222", "2004/699")
    custody = _assert_capture_refusal_result(run)
    assert type(run.surface.result) is FinlandProcessPhaseResult

    # Refusal-only constructor: nonempty custody alone retains FI result species.
    refusal_only = FinlandProcessPhaseResult(
        output=run.surface.result.output,
        findings=(custody.capture_finding,),
        expected_source_waves=(),
        checked_transition_history_evidence=(),
        original_operation_capture_refusal_accounts=(custody,),
    )
    assert refusal_only.original_operation_capture_refusal_accounts == (custody,)
    with pytest.raises(ValueError, match="requires retained"):
        FinlandProcessPhaseResult(
            output=run.surface.result.output,
            expected_source_waves=(),
            checked_transition_history_evidence=(),
        )

    # Builder selection: refusal accounts alone mint FinlandProcessPhaseResult.
    builder = ProcessResultBuilder(
        amendment_id="2026/87",
        buffers=ProcessSignalBuffers.empty(),
        migration_ledger=MigrationLedger(),
        migration_ledger_initial_len=0,
        sinks=ProcessCompatSinks(
            None, None, None, None, None, None, None, None
        ),
        original_operation_capture_refusal_accounts=(custody,),
    )
    built = builder.build(run.surface.result.output)
    assert type(built) is FinlandProcessPhaseResult
    assert built.original_operation_capture_refusal_accounts == (custody,)

    # Merge conserves custody: FI/FI concatenates; plain PhaseResult contributes ().
    merged_fi = refusal_only.merge(refusal_only)
    assert merged_fi.original_operation_capture_refusal_accounts == (
        custody,
        custody,
    )
    plain_partner = PhaseResult(output=run.surface.result.output, findings=())
    merged_plain = refusal_only.merge(plain_partner)
    assert type(merged_plain) is FinlandProcessPhaseResult
    assert merged_plain.original_operation_capture_refusal_accounts == (custody,)

    # Reconstruction forwarding: source-formula cleanup preserves custody.
    cleaned_phase = process_pipeline._record_source_formula_cleanup_failure(
        refusal_only,
        error=RuntimeError("synthetic source-formula cleanup failure"),
        amendment_id="2026/87",
    )
    assert type(cleaned_phase) is FinlandProcessPhaseResult
    cleaned = cast(FinlandProcessPhaseResult, cleaned_phase)
    assert cleaned.original_operation_capture_refusal_accounts == (custody,)
    assert cleaned.original_operation_capture_refusal_accounts[0] is custody
    assert any(
        finding.detail.get("rule_id") == "FI_SOURCE_FORMULA_CLEANUP_FAILURE"
        for finding in cleaned.findings()
    )

    # Drive the actual outer process_muutoslaki selected-account reconstruction
    # branch (~2282–2315): resolved returns FI refusal custody with empty
    # selected accounts while the seeded binding retains a selected account, so
    # the outer reconstruction must forward custody (not a copied constructor).
    def force_outer_reconstruction_resolved(
        process_call: Any,
        **_kwargs: Any,
    ) -> FinlandProcessPhaseResult:
        binding_out = process_call.selected_compilation_binding_out
        assert binding_out is not None and len(binding_out) == 1
        binding = binding_out[0]
        binding.account = selected_account
        binding.unpublished_terminal = None
        return FinlandProcessPhaseResult(
            output=run.surface.result.output,
            findings=(custody.capture_finding,),
            expected_source_waves=(),
            checked_transition_history_evidence=(),
            original_operation_capture_refusal_accounts=(custody,),
            selected_compiler_source_compilation_accounts=(),
        )

    monkeypatch.setattr(
        process_pipeline,
        "process_muutoslaki_resolved",
        force_outer_reconstruction_resolved,
    )
    reconstructed = process_pipeline.process_muutoslaki(
        ProcessAmendmentRequest(
            amendment_id="2026/87",
            state=ReplayState(ir=copy.deepcopy(context.base_ir)),
            ctx=context,
            replay_mode="legal_pit",
            parent_id="2023/127",
            corpus=corpus,
            strict_profile=strict_profile,
            compiler_source_handoff=admission,
        ),
    )
    assert type(reconstructed) is FinlandProcessPhaseResult
    reconstructed_fi = cast(FinlandProcessPhaseResult, reconstructed)
    assert reconstructed_fi.selected_compiler_source_compilation_accounts == (
        selected_account,
    )
    assert reconstructed_fi.selected_compiler_source_compilation_accounts[0] is (
        selected_account
    )
    assert reconstructed_fi.original_operation_capture_refusal_accounts == (
        custody,
    )
    assert reconstructed_fi.original_operation_capture_refusal_accounts[0] is custody
