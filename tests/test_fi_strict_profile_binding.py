"""Strict FI consumers bind and verify the profile their result names."""

from types import SimpleNamespace

import pytest

from lawvm.core.compile_facade import CompileDossier
from lawvm.core.compile_result import CanonicalBundle, StrictProfile
from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland._compile import (
    FiStrictReplayProfileBindingError,
    FiStrictReplayTemporalBindingError,
    compile_fi_facade,
    compile_fi_facade_from_replay,
)
from lawvm.finland import oracle_classify_impl
from lawvm.finland.oracle_classify_result import ClassifyResult
from lawvm.finland.replay_products import FiSourceCompilationProduct, ReplayProducts
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks
from lawvm.finland.ops import FailedOp
from lawvm.finland.strict_profile import (
    FINLAND_INGESTION_V1,
    default_finland_strict_profile,
)
from lawvm.finland.statute import (
    FiReplayRunAccount,
    FiReplayRunSubject,
    ReplayResult,
    ReplayState,
    StatuteContext,
    build_fi_replay_run_account,
)
from lawvm.substrate.roots import leaf_hash
from lawvm.tools import diff as diff_tool
from lawvm.tools import explain as explain_tool
from lawvm.tools import seeded_fault_study
from lawvm.tools import evidence as evidence_tool


def _empty_replay(run_account: FiReplayRunAccount | None = None) -> ReplayResult:
    body = IRNode(kind=IRNodeKind.BODY)
    return ReplayResult(
        ctx=StatuteContext(
            id="2023/127", title="Test", base_ir=body, base_xml_bytes=b"<body/>",
        ),
        products=ReplayProducts(
            replay_fold_state=ReplayState(ir=body),
            materialized_state=ReplayState(ir=body),
            timelines=None,
        ),
        run_account=run_account,
    )


def _strict_run_account(
    *,
    strict_profile: StrictProfile,
    strict_johto_temporal: bool | None = None,
) -> FiReplayRunAccount:
    return build_fi_replay_run_account(
        subject=FiReplayRunSubject(
            parent_id="2023/127",
            replay_mode="legal_pit",
            as_of="",
            stop_before="",
            build_full_products=True,
            strict_johto_temporal=strict_johto_temporal,
        ),
        source_read_results=(),
        source_compilation=FiSourceCompilationProduct.empty(),
        products=_empty_replay().products,
        findings=(),
        strict_profile=strict_profile,
    )


def test_temporal_subject_uses_a_versioned_commitment_successor() -> None:
    """The temporal request changes identity without reusing the v1 root."""

    account = _strict_run_account(
        strict_profile=default_finland_strict_profile(),
        strict_johto_temporal=None,
    )
    canonical = account.to_canonical_dict()
    assert canonical["schema"] == "lawvm.fi.replay_run_account.v2"
    assert canonical["subject"]["schema"] == "lawvm.fi.replay_run_subject.v2"

    historical_subject = {
        "schema": "lawvm.fi.replay_run_subject.v1",
        "parent_id": "2023/127",
        "replay_mode": "legal_pit",
        "as_of": "",
        "stop_before": "",
        "build_full_products": True,
    }
    historical_subject_root = leaf_hash(
        "fi.replay_run_subject.v1", historical_subject
    )
    assert account.subject.run_id != historical_subject_root

    historical_account = dict(canonical)
    historical_account.pop("account_root")
    historical_account["schema"] = "lawvm.fi.replay_run_account.v1"
    historical_account["subject"] = historical_subject
    historical_account_root = leaf_hash(
        "fi.replay_run_account.v1", historical_account
    )
    assert account.account_root != historical_account_root


def test_strict_compile_request_carries_the_profile_and_temporal_authority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = []

    class Captured(BaseException):
        pass

    def capture(*, request, sinks):
        requests.append(request)
        raise Captured()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", capture)
    with pytest.raises(Captured):
        compile_fi_facade("2009/953", compile_mode="strict")

    (request,) = requests
    assert request.strict_profile == default_finland_strict_profile()
    assert request.strict_johto_temporal is True


def test_supplied_strict_profile_is_the_profile_replay_receives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    supplied = StrictProfile(name="supplied_strict")
    requests = []

    class Captured(BaseException):
        pass

    def capture(*, request, sinks):
        requests.append(request)
        raise Captured()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", capture)
    with pytest.raises(Captured):
        compile_fi_facade("2009/953", compile_mode="strict", strict_profile=supplied)

    (request,) = requests
    assert request.strict_profile is supplied


def test_quirks_compile_keeps_unprofiled_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = []

    class Captured(BaseException):
        pass

    def capture(*, request, sinks):
        requests.append(request)
        raise Captured()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", capture)
    with pytest.raises(Captured):
        compile_fi_facade("2009/953", compile_mode="quirks")

    (request,) = requests
    assert request.strict_profile is None
    assert request.strict_johto_temporal is False


def test_classify_request_declares_its_ingestion_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = []

    def capture(_entry, *, request, sinks):
        requests.append(request)
        raise RuntimeError("request captured")

    monkeypatch.setattr(oracle_classify_impl, "call_replay_xml", capture)
    result = oracle_classify_impl._classify_statute("2023/127", "legal_pit")

    assert result is not None
    assert result.error is not None and "request captured" in result.error
    (request,) = requests
    assert request.strict_profile is FINLAND_INGESTION_V1
    assert request.strict_johto_temporal is True


def test_strict_facade_receiver_rejects_unprofiled_supplied_replay() -> None:
    with pytest.raises(
        FiStrictReplayProfileBindingError,
        match="FI_STRICT_REPLAY_PROFILE_UNBOUND",
    ) as caught:
        compile_fi_facade_from_replay(
            parent_id="2023/127",
            replay_result=_empty_replay(),
            replay_mode="legal_pit",
            compile_mode="strict",
            strict_profile=default_finland_strict_profile(),
            compiled_ops=[],
            replay_meta={},
            canonical_ops=[],
            failed_ops=[],
        )

    assert caught.value.supplied_profile_fingerprint is None


def test_strict_facade_receiver_rejects_mismatched_supplied_replay() -> None:
    replay_profile = StrictProfile(name="replay_profile")
    run_account = _strict_run_account(
        strict_profile=replay_profile,
        strict_johto_temporal=True,
    )

    with pytest.raises(
        FiStrictReplayProfileBindingError,
        match="FI_STRICT_REPLAY_PROFILE_UNBOUND",
    ) as caught:
        compile_fi_facade_from_replay(
            parent_id="2023/127",
            replay_result=_empty_replay(run_account),
            replay_mode="legal_pit",
            compile_mode="strict",
            strict_profile=default_finland_strict_profile(),
            compiled_ops=[],
            replay_meta={},
            canonical_ops=[],
            failed_ops=[],
        )

    assert caught.value.supplied_profile_fingerprint is not None
    assert (
        caught.value.supplied_profile_fingerprint
        != caught.value.expected_profile_fingerprint
    )


@pytest.mark.parametrize("strict_johto_temporal", [False, None])
def test_strict_facade_receiver_rejects_unbound_temporal_request(
    strict_johto_temporal: bool | None,
) -> None:
    run_account = _strict_run_account(
        strict_profile=default_finland_strict_profile(),
        strict_johto_temporal=strict_johto_temporal,
    )

    with pytest.raises(
        FiStrictReplayTemporalBindingError,
        match="FI_STRICT_REPLAY_TEMPORAL_UNBOUND",
    ) as caught:
        compile_fi_facade_from_replay(
            parent_id="2023/127",
            replay_result=_empty_replay(run_account),
            replay_mode="legal_pit",
            compile_mode="strict",
            strict_profile=default_finland_strict_profile(),
            compiled_ops=[],
            replay_meta={},
            canonical_ops=[],
            failed_ops=[],
        )

    assert caught.value.expected_temporal is True
    assert caught.value.supplied_temporal is strict_johto_temporal


def test_classify_result_serialization_retains_ingestion_profile_fingerprint() -> None:
    result = ClassifyResult(
        sid="2023/127",
        ingestion_profile_fingerprint="profile-fingerprint",
    )

    assert result.to_dict()["ingestion_profile_fingerprint"] == "profile-fingerprint"


def test_seeded_fault_snapshot_surfaces_classifier_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "lawvm.tools.oracle_check._classify_statute",
        lambda *_args, **_kwargs: ClassifyResult(
            sid="2023/127",
            error="fi_oracle_check_replay_profile_unbound: supplied replay records profile None",
        ),
    )
    master = SimpleNamespace(
        materialized_state=SimpleNamespace(ir=IRNode(kind=IRNodeKind.BODY)),
    )

    with pytest.raises(
        RuntimeError,
        match="seeded_fault_classification_error: fi_oracle_check_replay_profile_unbound",
    ):
        seeded_fault_study._snapshot("2023/127", master)


def test_seeded_fault_report_keeps_classifier_error_as_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = IRNode(kind=IRNodeKind.BODY)
    master = SimpleNamespace(
        materialized_state=SimpleNamespace(ir=body),
        products=SimpleNamespace(timelines=None),
    )
    snapshot_calls = 0

    def classify(*_args, replay_result=None, **_kwargs):
        nonlocal snapshot_calls
        if replay_result is None:
            return ClassifyResult(sid="2023/127", replay_result=master)
        snapshot_calls += 1
        if snapshot_calls == 1:
            return ClassifyResult(sid="2023/127", replay_result=master)
        return ClassifyResult(
            sid="2023/127",
            replay_result=master,
            error="fi_oracle_check_replay_profile_unbound: supplied replay records profile None",
        )

    monkeypatch.setattr("lawvm.tools.oracle_check._classify_statute", classify)
    monkeypatch.setattr(seeded_fault_study, "_neutralized_replay", lambda value: value)
    monkeypatch.setattr(seeded_fault_study, "_perturbed_replay", lambda _master, _body: master)
    monkeypatch.setitem(
        seeded_fault_study.FAULT_TAXONOMY,
        "wrong_section_content",
        lambda _body, _rng, _clean_keys: seeded_fault_study.FaultOutcome(
            applied=True,
            body=body,
            note="synthetic fault",
        ),
    )

    (result,) = seeded_fault_study.run_statute(
        "2023/127",
        ("wrong_section_content",),
    )

    assert result.to_dict()["outcome"] == "ERROR"
    assert "seeded_fault_classification_error" in result.to_dict()["note"]


@pytest.mark.parametrize(
    ("strict_profile", "expected_compile_mode", "expected_temporal"),
    [
        (None, "quirks", False),
        (StrictProfile(name="diff_strict"), "strict", True),
    ],
)
def test_diff_facade_consumer_matches_replay_profile_mode(
    monkeypatch: pytest.MonkeyPatch,
    strict_profile: StrictProfile | None,
    expected_compile_mode: str,
    expected_temporal: bool,
) -> None:
    body = IRNode(kind=IRNodeKind.BODY)
    master = SimpleNamespace(
        title="debug replay",
        ir=body,
        materialized_state=SimpleNamespace(ir=body),
        products=SimpleNamespace(temporal_events=()),
        source_adjudication=SimpleNamespace(oracle_suspect=""),
    )
    captured: dict[str, object] = {}

    def capture_replay(_entry, *, request, sinks):
        captured["request"] = request
        return master

    def capture_facade(**kwargs):
        captured["compile_mode"] = kwargs["compile_mode"]
        captured["strict_profile"] = kwargs["strict_profile"]
        return CompileDossier(bundle=CanonicalBundle(), finding_ledger=(), replay_mode=kwargs["replay_mode"])

    monkeypatch.setattr(diff_tool, "call_replay_xml", capture_replay)
    monkeypatch.setattr(
        diff_tool,
        "get_consolidated_oracle_context",
        lambda *_args, **_kwargs: SimpleNamespace(locator="fake://oracle"),
    )
    monkeypatch.setattr(
        diff_tool,
        "get_corpus",
        lambda: SimpleNamespace(read_locator=lambda _locator: b"<act><body/></act>"),
    )
    monkeypatch.setattr(diff_tool, "_diff_sections_ir_vs_xml", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("lawvm.finland.compile.compile_fi_facade_from_replay", capture_facade)

    diff_tool._diff_sync(
        sid="2023/127",
        address_filter=None,
        threshold=1.0,
        show_all=False,
        mode="legal_pit",
        show_compile_summary=True,
        strict_profile=strict_profile,
    )

    request = captured["request"]
    assert isinstance(request, ReplayXmlRequest)
    assert request.strict_profile is strict_profile
    assert request.strict_johto_temporal is expected_temporal
    assert captured["compile_mode"] == expected_compile_mode
    assert captured["strict_profile"] is strict_profile


def test_explain_facade_consumer_marks_unprofiled_replay_as_quirks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = IRNode(kind=IRNodeKind.BODY)
    master = SimpleNamespace(
        title="debug replay",
        ir=body,
        materialized_state=SimpleNamespace(ir=body),
        products=SimpleNamespace(temporal_events=()),
        source_adjudication=SimpleNamespace(oracle_suspect=""),
    )
    captured: dict[str, object] = {}

    def capture_replay(_entry, *, request, sinks):
        captured["request"] = request
        return master

    def capture_facade(**kwargs):
        captured["compile_mode"] = kwargs["compile_mode"]
        captured["strict_profile"] = kwargs["strict_profile"]
        return SimpleNamespace()

    monkeypatch.setattr("lawvm.finland.replay_request.call_replay_xml", capture_replay)
    monkeypatch.setattr(
        "lawvm.finland.corpus.get_consolidated_oracle_context",
        lambda *_args, **_kwargs: SimpleNamespace(
            locator="fake://oracle",
            cutoff_date=None,
            oracle_version_amendment_id=None,
        ),
    )
    monkeypatch.setattr(
        "lawvm.finland.corpus.get_corpus",
        lambda: SimpleNamespace(read_locator=lambda _locator: b"<act><body/></act>"),
    )
    monkeypatch.setattr(explain_tool, "report_record_from_facade", lambda **_kwargs: {})
    monkeypatch.setattr("lawvm.finland.compile.compile_fi_facade_from_replay", capture_facade)

    explain_tool._explain_sync(
        sid="2023/127",
        section_filter=None,
        threshold=1.0,
        mode="legal_pit",
        show_compile_summary=True,
    )

    request = captured["request"]
    assert isinstance(request, ReplayXmlRequest)
    assert request.strict_profile is None
    assert request.strict_johto_temporal is False
    assert captured["compile_mode"] == "quirks"
    assert captured["strict_profile"] is None


def test_classify_rejects_a_supplied_replay_without_the_declared_fingerprint() -> None:
    result = oracle_classify_impl._classify_statute(
        "2023/127",
        "legal_pit",
        replay_result=SimpleNamespace(run_account=None),
    )

    assert result is not None
    assert result.error is not None
    assert result.error.startswith("fi_oracle_check_replay_profile_unbound:")
    assert result.section_results == []


@pytest.mark.parametrize("strict_johto_temporal", [False, None])
def test_classify_rejects_a_supplied_replay_without_strict_temporal_request(
    strict_johto_temporal: bool | None,
) -> None:
    run_account = _strict_run_account(
        strict_profile=FINLAND_INGESTION_V1,
        strict_johto_temporal=strict_johto_temporal,
    )
    result = oracle_classify_impl._classify_statute(
        "2023/127",
        "legal_pit",
        replay_result=SimpleNamespace(run_account=run_account),
    )

    assert result is not None
    assert result.error is not None
    assert result.error.startswith("fi_oracle_check_replay_temporal_unbound:")
    assert result.section_results == []


def test_archive_replay_binds_strict_temporal_request_at_the_receivers() -> None:
    def replay_with_temporal(strict_johto_temporal: bool):
        strict_profile = default_finland_strict_profile()
        compiled_ops: list[dict[str, object]] = []
        replay_meta: dict[str, object] = {}
        canonical_ops: list[LegalOperation] = []
        failed_ops: list[FailedOp] = []
        replay = replay_xml(
            request=ReplayXmlRequest(
                parent_id="2022/368",
                mode="legal_pit",
                quiet=True,
                strict_johto_temporal=strict_johto_temporal,
                strict_profile=strict_profile,
            ),
            sinks=ReplayXmlSinks(
                compiled_ops_out=compiled_ops,
                replay_meta_out=replay_meta,
                lo_ops_out=canonical_ops,
                failed_ops_out=failed_ops,
            ),
        )
        return (
            strict_profile,
            replay,
            compiled_ops,
            replay_meta,
            canonical_ops,
            failed_ops,
        )

    (
        strict_profile,
        strict_replay,
        strict_compiled_ops,
        strict_replay_meta,
        strict_canonical_ops,
        strict_failed_ops,
    ) = replay_with_temporal(True)
    assert strict_replay.run_account is not None
    assert strict_replay.run_account.subject.strict_johto_temporal is True
    strict_facade = compile_fi_facade_from_replay(
        parent_id="2022/368",
        replay_result=strict_replay,
        replay_mode="legal_pit",
        compile_mode="strict",
        strict_profile=strict_profile,
        compiled_ops=strict_compiled_ops,
        replay_meta=strict_replay_meta,
        canonical_ops=strict_canonical_ops,
        failed_ops=strict_failed_ops,
    )
    assert strict_facade.verdict is not None

    (
        strict_profile,
        unbound_replay,
        unbound_compiled_ops,
        unbound_replay_meta,
        unbound_canonical_ops,
        unbound_failed_ops,
    ) = replay_with_temporal(False)
    assert unbound_replay.run_account is not None
    assert unbound_replay.run_account.subject.strict_johto_temporal is False
    assert strict_replay.run_account.account_root != unbound_replay.run_account.account_root
    with pytest.raises(
        FiStrictReplayTemporalBindingError,
        match="FI_STRICT_REPLAY_TEMPORAL_UNBOUND",
    ):
        compile_fi_facade_from_replay(
            parent_id="2022/368",
            replay_result=unbound_replay,
            replay_mode="legal_pit",
            compile_mode="strict",
            strict_profile=strict_profile,
            compiled_ops=unbound_compiled_ops,
            replay_meta=unbound_replay_meta,
            canonical_ops=unbound_canonical_ops,
            failed_ops=unbound_failed_ops,
        )

    classified = oracle_classify_impl._classify_statute(
        "2022/368",
        "legal_pit",
        replay_result=unbound_replay,
    )
    assert classified is not None
    assert classified.error is not None
    assert classified.error.startswith("fi_oracle_check_replay_temporal_unbound:")


def test_evidence_bundle_replay_request_matches_its_strict_dossier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = []

    class Captured(BaseException):
        pass

    def capture(_entry, *, request, sinks):
        requests.append(request)
        raise Captured()

    monkeypatch.setattr(evidence_tool, "_audit_html_one", lambda _statute_id: None)
    monkeypatch.setattr(evidence_tool, "get_ground_truth_tree", lambda _statute_id: None)
    monkeypatch.setattr(
        evidence_tool,
        "get_consolidated_oracle_suspect_cache_only",
        lambda _statute_id: (None, False),
    )
    monkeypatch.setattr(evidence_tool, "call_replay_xml", capture)

    with pytest.raises(Captured):
        evidence_tool.build_evidence_bundle("2023/127", compile_metadata=object())

    (request,) = requests
    assert request.strict_profile == default_finland_strict_profile()
    assert request.strict_johto_temporal is True
