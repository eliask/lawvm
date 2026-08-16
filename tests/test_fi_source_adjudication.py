from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from lawvm.finland.amendment_selection import AmendmentSourcePathology
from lawvm.finland.source_adjudication import (
    assess_oracle_checkpoint,
    build_oracle_checkpoint_proof,
    classify_oracle_commensurability,
)
from lawvm.replay_adjudication import (
    OracleCheckpointCoverage,
    OracleCheckpointGap,
    OracleCheckpointProof,
    OracleCommensurabilityStatus,
)


_FINLEX_CORPUS_AVAILABLE = (
    Path(__file__).resolve().parents[1] / "data" / "finlex.farchive"
).exists()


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
            "source_parent_id": "2015/147",
            "statute_id": "2015/147",
            "effective_date": "2015-02-01",
            "issue_date": "2015-01-01",
            "selection_basis": "metadata",
        },
        {
            "sequence": 2,
            "source_parent_id": "2015/147",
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


def test_checkpoint_proof_rejects_lineage_effect_after_legal_cutoff() -> None:
    fields = _checkpoint_fields()
    late = list(_valid_lineage())
    late[1] = {**late[1], "effective_date": "2025-01-01"}
    proof = build_oracle_checkpoint_proof(
        **fields,
        lineage=tuple(late),
        selection_residuals=(),
    )

    assert proof is not None
    assert proof.coverage is OracleCheckpointCoverage.INCOMPLETE
    assert proof.gap_reasons == (OracleCheckpointGap.SELECTED_EFFECT_AFTER_CUTOFF,)
    assert "checkpoint-gap:selected_effect_after_cutoff" in proof.evidence_refs


def test_checkpoint_proof_rejects_unresolved_typed_effect_qualification() -> None:
    fields = _checkpoint_fields()
    deferred = list(_valid_lineage())
    deferred[1] = {
        **deferred[1],
        "effective_date_qualification": {
            "qualification_status": "deferred_to_legacy_compatibility",
            "reason_code": "fi_entry_into_force_unrecognized_clause_legacy_family_deferred",
        },
    }
    proof = build_oracle_checkpoint_proof(
        **fields,
        lineage=tuple(deferred),
        selection_residuals=(),
    )

    assert proof is not None
    assert proof.coverage is OracleCheckpointCoverage.INCOMPLETE
    assert proof.gap_reasons == (
        OracleCheckpointGap.SELECTED_EFFECT_QUALIFICATION_UNRESOLVED,
    )
    assert (
        "checkpoint-gap:selected_effect_qualification_unresolved"
        in proof.evidence_refs
    )
    row = classify_oracle_commensurability(
        **{key: fields[key] for key in fields if key != "observed_manifestation_digest"},
        checkpoint_proof=proof,
    )
    assert row.status is OracleCommensurabilityStatus.KEEPER_VERSION_SKEW
    assert "unresolved typed effective-date qualification" in row.reason


@pytest.mark.slow
@pytest.mark.skipif(
    not _FINLEX_CORPUS_AVAILABLE,
    reason="Finland corpus not available",
)
def test_real_2020_566_nested_commencement_is_not_exact_checkpoint() -> None:
    """A phased legacy qualification must remain visible at the real seam."""

    from tests.corpus_pin_helpers import replay_xml_for_test

    result = replay_xml_for_test("2020/566", mode="legal_pit", quiet=True)
    adjudication = result.source_adjudication
    assert adjudication is not None
    commensurability = adjudication.commensurability
    assert commensurability is not None
    assert commensurability.status is OracleCommensurabilityStatus.KEEPER_VERSION_SKEW
    assert "unresolved typed effective-date qualification" in commensurability.reason
    proof = commensurability.checkpoint_proof
    assert proof is not None
    assert proof.coverage is OracleCheckpointCoverage.INCOMPLETE
    assert proof.gap_reasons == (
        OracleCheckpointGap.SELECTED_EFFECT_QUALIFICATION_UNRESOLVED,
    )
    assert {row["statute_id"] for row in adjudication.lineage} >= {
        "2026/35",
        "2026/575",
    }


def test_checkpoint_gap_classifies_known_newer_source_account() -> None:
    fields = _checkpoint_fields()
    late = list(_valid_lineage())
    late[1] = {**late[1], "effective_date": "2025-01-01"}
    proof = build_oracle_checkpoint_proof(
        **fields,
        lineage=tuple(late),
        selection_residuals=(),
    )

    assert proof is not None
    row = classify_oracle_commensurability(
        **{key: fields[key] for key in fields if key != "observed_manifestation_digest"},
        checkpoint_proof=proof,
    )
    assert row.status is OracleCommensurabilityStatus.SV_ORACLE_NEWER
    assert "effective date after" in row.reason


def test_checkpoint_proof_rejects_malformed_lineage_date() -> None:
    fields = _checkpoint_fields()
    malformed = list(_valid_lineage())
    malformed[0] = {**malformed[0], "issue_date": "not-a-date"}
    proof = build_oracle_checkpoint_proof(
        **fields,
        lineage=tuple(malformed),
        selection_residuals=(),
    )

    assert proof is not None
    assert proof.coverage is OracleCheckpointCoverage.INCOMPLETE


def test_checkpoint_account_digests_bind_root_and_cutoff() -> None:
    first = _checkpoint_fields()
    second = {**first, "work_id": "2016/148", "included_amendment_root": "2016/148"}
    second_lineage = tuple(
        {**row, "source_parent_id": "2016/148"} for row in _valid_lineage()
    )
    first_proof = build_oracle_checkpoint_proof(
        **first,
        lineage=_valid_lineage(),
        selection_residuals=(),
    )
    second_proof = build_oracle_checkpoint_proof(
        **second,
        lineage=second_lineage,
        selection_residuals=(),
    )

    assert first_proof is not None and second_proof is not None
    assert first_proof.coverage is OracleCheckpointCoverage.COMPLETE
    assert second_proof.coverage is OracleCheckpointCoverage.COMPLETE
    assert first_proof.replay_account_digest != second_proof.replay_account_digest
    assert first_proof.selection_account_digest != second_proof.selection_account_digest
    assert "included-root:2015/147" in first_proof.evidence_refs


def test_checkpoint_proof_rejects_lineage_from_another_source_root() -> None:
    fields = _checkpoint_fields()
    foreign = list(_valid_lineage())
    foreign[0] = {**foreign[0], "source_parent_id": "2016/148"}
    proof = build_oracle_checkpoint_proof(
        **fields,
        lineage=tuple(foreign),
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
