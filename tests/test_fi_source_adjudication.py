from __future__ import annotations

from typing import cast

from lawvm.finland.amendment_selection import AmendmentSourcePathology
from lawvm.finland.source_adjudication import (
    assess_oracle_checkpoint,
    build_oracle_checkpoint_proof,
    classify_oracle_commensurability,
)
from lawvm.replay_adjudication import (
    OracleCheckpointCoverage,
    OracleCheckpointProof,
    OracleCommensurabilityStatus,
)


def _proof(fields: dict[str, str]) -> OracleCheckpointProof:
    return OracleCheckpointProof(
        proof_id="proof:2015/147",
        rule_id="fi.oracle_checkpoint.proof.v1",
        work_id=fields["work_id"],
        language=fields["language"],
        legal_as_of=fields["legal_as_of"],
        effect_event_id=fields["effect_event_id"],
        source_account_head=fields["source_account_head"],
        included_amendment_root=fields["included_amendment_root"],
        observed_manifestation_id=fields["observed_manifestation_id"],
        observed_manifestation_digest="a" * 64,
        keeper_version_tag=fields["keeper_version_tag"],
        keeper_date_consolidated=fields["keeper_date_consolidated"],
        pairing_policy=fields["pairing_policy"],
        replay_account_digest="b" * 64,
        selection_account_digest="c" * 64,
        coverage=OracleCheckpointCoverage.COMPLETE,
        evidence_refs=("lineage:b", "manifestation:a"),
    )


def _classify(*, suspect: str = "", **overrides: str):
    fields = {
        "work_id": "2015/147",
        "language": "sv",
        "legal_as_of": "2024-12-19",
        "effect_event_id": "2024/1011",
        "source_account_head": "2024/1011",
        "included_amendment_root": "2015/147",
        "observed_manifestation_id": "finlex://sd-cons/2015/147/swe@20241219/main.xml",
        "keeper_version_tag": "20241219",
        "keeper_date_consolidated": "2024-12-19",
        "pairing_policy": "fi.expression_lane.fi_johtolause_sv_body.v1",
        "oracle_suspect": suspect,
    }
    fields.update(overrides)
    checkpoint_proof = (
        _proof(fields)
        if all(fields[key].strip() for key in fields if key != "oracle_suspect")
        else None
    )
    return classify_oracle_commensurability(
        work_id=fields["work_id"],
        language=fields["language"],
        legal_as_of=fields["legal_as_of"],
        effect_event_id=fields["effect_event_id"],
        source_account_head=fields["source_account_head"],
        included_amendment_root=fields["included_amendment_root"],
        observed_manifestation_id=fields["observed_manifestation_id"],
        keeper_version_tag=fields["keeper_version_tag"],
        keeper_date_consolidated=fields["keeper_date_consolidated"],
        pairing_policy=fields["pairing_policy"],
        oracle_suspect=fields["oracle_suspect"],
        checkpoint_proof=checkpoint_proof,
    )


def test_exact_checkpoint_is_explicitly_commensurate() -> None:
    row = _classify()
    assert row.status is OracleCommensurabilityStatus.EXACT_COMMENSURATE
    assert row.language == "sv"
    assert row.to_dict()["keeper_version_tag"] == "20241219"


def test_newer_oracle_is_non_scored_with_source_witness() -> None:
    row = _classify(suspect="2025/1 eff 2025-03-01 > cutoff 2024-12-19")
    assert row.status is OracleCommensurabilityStatus.SV_ORACLE_NEWER
    assert row.reason.startswith("2025/1 eff")


def test_manifestation_date_mismatch_is_not_exact_without_free_text_marker() -> None:
    row = _classify(keeper_date_consolidated="2024-01-01")
    assert row.status is OracleCommensurabilityStatus.SV_ORACLE_OLDER
    assert "dateConsolidated" in row.reason


def test_older_keeper_checkpoint_is_typed_when_dates_match() -> None:
    row = _classify(
        effect_event_id="2015/147",
        source_account_head="2024/1011",
    )

    assert row.status is OracleCommensurabilityStatus.SV_ORACLE_OLDER
    assert "2015/147 < 2024/1011" in row.reason


def test_newer_keeper_checkpoint_is_typed_when_dates_match() -> None:
    row = _classify(
        effect_event_id="2025/1",
        source_account_head="2024/1011",
    )

    assert row.status is OracleCommensurabilityStatus.SV_ORACLE_NEWER
    assert "2025/1 > 2024/1011" in row.reason


def test_matching_identity_without_proof_is_an_honest_non_score() -> None:
    fields = {
        "work_id": "2015/147",
        "language": "sv",
        "legal_as_of": "2024-12-19",
        "effect_event_id": "2024/1011",
        "source_account_head": "2024/1011",
        "included_amendment_root": "2015/147",
        "observed_manifestation_id": "manifestation:abc",
        "keeper_version_tag": "20241219",
        "keeper_date_consolidated": "2024-12-19",
        "pairing_policy": "fi.expression_lane.fi_johtolause_sv_body.v1",
    }
    row = classify_oracle_commensurability(
        work_id=fields["work_id"],
        language=fields["language"],
        legal_as_of=fields["legal_as_of"],
        effect_event_id=fields["effect_event_id"],
        source_account_head=fields["source_account_head"],
        included_amendment_root=fields["included_amendment_root"],
        observed_manifestation_id=fields["observed_manifestation_id"],
        keeper_version_tag=fields["keeper_version_tag"],
        keeper_date_consolidated=fields["keeper_date_consolidated"],
        pairing_policy=fields["pairing_policy"],
    )
    assert row.status is OracleCommensurabilityStatus.NO_COMMENSURATE_ORACLE
    assert "typed commensurability proof" in row.reason


def test_missing_checkpoint_identity_cannot_become_exact() -> None:
    row = _classify(keeper_version_tag="")
    assert row.status is OracleCommensurabilityStatus.NO_COMMENSURATE_ORACLE


def _checkpoint_fields() -> dict[str, str]:
    return {
        "work_id": "2015/147",
        "language": "sv",
        "legal_as_of": "2024-12-19",
        "effect_event_id": "2024/1011",
        "source_account_head": "2024/1011",
        "included_amendment_root": "2015/147",
        "observed_manifestation_id": (
            "finlex://sd-cons/2015/147/swe@20241219/main.xml"
        ),
        "observed_manifestation_digest": "a" * 64,
        "keeper_version_tag": "20241219",
        "keeper_date_consolidated": "2024-12-19",
        "pairing_policy": "fi.expression_lane.fi_johtolause_sv_body.v1",
    }


def _selection_residual(
    *,
    rule_id: str,
    family: str,
    blocking: bool = False,
) -> AmendmentSourcePathology:
    return AmendmentSourcePathology(
        rule_id=rule_id,
        family=family,
        phase="selection",
        reason="selection witness",
        amendment_id="2020/1",
        blocking=blocking,
        strict_disposition="record",
    )


def _valid_lineage() -> tuple[dict[str, object], ...]:
    return (
        {
            "sequence": 1,
            "statute_id": "2015/147",
            "effective_date": "2015-02-01",
            "issue_date": "2015-01-01",
            "selection_basis": "metadata",
        },
        {
            "sequence": 2,
            "statute_id": "2024/1011",
            "effective_date": "2024-12-19",
            "issue_date": "2024-12-01",
            "selection_basis": "metadata",
        },
    )


def test_checkpoint_proof_conserves_nonblocking_temporal_residuals() -> None:
    fields = _checkpoint_fields()
    proof = build_oracle_checkpoint_proof(
        **fields,
        lineage=_valid_lineage(),
        selection_residuals=(
            _selection_residual(
                rule_id="fi_amendment_selection_out_of_scope",
                family="temporal_selection",
            ),
            _selection_residual(
                rule_id="fi_entry_into_force_multi_paragraph_legacy_family_deferred",
                family="temporal_recovery",
            ),
        ),
    )
    assert proof is not None
    assert proof.coverage is OracleCheckpointCoverage.COMPLETE
    assert proof.nonblocking_selection_residual_count == 2
    assert proof.blocking_selection_residual_count == 0
    assert proof.selection_residual_digest
    assert any(ref.startswith("selection-residuals:") for ref in proof.evidence_refs)


def test_checkpoint_proof_rejects_source_pathology_even_when_nonblocking() -> None:
    fields = _checkpoint_fields()
    proof = build_oracle_checkpoint_proof(
        **fields,
        lineage=_valid_lineage(),
        selection_residuals=(
            _selection_residual(
                rule_id="fi_amendment_selection_source_artifact_missing",
                family="source_pathology",
            ),
        ),
    )
    assert proof is not None
    assert proof.coverage is OracleCheckpointCoverage.INCOMPLETE
    assert proof.blocking_selection_residual_count == 1
    assert proof.nonblocking_selection_residual_count == 0


def test_checkpoint_proof_rejects_unknown_selection_residual_family() -> None:
    fields = _checkpoint_fields()
    proof = build_oracle_checkpoint_proof(
        **fields,
        lineage=_valid_lineage(),
        selection_residuals=(
            _selection_residual(
                rule_id="future-family",
                family="unclassified",
            ),
        ),
    )
    assert proof is not None
    assert proof.coverage is OracleCheckpointCoverage.INCOMPLETE


def test_checkpoint_proof_rejects_nominal_head_not_at_lineage_boundary() -> None:
    fields = _checkpoint_fields()
    fields["source_account_head"] = "2023/999"
    proof = build_oracle_checkpoint_proof(
        **fields,
        lineage=_valid_lineage(),
        selection_residuals=(),
    )
    assert proof is not None
    assert proof.coverage is OracleCheckpointCoverage.INCOMPLETE


def test_checkpoint_proof_does_not_coerce_untyped_lineage_fields() -> None:
    fields = _checkpoint_fields()
    malformed = list(_valid_lineage())
    malformed[0] = {**malformed[0], "statute_id": 2015}
    proof = build_oracle_checkpoint_proof(
        **fields,
        lineage=tuple(malformed),
        selection_residuals=(),
    )

    assert proof is not None
    assert proof.coverage is OracleCheckpointCoverage.INCOMPLETE


def test_checkpoint_assessment_uses_one_shared_identity_snapshot() -> None:
    fields = _checkpoint_fields()
    assessment = assess_oracle_checkpoint(
        **fields,
        lineage=_valid_lineage(),
        selection_residuals=(),
    )

    assert assessment.proof is not None
    assert assessment.commensurability.checkpoint_proof is assessment.proof
    assert (
        assessment.commensurability.status
        is OracleCommensurabilityStatus.EXACT_COMMENSURATE
    )


def test_checkpoint_assessment_rejects_non_text_identity_before_proof() -> None:
    fields = _checkpoint_fields()
    # Keep the malformed runtime value while telling the static checker that
    # this is an intentional boundary test, not a widened semantic carrier.
    fields["effect_event_id"] = cast(str, 2024)

    try:
        assess_oracle_checkpoint(
            **fields,
            lineage=_valid_lineage(),
            selection_residuals=(),
        )
    except TypeError as exc:
        assert "effect_event_id" in str(exc)
    else:
        raise AssertionError("non-text checkpoint identity was silently coerced")
