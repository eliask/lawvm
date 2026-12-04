import json
from types import SimpleNamespace
from typing import Any

from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    ScopePredicate,
    StructuralAction,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.timeline_results import MaterializationResult, TimelineIssue
from lawvm.core.compile_facade import CompilerService
from lawvm.tools.verify import Issue
from lawvm.tools.verify import _build_verify_facade
from lawvm.tools.verify import _materialization_degradation_issue
from lawvm.tools.verify import _phase_finding_to_visibility_issue
from lawvm.tools.verify import _report
from lawvm.tools.verify import _timeline_issue_to_issue
from lawvm.tools.verify import verify_extract
from lawvm.tools.verify import verify_full
from lawvm.tools.verify import verify_observations


def test_build_verify_facade_carries_temporal_events_into_timeline_execution() -> None:
    base = IRStatute(
        statute_id="test/verify-facade",
        title="Verify facade test",
        body=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
    )
    target = LegalAddress(path=(("section", "1"),))
    op = LegalOperation(
        op_id="replace_1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
        group_id="g:verify",
        source=OperationSource(
            statute_id="2010/100",
            enacted="2005-01-01",
            effective="2005-01-01",
        ),
    )
    phase_result = PhaseResult(
        output=None,
        findings=(
            Finding(
                kind="ELAB.SOURCE_PATHOLOGY",
                role="observation",
                stage="test",
                detail={},
                blocking=False,
            ),
        ),
        temporal_events=(
            TemporalEvent(
                event_id="verify:commence",
                group_id="g:verify",
                kind="commence",
                scope=TemporalScope(target_statute="test/verify-facade"),
                effective="2010-01-01",
                source=OperationSource(statute_id="test/verify-facade", effective="2010-01-01"),
            ),
            TemporalEvent(
                event_id="verify:scope",
                group_id="g:verify",
                kind="set_applicability",
                scope=TemporalScope(
                    target_statute="test/verify-facade",
                    predicates=(ScopePredicate(dimension="territory", includes=frozenset({"AX"})),),
                ),
                source=OperationSource(statute_id="test/verify-facade", effective="2010-01-01"),
            ),
        ),
    )

    facade = _build_verify_facade(
        replay_mode="legal_pit",
        structural_ops=[op],
        phase_results=[phase_result],
    )

    assert len(facade.bundle.temporal_events) == 2

    materialized = CompilerService(dossier=facade).materialize_pit_ex(base, "2011-01-01", base_date="2000-01-01")
    assert materialized.materialization_status == "degraded_missing_scope"
    assert materialized.required_dimensions == ("territory",)

    selected = CompilerService(dossier=facade).materialize_pit_ex(
        base,
        "2011-01-01",
        base_date="2000-01-01",
        territory="AX",
    )
    assert selected.materialization_status == "materialized"
    assert selected.statute.body.children[0].text == "Updated"


def test_verify_timeline_issue_projection_preserves_blocking_severity() -> None:
    blocking = TimelineIssue(
        kind="missing_replace_target",
        message="replace target does not exist",
    )
    nonblocking = TimelineIssue(
        kind="empty_same_day_interval",
        message="same-day interval recorded",
    )

    blocking_issue = _timeline_issue_to_issue(blocking, "test/statute")
    nonblocking_issue = _timeline_issue_to_issue(nonblocking, "test/statute")

    assert blocking_issue.stage == "timeline"
    assert blocking_issue.severity == "error"
    assert blocking_issue.code == "timeline.missing_replace_target"
    assert nonblocking_issue.stage == "timeline"
    assert nonblocking_issue.severity == "warning"
    assert nonblocking_issue.code == "timeline.empty_same_day_interval"


def test_verify_materialization_degradation_projection_distinguishes_statuses() -> None:
    statute = IRStatute(
        statute_id="test/materialized",
        title="Materialized",
        body=IRNode(kind=IRNodeKind.BODY),
    )
    missing_scope = MaterializationResult(
        materialization_status="degraded_missing_scope",
        statute=statute,
        required_dimensions=("territory",),
    )
    timeline_issue = TimelineIssue(
        kind="skipped_contingent_unresolved",
        message="contingent temporal event unresolved",
    )
    timeline_degraded = MaterializationResult(
        materialization_status="degraded_timeline_issues",
        statute=statute,
        issues=(timeline_issue,),
    )
    clean = MaterializationResult(materialization_status="materialized", statute=statute)

    scope_issue = _materialization_degradation_issue(missing_scope, "test/statute")
    assert scope_issue is not None
    assert scope_issue.code == "timeline.degraded_missing_scope"

    timeline_status_issue = _materialization_degradation_issue(timeline_degraded, "test/statute")
    assert timeline_status_issue is not None
    assert timeline_status_issue.code == "timeline.degraded_timeline_issues"
    assert timeline_status_issue.detail == {
        "blocking_rule_ids": ("timeline.skipped_contingent_unresolved",),
    }

    assert _materialization_degradation_issue(clean, "test/statute") is None


def test_verify_report_json_projects_issues_to_shared_contract(capsys) -> None:
    rc = _report(
        [
            Issue(
                stage="observations",
                severity="warning",
                code="observations.unregistered_kind",
                message="unregistered observation",
                context="2006/1299 after 2010/1",
                detail={"kind": "ELAB.UNREGISTERED"},
            )
        ],
        "2006/1299",
        "observations",
        json_output=True,
        mode="legal_pit",
    )

    data = json.loads(capsys.readouterr().out)

    assert rc == 0
    assert data["jurisdiction"] == "fi"
    assert data["base_id"] == "2006/1299"
    assert data["verify_status"] == "ok"
    assert data["consistent"] is None
    assert data["issue_count"] == 1
    assert data["detail"] == {"stage": "observations", "mode": "legal_pit"}
    assert data["issues"][0] == {
        "code": "observations.unregistered_kind",
        "message": "unregistered observation",
        "stage": "observations",
        "severity": "warning",
        "context": "2006/1299 after 2010/1",
        "detail": {"kind": "ELAB.UNREGISTERED"},
    }


def test_phase_finding_visibility_issue_preserves_blocking_detail() -> None:
    finding = Finding(
        kind="ELAB.STRICT_REJECTED_OPERATION",
        role="obligation",
        stage="_elaborate_group",
        detail={"reason_code": "UNSUPPORTED_TARGET"},
        source_statute="2010/1",
        blocking=True,
    )

    issue = _phase_finding_to_visibility_issue(finding, "2006/1299 after 2010/1")

    assert issue.code == "observations.finding"
    assert issue.severity == "info"
    assert issue.detail == {
        "kind": "ELAB.STRICT_REJECTED_OPERATION",
        "role": "obligation",
        "stage": "_elaborate_group",
        "source_statute": "2010/1",
        "blocking": True,
        "detail": {"reason_code": "UNSUPPORTED_TARGET"},
    }


def test_verify_observations_projects_non_observation_findings(monkeypatch) -> None:
    base_ir = IRNode(kind=IRNodeKind.BODY)
    state = SimpleNamespace(ir=base_ir)

    monkeypatch.setattr(
        "lawvm.tools.verify.get_corpus",
        lambda: SimpleNamespace(read_source=lambda sid: b"<xml/>"),
    )
    monkeypatch.setattr(
        "lawvm.tools.verify.StatuteContext",
        SimpleNamespace(
            from_xml=lambda xml_bytes, label_postprocessor=None: SimpleNamespace(
                title="Base",
                base_ir=base_ir,
            )
        ),
    )
    monkeypatch.setattr("lawvm.tools.verify.ReplayState", lambda ir: state)
    monkeypatch.setattr(
        "lawvm.tools.verify._resolve_applicable_amendment_records",
        lambda sid, mode: ([{"statute_id": "2010/1"}], None, None),
    )

    def fake_process_muutoslaki(*_args, **_kwargs):
        return PhaseResult(
            output=state,
            findings=(
                Finding(
                    kind="ELAB.STRICT_REJECTED_OPERATION",
                    role="obligation",
                    stage="_elaborate_group",
                    detail={"reason_code": "UNSUPPORTED_TARGET"},
                    source_statute="2010/1",
                    blocking=True,
                ),
            ),
        )

    monkeypatch.setattr("lawvm.tools.verify.process_muutoslaki", fake_process_muutoslaki)

    issues = verify_observations("2006/1299", "legal_pit")

    projected = [issue for issue in issues if issue.code == "observations.finding"]
    assert len(projected) == 1
    assert projected[0].detail is not None
    assert projected[0].detail["kind"] == "ELAB.STRICT_REJECTED_OPERATION"
    assert projected[0].detail["blocking"] is True


def test_verify_observations_does_not_duplicate_observation_findings(monkeypatch) -> None:
    base_ir = IRNode(kind=IRNodeKind.BODY)
    state = SimpleNamespace(ir=base_ir)

    monkeypatch.setattr(
        "lawvm.tools.verify.get_corpus",
        lambda: SimpleNamespace(read_source=lambda sid: b"<xml/>"),
    )
    monkeypatch.setattr(
        "lawvm.tools.verify.StatuteContext",
        SimpleNamespace(
            from_xml=lambda xml_bytes, label_postprocessor=None: SimpleNamespace(
                title="Base",
                base_ir=base_ir,
            )
        ),
    )
    monkeypatch.setattr("lawvm.tools.verify.ReplayState", lambda ir: state)
    monkeypatch.setattr(
        "lawvm.tools.verify._resolve_applicable_amendment_records",
        lambda sid, mode: ([{"statute_id": "2010/1"}], None, None),
    )

    def fake_process_muutoslaki(*_args, **_kwargs):
        return PhaseResult(
            output=state,
            findings=(
                Finding(
                    kind="ELAB.REJECTED_OPERATION",
                    role="observation",
                    stage="_elaborate_group",
                    detail={"reason_code": "NON_BLOCKING"},
                    source_statute="2010/1",
                    blocking=False,
                ),
            ),
        )

    monkeypatch.setattr("lawvm.tools.verify.process_muutoslaki", fake_process_muutoslaki)

    issues = verify_observations("2006/1299", "legal_pit")

    assert not [issue for issue in issues if issue.code == "observations.finding"]


def test_build_verify_facade_dedupes_duplicate_findings() -> None:
    finding = Finding(
        kind="ELAB.SOURCE_PATHOLOGY",
        role="observation",
        stage="test",
        detail={"message": "duplicate"},
        blocking=False,
    )
    phase_result_a = PhaseResult(output=None, findings=(finding,))
    phase_result_b = PhaseResult(output=None, findings=(finding,))

    facade = _build_verify_facade(
        replay_mode="legal_pit",
        structural_ops=[],
        phase_results=[phase_result_a, phase_result_b],
    )

    assert facade.finding_ledger == (finding,)


def test_verify_full_suppresses_raw_replay_failed_chatter_for_1978_38(monkeypatch, capsys) -> None:
    base_ir = IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1"),))

    class FakeCorpus:
        def read_source(self, _sid: str) -> bytes:
            return b"<root/>"

    def fake_process_muutoslaki(request, _sinks=None):
        print("REPLACE 10 luku otsikko → FAILED")
        print("INSERT 10 luku 16 § 2 mom → FAILED")
        return SimpleNamespace(output=request.state)

    monkeypatch.setattr("lawvm.tools.verify.get_corpus", lambda: FakeCorpus())
    monkeypatch.setattr("lawvm.tools.verify.check_parse", lambda _tree, context="": [])
    monkeypatch.setattr(
        "lawvm.tools.verify.StatuteContext.from_xml",
        lambda _xml, _postprocessor: SimpleNamespace(base_ir=base_ir, title="Synthetic"),
    )
    monkeypatch.setattr(
        "lawvm.tools.verify._resolve_applicable_amendment_records",
        lambda _sid, _mode: ([{"statute_id": "2001/1"}], None, None),
    )
    monkeypatch.setattr("lawvm.tools.verify.verify_extract", lambda _sid, _amendment_id: [])
    monkeypatch.setattr("lawvm.tools.verify.process_muutoslaki", fake_process_muutoslaki)

    verify_full("1991/1", "legal_pit")

    captured = capsys.readouterr()
    merged = captured.out + captured.err

    assert "REPLACE 10 luku otsikko → FAILED" not in merged
    assert "INSERT 10 luku 16 § 2 mom → FAILED" not in merged
    assert "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED" not in merged


def test_build_verify_facade_ignores_temporal_events_with_nonmatching_group_id() -> None:
    base = IRStatute(
        statute_id="test/verify-facade",
        title="Verify facade test",
        body=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
    )
    target = LegalAddress(path=(("section", "1"),))
    op = LegalOperation(
        op_id="replace_1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
        group_id="g:verify",
        source=OperationSource(
            statute_id="2010/100",
            enacted="2005-01-01",
            effective="2005-01-01",
        ),
    )
    phase_result = PhaseResult(
        output=None,
        findings=(
            Finding(
                kind="ELAB.SOURCE_PATHOLOGY",
                role="observation",
                stage="test",
                detail={},
                blocking=False,
            ),
        ),
        temporal_events=(
            TemporalEvent(
                event_id="verify:commence",
                group_id="g:other",
                kind="commence",
                scope=TemporalScope(target_statute="test/verify-facade"),
                effective="2010-01-01",
                source=OperationSource(statute_id="test/verify-facade", effective="2010-01-01"),
            ),
            TemporalEvent(
                event_id="verify:scope",
                group_id="g:other",
                kind="set_applicability",
                scope=TemporalScope(
                    target_statute="test/verify-facade",
                    predicates=(ScopePredicate(dimension="territory", includes=frozenset({"AX"})),),
                ),
            ),
        ),
    )

    facade = _build_verify_facade(
        replay_mode="legal_pit",
        structural_ops=[op],
        phase_results=[phase_result],
    )

    materialized = CompilerService(dossier=facade).materialize_pit_ex(base, "2011-01-01", base_date="2000-01-01")
    assert materialized.materialization_status == "degraded_timeline_issues"
    assert materialized.required_dimensions == ()
    assert materialized.statute.body.children[0].text == "Base"


def test_build_verify_facade_ignores_temporal_events_with_nonmatching_target_statute() -> None:
    base = IRStatute(
        statute_id="test/verify-facade",
        title="Verify facade test",
        body=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
    )
    target = LegalAddress(path=(("section", "1"),))
    op = LegalOperation(
        op_id="replace_1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
        group_id="g:verify",
        source=OperationSource(
            statute_id="2010/100",
            enacted="2005-01-01",
            effective="2005-01-01",
        ),
    )
    phase_result = PhaseResult(
        output=None,
        findings=(
            Finding(
                kind="ELAB.SOURCE_PATHOLOGY",
                role="observation",
                stage="test",
                detail={},
                blocking=False,
            ),
        ),
        temporal_events=(
            TemporalEvent(
                event_id="verify:commence",
                group_id="g:verify",
                kind="commence",
                scope=TemporalScope(target_statute="test/other-statute"),
                effective="2010-01-01",
                source=OperationSource(statute_id="test/other-statute", effective="2010-01-01"),
            ),
            TemporalEvent(
                event_id="verify:scope",
                group_id="g:verify",
                kind="set_applicability",
                scope=TemporalScope(
                    target_statute="test/other-statute",
                    predicates=(ScopePredicate(dimension="territory", includes=frozenset({"AX"})),),
                ),
            ),
        ),
    )

    facade = _build_verify_facade(
        replay_mode="legal_pit",
        structural_ops=[op],
        phase_results=[phase_result],
    )

    materialized = CompilerService(dossier=facade).materialize_pit_ex(base, "2011-01-01", base_date="2000-01-01")
    assert materialized.materialization_status == "degraded_timeline_issues"
    assert materialized.required_dimensions == ()
    assert materialized.statute.body.children[0].text == "Base"


def test_build_verify_facade_ignores_temporal_events_with_nonmatching_exact_address() -> None:
    base = IRStatute(
        statute_id="test/verify-facade",
        title="Verify facade test",
        body=IRNode(kind=IRNodeKind.BODY, children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),)),
    )
    target = LegalAddress(path=(("section", "1"),))
    other_target = LegalAddress(path=(("section", "2"),))
    op = LegalOperation(
        op_id="replace_1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=target,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
        group_id="g:verify",
        source=OperationSource(
            statute_id="2010/100",
            enacted="2005-01-01",
            effective="2005-01-01",
        ),
    )
    phase_result = PhaseResult(
        output=None,
        findings=(
            Finding(
                kind="ELAB.SOURCE_PATHOLOGY",
                role="observation",
                stage="test",
                detail={},
                blocking=False,
            ),
        ),
        temporal_events=(
            TemporalEvent(
                event_id="verify:commence",
                group_id="g:verify",
                kind="commence",
                scope=TemporalScope(
                    target_statute="test/verify-facade",
                    exact_addresses=(other_target,),
                ),
                source=OperationSource(statute_id="test/verify-facade", effective="2010-01-01"),
            ),
            TemporalEvent(
                event_id="verify:scope",
                group_id="g:verify",
                kind="set_applicability",
                scope=TemporalScope(
                    target_statute="test/verify-facade",
                    exact_addresses=(other_target,),
                    predicates=(ScopePredicate(dimension="territory", includes=frozenset({"AX"})),),
                ),
            ),
        ),
    )

    facade = _build_verify_facade(
        replay_mode="legal_pit",
        structural_ops=[op],
        phase_results=[phase_result],
    )

    materialized = CompilerService(dossier=facade).materialize_pit_ex(base, "2011-01-01", base_date="2000-01-01")
    assert materialized.materialization_status == "degraded_timeline_issues"
    assert materialized.required_dimensions == ()
    assert materialized.statute.body.children[0].text == "Base"


def test_build_verify_facade_honors_temporal_events_with_exact_address() -> None:
    base = IRStatute(
        statute_id="test/verify-facade",
        title="Verify facade test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    text="Chapter 1",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),),
                ),
            ),
        ),
    )
    resolved_target = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    op = LegalOperation(
        op_id="replace_1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=resolved_target,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
        group_id="g:verify",
        source=OperationSource(
            statute_id="2010/100",
            enacted="2005-01-01",
            effective="2005-01-01",
        ),
    )
    phase_result = PhaseResult(
        output=None,
        findings=(
            Finding(
                kind="ELAB.SOURCE_PATHOLOGY",
                role="observation",
                stage="test",
                detail={},
                blocking=False,
            ),
        ),
        temporal_events=(
            TemporalEvent(
                event_id="verify:commence",
                group_id="g:verify",
                kind="commence",
                scope=TemporalScope(
                    target_statute="test/verify-facade",
                    exact_addresses=(resolved_target,),
                ),
                effective="2010-01-01",
                source=OperationSource(statute_id="test/verify-facade", effective="2010-01-01"),
            ),
        ),
    )

    facade = _build_verify_facade(
        replay_mode="legal_pit",
        structural_ops=[op],
        phase_results=[phase_result],
    )

    materialized_2007 = CompilerService(dossier=facade).materialize_pit_ex(base, "2007-01-01", base_date="2000-01-01")
    assert materialized_2007.materialization_status == "materialized"
    chapter_2007 = next(child for child in materialized_2007.statute.body.children if child.kind == IRNodeKind.CHAPTER)
    assert chapter_2007.children[0].text == "Base"

    materialized_2011 = CompilerService(dossier=facade).materialize_pit_ex(base, "2011-01-01", base_date="2000-01-01")
    assert materialized_2011.materialization_status == "materialized"
    chapter_2011 = next(child for child in materialized_2011.statute.body.children if child.kind == IRNodeKind.CHAPTER)
    assert chapter_2011.children[0].text == "Updated"


def test_build_verify_facade_honors_temporal_events_with_address_prefix() -> None:
    base = IRStatute(
        statute_id="test/verify-facade",
        title="Verify facade test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    text="Chapter 1",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),),
                ),
            ),
        ),
    )
    chapter_prefix = LegalAddress(path=(("chapter", "1"),))
    resolved_target = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    op = LegalOperation(
        op_id="replace_1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=resolved_target,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="Updated"),
        group_id="g:verify",
        source=OperationSource(
            statute_id="2010/100",
            enacted="2005-01-01",
            effective="2005-01-01",
        ),
    )
    phase_result = PhaseResult(
        output=None,
        findings=(
            Finding(
                kind="ELAB.SOURCE_PATHOLOGY",
                role="observation",
                stage="test",
                detail={},
                blocking=False,
            ),
        ),
        temporal_events=(
            TemporalEvent(
                event_id="verify:commence",
                group_id="g:verify",
                kind="commence",
                scope=TemporalScope(
                    target_statute="test/verify-facade",
                    address_prefixes=(chapter_prefix,),
                ),
                effective="2010-01-01",
                source=OperationSource(statute_id="test/verify-facade", effective="2010-01-01"),
            ),
        ),
    )

    facade = _build_verify_facade(
        replay_mode="legal_pit",
        structural_ops=[op],
        phase_results=[phase_result],
    )

    materialized_2007 = CompilerService(dossier=facade).materialize_pit_ex(base, "2007-01-01", base_date="2000-01-01")
    assert materialized_2007.materialization_status == "materialized"
    chapter_2007 = next(child for child in materialized_2007.statute.body.children if child.kind == IRNodeKind.CHAPTER)
    assert chapter_2007.children[0].text == "Base"

    materialized_2011 = CompilerService(dossier=facade).materialize_pit_ex(base, "2011-01-01", base_date="2000-01-01")
    assert materialized_2011.materialization_status == "materialized"
    chapter_2011 = next(child for child in materialized_2011.statute.body.children if child.kind == IRNodeKind.CHAPTER)
    assert chapter_2011.children[0].text == "Updated"


def test_build_verify_facade_honors_exact_address_descendants_when_opted_in() -> None:
    base = IRStatute(
        statute_id="test/verify-facade",
        title="Verify facade test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    text="Chapter 1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="1",
                            text="Section 1",
                            children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Base"),),
                        ),
                    ),
                ),
            ),
        ),
    )
    resolved_section = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    resolved_subsection = LegalAddress(path=(("chapter", "1"), ("section", "1"), ("subsection", "1")))
    op = LegalOperation(
        op_id="replace_subsection_1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=resolved_subsection,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Updated"),
        group_id="g:verify",
        source=OperationSource(
            statute_id="2010/100",
            enacted="2005-01-01",
            effective="2005-01-01",
        ),
    )
    phase_result = PhaseResult(
        output=None,
        findings=(
            Finding(
                kind="ELAB.SOURCE_PATHOLOGY",
                role="observation",
                stage="test",
                detail={},
                blocking=False,
            ),
        ),
        temporal_events=(
            TemporalEvent(
                event_id="verify:commence",
                group_id="g:verify",
                kind="commence",
                scope=TemporalScope(
                    target_statute="test/verify-facade",
                    exact_addresses=(resolved_section,),
                    include_future_descendants=True,
                ),
                effective="2010-01-01",
                source=OperationSource(statute_id="test/verify-facade", effective="2010-01-01"),
            ),
        ),
    )

    facade = _build_verify_facade(
        replay_mode="legal_pit",
        structural_ops=[op],
        phase_results=[phase_result],
    )

    materialized_2007 = CompilerService(dossier=facade).materialize_pit_ex(base, "2007-01-01", base_date="2000-01-01")
    assert materialized_2007.materialization_status == "materialized"
    chapter_2007 = next(child for child in materialized_2007.statute.body.children if child.kind == IRNodeKind.CHAPTER)
    assert chapter_2007.children[0].children[0].text == "Base"

    materialized_2011 = CompilerService(dossier=facade).materialize_pit_ex(base, "2011-01-01", base_date="2000-01-01")
    assert materialized_2011.materialization_status == "materialized"
    chapter_2011 = next(child for child in materialized_2011.statute.body.children if child.kind == IRNodeKind.CHAPTER)
    assert chapter_2011.children[0].children[0].text == "Updated"


def test_build_verify_facade_does_not_honor_exact_address_descendants_without_opt_in() -> None:
    base = IRStatute(
        statute_id="test/verify-facade",
        title="Verify facade test",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    text="Chapter 1",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SECTION,
                            label="1",
                            text="Section 1",
                            children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Base"),),
                        ),
                    ),
                ),
            ),
        ),
    )
    raw_target = LegalAddress(path=(("section", "1"), ("subsection", "1")))
    resolved_section = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    op = LegalOperation(
        op_id="replace_subsection_1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=raw_target,
        payload=IRNode(kind=IRNodeKind.SUBSECTION, label="1", text="Updated"),
        group_id="g:verify",
        source=OperationSource(
            statute_id="2010/100",
            enacted="2005-01-01",
            effective="2005-01-01",
        ),
    )
    phase_result = PhaseResult(
        output=None,
        findings=(
            Finding(
                kind="ELAB.SOURCE_PATHOLOGY",
                role="observation",
                stage="test",
                detail={},
                blocking=False,
            ),
        ),
        temporal_events=(
            TemporalEvent(
                event_id="verify:commence",
                group_id="g:verify",
                kind="commence",
                scope=TemporalScope(
                    target_statute="test/verify-facade",
                    exact_addresses=(resolved_section,),
                ),
                source=OperationSource(statute_id="test/verify-facade", effective="2010-01-01"),
            ),
        ),
    )

    facade = _build_verify_facade(
        replay_mode="legal_pit",
        structural_ops=[op],
        phase_results=[phase_result],
    )

    materialized_2007 = CompilerService(dossier=facade).materialize_pit_ex(base, "2007-01-01", base_date="2000-01-01")
    assert materialized_2007.materialization_status == "degraded_timeline_issues"
    chapter_2007 = next(child for child in materialized_2007.statute.body.children if child.kind == IRNodeKind.CHAPTER)
    assert chapter_2007.children[0].children[0].text == "Base"

    materialized_2011 = CompilerService(dossier=facade).materialize_pit_ex(base, "2011-01-01", base_date="2000-01-01")
    assert materialized_2011.materialization_status == "degraded_timeline_issues"
    chapter_2011 = next(child for child in materialized_2011.statute.body.children if child.kind == IRNodeKind.CHAPTER)
    assert chapter_2011.children[0].children[0].text == "Base"


_TYPED_APPENDIX_ITEM_CLAUSE = (
    "muutetaan 4 §:n 1 momentti sekä lisätään liitteeseen 3, "
    "sellaisena kuin se on laissa 100/2020, uusi 5 a ja 6 kohta seuraavasti:"
)
_GENERIC_DECLINE_CLAUSE = (
    "lisätään lakiin siitä lailla 698/1982 kumotun 3 luvun otsikon ja 15—18 §:n tilalle uusi 3 luvun otsikko ja 15—18 §"
)


def _amendment_xml(johtolause: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<akomaNtoso><act><body><p>"
        f'<formula name="enactingClause">{johtolause}</formula>'
        "</p></body></act></akomaNtoso>"
    ).encode()


def _extract_verify_json(monkeypatch, capsys, johtolause: str, amendment_id: str) -> tuple[int, dict[str, Any]]:
    """Run the production extract stage and its JSON report on one synthetic clause."""
    monkeypatch.setattr(
        "lawvm.tools.verify.get_corpus",
        lambda: SimpleNamespace(read_source=lambda _sid: _amendment_xml(johtolause)),
    )
    issues = verify_extract(amendment_id, amendment_id)
    rc = _report(issues, amendment_id, f"extract/{amendment_id}", json_output=True)
    return rc, json.loads(capsys.readouterr().out)


def test_extract_verify_issue_carries_typed_appendix_item_refusal(monkeypatch, capsys) -> None:
    rc, payload = _extract_verify_json(monkeypatch, capsys, _TYPED_APPENDIX_ITEM_CLAUSE, "2030/7")

    assert rc == 0
    assert payload["verify_status"] == "ok"
    assert payload["issue_count"] == 1
    assert [issue["severity"] for issue in payload["issues"]] == ["warning"]
    row = payload["issues"][0]
    assert row["code"] == "fi.johtolause.grammar_decline.v1"
    assert row["stage"] == "extract"
    assert row["context"] == "2030/7"
    assert row["detail"] == {
        "rule_id": "fi.johtolause.appendix_item_insertion_refusal.v1",
        "appendix_item_insertions": [{"appendix_label": "3", "item_labels": ["5 a", "6"]}],
    }


def test_extract_verify_issue_keeps_generic_decline_detail_empty(monkeypatch, capsys) -> None:
    rc, payload = _extract_verify_json(monkeypatch, capsys, _GENERIC_DECLINE_CLAUSE, "2030/8")

    assert rc == 0
    assert payload["verify_status"] == "ok"
    assert payload["issue_count"] == 1
    assert [issue["severity"] for issue in payload["issues"]] == ["warning"]
    row = payload["issues"][0]
    assert row["code"] == "fi.johtolause.grammar_decline.v1"
    assert row["stage"] == "extract"
    assert row["context"] == "2030/8"
    assert row["detail"] == {}
    assert "fi.johtolause.appendix_item_insertion_refusal.v1" not in json.dumps(payload)


def test_extract_verify_typed_refusal_changes_only_the_issue_detail(monkeypatch, capsys) -> None:
    typed_rc, typed = _extract_verify_json(monkeypatch, capsys, _TYPED_APPENDIX_ITEM_CLAUSE, "2030/7")
    generic_rc, generic = _extract_verify_json(monkeypatch, capsys, _GENERIC_DECLINE_CLAUSE, "2030/7")

    assert (typed_rc, generic_rc) == (0, 0)
    assert typed["verify_status"] == generic["verify_status"] == "ok"
    assert typed["issue_count"] == generic["issue_count"] == 1
    assert (
        typed["detail"]
        == generic["detail"]
        == {
            "stage": "extract/2030/7",
            "mode": "official_consolidation",
        }
    )
    typed_row = typed["issues"][0]
    generic_row = generic["issues"][0]
    for field_name in ("code", "stage", "severity", "context"):
        assert typed_row[field_name] == generic_row[field_name]
    assert typed_row["detail"] != generic_row["detail"]
