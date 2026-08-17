"""Source-plane tests for detached Finland physical occurrences."""

from __future__ import annotations

import hashlib

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.corpus import get_corpus
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    FinlandSourceOccurrenceError,
    FinlandSourceStructuralAnchor,
    FinlandSourceXmlPhysicalSpan,
    build_physical_occurrence,
    build_source_revision_occurrences_from_ir,
    extract_xml_physical_spans,
    verify_physical_occurrence,
)
from lawvm.finland.statute import StatuteContext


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
