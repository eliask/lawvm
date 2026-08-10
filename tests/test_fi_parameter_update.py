"""Parser-owned FI parameter evidence tests."""

from __future__ import annotations

from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource, TextPatchSpec, TextSelector
from lawvm.core.provenance import SourceAnchor
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.core.semantic_types import StructuralAction, TextPatchKindEnum
from lawvm.finland.johtolause import (
    extract_legal_ops_from_parse_result,
    parse_clause,
)
from lawvm.finland.fi_fi_attribution import build_fi_fi_replay_evidence
from lawvm.finland.process_acquisition import FiSourceWitnessProjection
from lawvm.finland.parameter_update import (
    FI_PARAMETER_UPDATE_PARSER_RULE_ID,
    parameter_update_spec_for_text_patch,
)
from lawvm.substrate.source import (
    Availability,
    Locator,
    SourceLocatorRef,
    SourceManifestation,
    SourceRecord,
    SourceRole,
    SourceUnit,
)


def _patch(before: str, after: str) -> TextPatchSpec:
    return TextPatchSpec(
        kind=TextPatchKindEnum.REPLACE,
        selector=TextSelector(match_text=before),
        replacement=after,
    )


def test_parameter_parser_owns_exact_grouped_quantity_pair() -> None:
    spec = parameter_update_spec_for_text_patch(_patch("2 500 000", "2 700 000"))

    assert spec is not None
    assert spec.rule_id == FI_PARAMETER_UPDATE_PARSER_RULE_ID
    assert spec.kind == "quantity"
    assert spec.before_value == "2500000"
    assert spec.after_value == "2700000"
    assert len(spec.source_clause_digest) == 64


def test_parameter_parser_owns_exact_date_and_modality_pairs() -> None:
    date_spec = parameter_update_spec_for_text_patch(_patch("1.1.2023", "2.1.2023"))
    modality_spec = parameter_update_spec_for_text_patch(_patch("saa", "ei saa"))

    assert date_spec is not None and date_spec.kind == "date"
    assert date_spec.before_value == "2023-01-01"
    assert date_spec.after_value == "2023-01-02"
    assert modality_spec is not None and modality_spec.kind == "modality"


def test_parameter_parser_does_not_promote_partial_or_deleted_values() -> None:
    assert parameter_update_spec_for_text_patch(_patch("2 500 000 euroa", "2 700 000 euroa")) is None
    assert parameter_update_spec_for_text_patch(
        TextPatchSpec(
            kind=TextPatchKindEnum.DELETE,
            selector=TextSelector(match_text="2 500 000"),
        )
    ) is None


def test_clause_ingress_carries_parameter_fact_on_typed_text_amend() -> None:
    result = parse_clause(
        '5 §:n 1 momentin sana "2 500 000" korvataan sanalla "2 700 000"'
    )
    operations = extract_legal_ops_from_parse_result(result)

    assert len(operations) == 1
    assert operations[0].parameter_update is not None
    assert operations[0].parameter_update.kind == "quantity"
    assert operations[0].target.leaf_kind() == "section"


def test_replay_evidence_promotes_only_anchored_parameter_operation() -> None:
    statute_id = "2020/1"
    source_record = SourceRecord(
        jurisdiction="fi",
        keeper="farchive",
        logical_kind="amendment",
        logical_key=statute_id,
    )
    manifestation = SourceManifestation(
        source_record_id=source_record.source_record_id,
        raw_witness_hash="sha256:" + "0" * 64,
        media_type="application/xml",
        fetched_at="test",
        locator=Locator(scheme="farchive", value=statute_id, byte_count=10),
        availability=Availability.AVAILABLE_IN_BUNDLE,
    )
    source_unit = SourceUnit(
        manifestation_id=manifestation.manifestation_id,
        source_record_id=source_record.source_record_id,
        work_id=statute_id,
        source_role=SourceRole.AMENDMENT,
        extraction_profile="test",
        canonical_text="x",
        source_locator=SourceLocatorRef(
            jurisdiction="fi",
            artifact_kind="amendment_xml",
            source_id=statute_id,
            quote_hash="sha256:" + "1" * 64,
            normalization_policy="test",
        ),
    )
    lane = SourceLaneSelectionEvidence(
        rule_id="test.lane",
        phase="acquire",
        reason="test",
        selected_lane="farchive",
        selected_locator=statute_id,
        attempts=(
            SourceLaneAttempt(
                lane="farchive",
                locator=statute_id,
                lane_attempt_status="selected",
            ),
        ),
    )
    projection = FiSourceWitnessProjection(
        source_statute=statute_id,
        record=SourceWitnessRecord(
            source_record=source_record,
            source_unit=source_unit,
            manifestation=manifestation,
            lane_selection=lane,
        ),
    )
    patch = _patch("2 500 000", "2 700 000")
    operation = LegalOperation(
        op_id="op1",
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "5"),)),
        text_patch=patch,
        source=OperationSource(
            statute_id=statute_id,
            source_anchor=SourceAnchor(
                source_artifact_id=statute_id,
                byte_offset=0,
                byte_len=1,
                quote_hash="sha256:" + "2" * 64,
            ),
        ),
        parameter_update=parameter_update_spec_for_text_patch(patch),
    )

    evidence = build_fi_fi_replay_evidence(
        (operation,),
        (),
        source_witnesses=(projection,),
    )

    assert len(evidence.parameter_source_proofs) == 1
    assert evidence.parameter_source_proofs[0].parameter_kind == "quantity"
    assert evidence.parameter_source_proofs[0].source_anchor_present is True
