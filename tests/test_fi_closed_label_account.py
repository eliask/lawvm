"""D2 closed-label-account carrier pins (evidence-only, off-waist).

Pins the ChatGPT-Pro-adjudicated rework (Pro #1-#7,
): content-addressed
account with attestation separated out, source_unit_id binding, per-entry
span closure, target-work resolution, label/payload separation, and the
human-facing vs machine-facing status vocabularies staying distinct types.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from lawvm.finland.closed_label_account import (
    ENGINE_HUMAN_SOURCE_ADJUDICATION_V1,
    ClosedLabelAccount,
    ClosedLabelAccountAttestation,
    LabelAccountHumanFacingStatus,
    LabelDisposition,
    SourceLocatorKind,
    TargetWorkResolution,
    TargetWorkResolutionStatus,
    ClosedLabelEntry,
)

_SCOPE = "fi:act:283/1995:johtolause-1"
_SRC_ROOT = "sha256:" + "55" * 32
_JOHTOLAUSE_HASH = "sha256:" + "44" * 32
_QUOTE_HASH = "sha256:" + "66" * 32
_WORK_ID = "fi:act:283/1995"


def _twr(**kwargs: Any) -> TargetWorkResolution:
    defaults: dict[str, Any] = dict(
        surface="asetuksen (283/1995)",
        resolved_work_id=_WORK_ID,
        resolution_basis="explicit_statute_number_and_title",
        status=TargetWorkResolutionStatus.DETERMINISTIC_EXACT,
    )
    defaults.update(kwargs)
    return TargetWorkResolution(**defaults)


def _entry(**kwargs: Any) -> ClosedLabelEntry:
    defaults: dict[str, Any] = dict(
        label_token="2 §",
        reading="section 2 of asetus 283/1995",
        disposition=LabelDisposition.ACCEPTED,
        reason="explicit node-replace target",
        source_span=(10, 13),
        qualified_target_label=f"{_WORK_ID}/section:2",
    )
    defaults.update(kwargs)
    return ClosedLabelEntry(**defaults)


def _account(*, entries: tuple[ClosedLabelEntry, ...] | None = None, **kwargs: Any) -> ClosedLabelAccount:
    defaults: dict[str, Any] = dict(
        engine=ENGINE_HUMAN_SOURCE_ADJUDICATION_V1,
        source_scope_id=_SCOPE,
        source_root=_SRC_ROOT,
        johtolause_source_hash=_JOHTOLAUSE_HASH,
        source_locator_kind=SourceLocatorKind.XML_STRUCTURAL_LOCATOR,
        johtolause_source_locator="/law/article[3]/para[1]",
        johtolause_extraction_profile="lawvm.fi.get_johtolause.v1",
        johtolause_raw_span=None,
        johtolause_quote_hash=_QUOTE_HASH,
        target_work_resolution=_twr(),
    )
    defaults.update(kwargs)
    return ClosedLabelAccount(entries=entries if entries is not None else (_entry(),), **defaults)


def _attestation(account: ClosedLabelAccount, **kwargs: Any) -> ClosedLabelAccountAttestation:
    defaults: dict[str, Any] = dict(
        account_id=account.account_id,
        adjudicator_id="human:elias",
        verdict=LabelAccountHumanFacingStatus.LABEL_COMPLETE_HUMAN_ATTESTED,
        attested_at="2026-07-17T00:00:00Z",
        statement="reviewed full clause; one target label, section 2",
    )
    defaults.update(kwargs)
    return ClosedLabelAccountAttestation(**defaults)


# --------------------------------------------------------------- happy path


def test_account_builds_and_ids_recompute() -> None:
    account = _account()
    assert account.account_id.startswith("sha256:")
    assert account.recompute_id() == account.account_id
    assert account.source_unit_id.startswith("sha256:")


def test_accepted_entries_property() -> None:
    account = _account()
    assert len(account.accepted_entries) == 1
    assert account.accepted_entries[0].disposition is LabelDisposition.ACCEPTED


def test_evidence_only_flags() -> None:
    account = _account()
    assert ClosedLabelAccount.authorizes_mutation is False
    assert ClosedLabelAccount.grants_execution_permit is False
    assert account.authorizes_mutation is False


def test_engine_is_frozen_string() -> None:
    assert ENGINE_HUMAN_SOURCE_ADJUDICATION_V1 == "engine:human_source_adjudication_v1"


# --------------------------------------------------------------- account_id content-addressing


def test_account_id_changes_when_any_field_changes() -> None:
    baseline = _account()
    variants = [
        _account(source_scope_id="fi:act:283/1995:johtolause-2"),
        _account(source_root="sha256:" + "77" * 32),
        _account(johtolause_source_hash="sha256:" + "88" * 32),
        _account(johtolause_source_locator="/law/article[9]/para[1]"),
        _account(johtolause_extraction_profile="lawvm.fi.get_johtolause.v2"),
        _account(johtolause_quote_hash="sha256:" + "99" * 32),
        _account(entries=(_entry(reason="a different reason"),)),
        _account(target_work_resolution=_twr(resolved_work_id="fi:act:283/1995", surface="different surface")),
    ]
    ids = {baseline.account_id, *[v.account_id for v in variants]}
    assert len(ids) == len(variants) + 1, "every varied field must change account_id"


def test_source_unit_id_excludes_raw_span_and_attestation() -> None:
    # Two accounts differing ONLY in johtolause_raw_span (None vs a real span)
    # still get the SAME source_unit_id (Pro #1: source_unit_id derives only
    # from source_root/locator/extraction_profile/quote_hash), but a DIFFERENT
    # account_id (raw_span IS part of the account's own identity body).
    a = _account(johtolause_raw_span=None)
    b = _account(johtolause_raw_span=(5, 9))
    assert a.source_unit_id == b.source_unit_id
    assert a.account_id != b.account_id


def test_entry_ordering_does_not_change_account_id() -> None:
    e1 = _entry(source_span=(10, 13), qualified_target_label=f"{_WORK_ID}/section:2")
    e2 = _entry(
        label_token="3 §",
        reading="section 3",
        source_span=(20, 23),
        qualified_target_label=f"{_WORK_ID}/section:3",
    )
    forward = _account(entries=(e1, e2))
    backward = _account(entries=(e2, e1))
    assert forward.account_id == backward.account_id


# --------------------------------------------------------------- span closure


def test_duplicate_span_is_rejected() -> None:
    e1 = _entry()
    e2 = dataclasses.replace(e1, reason="a duplicate occurrence at the same span")
    with pytest.raises(ValueError, match="duplicates source_span"):
        _account(entries=(e1, e2))


def test_entries_must_be_nonempty() -> None:
    with pytest.raises(ValueError, match="entries must not be empty"):
        _account(entries=())


def test_at_least_one_accepted_entry_required() -> None:
    rejected_only = _entry(
        disposition=LabelDisposition.REJECTED, qualified_target_label="", reason="not the target"
    )
    with pytest.raises(ValueError, match="at least one ACCEPTED"):
        _account(entries=(rejected_only,))


def test_negative_span_rejected() -> None:
    with pytest.raises(ValueError, match="0 <= start <= end"):
        _entry(source_span=(-1, 3))


def test_inverted_span_rejected() -> None:
    with pytest.raises(ValueError, match="0 <= start <= end"):
        _entry(source_span=(9, 3))


# --------------------------------------------------------------- target-work resolution / label-vs-payload


def test_accepted_entry_bare_label_rejected() -> None:
    with pytest.raises(ValueError, match="qualified_target_label must start with"):
        _account(entries=(_entry(qualified_target_label="section 2"),))


def test_accepted_entry_requires_nonempty_qualified_label() -> None:
    with pytest.raises(ValueError, match="non-empty for an ACCEPTED entry"):
        _entry(qualified_target_label="")


def test_non_accepted_entry_forbids_qualified_label() -> None:
    with pytest.raises(ValueError, match="must be empty for a non-ACCEPTED entry"):
        _entry(disposition=LabelDisposition.BENIGN, qualified_target_label=f"{_WORK_ID}/section:2")


def test_qualified_label_is_scoped_to_resolved_work_id() -> None:
    account = _account()
    accepted = account.accepted_entries[0]
    assert accepted.qualified_target_label == f"{_WORK_ID}/section:2"
    assert accepted.qualified_target_label.startswith(account.target_work_resolution.resolved_work_id + "/")


# --------------------------------------------------------------- fail-closed typed rejections


def test_wrong_engine_rejected() -> None:
    with pytest.raises(ValueError, match="engine must be exactly"):
        _account(engine="engine:some_other_thing")


def test_non_hash_source_root_rejected() -> None:
    with pytest.raises(ValueError, match="content hash"):
        _account(source_root="not-a-hash")


def test_untyped_source_locator_kind_rejected() -> None:
    with pytest.raises(TypeError, match="SourceLocatorKind"):
        _account(source_locator_kind="xml_structural_locator")  # str, not the enum


def test_entries_wrong_type_rejected() -> None:
    with pytest.raises(TypeError, match="exact tuple"):
        _account(entries=[_entry()])  # ty: ignore[invalid-argument-type]


def test_entries_element_wrong_type_rejected() -> None:
    with pytest.raises(TypeError, match="exact ClosedLabelEntry"):
        _account(entries=(object(),))  # ty: ignore[invalid-argument-type]


def test_target_work_resolution_wrong_type_rejected() -> None:
    with pytest.raises(TypeError, match="TargetWorkResolution"):
        _account(target_work_resolution="fi:act:283/1995")


def test_disposition_must_be_exact_enum_member() -> None:
    with pytest.raises(TypeError, match="LabelDisposition"):
        _entry(disposition="accepted")  # a plain str is not the enum


# --------------------------------------------------------------- attestation binding (Pro #7)


def test_attestation_id_recomputes() -> None:
    account = _account()
    attestation = _attestation(account)
    assert attestation.attestation_id.startswith("sha256:")
    assert attestation.recompute_id() == attestation.attestation_id


def test_attestation_binds_matching_account() -> None:
    account = _account()
    attestation = _attestation(account)
    assert attestation.binds(account) is True


def test_attestation_does_not_bind_a_content_changed_account() -> None:
    account = _account()
    attestation = _attestation(account)
    mutated = _account(entries=(_entry(reason="a tampered/reworded reason"),))
    assert mutated.account_id != account.account_id
    assert attestation.binds(mutated) is False


def test_attestation_does_not_bind_non_account_object() -> None:
    account = _account()
    attestation = _attestation(account)
    assert attestation.binds(object()) is False
    assert attestation.binds(None) is False


def test_attestation_account_id_must_be_content_hash() -> None:
    with pytest.raises(ValueError, match="content hash"):
        ClosedLabelAccountAttestation(
            account_id="not-a-hash",
            adjudicator_id="human:elias",
            verdict=LabelAccountHumanFacingStatus.LABEL_COMPLETE_HUMAN_ATTESTED,
            attested_at="2026-07-17T00:00:00Z",
            statement="x",
        )


def test_attestation_adjudicator_id_required() -> None:
    account = _account()
    with pytest.raises(ValueError, match="non-empty"):
        _attestation(account, adjudicator_id="")


def test_attestation_verdict_must_be_exact_enum() -> None:
    account = _account()
    with pytest.raises(TypeError, match="LabelAccountHumanFacingStatus"):
        _attestation(account, verdict="label_complete_human_attested")


def test_attestation_open_verdict_is_a_distinct_admissible_value() -> None:
    # An in-progress attestation (not yet a completeness verdict) is a
    # perfectly well-formed carrier -- it just never satisfies the D2
    # consumer's completeness conjunct (see test_fi_candidate_population_consumer).
    account = _account()
    open_attestation = _attestation(account, verdict=LabelAccountHumanFacingStatus.LABEL_ACCOUNT_OPEN)
    assert open_attestation.verdict is LabelAccountHumanFacingStatus.LABEL_ACCOUNT_OPEN
    assert open_attestation.binds(account) is True  # binding is about identity, not verdict


def test_attestation_evidence_only_flags() -> None:
    assert ClosedLabelAccountAttestation.authorizes_mutation is False
    assert ClosedLabelAccountAttestation.grants_execution_permit is False


def test_human_facing_status_is_distinct_type_from_machine_status() -> None:
    # Pro naming note: the human-facing vocabulary must never be the same
    # enum type as the machine-facing FiCandidatePopulationProofStatus.
    from lawvm.finland.relative_candidate_reconcile import FiCandidatePopulationProofStatus

    assert LabelAccountHumanFacingStatus is not FiCandidatePopulationProofStatus
    assert "COMPLETE_RECOMPUTED" not in LabelAccountHumanFacingStatus.__members__
    assert "LABEL_COMPLETE_HUMAN_ATTESTED" not in FiCandidatePopulationProofStatus.__members__
