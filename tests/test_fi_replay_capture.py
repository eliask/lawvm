import datetime as dt
from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core import tree_ops as _tops
from lawvm.core.compile_metadata import compute_strict_profile_fingerprint
from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.ir import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.source_read_result import SourceReadResult
from lawvm.core.compile_result import CompileVerdict, StrictProfile
from lawvm.finland import apply_runtime_support as ars
from lawvm.finland.apply_runtime_support import (
    SectionSnapshotIdentity,
    _prior_paragraph_labels_for_subsection_paths,
    _snapshot_section_los_for_identity,
    _timeline_exact_target_exists_in_history,
    _timeline_payload_target_exists_in_history,
)
from lawvm.finland.replay_capture import (
    ReplayCaptureRequest,
    ReplayLegalOperationCaptureList,
    resolve_replay_capture_sinks,
)
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland._compile import compile_fi_facade_from_replay
from lawvm.finland.replay_request import (
    ReplayXmlRequest,
    ReplayXmlSinks,
    resolve_replay_xml_request,
)
from lawvm.finland.replay_pipeline import ReplaySignalBuffers
from lawvm.finland.replay_horizon import ReplayHorizonRequest, choose_replay_horizon
from lawvm.finland.statute import FiReplayRunAccount
from tests.corpus_pin_helpers import replay_xml_for_test

def test_replay_result_retains_exact_source_read_accounts() -> None:
    """The returned replay owner keeps each validated acquisition account."""

    replay = replay_xml_for_test(
        "2009/617",
        mode="legal_pit",
        quiet=True,
    )

    assert replay.source_read_results
    assert all(type(result) is SourceReadResult for result in replay.source_read_results)
    assert len({result.claim.request_id for result in replay.source_read_results}) == len(
        replay.source_read_results
    )
    assert all(
        result.account.request_population_id == result.claim.request_population_id
        and result.claim.source_role == "amendment_source_xml"
        for result in replay.source_read_results
    )
    account = replay.run_account
    assert type(account) is FiReplayRunAccount
    assert account.status.value == "partial"
    components = {item.component.value: item for item in account.component_accounts}
    assert components["source_program"].status.value == "available"
    assert components["source_program"].coverage.violation == 1
    assert components["pit_input"].status.value == "unavailable"
    assert components["pit_input"].unavailable_reason


def test_replay_result_exposes_non_authorizing_run_account() -> None:
    """The run account binds finite components without implying strict execution."""

    replay = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
    )

    account = replay.run_account
    assert type(account) is FiReplayRunAccount
    assert account.subject.parent_id == "2023/127"
    assert account.status.value == "complete"
    assert account.replay_authorized is False
    assert account.authorizes_mutation is False
    assert account.strict_assessment.status.value == "not_requested"
    assert account.strict_assessment.profile_fingerprint is None
    assert account.strict_execution.status.value == "unavailable"
    assert account.account_root == account.recompute_account_root()
    source_rows = account.to_canonical_dict()["source_read_results"]
    assert isinstance(source_rows, list)
    assert source_rows
    assert "source_admission" in source_rows[0]
    assert {item.component.value for item in account.component_accounts} == {
        "source_read",
        "source_program",
        "replay_fold",
        "pit_input",
        "materialization",
        "findings",
    }


def test_run_account_rejects_duplicate_requests_and_separates_assessment() -> None:
    replay = replay_xml_for_test(
        "2023/127",
        mode="legal_pit",
        quiet=True,
    )
    account = replay.run_account
    assert type(account) is FiReplayRunAccount

    with pytest.raises(ValueError, match="one row per request id"):
        replace(
            account,
            source_read_results=(
                *account.source_read_results,
                account.source_read_results[0],
            ),
        )

    profile = StrictProfile(name="fi.test.run-account")
    assessed = account.with_strict_verdict(
        profile=profile,
        verdict=CompileVerdict(
            mode="strict",
            profile=profile.name,
            verdict_status="strict_clean",
        ),
    )
    assert assessed.strict_assessment.status.value == "available"
    assert assessed.strict_assessment.verdict is not None
    assert assessed.strict_assessment.profile_fingerprint == compute_strict_profile_fingerprint(profile)
    assert assessed.strict_execution.status.value == "unavailable"

    same_name_different_policy = StrictProfile(
        name=profile.name,
        allows_estimated_dates=not profile.allows_estimated_dates,
    )
    differently_assessed = account.with_strict_verdict(
        profile=same_name_different_policy,
        verdict=CompileVerdict(
            mode="strict",
            profile=same_name_different_policy.name,
            verdict_status="strict_clean",
        ),
    )
    assert (
        differently_assessed.strict_assessment.profile_fingerprint
        != assessed.strict_assessment.profile_fingerprint
    )
    assert differently_assessed.account_root != assessed.account_root


def test_compile_owner_attaches_posthoc_verdict_without_execution_claim() -> None:
    compiled_ops: list[dict[str, object]] = []
    replay_meta: dict[str, object] = {}
    canonical_ops: list[Any] = []
    failed_ops: list[Any] = []
    replay = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2023/127",
            mode="legal_pit",
            quiet=True,
        ),
        sinks=ReplayXmlSinks(
            compiled_ops_out=compiled_ops,
            replay_meta_out=replay_meta,
            lo_ops_out=canonical_ops,
            failed_ops_out=failed_ops,
        ),
    )
    facade = compile_fi_facade_from_replay(
        parent_id="2023/127",
        replay_result=replay,
        replay_mode="legal_pit",
        compiled_ops=compiled_ops,
        replay_meta=replay_meta,
        canonical_ops=canonical_ops,
        failed_ops=failed_ops,
    )

    assert replay.run_account is not None
    assert replay.run_account.strict_assessment.status.value == "available"
    assert replay.run_account.strict_assessment.verdict == facade.verdict
    assert replay.run_account.strict_assessment.profile_fingerprint
    assert replay.run_account.strict_execution.status.value == "unavailable"


def test_resolve_replay_capture_sinks_allocates_for_full_products() -> None:
    sinks = resolve_replay_capture_sinks(
        ReplayCaptureRequest(
            compiled_ops_out=None,
            lo_ops_out=None,
            failed_ops_out=None,
            build_full_products=True,
        )
    )

    assert sinks.compiled_ops == []
    assert sinks.legal_operations == []
    assert sinks.failed_ops == []
    assert isinstance(sinks.legal_operations, ReplayLegalOperationCaptureList)


@pytest.mark.parametrize("build_full_products", [False, True])
def test_resolve_replay_capture_sinks_keeps_caller_lists_as_terminal_destinations(
    build_full_products: bool,
) -> None:
    compiled_ops: list[dict[str, object]] = []
    legal_operations: list[object] = []
    failed_ops: list[object] = []

    sinks = resolve_replay_capture_sinks(
        ReplayCaptureRequest(
            compiled_ops_out=compiled_ops,
            lo_ops_out=legal_operations,
            failed_ops_out=failed_ops,
            build_full_products=build_full_products,
        )
    )

    assert sinks.compiled_ops is not compiled_ops
    assert sinks.legal_operations is not legal_operations
    assert sinks.failed_ops is not failed_ops
    assert sinks.compiled_ops_out is compiled_ops
    assert sinks.legal_operations_out is legal_operations
    assert sinks.failed_ops_out is failed_ops
    assert sinks.compiled_ops is not None
    assert sinks.legal_operations is not None
    assert sinks.failed_ops is not None
    sinks.compiled_ops.append({"op": "private"})
    sinks.legal_operations.append("private")
    sinks.failed_ops.append("private")
    assert compiled_ops == []
    assert legal_operations == []
    assert failed_ops == []
    sinks.export_legacy_destinations()
    assert compiled_ops == [{"op": "private"}]
    assert legal_operations == ["private"]
    assert failed_ops == ["private"]


def test_legacy_signal_adapter_owns_working_populations_until_terminal_export() -> None:
    findings: list[object] = ["caller-prefix"]
    mutations: list[object] = ["mutation-prefix"]

    signals = ReplaySignalBuffers.from_legacy_sinks(
        findings_out=cast(Any, findings),
        mutation_events_out=mutations,
    )

    assert signals.findings is not findings
    assert signals.mutation_events is not mutations
    cast(Any, signals.findings).append("private-finding")
    cast(Any, signals.mutation_events).append("private-mutation")
    assert findings == ["caller-prefix"]
    assert mutations == ["mutation-prefix"]

    failures = signals.export_legacy_destinations()
    assert failures == ()
    assert findings == ["caller-prefix", "private-finding"]
    assert mutations == ["mutation-prefix", "private-mutation"]


def test_hostile_primary_destinations_cannot_mask_replay_result() -> None:
    class RaisingExtendList(list[object]):
        def extend(self, _values: object) -> None:
            raise RuntimeError("hostile projection")

    compiled_ops = RaisingExtendList(["compiled-prefix"])
    legal_operations = RaisingExtendList(["legal-prefix"])
    failed_ops = RaisingExtendList(["failed-prefix"])

    replay = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2009/617",
            mode="legal_pit",
            quiet=True,
        ),
        sinks=ReplayXmlSinks(
            compiled_ops_out=cast(Any, compiled_ops),
            lo_ops_out=cast(Any, legal_operations),
            failed_ops_out=cast(Any, failed_ops),
        ),
    )

    assert replay.serialize_text()
    assert compiled_ops == ["compiled-prefix"]
    assert legal_operations == ["legal-prefix"]
    assert failed_ops == ["failed-prefix"]


def test_reduced_replay_captures_internal_horizon_and_operation_history() -> None:
    sinks = resolve_replay_capture_sinks(
        ReplayCaptureRequest(
            compiled_ops_out=None,
            lo_ops_out=None,
            failed_ops_out=None,
            build_full_products=False,
        )
    )

    assert sinks.compiled_ops == []
    assert isinstance(
        sinks.legal_operations,
        ReplayLegalOperationCaptureList,
    )
    assert sinks.failed_ops is None


def test_reduced_capture_keeps_horizon_independent_of_caller_projection() -> None:
    """Synthetic compiler rows exercise the real horizon owner, not source parsing."""
    source_id = "2005/886"
    cutoff = dt.date(2005, 11, 11)
    row: dict[str, object] = {"source_statute": source_id, "action": "repeal"}
    output_prefix: dict[str, object] = {"caller": "prefix"}
    output = [output_prefix]
    repeal = LegalOperation(
        op_id="synthetic_repeal_section_19",
        sequence=0,
        action=StructuralAction.REPEAL,
        target=LegalAddress(path=(("section", "19"),)),
        source=OperationSource(statute_id=source_id, effective="2006-01-01"),
    )
    requests = []
    captures = []
    for destination in (None, output):
        capture = resolve_replay_capture_sinks(ReplayCaptureRequest(
            compiled_ops_out=destination,
            lo_ops_out=None,
            failed_ops_out=None,
            build_full_products=False,
        ))
        assert capture.compiled_ops is not None
        capture.compiled_ops.append(dict(row))
        assert capture.legal_operations is not None
        capture.legal_operations.append(repeal)
        captures.append(capture)
        requests.append(ReplayHorizonRequest(
            mode="official_consolidation",
            as_of="",
            cutoff_date=cutoff,
            amendment_records=[{
                "statute_id": source_id,
                "included": True,
                "effective_date": dt.date(2006, 1, 1),
                "issue_date": cutoff,
            }],
            oracle_version_amendment_id=source_id,
            compiled_ops=capture.compiled_ops,
            legal_operations=capture.legal_operations,
            oracle_reflected_section_original_versions=(),
            oracle_single_future_repeal_overlay_versions=(),
            replay_print=lambda _message: None,
        ))
    first, second = (choose_replay_horizon(request) for request in requests)
    assert first == second
    assert first.materialize_as_of == first.expires_as_of == cutoff.isoformat()
    missing_rows = choose_replay_horizon(replace(requests[0], compiled_ops=()))
    assert missing_rows.materialize_as_of == "2006-01-01"
    assert missing_rows.expires_as_of == cutoff.isoformat()
    assert missing_rows != first
    assert output == [output_prefix]
    for capture in captures:
        assert capture.export_legacy_destinations() == ()
    assert output == [output_prefix, row]


def test_replay_entrypoint_keeps_output_destinations_out_of_the_fold() -> None:
    """Caller-owned projections stay unchanged until the terminal result."""

    baseline = replay_xml_for_test(
        "2009/617",
        mode="legal_pit",
        quiet=True,
    )
    compiled_ops: list[object] = ["compiled-sentinel"]
    legal_operations: list[object] = ["legal-sentinel"]
    failed_ops: list[object] = ["failed-sentinel"]
    replay_meta: dict[str, object] = {"sentinel": "before"}
    callback_observations: list[tuple[object, ...]] = []

    def checkpoint(_checkpoint: object) -> None:
        callback_observations.append(
            (
                tuple(compiled_ops),
                tuple(legal_operations),
                tuple(failed_ops),
                tuple(sorted(replay_meta.items())),
            )
        )

    observed = replay_xml_for_test(
        "2009/617",
        mode="legal_pit",
        quiet=True,
        checkpoint_callback=checkpoint,
        compiled_ops_out=compiled_ops,  # type: ignore[arg-type]
        lo_ops_out=legal_operations,  # type: ignore[arg-type]
        failed_ops_out=failed_ops,  # type: ignore[arg-type]
        replay_meta_out=replay_meta,
    )

    assert callback_observations
    assert all(
        observation
        == (
            ("compiled-sentinel",),
            ("legal-sentinel",),
            ("failed-sentinel",),
            (("sentinel", "before"),),
        )
        for observation in callback_observations
    )
    assert observed.serialize_text() == baseline.serialize_text()
    assert observed.findings == baseline.findings
    assert observed.write_receipts == baseline.write_receipts
    assert observed.temporal_events == baseline.temporal_events
    assert observed.migration_events == baseline.migration_events
    assert compiled_ops[0] == "compiled-sentinel"
    assert legal_operations[0] == "legal-sentinel"
    assert failed_ops[0] == "failed-sentinel"
    assert replay_meta != {"sentinel": "before"}


def test_replay_entrypoint_isolates_raising_checkpoint_observer() -> None:
    """A post-result observer failure is retained as a typed finding."""

    def raising_observer(_checkpoint: object) -> None:
        raise RuntimeError("observer sentinel")

    replay = replay_xml_for_test(
        "2009/617",
        mode="legal_pit",
        quiet=True,
        checkpoint_callback=raising_observer,
    )

    assert replay.serialize_text()
    failures = tuple(
        finding
        for finding in replay.findings
        if finding.kind == "UNEXPECTED_PHASE_FAILURE"
        and finding.stage == "replay_checkpoint_observer"
    )
    assert failures
    assert all(
        finding.detail["exception_message"] == "observer sentinel"
        for finding in failures
    )


def test_typed_sink_presence_does_not_activate_optional_a3_capture(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A destination alone is not semantic capture intent."""

    import lawvm.finland.process_pipeline as process_pipeline

    def forbidden_builder(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("A3 builder reached without capture policy")

    monkeypatch.setattr(
        process_pipeline,
        "_build_fi_2026_87_ordinary_candidate_dossier_production",
        forbidden_builder,
    )
    dossiers: list[Any] = ["destination-sentinel"]
    replay = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2023/127",
            mode="legal_pit",
            quiet=True,
        ),
        sinks=ReplayXmlSinks(
            ordinary_candidate_dossiers_out=dossiers,
        ),
    )

    assert dossiers == ["destination-sentinel"]
    assert replay.serialize_text()


@pytest.mark.parametrize(
    ("producer_path", "sink_field"),
    (
        (
            "lawvm.finland.process_pipeline.bind_fi_source_groups_to_canonical_stage",
            "source_group_binding_results_out",
        ),
        (
            "lawvm.finland.process_pipeline.build_fi_member_slot_scope_account",
            "fi_member_slot_accounts_out",
        ),
        (
            "lawvm.finland.selection_dossier.build_fi_2026_87_relative_selection_account",
            "fi_r4b_selection_accounts_out",
        ),
        (
            "lawvm.finland.replay_entrypoint.build_fi_creation_population_account",
            "fi_creation_population_accounts_out",
        ),
    ),
)
def test_typed_sink_presence_does_not_activate_other_optional_captures(
    monkeypatch: pytest.MonkeyPatch,
    producer_path: str,
    sink_field: str,
) -> None:
    """Optional evidence producers require their explicit capture policy bit."""

    def forbidden_builder(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError(
            f"{producer_path} reached without its capture policy"
        )

    monkeypatch.setattr(producer_path, forbidden_builder)
    destination: list[Any] = ["destination-sentinel"]
    if sink_field == "source_group_binding_results_out":
        sinks = ReplayXmlSinks(source_group_binding_results_out=destination)
    elif sink_field == "fi_member_slot_accounts_out":
        sinks = ReplayXmlSinks(fi_member_slot_accounts_out=destination)
    elif sink_field == "fi_r4b_selection_accounts_out":
        sinks = ReplayXmlSinks(fi_r4b_selection_accounts_out=destination)
    else:
        sinks = ReplayXmlSinks(fi_creation_population_accounts_out=destination)

    replay = replay_xml(
        request=ReplayXmlRequest(
            parent_id="2023/127",
            mode="legal_pit",
            quiet=True,
        ),
        sinks=sinks,
    )

    assert destination == ["destination-sentinel"]
    assert replay.serialize_text()


@pytest.mark.parametrize(
    "sink_field",
    (
        "source_group_binding_results_out",
        "fi_r4b_selection_accounts_out",
        "ordinary_candidate_dossiers_out",
        "fi_member_slot_accounts_out",
        "fi_member_slot_group_apply_accounts_out",
        "source_witness_projections_out",
        "promotion_apply_occurrences_out",
        "ordinary_operation_account_results_out",
        "ordinary_apply_subject_crosswalk_rejections_out",
        "promotion_apply_terminal_residuals_out",
        "fi_creation_observations_out",
        "fi_creation_population_accounts_out",
        "fi_creation_c1_projections_out",
        "draft_timeline_pit_inclusions_out",
    ),
)
def test_optional_evidence_sinks_require_exact_list_destinations(
    sink_field: str,
) -> None:
    """Typed evidence destinations cannot be tuple/dynamic-shape carriers."""

    with pytest.raises(TypeError, match=rf"{sink_field} must be an exact list"):
        wrong_shape = cast(Any, ("wrong-shape",))
        resolve_replay_xml_request(
            request=ReplayXmlRequest(parent_id="2023/127"),
            sinks=ReplayXmlSinks(**{sink_field: wrong_shape}),
        )


def test_replay_legal_operation_capture_list_invalidates_snapshot_index_on_rewrite() -> None:
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="one")
    op = LegalOperation(
        op_id="snapshot_section_1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=payload,
        source=OperationSource(
            statute_id="1999/1",
            effective="2000-01-01",
        ),
    )
    history = ReplayLegalOperationCaptureList()
    history.append(op)

    section_1 = SectionSnapshotIdentity(part="", chapter="", section="1")
    section_2 = SectionSnapshotIdentity(part="", chapter="", section="2")
    assert _snapshot_section_los_for_identity(history, section_1) == [op]
    base_provision_sentinel = object()
    history.base_provision_index_cache = {("base",): base_provision_sentinel}
    base_section_sentinel = object()
    history.base_section_node_cache = {("base-section",): base_section_sentinel}
    base_subsection_sentinel = object()
    history.base_subsection_node_cache = {("base-subsection",): base_subsection_sentinel}
    prior_paragraph_sentinel = object()
    history.prior_paragraph_label_index = {("prior-paragraph",): prior_paragraph_sentinel}
    base_target_sentinel = object()
    history.base_target_exists_cache = {("base-target",): base_target_sentinel}
    exact_target_sentinel = object()
    history.timeline_exact_target_index = {("exact",): exact_target_sentinel}
    repeal_placeholder_sentinel = object()
    history.timeline_latest_repeal_placeholder_index = {
        ("repeal-placeholder",): repeal_placeholder_sentinel
    }
    payload_target_sentinel = object()
    history.timeline_payload_target_index = {("payload",): payload_target_sentinel}
    history.timeline_target_exists_cache = {("cached",): True}

    rewritten = replace(
        op,
        target=LegalAddress(path=(("section", "2"),)),
        payload=replace(payload, label="2"),
    )
    history[0] = rewritten

    assert history.base_provision_index_cache == {("base",): base_provision_sentinel}
    assert history.base_section_node_cache == {("base-section",): base_section_sentinel}
    assert history.base_subsection_node_cache == {("base-subsection",): base_subsection_sentinel}
    assert history.prior_paragraph_label_index is None
    assert history.base_target_exists_cache == {("base-target",): base_target_sentinel}
    assert history.timeline_exact_target_index is None
    assert history.timeline_latest_repeal_placeholder_index is None
    assert history.timeline_payload_target_index is None
    assert history.timeline_target_exists_cache is None
    assert _snapshot_section_los_for_identity(history, section_1) == []
    assert _snapshot_section_los_for_identity(history, section_2) == [rewritten]


def test_replay_legal_operation_capture_list_preserves_snapshot_index_on_metadata_rewrite() -> None:
    payload = IRNode(kind=IRNodeKind.SECTION, label="1", text="one")
    op = LegalOperation(
        op_id="snapshot_section_1",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        payload=payload,
        source=OperationSource(statute_id="1999/1", effective="2000-01-01"),
    )
    history = ReplayLegalOperationCaptureList()
    history.append(op)
    section_1 = SectionSnapshotIdentity(part="", chapter="", section="1")
    assert _snapshot_section_los_for_identity(history, section_1) == [op]
    snapshot_index = history.snapshot_index

    rewritten = replace(op, source=OperationSource(statute_id="1999/1", effective="2001-01-01"))
    history[0] = rewritten

    assert history.snapshot_index is snapshot_index
    assert _snapshot_section_los_for_identity(history, section_1) == [rewritten]


def test_replay_legal_operation_capture_list_keeps_indexes_across_append() -> None:
    history = ReplayLegalOperationCaptureList()
    base_provision_sentinel = object()
    history.base_provision_index_cache = {("base",): base_provision_sentinel}
    base_section_sentinel = object()
    history.base_section_node_cache = {("base-section",): base_section_sentinel}
    base_subsection_sentinel = object()
    history.base_subsection_node_cache = {("base-subsection",): base_subsection_sentinel}
    prior_paragraph_sentinel = object()
    history.prior_paragraph_label_index = {("prior-paragraph",): prior_paragraph_sentinel}
    base_target_sentinel = object()
    history.base_target_exists_cache = {("base-target",): base_target_sentinel}
    exact_target_sentinel = object()
    history.timeline_exact_target_index = {("exact",): exact_target_sentinel}
    repeal_placeholder_sentinel = object()
    history.timeline_latest_repeal_placeholder_index = {
        ("repeal-placeholder",): repeal_placeholder_sentinel
    }
    payload_target_sentinel = object()
    history.timeline_payload_target_index = {("payload",): payload_target_sentinel}
    history.timeline_target_exists_cache = {("cached",): True}

    history.append(
        LegalOperation(
            op_id="snapshot_section_1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
        )
    )

    assert history.base_provision_index_cache == {("base",): base_provision_sentinel}
    assert history.base_section_node_cache == {("base-section",): base_section_sentinel}
    assert history.base_subsection_node_cache == {("base-subsection",): base_subsection_sentinel}
    assert history.prior_paragraph_label_index == {("prior-paragraph",): prior_paragraph_sentinel}
    assert history.base_target_exists_cache == {("base-target",): base_target_sentinel}
    assert history.timeline_exact_target_index == {("exact",): exact_target_sentinel}
    assert history.timeline_latest_repeal_placeholder_index == {
        ("repeal-placeholder",): repeal_placeholder_sentinel
    }
    assert history.timeline_payload_target_index == {("payload",): payload_target_sentinel}
    assert history.timeline_target_exists_cache == {("cached",): True}


def test_replay_legal_operation_capture_list_clear_releases_base_ir_indexes() -> None:
    history = ReplayLegalOperationCaptureList()
    history.base_provision_index_cache = {("base",): object()}
    history.base_section_node_cache = {("base-section",): object()}
    history.base_subsection_node_cache = {("base-subsection",): object()}
    history.base_target_exists_cache = {("base-target",): object()}
    history.append(
        LegalOperation(
            op_id="snapshot_section_1",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
        )
    )

    history.clear()

    assert history.base_provision_index_cache is None
    assert history.base_section_node_cache is None
    assert history.base_subsection_node_cache is None
    assert history.base_target_exists_cache is None


def test_timeline_exact_target_index_preserves_effective_cutoff_semantics() -> None:
    target = LegalAddress(path=(("section", "1"),))
    history = ReplayLegalOperationCaptureList()
    history.append(
        LegalOperation(
            op_id="future",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=target,
            source=OperationSource(statute_id="1999/1", effective="2020-01-01"),
        )
    )

    assert not _timeline_exact_target_exists_in_history(
        history,
        target.path,
        before_effective="2019-01-01",
    )

    history.append(
        LegalOperation(
            op_id="past",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=target,
            source=OperationSource(statute_id="1999/2", effective="2018-01-01"),
        )
    )

    assert _timeline_exact_target_exists_in_history(
        history,
        target.path,
        before_effective="2019-01-01",
    )

    history.append(
        LegalOperation(
            op_id="undated",
            sequence=3,
            action=StructuralAction.REPLACE,
            target=target,
            source=OperationSource(statute_id="1999/3", effective=""),
        )
    )

    assert _timeline_exact_target_exists_in_history(
        history,
        target.path,
        before_effective="2019-01-01",
    )


def test_timeline_payload_target_index_preserves_effective_cutoff_semantics() -> None:
    target_path = (("section", "1"), ("subsection", "1"))
    future_payload = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="1"),),
    )
    history = ReplayLegalOperationCaptureList()
    history.append(
        LegalOperation(
            op_id="future",
            sequence=1,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            payload=future_payload,
            source=OperationSource(statute_id="1999/1", effective="2020-01-01"),
        )
    )

    assert not _timeline_payload_target_exists_in_history(
        history,
        target_path,
        before_effective="2019-01-01",
    )

    history.append(
        LegalOperation(
            op_id="past",
            sequence=2,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            payload=future_payload,
            source=OperationSource(statute_id="1999/2", effective="2018-01-01"),
        )
    )

    assert _timeline_payload_target_exists_in_history(
        history,
        target_path,
        before_effective="2019-01-01",
    )

    history.append(
        LegalOperation(
            op_id="undated",
            sequence=3,
            action=StructuralAction.REPLACE,
            target=LegalAddress(path=(("section", "1"),)),
            payload=future_payload,
            source=OperationSource(statute_id="1999/3", effective=""),
        )
    )

    assert _timeline_payload_target_exists_in_history(
        history,
        target_path,
        before_effective="2019-01-01",
    )


def test_prior_paragraph_labels_for_subsection_paths_batches_history_scan() -> None:
    subsection_path = (("section", "1"), ("subsection", "1"))
    second_subsection_path = (("section", "1"), ("subsection", "2"))
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                children=(
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="1",
                        children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="1"),),
                    ),
                    IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label="2",
                        children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="a"),),
                    ),
                ),
            ),
        ),
    )
    history = ReplayLegalOperationCaptureList()
    history.extend(
        [
            LegalOperation(
                op_id="replace_subsection",
                sequence=1,
                action=StructuralAction.REPLACE,
                target=LegalAddress(path=subsection_path),
                payload=IRNode(
                    kind=IRNodeKind.SUBSECTION,
                    label="1",
                    children=(
                        IRNode(kind=IRNodeKind.PARAGRAPH, label="2"),
                        IRNode(kind=IRNodeKind.PARAGRAPH, label="3"),
                    ),
                ),
                source=OperationSource(statute_id="1999/1", effective="2018-01-01"),
            ),
            LegalOperation(
                op_id="insert_paragraph",
                sequence=2,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=subsection_path + (("paragraph", "4"),)),
                source=OperationSource(statute_id="1999/2", effective="2019-01-01"),
            ),
            LegalOperation(
                op_id="repeal_paragraph",
                sequence=3,
                action=StructuralAction.REPEAL,
                target=LegalAddress(path=subsection_path + (("paragraph", "2"),)),
                source=OperationSource(statute_id="1999/3", effective="2019-06-01"),
            ),
            LegalOperation(
                op_id="future_paragraph",
                sequence=4,
                action=StructuralAction.INSERT,
                target=LegalAddress(path=subsection_path + (("paragraph", "5"),)),
                source=OperationSource(statute_id="1999/4", effective="2025-01-01"),
            ),
        ]
    )

    labels_by_path = _prior_paragraph_labels_for_subsection_paths(
        child_paths={subsection_path, second_subsection_path},
        replay_history_ops=history,
        base_ir=base_ir,
        before_effective="2020-01-01",
    )

    assert labels_by_path[subsection_path] == {"1", "3", "4"}
    assert labels_by_path[second_subsection_path] == {"a"}
    assert history.prior_paragraph_label_index is not None

    history.append(
        LegalOperation(
            op_id="append_past_paragraph",
            sequence=5,
            action=StructuralAction.INSERT,
            target=LegalAddress(path=subsection_path + (("paragraph", "6"),)),
            source=OperationSource(statute_id="1999/5", effective="2019-12-01"),
        )
    )
    labels_after_append = _prior_paragraph_labels_for_subsection_paths(
        child_paths={subsection_path},
        replay_history_ops=history,
        base_ir=base_ir,
        before_effective="2020-01-01",
    )

    assert labels_after_append[subsection_path] == {"1", "3", "4", "6"}

    history[1] = replace(
        history[1],
        target=LegalAddress(path=subsection_path + (("paragraph", "7"),)),
    )
    assert history.prior_paragraph_label_index is None
    labels_after_rewrite = _prior_paragraph_labels_for_subsection_paths(
        child_paths={subsection_path},
        replay_history_ops=history,
        base_ir=base_ir,
        before_effective="2020-01-01",
    )

    assert labels_after_rewrite[subsection_path] == {"1", "3", "6", "7"}


def test_prior_paragraph_labels_base_lookup_uses_provision_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subsection_path = (("section", "1"), ("subsection", "1"))
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                label="statuteProvisionsWrapper",
                children=(
                    IRNode(
                        kind=IRNodeKind.SECTION,
                        label="1",
                        children=(
                            IRNode(
                                kind=IRNodeKind.SUBSECTION,
                                label="1",
                                children=(IRNode(kind=IRNodeKind.PARAGRAPH, label="a"),),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    base_index = _tops.build_provision_label_index(base_ir)
    original_find = ars._tops.find
    received_indexes: list[object | None] = []

    def checked_find(
        tree: IRNode,
        kind: str,
        label: str,
        scope_kind: str | None = None,
        scope_label: str | None = None,
        label_index: _tops.LabelIndex | None = None,
    ) -> _tops.Path | None:
        received_indexes.append(label_index)
        return original_find(
            tree,
            kind,
            label,
            scope_kind=scope_kind,
            scope_label=scope_label,
            label_index=label_index,
        )

    monkeypatch.setattr(ars._tops, "find", checked_find)

    labels_by_path = _prior_paragraph_labels_for_subsection_paths(
        child_paths={subsection_path},
        replay_history_ops=ReplayLegalOperationCaptureList(),
        base_ir=base_ir,
        before_effective="",
        base_provision_index=base_index,
    )

    assert labels_by_path[subsection_path] == {"a"}
    assert received_indexes == [base_index]
