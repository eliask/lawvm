from types import SimpleNamespace
from typing import Any, cast

import pytest

from lawvm.core.effect_lifecycle import EffectRef, SourceInstrumentRef
from lawvm.core.compile_result import SourcePathology
from lawvm.core.ir import IRNode
from lawvm.core.ir import OperationSource
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.replay_contracts import ReplayCheckpoint
from lawvm.core.transition_artifact import ReplayTransitionArtifactV0
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.core.tree_ops import check_invariants
from lawvm.finland.chapter_seed import ChapterSeedDiagnostic
from lawvm.finland.apply_events import ApplyMutationEvent
from lawvm.finland.corrigendum import (
    AmendmentSourceCorrectionEvidence,
    BaseSourceCorrectionApplication,
    BaseSourceCorrectionDisposition,
    CorrigendumPatchTable,
)
from lawvm.finland.fi_fi_checkpoints import (
    FiFiReplayTransitionArtifactResidual,
    FiFiTransitionAccountRootResolution,
)
from lawvm.finland.op_provenance import serialized_provenance_from_bags
from lawvm.finland.ops import ReplayProfile
from lawvm.finland.future_repeal_prescan import (
    PRESCAN_REPEAL_TARGET_DIAGNOSTIC_RULE_ID,
    PreScanRepealDiagnostic,
    PreScanRepealTargetsRequest,
    PreScanRepealTargetsSinks,
)
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.replay_pipeline import (
    ReplayPlan,
    ReplaySignalBuffers,
    build_stop_before_replay_notice,
    execute_replay_plan,
    prepare_replay_plan,
    _truncate_amendment_records_before_source,
)
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.expression_lane import FinlandExpressionLane
from lawvm.finland.language import FinlandExpressionLanguage
from lawvm.corpus_store import CorpusStore
from lawvm.finland.statute import ReplayState, StatuteContext
from lawvm.finland.vts import (
    VTS_SKIPPED_TARGET_RULE_ID,
    VTS_SOURCE_DIAGNOSTIC_RULE_ID,
    VtsSkippedTarget,
    VtsSourceDiagnostic,
)
from lawvm.core.quirks_disposition import QuirksDisposition

def _corpus_stub() -> CorpusStore:
    return cast(CorpusStore, object())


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
    effective_date: str = "1991-01-01",
) -> dict[str, str]:
    return {
        "statute_id": statute_id,
        "effective_date": effective_date,
        "source_parent_id": parent_id,
        "edge_kind": "oracle_amendedBy",
    }


def _base_source_xml(statute_id: str) -> bytes:
    year, number = statute_id.split("/", maxsplit=1)
    return (
        b"<akomaNtoso><act><preface><docNumber>"
        + f"{number}/{year}".encode()
        + b"</docNumber><docTitle>Test</docTitle></preface><body/></act></akomaNtoso>"
    )


def test_replay_xml_transition_collector_is_live_and_fail_closed() -> None:
    """The real replay entrypoint must retain an incomplete root as residue."""

    artifacts: list[ReplayTransitionArtifactV0] = []
    residuals: list[FiFiReplayTransitionArtifactResidual] = []

    result = replay_xml(
        request=ReplayXmlRequest(
            parent_id="1995/1",
            mode="legal_pit",
            quiet=True,
            fi_transition_account_root_provider=(
                lambda _checkpoint: FiFiTransitionAccountRootResolution.incomplete(
                    reason="test_provider_not_complete",
                    missing_proofs=("operation_root",),
                )
            ),
        ),
        sinks=ReplayXmlSinks(
            fi_transition_artifacts_out=artifacts,
            fi_transition_artifact_residuals_out=residuals,
        ),
    )

    assert type(result).__name__ == "ReplayResult"
    assert artifacts == []
    assert len(residuals) == 1
    assert residuals[0].reason == "test_provider_not_complete"


def test_sv_gap_mode_records_missing_payload_and_continues() -> None:
    """Viewer gap mode must not turn one absent SV act into a worker crash."""

    class ExpressionStore:
        def read_source_expression(self, ref):
            if ref.work.canonical_id == "fi:act:1/2010":
                if ref.language.value == "fin":
                    return b"<akomaNtoso><act><body/></act></akomaNtoso>"
                return None
            if ref.language.value == "fin":
                return b"<akomaNtoso><act><body/></act></akomaNtoso>"
            return b"<akomaNtoso><act><body/></act></akomaNtoso>"

    plan = ReplayPlan(
        parent_id="2009/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="2009/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[
            _source_record("2010/1", "2009/1", effective_date="2010-01-01"),
            _source_record("2011/1", "2009/1", effective_date="2011-01-01"),
        ],
        amendment_ids=["2010/1", "2011/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
        expression_lane=FinlandExpressionLane.fi_johtolause_payload_body(
            payload_language=FinlandExpressionLanguage.SV,
            allow_missing_payload_source=True,
        ),
    )
    findings: list[Finding] = []
    source_pathologies: list[SourcePathology] = []
    processed: list[str] = []

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        processed.append(request.amendment_id)
        return PhaseResult(output=request.state)

    execute_replay_plan(
        plan,
        corpus=cast(CorpusStore, ExpressionStore()),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=lambda ir: [],
        findings_out=findings,
        source_pathologies_out=source_pathologies,
    )

    assert processed == ["2011/1"]
    gap_rows = [
        pathology
        for pathology in source_pathologies
        if getattr(pathology, "code", "")
        == "fi.expression_lane.amendment_payload_source_gap"
    ]
    assert len(gap_rows) == 1
    assert gap_rows[0].source_statute == "2010/1"
    assert gap_rows[0].detail["language"] == "sv"
    assert findings == []


def test_build_stop_before_replay_notice_normalizes_and_reports_found_cutoff() -> None:
    notice = build_stop_before_replay_notice(
        "443/1994",
        [{"statute_id": "1994/443"}, {"statute_id": "1999/1"}],
    )

    assert notice is not None
    assert notice.normalized_stop_before == "1994/443"
    assert notice.found_in_lineage is True
    assert notice.message == "--before 443/1994: replay truncated before 1994/443"


def test_build_stop_before_replay_notice_reports_missing_cutoff() -> None:
    notice = build_stop_before_replay_notice(
        "2019-371",
        [{"statute_id": "2018/301"}],
    )

    assert notice is not None
    assert notice.normalized_stop_before == "2019/371"
    assert notice.found_in_lineage is False
    assert notice.message == "WARNING: --before 2019-371: amendment not found in chain, ignoring"


def test_build_stop_before_replay_notice_ignores_empty_cutoff() -> None:
    assert build_stop_before_replay_notice("", [{"statute_id": "1994/443"}]) is None


def test_stop_before_uses_source_issue_boundary_for_delayed_commencement() -> None:
    records = [
        {"statute_id": "2017/454", "issue_date": "2017-06-28"},
        {"statute_id": "2017/700"},
        {"statute_id": "2018/404", "issue_date": "2018-06-01"},
        # Its effective date is later than the marker, but the act itself was
        # issued earlier and must remain in a source-bounded replay.
        {"statute_id": "2017/923", "issue_date": "2017-12-14"},
        {"statute_id": "2018/826", "issue_date": "2018-07-05"},
        {"statute_id": "2018/900"},
    ]

    retained = _truncate_amendment_records_before_source(records, "2018/404")

    assert [record["statute_id"] for record in retained] == [
        "2017/454",
        "2017/700",
        "2017/923",
    ]


def test_prepare_replay_plan_carries_base_source_body_patch_evidence(monkeypatch) -> None:
    raw = _base_source_xml("1989/354").replace(b"<body/>", b"<body><p>old</p></body>")
    correct = raw.replace(
        b"<body><p>old</p>", b'<body xmlns:finlex="http://data.finlex.fi/schema/finlex"><p>new</p>',
    )
    table = CorrigendumPatchTable()
    table._body_patches["1989/354"] = [("old", "new", "test body")]
    monkeypatch.setattr(
        "lawvm.finland.corrigendum.get_patch_table", lambda: table,
    )

    plan = prepare_replay_plan(
        "1989/354",
        mode="legal_pit",
        strict_profile=None,
        corpus=cast(
            CorpusStore,
            SimpleNamespace(
                read_source=lambda _sid: raw,
                load_spine_base_ir=lambda _sid, _base_ir, _xml_bytes: None,
            ),
        ),
        stop_before="",
        label_postprocessor=lambda _sid, label: label,
        get_replay_profile=lambda _mode: _replay_profile(),
        resolve_applicable_amendment_records=lambda _sid, _mode, corpus=None, residuals_out=None, apply_source_corrections=True: ([], None, ""),
        get_consolidated_oracle_suspect=lambda _sid, corpus=None: None,
    )

    assert plan.ctx.operative_body_xml_bytes == correct
    assert plan.base_source_correction == BaseSourceCorrectionApplication(
        "1989/354", correct, BaseSourceCorrectionDisposition.APPLIED,
        AmendmentSourceCorrectionEvidence(
            ("body_patch/1989/354/0",),
            content_digest_witness(raw),
            content_digest_witness(correct),
        ),
        (),
    )


def test_assemble_replay_products_requires_exact_replay_profile() -> None:
    from lawvm.finland.replay_capture import ReplayCaptureSinks
    from lawvm.finland.replay_pipeline import ReplaySignalBuffers
    from lawvm.finland.replay_product_assembly import (
        ReplayProductAssemblyRequest,
        assemble_replay_products,
    )

    with pytest.raises(TypeError, match="exact maintained ReplayProfile"):
        assemble_replay_products(
            ReplayProductAssemblyRequest(
                parent_id="1989/354",
                mode="legal_pit",
                as_of=None,
                profile=SimpleNamespace(synthesize_repeal_placeholders=False),
                plan=cast(Any, None),
                corpus=cast(Any, None),
                oracle_selector=None,
                replay_fold_state=cast(Any, None),
                capture_sinks=ReplayCaptureSinks(
                    compiled_ops=None,
                    legal_operations=None,
                    failed_ops=None,
                ),
                signals=ReplaySignalBuffers.empty(),
                build_full_products=False,
                strict_johto_temporal=False,
                replay_meta_out=None,
                replay_print=lambda _message: None,
                debug_enabled=False,
                debug_log=lambda _label, _value: None,
            )
        )


def test_prepare_replay_plan_requires_exact_replay_profile() -> None:
    with pytest.raises(TypeError, match="exact maintained ReplayProfile"):
        prepare_replay_plan(
            "1989/354",
            mode="legal_pit",
            strict_profile=None,
            corpus=cast(
                CorpusStore,
                SimpleNamespace(
                    read_source=lambda _sid: _base_source_xml("1989/354"),
                    load_spine_base_ir=lambda _sid, _base_ir, _xml_bytes: None,
                ),
            ),
            stop_before="",
            label_postprocessor=lambda _sid, label: label,
            get_replay_profile=lambda _mode: SimpleNamespace(
                normalize_replay_text=False
            ),
            resolve_applicable_amendment_records=lambda _sid, _mode, corpus=None, residuals_out=None, apply_source_corrections=True: ([], None, ""),
            get_consolidated_oracle_suspect=lambda _sid, corpus=None: None,
        )


def test_prepare_replay_plan_keeps_paired_base_sources_separate(monkeypatch) -> None:
    """The production SV plan must not call the hybrid XML compatibility adapter."""

    fi = b"""
    <akomaNtoso><act><meta><docNumber>1/2099</docNumber>
      <docTitle>FI metadata</docTitle>
    </meta><body><section><num>1</num><content><p>finsk base</p></content></section></body></act></akomaNtoso>
    """
    sv = b"""
    <akomaNtoso><act><body><section><num>1</num>
      <content><p>svensk base</p></content></section></body></act></akomaNtoso>
    """

    class ExpressionCorpus:
        def read_source(self, _sid: str) -> bytes:
            return fi

        def read_source_expression(self, ref):
            return sv if ref.language.value == "sv" else fi

        def load_spine_base_ir(self, _sid, _base_ir, _xml_bytes):
            return None

    monkeypatch.setattr(
        FinlandExpressionLane,
        "compose_document_bytes",
        lambda *_args, **_kwargs: pytest.fail(
            "replay planning must not use the hybrid compatibility projection"
        ),
    )
    plan = prepare_replay_plan(
        "2099/1",
        mode="legal_pit",
        strict_profile=None,
        corpus=cast(CorpusStore, ExpressionCorpus()),
        stop_before="",
        label_postprocessor=lambda _kind, label: label,
        expression_lane=FinlandExpressionLane.fi_johtolause_sv_body(),
        get_replay_profile=lambda _mode: _replay_profile(),
        resolve_applicable_amendment_records=lambda _sid, _mode, corpus=None, residuals_out=None, apply_source_corrections=True: ([], None, ""),
        get_consolidated_oracle_suspect=lambda *_args, **_kwargs: None,
    )

    assert plan.ctx.base_xml_bytes == fi
    assert plan.ctx.base_body_xml_bytes is not None
    assert b"svensk base" in plan.ctx.base_body_xml_bytes
    assert "svensk base" in irnode_to_text(plan.ctx.base_ir)
    assert "finsk base" not in irnode_to_text(plan.ctx.base_ir)


def test_prepare_replay_plan_can_exclude_non_loadbearing_attachment_projection(
    monkeypatch,
) -> None:
    """Body replay may explicitly omit the optional PDF projection lane."""

    monkeypatch.setattr(
        "lawvm.finland.attachment_ir.build_attachment_ir_supplements",
        lambda **_kwargs: pytest.fail("attachment projection must not run"),
    )
    plan = prepare_replay_plan(
        "1989/354",
        mode="legal_pit",
        strict_profile=None,
        corpus=cast(
            CorpusStore,
            SimpleNamespace(
                read_source=lambda _sid: _base_source_xml("1989/354"),
                load_spine_base_ir=lambda _sid, _base_ir, _xml_bytes: None,
            ),
        ),
        stop_before="",
        label_postprocessor=lambda _sid, label: label,
        get_replay_profile=lambda _mode: _replay_profile(),
        resolve_applicable_amendment_records=lambda _sid, _mode, corpus=None, residuals_out=None, apply_source_corrections=True: (
            [],
            None,
            "",
        ),
        get_consolidated_oracle_suspect=lambda _sid, corpus=None: None,
        include_attachment_supplements=False,
    )

    assert plan.ctx.attachment_supplements == ()


def test_prepare_replay_plan_uses_same_source_correction_lane_for_selection() -> None:
    observed: list[bool] = []

    def resolve_records(
        _sid,
        _mode,
        corpus=None,
        residuals_out=None,
        apply_source_corrections=True,
    ):
        observed.append(apply_source_corrections)
        return ([], None, "")

    prepare_replay_plan(
        "2000/1",
        mode="legal_pit",
        strict_profile=SimpleNamespace(allows_source_correction_rules=False),
        corpus=cast(
            CorpusStore,
            SimpleNamespace(
                read_source=lambda _sid: _base_source_xml("2000/1"),
                load_spine_base_ir=lambda _sid, _base_ir, _xml_bytes: None,
            ),
        ),
        stop_before="",
        label_postprocessor=lambda _sid, label: label,
        get_replay_profile=lambda _mode: _replay_profile(),
        resolve_applicable_amendment_records=resolve_records,
        get_consolidated_oracle_suspect=lambda _sid, corpus=None: None,
    )

    assert observed == [False]


def test_execute_replay_plan_emits_base_source_correction_finding() -> None:
    plan = ReplayPlan(
        parent_id="1989/354",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="1989/354",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[],
        amendment_ids=[],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
        base_source_correction=BaseSourceCorrectionApplication(
            "1989/354", b"<body/>", BaseSourceCorrectionDisposition.APPLIED,
            AmendmentSourceCorrectionEvidence(
                ("body_patch/1989/354/0",),
                content_digest_witness(b"<body><p>old</p></body>"),
                content_digest_witness(b"<body/>"),
            ),
            (),
        ),
    )
    findings: list[Finding] = []

    def fail_process_muutoslaki(
        _request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        raise AssertionError("no amendments should be processed")

    execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fail_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=lambda ir: [],
        findings_out=findings,
    )

    assert [(finding.kind, finding.source_statute) for finding in findings] == [
        ("APPLY.SOURCE_CORRECTED_BY_PATCH", "1989/354")
    ]
    assert findings[0].detail["op_id"] == "body_patch/1989/354/0"
    assert findings[0].detail["source_role"] == "base_statute_xml"
    assert findings[0].detail["source_correction_evidence"] == {
        "correction_op_ids": ("body_patch/1989/354/0",),
        "pre_correction_digest": {
            "digest_algorithm": "sha256",
            "digest": content_digest_witness(b"<body><p>old</p></body>").digest,
        },
        "corrected_digest": {
            "digest_algorithm": "sha256",
            "digest": content_digest_witness(b"<body/>").digest,
        },
    }


def test_execute_replay_plan_records_post_amendment_tree_invariant_findings() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    findings: list[Finding] = []
    compiled_ops: list[dict[str, object]] = []

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        assert request.amendment_id == "1991/1"
        assert request.ctx.id == "test/1"
        return PhaseResult(output=request.state.with_ir(
            IRNode(
                kind=IRNodeKind.BODY,
                children=(IRNode(kind=IRNodeKind.SECTION, label="1"),
                    IRNode(kind=IRNodeKind.SECTION, label="1"),),
            )
        ))

    final_state = execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        findings_out=findings,
        checkpoint_callback=lambda checkpoint: None,
    )

    assert final_state.ir.kind == IRNodeKind.BODY
    assert any(
        finding.kind == "APPLY.TREE_INVARIANT_VIOLATION"
        and finding.source_statute == "1991/1"
        and finding.detail.get("phase") == "post_amendment"
        and finding.detail.get("barrier_code") == "APPLY.TREE_INVARIANT_VIOLATION"
        and finding.role == "violation"
        and finding.blocking is True
        for finding in findings
    )


def test_execute_replay_plan_checkpoint_is_emitted_after_step_signals() -> None:
    """A checkpoint consumer must see the amendment's complete signal prefix."""

    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    findings: list[Finding] = []
    temporal_events: list[TemporalEvent] = []
    observed: list[tuple[int, int, int]] = []

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        assert sinks.temporal_events_out is not temporal_events
        assert sinks.temporal_events_out is not None
        sinks.temporal_events_out.append(
            TemporalEvent(
                event_id="test-temporal-event",
                kind="commence",
                scope=TemporalScope(target_statute=request.parent_id),
                effective="1991-01-01",
            )
        )
        return PhaseResult(
            output=request.state,
            findings=(
                Finding(
                    kind="SOURCE.EXPRESSION_BASE_PAIR_BOUND",
                    role="observation",
                    stage="test",
                    source_statute=request.amendment_id,
                    detail={"message": "step finding"},
                ),
            ),
        )

    def checkpoint(checkpoint: ReplayCheckpoint) -> None:
        assert checkpoint.signal_offsets is not None
        assert checkpoint.signal_offsets.temporal_events.length() == 1
        assert checkpoint.signal_offsets.findings.length() == 1
        observed.append(
            (
                checkpoint.step_index,
                checkpoint.signal_offsets.temporal_events.length(),
                checkpoint.signal_offsets.findings.length(),
            )
        )

    execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=lambda ir: [],
        findings_out=findings,
        temporal_events_out=temporal_events,
        checkpoint_callback=checkpoint,
    )

    assert observed == [(0, 1, 1)]


def test_execute_replay_plan_collects_phase_result_findings() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    findings: list[Finding] = []

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        assert request.amendment_id == "1991/1"
        assert request.ctx.id == "test/1"
        return PhaseResult(
            output=request.state,
            findings=(
                Finding(
                    kind="APPLY.STRICT_REJECTED_UNCOVERED_BODY",
                    role="obligation",
                    stage="process_muutoslaki",
                    detail={"message": "strict rejection"},
                    source_statute=request.amendment_id,
                    blocking=True,
                ),
            ),
        )

    execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        findings_out=findings,
    )

    assert any(
        finding.kind == "APPLY.STRICT_REJECTED_UNCOVERED_BODY"
        and finding.source_statute == "1991/1"
        and finding.role == "obligation"
        and finding.blocking is True
        for finding in findings
    )


def test_execute_replay_plan_records_chapter_seed_repair_findings() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    findings: list[Finding] = []
    compiled_ops: list[dict[str, object]] = []

    def fake_seed_missing_chapters(ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None):
        assert mids == ["1991/1"]
        assert diagnostics_out is not None
        diagnostics_out.append(
            ChapterSeedDiagnostic(
                rule_id="fi_chapter_seed_inserted_from_amendment_body",
                family="ontology_normalization",
                phase="payload_normalization",
                reason="seeded missing chapter",
                source_statute="1991/1",
                chapter_label="7",
                blocking=False,
                strict_disposition="block",
                quirks_disposition=QuirksDisposition.APPLY,
            )
        )
        return ir, {("7", "1991/1")}

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        assert request.chapter_seed_skip == {("7", "1991/1")}
        return PhaseResult(output=request.state)

    execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=fake_seed_missing_chapters,
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        findings_out=findings,
        compiled_ops_out=compiled_ops,
    )

    assert [(finding.kind, finding.role, finding.blocking) for finding in findings] == [
        ("ELAB.CHAPTER_SEED_REPAIR", "observation", False)
    ]
    assert findings[0].source_statute == "1991/1"
    assert findings[0].detail["rule_id"] == "fi_chapter_seed_inserted_from_amendment_body"
    assert findings[0].detail["chapter_label"] == "7"
    assert findings[0].detail["strict_disposition"] == "block"
    assert findings[0].detail["quirks_disposition"] == "apply"
    assert compiled_ops == [
        {
            "sequence": 1,
            "op_id": "chapter_seed:1991/1:7",
            "action": "seed",
            "source_statute": "1991/1",
            "source_title": None,
            "provenance": serialized_provenance_from_bags(scope_tags=("chapter_seed",)),
            "witness_rule_id": "fi_chapter_seed_inserted_from_amendment_body",
            "target_unit_kind": "chapter",
            "target_norm": "7",
            "target_chapter": "",
            "target_part": "",
            "target_paragraph": "",
            "target_item": "",
            "target_special": "",
            "scope_source": "chapter_seed_diagnostic",
            "scope_confidence": "fallback",
        }
    ]


def test_execute_replay_plan_records_chapter_seed_source_pathology_findings() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    findings: list[Finding] = []

    def fake_seed_missing_chapters(ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None):
        assert diagnostics_out is not None
        diagnostics_out.append(
            ChapterSeedDiagnostic(
                rule_id="fi_chapter_seed_source_missing",
                family="source_pathology",
                phase="acquisition",
                reason="source unavailable during chapter seed scan",
                source_statute="1991/1",
                blocking=True,
                strict_disposition="block",
                quirks_disposition=QuirksDisposition.RECORD,
            )
        )
        return ir, set()

    execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=lambda request, _sinks: PhaseResult(output=request.state),
        seed_missing_chapters=fake_seed_missing_chapters,
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        findings_out=findings,
    )

    assert [(finding.kind, finding.role, finding.blocking) for finding in findings] == [
        ("ELAB.CHAPTER_SEED_SOURCE_PATHOLOGY", "obligation", True)
    ]
    assert findings[0].source_statute == "1991/1"
    assert findings[0].detail["rule_id"] == "fi_chapter_seed_source_missing"
    assert findings[0].detail["family"] == "source_pathology"
    assert findings[0].detail["phase"] == "acquisition"
    assert findings[0].detail["strict_disposition"] == "block"


def test_execute_replay_plan_records_abridged_base_chapter_findings() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    findings: list[Finding] = []

    def fake_seed_missing_chapters(ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None):
        assert diagnostics_out is not None
        diagnostics_out.append(
            ChapterSeedDiagnostic(
                rule_id="fi_chapter_seed_abridged_base_chapter_unreconstructable",
                family="source_pathology",
                phase="acquisition",
                reason="Abridged base witness omits chapter 7 ...",
                source_statute="",
                chapter_label="7",
                blocking=False,
                strict_disposition="block",
                quirks_disposition=QuirksDisposition.RECORD,
            )
        )
        return ir, set()

    execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=lambda request, _sinks: PhaseResult(output=request.state),
        seed_missing_chapters=fake_seed_missing_chapters,
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        findings_out=findings,
    )

    assert [(finding.kind, finding.role, finding.blocking) for finding in findings] == [
        ("SOURCE.ABRIDGED_BASE_CHAPTER_UNRECONSTRUCTABLE", "observation", False)
    ]
    assert findings[0].detail["chapter_label"] == "7"
    assert findings[0].detail["family"] == "source_pathology"


def test_execute_replay_plan_projects_vts_prescan_skipped_targets_as_findings() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Parent Law",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    findings: list[Finding] = []
    seen_parent_titles: list[str] = []

    def fake_pre_scan(
        request: PreScanRepealTargetsRequest,
        sinks: PreScanRepealTargetsSinks | None = None,
    ):
        assert request.muutoslait == ["1991/1"]
        assert request.parent_id == "test/1"
        assert request.cutoff_date is None
        assert sinks is not None
        assert sinks.vts_source_diagnostics_out is not None
        assert sinks.vts_skipped_targets_out is not None
        seen_parent_titles.append(request.parent_title)
        sinks.vts_skipped_targets_out.append(
            VtsSkippedTarget(
                rule_id=VTS_SKIPPED_TARGET_RULE_ID,
                reason_code="unsupported_subitem_target",
                source_reason="subitem VTS target is not lowerable",
                source_statute="1991/1",
                source_excerpt="1 §:n 2 momentin 3 kohdan a alakohta.",
                target_section="1",
                target_paragraph=2,
                target_item="3",
                target_subitem="a",
            )
        )
        return [set()]

    execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=lambda request, _sinks: PhaseResult(output=request.state),
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=fake_pre_scan,
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        findings_out=findings,
    )

    assert seen_parent_titles == ["Parent Law"]
    assert [(finding.kind, finding.role, finding.blocking) for finding in findings] == [
        (VTS_SKIPPED_TARGET_RULE_ID, "observation", False)
    ]
    assert findings[0].stage == "frontend_extraction"
    assert findings[0].source_statute == "1991/1"
    assert findings[0].detail["reason_code"] == "unsupported_subitem_target"
    assert findings[0].detail["prescan_phase"] == "future_repeal_scan"


def test_execute_replay_plan_projects_vts_prescan_source_diagnostics_as_findings() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Parent Law",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    findings: list[Finding] = []

    def fake_pre_scan(
        request: PreScanRepealTargetsRequest,
        sinks: PreScanRepealTargetsSinks | None = None,
    ):
        assert sinks is not None
        assert sinks.vts_skipped_targets_out is not None
        assert sinks.vts_source_diagnostics_out is not None
        assert request.parent_title == "Parent Law"
        sinks.vts_source_diagnostics_out.append(
            VtsSourceDiagnostic(
                rule_id=VTS_SOURCE_DIAGNOSTIC_RULE_ID,
                reason_code="no_candidate_containers",
                source_reason="no body sections available for VTS scan",
                source_statute="1991/1",
                source_excerpt="",
            )
        )
        return [set()]

    execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=lambda request, _sinks: PhaseResult(output=request.state),
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=fake_pre_scan,
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        findings_out=findings,
    )

    assert [(finding.kind, finding.role, finding.blocking) for finding in findings] == [
        (VTS_SOURCE_DIAGNOSTIC_RULE_ID, "observation", False)
    ]
    assert findings[0].stage == "frontend_extraction"
    assert findings[0].detail["reason_code"] == "no_candidate_containers"
    assert findings[0].detail["prescan_phase"] == "future_repeal_scan"


def test_execute_replay_plan_projects_prescan_diagnostics_as_findings() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Parent Law",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    findings: list[Finding] = []

    def fake_pre_scan(
        request: PreScanRepealTargetsRequest,
        sinks: PreScanRepealTargetsSinks | None = None,
    ):
        assert sinks is not None
        assert sinks.prescan_diagnostics_out is not None
        sinks.prescan_diagnostics_out.append(
            PreScanRepealDiagnostic(
                rule_id=PRESCAN_REPEAL_TARGET_DIAGNOSTIC_RULE_ID,
                reason_code="missing_source",
                source_reason="future-repeal pre-scan could not read amendment source",
                source_statute="1991/1",
            )
        )
        return [set()]

    execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=lambda request, _sinks: PhaseResult(output=request.state),
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=fake_pre_scan,
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        findings_out=findings,
    )

    assert [(finding.kind, finding.role, finding.blocking) for finding in findings] == [
        (PRESCAN_REPEAL_TARGET_DIAGNOSTIC_RULE_ID, "observation", False)
    ]
    assert findings[0].stage == "frontend_extraction"
    assert findings[0].source_statute == "1991/1"
    assert findings[0].detail["reason_code"] == "missing_source"
    assert findings[0].detail["prescan_phase"] == "future_repeal_scan"


def test_prepare_replay_plan_dedupes_consecutive_identical_amendment_records() -> None:
    records = [
        {
            "sequence": 24,
            "statute_id": "2003/741",
            "title": "Duplicate repeal",
            "effective_date": "2004-01-01",
            "issue_date": "2003-08-15",
            "sort_mode": "legal_pit",
            "included": True,
        },
        {
            "sequence": 25,
            "statute_id": "2003/741",
            "title": "Duplicate repeal",
            "effective_date": "2004-01-01",
            "issue_date": "2003-08-15",
            "sort_mode": "legal_pit",
            "included": True,
        },
        {
            "sequence": 26,
            "statute_id": "2005/29",
            "title": "Next amendment",
            "effective_date": "2005-04-01",
            "issue_date": "2005-01-21",
            "sort_mode": "legal_pit",
            "included": True,
        },
    ]

    plan = prepare_replay_plan(
        "2000/1",
        mode="legal_pit",
        strict_profile=None,
        corpus=cast(
            CorpusStore,
            SimpleNamespace(
                read_source=lambda _sid: _base_source_xml("2000/1"),
                load_spine_base_ir=lambda _sid, _base_ir, _xml_bytes: None,
            ),
        ),
        stop_before="",
        label_postprocessor=lambda _sid, label: label,
        get_replay_profile=lambda _mode: _replay_profile(),
        resolve_applicable_amendment_records=lambda _sid, _mode, corpus=None, residuals_out=None, apply_source_corrections=True: (records, None, ""),
        get_consolidated_oracle_suspect=lambda _sid, corpus=None: None,
    )

    assert [record["statute_id"] for record in plan.amendment_records] == ["2003/741", "2005/29"]
    assert plan.amendment_ids == ["2003/741", "2005/29"]


def test_execute_replay_plan_does_not_pass_internal_adjudication_sink() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        assert request.amendment_id == "1991/1"
        return PhaseResult(output=request.state)

    execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
    )


def test_execute_replay_plan_passes_mutation_events_sink_to_process_muutoslaki() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    mutation_events = []

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        assert request.amendment_id == "1991/1"
        assert sinks.mutation_events_out is not mutation_events
        assert sinks.mutation_events_out is not None
        cast(Any, sinks.mutation_events_out).append(
            ApplyMutationEvent(
                op_id="sink-pass-through",
                source_statute=request.amendment_id,
                action="replace",
                helper="test_mutation_sink",
                outcome="applied",
                resolved_target_path=(("section", "1"),),
            )
        )
        return PhaseResult(output=request.state)

    final_state = execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        mutation_events_out=mutation_events,
    )

    assert final_state.ir.kind == IRNodeKind.BODY
    assert len(mutation_events) == 1
    assert type(mutation_events[0]) is ApplyMutationEvent
    assert mutation_events[0].op_id == "sink-pass-through"
    assert mutation_events[0].source_statute == "1991/1"


def test_execute_replay_plan_uses_replay_signal_buffers_for_process_sinks() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    signals = ReplaySignalBuffers.empty()

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        assert request.amendment_id == "1991/1"
        assert sinks.source_pathologies_out is signals.source_pathologies
        assert sinks.elaboration_observations_out is signals.elaboration_observations
        assert sinks.sparse_slot_bindings_out is signals.sparse_slot_bindings
        assert sinks.sparse_leftovers_out is signals.sparse_leftovers
        assert sinks.regex_recognition_coverage_out is signals.regex_recognition_coverages
        assert sinks.commencement_expiry_overrides_out is signals.commencement_expiry_overrides
        assert sinks.mutation_events_out is signals.mutation_events
        assert sinks.write_audits_out is signals.write_audits
        assert sinks.migration_events_out is signals.migration_events
        assert sinks.restructure_plans_out is signals.restructure_plans
        return PhaseResult(output=request.state)

    final_state = execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        signal_buffers=signals,
    )

    assert final_state.ir.kind == IRNodeKind.BODY
    assert signals.findings == []


def test_execute_replay_plan_passes_sparse_leftovers_sink_to_process_muutoslaki() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    leftovers = []

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        assert request.amendment_id == "1991/1"
        assert sinks.sparse_leftovers_out is not leftovers
        assert sinks.sparse_leftovers_out is not None
        sinks.sparse_leftovers_out.append({"mid": request.amendment_id, "kind": "fake_leftover"})
        return PhaseResult(output=request.state)

    final_state = execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        sparse_leftovers_out=leftovers,
    )

    assert final_state.ir.kind == IRNodeKind.BODY
    assert leftovers == [{"mid": "1991/1", "kind": "fake_leftover"}]


def test_execute_replay_plan_passes_regex_coverage_sink_to_process_muutoslaki() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    coverage_rows = []

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        assert request.amendment_id == "1991/1"
        assert sinks.regex_recognition_coverage_out is not coverage_rows
        assert sinks.regex_recognition_coverage_out is not None
        cast(Any, sinks.regex_recognition_coverage_out).append(
            {"mid": request.amendment_id, "kind": "fake_regex_coverage"}
        )
        return PhaseResult(output=request.state)

    final_state = execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        regex_recognition_coverage_out=coverage_rows,
    )

    assert final_state.ir.kind == IRNodeKind.BODY
    assert coverage_rows == [{"mid": "1991/1", "kind": "fake_regex_coverage"}]


def test_execute_replay_plan_passes_sparse_slot_bindings_sink_to_process_muutoslaki() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    bindings = []

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        assert request.amendment_id == "1991/1"
        assert sinks.sparse_slot_bindings_out is not bindings
        assert sinks.sparse_slot_bindings_out is not None
        sinks.sparse_slot_bindings_out.append(
            {"mid": request.amendment_id, "kind": "fake_binding"}
        )
        return PhaseResult(output=request.state)

    final_state = execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        sparse_slot_bindings_out=bindings,
    )

    assert final_state.ir.kind == IRNodeKind.BODY
    assert bindings == [{"mid": "1991/1", "kind": "fake_binding"}]


def test_execute_replay_plan_collects_temporal_events_from_phase_result() -> None:
    """execute_replay_plan reads temporal authority from the PhaseResult contract."""
    from lawvm.core.temporal import TemporalEvent, TemporalScope

    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    collected_events: list = []
    event = TemporalEvent(
        event_id="test:1",
        group_id="test",
        kind="commence",
        scope=TemporalScope(target_statute="test/1"),
        effective="1991-01-01",
        source=OperationSource(statute_id="test/1", effective="1991-01-01"),
    )

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        return PhaseResult(output=request.state, temporal_events=(event,))

    execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        temporal_events_out=collected_events,
    )

    assert collected_events == [event]


def test_execute_replay_plan_handles_empty_temporal_events_without_side_channels() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    collected_events: list = []

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        return PhaseResult(output=request.state, temporal_events=())

    execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        temporal_events_out=collected_events,
    )

    assert collected_events == []


def test_execute_replay_plan_collapses_exact_duplicate_source_effect_ids() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[
            _source_record("1991/1", "test/1"),
            _source_record("1991/2", "test/1"),
        ],
        amendment_ids=["1991/1", "1991/2"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    effect = EffectRef(
        effect_id="effect:shared",
        source_instrument=SourceInstrumentRef(instrument_id="1991/1"),
        target_statute="test/1",
    )
    signals = ReplaySignalBuffers.empty()

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        return PhaseResult(output=request.state, source_effects=(effect,))

    execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
        signal_buffers=signals,
    )

    assert signals.source_effects == [effect]


def test_execute_replay_plan_rejects_conflicting_duplicate_source_effect_ids() -> None:
    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[
            _source_record("1991/1", "test/1"),
            _source_record("1991/2", "test/1"),
        ],
        amendment_ids=["1991/1", "1991/2"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        effect = EffectRef(
            effect_id="effect:shared",
            source_instrument=SourceInstrumentRef(instrument_id=request.amendment_id),
            target_statute="test/1",
        )
        return PhaseResult(output=request.state, source_effects=(effect,))

    with pytest.raises(ValueError, match="replay phase result conflicting duplicate effect_id"):
        execute_replay_plan(
            plan,
            corpus=_corpus_stub(),
            process_muutoslaki=fake_process_muutoslaki,
            seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
            pre_scan_repeal_targets=lambda request, sinks=None: [],
            future_repeals_for_index=lambda schedule: [],
            post_process_tree=lambda ir, normalize: ir,
            check_tree_invariants=check_invariants,
        )


def test_execute_replay_plan_uses_phase_result_contract_without_optional_side_bags() -> None:
    """execute_replay_plan does not require legacy side-bag arguments."""
    from lawvm.core.temporal import TemporalEvent, TemporalScope

    plan = ReplayPlan(
        parent_id="test/1",
        replay_mode="legal_pit",
        replay_profile=_replay_profile(),
        ctx=StatuteContext(
            id="test/1",
            title="Test",
            base_ir=IRNode(kind=IRNodeKind.BODY),
            base_xml_bytes=b"<body/>",
        ),
        initial_state=ReplayState(ir=IRNode(kind=IRNodeKind.BODY)),
        amendment_records=[_source_record("1991/1", "test/1")],
        amendment_ids=["1991/1"],
        cutoff_date=None,
        oracle_version_amendment_id="",
        oracle_suspect="",
    )
    event = TemporalEvent(
        event_id="test:1",
        group_id="test",
        kind="commence",
        scope=TemporalScope(target_statute="test/1"),
        effective="1991-01-01",
        source=OperationSource(statute_id="test/1", effective="1991-01-01"),
    )

    def fake_process_muutoslaki(
        request: ProcessAmendmentRequest,
        _sinks: ProcessAmendmentSinks,
    ) -> PhaseResult[ReplayState]:
        return PhaseResult(output=request.state, temporal_events=(event,))

    final_state = execute_replay_plan(
        plan,
        corpus=_corpus_stub(),
        process_muutoslaki=fake_process_muutoslaki,
        seed_missing_chapters=lambda ir, mids, corpus, diagnostics_out=None, ingest_findings_out=None: (ir, set()),
        pre_scan_repeal_targets=lambda request, sinks=None: [],
        future_repeals_for_index=lambda schedule: [set() for _ in schedule],
        post_process_tree=lambda ir, normalize: ir,
        check_tree_invariants=check_invariants,
    )
    assert final_state.ir.kind == IRNodeKind.BODY


def test_check_invariants_allows_content_inside_hcontainer() -> None:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(IRNode(kind=IRNodeKind.CONTENT),),
            ),),
    )

    assert check_invariants(body) == []
