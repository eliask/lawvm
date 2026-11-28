"""Source-plane tests for detached Finland physical occurrences."""

import hashlib
import os
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.promotion_chain_carriers.source_set import SourceWitnessRecord
from lawvm.core.source_lane import SourceLaneAttempt, SourceLaneSelectionEvidence
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.core.text_instruction_scope import canonical_text_hash
from lawvm.finland.corpus import get_corpus
from lawvm.finland.johtolause.api import parse_clause
from lawvm.finland.johtolause.api import ClauseParserEvidenceTape
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionPopulation,
    SourceExpressionPopulationRequest,
)
from lawvm.finland.metadata import (
    FinlandOperativeClauseSelection,
    get_johtolause,
    get_johtolause_source_selection_from_tree,
)
from lawvm.finland.source_coordinate_provenance import (
    FinlandSourceByteSpan,
    FinlandSourceCoordinateCoverage,
    FinlandSourceCoordinateObservation,
    FinlandSourceCoordinateStatus,
    FinlandSourceCoordinateTerminal,
    FinlandSourceCoordinateTerminalCode,
    build_finland_source_coordinate_provenance,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FINLAND_SOURCE_MAX_CROSSWALK_NODES,
    FINLAND_SOURCE_MAX_CROSSWALK_TARGETS,
    FinlandPhysicalOccurrenceDisposition,
    FinlandSourceCrosswalkObservation,
    FinlandSourcePhysicalOccurrenceProfile,
    FinlandSourcePhysicalOccurrenceProfileValidation,
    FinlandSourceOccurrenceError,
    FinlandSourceFormulaOccurrenceProfile,
    FinlandSourceFormulaOccurrenceAccount,
    FinlandSourceStructuralAnchor,
    FinlandSourceXmlPhysicalSpan,
    build_finland_source_formula_occurrence as _production_build_formula_occurrence,
    build_physical_occurrence,
    build_source_revision_occurrences_from_ir,
    extract_xml_physical_spans,
    verify_physical_occurrence,
)
from lawvm.finland.statute import StatuteContext
import lawvm.finland.source_revision_physical_occurrence as source_module
import lawvm.finland.statute as statute_module
from lawvm.substrate.source import (
    Availability,
    LogicalKind,
    Locator,
    SourceLocatorRef,
    SourceManifestation,
    SourceRecord,
    SourceRole,
    SourceUnit,
)

def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


_FORMULA_STATUTE_ID = "2026/87"
_FORMULA_CLAUSE = "muutetaan asetuksen (127/2023) 3 ja 4 § seuraavasti:"


@dataclass(frozen=True, slots=True)
class _FormulaInputs:
    witness: SourceWitnessRecord
    observation: FinlandSourceCoordinateObservation
    selection: FinlandOperativeClauseSelection
    parser_evidence: ClauseParserEvidenceTape
    source_expression_population: SourceExpressionPopulation


def _formula_xml(clause: str = _FORMULA_CLAUSE) -> bytes:
    return (
        "<root><act><preamble><formula name=\"enactingClause\"><blockContainer>"
        f"<block name=\"substitutions\">{clause}</block>"
        "</blockContainer></formula></preamble></act>"
        "<docTitle>3 ja 4 §</docTitle></root>"
    ).encode()


def _formula_witness(
    raw: bytes,
    statute_id: str = _FORMULA_STATUTE_ID,
    canonical_text: str | None = None,
) -> SourceWitnessRecord:
    digest = _digest(raw)
    locator = f"finlex://source/{statute_id}"
    record = SourceRecord(
        jurisdiction="fi",
        keeper="test-farchive",
        logical_kind=LogicalKind.ACT_XML,
        logical_key=statute_id,
        work_id_hint=statute_id,
    )
    manifestation = SourceManifestation(
        source_record_id=record.source_record_id(),
        raw_witness_hash=digest,
        media_type="application/xml",
        fetched_at="not-recorded",
        locator=Locator("farchive", locator, len(raw)),
        availability=Availability.AVAILABLE_IN_BUNDLE,
    )
    unit = SourceUnit(
        manifestation_id=manifestation.manifestation_id(),
        source_record_id=record.source_record_id(),
        work_id=statute_id,
        source_role=SourceRole.AMENDMENT,
        extraction_profile="fi_test_amendment_xml",
        canonical_text=raw.decode("utf-8") if canonical_text is None else canonical_text,
        source_locator=SourceLocatorRef(
            jurisdiction="fi",
            artifact_kind="amendment_xml",
            source_id=statute_id,
            quote_hash=canonical_text_hash(
                raw.decode("utf-8") if canonical_text is None else canonical_text
            ),
            normalization_policy="whole_xml_test_witness",
        ),
    )
    lane = SourceLaneSelectionEvidence(
        rule_id="fi.test.source_witness",
        phase="acquire",
        reason="test source lane supplied the selected amendment bytes",
        selected_lane="test-farchive",
        selected_locator=locator,
        attempts=(
            SourceLaneAttempt(
                lane="test-farchive",
                locator=locator,
                lane_attempt_status="selected",
            ),
        ),
    )
    return SourceWitnessRecord(
        source_record=record,
        source_unit=unit,
        manifestation=manifestation,
        lane_selection=lane,
    )


def _formula_inputs(
    raw: bytes,
    clause: str = _FORMULA_CLAUSE,
    canonical_text: str | None = None,
) -> _FormulaInputs:
    witness = _formula_witness(raw, canonical_text=canonical_text)
    selection = get_johtolause_source_selection_from_tree(parse_corpus_xml(raw))
    parsed = parse_clause(
        clause,
        statute_id=_FORMULA_STATUTE_ID,
        source_expression_request=SourceExpressionPopulationRequest.exact_whole_section_replace(
            statute_id=_FORMULA_STATUTE_ID,
        ),
    )
    assert parsed.parser_evidence is not None
    assert parsed.source_expression_population is not None
    observation = build_finland_source_coordinate_provenance(
        raw_bytes=raw,
        statute_id=_FORMULA_STATUTE_ID,
        source_witness=witness,
        selection=selection,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )
    return _FormulaInputs(
        witness=witness,
        observation=observation,
        selection=selection,
        parser_evidence=parsed.parser_evidence,
        source_expression_population=parsed.source_expression_population,
    )


def _formula_observation(
    raw: bytes,
    clause: str = _FORMULA_CLAUSE,
    canonical_text: str | None = None,
) -> tuple[SourceWitnessRecord, FinlandSourceCoordinateObservation]:
    inputs = _formula_inputs(raw, clause=clause, canonical_text=canonical_text)
    return inputs.witness, inputs.observation


def build_finland_source_formula_occurrence(
    *,
    profile: FinlandSourceFormulaOccurrenceProfile,
    source_witness: SourceWitnessRecord,
    coordinate_observation: FinlandSourceCoordinateObservation,
    raw_bytes: bytes | None,
    producer_raw: bytes | None = None,
    clause: str = _FORMULA_CLAUSE,
    canonical_text: str | None = None,
) -> FinlandSourceFormulaOccurrenceAccount:
    producer_source = producer_raw if producer_raw is not None else raw_bytes
    if type(producer_source) is not bytes:
        raise AssertionError("formula tests need producer bytes even for unavailable input")
    inputs = _formula_inputs(
        producer_source,
        clause=clause,
        canonical_text=canonical_text,
    )
    return _production_build_formula_occurrence(
        profile=profile,
        source_witness=source_witness,
        coordinate_observation=coordinate_observation,
        raw_bytes=raw_bytes,
        selection=inputs.selection,
        parser_evidence=inputs.parser_evidence,
        source_expression_population=inputs.source_expression_population,
    )


def test_real_base_source_spans_use_raw_byte_boundaries() -> None:
    raw = get_corpus().read_source("2023/127")
    assert raw is not None
    spans = extract_xml_physical_spans(raw, labels={"3 §", "4 §"})
    assert [(span.label, span.byte_offset, span.byte_len) for span in spans] == [
        ("3 §", 5828, 1018),
        ("4 §", 6863, 1058),
    ]
    assert _digest(raw[5828:6846]) == (
        "sha256:9230419c693680647f5ee89f5e613625e15becb6705269181e1c7e333a8d5e47"
    )
    assert _digest(raw[6863:7921]) == (
        "sha256:fad7b30aa2af22fcef4b0c00dbba77c38222ed341f5f496bb302fc64023cb315"
    )


def test_real_xml_to_ir_crosswalk_closes_two_detached_rows() -> None:
    raw = get_corpus().read_source("2023/127")
    assert raw is not None
    context = StatuteContext.from_xml(raw)

    bindings: dict[int, tuple[IRNode, tuple[tuple[str, str], ...]]] = {}

    def walk(node: IRNode, path: tuple[tuple[str, str], ...] = ()) -> None:
        kind = str(node.kind)
        next_path = path if kind == "body" else path + ((kind, node.label or ""),)
        if kind == "section" and node.label in {"3", "4"}:
            offset = {"3": 5828, "4": 6863}[node.label]
            bindings[offset] = (node, next_path)
        for child in node.children:
            walk(child, next_path)

    walk(context.base_ir)
    rows = build_source_revision_occurrences_from_ir(
        raw_bytes=raw,
        source_coordinate_id="sha256:" + "1" * 64,
        source_revision_id=_digest(raw),
        manifestation_id="manifestation:2023/127:fi",
        source_artifact_id="2023/127",
        ir_bindings=bindings,
        extraction_profile_id="fi.akoma_ntoso.expat.v1",
        construction_family="whole_section_replace",
        occurrence_discriminators={
            5828: "base-section:3",
            6863: "base-section:4",
        },
        labels={"3 §", "4 §"},
    )
    assert len(rows) == 2
    assert all(row.is_verified for row in rows)
    assert [row.source_anchor.byte_offset for row in rows if row.source_anchor] == [5828, 6863]
    assert [row.structural_anchor.node_label for row in rows if row.structural_anchor] == ["3", "4"]


def _profile(*labels: str) -> FinlandSourcePhysicalOccurrenceProfile:
    return FinlandSourcePhysicalOccurrenceProfile(
        source_coordinate_id="sha256:" + "1" * 64,
        manifestation_id="manifestation:test",
        source_artifact_id="2023/127",
        extraction_profile_id="fi.test.parse_crosswalk.v1",
        construction_family="whole_section_replace",
        target_labels=tuple(labels),
        occurrence_discriminators=tuple(
            (label, f"source-section:{label}") for label in labels
        ),
    )


def test_parse_boundary_profile_builds_real_detached_crosswalk() -> None:
    raw = get_corpus().read_source("2023/127")
    assert raw is not None
    context = StatuteContext.from_xml(
        raw,
        source_physical_occurrence_profile=_profile("3", "4"),
    )
    rows = context.source_revision_physical_occurrences
    assert len(rows) == 2
    assert all(row.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED for row in rows)
    assert [row.source_anchor.byte_offset for row in rows if row.source_anchor] == [5828, 6863]
    assert [row.structural_anchor.address_path[-1] for row in rows if row.structural_anchor] == [
        ("section", "3"),
        ("section", "4"),
    ]
    assert [row.source_xml_path[-1] for row in rows] == [
        ("section", "2"),
        ("section", "3"),
    ]
    assert all(row.source_xml_path for row in rows)
    assert all("lxml" not in repr(row) for row in rows)
    assert all(
        isinstance(row.crosswalk_observation, FinlandSourceCrosswalkObservation)
        for row in rows
    )
    assert all(row.crosswalk_observation_root.startswith("sha256:") for row in rows)


def test_crosswalk_path_is_evidence_not_intrinsic_identity() -> None:
    raw = b"<root><section><num>3</num><p>same</p></section></root>"
    span = extract_xml_physical_spans(raw, labels={"3"})[0]
    first = build_physical_occurrence(
        raw_bytes=raw,
        source_coordinate_id="sha256:" + "1" * 64,
        source_revision_id=_digest(raw),
        manifestation_id="manifestation:test",
        source_artifact_id="test",
        span=span,
        structural_anchor=None,
        extraction_profile_id="fi.test.expat.v1",
        construction_family="whole_section_replace",
        occurrence_discriminator="section:3:body",
    )
    forged = replace(
        first,
        source_xml_path=(("root", "0"), ("section", "99")),
    )
    assert forged.physical_occurrence_id == first.physical_occurrence_id
    assert (
        verify_physical_occurrence(forged, raw_bytes=raw)
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_CROSSWALK_MISSING
    )


def test_coordinated_crosswalk_observation_rewrite_does_not_mint_identity() -> None:
    raw = get_corpus().read_source("2023/127")
    assert raw is not None
    row = StatuteContext.from_xml(
        raw,
        source_physical_occurrence_profile=_profile("3"),
    ).source_revision_physical_occurrences[0]
    assert row.crosswalk_observation is not None
    path_forged = replace(
        row,
        source_xml_path=(("akomaNtoso", "0"), ("body", "0"), ("section", "99")),
    )
    assert path_forged.physical_occurrence_id == row.physical_occurrence_id
    assert (
        verify_physical_occurrence(path_forged, raw_bytes=raw)
        is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_CROSSWALK_MISSING
    )
    altered_observation = replace(
        row.crosswalk_observation,
        semantic_ir_path=(("section", "not-3"),),
        observation_root="",
    )
    forged = replace(row, crosswalk_observation=altered_observation)
    assert forged.physical_occurrence_id == row.physical_occurrence_id
    assert forged.crosswalk_observation_root != row.crosswalk_observation_root
    assert forged.evidence_root != row.evidence_root
    assert (
        verify_physical_occurrence(forged, raw_bytes=raw)
        is FinlandPhysicalOccurrenceDisposition.CONTRADICTION
    )


def test_terminal_context_is_evidence_only_and_changes_evidence_root() -> None:
    raw = b"<root><section><num>3</num><p>same</p></section></root>"
    span = extract_xml_physical_spans(raw, labels={"3"})[0]
    row = build_physical_occurrence(
        raw_bytes=raw,
        source_coordinate_id="sha256:" + "1" * 64,
        source_revision_id=_digest(raw),
        manifestation_id="manifestation:test",
        source_artifact_id="test",
        span=span,
        structural_anchor=None,
        extraction_profile_id="fi.test.expat.v1",
        construction_family="whole_section_replace",
        occurrence_discriminator="section:3:body",
    )
    detail_changed = replace(row, detail="different terminal context")
    refs_changed = replace(row, source_evidence_refs=("source-ref:other",))
    assert detail_changed.physical_occurrence_id == row.physical_occurrence_id
    assert refs_changed.physical_occurrence_id == row.physical_occurrence_id
    assert detail_changed.evidence_root != row.evidence_root
    assert refs_changed.evidence_root != row.evidence_root
    assert (
        verify_physical_occurrence(detail_changed, raw_bytes=raw)
        is FinlandPhysicalOccurrenceDisposition.VERIFIED
    )


def test_profile_validation_classifies_target_overflow() -> None:
    labels = tuple(str(index) for index in range(FINLAND_SOURCE_MAX_CROSSWALK_TARGETS + 1))
    validation = FinlandSourcePhysicalOccurrenceProfile.try_create(
        source_coordinate_id="sha256:" + "1" * 64,
        manifestation_id="manifestation:test",
        source_artifact_id="test",
        extraction_profile_id="fi.test.profile.v1",
        construction_family="whole_section_replace",
        target_labels=labels,
        occurrence_discriminators=tuple((label, f"section:{label}") for label in labels),
    )
    assert isinstance(validation, FinlandSourcePhysicalOccurrenceProfileValidation)
    assert validation.profile is None
    assert validation.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_PROFILE_INVALID
    assert validation.is_valid is False


def test_crosswalk_node_overflow_is_typed_and_does_not_raise() -> None:
    raw = b"<root><section><num>3</num></section></root>"
    sink = source_module.FinlandSourceCrosswalkSink(raw_bytes=raw, profile=_profile("3"))
    node = IRNode(kind=IRNodeKind.SECTION, label="3")
    for index in range(FINLAND_SOURCE_MAX_CROSSWALK_NODES + 1):
        sink.observe_node(
            source_local_name="section",
            source_label="3",
            node=node,
            parser_structural_path=(("section", str(index)),),
            source_xml_path=(("root", "0"), ("section", str(index))),
        )
    rows = sink.finalize(IRNode(kind=IRNodeKind.BODY))
    assert len(rows) == 1
    assert rows[0].disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_RESOURCE_LIMIT
    assert "4096" in rows[0].detail


def test_statute_context_guard_liveness_for_crosswalk_overflow(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = (
        b"<akomaNtoso><docNumber>2023/127</docNumber><body>"
        b"<section><num>3</num></section><section><num>4</num></section>"
        b"</body></akomaNtoso>"
    )
    monkeypatch.setattr(source_module, "FINLAND_SOURCE_MAX_CROSSWALK_NODES", 1)
    context = StatuteContext.from_xml(
        raw,
        source_physical_occurrence_profile=_profile("3", "4"),
    )
    assert [
        row.disposition for row in context.source_revision_physical_occurrences
    ] == [
        FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_RESOURCE_LIMIT,
        FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_RESOURCE_LIMIT,
    ]


def test_absent_profile_preserves_default_context_value() -> None:
    raw = b"<akomaNtoso><docNumber>2023/127</docNumber><body><section><num>3</num><p>x</p></section></body></akomaNtoso>"
    implicit = StatuteContext.from_xml(raw)
    explicit_none = StatuteContext.from_xml(
        raw,
        source_physical_occurrence_profile=None,
    )
    assert implicit.base_ir == explicit_none.base_ir
    assert implicit.source_revision_physical_occurrences == ()
    assert explicit_none.source_revision_physical_occurrences == ()


def test_profile_retains_ambiguous_same_shape_source_rows() -> None:
    raw = (
        b"<akomaNtoso><docNumber>2023/127</docNumber><body>"
        b"<hcontainer><section><num>3</num><p>x</p></section></hcontainer>"
        b"<hcontainer><section><num>3</num><p>x</p></section></hcontainer>"
        b"</body></akomaNtoso>"
    )
    context = StatuteContext.from_xml(
        raw,
        source_physical_occurrence_profile=_profile("3"),
    )
    rows = context.source_revision_physical_occurrences
    assert len(rows) == 2
    assert all(
        row.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_AMBIGUOUS
        for row in rows
    )
    assert all(row.source_anchor is not None for row in rows)


def test_profile_closes_missing_target_as_typed_terminal() -> None:
    raw = b"<akomaNtoso><docNumber>2023/127</docNumber><body><section><num>3</num></section></body></akomaNtoso>"
    context = StatuteContext.from_xml(
        raw,
        source_physical_occurrence_profile=_profile("4"),
    )
    assert len(context.source_revision_physical_occurrences) == 1
    row = context.source_revision_physical_occurrences[0]
    assert row.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_ANCHOR_UNAVAILABLE
    assert row.source_anchor is None


def test_profile_withholds_nested_wrapper_and_supplement_sections() -> None:
    nested = b"<akomaNtoso><docNumber>2023/127</docNumber><body><division><section><num>3</num></section></division></body></akomaNtoso>"
    nested_context = StatuteContext.from_xml(
        nested,
        source_physical_occurrence_profile=_profile("3"),
    )
    assert nested_context.source_revision_physical_occurrences[0].disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD

    supplement = b"<akomaNtoso><docNumber>2023/127</docNumber><body><appendix><section><num>3</num></section></appendix></body></akomaNtoso>"
    supplement_context = StatuteContext.from_xml(
        supplement,
        source_physical_occurrence_profile=_profile("3"),
    )
    assert supplement_context.source_revision_physical_occurrences[0].disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_WITHHELD


def test_profile_uses_operational_body_bytes_for_paired_sources() -> None:
    metadata = b"<akomaNtoso><docNumber>2023/127</docNumber><docTitle>meta</docTitle><body/></akomaNtoso>"
    body = b"<akomaNtoso><body><section><num>3</num><p>body</p></section></body></akomaNtoso>"
    context = StatuteContext.from_xml_with_body_source(
        metadata,
        body,
        source_physical_occurrence_profile=_profile("3"),
    )
    row = context.source_revision_physical_occurrences[0]
    assert row.source_anchor is not None
    assert row.source_anchor.source_artifact_id == "2023/127"
    assert row.source_anchor.quote_hash == _digest(body[row.source_anchor.byte_offset : row.source_anchor.byte_offset + row.source_anchor.byte_len])
    assert context.operative_body_xml_bytes == body


def test_profile_retains_scan_failure_as_unavailable_terminal() -> None:
    raw = b'<!DOCTYPE root [<!ENTITY x "bad">]><akomaNtoso><docNumber>2023/127</docNumber><body><section><num>3</num></section></body></akomaNtoso>'
    context = StatuteContext.from_xml(
        raw,
        source_physical_occurrence_profile=_profile("3"),
    )
    row = context.source_revision_physical_occurrences[0]
    assert row.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_UNAVAILABLE
    assert row.source_anchor is None


def test_profile_withholds_when_normalization_rebuilds_target(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = b"<akomaNtoso><docNumber>2023/127</docNumber><body><section><num>3</num><p>x</p></section></body></akomaNtoso>"

    def rebuild(node: IRNode) -> IRNode:
        return IRNode(
            kind=node.kind,
            label=node.label,
            text=node.text,
            attrs=node.attrs,
            children=tuple(rebuild(child) for child in node.children),
        )

    monkeypatch.setattr(
        statute_module,
        "normalize_source_ir",
        lambda ir, statute_id, *, profile: (rebuild(ir), []),
    )
    context = StatuteContext.from_xml(
        raw,
        source_physical_occurrence_profile=_profile("3"),
    )
    assert context.source_revision_physical_occurrences[0].disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_CROSSWALK_MISSING


def test_sidecar_is_reproducible_and_does_not_use_path_as_identity() -> None:
    raw = b"<root><section><num>3</num><p>same</p></section></root>"
    span = extract_xml_physical_spans(raw, labels={"3"})[0]
    node = IRNode(
        kind=IRNodeKind.SECTION,
        label="3",
        children=(IRNode(kind=IRNodeKind.P, text="same"),),
    )
    structural = FinlandSourceStructuralAnchor.from_node(
        node,
        address_path=(("body", ""), ("section", "3")),
    )
    first = build_physical_occurrence(
        raw_bytes=raw,
        source_coordinate_id="sha256:" + "1" * 64,
        source_revision_id=_digest(raw),
        manifestation_id="manifestation:2023/127:fi",
        source_artifact_id="2023/127",
        span=span,
        structural_anchor=structural,
        extraction_profile_id="fi.akoma_ntoso.expat.v1",
        construction_family="whole_section_replace",
        occurrence_discriminator="section:3:body",
    )
    second = build_physical_occurrence(
        raw_bytes=raw,
        source_coordinate_id="sha256:" + "1" * 64,
        source_revision_id=_digest(raw),
        manifestation_id="manifestation:2023/127:fi",
        source_artifact_id="2023/127",
        span=span,
        structural_anchor=structural,
        extraction_profile_id="fi.akoma_ntoso.expat.v1",
        construction_family="whole_section_replace",
        occurrence_discriminator="section:3:body",
    )
    assert first == second
    assert first.is_verified
    assert first.authorizes_mutation is False
    assert verify_physical_occurrence(first, raw_bytes=raw, node=node) is FinlandPhysicalOccurrenceDisposition.VERIFIED
    assert first.source_anchor is not None
    with pytest.raises(AttributeError):
        first.__setattr__("source_evidence_refs", ("mutable",))


def test_equal_text_at_distinct_verified_spans_remains_distinct() -> None:
    raw = b"<root><section><num>3</num><p>x</p></section><section><num>3</num><p>x</p></section></root>"
    spans = extract_xml_physical_spans(raw, labels={"3"})
    assert len(spans) == 2
    def build(span: FinlandSourceXmlPhysicalSpan):
        return build_physical_occurrence(
            raw_bytes=raw,
            source_coordinate_id="sha256:" + "1" * 64,
            source_revision_id=_digest(raw),
            manifestation_id="manifestation:test",
            source_artifact_id="test",
            span=span,
            structural_anchor=None,
            extraction_profile_id="fi.test.expat.v1",
            construction_family="whole_section_replace",
            occurrence_discriminator="section:3:body",
        )

    first = build(spans[0])
    second = build(spans[1])
    assert first.physical_occurrence_id != second.physical_occurrence_id


def test_missing_discriminator_is_blocking_and_tamper_is_fail_closed() -> None:
    raw = b"<root><section><num>3</num></section></root>"
    span = extract_xml_physical_spans(raw, labels={"3"})[0]
    occurrence = build_physical_occurrence(
        raw_bytes=raw,
        source_coordinate_id="sha256:" + "1" * 64,
        source_revision_id=_digest(raw),
        manifestation_id="manifestation:test",
        source_artifact_id="test",
        span=span,
        structural_anchor=None,
        extraction_profile_id="fi.test.expat.v1",
        construction_family="whole_section_replace",
        occurrence_discriminator="",
    )
    assert occurrence.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_DISCRIMINATOR_MISSING
    tampered = raw[: span.byte_offset + 1] + b"X" + raw[span.byte_offset + 1 :]
    assert verify_physical_occurrence(occurrence, raw_bytes=tampered) is FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_DIGEST_MISMATCH


def test_entity_bearing_source_is_withheld_before_anchor_creation() -> None:
    assert "expat-reject-path" == "expat-reject-path"
    with pytest.raises(FinlandSourceOccurrenceError, match="DTD/entity"):
        extract_xml_physical_spans(
            b'<!DOCTYPE root [<!ENTITY x "bad">]><root><section><num>3</num></section></root>'
        )


def test_statute_context_can_carry_detached_sidecar_without_mutating_ir() -> None:
    raw = b'<akomaNtoso><docNumber>2023/127</docNumber><body><section><num>3</num><p>x</p></section></body></akomaNtoso>'
    span = extract_xml_physical_spans(raw, labels={"3"})[0]
    sidecar = build_physical_occurrence(
        raw_bytes=raw,
        source_coordinate_id="sha256:" + "1" * 64,
        source_revision_id=_digest(raw),
        manifestation_id="manifestation:test",
        source_artifact_id="2023/127",
        span=span,
        structural_anchor=None,
        extraction_profile_id="fi.test.expat.v1",
        construction_family="whole_section_replace",
        occurrence_discriminator="section:3:body",
    )
    context = StatuteContext.from_xml(
        raw,
        source_revision_physical_occurrences=(sidecar,),
    )
    assert context.source_revision_physical_occurrences == (sidecar,)
    attrs = context.base_ir.to_jsonable_dict()["attrs"]
    assert isinstance(attrs, dict)
    assert "physical_occurrence_id" not in attrs


def test_formula_source_row_consumes_verified_coordinate_without_semantic_fields() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert isinstance(result, FinlandSourceFormulaOccurrenceAccount)
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
    assert result.coverage == FinlandSourceCoordinateCoverage(1, 1, 0)
    assert result.authorizes_mutation is False
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is not None
    assert raw[
        result.occurrence.source_anchor.byte_offset : result.occurrence.source_anchor.byte_offset
        + result.occurrence.source_anchor.byte_len
    ] == b"3 ja 4 " + bytes((0xC2, 0xA7))
    assert result.occurrence.source_coordinate_id == witness.source_unit.source_unit_id()
    assert result.occurrence.source_revision_id == witness.manifestation.raw_witness_hash
    assert result.occurrence.manifestation_id == witness.manifestation.manifestation_id()
    assert result.occurrence.source_xml_path == ()
    assert result.occurrence.structural_anchor is None
    assert result.occurrence.crosswalk_observation is None
    assert result.recompute_evidence_root() == result.evidence_root
    assert "legaloperation" not in repr(result).lower()
    assert "resolvedop" not in repr(result).lower()


def test_formula_source_row_separates_raw_revision_and_canonical_locator_commitments() -> None:
    raw = _formula_xml()
    canonical_text = "canonical source-unit witness text"
    witness, observation = _formula_observation(raw, canonical_text=canonical_text)
    assert witness.manifestation.raw_witness_hash == _digest(raw)
    assert witness.source_unit.source_locator.quote_hash == canonical_text_hash(canonical_text)
    assert witness.source_unit.source_locator.quote_hash != witness.manifestation.raw_witness_hash
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
        canonical_text=canonical_text,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED


def test_formula_verified_account_requires_anchor_and_evidence_roots() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert result.occurrence is not None
    original_anchor = result.occurrence.source_anchor
    object.__setattr__(result.occurrence, "source_anchor", None)
    with pytest.raises(ValueError, match="verified formula account"):
        FinlandSourceFormulaOccurrenceAccount(
            occurrence=result.occurrence,
            disposition=FinlandPhysicalOccurrenceDisposition.VERIFIED,
            coverage=FinlandSourceCoordinateCoverage(1, 1, 0),
            source_witness_record_leaf_hash=None,
            coordinate_observation_root=None,
            detail="fabricated verified account",
        )
    object.__setattr__(result.occurrence, "source_anchor", original_anchor)


def test_formula_source_row_is_deterministic_and_deeply_detached() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    profile = FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID)
    first = build_finland_source_formula_occurrence(
        profile=profile,
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    second = build_finland_source_formula_occurrence(
        profile=profile,
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert first == second
    assert first.occurrence is not None
    assert first.occurrence.source_xml_path == ()


def test_formula_source_row_withholds_stale_coordinate_roots() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    assert observation.provenance is not None
    original_path = observation.provenance.block_xml_path
    object.__setattr__(
        observation.provenance,
        "block_xml_path",
        observation.provenance.block_container_xml_path,
    )
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED
    assert result.coverage == FinlandSourceCoordinateCoverage(1, 0, 1)
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is None
    object.__setattr__(observation.provenance, "block_xml_path", original_path)


def test_formula_source_row_checks_inner_and_outer_coordinate_roots() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    assert observation.provenance is not None
    inner_root = observation.provenance.evidence_root
    object.__setattr__(observation.provenance, "evidence_root", "sha256:" + "0" * 64)
    inner_result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert inner_result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED
    object.__setattr__(observation.provenance, "evidence_root", inner_root)
    outer_root = observation.evidence_root
    object.__setattr__(observation, "evidence_root", "sha256:" + "0" * 64)
    outer_result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert outer_result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED
    object.__setattr__(observation, "evidence_root", outer_root)


def test_formula_source_row_rejects_forged_structural_span_after_rerooting() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    assert observation.provenance is not None
    provenance = observation.provenance
    expression_start, _expression_end = provenance.expression_source_byte_span_contiguous or (0, 0)
    original_block_span = provenance.block_byte_span
    object.__setattr__(provenance, "block_byte_span", (original_block_span[0], expression_start))
    object.__setattr__(provenance, "evidence_root", provenance.recompute_evidence_root())
    object.__setattr__(observation, "evidence_root", observation.recompute_evidence_root())
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is None


def test_formula_source_row_rejects_forged_parser_member_after_rerooting() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    assert observation.provenance is not None
    provenance = observation.provenance
    original_members = provenance.members
    forged_member = replace(
        original_members[1],
        parser_char_span=(
            provenance.expression_parser_char_span[0],
            provenance.expression_parser_char_span[0] + 1,
        ),
    )
    object.__setattr__(provenance, "members", (original_members[0], forged_member))
    object.__setattr__(provenance, "evidence_root", provenance.recompute_evidence_root())
    object.__setattr__(observation, "evidence_root", observation.recompute_evidence_root())
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is None


def test_formula_source_row_rejects_forged_conjunction_after_rerooting() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    assert observation.provenance is not None
    provenance = observation.provenance
    object.__setattr__(provenance, "expression_last_separator_is_conjunction", False)
    object.__setattr__(provenance, "evidence_root", provenance.recompute_evidence_root())
    object.__setattr__(observation, "evidence_root", observation.recompute_evidence_root())
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is None


def test_formula_source_row_rejects_forged_formula_path_after_rerooting() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    assert observation.provenance is not None
    provenance = observation.provenance
    object.__setattr__(provenance, "formula_xml_path", provenance.block_xml_path)
    object.__setattr__(provenance, "evidence_root", provenance.recompute_evidence_root())
    object.__setattr__(observation, "evidence_root", observation.recompute_evidence_root())
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is None


def test_formula_source_row_rejects_forged_block_path_after_rerooting() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    assert observation.provenance is not None
    provenance = observation.provenance
    object.__setattr__(provenance, "block_xml_path", provenance.formula_xml_path)
    object.__setattr__(provenance, "evidence_root", provenance.recompute_evidence_root())
    object.__setattr__(observation, "evidence_root", observation.recompute_evidence_root())
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is None


def test_formula_source_row_rejects_forged_member_quote_after_rerooting() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    assert observation.provenance is not None
    provenance = observation.provenance
    forged_member = replace(provenance.members[0], quote_hash=_digest(b"wrong member"))
    object.__setattr__(provenance, "members", (forged_member, *provenance.members[1:]))
    object.__setattr__(provenance, "evidence_root", provenance.recompute_evidence_root())
    object.__setattr__(observation, "evidence_root", observation.recompute_evidence_root())
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is None


def test_formula_source_row_rejects_shifted_member_source_span_after_rerooting() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    assert observation.provenance is not None
    provenance = observation.provenance
    original = provenance.members[0].source_byte_span.segments[0]
    shifted = (original[0] + 1, original[1] + 1)
    forged_member = replace(
        provenance.members[0],
        source_byte_span=FinlandSourceByteSpan(segments=(shifted,)),
        quote_hash=_digest(raw[shifted[0] : shifted[1]]),
    )
    object.__setattr__(provenance, "members", (forged_member, *provenance.members[1:]))
    object.__setattr__(provenance, "evidence_root", provenance.recompute_evidence_root())
    object.__setattr__(observation, "evidence_root", observation.recompute_evidence_root())
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is None


def test_formula_source_row_rejects_forged_parser_char_span_after_rerooting() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    assert observation.provenance is not None
    provenance = observation.provenance
    expression_start, expression_end = provenance.expression_parser_char_span
    object.__setattr__(
        provenance,
        "expression_parser_char_span",
        (expression_start + 1, expression_end),
    )
    object.__setattr__(provenance, "evidence_root", provenance.recompute_evidence_root())
    object.__setattr__(observation, "evidence_root", observation.recompute_evidence_root())
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is None


def test_formula_source_row_withholds_tampered_witness_without_fallback_ids() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    object.__setattr__(witness.source_unit, "work_id", "wrong-work")
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_WITNESS_TAMPERED
    assert result.occurrence is None
    assert result.coverage == FinlandSourceCoordinateCoverage(1, 0, 1)
    assert result.source_witness_record_leaf_hash is None


def test_formula_source_row_withholds_changed_revision_bytes() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    changed = raw.replace(b"3 ja 4", b"3 ja 5")
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=changed,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_DIGEST_MISMATCH
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is None


def test_formula_source_row_retains_unavailable_revision_as_typed_terminal() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=None,
        producer_raw=raw,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_REVISION_UNAVAILABLE
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is None
    assert result.occurrence.source_revision_id == witness.manifestation.raw_witness_hash
    assert result.coverage == FinlandSourceCoordinateCoverage(1, 0, 1)


def test_formula_source_row_retains_coordinate_withheld_terminal() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    withheld = FinlandSourceCoordinateObservation(
        observation_status=FinlandSourceCoordinateStatus.WITHHELD,
        provenance=None,
        terminals=(
            FinlandSourceCoordinateTerminal(
                code=FinlandSourceCoordinateTerminalCode.SOURCE_EXPRESSION_WITHHELD,
                detail="coordinate source expression was not closed",
            ),
        ),
        coverage=FinlandSourceCoordinateCoverage(1, 0, 1),
    )
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=withheld,
        raw_bytes=raw,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_WITHHELD
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is None


@pytest.mark.parametrize(
    ("terminal_code", "expected_disposition"),
    (
        (
            FinlandSourceCoordinateTerminalCode.FORMULA_CONTEXT_AMBIGUOUS,
            FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_COLLISION,
        ),
        (
            FinlandSourceCoordinateTerminalCode.XML_RESOURCE_LIMIT,
            FinlandPhysicalOccurrenceDisposition.SOURCE_OCCURRENCE_RESOURCE_LIMIT,
        ),
        (
            FinlandSourceCoordinateTerminalCode.EXPRESSION_SPAN_MISMATCH,
            FinlandPhysicalOccurrenceDisposition.CONTRADICTION,
        ),
    ),
)
def test_formula_source_row_preserves_coordinate_terminal_class(
    terminal_code: FinlandSourceCoordinateTerminalCode,
    expected_disposition: FinlandPhysicalOccurrenceDisposition,
) -> None:
    raw = _formula_xml()
    witness, _observation = _formula_observation(raw)
    withheld = FinlandSourceCoordinateObservation(
        observation_status=FinlandSourceCoordinateStatus.WITHHELD,
        provenance=None,
        terminals=(FinlandSourceCoordinateTerminal(code=terminal_code, detail="typed terminal"),),
        coverage=FinlandSourceCoordinateCoverage(1, 0, 1),
    )
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=withheld,
        raw_bytes=raw,
    )
    assert result.disposition is expected_disposition
    assert result.occurrence is not None


def test_formula_source_row_rejects_manifestation_and_profile_mismatch() -> None:
    raw = _formula_xml()
    witness, observation = _formula_observation(raw)
    wrong_profile = FinlandSourceFormulaOccurrenceProfile("2021/1")
    result = build_finland_source_formula_occurrence(
        profile=wrong_profile,
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_MANIFESTATION_MISMATCH
    assert result.occurrence is None


def _formula_archive_available() -> bool:
    configured_root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if configured_root:
        return Path(configured_root, "data/finlex.farchive").exists()
    return resolve_farchive_path("finlex.farchive")[0].exists()


@pytest.mark.skipif(
    not _formula_archive_available(), reason="canonical finlex.farchive is not available"
)
def test_real_2026_87_formula_source_row_uses_operative_coordinate() -> None:
    raw = get_corpus().read_source(_FORMULA_STATUTE_ID)
    assert raw is not None
    witness, observation = _formula_observation(raw, get_johtolause(raw))
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
        clause=get_johtolause(raw),
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.VERIFIED
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is not None
    assert (
        result.occurrence.source_anchor.byte_offset,
        result.occurrence.source_anchor.byte_len,
    ) == (3938, 9)
    assert raw[3938:3947] == b"3 ja 4 " + bytes((0xC2, 0xA7))


@pytest.mark.skipif(
    not _formula_archive_available(), reason="canonical finlex.farchive is not available"
)
def test_real_2026_87_title_span_reroot_is_withheld() -> None:
    raw = get_corpus().read_source(_FORMULA_STATUTE_ID)
    assert raw is not None
    witness, observation = _formula_observation(raw, get_johtolause(raw))
    assert observation.provenance is not None
    assert raw[3446:3455] == b"3 ja 4 " + bytes((0xC2, 0xA7))
    provenance = observation.provenance
    title_span = (3446, 3455)
    title_source_span = FinlandSourceByteSpan(segments=(title_span,))
    object.__setattr__(
        provenance,
        "expression_source_byte_span",
        title_source_span,
    )
    object.__setattr__(provenance, "formula_byte_span", title_span)
    object.__setattr__(provenance, "block_container_byte_span", title_span)
    object.__setattr__(provenance, "block_byte_span", title_span)
    object.__setattr__(
        provenance,
        "members",
        tuple(
            replace(
                member,
                source_byte_span=title_source_span,
                quote_hash=_digest(raw[3446:3455]),
            )
            for member in provenance.members
        ),
    )
    object.__setattr__(provenance, "evidence_root", provenance.recompute_evidence_root())
    object.__setattr__(observation, "evidence_root", observation.recompute_evidence_root())
    result = build_finland_source_formula_occurrence(
        profile=FinlandSourceFormulaOccurrenceProfile(_FORMULA_STATUTE_ID),
        source_witness=witness,
        coordinate_observation=observation,
        raw_bytes=raw,
        clause=get_johtolause(raw),
    )
    assert result.disposition is FinlandPhysicalOccurrenceDisposition.SOURCE_COORDINATE_TAMPERED
    assert result.occurrence is not None
    assert result.occurrence.source_anchor is None
