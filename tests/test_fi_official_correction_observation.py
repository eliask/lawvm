from __future__ import annotations

from dataclasses import replace
import json

from lawvm.finland.fi_source_corrections import (
    FI_SM2_NOT_COMPUTED,
    FiSM2IssueCode,
    FiSM2ManifestationRole,
    FiSM2ObservationStatus,
    FiSM2TlsObservation,
    check_fi_sm2_official_correction_observation,
    fi_sm2_sdk_100_2013_observation,
)


def test_sm2_fixed_official_vertical_is_qualified_and_non_authorizing() -> None:
    observation = fi_sm2_sdk_100_2013_observation()
    checked = check_fi_sm2_official_correction_observation(observation)

    assert checked.observation_status is FiSM2ObservationStatus.QUALIFIED
    assert checked.valid
    assert observation.valid
    assert len(observation.manifestations) == 3
    assert len(observation.events) == 3
    assert observation.relation.relation_kind == "official_correction_notice"
    assert observation.relation.legal_effect == FI_SM2_NOT_COMPUTED
    assert observation.relation.currentness == FI_SM2_NOT_COMPUTED
    assert observation.authorizes_mutation is False
    assert observation.replay_authorized is False
    assert observation.relation.notice_root.startswith("sha256:")


def test_sm2_permutation_is_canonical_but_manifestation_ids_are_independent() -> None:
    observation = fi_sm2_sdk_100_2013_observation()
    permuted = replace(
        observation,
        manifestations=tuple(reversed(observation.manifestations)),
        events=tuple(reversed(observation.events)),
        root="",
    )

    assert permuted.root == observation.root
    assert tuple(item.manifestation_id for item in permuted.manifestations) == tuple(
        item.manifestation_id for item in observation.manifestations
    )


def test_sm2_same_bytes_new_headers_keep_manifestation_identity_but_change_account_root() -> None:
    observation = fi_sm2_sdk_100_2013_observation()
    original = next(
        item
        for item in observation.manifestations
        if item.role is FiSM2ManifestationRole.ORIGINAL_STATUTORY_SURFACE
    )
    changed = replace(
        original,
        response=replace(original.response, etag="new-observation-etag"),
    )
    altered = replace(
        observation,
        manifestations=tuple(changed if item is original else item for item in observation.manifestations),
        root="",
    )

    assert altered.valid
    assert changed.manifestation_id == original.manifestation_id
    assert altered.root != observation.root


def test_sm2_changed_bytes_without_relation_update_is_blocked() -> None:
    observation = fi_sm2_sdk_100_2013_observation()
    corrected = next(
        item
        for item in observation.manifestations
        if item.role is FiSM2ManifestationRole.CORRECTED_KEEPER_SURFACE
    )
    changed_manifestation = replace(
        corrected.manifestation,
        raw_witness_hash="sha256:" + "0" * 64,
    )
    changed = replace(corrected, manifestation=changed_manifestation)
    altered = replace(
        observation,
        manifestations=tuple(changed if item is corrected else item for item in observation.manifestations),
        root="",
    )
    checked = check_fi_sm2_official_correction_observation(altered)

    assert checked.observation_status is FiSM2ObservationStatus.BLOCKED
    assert FiSM2IssueCode.RELATION_ENDPOINT in {item.code for item in checked.issues}


def test_sm2_fixed_profile_rejects_coherent_foreign_source_record_hint() -> None:
    observation = fi_sm2_sdk_100_2013_observation()
    foreign_record = replace(
        observation.source_record,
        work_id_hint="fi:statute:other/1",
    )
    foreign_account = replace(observation.source_account, records=(foreign_record,))
    foreign = replace(
        observation,
        source_record=foreign_record,
        source_account=foreign_account,
        root="",
    )

    checked = check_fi_sm2_official_correction_observation(foreign)

    assert checked.observation_status is FiSM2ObservationStatus.BLOCKED
    assert FiSM2IssueCode.PROFILE_BINDING in {item.code for item in checked.issues}


def test_sm2_fixed_profile_rejects_foreign_manifestation_metadata() -> None:
    observation = fi_sm2_sdk_100_2013_observation()
    original = next(
        item
        for item in observation.manifestations
        if item.role is FiSM2ManifestationRole.ORIGINAL_STATUTORY_SURFACE
    )
    foreign = replace(original, expression_id="fi:expression:foreign")
    altered = replace(
        observation,
        manifestations=tuple(
            foreign if item is original else item for item in observation.manifestations
        ),
        root="",
    )

    checked = check_fi_sm2_official_correction_observation(altered)

    assert checked.observation_status is FiSM2ObservationStatus.BLOCKED
    assert FiSM2IssueCode.PROFILE_BINDING in {item.code for item in checked.issues}


def test_sm2_redirect_is_retained_and_domain_mismatch_is_blocked() -> None:
    observation = fi_sm2_sdk_100_2013_observation()
    original = next(
        item
        for item in observation.manifestations
        if item.role is FiSM2ManifestationRole.ORIGINAL_STATUTORY_SURFACE
    )
    redirected = replace(
        original,
        requested_locator="https://www.finlex.fi/redirected/sdk-100-2013",
        response=replace(
            original.response,
            redirects=("https://www.finlex.fi/redirected/sdk-100-2013",),
        ),
    )
    redirected_observation = replace(
        observation,
        manifestations=tuple(
            redirected if item is original else item for item in observation.manifestations
        ),
        root="",
    )
    assert check_fi_sm2_official_correction_observation(redirected_observation).valid

    foreign = replace(
        redirected,
        requested_locator="https://example.invalid/sdk-100-2013",
    )
    foreign_observation = replace(
        observation,
        manifestations=tuple(
            foreign if item is original else item for item in observation.manifestations
        ),
        root="",
    )
    checked = check_fi_sm2_official_correction_observation(foreign_observation)
    assert checked.observation_status is FiSM2ObservationStatus.BLOCKED
    assert FiSM2IssueCode.LOCATOR_DOMAIN in {item.code for item in checked.issues}


def test_sm2_unavailable_response_and_conflicting_relation_remain_typed() -> None:
    observation = fi_sm2_sdk_100_2013_observation()
    notice = next(
        item
        for item in observation.manifestations
        if item.role is FiSM2ManifestationRole.OFFICIAL_CORRECTION_NOTICE
    )
    unavailable = replace(
        notice,
        response=replace(notice.response, status_code=503),
    )
    unavailable_observation = replace(
        observation,
        manifestations=tuple(
            unavailable if item is notice else item for item in observation.manifestations
        ),
        root="",
    )
    unavailable_check = check_fi_sm2_official_correction_observation(unavailable_observation)
    assert FiSM2IssueCode.RESPONSE_STATUS in {item.code for item in unavailable_check.issues}

    conflicting = replace(
        observation.relation,
        before_marker="(99/2013)",
        notice_root="",
    )
    conflicting_observation = replace(observation, relation=conflicting, root="")
    conflicting_check = check_fi_sm2_official_correction_observation(conflicting_observation)
    assert conflicting_check.observation_status is FiSM2ObservationStatus.BLOCKED
    assert FiSM2IssueCode.RELATION_MARKER in {
        item.code for item in conflicting_check.issues
    }


def test_sm2_missing_headers_and_tls_are_explicit_not_inferred() -> None:
    observation = fi_sm2_sdk_100_2013_observation()
    corrected = next(
        item
        for item in observation.manifestations
        if item.role is FiSM2ManifestationRole.CORRECTED_KEEPER_SURFACE
    )
    assert corrected.response.etag is None
    assert corrected.response.last_modified is None
    assert corrected.response.strict_transport_security_observed is True
    assert corrected.response.strict_transport_security is None
    assert corrected.response.tls.tls_status == "not_captured"
    assert observation.valid

    try:
        FiSM2TlsObservation(
            tls_status="captured",
            detail="certificate capture omitted",
        )
    except ValueError as exc:
        assert "certificate" in str(exc)
    else:  # pragma: no cover - constructor must fail closed
        raise AssertionError("captured TLS without a certificate must be rejected")


def test_sm2_canonical_projection_is_json_round_trippable_and_replay_neutral() -> None:
    observation = fi_sm2_sdk_100_2013_observation()
    encoded = json.dumps(
        observation.to_canonical_dict(),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    decoded = json.loads(encoded)

    assert decoded["root"] == observation.root
    assert decoded["relation"]["notice_root"] == observation.relation.notice_root
    assert decoded["authorizes_mutation"] is False
    assert decoded["replay_authorized"] is False
    assert decoded["relation"]["legal_effect"] == FI_SM2_NOT_COMPUTED
