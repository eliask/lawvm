"""Real-owner tests for W3A staged selected-read → compiler-source input."""

from lawvm.core.source_read_result import (
    SourceReadDisposition,
    SourceReadProduced,
    SourceReadResult,
)
from lawvm.core.source_witness import SourceWitness
from lawvm.finland.compiler_source_selection import (
    CompilerSourceInputOutcome,
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    SelectedSourceReadOutcome,
    SelectionSetOutcome,
    admit_selected_compiler_source_from_staged_store,
    build_pinned_candidate_universe,
    check_selected_compiler_source_input,
    make_selected_source_read_request,
    primary_selected_use,
    select_compiler_sources,
)
from lawvm.finland.source_model import content_digest_witness


class _FakeStore:
    def __init__(self, result: SourceReadResult) -> None:
        self._result = result
        self.calls: list[str] = []

    def read_source_staged(self, sid: str) -> SourceReadResult:
        self.calls.append(sid)
        return self._result


def _primary_selected_use():
    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    universe = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        child_edges=(("2026/87", "amends"),),
        archive_presence={"2026/87": True},
        tip_pin=tip,
    )
    computation = select_compiler_sources(universe)
    assert computation.outcome is SelectionSetOutcome.PRODUCED
    assert computation.selected_set is not None
    return primary_selected_use(computation.selected_set)


def test_admit_staged_input_consumable_from_produced_bytes() -> None:
    use = _primary_selected_use()
    payload = b"<amendment id='2026/87'>w3a</amendment>"
    digest = content_digest_witness(payload)
    witness = SourceWitness(
        source_role="amendment_source_xml",
        artifact_id="2026/87",
        digest=digest,
    )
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
        provider_profile_id="test_profile",
    )
    staged = SourceReadResult(
        claim=claim,
        producer=SourceReadProducer(
            producer_id="FakeStore.read_source_staged",
            producer_revision="test",
        ),
        value=SourceReadProduced(data=payload),
        account=SourceReadAccount(
            request_population_id=claim.request_population_id,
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
    store = _FakeStore(staged)
    request = make_selected_source_read_request(
        use, expected_content_digest=digest.digest
    )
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
    use = _primary_selected_use()
    payload = b"<amendment id='2026/87'>w3a</amendment>"
    digest = content_digest_witness(payload)
    wrong_expected = content_digest_witness(b"<tampered/>").digest
    witness = SourceWitness(
        source_role="amendment_source_xml",
        artifact_id="2026/87",
        digest=digest,
    )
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
        provider_profile_id="test_profile",
    )
    staged = SourceReadResult(
        claim=claim,
        producer=SourceReadProducer(
            producer_id="FakeStore.read_source_staged",
            producer_revision="test",
        ),
        value=SourceReadProduced(data=payload),
        account=SourceReadAccount(
            request_population_id=claim.request_population_id,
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
    request = make_selected_source_read_request(
        use, expected_content_digest=wrong_expected
    )
    admission = admit_selected_compiler_source_from_staged_store(_FakeStore(staged), request)
    assert (
        admission.input_computation.read_account.outcome
        is SelectedSourceReadOutcome.CONTRADICTED
    )
    assert (
        admission.input_computation.outcome
        is CompilerSourceInputOutcome.READ_CONTRADICTED
    )
    assert admission.input_computation.input is None


def test_admit_staged_input_unavailable_selected_id() -> None:
    use = _primary_selected_use()
    expected = content_digest_witness(b"<missing/>").digest
    staged = SourceReadResult.unavailable_for(
        request_id="2026/87",
        disposition=SourceReadDisposition.SOURCE_NOT_PRESENT,
        reason="absent in fake store",
        provider_profile_id="test_profile",
        producer_id="FakeStore",
        producer_revision="test",
    )
    request = make_selected_source_read_request(use, expected_content_digest=expected)
    admission = admit_selected_compiler_source_from_staged_store(
        _FakeStore(staged), request
    )
    assert (
        admission.input_computation.outcome
        is CompilerSourceInputOutcome.READ_UNAVAILABLE
    )
    assert admission.input_computation.input is None


def test_real_farchive_2026_87_admits_when_present() -> None:
    import pytest
    from lawvm.finland.corpus import get_corpus_store

    store = get_corpus_store()
    staged = store.read_source_staged("2026/87")
    if not isinstance(staged.value, SourceReadProduced):
        pytest.skip("2026/87 not present in local farchive")
    use = _primary_selected_use()
    digest = content_digest_witness(staged.value.data).digest
    request = make_selected_source_read_request(use, expected_content_digest=digest)
    admission = admit_selected_compiler_source_from_staged_store(store, request)
    assert admission.input_computation.outcome is CompilerSourceInputOutcome.CONSUMABLE
    assert admission.input_computation.input is not None
    assert admission.owned_bytes == staged.value.data
    assert (
        check_selected_compiler_source_input(
            admission.input_computation,
            owned_bytes=admission.owned_bytes,
            source_witness=admission.source_witness,
        )
        == ()
    )
