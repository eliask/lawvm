from dataclasses import replace
from typing import cast

import pytest

from lawvm.core.ctsf import CTSFResidual
from lawvm.core.effect_lifecycle import EffectRef, SourceInstrumentRef, SourceProvisionRef
from lawvm.core.ir import LegalAddress
from lawvm.finland.sv_difference_attribution import (
    SV_BASE_SOURCE_ORACLE_CANDIDATE_RULE_ID,
    SV_BASE_SOURCE_ORACLE_DUPLICATE_CANDIDATE_RULE_ID,
    SV_BASE_SOURCE_ORACLE_DUPLICATE_PROJECTION_RULE_ID,
    SV_BASE_SOURCE_ORACLE_OMISSION_CANDIDATE_RULE_ID,
    SV_ORACLE_SUSPECT_CANDIDATE_RULE_ID,
    SV_ORACLE_PRESENTATION_RULE_ID,
    SV_SOURCE_TYPO_CANDIDATE_RULE_ID,
    SvBaseSourceOracleCandidate,
    SvBaseSourceOracleDuplicateCandidate,
    SvBaseSourceOracleOmissionCandidate,
    SvDifferenceCause,
    SvDifferenceEvidence,
    SvDifferenceAttribution,
    SvSegmentationDisplacementWitness,
    attribute_sv_difference_events,
    sv_base_source_oracle_duplicate_projection_rule,
)
from lawvm.replay_adjudication import OracleCommensurabilityStatus


def _base_source_oracle_candidate() -> SvBaseSourceOracleCandidate:
    return SvBaseSourceOracleCandidate(
        source_artifact_id="base-expression:1993/1289:sv",
        source_artifact_digest="a" * 64,
        source_unit_path="section:6/heading",
        source_text_digest="b" * 64,
        replay_text_digest="b" * 64,
        oracle_manifestation_id="finlex://sd-cons/1993/1289/swe@19940591/main.xml",
        oracle_cutoff_date="1994-06-28",
        oracle_checkpoint_proof_id="fi.oracle_checkpoint.proof.v1:1993/1289:test",
        effect_scope_digest="c" * 64,
    )


def test_base_source_oracle_candidate_is_evidence_only() -> None:
    candidate = _base_source_oracle_candidate()
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1993/1289",
            address="section:6",
            oracle_commensurability=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
            base_source_oracle_candidate=candidate,
        ),
        events=(
            {
                "kind": "heading_text_changed",
                "semantic_path": ["section:6", "heading"],
                "left_text": "Base source wording",
                "right_text": "Consolidated wording",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_ORACLE_SUSPECT
    assert rows[0].candidate_rule_ids == (SV_BASE_SOURCE_ORACLE_CANDIDATE_RULE_ID,)
    assert rows[0].base_source_oracle_candidate == candidate
    serialized = cast(dict[str, object], rows[0].to_dict())
    serialized_candidate = cast(dict[str, object], serialized["base_source_oracle_candidate"])
    assert serialized_candidate["replay_authorized"] is False


def test_named_finlex_presentation_witness_owns_parenthetical_residual() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1995/370",
            address="section:24",
            oracle_presentation_rule_ids=(SV_ORACLE_PRESENTATION_RULE_ID,),
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["section:24", "subsection:2"],
                "left_text": "Åtgärder får vidtas innan lagen träder i kraft.",
                "right_text": (
                    "Åtgärder får vidtas innan lagen träder i kraft. "
                    "(L 370/1995 trädde i kraft enligt F 61/1996 den 1.3.1996)"
                ),
            },
        ),
    )

    row = rows[0]
    assert row.cause is SvDifferenceCause.SV_ORACLE_PRESENTATION
    assert row.oracle_presentation_rule_ids == (SV_ORACLE_PRESENTATION_RULE_ID,)
    assert row.to_dict()["oracle_presentation_rule_ids"] == [
        SV_ORACLE_PRESENTATION_RULE_ID
    ]


def test_base_source_oracle_duplicate_candidate_is_evidence_only() -> None:
    candidate = SvBaseSourceOracleDuplicateCandidate(
        source_artifact_id="base-expression:2007/1477:sv",
        source_artifact_digest="a" * 64,
        source_unit_path="section:1/subsection:2",
        oracle_unit_path="section:1/subsection:3",
        source_text_digest="b" * 64,
        oracle_text_digest="b" * 64,
        oracle_manifestation_id="finlex://sd-cons/2007/1477/swe@20110997/main.xml",
        oracle_cutoff_date="2011-08-26",
        oracle_checkpoint_proof_id="fi.oracle_checkpoint.proof.v1:2007/1477:test",
        effect_scope_digest="c" * 64,
    )
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2007/1477",
            address="section:1",
            oracle_commensurability=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
            base_source_oracle_duplicate_candidate=candidate,
        ),
        events=(
            {
                "kind": "unit_missing_left",
                "semantic_path": ["section:1", "subsection:3"],
                "right_text": "Old base wording",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_ORACLE_SUSPECT
    assert rows[0].candidate_rule_ids == (
        SV_BASE_SOURCE_ORACLE_DUPLICATE_CANDIDATE_RULE_ID,
    )
    assert rows[0].base_source_oracle_duplicate_candidate == candidate
    serialized = cast(dict[str, object], rows[0].to_dict())
    serialized_candidate = cast(
        dict[str, object], serialized["base_source_oracle_duplicate_candidate"]
    )
    assert serialized_candidate["replay_authorized"] is False

    assert (
        sv_base_source_oracle_duplicate_projection_rule(
            event_kind="unit_missing_left",
            attributions=rows,
        )
        == SV_BASE_SOURCE_ORACLE_DUPLICATE_PROJECTION_RULE_ID
    )
    assert (
        sv_base_source_oracle_duplicate_projection_rule(
            event_kind="wording_text_changed",
            attributions=rows,
        )
        is None
    )
    assert (
        sv_base_source_oracle_duplicate_projection_rule(
            event_kind="unit_missing_left",
            attributions=(),
        )
        is None
    )
    unwitnessed_rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2007/1477",
            address="section:1",
            oracle_commensurability=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
        ),
        events=(
            {
                "kind": "unit_missing_left",
                "semantic_path": ["section:1", "subsection:4"],
                "right_text": "Unproved nearby wording",
            },
        ),
    )
    assert (
        sv_base_source_oracle_duplicate_projection_rule(
            event_kind="unit_missing_left",
            attributions=(*rows, *unwitnessed_rows),
        )
        is None
    )


def test_base_source_oracle_omission_candidate_is_evidence_only() -> None:
    candidate = SvBaseSourceOracleOmissionCandidate(
        source_artifact_id="base-expression:1988/460:sv",
        source_artifact_digest="a" * 64,
        source_unit_path="section:19/subsection:2",
        replay_unit_path="section:19/subsection:3",
        source_text_digest="b" * 64,
        replay_text_digest="b" * 64,
        oracle_manifestation_id="finlex://sd-cons/1988/460/swe@20151217/main.xml",
        oracle_cutoff_date="2015-12-17",
        oracle_checkpoint_proof_id="fi.oracle_checkpoint.proof.v1:1988/460:test",
        effect_scope_digest="c" * 64,
    )
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1988/460",
            address="section:19",
            operation_action_type="renumber",
            operation_terminal_status="APPLIED_PAYLOAD_FREE",
            oracle_commensurability=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
            base_source_oracle_omission_candidate=candidate,
        ),
        events=(
            {
                "kind": "unit_missing_right",
                "semantic_path": ["section:19", "subsection:3"],
                "left_text": "Base source wording",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_ORACLE_SUSPECT
    assert rows[0].candidate_rule_ids == (
        SV_BASE_SOURCE_ORACLE_OMISSION_CANDIDATE_RULE_ID,
    )
    assert rows[0].base_source_oracle_omission_candidate == candidate
    serialized = cast(dict[str, object], rows[0].to_dict())
    serialized_candidate = cast(
        dict[str, object], serialized["base_source_oracle_omission_candidate"]
    )
    assert serialized_candidate["replay_authorized"] is False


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


def test_source_pair_contradiction_owns_payload_missing_terminal() -> None:
    """A typed FI/SV source contradiction outranks its payload-gap consequence."""

    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1988/460",
            address="section:4",
            operation_terminal_status="BLOCKED_PAYLOAD_MISSING",
            source_pathology_codes=("SOURCE.EXPRESSION_PAIR_CONTRADICTION",),
        ),
        events=(
            {
                "kind": "facet_removed",
                "semantic_path": ["section:4", "heading"],
                "left_text": "Budgeten och dess verkställighet",
                "right_text": "",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_SOURCE_EXPRESSION_CONTRADICTION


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


def test_exact_displacement_witness_classifies_one_event_without_authority() -> None:
    """An exact paired comparison witness owns only that event's cause."""

    witness = SvSegmentationDisplacementWitness(
        event_id="event-left",
        counterpart_event_id="event-right",
        normalized_text="same displaced wording",
        event_kind="unit_missing_right",
        counterpart_kind="unit_missing_left",
    )
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1992/1256",
            address="section:12",
            # A section-wide CTSF residual must not hide an exact paired
            # displacement witness for this individual structural event.
            ctsf_residuals=(
                CTSFResidual(
                    kind="CNF_UNSUPPORTED_TABLE",
                    address="section:12",
                    witness="hash/'table'",
                ),
            ),
            segmentation_displacement_witness=witness,
        ),
        events=(
            {
                "kind": "unit_missing_right",
                "semantic_path": ["section:12", "item:1"],
                "left_text": "same displaced wording",
                "event_id": "event-left",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_SEGMENTATION_ONLY
    assert rows[0].segmentation_displacement_witness == witness
    serialized = cast(dict[str, object], rows[0].to_dict())
    serialized_witness = cast(
        dict[str, object], serialized["segmentation_displacement_witness"]
    )
    assert serialized_witness["replay_authorized"] is False
    assert serialized_witness["rule_id"] == "fi.sv.segmentation_displacement.v1"


def test_displacement_witness_does_not_mask_typed_terminal_failure() -> None:
    witness = SvSegmentationDisplacementWitness(
        event_id="event-left",
        counterpart_event_id="event-right",
        normalized_text="same displaced wording",
        event_kind="unit_missing_right",
        counterpart_kind="unit_missing_left",
    )
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1992/1256",
            address="section:12",
            operation_terminal_status="BLOCKED_PAYLOAD_MISSING",
            segmentation_displacement_witness=witness,
        ),
        events=(
            {
                "kind": "unit_missing_right",
                "semantic_path": ["section:12", "item:1"],
                "left_text": "same displaced wording",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_PAYLOAD_BINDING_GAP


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


def test_unknown_terminal_status_does_not_authorize_a_family_cause() -> None:
    """Legacy-looking status text stays unresolved until a typed owner exists."""

    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1993/821",
            address="section:1",
            operation_terminal_status="LEGACY_BLOCKED_PAYLOAD_MISSING_NOTE",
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


def test_source_pair_contradiction_precedes_ctsf_residual() -> None:
    """A source contradiction is more specific than a downstream CTSF gap."""

    residual = CTSFResidual(
        kind="CNF_UNSUPPORTED_TABLE",
        address="section:1",
        witness="hash/'table'",
    )
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1993/821",
            address="section:1",
            source_pathology_codes=(
                "SOURCE.EXPRESSION_PAIR_CONTRADICTION",
            ),
            ctsf_residuals=(residual,),
        ),
        events=(
            {
                "kind": "unit_missing_left",
                "semantic_path": ["section:1", "subsection:1"],
                "left_text": "",
                "right_text": "Swedish table payload",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_SOURCE_EXPRESSION_CONTRADICTION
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
    assert rows[0].cause is SvDifferenceCause.SV_SEGMENTATION_ONLY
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


def _oracle_candidate_effect(*, effective: str) -> EffectRef:
    instrument = SourceInstrumentRef(
        instrument_id="2011/250",
        effective=effective,
    )
    provision = SourceProvisionRef(
        instrument=instrument,
        span_id="formula-1",
        text_excerpt="ändras 1 §",
        rule_id="fi.expression.effect.v1",
    )
    return EffectRef(
        effect_id="effect-2011-250-section-1",
        source_instrument=instrument,
        target_statute="2009/1182",
        target_address=LegalAddress(path=(("section", "1"),)),
        source_provision=provision,
    )


def test_exact_sv_payload_yields_evidence_only_oracle_candidate() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2009/1182",
            address="section:1",
            sv_source_manifestation_id="2011/250",
            operation_terminal_status="APPLIED_WITH_EXACT_SV_PAYLOAD",
            oracle_commensurability=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
            source_effect_witnesses=(_oracle_candidate_effect(effective="2011-04-01"),),
            oracle_cutoff_date="2011-06-17",
            oracle_checkpoint_proof_id="fi.oracle_checkpoint.proof.v1:test",
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["section:1", "subsection:1"],
                "left_text": "För undervisnings- och kulturministeriets prestationer.",
                "right_text": "För undervisningsministeriets prestationer.",
            },
        ),
    )

    row = rows[0]
    assert row.cause is SvDifferenceCause.UNCLASSIFIED
    assert row.candidate_rule_ids == (SV_ORACLE_SUSPECT_CANDIDATE_RULE_ID,)
    assert len(row.oracle_suspect_candidates) == 1
    candidate = row.oracle_suspect_candidates[0]
    assert candidate.effect_id == "effect-2011-250-section-1"
    assert candidate.source_provision_witness_id == "2011/250:formula-1"
    assert candidate.replay_authorized is False
    candidate_rows = row.to_dict()["oracle_suspect_candidates"]
    assert isinstance(candidate_rows, list)
    assert isinstance(candidate_rows[0], dict)
    candidate_row = cast(dict[str, object], candidate_rows[0])
    assert candidate_row["replay_authorized"] is False


def test_exact_sv_payload_missing_right_yields_omission_candidate() -> None:
    """An applied, scoped payload may explain an oracle-only omission.

    The structural cause remains ``SV_PAYLOAD_SHAPE_DIVERGENCE``.  The
    generic oracle candidate is an evidence row only and must not neutralize
    the missing-right event or authorize replay.
    """

    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2009/1182",
            address="section:1",
            sv_source_manifestation_id="2011/250",
            operation_terminal_status="APPLIED_WITH_EXACT_SV_PAYLOAD",
            oracle_commensurability=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
            source_pathology_codes=("SCAN.XML_INGEST_POSITIONAL_LABEL",),
            source_effect_witnesses=(_oracle_candidate_effect(effective="2011-04-01"),),
            oracle_cutoff_date="2011-06-17",
            oracle_checkpoint_proof_id="fi.oracle_checkpoint.proof.v1:test",
        ),
        events=(
            {
                "kind": "unit_missing_right",
                "semantic_path": ["section:1", "subsection:1"],
                "left_text": "1. Swedish payload applied by the typed effect.",
                "right_text": "",
            },
        ),
    )

    row = rows[0]
    assert row.cause is SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE
    assert row.candidate_rule_ids == (SV_ORACLE_SUSPECT_CANDIDATE_RULE_ID,)
    assert len(row.oracle_suspect_candidates) == 1
    candidate = row.oracle_suspect_candidates[0]
    assert candidate.effect_id == "effect-2011-250-section-1"
    assert candidate.replay_authorized is False


def test_shape_omission_without_exact_applied_payload_stays_unqualified() -> None:
    """A structural omission without a terminal proof is not a candidate."""

    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2009/1182",
            address="section:1",
            sv_source_manifestation_id="2011/250",
            operation_terminal_status="BLOCKED_PAYLOAD_MISSING",
            oracle_commensurability=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
            source_pathology_codes=("SCAN.XML_INGEST_POSITIONAL_LABEL",),
            source_effect_witnesses=(_oracle_candidate_effect(effective="2011-04-01"),),
            oracle_cutoff_date="2011-06-17",
            oracle_checkpoint_proof_id="fi.oracle_checkpoint.proof.v1:test",
        ),
        events=(
            {
                "kind": "unit_missing_right",
                "semantic_path": ["section:1", "subsection:1"],
                "left_text": "1. Swedish payload unavailable to replay.",
                "right_text": "",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_PAYLOAD_BINDING_GAP
    assert rows[0].oracle_suspect_candidates == ()
    assert rows[0].candidate_rule_ids == ()


def test_oracle_candidate_rejects_misjoined_effect_scope() -> None:
    """A witness for another section cannot explain this event."""

    effect = replace(
        _oracle_candidate_effect(effective="2011-04-01"),
        target_address=LegalAddress(path=(("section", "2"),)),
    )
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2009/1182",
            address="section:1",
            sv_source_manifestation_id="2011/250",
            operation_terminal_status="APPLIED_WITH_EXACT_SV_PAYLOAD",
            oracle_commensurability=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
            source_effect_witnesses=(effect,),
            oracle_cutoff_date="2011-06-17",
            oracle_checkpoint_proof_id="fi.oracle_checkpoint.proof.v1:test",
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["section:1", "subsection:1"],
                "left_text": "old wording",
                "right_text": "new wording",
            },
        ),
    )

    assert rows[0].oracle_suspect_candidates == ()
    assert rows[0].candidate_rule_ids == ()


def test_oracle_candidate_rejects_effect_after_proved_cutoff() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2009/1182",
            address="section:1",
            sv_source_manifestation_id="2011/250",
            operation_terminal_status="APPLIED_WITH_EXACT_SV_PAYLOAD",
            oracle_commensurability=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
            source_effect_witnesses=(_oracle_candidate_effect(effective="2011-07-01"),),
            oracle_cutoff_date="2011-06-17",
            oracle_checkpoint_proof_id="fi.oracle_checkpoint.proof.v1:test",
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["section:1", "subsection:1"],
                "left_text": "old wording",
                "right_text": "new wording",
            },
        ),
    )

    # The future effect is not an oracle-suspect candidate: the effect was not
    # legally active at the checkpoint.  It is nevertheless a proved temporal
    # explanation for this event and must not fall into UNCLASSIFIED.
    assert rows[0].cause is SvDifferenceCause.SV_ORACLE_NEWER
    assert rows[0].candidate_rule_ids == ()
    assert rows[0].oracle_suspect_candidates == ()


def test_oracle_candidate_requires_terminal_source_manifestation_witness() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2009/1182",
            address="section:1",
            operation_terminal_status="APPLIED_WITH_EXACT_SV_PAYLOAD",
            oracle_commensurability=OracleCommensurabilityStatus.EXACT_COMMENSURATE,
            source_effect_witnesses=(_oracle_candidate_effect(effective="2011-04-01"),),
            oracle_cutoff_date="2011-06-17",
            oracle_checkpoint_proof_id="fi.oracle_checkpoint.proof.v1:test",
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["section:1", "subsection:1"],
                "left_text": "old wording",
                "right_text": "new wording",
            },
        ),
    )

    assert rows[0].candidate_rule_ids == ()
    assert rows[0].oracle_suspect_candidates == ()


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


def test_positional_label_keeps_minimal_typo_as_source_candidate() -> None:
    left = (
        "Medlem av statsrådet erhåller ett arvode, som motsvarar det sammanlagda "
        "beloppet av till innehavare av statens tjänst eller befattning i högsta "
        "avlöningsklassen för tiden utgående grundlön och fem ålderstillagg. "
        "Statsministern erhåller likväl ovan avsett arvode med förhöjning."
    )
    right = left.replace("ålderstillagg", "ålderstillägg")
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1955/229",
            address="section:1/subsection:1",
            source_pathology_codes=("SCAN.XML_INGEST_POSITIONAL_LABEL",),
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["section:1", "subsection:1"],
                "left_text": left,
                "right_text": right,
            },
        ),
    )

    # The importer label is not promoted to a typo cause.  It only permits
    # the exact-text candidate to reach the correction census.
    assert rows[0].cause is SvDifferenceCause.UNCLASSIFIED
    assert rows[0].candidate_rule_ids == (SV_SOURCE_TYPO_CANDIDATE_RULE_ID,)


def test_proved_expression_seam_does_not_block_typo_candidate() -> None:
    left = (
        "Bestämmelser om transport gäller enligt den internationella regel som "
        "fastställts för ändamålet och ska tillämpas på varje berörd transport."
    )
    right = left.replace("transport", "transpor")
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1992/1256",
            address="chapter:4/section:30",
            source_pathology_codes=(
                "SCAN.XML_INGEST_POSITIONAL_LABEL",
                "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION:proved",
                "fi.payload_binding.unscoped_scope_reconciled.v1",
            ),
        ),
        events=({"kind": "wording_text_changed", "left_text": left, "right_text": right},),
    )

    assert rows[0].cause is SvDifferenceCause.UNCLASSIFIED
    assert rows[0].candidate_rule_ids == (SV_SOURCE_TYPO_CANDIDATE_RULE_ID,)


def test_proved_expression_projection_reclassifies_structural_pair_shape() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1992/1256",
            address="chapter:6/section:94",
            source_pathology_codes=(
                "SOURCE.EXPRESSION_PAIR_STRUCTURE_DIVERGENCE",
                "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION:proved",
            ),
        ),
        events=(
            {
                "kind": "unit_missing_right",
                "semantic_path": ["section:94", "subsection:1"],
                "left_text": "payload",
                "right_text": "",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE


def test_proved_expression_projection_does_not_explain_wording() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1992/1256",
            address="chapter:6/section:94",
            source_pathology_codes=(
                "SOURCE.EXPRESSION_PAIR_STRUCTURE_DIVERGENCE",
                "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION:proved",
            ),
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["section:94", "subsection:1"],
                "left_text": "old wording",
                "right_text": "new wording",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.UNCLASSIFIED


def test_reconciled_expression_shape_with_empty_wording_witness_is_shape_gap() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1992/1256",
            address="chapter:6/section:63",
            source_pathology_codes=(
                "SCAN.XML_INGEST_POSITIONAL_LABEL",
                "SOURCE.EXPRESSION_PAIR_STRUCTURE_DIVERGENCE",
                "SOURCE.EXPRESSION_PAIR_STRUCTURE_RECONCILED",
            ),
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["section:63", "subsection:3"],
                "left_text": "",
                "right_text": "3. A structurally projected Swedish subsection.",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_PAYLOAD_SHAPE_DIVERGENCE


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
    assert wording[0].cause is SvDifferenceCause.UNCLASSIFIED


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


def test_timeline_export_authority_pathology_is_not_sv_target_gap() -> None:
    """A FI export proof frontier must not masquerade as SV target failure."""

    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2010/290",
            address="chapter:9/section:85b",
            source_pathology_codes=("FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",),
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["chapter:9", "section:85b"],
                "left_text": "replay",
                "right_text": "oracle",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.FI_TIMELINE_EXPORT_AUTHORITY_GAP
    assert rows[0].cause is not SvDifferenceCause.SV_TARGET_BINDING_GAP


def test_timeline_authority_witness_beats_positional_label_for_wording() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2010/290",
            address="chapter:9/section:85b",
            source_pathology_codes=(
                "SCAN.XML_INGEST_POSITIONAL_LABEL",
                "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",
            ),
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["chapter:9", "section:85b"],
                "left_text": "replay",
                "right_text": "oracle",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.FI_TIMELINE_EXPORT_AUTHORITY_GAP


def test_timeline_authority_witness_beats_pair_shape_for_structure() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1995/849",
            address="chapter:5/section:32a",
            source_pathology_codes=(
                "SOURCE.EXPRESSION_PAIR_STRUCTURE_DIVERGENCE",
                "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",
            ),
        ),
        events=(
            {
                "kind": "unit_missing_left",
                "semantic_path": ["section:32a"],
                "left_text": "",
                "right_text": "payload",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.FI_TIMELINE_EXPORT_AUTHORITY_GAP


def test_blocked_relabel_wave_missing_declared_insert_is_source_contradiction() -> None:
    """A source-declared new slot with no typed payload stays source residual."""

    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="1987/320",
            address="section:34/subsection:3",
            source_pathology_codes=(
                "APPLY.ATOMIC_SUBSECTION_RELABEL_WAVE_BLOCKED:"
                "fi.atomic_subsection_relabel_wave.v1."
                "vacated_source_insert_missing_or_ambiguous",
                "FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",
            ),
        ),
        events=(
            {
                "kind": "unit_missing_left",
                "semantic_path": ["section:34", "subsection:3"],
                "left_text": "",
                "right_text": "source payload",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_SOURCE_EXPRESSION_CONTRADICTION


def test_typed_payload_free_repeal_witness_owns_tombstone_presentation() -> None:
    instrument = SourceInstrumentRef(instrument_id="2011/535", effective="2012-01-01")
    repeal = EffectRef(
        effect_id="effect-repeal-16",
        source_instrument=instrument,
        target_statute="2002/197",
        target_address=LegalAddress(
            path=(("chapter", "3"), ("section", "16")),
        ),
        source_provision=SourceProvisionRef(
            instrument=instrument,
            span_id="repeal-16",
            rule_id="fi.legal_operation.repeal_effect_declaration",
        ),
    )
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2002/197",
            address="chapter:3/section:16",
            source_pathology_codes=("FI_TIMELINE_EXPORT_AUTHORITY_UNRESOLVED",),
            source_effect_witnesses=(repeal,),
        ),
        events=(
            {
                "kind": "unit_missing_left",
                "semantic_path": ["section:16"],
                "left_text": "",
                "right_text": "16 §",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_TOMBSTONE_PRESENTATION


def test_pure_item_repeal_path_owns_empty_wording_placeholder() -> None:
    """Injected item-repeal witnesses explain an empty replay wording unit."""

    instrument = SourceInstrumentRef(instrument_id="2009/1050", effective="2010-01-01")
    repeal = EffectRef(
        effect_id="fi-effect:2009/1050:pure_item_repeal_7_2_3_2009/1050",
        source_instrument=instrument,
        target_statute="2007/570",
        target_address=LegalAddress(
            path=(
                ("chapter", "2"),
                ("section", "7"),
                ("subsection", "2"),
                ("paragraph", "3"),
            ),
        ),
        source_provision=SourceProvisionRef(
            instrument=instrument,
            span_id="pure_item_repeal_7_2_3_2009/1050",
            path=("pure_item_repeal_7_2_3_2009/1050",),
            rule_id="fi.legal_operation.effect_declaration",
        ),
    )
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2007/570",
            address="chapter:2/section:7",
            source_effect_witnesses=(repeal,),
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": [
                    "section:7",
                    "subsection:2",
                    "item:3",
                ],
                "left_text": "",
                "right_text": "handikappbidrag med högsta belopp",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_TOMBSTONE_PRESENTATION


def test_pure_item_repeal_does_not_mask_nonempty_wording_change() -> None:
    """A repeal witness alone does not explain a substantive left wording."""

    instrument = SourceInstrumentRef(instrument_id="2009/1050", effective="2010-01-01")
    repeal = EffectRef(
        effect_id="pure-item-repeal",
        source_instrument=instrument,
        target_statute="2007/570",
        target_address=LegalAddress(
            path=(("section", "7"), ("subsection", "2"), ("paragraph", "3")),
        ),
        source_provision=SourceProvisionRef(
            instrument=instrument,
            span_id="pure-item-repeal",
            path=("pure_item_repeal_7_2_3_2009/1050",),
            rule_id="fi.legal_operation.effect_declaration",
        ),
    )
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2007/570",
            address="section:7",
            source_effect_witnesses=(repeal,),
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["section:7", "subsection:2", "item:3"],
                "left_text": "replay wording",
                "right_text": "oracle wording",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.UNCLASSIFIED


def test_subsection_rebound_pathology_remains_sv_target_gap() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2010/290",
            address="chapter:9/section:85b",
            source_pathology_codes=("SUBSECTION_TARGET_REBOUND",),
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["chapter:9", "section:85b"],
                "left_text": "replay",
                "right_text": "oracle",
            },
        ),
    )

    assert rows[0].cause is SvDifferenceCause.SV_TARGET_BINDING_GAP


def test_scope_witness_beats_positional_label_for_wording() -> None:
    rows = attribute_sv_difference_events(
        evidence=SvDifferenceEvidence(
            work_id="2010/290",
            address="chapter:9/section:85b",
            source_pathology_codes=(
                "SCAN.XML_INGEST_POSITIONAL_LABEL",
                "SUBSECTION_TARGET_REBOUND",
            ),
        ),
        events=(
            {
                "kind": "wording_text_changed",
                "semantic_path": ["chapter:9", "section:85b"],
                "left_text": "replay",
                "right_text": "oracle",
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
