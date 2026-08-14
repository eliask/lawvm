"""D3 (#211/#219): author-owned oracle_suspect claim (feed-vs-consolidation).

The oracle-defect lane (mirrors the EE / NO ``oracle_suspect`` discipline). An
authored claim types specific oracle-only eIds as a publisher self-contradiction:
the official effects feed marks a provision repealed + Applied with a real
commenced date, replay applied it, yet the same publisher's consolidation
retains it live and unannotated (e.g. ukpga/1949/97 s.80(5)/(6) repealed by
uksi/2005/1082 but retained live in the oracle).

The validator binds the claim to REALITY and never infers: a compiled REPEAL op
must target each eId, the bound feed effect must be an applied repeal, and the
oracle must retain each eId live. Any failing leg rejects the whole claim.
"""
from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.mutation_events import MutationEvent
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.write_receipt import DivergenceKind, WriteReceipt
from lawvm.tools import uk_bench
from lawvm.tools.uk_structural_comparison_v2 import (
    UKComparisonDisposition,
    UKComparisonNodeKey,
    UKComparisonRow,
    snapshot_from_ir,
)
from lawvm.uk_legislation.effect_feed_account import (
    UKEffectFeedAccountHead,
    build_effect_feed_account,
)
from lawvm.uk_legislation.oracle_suspect_claim import (
    CLAIM_REJECTED_FEED_NOT_APPLIED_RULE_ID,
    CLAIM_REJECTED_NO_REPEAL_OP_RULE_ID,
    CLAIM_REJECTED_ORACLE_ABSENT_RULE_ID,
    CLAIM_REJECTED_SCHEMA_RULE_ID,
    CLAIM_VALIDATED_RULE_ID,
    ORACLE_SUSPECT_CLAIM_KIND,
    ORACLE_SUSPECT_CLAIM_STORE_RESIDUAL_RULE_ID,
    ORACLE_SUSPECT_LEGACY_PROFILE_REFUSED_RULE_ID,
    ORACLE_SUSPECT_PROOF_REJECTED_RULE_ID,
    ORACLE_SUSPECT_PROOF_VALIDATED_RULE_ID,
    OracleKeeperStatusWitness,
    OracleSuspectClaim,
    OracleSuspectProofClaim,
    claim_from_dict,
    validate_oracle_suspect_claim,
    validate_oracle_suspect_proof,
    validated_oracle_suspect_eids,
    UKKeeperAnnotationStatus,
    UKKeeperEffectStatus,
)
from lawvm.uk_legislation.state_coordinate import (
    UKCheckpointCommensurability,
    UKCheckpointCommensurabilityStatus,
)
_SID = "ukpga/1949/97"
_EFFECT = "key-2f041c004682bd263f12bd03ab983845"


def _claim(
    *,
    claim_id: str = "os-1949-97-s80-5-6",
    claim_kind: str = ORACLE_SUSPECT_CLAIM_KIND,
    statute_id: str = _SID,
    effect_id: str = _EFFECT,
    suspect_eids: tuple[str, ...] = ("section-80-5", "section-80-6"),
    affected_target: str = "s. 80(5)(6)",
) -> OracleSuspectClaim:
    return OracleSuspectClaim(
        claim_id=claim_id,
        claim_kind=claim_kind,
        statute_id=statute_id,
        effect_id=effect_id,
        suspect_eids=suspect_eids,
        affected_target=affected_target,
    )


def _validate(
    claim: OracleSuspectClaim,
    *,
    repeal_targets=("section-80-5", "section-80-6"),
    applied=(_EFFECT,),
    oracle=("section-80-5", "section-80-6", "section-1"),
):
    return validate_oracle_suspect_claim(
        claim,
        statute_id=_SID,
        repeal_op_target_eids=repeal_targets,
        repeal_effect_ids_applied=applied,
        oracle_eids=oracle,
    )


def test_validates_real_feed_repeal_oracle_retained_contradiction() -> None:
    v = _validate(_claim())
    assert v.validated is True
    assert v.rule_id == CLAIM_VALIDATED_RULE_ID
    assert set(v.suspect_eids) == {"section-80-5", "section-80-6"}


def test_rejects_when_no_repeal_op_targets_eid() -> None:
    """Replay did not apply the repeal → no contradiction to type."""
    v = _validate(_claim(), repeal_targets=("section-1",))
    assert v.validated is False
    assert v.rule_id == CLAIM_REJECTED_NO_REPEAL_OP_RULE_ID


def test_rejects_when_feed_effect_not_applied() -> None:
    v = _validate(_claim(), applied=("key-other",))
    assert v.validated is False
    assert v.rule_id == CLAIM_REJECTED_FEED_NOT_APPLIED_RULE_ID


def test_rejects_when_oracle_does_not_retain_eid() -> None:
    """No publisher self-contradiction if the oracle already dropped the eId."""
    v = _validate(_claim(), oracle=("section-1",))
    assert v.validated is False
    assert v.rule_id == CLAIM_REJECTED_ORACLE_ABSENT_RULE_ID


def test_rejects_malformed_schema() -> None:
    v = _validate(_claim(suspect_eids=()))
    assert v.validated is False
    assert v.rule_id == CLAIM_REJECTED_SCHEMA_RULE_ID


def test_oracle_claim_carriers_reject_untyped_semantic_fields() -> None:
    with pytest.raises(TypeError, match="suspect_eids must be a tuple"):
        OracleSuspectClaim(
            claim_id="claim",
            claim_kind=ORACLE_SUSPECT_CLAIM_KIND,
            statute_id=_SID,
            effect_id=_EFFECT,
            suspect_eids=cast(Any, ["section-1"]),
        )
    with pytest.raises(TypeError, match="source_ref must be text"):
        OracleKeeperStatusWitness(
            source_ref=cast(Any, 1),
            annotation_status=UKKeeperAnnotationStatus.LIVE_UNANNOTATED,
            effect_status=UKKeeperEffectStatus.REPEAL_NOT_MARKED,
        )


def test_rejects_wrong_statute() -> None:
    v = validate_oracle_suspect_claim(
        _claim(statute_id="ukpga/2000/8"),
        statute_id=_SID,
        repeal_op_target_eids=("section-80-5", "section-80-6"),
        repeal_effect_ids_applied=(_EFFECT,),
        oracle_eids=("section-80-5", "section-80-6"),
    )
    assert v.validated is False
    assert v.rule_id == CLAIM_REJECTED_SCHEMA_RULE_ID


def test_partial_repeal_coverage_rejects_whole_claim() -> None:
    """No partial credit: one eId without a repeal op fails the whole claim."""
    v = _validate(_claim(), repeal_targets=("section-80-5",))
    assert v.validated is False
    assert v.rule_id == CLAIM_REJECTED_NO_REPEAL_OP_RULE_ID


def test_eid_normalization_is_case_and_separator_insensitive() -> None:
    """Claims are authored in compare-eid form; the normalizer only lowercases
    and collapses separators (it does not parse address syntax)."""
    v = _validate(
        _claim(suspect_eids=("Section-80-5", "section_80_6")),
    )
    assert v.validated is True
    assert set(v.suspect_eids) == {"section-80-5", "section-80-6"}


def test_validated_union_and_audit_records() -> None:
    out: list[dict] = []
    eids = validated_oracle_suspect_eids(
        [_claim(), _claim(claim_id="os-2", suspect_eids=("section-1",))],
        statute_id=_SID,
        repeal_op_target_eids=("section-80-5", "section-80-6"),
        repeal_effect_ids_applied=(_EFFECT,),
        oracle_eids=("section-80-5", "section-80-6", "section-1"),
        validations_out=out,
    )
    # first claim validates; second (section-1 has no repeal op) rejects
    assert eids == {"section-80-5", "section-80-6"}
    assert len(out) == 2
    assert [r["validated"] for r in out] == [True, False]


def test_claim_from_dict_round_trip() -> None:
    row = _claim().to_dict()
    claim = claim_from_dict(row)
    assert claim.claim_kind == ORACLE_SUSPECT_CLAIM_KIND
    assert claim.suspect_eids == ("section-80-5", "section-80-6")
    assert claim.effect_id == _EFFECT


@pytest.mark.parametrize(
    "raw_eids",
    [
        "section-80-5",
        {"eid": "section-80-5"},
        ["section-80-5", 6],
        ["section-80-5", True],
        ["section-80-5", "  "],
    ],
)
def test_claim_from_dict_rejects_coercive_eid_carriers(raw_eids: object) -> None:
    row = _claim().to_dict()
    row["suspect_eids"] = raw_eids
    with pytest.raises((TypeError, ValueError), match="suspect_eids"):
        claim_from_dict(row)


def _resolver_op(*, section: str, subsection: str) -> SimpleNamespace:
    return SimpleNamespace(
        action=StructuralAction.REPEAL,
        target=LegalAddress(
            path=(("section", section), ("subsection", subsection))
        ),
    )


def _resolver_effect() -> SimpleNamespace:
    return SimpleNamespace(
        effect_id=_EFFECT,
        applied=True,
        effect_type="repealed",
    )


def test_resolver_retains_malformed_row_and_valid_neighbour(
    tmp_path, monkeypatch
) -> None:
    """The production compare loader accounts for one bad row without losing a valid claim."""
    monkeypatch.setattr(uk_bench, "_ORACLE_SUSPECT_CLAIMS_DIR", tmp_path)
    path = tmp_path / "ukpga__1949__97.json"
    valid = _claim().to_dict()
    malformed = _claim(claim_id="os-malformed").to_dict()
    malformed["suspect_eids"] = ["section-80-5", 6]
    path.write_text(json.dumps({"claims": [malformed, valid]}), encoding="utf-8")

    diagnostics: list[dict] = []
    eids = uk_bench._resolve_oracle_suspect_eids(
        _SID,
        [_resolver_op(section="80", subsection="5"), _resolver_op(section="80", subsection="6")],
        [_resolver_effect()],
        ("section-80-5", "section-80-6"),
        validations_out=diagnostics,
    )

    assert eids == {"section-80-5", "section-80-6"}
    residuals = [
        row
        for row in diagnostics
        if row.get("rule_id") == ORACLE_SUSPECT_CLAIM_STORE_RESIDUAL_RULE_ID
    ]
    assert len(residuals) == 1
    assert residuals[0]["reason_code"] == (
        "uk_oracle_suspect_claim_store_deserialization_error"
    )
    assert residuals[0]["row_index"] == 0
    legacy_profile = [
        row
        for row in diagnostics
        if row.get("rule_id") == ORACLE_SUSPECT_LEGACY_PROFILE_REFUSED_RULE_ID
    ]
    assert len(legacy_profile) == 1
    assert legacy_profile[0]["profile"] == "legacy_bare_eid_comparison_only"
    assert legacy_profile[0]["proof_promotion"] == "refused"
    assert legacy_profile[0]["replay_authorized"] is False
    assert any(row.get("rule_id") == CLAIM_VALIDATED_RULE_ID for row in diagnostics)


@pytest.mark.parametrize(
    ("raw_text", "reason_code"),
    [
        ("{not-json", "uk_oracle_suspect_claim_store_json_decode"),
        ("[1, 2]", "uk_oracle_suspect_claim_store_root_not_object"),
        ('{"statute_id": "ukpga/1949/97"}', "uk_oracle_suspect_claim_store_claims_field_missing"),
        (
            '{"claims": "not-a-list"}',
            "uk_oracle_suspect_claim_store_claims_field_not_list",
        ),
    ],
)
def test_resolver_retains_malformed_store_shapes(
    tmp_path, monkeypatch, raw_text: str, reason_code: str
) -> None:
    monkeypatch.setattr(uk_bench, "_ORACLE_SUSPECT_CLAIMS_DIR", tmp_path)
    path = tmp_path / "ukpga__1949__97.json"
    path.write_text(raw_text, encoding="utf-8")
    diagnostics: list[dict] = []

    assert (
        uk_bench._resolve_oracle_suspect_eids(
            _SID,
            (),
            (),
            (),
            validations_out=diagnostics,
        )
        == set()
    )
    assert len(diagnostics) == 1
    assert diagnostics[0]["rule_id"] == ORACLE_SUSPECT_CLAIM_STORE_RESIDUAL_RULE_ID
    assert diagnostics[0]["reason_code"] == reason_code


def test_no_claim_is_empty_union() -> None:
    assert validated_oracle_suspect_eids(
        [],
        statute_id=_SID,
        repeal_op_target_eids=(),
        repeal_effect_ids_applied=(),
        oracle_eids=(),
    ) == set()


def _proof_fixture(*, applied: bool = True) -> tuple[
    OracleSuspectProofClaim,
    UKComparisonRow,
    UKEffectFeedAccountHead,
    tuple[WriteReceipt, ...],
    tuple[ObservedWriteAudit, ...],
    tuple[MutationEvent, ...],
]:
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="live"),),
    )
    statute = IRStatute(statute_id=_SID, title="Fixture", body=body)
    snapshot = snapshot_from_ir(statute)
    key = UKComparisonNodeKey(
        statute_id=_SID,
        address=LegalAddress(path=(("section", "1"),), root="body"),
    )
    node = next(surface for surface in snapshot.nodes if surface.key == key)
    row = UKComparisonRow(
        key=key,
        disposition=UKComparisonDisposition.ONLY_ORACLE,
        replay=None,
        oracle=node,
    )
    applied_text = "true" if applied else "false"
    feed = (
        '<feed xmlns="http://www.w3.org/2005/Atom" '
        'xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation" '
        'xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">'
        '<leg:totalPages>1</leg:totalPages>'
        f'<entry><ukm:Effect EffectId="effect-1" Type="repealed" Applied="{applied_text}"/>'
        "</entry></feed>"
    ).encode()
    account = build_effect_feed_account(
        _SID, (("https://example.test/data.feed", feed),)
    )
    occurrence = account.occurrences[0]
    claim = OracleSuspectProofClaim(
        claim_id="proof-1",
        statute_id=_SID,
        subject=key,
        effect_id=occurrence.effect_id,
        source_occurrence_id=occurrence.occurrence_id,
        source_account_root=account.account_root,
        source_manifestation_digest="a" * 64,
        coordinate_digest="c" * 64,
        keeper_manifestation_digest="b" * 64,
        keeper_status_source_ref="keeper:section-1",
        keeper_annotation_status=UKKeeperAnnotationStatus.LIVE_UNANNOTATED,
        keeper_effect_status=UKKeeperEffectStatus.REPEAL_NOT_MARKED,
        receipt_op_ids=("op-1",),
        mutation_event_ids=("event-1",),
    )
    path = (("section", "1"),)
    rooted_path = (("lawvm_root", "body"), *path)
    receipts = (
        WriteReceipt(
            op_id="op-1",
            helper="fixture",
            action="repeal",
            bound_target_path=rooted_path,
            landed_primary_path=rooted_path,
            divergence_kind=DivergenceKind.EXACT_MATCH,
        ),
    )
    audits = (
        ObservedWriteAudit(
            op_id="op-1",
            observed_changed_paths=(rooted_path,),
            receipt_declared_paths=(rooted_path,),
            undeclared_paths=(),
            unobserved_declared_paths=(),
            audit_status="clean",
        ),
    )
    events = (
        MutationEvent(
            op_id="op-1",
            intrinsic_operation_id="event-1",
            source_statute=_SID,
            action="repeal",
            helper="fixture",
            outcome="repealed_node",
            resolved_target_path=rooted_path,
        ),
    )
    return claim, row, account, receipts, audits, events


def _keeper_status() -> OracleKeeperStatusWitness:
    return OracleKeeperStatusWitness(
        source_ref="keeper:section-1",
        annotation_status=UKKeeperAnnotationStatus.LIVE_UNANNOTATED,
        effect_status=UKKeeperEffectStatus.REPEAL_NOT_MARKED,
    )


def test_oracle_suspect_proof_requires_exact_landed_chain() -> None:
    claim, row, account, receipts, audits, events = _proof_fixture()
    validation = validate_oracle_suspect_proof(
        claim,
        comparison_row=row,
        commensurability=UKCheckpointCommensurability(
            left_digest=claim.coordinate_digest,
            right_digest=claim.coordinate_digest,
            status=UKCheckpointCommensurabilityStatus.EXACT,
        ),
        effect_account=account,
        source_manifestation_digest="a" * 64,
        keeper_manifestation_digest="b" * 64,
        keeper_status=_keeper_status(),
        receipts=receipts,
        write_audits=audits,
        mutation_events=events,
    )
    assert validation.validated is True
    assert validation.rule_id == ORACLE_SUSPECT_PROOF_VALIDATED_RULE_ID
    assert validation.keeper_annotation_status == "live_unannotated"
    assert validation.keeper_effect_status == "repeal_not_marked"


def test_oracle_proof_rejects_untyped_identity_and_receipt_lanes() -> None:
    claim, _row, _account, _receipts, _audits, _events = _proof_fixture()
    with pytest.raises(TypeError, match="receipt_op_ids must be a tuple"):
        replace(claim, receipt_op_ids=cast(Any, ["op-1"]))
    with pytest.raises(TypeError, match="subject must be UKComparisonNodeKey"):
        replace(claim, subject=cast(Any, "section-1"))


def test_oracle_suspect_proof_rejects_keeper_status_mismatch() -> None:
    claim, row, account, receipts, audits, events = _proof_fixture()
    validation = validate_oracle_suspect_proof(
        claim,
        comparison_row=row,
        commensurability=UKCheckpointCommensurability(
            left_digest=claim.coordinate_digest,
            right_digest=claim.coordinate_digest,
            status=UKCheckpointCommensurabilityStatus.EXACT,
        ),
        effect_account=account,
        source_manifestation_digest="a" * 64,
        keeper_manifestation_digest="b" * 64,
        keeper_status=OracleKeeperStatusWitness(
            source_ref="keeper:section-1",
            annotation_status=UKKeeperAnnotationStatus.LIVE_UNANNOTATED,
            effect_status=UKKeeperEffectStatus.REPEAL_NOT_MARKED,
        ),
        receipts=receipts,
        write_audits=audits,
        mutation_events=events,
    )
    assert validation.validated is True

    mismatched = validate_oracle_suspect_proof(
        claim,
        comparison_row=row,
        commensurability=UKCheckpointCommensurability(
            left_digest=claim.coordinate_digest,
            right_digest=claim.coordinate_digest,
            status=UKCheckpointCommensurabilityStatus.EXACT,
        ),
        effect_account=account,
        source_manifestation_digest="a" * 64,
        keeper_manifestation_digest="b" * 64,
        keeper_status=OracleKeeperStatusWitness(
            source_ref="keeper:section-1",
            annotation_status=UKKeeperAnnotationStatus.LIVE_ANNOTATED,
            effect_status=UKKeeperEffectStatus.REPEAL_NOT_MARKED,
        ),
        receipts=receipts,
        write_audits=audits,
        mutation_events=events,
    )
    assert mismatched.validated is False
    assert "keeper annotation status" in mismatched.reason


def test_oracle_suspect_proof_rejects_replay_only_subject() -> None:
    claim, row, account, receipts, audits, events = _proof_fixture()
    replay_only = replace(
        row,
        disposition=UKComparisonDisposition.ONLY_REPLAY,
        replay=row.oracle,
        oracle=None,
    )
    validation = validate_oracle_suspect_proof(
        claim,
        comparison_row=replay_only,
        commensurability=UKCheckpointCommensurability(
            left_digest=claim.coordinate_digest,
            right_digest=claim.coordinate_digest,
            status=UKCheckpointCommensurabilityStatus.EXACT,
        ),
        effect_account=account,
        source_manifestation_digest="a" * 64,
        keeper_manifestation_digest="b" * 64,
        keeper_status=_keeper_status(),
        receipts=receipts,
        write_audits=audits,
        mutation_events=events,
    )

    assert validation.validated is False
    assert "oracle-only" in validation.reason


def test_oracle_suspect_proof_rejects_unrooted_target_side_channels() -> None:
    claim, row, account, receipts, audits, events = _proof_fixture()
    unrooted = (("section", "1"),)
    invalid_receipt = replace(receipts[0], bound_target_path=unrooted)
    invalid_event = replace(events[0], resolved_target_path=unrooted)
    validation = validate_oracle_suspect_proof(
        claim,
        comparison_row=row,
        commensurability=UKCheckpointCommensurability(
            left_digest=claim.coordinate_digest,
            right_digest=claim.coordinate_digest,
            status=UKCheckpointCommensurabilityStatus.EXACT,
        ),
        effect_account=account,
        source_manifestation_digest="a" * 64,
        keeper_manifestation_digest="b" * 64,
        keeper_status=_keeper_status(),
        receipts=(invalid_receipt,),
        write_audits=audits,
        mutation_events=(invalid_event,),
    )

    assert validation.validated is False
    assert validation.rule_id == ORACLE_SUSPECT_PROOF_REJECTED_RULE_ID
    assert "rooted comparison subject" in validation.reason


def test_oracle_suspect_proof_rejects_duplicate_receipt_identity() -> None:
    claim, row, account, receipts, audits, events = _proof_fixture()
    validation = validate_oracle_suspect_proof(
        claim,
        comparison_row=row,
        commensurability=UKCheckpointCommensurability(
            left_digest=claim.coordinate_digest,
            right_digest=claim.coordinate_digest,
            status=UKCheckpointCommensurabilityStatus.EXACT,
        ),
        effect_account=account,
        source_manifestation_digest="a" * 64,
        keeper_manifestation_digest="b" * 64,
        keeper_status=_keeper_status(),
        receipts=receipts + receipts,
        write_audits=audits,
        mutation_events=events,
    )

    assert validation.validated is False
    assert validation.rule_id == ORACLE_SUSPECT_PROOF_REJECTED_RULE_ID
    assert "duplicate" in validation.reason


def test_oracle_suspect_proof_rejects_keeper_or_receipt_mismatch() -> None:
    claim, row, account, receipts, audits, events = _proof_fixture()
    coordinate = UKCheckpointCommensurability(
        left_digest=claim.coordinate_digest,
        right_digest=claim.coordinate_digest,
        status=UKCheckpointCommensurabilityStatus.EXACT,
    )
    missing_receipt = validate_oracle_suspect_proof(
        claim,
        comparison_row=row,
        commensurability=coordinate,
        effect_account=account,
        source_manifestation_digest="a" * 64,
        keeper_manifestation_digest="wrong".ljust(64, "0"),
        keeper_status=_keeper_status(),
        receipts=(),
        write_audits=audits,
        mutation_events=events,
    )
    assert missing_receipt.validated is False
    assert missing_receipt.rule_id == ORACLE_SUSPECT_PROOF_REJECTED_RULE_ID
    assert "keeper manifestation" in missing_receipt.reason

    missing_receipt = validate_oracle_suspect_proof(
        claim,
        comparison_row=row,
        commensurability=coordinate,
        effect_account=account,
        source_manifestation_digest="a" * 64,
        keeper_manifestation_digest="b" * 64,
        keeper_status=_keeper_status(),
        receipts=(),
        write_audits=audits,
        mutation_events=events,
    )
    assert missing_receipt.validated is False
    assert "landed write receipts" in missing_receipt.reason


def test_oracle_suspect_proof_rejects_unapplied_effect() -> None:
    claim, row, account, receipts, audits, events = _proof_fixture(applied=False)
    validation = validate_oracle_suspect_proof(
        claim,
        comparison_row=row,
        commensurability=UKCheckpointCommensurability(
            left_digest=claim.coordinate_digest,
            right_digest=claim.coordinate_digest,
            status=UKCheckpointCommensurabilityStatus.EXACT,
        ),
        effect_account=account,
        source_manifestation_digest="a" * 64,
        keeper_manifestation_digest="b" * 64,
        keeper_status=_keeper_status(),
        receipts=receipts,
        write_audits=audits,
        mutation_events=events,
    )
    assert validation.validated is False
    assert "not marked applied" in validation.reason
