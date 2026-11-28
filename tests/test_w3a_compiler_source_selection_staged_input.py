"""Real-owner tests for W3A staged selected-read → compiler-source input."""

from dataclasses import replace

from lawvm.core.source_read_result import (
    SourceReadDisposition,
    SourceReadProduced,
    SourceReadResult,
)
from lawvm.core.stage_result import Residual
from lawvm.core.source_witness import SourceWitness
from lawvm.finland.compiler_source_selection import (
    CompilerSourceInputOutcome,
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    PinnedUniverseMember,
    SelectedSourceReadOutcome,
    SelectionSetOutcome,
    admit_selected_compiler_source_from_staged_store,
    build_pinned_candidate_universe,
    reviewed_farchive_revision_id,
    check_selected_compiler_source_input,
    make_selected_source_read_request,
    primary_selected_use,
    select_compiler_sources,
)
from lawvm.finland.source_model import content_digest_witness

_LAB_REQ = replace(
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    claim=replace(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim,
        tip_pin="synthetic_w3a_lab_v0",
    ),
)



class _FakeStore:
    def __init__(self, result: SourceReadResult) -> None:
        self._result = result
        self.calls: list[str] = []

    def read_source_staged(self, sid: str) -> SourceReadResult:
        self.calls.append(sid)
        return self._result


def _primary_selected_use(payload: bytes = b"<amendment id='2026/87'>w3a</amendment>"):
    digest = content_digest_witness(payload).digest
    tip = _LAB_REQ.claim.tip_pin
    member = PinnedUniverseMember(
        amendment_id="2026/87",
        edge_kind="amends",
        archive_present=True,
        revision_id=reviewed_farchive_revision_id(digest),
        content_digest=digest,
        expression_language="fi",
    )
    universe = build_pinned_candidate_universe(
        _LAB_REQ,
        members=(member,),
        tip_pin=tip,
    )
    computation = select_compiler_sources(universe)
    assert computation.outcome is SelectionSetOutcome.PRODUCED
    assert computation.selected_set is not None
    return primary_selected_use(computation.selected_set), payload, digest


def _generic_produced_result(payload: bytes, witness: SourceWitness) -> SourceReadResult:
    from lawvm.core.source_read_result import (
        SourceReadAccount,
        SourceReadClaim,
        SourceReadProducer,
    )
    from lawvm.core.stage_result import (
        AuthoritySurface,
        CoverageCertificate,
        EvidenceBundle,
    )

    claim = SourceReadClaim(
        request_id="2026/87",
        source_role="amendment_source_xml",
        provider_profile_id="lawvm.corpus_store.read_source_staged.v1",
    )
    return SourceReadResult(
        claim=claim,
        producer=SourceReadProducer(
            producer_id="CorpusStore.read_source_staged",
            producer_revision="lawvm.corpus_store.read_source_staged.v1",
        ),
        value=SourceReadProduced(data=payload),
        account=SourceReadAccount(
            request_population_id=claim.request_population_id(),
            terminal_disposition=SourceReadDisposition.PRODUCED,
            evidence=EvidenceBundle((witness,)),
            residuals=(),
            findings=(),
            coverage=CoverageCertificate(
                unit="source_request",
                total=1,
                owned=1,
                benign=0,
                residual=0,
                violation=0,
                totality_claimed=True,
            ),
            authority=AuthoritySurface(),
        ),
    )


def test_admit_staged_input_consumable_from_produced_bytes() -> None:
    use, payload, digest = _primary_selected_use()
    witness = SourceWitness(
        source_role="amendment_source_xml",
        artifact_id="2026/87",
        digest=content_digest_witness(payload),
    )
    staged = _generic_produced_result(payload, witness)
    store = _FakeStore(staged)
    request = make_selected_source_read_request(use)
    admission = admit_selected_compiler_source_from_staged_store(store, request)
    assert store.calls == ["2026/87"]
    assert admission.input_computation.outcome is CompilerSourceInputOutcome.CONSUMABLE
    assert admission.input_computation.input is not None
    assert admission.input_computation.input.owned_bytes == payload
    assert (
        check_selected_compiler_source_input(
            admission.input_computation,
            owned_bytes=payload,
            source_witness=witness,
        )
        == ()
    )


def test_admit_staged_input_digest_mismatch_contradicts() -> None:
    use, payload, _digest = _primary_selected_use()
    # Staged bytes differ from the selected-use commitment.
    other = b"<tampered/>"
    witness = SourceWitness(
        source_role="amendment_source_xml",
        artifact_id="2026/87",
        digest=content_digest_witness(other),
    )
    staged = _generic_produced_result(other, witness)
    request = make_selected_source_read_request(use)
    admission = admit_selected_compiler_source_from_staged_store(
        _FakeStore(staged), request
    )
    assert (
        admission.input_computation.read_account.outcome
        is SelectedSourceReadOutcome.CONTRADICTED
    )
    assert (
        admission.input_computation.outcome
        is CompilerSourceInputOutcome.READ_CONTRADICTED
    )
    assert admission.input_computation.input is None


def test_admit_sv_expression_refuses_fi_only_seam() -> None:
    use, payload, digest = _primary_selected_use()
    from dataclasses import replace

    sv_use = replace(use, expression_language="sv")
    # Keep digest commitment; only language changes — seam must refuse.
    request = make_selected_source_read_request(sv_use)
    witness = SourceWitness(
        source_role="amendment_source_xml",
        artifact_id="2026/87",
        digest=content_digest_witness(payload),
    )
    admission = admit_selected_compiler_source_from_staged_store(
        _FakeStore(_generic_produced_result(payload, witness)), request
    )
    assert admission.input_computation.input is None
    assert admission.refusal_kind == "unsupported_expression_language"
    assert digest == content_digest_witness(payload).digest


def test_admit_identity_witness_artifact_mismatch_contradicts() -> None:
    use, payload, _digest = _primary_selected_use()
    witness = SourceWitness(
        source_role="amendment_source_xml",
        artifact_id="2099/1",
        digest=content_digest_witness(payload),
    )
    request = make_selected_source_read_request(use)
    admission = admit_selected_compiler_source_from_staged_store(
        _FakeStore(_generic_produced_result(payload, witness)), request
    )
    assert (
        admission.input_computation.outcome
        is CompilerSourceInputOutcome.READ_CONTRADICTED
    )
    assert admission.input_computation.input is None
    assert admission.refusal_kind == "source_identity_invalid"
    assert admission.staged_result is not None


def test_distinct_refusal_kinds_are_not_collapsed() -> None:
    use, payload, _digest = _primary_selected_use()
    witness = SourceWitness(
        source_role="amendment_source_xml",
        artifact_id="2026/87",
        digest=content_digest_witness(payload),
    )
    residual = replace(
        _generic_produced_result(payload, witness),
        account=replace(
            _generic_produced_result(payload, witness).account,
            residuals=(
                Residual(
                    kind="blocking_source_residual",
                    reason="synthetic blocking residual",
                    blocking=True,
                ),
            ),
        ),
    )
    wrong_producer = replace(
        _generic_produced_result(payload, witness),
        producer=replace(
            _generic_produced_result(payload, witness).producer,
            producer_revision="wrong-revision",
        ),
    )
    request = make_selected_source_read_request(use)
    a = admit_selected_compiler_source_from_staged_store(_FakeStore(residual), request)
    b = admit_selected_compiler_source_from_staged_store(
        _FakeStore(wrong_producer), request
    )
    assert a.input_computation.input is None
    assert b.input_computation.input is None
    assert a.refusal_kind != b.refusal_kind
    assert a.refusal_detail != b.refusal_detail


def test_admit_blocking_residual_contradicts() -> None:
    use, payload, _digest = _primary_selected_use()
    witness = SourceWitness(
        source_role="amendment_source_xml",
        artifact_id="2026/87",
        digest=content_digest_witness(payload),
    )
    staged = _generic_produced_result(payload, witness)
    staged = replace(
        staged,
        account=replace(
            staged.account,
            residuals=(
                Residual(
                    kind="blocking_source_residual",
                    reason="synthetic blocking residual",
                    blocking=True,
                ),
            ),
        ),
    )
    request = make_selected_source_read_request(use)
    admission = admit_selected_compiler_source_from_staged_store(
        _FakeStore(staged), request
    )
    assert (
        admission.input_computation.read_account.outcome
        is SelectedSourceReadOutcome.CONTRADICTED
    )
    assert admission.input_computation.input is None


def test_admit_staged_input_unavailable_selected_id() -> None:
    use, _payload, _digest = _primary_selected_use()
    staged = SourceReadResult.unavailable_for(
        request_id="2026/87",
        disposition=SourceReadDisposition.SOURCE_NOT_PRESENT,
        reason="absent in fake store",
        provider_profile_id="lawvm.corpus_store.read_source_staged.v1",
        producer_id="CorpusStore.read_source_staged",
        producer_revision="lawvm.corpus_store.read_source_staged.v1",
    )
    request = make_selected_source_read_request(use)
    admission = admit_selected_compiler_source_from_staged_store(
        _FakeStore(staged), request
    )
    assert (
        admission.input_computation.outcome
        is CompilerSourceInputOutcome.READ_UNAVAILABLE
    )
    assert admission.input_computation.input is None


def test_replica_id_does_not_change_semantic_input_root() -> None:
    use, payload, _digest = _primary_selected_use()
    witness = SourceWitness(
        source_role="amendment_source_xml",
        artifact_id="2026/87",
        digest=content_digest_witness(payload),
    )
    staged = _generic_produced_result(payload, witness)
    request = make_selected_source_read_request(use)
    a = admit_selected_compiler_source_from_staged_store(
        _FakeStore(staged), request, replica_id="replica-a"
    )
    b = admit_selected_compiler_source_from_staged_store(
        _FakeStore(staged), request, replica_id="replica-b"
    )
    assert a.input_computation.input is not None
    assert b.input_computation.input is not None
    assert a.input_computation.input.input_root == b.input_computation.input.input_root
    assert (
        a.input_computation.read_account.account_root
        != b.input_computation.read_account.account_root
    )


def test_real_farchive_2026_87_admits_when_present() -> None:
    import pytest
    from lawvm.core.source_read_result import SourceReadProduced
    from lawvm.finland.corpus import get_corpus_store

    store = get_corpus_store()
    staged = store.read_source_staged("2026/87")
    if not isinstance(staged.value, SourceReadProduced):
        pytest.skip("2026/87 not present in local farchive")
    digest = content_digest_witness(staged.value.data).digest
    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    member = PinnedUniverseMember(
        amendment_id="2026/87",
        edge_kind="amends",
        archive_present=True,
        revision_id=reviewed_farchive_revision_id(digest),
        content_digest=digest,
        expression_language="fi",
    )
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        members=(member,),
        tip_pin=tip,
    )
    selection = select_compiler_sources(universe)
    assert selection.selected_set is not None
    use = primary_selected_use(selection.selected_set)
    request = make_selected_source_read_request(use)
    admission = admit_selected_compiler_source_from_staged_store(store, request)
    assert admission.input_computation.outcome is CompilerSourceInputOutcome.CONSUMABLE
    assert admission.input_computation.input is not None
    assert (
        check_selected_compiler_source_input(
            admission.input_computation,
            owned_bytes=admission.owned_bytes,
            source_witness=admission.source_witness,
        )
        == ()
    )
