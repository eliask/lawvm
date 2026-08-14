from __future__ import annotations

from dataclasses import replace
from enum import StrEnum
from typing import Any, cast

import pytest

from lawvm.core.adjudication_evidence import (
    adjudication_diagnostic_detail,
    adjudication_finding_evidence_rows,
    adjudication_record_diagnostic_detail,
)
from lawvm.core.diagnostic_records import validate_diagnostic_detail
from lawvm.replay_adjudication import (
    CompileAdjudication,
    OracleCheckpointCoverage,
    OracleCheckpointGap,
    OracleCheckpointProof,
    OracleCommensurability,
    OracleCommensurabilityStatus,
    SourceAdjudication,
)


def _oracle_commensurability() -> OracleCommensurability:
    proof = OracleCheckpointProof(
        proof_id="proof:2015/147",
        rule_id="fi.oracle_checkpoint.proof.v1",
        work_id="2015/147",
        language="sv",
        legal_as_of="2024-12-19",
        effect_event_id="2024/1011",
        source_account_head="2024/1011",
        included_amendment_root="2015/147",
        observed_manifestation_id="finlex://sd-cons/2015/147/swe@20241219/main.xml",
        observed_manifestation_digest="a" * 64,
        keeper_version_tag="20241219",
        keeper_date_consolidated="2024-12-19",
        pairing_policy="fi.expression_lane.fi_johtolause_sv_body.v1",
        replay_account_digest="b" * 64,
        selection_account_digest="c" * 64,
        coverage=OracleCheckpointCoverage.COMPLETE,
        evidence_refs=("lineage:b", "manifestation:a"),
    )
    return OracleCommensurability(
        work_id="2015/147",
        language="sv",
        legal_as_of="2024-12-19",
        effect_event_id="2024/1011",
        source_account_head="2024/1011",
        included_amendment_root="2015/147",
        observed_manifestation_id="finlex://sd-cons/2015/147/swe@20241219/main.xml",
        keeper_version_tag="20241219",
        keeper_date_consolidated="2024-12-19",
        pairing_policy="fi.expression_lane.fi_johtolause_sv_body.v1",
        status=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
        checkpoint_proof=proof,
    )


@pytest.mark.parametrize(
    "field_name",
    (
        "work_id",
        "language",
        "legal_as_of",
        "effect_event_id",
        "source_account_head",
        "included_amendment_root",
        "observed_manifestation_id",
        "keeper_version_tag",
        "keeper_date_consolidated",
        "pairing_policy",
        "reason",
    ),
)
def test_oracle_commensurability_requires_text_checkpoint_fields(field_name: str) -> None:
    from dataclasses import replace

    with pytest.raises(TypeError, match=field_name):
        replace(_oracle_commensurability(), **{field_name: cast(Any, None)})


def test_source_adjudication_rejects_untyped_commensurability() -> None:
    with pytest.raises(TypeError, match="commensurability"):
        SourceAdjudication(
            statute_id="2015/147",
            replay_mode="strict",
            commensurability=cast(Any, {"status": "EXACT_COMMENSURATE"}),
        )


def test_checkpoint_proof_rejects_gap_on_complete_coverage() -> None:
    checkpoint_proof = _oracle_commensurability().checkpoint_proof
    assert checkpoint_proof is not None
    with pytest.raises(ValueError, match="complete checkpoint proof"):
        proof = _oracle_commensurability().checkpoint_proof
        assert proof is not None
        replace(
            checkpoint_proof,
            gap_reasons=(OracleCheckpointGap.SELECTED_EFFECT_AFTER_CUTOFF,),
        )


def _compile_adjudication() -> CompileAdjudication:
    return CompileAdjudication(
        kind="uk_replay_target_not_found",
        message="target missing",
        source_statute="ukpga/2000/1",
        blocking=True,
        phase="replay",
        op_id="op-1",
        detail={"target": "section:99"},
    )


@pytest.mark.parametrize("field_name", ("kind", "message", "source_statute", "phase", "op_id"))
def test_compile_adjudication_requires_text_identity_fields(field_name: str) -> None:
    with pytest.raises(TypeError, match=field_name):
        replace(_compile_adjudication(), **{field_name: cast(Any, None)})


def test_compile_adjudication_rejects_non_mapping_detail() -> None:
    with pytest.raises(TypeError, match="detail must be a mapping"):
        replace(_compile_adjudication(), detail=cast(Any, ("not", "a", "mapping")))


def test_compile_adjudication_rejects_non_text_detail_keys() -> None:
    with pytest.raises(TypeError, match="detail keys must be text"):
        replace(_compile_adjudication(), detail=cast(Any, {1: "bad-key"}))


def test_adjudication_diagnostic_detail_reads_carrier_blocking_and_phase() -> None:
    adjudication = CompileAdjudication(
        kind="uk_replay_target_not_found",
        message="target missing",
        source_statute="ukpga/2000/1",
        op_id="op-1",
        blocking=True,
        phase="replay",
        detail={"target": "section:99"},
    )

    detail = adjudication_diagnostic_detail(adjudication)

    assert detail["rule_id"] == "uk_replay_target_not_found"
    assert detail["phase"] == "replay"
    assert detail["blocking"] is True
    assert detail["strict_disposition"] == "block"
    assert detail["quirks_disposition"] == "record"
    assert detail["target"] == "section:99"
    assert validate_diagnostic_detail(detail) == ()


def test_compile_adjudication_requires_typed_blocking() -> None:
    with pytest.raises(TypeError, match="blocking must be a bool"):
        CompileAdjudication(
            kind="uk_replay_target_not_found",
            message="target missing",
            source_statute="ukpga/2000/1",
            blocking=cast(Any, None),
            phase="replay",
        )


def test_compile_adjudication_requires_non_empty_phase() -> None:
    with pytest.raises(ValueError, match="non-empty phase"):
        CompileAdjudication(
            kind="uk_replay_target_not_found",
            message="target missing",
            source_statute="ukpga/2000/1",
            blocking=True,
            phase="",
        )


def test_adjudication_payloads_are_frozen_recursively() -> None:
    detail: dict[str, Any] = {"nested": {"targets": ["section:1"]}}
    adjudication = CompileAdjudication(
        kind="uk_replay_target_not_found",
        message="target missing",
        source_statute="ukpga/2000/1",
        op_id="op-1",
        blocking=True,
        phase="replay",
        detail=detail,
    )
    detail["nested"]["targets"].append("mutated")

    assert adjudication.detail == {"nested": {"targets": ("section:1",)}}
    frozen_detail = cast(Any, adjudication.detail)
    with pytest.raises(TypeError, match="immutable"):
        frozen_detail["extra"] = "blocked"


def test_source_adjudication_lineage_is_frozen_recursively() -> None:
    lineage: list[dict[str, Any]] = [{"event": {"sources": ["oracle"]}}]
    adjudication = SourceAdjudication(
        statute_id="2000/1",
        replay_mode="strict",
        lineage=cast(Any, lineage),
    )
    lineage[0]["event"]["sources"].append("mutated")

    assert adjudication.lineage == ({"event": {"sources": ("oracle",)}},)
    frozen_lineage_row = cast(Any, adjudication.lineage[0])
    with pytest.raises(TypeError, match="immutable"):
        frozen_lineage_row["extra"] = "blocked"


def test_adjudication_record_diagnostic_detail_preserves_nonblocking_detail() -> None:
    detail = adjudication_record_diagnostic_detail(
        {
            "kind": "text_duplication_warning",
            "blocking": False,
            "phase": "replay_fold",
            "detail": {
                "kind": "duplicate_suffix_text",
                "path": "body/section:1",
            },
        }
    )

    assert detail["rule_id"] == "text_duplication_warning"
    assert detail["phase"] == "replay_fold"
    assert detail["blocking"] is False
    assert detail["strict_disposition"] == "record"
    assert detail["kind"] == "duplicate_suffix_text"
    assert detail["path"] == "body/section:1"
    assert validate_diagnostic_detail(detail) == ()


def test_adjudication_mapping_rejects_malformed_detail_envelopes() -> None:
    base = {
        "kind": "text_duplication_warning",
        "blocking": False,
        "phase": "replay_fold",
    }

    with pytest.raises(TypeError, match=r"adjudication_evidence\.typed_detail_mapping"):
        adjudication_record_diagnostic_detail({**base, "detail": None})
    with pytest.raises(TypeError, match=r"adjudication_evidence\.typed_detail_mapping"):
        adjudication_record_diagnostic_detail(
            cast(Any, {**base, "detail": ["not-a-mapping"]})
        )
    with pytest.raises(TypeError, match=r"adjudication_evidence\.typed_detail_mapping"):
        adjudication_record_diagnostic_detail(
            cast(Any, {**base, "detail": {1: "malformed witness"}})
        )

    # Missing detail is the explicit optional absence and remains a valid
    # record with the normal diagnostic defaults.
    assert adjudication_record_diagnostic_detail(base)["strict_disposition"] == "record"


def test_adjudication_record_requires_top_level_blocking() -> None:
    with pytest.raises(TypeError, match="typed bool 'blocking'"):
        adjudication_record_diagnostic_detail(
            {
                "kind": "text_duplication_warning",
                "phase": "replay_fold",
                "detail": {"kind": "duplicate_suffix_text"},
            }
        )


def test_adjudication_record_requires_top_level_phase() -> None:
    with pytest.raises(ValueError, match="non-empty 'phase'"):
        adjudication_record_diagnostic_detail(
            {
                "kind": "text_duplication_warning",
                "blocking": False,
                "detail": {"kind": "duplicate_suffix_text"},
            }
        )


@pytest.mark.parametrize(
    ("record", "message"),
    (
        (
            {
                "kind": 17,
                "blocking": False,
                "phase": "replay",
                "detail": {},
            },
            "AdjudicationEvidence.kind must be a string",
        ),
        (
            {
                "kind": "text_duplication_warning",
                "blocking": False,
                "phase": "replay",
                "detail": {"rule_id": 17},
            },
            "AdjudicationEvidence.rule_id must be a string",
        ),
    ),
)
def test_adjudication_mapping_rejects_untyped_text_fields(
    record: dict[str, Any], message: str
) -> None:
    with pytest.raises(TypeError, match=message):
        adjudication_record_diagnostic_detail(record)


def test_blocking_finding_without_blocking_disposition_fails_loud() -> None:
    with pytest.raises(ValueError, match="must carry a blocking disposition"):
        adjudication_record_diagnostic_detail(
            {
                "kind": "uk_replay_target_not_found",
                "blocking": True,
                "phase": "replay",
                "detail": {"strict_disposition": "record"},
            }
        )


def test_adjudication_finding_rows_expose_raw_and_normalized_details() -> None:
    adjudication = CompileAdjudication(
        kind="no_replay_missing_amendment_source",
        message="missing source",
        source_statute="no/lovtid/2025-02-02-5",
        op_id="no-op-1",
        blocking=True,
        phase="acquisition",
        detail={"rule_id": "no.replay.missing_amendment_source"},
    )

    rows = adjudication_finding_evidence_rows(
        (adjudication,),
        frontend_id="norway",
        base_id="no/lov/2025-01-01-1",
        as_of="2025-02-15",
    )

    row = cast(dict[str, Any], rows[0].to_dict())
    assert row["rule_id"] == "no.replay.missing_amendment_source"
    assert row["phase"] == "acquisition"
    assert row["blocking"] is True
    assert row["strict_disposition"] == "block"
    assert row["evidence"]["detail"] == {"rule_id": "no.replay.missing_amendment_source"}
    assert row["evidence"]["diagnostic_detail"]["rule_id"] == "no.replay.missing_amendment_source"
    assert row["evidence"]["diagnostic_detail"]["blocking"] is True


def test_opless_adjudication_finding_identity_is_stable_across_order() -> None:
    op_less = CompileAdjudication(
        kind="source_gap",
        message="source gap",
        source_statute="base/1",
        blocking=False,
        phase="acquisition",
        detail={"target": "section:1", "tags": {"source", "gap"}},
    )
    other = CompileAdjudication(
        kind="other_gap",
        message="other gap",
        source_statute="base/1",
        blocking=False,
        phase="acquisition",
        op_id="op-2",
    )

    alone = adjudication_finding_evidence_rows(
        (op_less,), frontend_id="test", base_id="base/1", as_of="2026-01-01"
    )[0]
    mixed = adjudication_finding_evidence_rows(
        (other, op_less), frontend_id="test", base_id="base/1", as_of="2026-01-01"
    )
    mixed_row = next(row for row in mixed if row.family == "source_gap")
    mixed_data = cast(dict[str, Any], mixed_row.to_dict())

    assert mixed_row.finding_id == alone.finding_id
    assert "adjudication-1" not in mixed_row.finding_id
    evidence = cast(dict[str, Any], mixed_data["evidence"])
    detail = cast(dict[str, Any], evidence["detail"])
    assert detail["tags"] == ["gap", "source"]


def test_duplicate_opless_adjudications_fail_instead_of_using_ordinals() -> None:
    adjudication = CompileAdjudication(
        kind="source_gap",
        message="source gap",
        source_statute="base/1",
        blocking=False,
        phase="acquisition",
    )

    with pytest.raises(ValueError, match=r"unique finding_id.*finding_identity"):
        adjudication_finding_evidence_rows(
            (adjudication, adjudication),
            frontend_id="test",
            base_id="base/1",
            as_of="2026-01-01",
        )


def test_same_operation_findings_use_semantic_digest_beside_op_id() -> None:
    first = CompileAdjudication(
        kind="target_recovery",
        message="target recovery",
        source_statute="base/1",
        op_id="op-1",
        blocking=False,
        phase="replay",
        detail={"recovery_mode": "first", "resolved_parent": "section:1"},
    )
    second = CompileAdjudication(
        kind="target_recovery",
        message="target recovery",
        source_statute="base/1",
        op_id="op-1",
        blocking=False,
        phase="replay",
        detail={"recovery_mode": "second", "resolved_parent": "section:2"},
    )

    rows = adjudication_finding_evidence_rows(
        (first, second), frontend_id="test", base_id="base/1", as_of="2026-01-01"
    )

    assert len(rows) == 2
    assert rows[0].finding_id != rows[1].finding_id
    assert all(":op-1:" in row.finding_id for row in rows)


def test_same_operation_identical_findings_still_fail() -> None:
    adjudication = CompileAdjudication(
        kind="target_recovery",
        message="target recovery",
        source_statute="base/1",
        op_id="op-1",
        blocking=False,
        phase="replay",
        detail={"recovery_mode": "same"},
    )

    with pytest.raises(ValueError, match=r"unique finding_id.*finding_identity"):
        adjudication_finding_evidence_rows(
            (adjudication, adjudication),
            frontend_id="test",
            base_id="base/1",
            as_of="2026-01-01",
        )


class _EvidenceStatus(StrEnum):
    DATED = "dated"


def test_opless_identity_accepts_typed_enum_detail_values() -> None:
    typed = CompileAdjudication(
        kind="temporal_status",
        message="dated status",
        source_statute="base/1",
        blocking=False,
        phase="temporal",
        detail={"effective_status": _EvidenceStatus.DATED},
    )
    plain = CompileAdjudication(
        kind="temporal_status",
        message="dated status",
        source_statute="base/1",
        blocking=False,
        phase="temporal",
        detail={"effective_status": "dated"},
    )

    typed_row = adjudication_finding_evidence_rows(
        (typed,), frontend_id="test", base_id="base/1", as_of="2026-01-01"
    )[0]
    plain_row = adjudication_finding_evidence_rows(
        (plain,), frontend_id="test", base_id="base/1", as_of="2026-01-01"
    )[0]

    assert typed_row.finding_id == plain_row.finding_id
