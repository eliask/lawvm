import pytest

from lawvm.core.ctsf import CTSFResidual
from lawvm.finland.sv_difference_attribution import (
    SV_SOURCE_TYPO_CANDIDATE_RULE_ID,
    SvDifferenceCause,
    SvDifferenceEvidence,
    SvDifferenceAttribution,
    attribute_sv_difference_events,
)
from lawvm.replay_adjudication import OracleCommensurabilityStatus


def test_attribution_charges_raw_and_cnf_mass_without_authorizing_replay() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2015/147",
            address="part:2/chapter:7/section:3",
            operation_terminal_status="BLOCKED_PAYLOAD_MISSING",
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": [
                    "part:2",
                    "chapter:7",
                    "section:3",
                ],
                "left_text": "Alpha",
                "right_text": "Alphabeta",
                "match_basis": "exact_label",
            },
        ),
        state_coordinate="event:2015/147",
    )

    assert len(rows) == 1
    row = rows[0]
    assert row.address == "part:2/chapter:7/section:3"
    assert row.raw_edit_mass > 0
    assert row.cnf_edit_mass > 0
    assert row.cause is SvDifferenceCause.SV_PAYLOAD_BINDING_GAP
    assert row.to_dict()["cause"] == "SV_PAYLOAD_BINDING_GAP"


def test_attribution_output_rejects_source_shaped_structural_address() -> None:
    with pytest.raises(ValueError, match="canonical structural labels"):
        SvDifferenceAttribution(
            work_id="2000/269",
            state_coordinate="event:2000/269",
            address="chapter:7kap/section:3",
            event_kind="wording_text_changed",
            fi_effect_occurrence_id="",
            sv_source_manifestation_id="",
            operation_terminal_status="",
            temporal_pairing_status="",
            observed_sv_comparison_state="",
            raw_edit_mass=0,
            cnf_edit_mass=0,
            cause=SvDifferenceCause.UNCLASSIFIED,
        )


def test_attribution_evidence_rejects_source_shaped_structural_address() -> None:
    with pytest.raises(ValueError, match="canonical structural labels"):
        SvDifferenceEvidence(
            work_id="2000/269",
            address="chapter:7kap/section:3",
        )


def test_attribution_types_tombstone_and_segmentation_residuals() -> None:
    evidence = SvDifferenceEvidence(work_id="2000/269", address="chapter:7/section:4")
    rows = attribute_sv_difference_events(
        evidence=evidence,
        events=(
            {
                "kind": "editorial_repeal_notice",
                "semantic_path": ["chapter:7", "section:4"],
                "left_text": "",
                "right_text": "4 § har upphävts genom 2000/269",
            },
            {
                "kind": "unit_missing_left",
                "semantic_path": ["chapter:7", "section:4", "item:2"],
                "match_basis": "sequence_alignment",
                "left_text": "same wording",
                "right_text": "same wording",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_TOMBSTONE_PRESENTATION
    assert rows[1].cause is SvDifferenceCause.SV_SEGMENTATION_ONLY
    assert rows[1].raw_edit_mass == 0
    assert rows[1].cnf_edit_mass == 0


def test_attribution_commensurability_precedes_local_replay_guess() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2014/424",
            address="chapter:1/section:1",
            oracle_commensurability=OracleCommensurabilityStatus.SV_ORACLE_NEWER,
            operation_terminal_status="BLOCKED_PAYLOAD_MISSING",
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "left_text": "old",
                "right_text": "new",
            },
        ),
    )
    assert rows[0].cause is SvDifferenceCause.SV_ORACLE_NEWER


def test_missing_commensurability_proof_is_not_oracle_suspect() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2014/424",
            address="chapter:1/section:1",
            oracle_commensurability=OracleCommensurabilityStatus.NO_COMMENSURATE_ORACLE,
            operation_terminal_status="APPLIED",
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "left_text": "replay",
                "right_text": "oracle",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_ORACLE_NONCOMMENSURATE
    assert rows[0].cause is not SvDifferenceCause.SV_ORACLE_SUSPECT
    assert rows[0].oracle_commensurability is (
        OracleCommensurabilityStatus.NO_COMMENSURATE_ORACLE
    )
    assert rows[0].to_dict()["oracle_commensurability"] == "NO_COMMENSURATE_ORACLE"


def test_mixed_applied_and_source_missing_terminal_status_is_source_residual() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1993/821",
            address="section:1",
            operation_terminal_status="MIXED_BLOCKED_SV_SOURCE_MISSING",
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "left_text": "old table row",
                "right_text": "new table row",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_SOURCE_MISSING


def test_exact_text_relayout_marks_event_as_segmentation_only() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2000/269",
            address="chapter:7/section:10",
            exact_text_relayout=True,
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "left_text": "first sentence",
                "right_text": "second sentence",
                "match_basis": "ordinal_fallback",
            },
        ),
    )
    assert rows[0].cause is SvDifferenceCause.SV_SEGMENTATION_ONLY


def test_ctsf_telemetry_precedes_private_text_guess() -> None:
    residual = CTSFResidual(
        kind="CNF_UNSUPPORTED_TABLE",
        address="section:4",
        witness="hash/'table'",
    )
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2000/269",
            address="section:4",
            ctsf_residuals=(residual,),
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "left_text": "old",
                "right_text": "new",
            },
        ),
    )
    assert rows[0].cause is SvDifferenceCause.SV_CTSF_UNSUPPORTED
    assert rows[0].ctsf_residuals == (residual,)


def test_linebreak_hyphenation_is_source_presentation_only() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(work_id="2000/269", address="chapter:1/section:5"),
        events=(
            {
                "kind": "heading_text_changed",
                "left_text": "Tjänste- förhållande",
                "right_text": "Tjänsteförhållande",
            },
        ),
    )
    assert rows[0].cause is SvDifferenceCause.SV_SOURCE_OCR_OR_TRANSCRIPTION
    assert rows[0].cnf_edit_mass == 0


def test_minimal_long_span_typo_stays_a_candidate_without_source_witness() -> None:
    left = (
        "Om man inte avstår från bärgarlön delas en femtedel av den andel som "
        "överskrider driftskostnaderna för sjöräddningsarbetet ut till de tjänstemän "
        "som tjänstgjorde med stöd av vänpliktslagen (452/1950)."
    )
    right = left.replace("vänpliktslagen", "värnpliktslagen")
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(work_id="2000/269", address="chapter:5/section:46"),
        events=({"kind": "wording_text_changed", "left_text": left, "right_text": right},),
    )
    assert rows[0].cause is SvDifferenceCause.UNCLASSIFIED
    assert rows[0].candidate_rule_ids == (SV_SOURCE_TYPO_CANDIDATE_RULE_ID,)
    assert rows[0].to_dict()["candidate_rule_ids"] == [SV_SOURCE_TYPO_CANDIDATE_RULE_ID]


def test_short_or_numeric_change_is_not_called_a_source_typo() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(work_id="2000/269", address="chapter:5/section:46"),
        events=(
            {
                "kind": "wording_text_changed",
                "left_text": "A" * 90 + " 1 §",
                "right_text": "B" * 90 + " 2 §",
            },
        ),
    )
    assert rows[0].cause is SvDifferenceCause.UNCLASSIFIED


def test_typed_source_pathology_witness_classifies_payload_shape_gap() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1982/182",
            address="chapter:3/section:13/subsection:4",
            source_pathology_codes=(
                "DESTRUCTIVE_SHAPE_LOSS_RISK",
                "FI_SNAPSHOT_CHILD_ORIGIN_UNRESOLVED",
            ),
        ),
        events=(
            {
                "kind": "unit_missing_left",
                "semantic_path": [
                    "chapter:3",
                    "section:13",
                    "subsection:4",
                ],
                "left_text": "",
                "right_text": "payload",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
    assert rows[0].source_pathology_codes == (
        "DESTRUCTIVE_SHAPE_LOSS_RISK",
        "FI_SNAPSHOT_CHILD_ORIGIN_UNRESOLVED",
    )


def test_source_ingest_positional_label_witness_classifies_shape_gap() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2002/1000",
            address="chapter:1/section:1",
            source_pathology_codes=("SCAN.XML_INGEST_POSITIONAL_LABEL",),
        ),
        events=(
            {
                "kind": "unit_missing_left",
                "semantic_path": ["chapter:1", "section:1"],
                "left_text": "",
                "right_text": "payload",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE


def test_source_ingest_positional_label_does_not_explain_wording() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2002/1000",
            address="chapter:1/section:1",
            source_pathology_codes=("SCAN.XML_INGEST_POSITIONAL_LABEL",),
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["chapter:1", "section:1"],
                "left_text": "old wording",
                "right_text": "new wording",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.UNCLASSIFIED


def test_abridged_base_witness_classifies_source_incomplete() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1982/182",
            address="chapter:4/section:27",
            source_pathology_codes=(
                "SOURCE.ABRIDGED_BASE_CHAPTER_UNRECONSTRUCTABLE",
            ),
        ),
        events=(
            {
                "kind": "unit_missing_left",
                "semantic_path": ["chapter:4", "section:27"],
                "left_text": "",
                "right_text": "payload",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_SOURCE_INCOMPLETE


def test_mixed_source_witnesses_follow_event_family() -> None:
    evidence = SvDifferenceEvidence(
        work_id="2002/1000",
        address="chapter:1/section:1",
        source_pathology_codes=(
            "BASE_DUPLICATE_NUM_CONTENT_RECOVERED",
            "LABEL_EID_DIVERGENCE",
        ),
    )
    structural = attribute_sv_difference_events(
        evidence=evidence,
        events=(
            {
                "kind": "unit_missing_left",
                "semantic_path": ["chapter:1", "section:1", "subsection:1"],
                "left_text": "",
                "right_text": "payload",
            },
        ),
    )
    wording = attribute_sv_difference_events(
        evidence=evidence,
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["chapter:1", "section:1", "subsection:1"],
                "left_text": "old wording",
                "right_text": "new wording",
            },
        ),
    )

    assert structural[0].cause is SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
    assert wording[0].cause is SvDifferenceCause.SV_SOURCE_OCR_OR_TRANSCRIPTION


def test_unresolved_scope_pathology_classifies_target_gap() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1982/182",
            address="chapter:3/section:13",
            source_pathology_codes=("UNRESOLVED_DESCENDANT_SCOPE_CUE",),
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "left_text": "old",
                "right_text": "new",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_TARGET_BINDING_GAP


def test_unrelated_source_pathology_is_not_inferred_without_a_join() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1982/182",
            address="chapter:3/section:13",
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "left_text": "old",
                "right_text": "new",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.UNCLASSIFIED
