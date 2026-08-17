"""Source-plane tests for detached Finland physical occurrences."""

from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.corpus import get_corpus
from lawvm.finland.source_revision_physical_occurrence import (
    FINLAND_SOURCE_MAX_CROSSWALK_NODES,
    FINLAND_SOURCE_MAX_CROSSWALK_TARGETS,
    FinlandPhysicalOccurrenceDisposition,
    FinlandSourceCrosswalkObservation,
    FinlandSourcePhysicalOccurrenceProfile,
    FinlandSourcePhysicalOccurrenceProfileValidation,
    FinlandSourceOccurrenceError,
    FinlandSourceStructuralAnchor,
    FinlandSourceXmlPhysicalSpan,
    build_physical_occurrence,
    build_source_revision_occurrences_from_ir,
    extract_xml_physical_spans,
    verify_physical_occurrence,
)
from lawvm.finland.statute import StatuteContext
import lawvm.finland.source_revision_physical_occurrence as source_module
import lawvm.finland.statute as statute_module


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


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
