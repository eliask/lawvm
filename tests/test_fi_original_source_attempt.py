"""The farchive main-XML census is the replay attempt's scope operand.

The capture is read from the corpus the attempt already opened. It is not an
HTTP fetch. History is now compiled privately for the protected route and the
existing selected-cut owner is checked; the outward publication guard still
withholds. ``1920/26`` is not a positive answer.
"""

from dataclasses import replace
from hashlib import sha256
import json
import sys
from typing import Any, cast

import pytest

from lawvm.core.selected_legal_state_cut import (
    BaseOriginUnavailable,
    LocusOutcome,
    MaterializationCompleted,
)
from lawvm.core.ir import CommittedContributionWriteOrigin, IRStatute
from lawvm.core.timeline_results import VerifiedTimelineCompilation
from lawvm.core.address_closed_legal_state import LegalStateScope
from lawvm.finland.enactment_genesis import FragmentCompositionCheckViolation
from lawvm.finland.strict_profile import default_finland_strict_profile
from lawvm.finland.corpus import get_corpus
from lawvm.finland.corrigendum import (
    BaseSourceCorrectionDisposition,
    apply_amendment_source_corrections,
    apply_base_source_corrections,
)
from lawvm.finland.archive_store import ArchiveCorpusStore
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.ops import get_replay_profile
from lawvm.finland.original_enactment_source_completeness.absence import (
    AbsenceCompartmentStatus,
    CapturedOriginalPopulation,
    ReplayOriginalSourceCapture,
)
from lawvm.finland.replay_capture import ReplayCaptureSinks
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_pipeline import ReplayPlan, ReplaySignalBuffers
from lawvm.finland.replay_product_assembly import assemble_replay_products, ReplayProductAssemblyRequest
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.finland.replay_products import (
    FI_SELECTED_LEGAL_STATE_PIT_INPUT_SOURCE_POLICY_ID,
    FiMaterializedTimelinePopulationProjection,
    validate_replay_products,
)
from lawvm.finland.selected_legal_state_projection import (
    selected_legal_state_residual_projection,
)
from lawvm.finland.statute import (
    FiReplayComponentStatus,
    ReplayState,
    StatuteContext,
)
from lawvm.finland.transparent_direct_section_family_assembly import (
    TransparentFamilyAdmissionDisposition,
    TransparentDirectSectionFamilyAssemblyRefusal,
    TransparentFamilyAssemblyEvaluation,
    _evaluate_transparent_family_selected_state_admitted,
    evaluate_transparent_direct_section_family_assembly,
    evaluate_transparent_family_selected_state,
    protected_family_may_compile_private_history,
)
from lawvm.finland.transparent_store import TransparentCorpusStore
from tests.corpus_pin_helpers import replay_xml_for_test


def _capture_original(corpus: object, work_id: str) -> CapturedOriginalPopulation:
    return cast(
        ArchiveCorpusStore | TransparentCorpusStore,
        corpus,
    ).capture_original_source_population(work_id)


def _replay_source(capture: CapturedOriginalPopulation, raw: bytes) -> ReplayOriginalSourceCapture:
    return ReplayOriginalSourceCapture(
        population=capture,
        allow_corrections=True,
        application=apply_base_source_corrections(raw, capture.work_id, allow_corrections=True),
    )


def _request(plan: ReplayPlan, corpus: object) -> ReplayProductAssemblyRequest:
    return ReplayProductAssemblyRequest(
        parent_id=plan.parent_id,
        mode="legal_pit",
        as_of="2024-01-01",
        profile=plan.replay_profile,
        plan=plan,
        corpus=corpus,
        oracle_selector=None,
        replay_fold_state=plan.initial_state,
        capture_sinks=ReplayCaptureSinks(compiled_ops=[], legal_operations=[], failed_ops=[]),
        signals=ReplaySignalBuffers.empty(),
        build_full_products=False,
        strict_johto_temporal=False,
        replay_meta_out={},
        replay_print=lambda _message: None,
        debug_enabled=False,
        debug_log=lambda _label, _value: None,
        quiet=True,
        allow_base_source_corrections=True,
    )


def _plan(work_id: str, owned: bytes) -> ReplayPlan:
    application = apply_base_source_corrections(owned, work_id, allow_corrections=True)
    ctx = StatuteContext.from_xml(application.source_bytes, _fi_label_postprocessor)
    body = ctx.base_ir
    profile = get_replay_profile("legal_pit")
    return ReplayPlan(
        parent_id=work_id,
        replay_mode="legal_pit",
        replay_profile=profile,
        ctx=ctx,
        initial_state=ReplayState(ir=body),
        amendment_records=[],
        amendment_ids=[],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
        base_source_correction=application,
    )


def _refuse(plan: ReplayPlan, corpus: object):
    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as caught:
        assemble_replay_products(_request(plan, corpus))
    evaluation = caught.value.evaluation
    assert evaluation.selected_legal_state_present is False
    return evaluation


def _replay_corrected_base(
    work_id: str, *, allow_corrections: bool = True, build_full_products: bool = False,
):
    corpus = get_corpus()
    raw = corpus.read_source(work_id)
    if raw is None:
        pytest.skip(f"Finlex archive source unavailable for {work_id}")
    profile = replace(
        default_finland_strict_profile(),
        allows_source_correction_rules=allow_corrections,
    )
    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as caught:
        replay_xml(request=ReplayXmlRequest(
            parent_id=work_id,
            mode="legal_pit",
            as_of="2020-03-19" if work_id == "2020/125" else "2100-01-01",
            quiet=True,
            strict_profile=profile,
            corpus=corpus,
            build_full_products=build_full_products,
            include_attachment_supplements=build_full_products,
        ))
    evaluation = caught.value.evaluation
    assert type(evaluation.checked_base_premise) is BaseOriginUnavailable
    assert evaluation.checked_origin is None
    assert evaluation.planned_genesis_origin is None
    assert evaluation.selected_legal_state_present is False
    assert "missing_checked_base_origin,history_not_compiled" in evaluation.reason_code
    return raw, evaluation.original_source_absence


@pytest.mark.parametrize("build_full_products", [False, True], ids=["reduced", "full"])
@pytest.mark.parametrize("omitted", ["policy", "application", "both"])
def test_replay_requires_correction_operands_at_assembly(
    monkeypatch: pytest.MonkeyPatch, build_full_products: bool, omitted: str,
) -> None:
    from lawvm.finland import replay_entrypoint

    assemble = replay_entrypoint.assemble_replay_products

    def omit_operands(request: ReplayProductAssemblyRequest):
        assert request.build_full_products is build_full_products
        assert request.allow_base_source_corrections is False
        application = request.plan.base_source_correction
        assert application is not None
        assert application.disposition is BaseSourceCorrectionDisposition.REJECTED
        assert application.source_bytes == request.plan.ctx.operative_body_xml_bytes
        if omitted in {"policy", "both"}:
            request = replace(request, allow_base_source_corrections=None)
        if omitted in {"application", "both"}:
            request = replace(request, plan=replace(request.plan, base_source_correction=None))
        return assemble(request)

    monkeypatch.setattr(replay_entrypoint, "assemble_replay_products", omit_operands)
    raw, absence = _replay_corrected_base(
        "2020/125", allow_corrections=False, build_full_products=build_full_products,
    )
    assert absence is not None
    assert absence.reads[0].owned_bytes == raw
    assert absence.base_source_correction is None
    assert absence.assessment.unresolved_obligations == ("base_source_correction_binding_mismatch",)


@pytest.mark.parametrize(
    ("work_id", "op_id", "raw_digest", "derived_digest", "allow_corrections"),
    [
        ("2020/125", "body_patch/2020/125/0",
         "9035a13c28e24c0c975c05e4639f311af5790d7a7d11b1cb009d2a8e4619c775",
         "d6b986c6394461f724c8cdcc1292f703724046eb7fab7844f6c40cb1f711e629", True),
        ("2020/125", "body_patch/2020/125/0",
         "9035a13c28e24c0c975c05e4639f311af5790d7a7d11b1cb009d2a8e4619c775",
         "d6b986c6394461f724c8cdcc1292f703724046eb7fab7844f6c40cb1f711e629", False),
        ("1996/497", "corr/inline/1996/497/1",
         "ec29968da419a75dab4a13bf83a2ae738269b87a7bb0c1ef6da9ec6f8b1ad1bc",
         "771991f66ec59ac98af68327f5b77e2a1fa08d30f4dbaa4f5e94d88613377afa", True),
    ],
)
def test_replay_receives_corrected_base_provenance_without_legal_origin(
    monkeypatch, work_id, op_id, raw_digest, derived_digest, allow_corrections,
) -> None:
    from lawvm.finland.enactment_genesis import whole_work_original_consumption
    from lawvm.finland.enactment_genesis.original_source_scope import OriginalSourceScopeBlocker

    receive = whole_work_original_consumption.checked_base_legal_state_and_origin
    received = []

    def observe_scope(request, composition, source_scope, **kwargs):
        received.append(source_scope)
        return receive(request, composition, source_scope, **kwargs)

    monkeypatch.setattr(
        whole_work_original_consumption, "checked_base_legal_state_and_origin", observe_scope,
    )
    raw, absence = _replay_corrected_base(work_id, allow_corrections=allow_corrections)
    (scope,) = received
    assert scope.qualified_regime is None
    assert OriginalSourceScopeBlocker.SOURCE_REGIME_ADEQUACY_UNQUALIFIED in scope.blockers
    assert absence is not None
    assert absence.assessment.unresolved_obligations == ()
    main, swedish = absence.reads
    assert main.locator == f"finlex://sd/{work_id}/fin/main.xml"
    assert main.declared_language == "fin"
    assert main.owned_bytes == raw
    assert main.content_digest == raw_digest
    assert swedish.locator == f"finlex://sd/{work_id}/swe/main.xml"
    assert swedish.declared_language == "swe"
    correction = absence.base_source_correction
    assert correction is not None
    assert correction.work_id == work_id
    assert correction.evidence is not None
    assert correction.evidence.correction_op_ids == (op_id,)
    assert correction.evidence.pre_correction_digest.digest == raw_digest
    assert correction.evidence.corrected_digest.digest == derived_digest
    if allow_corrections:
        assert correction.disposition is BaseSourceCorrectionDisposition.APPLIED
        assert sha256(correction.source_bytes).hexdigest() == derived_digest
    else:
        assert correction.disposition is BaseSourceCorrectionDisposition.REJECTED
        assert correction.source_bytes == raw


@pytest.mark.parametrize(
    "fault",
    ["missing_claim", "missing_rejected_claim", "missing_evidence", "work", "operation", "pre_digest",
     "post_digest", "disposition", "application_bytes", "selected_bytes"],
)
def test_replay_refuses_unbound_base_correction_claim(monkeypatch, fault) -> None:
    from lawvm.finland import replay_entrypoint

    prepare = replay_entrypoint.prepare_replay_plan

    def alter_plan(*args, **kwargs):
        plan = prepare(*args, **kwargs)
        correction = plan.base_source_correction
        assert correction is not None and correction.evidence is not None
        evidence = correction.evidence
        if fault in {"missing_claim", "missing_rejected_claim"}:
            return replace(plan, base_source_correction=None)
        if fault == "selected_bytes":
            ctx = replace(plan.ctx, base_body_xml_bytes=correction.source_bytes + b"\n")
            return replace(plan, ctx=ctx)
        if fault == "missing_evidence":
            correction = replace(correction, evidence=None)
        elif fault == "work":
            correction = replace(correction, work_id="2020/130")
        elif fault == "operation":
            correction = replace(correction, evidence=replace(evidence, correction_op_ids=("body_patch/2020/125/1",)))
        elif fault == "pre_digest":
            correction = replace(correction, evidence=replace(
                evidence, pre_correction_digest=replace(evidence.pre_correction_digest, digest="1" * 64),
            ))
        elif fault == "post_digest":
            correction = replace(correction, evidence=replace(
                evidence, corrected_digest=replace(evidence.corrected_digest, digest="2" * 64),
            ))
        elif fault == "disposition":
            correction = replace(correction, disposition=BaseSourceCorrectionDisposition.REJECTED)
        elif fault == "application_bytes":
            correction = replace(correction, source_bytes=correction.source_bytes + b"\n")
        return replace(plan, base_source_correction=correction)

    monkeypatch.setattr(replay_entrypoint, "prepare_replay_plan", alter_plan)
    allow_corrections = fault != "missing_rejected_claim"
    _, absence = _replay_corrected_base("2020/125", allow_corrections=allow_corrections)
    assert absence is not None
    assert absence.base_source_correction is None
    assert "base_source_correction_binding_mismatch" in absence.assessment.unresolved_obligations
    assert ("selected_main_bytes_mismatch" in absence.assessment.unresolved_obligations) == allow_corrections


@pytest.mark.parametrize(
    ("fault", "obligation"),
    [
        ("missing_capture", None),
        ("missing_main", "selected_main_population_mismatch"),
        ("duplicate_main", "selected_main_population_mismatch"),
        ("wrong_locator", "selected_main_population_mismatch"),
        ("wrong_language", "source_expression_context_unqualified:finlex://sd/2020/125/fin/main.xml"),
        ("missing_sibling_query", "captured_query_population_mismatch"),
        ("corrected_capture", "base_source_correction_binding_mismatch"),
    ],
)
def test_replay_correction_keeps_capture_checks(monkeypatch, fault, obligation) -> None:
    from lawvm.finland import replay_product_assembly

    capture_source = replay_product_assembly._farchive_original_source_capture

    def alter_capture(*args, **kwargs):
        capture = capture_source(*args, **kwargs)
        assert capture is not None
        fin, swe = capture.queries
        (main,) = fin.reads
        if fault == "missing_capture":
            return None
        if fault == "missing_sibling_query":
            return replace(capture, queries=(fin,))
        if fault == "missing_main":
            reads = ()
        elif fault == "duplicate_main":
            reads = (main, main)
        elif fault == "wrong_locator":
            reads = (replace(main, locator=main.locator.replace("main.xml", "elsewhere.xml")),)
        elif fault == "corrected_capture":
            assert main.owned_bytes is not None
            corrected = apply_base_source_corrections(
                main.owned_bytes, "2020/125", allow_corrections=True,
            )
            reads = (replace(main, owned_bytes=corrected.source_bytes),)
        else:
            reads = (replace(main, owned_bytes=swe.reads[0].owned_bytes),)
        return replace(capture, queries=(replace(fin, reads=reads), swe))

    monkeypatch.setattr(replay_product_assembly, "_farchive_original_source_capture", alter_capture)
    _, absence = _replay_corrected_base("2020/125")
    if obligation is None:
        assert absence is None
    else:
        assert absence is not None
        assert absence.base_source_correction is None
        assert obligation in absence.assessment.unresolved_obligations


@pytest.mark.parametrize("build_full_products", [False, True], ids=["reduced", "full"])
@pytest.mark.parametrize("work_id", ["2020/125", "2023/127"])
def test_replay_withholds_when_an_enumerated_swedish_read_is_lost(
    monkeypatch: pytest.MonkeyPatch, build_full_products: bool, work_id: str,
) -> None:
    from lawvm.finland import replay_product_assembly

    capture_source = replay_product_assembly._farchive_original_source_capture
    locator = f"finlex://sd/{work_id}/swe/main.xml"

    def omit_read(*args, **kwargs):
        capture = capture_source(*args, **kwargs)
        assert capture is not None
        fin, swe = capture.queries
        assert swe.locators == (locator,)
        assert tuple(read.locator for read in swe.reads) == (locator,)
        return replace(capture, queries=(fin, replace(swe, reads=())))

    monkeypatch.setattr(replay_product_assembly, "_farchive_original_source_capture", omit_read)
    raw, absence = _replay_corrected_base(work_id, build_full_products=build_full_products)

    assert absence is not None
    assert absence.base_source_correction is None
    (finnish,) = absence.reads
    assert finnish.owned_bytes == raw
    account = absence.assessment
    assert account.queries[1].locators == (locator,)
    assert not account.queries[1].enumeration_closed
    assert f"missing_locator_read:{locator}" in account.unresolved_obligations
    assert account.attachment_status is AbsenceCompartmentStatus.NOT_PROVED
    assert account.supplement_status is AbsenceCompartmentStatus.NOT_PROVED


def test_2024_33_base_scope_excludes_the_operative_clause_operation() -> None:
    raw = get_corpus().read_source("2024/33")
    if raw is None:
        pytest.skip("Finlex archive source unavailable for 2024/33")
    base = apply_base_source_corrections(raw, "2024/33", allow_corrections=True)
    amendment = apply_amendment_source_corrections(raw, "2024/33")
    assert base.evidence is not None
    assert base.evidence.correction_op_ids == ("body_patch/2024/33/0",)
    assert base.excluded_operative_clause_op_ids == ("corr/2024/33/0",)
    assert amendment.correction_op_ids == ("corr/2024/33/0", "body_patch/2024/33/0")
    assert sha256(base.source_bytes).hexdigest() == (
        "bf283a3718a8a90fe63d80247814a8d186ecadd149118d0462fa23f5ee2e76bd"
    )


def test_base_only_2022_368_reaches_planner_owned_initial_history() -> None:
    """A checked genesis seeds a zero-amendment horizon without a fake wave."""
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        GenesisBaseSeedProjectionReceipt,
    )

    corpus = get_corpus()
    capture = _capture_original(corpus, "2022/368")
    assert capture.work_id == "2022/368"
    owned = corpus.read_source("2022/368")
    assert owned is not None
    plan = _plan("2022/368", owned)

    products = assemble_replay_products(_request(plan, corpus))

    assert type(products.selected_legal_state) is MaterializationCompleted
    text = irnode_to_text(products.materialized_state.ir)
    assert "0,50 euroa" in text
    assert "1,50 euroa" not in text
    assert type(products.genesis_base_seed_projection_receipt) is (
        GenesisBaseSeedProjectionReceipt
    )


def test_real_2022_368_zero_amendment_horizon_serves_base_text() -> None:
    """Real discovery accounts for the amendment before temporal exclusion."""
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest

    replay = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2022/368",
            mode="legal_pit",
            quiet=True,
            stop_before="2022/1050",
            as_of="2022-12-31",
            build_full_products=False,
        )
    )
    text = irnode_to_text(replay.materialized_state.ir)
    assert "0,50 euroa" in text
    assert "1,50 euroa" not in text


def test_empty_compile_remains_unverified() -> None:
    """Plain NoContributionHistory is not promoted to a checked genesis."""
    from lawvm.core.timeline import compile_timelines_ex

    corpus = get_corpus()
    owned = corpus.read_source("2022/368")
    assert owned is not None
    plan = _plan("2022/368", owned)
    base = IRStatute(
        statute_id="2022/368",
        title=plan.ctx.title,
        body=plan.ctx.base_ir,
    )

    compiled = compile_timelines_ex(base, [], base_date="2022-06-01")

    assert compiled.verified_compilation is None
    assert compiled.required_effect_influence_account is None


def test_selected_read_payload_does_not_treat_empty_text_as_absence() -> None:
    """A completed empty node is selected; only a proved query miss is absent."""
    from lawvm.api.selected_read import state_payload_for_outcome

    corpus = get_corpus()
    owned = corpus.read_source("2022/368")
    assert owned is not None
    products = assemble_replay_products(_request(_plan("2022/368", owned), corpus))
    completed = products.selected_legal_state
    assert type(completed) is MaterializationCompleted

    selected_empty = state_payload_for_outcome(
        completed,
        statute_id="2022/368",
        jurisdiction="fi",
        provision="1 §",
        as_of="2024-01-01",
        query_type="governing",
        territory=None,
        rendered="",
        provision_found=True,
    )
    assert selected_empty["provision_status"] == "selected"
    assert selected_empty["text"] == {"rendered": "", "available": False}

    not_found = state_payload_for_outcome(
        completed,
        statute_id="2022/368",
        jurisdiction="fi",
        provision="999 §",
        as_of="2024-01-01",
        query_type="governing",
        territory=None,
        rendered="",
        provision_found=False,
    )
    assert not_found["provision_status"] == "address_not_found"
    assert not_found["text"] == {"rendered": "", "available": False}


def test_forged_genesis_seed_population_refuses_verified_binding() -> None:
    """A coherently re-rooted genesis input cannot bind a different seed."""
    from lawvm.core.timeline import (
        TimelineCheckedHistoryOutputBindingRefusal,
        compile_timelines_ex,
    )
    from lawvm.finland.helpers import fi_label_norm

    corpus = get_corpus()
    owned = corpus.read_source("2022/368")
    assert owned is not None
    ctx = StatuteContext.from_xml(owned, _fi_label_postprocessor)
    base = IRStatute(
        statute_id="2022/368",
        title=ctx.title,
        body=ctx.base_ir,
    )
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="2022/368",
        owned_bytes=owned,
        replay_base=base,
        replay_source=_replay_source(_capture_original(corpus, "2022/368"), owned),
        genesis_branch_id="actual",
    )
    genesis = evaluation.genesis_initial_history
    assert genesis is not None
    forged = replace(
        genesis,
        base_seed_occurrence_roots=(
            *genesis.base_seed_occurrence_roots[:-1],
            "sha256:" + "0" * 64,
        ),
    )

    with pytest.raises(
        TimelineCheckedHistoryOutputBindingRefusal,
        match="base seed population differs",
    ):
        compile_timelines_ex(
            base,
            [],
            base_date="2022-06-01",
            label_norm=fi_label_norm,
            label_normalization_policy_id="fi_label_norm_v1",
            genesis_initial_history=forged,
        )


def test_real_2022_368_compiles_from_farchive_census() -> None:
    """The farchive main-XML source alone carries the base and its amendment."""

    from lawvm.core.ir_helpers import irnode_to_text

    master = replay_xml_for_test("2022/368", mode="legal_pit", quiet=True)
    text = irnode_to_text(master.ir)
    assert "0,50 euroa" not in text
    assert "1,50 euroa" in text


def test_real_2021_186_serves_checked_same_instant_amendment() -> None:
    """The real consumer applies 2021/194 over the base at their shared instant."""

    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.core.selected_legal_state_cut import (
        FI_SELECTED_CUT_COMMITTED_CONTRIBUTION_OVERRIDES_BASE_V1,
        MaterializationCompleted,
    )
    from lawvm.finland.section_keys import extract_ir_sections

    master = replay_xml_for_test(
        "2021/186",
        mode="legal_pit",
        as_of="2021-12-31",
        quiet=True,
    )
    sections = extract_ir_sections(master.ir)
    assert "Valmiuslain 106 §:n 1 momentissa" in irnode_to_text(
        sections["section:2"]
    )
    assert "Valmiuslain 107 §:ssä" in irnode_to_text(sections["section:3"])

    served = master.products.selected_legal_state
    assert type(served) is MaterializationCompleted
    assert any(
        FI_SELECTED_CUT_COMMITTED_CONTRIBUTION_OVERRIDES_BASE_V1
        in candidate.reasons
        for row in served.cut.loci
        for candidate in row.candidates
    )
    assert len(master.products.selected_legal_state_residuals) == 11
    assert (
        len(master.products.selected_legal_state_documentary_residuals)
        == 11
    )


def test_real_2023_127_private_history_reaches_a_completed_selected_cut(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The protected route reaches the cut owner with the actual history.

    The replay product carries the cut owner's completed value whole; its
    materialized tree is that value's body projection.
    """
    from lawvm.finland import replay_product_assembly as assembly_module

    def _retired_v1_producer(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("the production cut re-entered the V1 selection/assembly producer")

    monkeypatch.setattr(
        "lawvm.core.selected_legal_state_cut.compute_selected_legal_state",
        _retired_v1_producer,
    )

    real_build = assembly_module.build_replay_products
    captured_sinks: list[object] = []
    captured_base_dates: list[str] = []
    captured_parent_base_dates: list[str] = []
    validate_calls: list[str] = []
    projection_calls: list[str] = []

    def _capture_sink(**kwargs: Any) -> object:
        captured_sinks.append(kwargs.get("timeline_compilation_out"))
        captured_base_dates.append(str(kwargs.get("base_date") or ""))
        population = kwargs.get("finland_parent_expected_population")
        if population is not None:
            captured_parent_base_dates.append(str(population.base_date))
        return real_build(**kwargs)

    real_validate = assembly_module.validate_replay_products

    def _counting_validate(*args: Any, **kwargs: Any) -> list[str]:
        validate_calls.append(str(kwargs.get("statute_id")))
        return real_validate(*args, **kwargs)

    real_project = assembly_module.project_replay_products

    def _counting_project(request: Any) -> object:
        projection_calls.append(str(request.parent_id))
        return real_project(request)

    monkeypatch.setattr(
        assembly_module, "build_replay_products", _capture_sink
    )
    monkeypatch.setattr(
        assembly_module, "validate_replay_products", _counting_validate
    )
    monkeypatch.setattr(
        assembly_module, "project_replay_products", _counting_project
    )
    result = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        as_of="2100-01-01",
        quiet=True,
        build_full_products=False,
        strict_profile=default_finland_strict_profile(),
    )
    outcome = result.products.selected_legal_state
    # The history consumer dates the base from the planned genesis origin's
    # single checked wave, not from a separately assembled date string.
    assert captured_base_dates
    assert set(captured_base_dates) == {"2023-01-31"}
    if captured_parent_base_dates:
        assert set(captured_parent_base_dates) == {"2023-01-31"}
    genesis_receipt = result.products.genesis_base_seed_projection_receipt
    assert genesis_receipt is not None
    assert genesis_receipt.base_seed_address_count == 25
    assert type(outcome) is MaterializationCompleted
    assert outcome.value.scope is LegalStateScope.FULL_WORK
    assert result.ir == outcome.value.body
    assert result.products.materialized_state.ir == outcome.value.body
    # build_full_products=False leaves the full PIT product spec unbuilt; the
    # selected-state profile carries its own materialization stage.
    assert result.products.materialization_spec is None
    # The selected-state profile does not attach history timelines without a
    # materialization spec, so the served product passes its own validator.
    assert result.products.timelines is None
    assert (
        validate_replay_products(
            result.ctx,
            result.products,
            statute_id="2023/127",
        )
        == []
    )
    assert not [
        finding
        for finding in result.findings
        if finding.kind == "APPLY.REPLAY_PRODUCT_INVARIANT_VIOLATION"
    ]
    residual_account = selected_legal_state_residual_projection(
        outside_fragment_residuals=(
            result.products.selected_legal_state_residuals
        ),
        documentary_outside_value_residuals=(
            result.products.selected_legal_state_documentary_residuals
        ),
    )
    assert residual_account["outside_fragment_count"] == 14
    assert residual_account["documentary_outside_value_count"] == 14
    assert residual_account["unresolved_outside_fragment_count"] == 0
    assert "2023/127" in validate_calls
    assert projection_calls == ["2023/127"]
    components = {
        component.component.value: component
        for component in result.run_account.component_accounts
    }
    assert components["pit_input"].status is FiReplayComponentStatus.AVAILABLE
    assert (
        components["materialization"].status
        is FiReplayComponentStatus.AVAILABLE
    )
    population = result.products.materialized_timeline_population
    assert type(population) is FiMaterializedTimelinePopulationProjection
    assert (
        population.source_policy_id
        == FI_SELECTED_LEGAL_STATE_PIT_INPUT_SOURCE_POLICY_ID
    )
    assert result.products.materialization_stage is not None
    assert result.products.materialization_stage.value.body == outcome.value.body
    loci = {str(row.address): row.outcome for row in outcome.cut.loci}
    assert loci["section:3"] is LocusOutcome.SELECTED_VERSION
    assert loci["section:4"] is LocusOutcome.SELECTED_VERSION
    # Exact-source binding: the selected versions of sections 3 and 4 are
    # contributed by amendment 2026/87, not merely by a matching date.
    for label in ("section:3", "section:4"):
        timeline = next(
            row for row in population.timelines if str(row.address) == label
        )
        assert "2026/87" in {
            version.replay_origin.affecting_work_id
            for version in timeline.timeline.versions
            if type(version.replay_origin) is CommittedContributionWriteOrigin
        }, label

    history_sinks = [sink for sink in captured_sinks if sink is not None]
    assert history_sinks
    first_sink = cast(list[VerifiedTimelineCompilation], history_sinks[0])
    assert len(first_sink) == 1
    history = first_sink[0]

    corpus = get_corpus()
    capture = _capture_original(corpus, "2023/127")
    owned = corpus.read_source("2023/127")
    assert owned is not None
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127",
        owned_bytes=owned,
        replay_base=IRStatute(
            statute_id="2023/127",
            title=result.ctx.title,
            body=result.ctx.base_ir,
        ),
        replay_source=_replay_source(capture, owned),
        genesis_branch_id="actual",
    )
    assert (
        evaluation.admission
        is TransparentFamilyAdmissionDisposition.WITHHELD
    )
    assert evaluation.genesis_check_violations == ()
    assert evaluation.composition_check_violations == ()
    absence = evaluation.original_source_absence
    assert absence is not None
    correction = absence.base_source_correction
    assert correction is not None
    assert correction.disposition is BaseSourceCorrectionDisposition.UNCHANGED
    assert correction.source_bytes == owned
    assert correction.evidence is None
    assert evaluation.checked_commencement == "2023-01-31"
    assert evaluation.checked_origin is not None
    assert evaluation.planned_genesis_origin is not None
    assert evaluation.planned_genesis_origin.single_wave_instant() == "2023-01-31"
    assert len(evaluation.planned_genesis_origin.waves) == 1
    assert len(evaluation.planned_genesis_origin.waves[0].member_refs) == 9
    crosswalk = evaluation.genesis_base_seed_crosswalk
    assert crosswalk is not None
    assert crosswalk.origin_root == evaluation.planned_genesis_origin.origin_root
    assert len(crosswalk.bindings) == 9
    assert len({binding.base_seed_address for binding in crosswalk.bindings}) == 9
    assert genesis_receipt.origin_root == crosswalk.origin_root
    assert genesis_receipt.crosswalk_root == crosswalk.crosswalk_root
    assert protected_family_may_compile_private_history(evaluation) is True
    receiving_subject = result.products.verified_parent_receiving_subject
    assert receiving_subject is not None
    checked = _evaluate_transparent_family_selected_state_admitted(
        evaluation,
        history=history,
        instant="2100-01-01",
        receiving_input=receiving_subject.original,
        receiving_base=receiving_subject.base,
        receiving_subject=receiving_subject,
    )
    assert checked.selected_legal_state_present is True
    assert type(checked.selected_legal_state_outcome) is MaterializationCompleted
    assert checked.selected_legal_state_check_violations == ()
    selected_outcome = cast(
        MaterializationCompleted,
        checked.selected_legal_state_outcome,
    )
    from lawvm.core.address_occupancy_materialization import (
        AddressOccupancyMaterializationCompleted,
        _check_address_occupancy_legal_state_admitted,
        _compute_address_occupancy_legal_state_admitted,
    )

    assert checked.selected_legal_state_request is not None
    occupancy = _compute_address_occupancy_legal_state_admitted(
        checked.selected_legal_state_request
    )
    assert type(occupancy) is AddressOccupancyMaterializationCompleted
    assert (
        occupancy.value.positive.value_root
        == selected_outcome.value.value_root
    )
    assert occupancy.value.vacant == ()
    assert (
        _check_address_occupancy_legal_state_admitted(
            checked.selected_legal_state_request,
            occupancy,
        )
        == ()
    )
    assert (
        type(checked.selected_legal_state_occupancy_outcome)
        is AddressOccupancyMaterializationCompleted
    )
    assert checked.selected_legal_state_occupancy_outcome == occupancy
    assert checked.selected_legal_state_occupancy_check_violations == ()
    product_occupancy = result.products.selected_legal_state_occupancy
    assert type(product_occupancy) is AddressOccupancyMaterializationCompleted
    assert product_occupancy == occupancy
    assert product_occupancy.value.positive.value_root == outcome.value.value_root
    assert product_occupancy.value.vacant == ()
    assert result.products.selected_legal_state_occupancy_check_violations == ()
    from copy import copy

    import lawvm.core.address_occupancy_materialization as occupancy_module

    monkeypatch.setattr(
        occupancy_module,
        "_check_address_occupancy_legal_state_admitted",
        lambda _request, _outcome: ("forced",),
    )
    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as forced:
        replay_xml_for_test(
            "2023/127",
            mode="legal_pit",
            as_of="2100-01-01",
            quiet=True,
            build_full_products=False,
            strict_profile=default_finland_strict_profile(),
        )
    assert forced.value.evaluation.selected_legal_state_present is False
    assert (
        forced.value.evaluation.selected_legal_state_occupancy_check_violations
        == ("forced",)
    )
    monkeypatch.setattr(
        occupancy_module,
        "_check_address_occupancy_legal_state_admitted",
        _check_address_occupancy_legal_state_admitted,
    )
    forged_positive = copy(product_occupancy.value.positive)
    object.__setattr__(forged_positive, "value_root", "sha256:" + "0" * 64)
    forged_value = copy(product_occupancy.value)
    object.__setattr__(forged_value, "positive", forged_positive)
    forged_occupancy = copy(product_occupancy)
    object.__setattr__(forged_occupancy, "value", forged_value)
    monkeypatch.setattr(
        occupancy_module,
        "_compute_address_occupancy_legal_state_admitted",
        lambda _request: forged_occupancy,
    )
    divergent = _evaluate_transparent_family_selected_state_admitted(
        evaluation,
        history=history,
        instant="2100-01-01",
        receiving_input=receiving_subject.original,
        receiving_base=receiving_subject.base,
        receiving_subject=receiving_subject,
    )
    assert (
        "positive_value"
        in divergent.selected_legal_state_occupancy_check_violations
    )
    forged_products = replace(
        result.products,
        selected_legal_state_occupancy=forged_occupancy,
    )
    assert "selected_legal_state_occupancy_positive_diverges" in (
        validate_replay_products(
            result.ctx,
            forged_products,
            statute_id="2023/127",
        )
    )
    monkeypatch.setattr(
        occupancy_module,
        "_compute_address_occupancy_legal_state_admitted",
        _compute_address_occupancy_legal_state_admitted,
    )
    forced_violation = replace(
        result.products,
        selected_legal_state_occupancy_check_violations=("forced",),
    )
    assert "selected_legal_state_occupancy_check_failed" in (
        validate_replay_products(
            result.ctx,
            forced_violation,
            statute_id="2023/127",
        )
    )
    assert "occupancy_present" in checked.reason_code.split(";")
    assert checked.reason_code.startswith(
        "selected_legal_state_present;checked_occupancy_v1;"
    )
    assert "vacancies=0" in checked.reason_code.split(";")
    # F5: the outside-fragment residual accounting survives the successful cut.
    assert (
        "outside_fragment_residuals=14:documentary=14,unresolved=0"
        in checked.reason_code
    )

    # F4: the prior residual suffix survives the unavailable arm too.
    unavailable = _evaluate_transparent_family_selected_state_admitted(
        evaluation,
        history=history,
        instant="2023-01-30",
        receiving_input=receiving_subject.original,
        receiving_base=receiving_subject.base,
        receiving_subject=receiving_subject,
    )
    assert unavailable.selected_legal_state_present is False
    assert unavailable.reason_code.startswith(
        "selected_legal_state_cut_unavailable:locus_unavailable;"
    )
    assert (
        "outside_fragment_residuals=14:documentary=14,unresolved=0"
        in unavailable.reason_code
    )

    before = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        as_of="2023-02-01",
        quiet=True,
        build_full_products=False,
        strict_profile=default_finland_strict_profile(),
    )
    before_outcome = before.products.selected_legal_state
    assert type(before_outcome) is MaterializationCompleted
    before_loci = {str(row.address): row.outcome for row in before_outcome.cut.loci}
    assert before_loci["section:3"] is LocusOutcome.RETAIN_BASE_STATE
    assert before_loci["section:4"] is LocusOutcome.RETAIN_BASE_STATE

    commencement = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        as_of="2023-01-31",
        quiet=True,
        build_full_products=False,
        strict_profile=default_finland_strict_profile(),
    )
    commencement_outcome = commencement.products.selected_legal_state
    assert type(commencement_outcome) is MaterializationCompleted
    commencement_loci = {
        str(row.address): row.outcome
        for row in commencement_outcome.cut.loci
    }
    assert commencement_loci["section:3"] is LocusOutcome.RETAIN_BASE_STATE
    assert commencement_loci["section:4"] is LocusOutcome.RETAIN_BASE_STATE
    assert (
        commencement_outcome.value.value_root
        == before_outcome.value.value_root
    )

    before_transition = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        as_of="2026-01-25",
        quiet=True,
        build_full_products=False,
        strict_profile=default_finland_strict_profile(),
    )
    before_transition_outcome = before_transition.products.selected_legal_state
    assert type(before_transition_outcome) is MaterializationCompleted
    before_transition_loci = {
        str(row.address): row.outcome
        for row in before_transition_outcome.cut.loci
    }
    assert before_transition_loci["section:3"] is LocusOutcome.RETAIN_BASE_STATE
    assert before_transition_loci["section:4"] is LocusOutcome.RETAIN_BASE_STATE
    assert (
        before_transition_outcome.value.value_root
        == before_outcome.value.value_root
    )

    at_transition = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        as_of="2026-01-26",
        quiet=True,
        build_full_products=False,
        strict_profile=default_finland_strict_profile(),
    )
    at_transition_outcome = at_transition.products.selected_legal_state
    assert type(at_transition_outcome) is MaterializationCompleted
    at_transition_loci = {
        str(row.address): row.outcome for row in at_transition_outcome.cut.loci
    }
    assert at_transition_loci["section:3"] is LocusOutcome.SELECTED_VERSION
    assert at_transition_loci["section:4"] is LocusOutcome.SELECTED_VERSION
    assert at_transition_outcome.value.value_root == outcome.value.value_root

    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as pre:
        replay_xml_for_test(
            "2023/127",
            mode="legal_pit",
            as_of="2023-01-30",
            quiet=True,
            build_full_products=False,
            strict_profile=default_finland_strict_profile(),
        )
    assert "selected_legal_state_cut_unavailable:locus_unavailable" in (
        pre.value.evaluation.reason_code
    )


@pytest.mark.parametrize("build_full_products", (False, True))
def test_parent_receiving_subject_is_one_attempt_for_all_consumers(
    monkeypatch: pytest.MonkeyPatch,
    build_full_products: bool,
) -> None:
    from lawvm.finland import replay_product_assembly as assembly

    original = assembly._evaluate_transparent_family_selected_state_admitted
    captured: list[tuple[object, object]] = []

    def capture(*args: Any, **kwargs: Any) -> TransparentFamilyAssemblyEvaluation:
        result = original(*args, **kwargs)
        subject = kwargs["receiving_subject"]
        request = result.selected_legal_state_request
        assert request is not None
        captured.append((subject, request.receiving_subject))
        return result

    monkeypatch.setattr(
        assembly,
        "_evaluate_transparent_family_selected_state_admitted",
        capture,
    )
    result = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        as_of="2100-01-01",
        quiet=True,
        build_full_products=build_full_products,
        strict_profile=default_finland_strict_profile(),
    )
    assert len(captured) == 1
    supplied, selected = captured[0]
    assert supplied is selected
    assert result.products.verified_parent_receiving_subject is supplied


@pytest.mark.parametrize("build_full_products", (False, True))
def test_official_parent_receiving_subject_is_one_owner_attempt(
    monkeypatch: pytest.MonkeyPatch,
    build_full_products: bool,
) -> None:
    """Official reduced products reuse the verified private parent once."""
    from lawvm.core import timeline
    from lawvm.finland import replay_product_assembly as assembly

    def forbid_compatibility_pit(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("official parent replay reached the compatibility PIT materializer")

    monkeypatch.setattr(
        timeline,
        "materialize_verified_parent_pit_ex",
        forbid_compatibility_pit,
    )
    original_admit = timeline._admit_verified_parent_subject
    admissions: list[tuple[Any, Any, Any, Any]] = []

    def capture_admission(compiled: Any, original: Any, **kwargs: Any) -> Any:
        subject = original_admit(compiled, original, **kwargs)
        admissions.append((compiled, original, kwargs["base"], subject))
        return subject

    monkeypatch.setattr(
        timeline,
        "_admit_verified_parent_subject",
        capture_admission,
    )
    original_evaluate = assembly._evaluate_transparent_family_selected_state_admitted
    captured: list[tuple[Any, Any, Any, Any, Any]] = []

    def capture_evaluation(*args: Any, **kwargs: Any) -> TransparentFamilyAssemblyEvaluation:
        result = original_evaluate(*args, **kwargs)
        request = result.selected_legal_state_request
        assert request is not None
        captured.append(
            (
                kwargs["history"],
                kwargs["receiving_input"],
                kwargs["receiving_base"],
                kwargs["receiving_subject"],
                request.receiving_subject,
            )
        )
        return result

    monkeypatch.setattr(
        assembly,
        "_evaluate_transparent_family_selected_state_admitted",
        capture_evaluation,
    )
    result = replay_xml_for_test(
        "2024/482",
        mode="official_consolidation",
        as_of="2026-06-01",
        quiet=True,
        build_full_products=build_full_products,
        strict_profile=default_finland_strict_profile(),
    )
    assert len(admissions) == 1
    assert len(captured) == 1
    admitted_compilation, admitted_original, admitted_base, admitted_subject = admissions[0]
    evaluated_history, evaluated_input, evaluated_base, evaluated_subject, selected_subject = captured[0]
    assert evaluated_history is admitted_compilation
    assert evaluated_input is admitted_original
    assert evaluated_base is admitted_base
    assert evaluated_subject is admitted_subject
    assert selected_subject is admitted_subject
    assert admitted_original.base is admitted_base
    products = result.products
    assert products.verified_parent_receiving_subject is admitted_subject
    final_request = products._selected_legal_state_request
    assert final_request is not None
    assert final_request.receiving_subject is admitted_subject
    assert final_request.history is admitted_subject.compiled
    assert admitted_subject.compiled is admitted_compilation
    assert products.selected_legal_state_occupancy is not None
    assert products.materialized_timeline_population is not None
    assert (result.timelines is None) is not build_full_products


def test_real_fi_public_parent_rejects_forged_base_and_subject(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A real FI-owned checked base cannot be served through public Core."""

    from copy import copy

    from lawvm.core.address_closed_legal_state import (
        _value_root,
        address_closed_legal_value_root,
    )
    from lawvm.core.address_occupancy_materialization import (
        AddressOccupancyMaterializationUnavailable,
        compute_address_occupancy_legal_state,
    )
    from lawvm.core.selected_legal_state_cut import (
        CheckedBaseLegalState,
        MaterializationUnavailable,
        SelectedLegalStatePrerequisite,
        SelectedLegalStateRequest,
        compute_selected_legal_state,
    )
    from lawvm.core.timeline_results import VerifiedParentReceivingSubject

    result = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        as_of="2100-01-01",
        quiet=True,
        build_full_products=False,
        strict_profile=default_finland_strict_profile(),
    )
    subject = result.products.verified_parent_receiving_subject
    assert subject is not None
    history = subject.compiled
    corpus = get_corpus()
    owned = corpus.read_source("2023/127")
    assert owned is not None
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127",
        owned_bytes=owned,
        replay_base=subject.base,
        replay_source=_replay_source(_capture_original(corpus, "2023/127"), owned),
        genesis_branch_id="actual",
    )
    checked = evaluation.checked_base_premise
    assert type(checked) is CheckedBaseLegalState
    request = SelectedLegalStateRequest(
        work_id="2023/127",
        instant="2100-01-01",
        scope=LegalStateScope.FULL_WORK,
        base=checked,
        history=history,
        receiving_subject=subject,
    )
    expected = (SelectedLegalStatePrerequisite.RECEIVING_SUBJECT_MISMATCH,)
    honest = compute_selected_legal_state(request)
    assert honest == MaterializationUnavailable(prerequisites=expected, cut=None)
    honest_occupancy = compute_address_occupancy_legal_state(request)
    assert honest_occupancy == AddressOccupancyMaterializationUnavailable(
        prerequisites=expected, cut=None
    )

    forged_state = copy(checked.value.state)
    forged_expression = forged_state.expression_reference + "-FORGED"
    object.__setattr__(forged_state, "expression_reference", forged_expression)
    object.__setattr__(
        forged_state,
        "value_root",
        _value_root(
            forged_state.work_reference,
            forged_expression,
            forged_state.compartments,
            forged_state.loci,
        ),
    )
    forged_value = copy(checked.value)
    object.__setattr__(forged_value, "state", forged_state)
    object.__setattr__(
        forged_value,
        "value_root",
        address_closed_legal_value_root(
            scope=forged_value.scope,
            work_reference=forged_state.work_reference,
            expression_reference=forged_expression,
            loci=forged_state.loci,
        ),
    )
    forged_base = copy(checked)
    object.__setattr__(forged_base, "value", forged_value)
    forged_request = replace(request, base=forged_base)
    assert compute_selected_legal_state(forged_request) == MaterializationUnavailable(
        prerequisites=expected, cut=None
    )
    assert compute_address_occupancy_legal_state(forged_request) == (
        AddressOccupancyMaterializationUnavailable(prerequisites=expected, cut=None)
    )

    substituted = VerifiedParentReceivingSubject(
        compiled=subject.compiled,
        original=subject.original,
        base=subject.base,
        serving_timelines=subject.serving_timelines,
    )
    assert substituted is not subject
    substituted_request = replace(request, receiving_subject=substituted)
    assert compute_selected_legal_state(substituted_request) == MaterializationUnavailable(
        prerequisites=expected, cut=None
    )
    monkeypatch.setattr(
        "lawvm.core.address_occupancy_materialization._subject",
        lambda *_args: pytest.fail("public occupancy admitted a substituted subject"),
    )
    assert compute_address_occupancy_legal_state(substituted_request) == (
        AddressOccupancyMaterializationUnavailable(prerequisites=expected, cut=None)
    )


def test_selected_legal_state_keeps_the_requested_full_products() -> None:
    """A full-products request returns real timelines and a materialization spec."""
    result = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        as_of="2100-01-01",
        quiet=True,
        build_full_products=True,
        strict_profile=default_finland_strict_profile(),
    )
    products = result.products
    assert result.run_account.subject.build_full_products is True
    assert type(products.selected_legal_state) is MaterializationCompleted
    assert products.timelines is not None
    assert products.materialization_spec is not None
    assert products.materialization_stage is not None
    assert (
        validate_replay_products(
            result.ctx,
            products,
            statute_id="2023/127",
        )
        == []
    )


def test_debug_logging_does_not_change_the_served_selected_state(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Optional logging cannot flip the completed cut to a refusal."""
    import logging

    ordinary = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        as_of="2100-01-01",
        quiet=True,
        build_full_products=True,
        strict_profile=default_finland_strict_profile(),
    )
    caplog.set_level(
        logging.DEBUG,
        logger="lawvm.finland.replay_entrypoint",
    )
    debugging = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        as_of="2100-01-01",
        quiet=True,
        build_full_products=True,
        strict_profile=default_finland_strict_profile(),
    )
    ordinary_outcome = ordinary.products.selected_legal_state
    debugging_outcome = debugging.products.selected_legal_state
    assert type(ordinary_outcome) is MaterializationCompleted
    assert type(debugging_outcome) is MaterializationCompleted
    assert (
        ordinary_outcome.value.value_root
        == debugging_outcome.value.value_root
    )
    for label, result in (("ordinary", ordinary), ("debug", debugging)):
        assert not [
            finding
            for finding in result.findings
            if finding.kind == "APPLY.REPLAY_PRODUCT_INVARIANT_VIOLATION"
            and finding.blocking
        ], label


def test_full_products_reach_the_compile_facade(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The selected positive is consumable by a real non-CLI compile consumer."""
    import logging

    from lawvm.finland._compile import compile_fi_facade_from_replay
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks

    def compile_once() -> Any:
        strict_profile = default_finland_strict_profile()
        compiled_ops: list[dict[str, object]] = []
        replay_meta: dict[str, object] = {}
        canonical_ops: list[Any] = []
        failed_ops: list[Any] = []
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2023/127",
                mode="legal_pit",
                as_of="2100-01-01",
                quiet=True,
                strict_johto_temporal=True,
                strict_profile=strict_profile,
                build_full_products=True,
            ),
            sinks=ReplayXmlSinks(
                compiled_ops_out=compiled_ops,
                replay_meta_out=replay_meta,
                lo_ops_out=canonical_ops,
                failed_ops_out=failed_ops,
            ),
        )
        assert type(replay.products.selected_legal_state) is MaterializationCompleted
        return compile_fi_facade_from_replay(
            parent_id="2023/127",
            replay_result=replay,
            replay_mode="legal_pit",
            compile_mode="strict",
            strict_profile=strict_profile,
            compiled_ops=compiled_ops,
            replay_meta=replay_meta,
            canonical_ops=canonical_ops,
            failed_ops=failed_ops,
        )

    facade = compile_once()
    assert facade.verdict.verdict_status != "internal_failure"
    caplog.set_level(
        logging.DEBUG,
        logger="lawvm.finland.replay_entrypoint",
    )
    debug_facade = compile_once()
    assert debug_facade.verdict == facade.verdict


def test_checker_violation_retains_the_completed_candidate_and_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rejected completed cut stays evidence; it is never served."""
    from lawvm.finland import transparent_direct_section_family_assembly as guard

    monkeypatch.setattr(
        guard,
        "_check_selected_legal_state_admitted",
        lambda _request, _outcome: ("value_root",),
    )
    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as caught:
        replay_xml_for_test(
            "2023/127",
            mode="legal_pit",
            as_of="2100-01-01",
            quiet=True,
            build_full_products=False,
            strict_profile=default_finland_strict_profile(),
        )
    evaluation = caught.value.evaluation
    assert evaluation.selected_legal_state_present is False
    assert type(evaluation.selected_legal_state_outcome) is MaterializationCompleted
    assert evaluation.selected_legal_state_check_violations == ("value_root",)
    assert evaluation.reason_code.startswith(
        "selected_legal_state_check_failed:value_root;"
    )
    assert (
        "outside_fragment_residuals=14:documentary=14,unresolved=0"
        in evaluation.reason_code
    )


def test_generic_non_parent_verified_compilation_is_unwrapped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The non-parent generic compile publishes its verified history to the sink."""
    from lawvm.finland import replay_product_assembly as assembly_module
    from tests.test_timeline_history_input_account import _positive_account

    corpus = get_corpus()
    owned = corpus.read_source("2023/127")
    assert owned is not None
    plan = _plan("2023/127", owned)
    captured_sinks: list[object] = []
    real_build = assembly_module.build_replay_products

    def _capture_sink(**kwargs: Any) -> object:
        captured_sinks.append(kwargs.get("timeline_compilation_out"))
        return real_build(**kwargs)

    monkeypatch.setattr(assembly_module, "build_replay_products", _capture_sink)
    request = replace(
        _request(plan, corpus),
        checked_transition_history_input=_positive_account(),
    )
    products = assemble_replay_products(request)
    assert type(products.selected_legal_state) is MaterializationCompleted
    assert products.timelines is None
    history_sinks = [sink for sink in captured_sinks if sink is not None]
    assert len(history_sinks) == 1
    compiled = cast(list[VerifiedTimelineCompilation], history_sinks[0])
    assert len(compiled) == 1
    assert type(compiled[0]) is VerifiedTimelineCompilation
    assert (
        validate_replay_products(
            plan.ctx,
            products,
            statute_id="2023/127",
        )
        == []
    )


def test_generic_non_parent_verified_compilation_dates_the_base() -> None:
    """The generic verified route must not serve before checked commencement."""
    from tests.test_timeline_history_input_account import _positive_account

    corpus = get_corpus()
    owned = corpus.read_source("2023/127")
    assert owned is not None
    plan = _plan("2023/127", owned)
    request = replace(
        _request(plan, corpus),
        as_of="2023-01-30",
        checked_transition_history_input=_positive_account(),
    )

    with pytest.raises(TransparentDirectSectionFamilyAssemblyRefusal) as caught:
        assemble_replay_products(request)

    assert "selected_legal_state_cut_unavailable:locus_unavailable" in (
        caught.value.evaluation.reason_code
    )


def test_private_gate_refuses_an_unresolved_outside_residual() -> None:
    """A duplicated non-documentary outside row blocks the private build."""
    corpus = get_corpus()
    capture = _capture_original(corpus, "2023/127")
    owned = corpus.read_source("2023/127")
    assert owned is not None
    ctx = StatuteContext.from_xml(owned, _fi_label_postprocessor)
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127",
        owned_bytes=owned,
        replay_base=IRStatute(
            statute_id="2023/127",
            title=ctx.title,
            body=ctx.base_ir,
        ),
        replay_source=_replay_source(capture, owned),
    )
    assert protected_family_may_compile_private_history(evaluation) is True
    assert evaluation.outside_fragment_residuals

    injected = replace(
        evaluation,
        outside_fragment_residual_count=(
            evaluation.outside_fragment_residual_count + 1
        ),
        outside_fragment_residuals=(
            *evaluation.outside_fragment_residuals,
            evaluation.outside_fragment_residuals[0],
        ),
    )

    assert protected_family_may_compile_private_history(injected) is False

    forged_count = replace(
        evaluation,
        outside_fragment_residual_count=0,
        outside_fragment_residuals=(evaluation.outside_fragment_residuals[0],),
        documentary_outside_value_residuals=(),
    )
    assert protected_family_may_compile_private_history(forged_count) is False


def test_refused_checked_base_does_not_leak_commencement() -> None:
    """A base-slot refusal must not retain a checked commencement as evidence."""
    from lawvm.core.ir import IRNode
    from lawvm.core.semantic_types import IRNodeKind

    corpus = get_corpus()
    capture = _capture_original(corpus, "2023/127")
    owned = corpus.read_source("2023/127")
    assert owned is not None
    ctx = StatuteContext.from_xml(owned, _fi_label_postprocessor)

    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127",
        owned_bytes=owned,
        replay_base=IRStatute(
            statute_id="2023/127",
            title=ctx.title,
            body=IRNode(kind=IRNodeKind.BODY),
        ),
        replay_source=_replay_source(capture, owned),
    )

    assert type(evaluation.checked_base_premise) is BaseOriginUnavailable
    assert evaluation.checked_commencement is None


def test_failed_product_construction_leaves_the_private_history_sink_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The compiled history is published to the sink only after products exist."""
    from lawvm.finland import replay_product_assembly as assembly_module
    from lawvm.finland import replay_products as replay_products_module

    real_build = assembly_module.build_replay_products
    captured_sinks: list[object] = []

    def _capture_sink(**kwargs: Any) -> object:
        captured_sinks.append(kwargs.get("timeline_compilation_out"))
        return real_build(**kwargs)

    monkeypatch.setattr(
        assembly_module, "build_replay_products", _capture_sink
    )
    control = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        as_of="2100-01-01",
        quiet=True,
        build_full_products=False,
        strict_profile=default_finland_strict_profile(),
    )
    assert type(control.products.selected_legal_state) is MaterializationCompleted
    control_sinks = [sink for sink in captured_sinks if sink is not None]
    assert control_sinks
    compiled = cast(list[VerifiedTimelineCompilation], control_sinks[0])
    assert len(compiled) == 1

    captured_sinks.clear()

    class _ConstructionFailure(RuntimeError):
        pass

    class _ExplodingProducts:
        def __init__(self, **_kwargs: object) -> None:
            raise _ConstructionFailure("forced product construction failure")

    monkeypatch.setattr(
        replay_products_module, "ReplayProducts", _ExplodingProducts
    )
    with pytest.raises(_ConstructionFailure):
        replay_xml_for_test(
            "2023/127",
            mode="legal_pit",
            as_of="2100-01-01",
            quiet=True,
            build_full_products=False,
            strict_profile=default_finland_strict_profile(),
        )

    failed_sinks = [sink for sink in captured_sinks if sink is not None]
    assert failed_sinks
    assert all(len(cast(list[object], sink)) == 0 for sink in failed_sinks)


def test_selected_family_pair_does_not_call_the_apply_executor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2023/127 + 2026/87 publishes the checked state without the empty-op executor."""
    import lawvm.finland.process_pipeline as process_pipeline
    from lawvm.finland.apply_ops_boundary import ApplyOpsRequest, ApplyOpsSinks

    calls: list[str] = []
    real_executor = process_pipeline._apply_ops_to_tree_typed

    def _recording_executor(
        request: ApplyOpsRequest,
        sinks: ApplyOpsSinks,
    ) -> ReplayState:
        amendment_id = getattr(request, "amendment_id", "")
        calls.append(str(amendment_id))
        return real_executor(request, sinks)

    monkeypatch.setattr(
        process_pipeline,
        "_apply_ops_to_tree_typed",
        _recording_executor,
    )
    result = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        as_of="2026-01-26",
        quiet=True,
        build_full_products=False,
        strict_profile=default_finland_strict_profile(),
    )
    assert calls == []
    outcome = result.products.selected_legal_state
    assert type(outcome) is MaterializationCompleted
    loci = {str(row.address): row.outcome for row in outcome.cut.loci}
    assert loci["section:3"] is LocusOutcome.SELECTED_VERSION
    assert loci["section:4"] is LocusOutcome.SELECTED_VERSION
    stage = result.products.materialization_stage
    assert stage is not None
    assert stage.value.body is outcome.value.body
    assert stage.value.supplements == outcome.value.attachments
    assert stage.value.title == (
        "" if outcome.value.title is None else outcome.value.title.text
    )


def test_replay_cli_serves_the_selected_legal_state(
    monkeypatch, capsys
) -> None:
    """The real CLI reader emits the cut owner's whole served value."""
    from lawvm.tools import cli

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "lawvm",
            "replay",
            "2023/127",
            "--as-of",
            "2100-01-01",
            "--strict",
            "--json",
        ],
    )
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    served = payload["selected_legal_state"]
    assert served["work_reference"] == "2023/127"
    assert served["scope"] == LegalStateScope.FULL_WORK.value
    assert served["title"] == payload["title"]
    assert served["value_root"].startswith("sha256:")
    residuals = payload["selected_legal_state_residuals"]
    assert residuals["outside_fragment_count"] == 14
    assert residuals["documentary_outside_value_count"] == 14
    assert residuals["unresolved_outside_fragment_count"] == 0
    assert len(residuals["outside_fragment_roots"]) == 14


def test_replay_cli_without_strict_does_not_serve_a_weaker_value(
    monkeypatch, capsys
) -> None:
    """Omitting the strict profile refuses; it cannot select a weaker route."""
    from lawvm.tools import cli

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "lawvm",
            "replay",
            "2023/127",
            "--as-of",
            "2100-01-01",
            "--json",
        ],
    )
    with pytest.raises(SystemExit) as caught:
        cli.main()
    assert caught.value.code == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "parent_source_terminal_unresolved:source_terminals[0]" in output.err
    assert "history_not_compiled" not in output.err
    assert "Sources cited by replay checks: 2026/87 (unresolved)" in output.err


def test_contradicted_family_evaluation_cannot_mint_a_private_positive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The selected-state helper refuses every unqualified private premise.

    The history is a typed shell: the helper must return before consulting it
    when admission is contradicted, the composition checker reported
    violations, or the checked base premise is unavailable.
    """
    corpus = get_corpus()
    owned = corpus.read_source("2023/127")
    assert owned is not None
    ctx = StatuteContext.from_xml(owned, _fi_label_postprocessor)
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127",
        owned_bytes=owned,
        replay_base=IRStatute(
            statute_id="2023/127",
            title=ctx.title,
            body=ctx.base_ir,
        ),
        replay_source=_replay_source(_capture_original(corpus, "2023/127"), owned),
    )
    contradicted = replace(
        evaluation,
        admission=TransparentFamilyAdmissionDisposition.CONTRADICTED,
        selected_legal_state_present=False,
        selected_legal_state_request=None,
        selected_legal_state_outcome=None,
    )
    assert protected_family_may_compile_private_history(contradicted) is False
    history = object.__new__(VerifiedTimelineCompilation)

    def _must_not_compute(_request: object) -> object:
        raise AssertionError("unqualified evaluation reached the cut owner")

    monkeypatch.setattr(
        "lawvm.core.address_occupancy_materialization.compute_address_occupancy_legal_state",
        _must_not_compute,
    )
    assert (
        evaluate_transparent_family_selected_state(
            contradicted, history=history, instant="2100-01-01"
        )
        is contradicted
    )

    composition_violated = replace(
        evaluation,
        composition_check_violations=(
            FragmentCompositionCheckViolation.CUT2_CHECK_FAILED,
        ),
        selected_legal_state_present=False,
        selected_legal_state_request=None,
        selected_legal_state_outcome=None,
    )
    assert (
        evaluate_transparent_family_selected_state(
            composition_violated, history=history, instant="2100-01-01"
        )
        is composition_violated
    )

    base_unqualified = replace(
        evaluation,
        checked_base_premise=BaseOriginUnavailable(evidence_root="sha256:test"),
        selected_legal_state_present=False,
        selected_legal_state_request=None,
        selected_legal_state_outcome=None,
    )
    assert (
        evaluate_transparent_family_selected_state(
            base_unqualified, history=history, instant="2100-01-01"
        )
        is base_unqualified
    )

    commencement_unavailable = replace(
        evaluation,
        checked_commencement=None,
        selected_legal_state_present=False,
        selected_legal_state_request=None,
        selected_legal_state_outcome=None,
    )
    assert (
        protected_family_may_compile_private_history(commencement_unavailable)
        is False
    )
    assert (
        evaluate_transparent_family_selected_state(
            commencement_unavailable,
            history=history,
            instant="2100-01-01",
        )
        is commencement_unavailable
    )


def test_private_history_expected_refusals_surface_as_typed_protected_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every expected FI/core build refusal stays visible behind protection."""
    from lawvm.core.timeline import (
        TimelineCheckedHistoryCompositionRefusal,
        TimelineCheckedHistoryOutputBindingRefusal,
        TimelineOutputVerificationRefusal,
        VerifiedTimelineCompilationRefusal,
    )
    from lawvm.finland import replay_product_assembly as assembly_module
    from lawvm.finland.checked_transition_history_ingress_check import (
        FinlandParentOutsideCompositionOutcomeRefusal,
        FinlandParentOutsideOrdinaryCompositionOutcomeRefusal,
    )
    from lawvm.finland.replay_entrypoint import (
        FinlandParentCompositionReceivingRefusal,
        FinlandParentCompositionReceivingOutcomeRefusal,
    )

    corpus = get_corpus()
    capture = _capture_original(corpus, "2023/127")
    owned = corpus.read_source("2023/127")
    assert owned is not None
    plan = _plan("2023/127", owned)
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127",
        owned_bytes=owned,
        replay_base=IRStatute(
            statute_id="2023/127",
            title=plan.ctx.title,
            body=plan.ctx.base_ir,
        ),
        replay_source=_replay_source(capture, owned),
        genesis_branch_id="actual",
    )
    assert protected_family_may_compile_private_history(evaluation) is True
    monkeypatch.setattr(
        assembly_module,
        "evaluate_transparent_direct_section_family_assembly",
        lambda **_kwargs: evaluation,
    )

    refusal_types = (
        TimelineCheckedHistoryCompositionRefusal,
        TimelineCheckedHistoryOutputBindingRefusal,
        TimelineOutputVerificationRefusal,
        VerifiedTimelineCompilationRefusal,
        FinlandParentCompositionReceivingRefusal,
        FinlandParentCompositionReceivingOutcomeRefusal,
        FinlandParentOutsideCompositionOutcomeRefusal,
        FinlandParentOutsideOrdinaryCompositionOutcomeRefusal,
    )
    for refusal_type in refusal_types:

        def _raise_private_refusal(
            _type: type[BaseException] = refusal_type,
            **kwargs: object,
        ) -> object:
            if (
                kwargs.get("build_full_products") is False
                and kwargs.get("timeline_compilation_out") is not None
            ):
                raise _type.__new__(_type)
            raise AssertionError("only the private history build may run")

        monkeypatch.setattr(
            assembly_module, "build_replay_products", _raise_private_refusal
        )
        with pytest.raises(
            TransparentDirectSectionFamilyAssemblyRefusal
        ) as caught:
            assemble_replay_products(_request(plan, corpus))
        refused = caught.value.evaluation
        assert refused.private_history_refusal is not None
        assert (
            refused.private_history_refusal.refusal_kind
            == refusal_type.__name__
        )
        assert (
            f":private_history_refused:{refusal_type.__name__}"
            in refused.reason_code
        )
        assert refused.selected_legal_state_present is False
        assert (
            refused.admission
            is TransparentFamilyAdmissionDisposition.WITHHELD
        )

    class _PrivateBuildBoom(RuntimeError):
        pass

    def _raise_non_expected(**kwargs: object) -> object:
        if (
            kwargs.get("build_full_products") is False
            and kwargs.get("timeline_compilation_out") is not None
        ):
            raise _PrivateBuildBoom("private build programming failure")
        raise AssertionError("only the private history build may run")

    monkeypatch.setattr(
        assembly_module, "build_replay_products", _raise_non_expected
    )
    with pytest.raises(_PrivateBuildBoom):
        assemble_replay_products(_request(plan, corpus))


def test_farchive_capture_clears_the_missing_base_premise(monkeypatch) -> None:
    """The farchive census supplies the checked genesis base and history."""
    from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
        GenesisBaseSeedProjectionReceipt,
    )

    corpus = get_corpus()
    monkeypatch.setattr(
        "lawvm.finland.finlex_api._http_get",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("source fetch")),
    )
    capture = _capture_original(corpus, "2023/127")
    assert capture.work_id == "2023/127"
    owned = corpus.read_source("2023/127")
    assert owned is not None

    products = assemble_replay_products(_request(_plan("2023/127", owned), corpus))
    assert type(products.selected_legal_state) is MaterializationCompleted
    assert type(products.genesis_base_seed_projection_receipt) is (
        GenesisBaseSeedProjectionReceipt
    )

    ctx = StatuteContext.from_xml(owned, _fi_label_postprocessor)
    without = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127",
        owned_bytes=owned,
        replay_base=IRStatute(
            statute_id="2023/127",
            title=ctx.title,
            body=ctx.base_ir,
        ),
    )
    assert "missing_checked_base_origin" in without.reason_code
