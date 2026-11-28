"""Official-corrigendum event/delta/account binding seam."""

from dataclasses import replace

from lawvm.substrate.official_correction import (
    OfficialCorrigendumBinding,
    OfficialCorrigendumBindingVerdict,
    check_official_corrigendum_binding,
)
from lawvm.substrate.source import LegalEffect, OfficialCorrigendumEvent
from lawvm.substrate.source_history import SourceCorrectionEvent, SourceRecomputeClass
from tests.test_source_history import _correction_vertical_fixture

_PROTOCOL_ID = "fi:official-corrigendum:v1"


def _official_vertical():
    account, policy, delta, _ = _correction_vertical_fixture()
    old_revision, new_revision = account.revisions
    event = OfficialCorrigendumEvent(
        source_record_id=account.records[0].source_record_id(),
        old_source_unit_id=old_revision.revision_id(),
        new_source_unit_id=new_revision.revision_id(),
        instrument_ref="FI-CORRIGENDUM-2026-01",
        correction_kind="text_fix",
        legal_effect=LegalEffect.RELATES_BACK,
    )
    record = account.corrections[0].from_existing(
        event,
        account_seq=4,
        source_record_id=account.records[0].source_record_id(),
        from_manifestation_id=account.manifestations[0].manifestation_id(),
        to_manifestation_id=account.manifestations[1].manifestation_id(),
        delta_account_id=delta.delta_account_id(),
        source_evidence_refs=("se:witness:official",),
        effect_from="2025-01-01",
    )
    correction_event = SourceCorrectionEvent.from_existing(
        event,
        account_seq=4,
        recorded_at="2026-01-02T00:04:00Z",
        source_record_id=record.source_record_id,
        from_manifestation_id=record.from_manifestation_id,
        to_manifestation_id=record.to_manifestation_id,
        delta_account_id=record.delta_account_id,
        source_evidence_refs=record.source_evidence_refs,
        effect_from=record.effect_from,
    )
    official_account = replace(
        account,
        corrections=(record,),
        events=tuple(
            correction_event if isinstance(item, SourceCorrectionEvent) else item
            for item in account.events
        ),
    )
    binding = OfficialCorrigendumBinding(
        correction_event_id=event.correction_event_id(),
        delta_account_id=delta.delta_account_id(),
        source_account_head=official_account.account_head().source_ledger_head,
        source_account_root=official_account.account_head().source_account_root,
        policy_id=policy.policy_id,
        protocol_id=_PROTOCOL_ID,
        proposition="official instrument binds one exact old/new source revision population",
        recorded_at="2026-01-03T00:00:00Z",
        source_evidence_refs=record.source_evidence_refs,
    )
    return official_account, policy, event, record, binding


def test_official_corrigendum_binding_closes_exact_population_and_effect() -> None:
    account, policy, event, record, binding = _official_vertical()

    assessment = check_official_corrigendum_binding(
        account,
        event,
        record,
        binding,
        expected_policy_id=policy.policy_id,
        expected_protocol_id=binding.protocol_id,
    )

    assert assessment.verdict is OfficialCorrigendumBindingVerdict.QUALIFIED
    assert assessment.qualified()
    assert assessment.old_revision_ids == (account.revisions[0].revision_id(),)
    assert assessment.new_revision_ids == (account.revisions[1].revision_id(),)
    assert assessment.affected_coordinate_ids == (account.coordinates[0].coordinate_id(),)
    assert assessment.instrument_ref == "FI-CORRIGENDUM-2026-01"
    assert assessment.legal_effect == LegalEffect.RELATES_BACK.value
    assert assessment.effect_from == "2025-01-01"
    assert assessment.recompute_class is SourceRecomputeClass.LEGAL_STATE
    assert not assessment.authorizes_mutation
    assert not assessment.replay_authorized


def test_official_corrigendum_binding_retains_stale_account_and_policy_residuals() -> None:
    account, policy, event, record, binding = _official_vertical()
    stale = replace(binding, source_account_head=binding.source_account_head - 1)

    assessment = check_official_corrigendum_binding(
        account,
        event,
        record,
        stale,
        expected_policy_id=policy.policy_id,
        expected_protocol_id="fi:official-corrigendum:other:v1",
    )

    codes = {item.code for item in assessment.residuals}
    assert assessment.verdict is OfficialCorrigendumBindingVerdict.BLOCKED
    assert not assessment.qualified()
    assert any("corrigendum_binding_account_head" in code.value for code in codes)
    assert any("corrigendum_binding_protocol" in code.value for code in codes)


def test_official_corrigendum_binding_does_not_accept_foreign_event_endpoints() -> None:
    account, policy, event, record, binding = _official_vertical()
    foreign = OfficialCorrigendumEvent(
        source_record_id=event.source_record_id,
        old_source_unit_id=account.revisions[0].revision_id(),
        new_source_unit_id=account.revisions[0].revision_id(),
        instrument_ref=event.instrument_ref,
        correction_kind=event.correction_kind,
        legal_effect=event.legal_effect,
    )

    assessment = check_official_corrigendum_binding(
        account,
        foreign,
        record,
        binding,
        expected_policy_id=policy.policy_id,
        expected_protocol_id=binding.protocol_id,
    )

    assert assessment.verdict is OfficialCorrigendumBindingVerdict.BLOCKED
    assert assessment.old_revision_ids == (account.revisions[0].revision_id(),)
    assert any(
        item.code.value.endswith("binding_event_mismatch")
        for item in assessment.residuals
    )
    assert any(
        item.code.value.endswith("binding_population_mismatch")
        for item in assessment.residuals
    )
