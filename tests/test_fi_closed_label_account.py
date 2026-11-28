"""Production-source tests for the pinned FI human label-account boundary."""

import base64
import copy
from dataclasses import replace
from typing import cast
from unittest.mock import Mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from lawvm.corpus_store import CorpusStore
from lawvm.core.source_read_result import SourceReadDisposition, SourceReadProduced
from lawvm.core.stage_result import EvidenceBundle
from lawvm.finland.corpus import get_corpus_store
from lawvm.finland.helpers import _fi_label_postprocessor
from lawvm.finland.fi_closed_label_account import (
    FI_DRAFT_LABEL_ATTESTATION_STATEMENT,
    FiClosedLabelAccount,
    FiClosedLabelAccountRejection,
    FiClosedLabelAttestation,
    FiLabelAttestationVerdict,
    FiLabelDisposition,
    FiLabelTrustPolicy,
    FiLabelVerificationStatus,
    build_fi_2000_1021_closed_label_account,
    verify_fi_draft_closed_label_attestation,
)
from lawvm.finland.fi_machine_cue_account import (
    FiCueAccountRejection,
    FiMachineCueAccount,
    build_fi_2000_1021_machine_cue_account,
)
from lawvm.finland.fi_substitutions_occurrence import (
    FI_DRAFT_AMENDING_WORK_ID,
    FiOccurrenceRejection,
    FiOccurrenceScope,
    build_fi_2000_1021_occurrence_scope,
)
from lawvm.finland.process_pipeline import process_muutoslaki
from lawvm.finland.process_request import ProcessAmendmentRequest
from lawvm.finland.process_result_builder import ProcessAmendmentSinks
from lawvm.finland.statute import ReplayState, StatuteContext

def _source_accounts() -> tuple[
    FiOccurrenceScope,
    FiMachineCueAccount,
    FiClosedLabelAccount,
]:
    staged = get_corpus_store().read_source_staged(FI_DRAFT_AMENDING_WORK_ID)
    assert staged is not None
    assert isinstance(staged.value, SourceReadProduced)
    admission = staged.authority().source_admission
    assert admission is not None
    occurrence = build_fi_2000_1021_occurrence_scope(
        staged.value.data,
        staged_source_witness=staged.evidence.witnesses[0],
        source_admission=admission,
    )
    assert type(occurrence) is FiOccurrenceScope
    cue = build_fi_2000_1021_machine_cue_account(staged.value.data, occurrence)
    assert type(cue) is FiMachineCueAccount
    account = build_fi_2000_1021_closed_label_account(occurrence, cue)
    assert type(account) is FiClosedLabelAccount
    return occurrence, cue, account


def _request(
    *,
    corpus: CorpusStore | None = None,
    draft_label_trust_policy: FiLabelTrustPolicy | None = None,
    draft_closed_label_attestation: FiClosedLabelAttestation | None = None,
) -> ProcessAmendmentRequest:
    store = get_corpus_store()
    parent_xml = store.read_source("1995/283")
    assert parent_xml is not None
    context = StatuteContext.from_xml(parent_xml, _fi_label_postprocessor)
    return ProcessAmendmentRequest(
        amendment_id=FI_DRAFT_AMENDING_WORK_ID,
        state=ReplayState(ir=copy.deepcopy(context.base_ir)),
        ctx=context,
        replay_mode="legal_pit",
        parent_id="1995/283",
        corpus=corpus or store,
        draft_label_trust_policy=draft_label_trust_policy,
        draft_closed_label_attestation=draft_closed_label_attestation,
    )


def _pilot_source_proxy(*, staged_mode: str) -> CorpusStore:
    """Test-only source seam that changes only the pinned staged read."""

    store = get_corpus_store()
    proxy = Mock(spec=CorpusStore, wraps=store)
    if staged_mode == "missing":
        staged = store.read_source_staged(FI_DRAFT_AMENDING_WORK_ID)
        proxy.read_source_staged.return_value = staged.unavailable(
            disposition=SourceReadDisposition.SOURCE_NOT_PRESENT,
            reason="test provider reports the requested source absent",
        )
    elif staged_mode == "no_witness":
        staged = store.read_source_staged(FI_DRAFT_AMENDING_WORK_ID)
        proxy.read_source_staged.return_value = replace(
            staged,
            account=replace(staged.account, evidence=EvidenceBundle(())),
        )
    else:
        raise AssertionError(f"unsupported staged_mode={staged_mode}")
    return cast(CorpusStore, proxy)


def _signed(
    account: FiClosedLabelAccount,
    *,
    verdict: FiLabelAttestationVerdict = (
        FiLabelAttestationVerdict.LABEL_COMPLETE_HUMAN_ATTESTED
    ),
) -> tuple[FiLabelTrustPolicy, FiClosedLabelAttestation]:
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    policy = FiLabelTrustPolicy(
        policy_id="fi.pilot.caller-supplied.test-policy",
        profile_id="fi.pilot.closed-label.test-profile",
        adjudicator_id="test:human-reviewer",
        public_key_b64=base64.b64encode(public_key).decode("ascii"),
    )
    draft = FiClosedLabelAttestation(
        account_root=account.account_root,
        presentation_root=account.presentation_root,
        trust_policy_root=policy.policy_root,
        adjudicator_id=policy.adjudicator_id,
        verdict=verdict,
        statement=FI_DRAFT_LABEL_ATTESTATION_STATEMENT,
        signed_at="2026-07-28T12:00:00Z",
        challenge="test-challenge-bound-to-review-session",
        review_conditions="unblinded exact source and machine account",
        signature_b64=base64.b64encode(bytes(64)).decode("ascii"),
    )
    signature = private_key.sign(draft.signing_payload())
    return policy, replace(
        draft,
        signature_b64=base64.b64encode(signature).decode("ascii"),
    )


def test_real_source_builds_exact_four_row_review_account() -> None:
    occurrence, cue, account = _source_accounts()

    assert account.account_root == account.recompute_account_root()
    assert account.occurrence_account_root == occurrence.occurrence_account_root
    assert account.cue_account_root == cue.cue_account_root
    assert account.source_unit_id == occurrence.source_unit.source_unit_id()
    assert tuple(entry.surface for entry in account.entries) == (
        "3",
        "1995",
        "283/1995",
        "2",
    )
    assert tuple(entry.disposition for entry in account.entries) == (
        FiLabelDisposition.BENIGN,
        FiLabelDisposition.BENIGN,
        FiLabelDisposition.BENIGN,
        FiLabelDisposition.ACCEPTED,
    )
    accepted = account.entries[-1]
    assert accepted.target_work_id == "1995/283"
    assert accepted.target_address == (("section", "2"),)
    assert not account.authorizes_mutation
    assert not account.effect_execution_authorization
    assert not account.grants_execution_permit
    assert not account.proves_candidate_population_complete


def test_missing_attestation_stays_explicitly_incomplete() -> None:
    _, _, account = _source_accounts()
    result = verify_fi_draft_closed_label_attestation(account, None, None)

    assert (
        result.verification_status
        is FiLabelVerificationStatus.ATTESTATION_MISSING
    )
    assert result.reason_code == "fi_pilot_human_target_cue_attestation_missing"
    assert not result.signature_valid_under_supplied_policy
    assert not result.authorizes_mutation
    assert not result.effect_execution_authorization
    assert not result.grants_execution_permit
    assert not result.proves_candidate_population_complete


def test_real_account_reports_only_supplied_key_signature_validity() -> None:
    _, _, account = _source_accounts()
    policy, attestation = _signed(account)

    result = verify_fi_draft_closed_label_attestation(
        account,
        policy,
        attestation,
    )

    assert (
        result.verification_status
        is FiLabelVerificationStatus.SIGNATURE_VALID_UNDER_SUPPLIED_POLICY
    )
    assert (
        result.reason_code
        == "fi_pilot_label_signature_valid_under_supplied_policy"
    )
    assert result.signature_valid_under_supplied_policy
    assert result.account_root == account.account_root
    assert result.trust_policy_root == policy.policy_root
    assert result.attestation_id == attestation.attestation_id
    assert not result.authorizes_mutation
    assert not result.establishes_policy_admission
    assert not result.establishes_adjudicator_identity
    assert not result.establishes_trusted_human_closure
    assert result.requires_live_reverification_for_promotion


def test_signature_over_another_statement_is_rejected_before_crypto() -> None:
    _, _, account = _source_accounts()
    policy, attestation = _signed(account)
    changed = replace(attestation, statement="I reviewed something else.")

    result = verify_fi_draft_closed_label_attestation(account, policy, changed)

    assert (
        result.verification_status
        is FiLabelVerificationStatus.ATTESTATION_REJECTED
    )
    assert result.reason_code == "fi_pilot_label_attestation_binding_mismatch"


def test_open_human_verdict_cannot_close_the_account() -> None:
    _, _, account = _source_accounts()
    policy, attestation = _signed(
        account,
        verdict=FiLabelAttestationVerdict.LABEL_ACCOUNT_OPEN,
    )

    result = verify_fi_draft_closed_label_attestation(
        account,
        policy,
        attestation,
    )

    assert (
        result.verification_status
        is FiLabelVerificationStatus.ATTESTATION_REJECTED
    )
    assert result.reason_code == "fi_pilot_label_attestation_not_complete"


def test_signature_from_an_unadmitted_key_is_rejected() -> None:
    _, _, account = _source_accounts()
    policy, attestation = _signed(account)
    foreign_private = Ed25519PrivateKey.generate()
    foreign_public = foreign_private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    foreign_policy = FiLabelTrustPolicy(
        policy_id=policy.policy_id,
        profile_id=policy.profile_id,
        adjudicator_id=policy.adjudicator_id,
        public_key_b64=base64.b64encode(foreign_public).decode("ascii"),
    )
    rebound = replace(attestation, trust_policy_root=foreign_policy.policy_root)

    result = verify_fi_draft_closed_label_attestation(
        account,
        foreign_policy,
        rebound,
    )

    assert (
        result.verification_status
        is FiLabelVerificationStatus.ATTESTATION_REJECTED
    )
    assert result.reason_code == "fi_pilot_label_signature_invalid"


def test_stale_cached_account_root_is_rejected_by_live_rebuild() -> None:
    _, _, account = _source_accounts()
    object.__setattr__(account, "account_root", "sha256:" + "0" * 64)

    result = verify_fi_draft_closed_label_attestation(account, None, None)

    assert (
        result.verification_status
        is FiLabelVerificationStatus.ATTESTATION_REJECTED
    )
    assert result.reason_code == "fi_pilot_label_account_cached_root_stale"


def test_stale_cached_trust_policy_root_is_rejected_before_crypto() -> None:
    _, _, account = _source_accounts()
    policy, attestation = _signed(account)
    object.__setattr__(policy, "policy_root", "sha256:" + "0" * 64)

    result = verify_fi_draft_closed_label_attestation(
        account,
        policy,
        attestation,
    )

    assert (
        result.verification_status
        is FiLabelVerificationStatus.ATTESTATION_REJECTED
    )
    assert (
        result.reason_code
        == "fi_pilot_label_trust_policy_cached_root_stale"
    )


def test_stale_cached_attestation_id_is_rejected_before_crypto() -> None:
    _, _, account = _source_accounts()
    policy, attestation = _signed(account)
    object.__setattr__(attestation, "attestation_id", "sha256:" + "0" * 64)

    result = verify_fi_draft_closed_label_attestation(
        account,
        policy,
        attestation,
    )

    assert (
        result.verification_status
        is FiLabelVerificationStatus.ATTESTATION_REJECTED
    )
    assert result.reason_code == "fi_pilot_label_attestation_cached_root_stale"


def test_stale_policy_is_rejected_even_when_attestation_is_missing() -> None:
    _, _, account = _source_accounts()
    policy, _attestation = _signed(account)
    object.__setattr__(policy, "policy_root", "sha256:" + "0" * 64)

    result = verify_fi_draft_closed_label_attestation(account, policy, None)

    assert (
        result.verification_status
        is FiLabelVerificationStatus.ATTESTATION_REJECTED
    )
    assert (
        result.reason_code
        == "fi_pilot_label_trust_policy_cached_root_stale"
    )


def test_stale_attestation_is_rejected_even_when_policy_is_missing() -> None:
    _, _, account = _source_accounts()
    _policy, attestation = _signed(account)
    object.__setattr__(attestation, "attestation_id", "sha256:" + "0" * 64)

    result = verify_fi_draft_closed_label_attestation(
        account,
        None,
        attestation,
    )

    assert (
        result.verification_status
        is FiLabelVerificationStatus.ATTESTATION_REJECTED
    )
    assert result.reason_code == "fi_pilot_label_attestation_cached_root_stale"


def test_paired_target_tampering_cannot_construct_a_reviewable_account() -> None:
    _, _, account = _source_accounts()
    changed_entry = replace(
        account.entries[-1],
        target_work_id="wrong/work",
    )

    try:
        replace(
            account,
            target_work_id="wrong/work",
            target_work_href="/akn/evil/work",
            entries=(*account.entries[:-1], changed_entry),
        )
    except ValueError as exc:
        assert "pinned pilot bindings" in str(exc)
    else:
        raise AssertionError("paired target tampering unexpectedly constructed")


def test_rejection_carrier_is_inert() -> None:
    rejection = build_fi_2000_1021_closed_label_account(
        FiOccurrenceRejection(
            code="not-an-occurrence",
            source_ref="2000/1021",
            source_root="source-unavailable",
            message="wrong input",
            source_snippet="",
        ),
        FiCueAccountRejection(
            code="not-a-cue-account",
            source_ref="2000/1021",
            source_root="source-unavailable",
            message="wrong input",
            source_snippet="",
        ),
    )
    assert type(rejection) is FiClosedLabelAccountRejection
    assert not rejection.authorizes_mutation
    assert not rejection.effect_execution_authorization
    assert not rejection.proves_candidate_population_complete


def test_full_production_path_emits_account_and_missing_attestation_receipt() -> None:
    accounts: list = []
    verifications: list = []

    process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(
            draft_closed_label_accounts_out=accounts,
            draft_label_attestation_verifications_out=verifications,
        ),
    )

    assert len(accounts) == len(verifications) == 1
    assert type(accounts[0]) is FiClosedLabelAccount
    assert (
        verifications[0].verification_status
        is FiLabelVerificationStatus.ATTESTATION_MISSING
    )


def test_full_production_path_reports_only_supplied_key_signature_validity() -> None:
    _, _, account = _source_accounts()
    policy, attestation = _signed(account)
    accounts: list = []
    verifications: list = []

    process_muutoslaki(
        _request(
            draft_label_trust_policy=policy,
            draft_closed_label_attestation=attestation,
        ),
        ProcessAmendmentSinks(
            draft_closed_label_accounts_out=accounts,
            draft_label_attestation_verifications_out=verifications,
        ),
    )

    assert len(accounts) == len(verifications) == 1
    assert accounts[0].account_root == account.account_root
    assert (
        verifications[0].verification_status
        is FiLabelVerificationStatus.SIGNATURE_VALID_UNDER_SUPPLIED_POLICY
    )
    assert not verifications[0].authorizes_mutation
    assert not verifications[0].effect_execution_authorization
    assert not attestation.proves_candidate_population_complete
    assert not verifications[0].establishes_policy_admission
    assert not verifications[0].establishes_trusted_human_closure


def test_supplied_signature_cannot_change_or_leak_into_replay_state() -> None:
    _, _, account = _source_accounts()
    policy, attestation = _signed(account)

    without_attestation = process_muutoslaki(
        _request(),
        ProcessAmendmentSinks(),
    )
    with_attestation = process_muutoslaki(
        _request(
            draft_label_trust_policy=policy,
            draft_closed_label_attestation=attestation,
        ),
        ProcessAmendmentSinks(
            draft_label_attestation_verifications_out=[],
        ),
    )

    assert with_attestation.output.ir == without_attestation.output.ir
    rendered_state = repr(with_attestation.output.ir)
    assert policy.adjudicator_id not in rendered_state
    assert attestation.challenge not in rendered_state
    assert attestation.review_conditions not in rendered_state


def test_full_production_path_accounts_missing_source_for_both_new_sinks() -> None:
    accounts: list = []
    verifications: list = []

    phase = process_muutoslaki(
        _request(corpus=_pilot_source_proxy(staged_mode="missing")),
        ProcessAmendmentSinks(
            draft_closed_label_accounts_out=accounts,
            draft_label_attestation_verifications_out=verifications,
        ),
    )

    assert phase.output is not None
    assert len(accounts) == len(verifications) == 1
    assert type(accounts[0]) is FiClosedLabelAccountRejection
    assert type(verifications[0]) is FiClosedLabelAccountRejection
    assert accounts[0].code == "fi_pilot_closed_label_staged_source_missing"
    assert (
        verifications[0].code
        == "fi_pilot_label_attestation_staged_source_missing"
    )


def test_full_production_path_accounts_bad_source_witness_before_raise() -> None:
    accounts: list = []
    verifications: list = []

    with pytest.raises(ValueError, match="returned no content witness"):
        process_muutoslaki(
            _request(corpus=_pilot_source_proxy(staged_mode="no_witness")),
            ProcessAmendmentSinks(
                draft_closed_label_accounts_out=accounts,
                draft_label_attestation_verifications_out=verifications,
            ),
        )

    assert len(accounts) == len(verifications) == 1
    assert type(accounts[0]) is FiClosedLabelAccountRejection
    assert type(verifications[0]) is FiClosedLabelAccountRejection
    assert (
        accounts[0].code
        == "fi_pilot_closed_label_staged_source_verification_failed"
    )
    assert (
        verifications[0].code
        == "fi_pilot_label_attestation_staged_source_verification_failed"
    )


def test_non_pilot_amendment_cannot_emit_pilot_label_results() -> None:
    accounts: list = []
    verifications: list = []

    phase = process_muutoslaki(
        replace(_request(), amendment_id="synthetic/non-pilot"),
        ProcessAmendmentSinks(
            draft_closed_label_accounts_out=accounts,
            draft_label_attestation_verifications_out=verifications,
        ),
    )

    assert phase.output is not None
    assert len(accounts) == len(verifications) == 1
    assert type(accounts[0]) is FiClosedLabelAccountRejection
    assert type(verifications[0]) is FiClosedLabelAccountRejection
    assert accounts[0].code == "fi_pilot_closed_label_amendment_out_of_scope"
    assert (
        verifications[0].code
        == "fi_pilot_label_attestation_amendment_out_of_scope"
    )
