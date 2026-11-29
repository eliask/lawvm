import dataclasses
import hashlib
import json
from typing import cast

import pytest

from lawvm.new_zealand.source_artifact import (
    NZSourceArtifactDecodeError,
    NZSourceArtifactIntegrityError,
    NZSourceArtifactV0,
    NZ_SOURCE_DOCUMENT_SCHEMA_V1,
    NZ_SOURCE_DOCUMENT_SCHEMA_V2,
    NZ_SOURCE_PARSER_SCHEMA_V1,
    compare_nz_source_artifacts,
    document_v1_json,
)
from lawvm.new_zealand.corpus_cache import corpus_run_cache
from lawvm.new_zealand.source_tree import (
    NZInstructionOccurrenceKind,
    NZInstructionOccurrenceOrigin,
    NZTextSpan,
    _parse_nz_source_document_uncached,
    parse_nz_source_document,
    parse_nz_source_document_v1,
)
from lawvm.substrate.canonical_json import canonical_json_bytes

_XML = b"""\
<act id="ACT1" date.as.at="2026-04-05" date.assent="1957-10-24">
  <cover><title>Example Act</title></cover>
  <body>
    <part id="P1"><label>1</label><heading>Preliminary</heading>
      <prov id="S1"><label>1</label><heading>Title</heading>
        <subprov id="S1-1"><label>1</label><para><text>Original text.</text></para></subprov>
        <notes><history-note id="H1">
          <amended-provision>Section 1</amended-provision>
          <amending-operation>amended</amending-operation>
          <amendment-date>1 January 2025</amendment-date>
          <amending-provision href="L1">section 3</amending-provision>
          <amending-leg>Example Amendment Act 2025</amending-leg>
          Section 1: amended, on 1 January 2025, by section 3.
        </history-note></notes>
      </prov>
    </part>
  </body>
</act>
"""

_OCCURRENCE_XML = b"""\
<act id="ACT2" date.as.at="2026-04-05" date.assent="2010-10-24">
  <cover><title>Occurrence Act</title></cover>
  <body>
    <prov id="A1"><label>1</label><heading>Amendments</heading>
      <prov.body>
        <subprov><para><text>
          <citation jurisdiction="nz"><extref href="DLM10">Section 10</extref></citation>
          is amended by omitting <amend.in>first old</amend.in> in the first place where it appears
          and substituting <amend.in>first new</amend.in>.
        </text></para></subprov>
        <subprov><para><text>
          <citation jurisdiction="nz"><extref href="DLM11">Section 11</extref></citation>
          is amended by omitting <amend.in>each old</amend.in> in each place where it appears
          and substituting in each case <amend.in>each new</amend.in>.
        </text></para></subprov>
        <subprov><para><text>
          <citation jurisdiction="nz"><extref href="DLM12">Section 12</extref></citation>
          is amended by omitting <amend.in>single old</amend.in>
          and substituting <amend.in>single new</amend.in>.
        </text></para></subprov>
      </prov.body>
    </prov>
  </body>
</act>
"""


def _artifact() -> NZSourceArtifactV0:
    document = parse_nz_source_document(_XML, xml_locator="loc/1.xml", version_id="v1")
    return NZSourceArtifactV0.from_document(_XML, document)


def _occurrence_artifact() -> NZSourceArtifactV0:
    document = parse_nz_source_document(_OCCURRENCE_XML, xml_locator="loc/2.xml", version_id="v2")
    return NZSourceArtifactV0.from_document(_OCCURRENCE_XML, document)


def _v1_wire_bytes(artifact: NZSourceArtifactV0) -> bytes:
    payload = artifact.to_jsonable()
    payload["document_schema"] = NZ_SOURCE_DOCUMENT_SCHEMA_V1
    identity = cast(dict[str, object], payload["identity"])
    identity["parser_schema"] = NZ_SOURCE_PARSER_SCHEMA_V1
    document = cast(dict[str, object], payload["document"])
    nodes = cast(list[dict[str, object]], document["nodes"])
    for node in nodes:
        node.pop("body_text_spans")
        instructions = cast(list[dict[str, object]], node["amend_instructions"])
        for instruction in instructions:
            instruction.pop("source_xml")
            occurrence = cast(dict[str, str], instruction.pop("occurrence"))
            instruction["each_place"] = occurrence["kind"] == NZInstructionOccurrenceKind.EACH.value
    payload["document_sha256"] = f"sha256:{hashlib.sha256(canonical_json_bytes(document)).hexdigest()}"
    return canonical_json_bytes(payload)


def test_source_artifact_roundtrip_is_canonical_and_detached() -> None:
    artifact = _artifact()
    encoded = artifact.to_bytes()

    assert encoded == artifact.to_bytes()
    decoded = NZSourceArtifactV0.from_bytes(encoded, source_bytes=_XML)
    assert decoded == artifact
    assert decoded.cache_key == artifact.identity.digest
    assert decoded.artifact_digest == artifact.artifact_digest
    assert decoded.document.summary() == artifact.document.summary()
    source = next(node for node in decoded.document.nodes if node.xml_id == "S1-1")
    assert source.operative_text() == ("Original text.",)
    with pytest.raises(TypeError):
        cast(dict[str, str], decoded.document.metadata)["new"] = "value"


def test_source_artifact_v2_roundtrip_preserves_instruction_bound_occurrence() -> None:
    artifact = _occurrence_artifact()
    payload = artifact.to_jsonable()
    assert payload["document_schema"] == NZ_SOURCE_DOCUMENT_SCHEMA_V2
    document = cast(dict[str, object], payload["document"])
    nodes = cast(list[dict[str, object]], document["nodes"])
    amendment = next(node for node in nodes if node["xml_id"] == "A1")
    instructions = cast(list[dict[str, object]], amendment["amend_instructions"])
    occurrences = [cast(dict[str, str], instruction["occurrence"]) for instruction in instructions]
    assert [row["kind"] for row in occurrences] == ["first", "each", "single"]
    assert occurrences[0]["governing_words"] == "in the first place where it appears"
    assert occurrences[1]["governing_words"] == "in each place where it appears; in each case"
    assert all("each_place" not in instruction for instruction in instructions)

    decoded = NZSourceArtifactV0.from_bytes(artifact.to_bytes(), source_bytes=_OCCURRENCE_XML)
    decoded_instructions = next(node for node in decoded.document.nodes if node.xml_id == "A1").amend_instructions
    assert [row.occurrence.kind for row in decoded_instructions] == [
        NZInstructionOccurrenceKind.FIRST,
        NZInstructionOccurrenceKind.EACH,
        NZInstructionOccurrenceKind.SINGLE,
    ]
    assert all(
        row.occurrence.origin is NZInstructionOccurrenceOrigin.INSTRUCTION_WORDS_V2
        for row in decoded_instructions
    )
    assert decoded == artifact


def test_source_history_v1_reproduces_the_original_extraction_bytes() -> None:
    source = _OCCURRENCE_XML.replace(b"first old", b"cat<emphasis>,</emphasis> dog").replace(
        b"in each place where it appears", b"wherever it appears"
    )
    legacy = parse_nz_source_document_v1(source, xml_locator="loc/2.xml", version_id="v2")
    current = parse_nz_source_document(source, xml_locator="loc/2.xml", version_id="v2")
    first = next(node for node in current.nodes if node.xml_id == "A1").amend_instructions[0]
    assert (first.old_text, first.occurrence.kind) == ("cat, dog", NZInstructionOccurrenceKind.FIRST)
    # Frozen with the original document-v1 extractor on f80153d97.
    assert hashlib.sha256(canonical_json_bytes(document_v1_json(legacy))).hexdigest() == (
        "60e432f21ccefe429aa32d27491de005e03a8494a1ca3c661ad8bb80eccb815b"
    )


def test_source_artifact_v1_decoder_keeps_legacy_occurrence_distinct() -> None:
    artifact = _occurrence_artifact()
    encoded = _v1_wire_bytes(artifact)

    decoded = NZSourceArtifactV0.from_bytes(encoded, source_bytes=_OCCURRENCE_XML)
    instructions = next(node for node in decoded.document.nodes if node.xml_id == "A1").amend_instructions
    assert decoded.document_schema == NZ_SOURCE_DOCUMENT_SCHEMA_V1
    assert decoded.identity.parser_schema == NZ_SOURCE_PARSER_SCHEMA_V1
    assert [row.occurrence.kind for row in instructions] == [
        NZInstructionOccurrenceKind.SINGLE,
        NZInstructionOccurrenceKind.EACH,
        NZInstructionOccurrenceKind.SINGLE,
    ]
    assert all(
        row.occurrence.origin is NZInstructionOccurrenceOrigin.LEGACY_DOCUMENT_V1
        and not row.occurrence.governing_words
        for row in instructions
    )
    assert decoded.to_bytes() == encoded


def test_source_artifact_v1_rejects_mixed_instruction_fields() -> None:
    wire = json.loads(_v1_wire_bytes(_occurrence_artifact()))
    amendment = next(node for node in wire["document"]["nodes"] if node["xml_id"] == "A1")
    amendment["amend_instructions"][0]["occurrence"] = {"kind": "first", "governing_words": "in the first place"}
    wire["document_sha256"] = f"sha256:{hashlib.sha256(canonical_json_bytes(wire['document'])).hexdigest()}"

    with pytest.raises(NZSourceArtifactDecodeError, match="amend_instructions.*fields mismatch"):
        NZSourceArtifactV0.from_bytes(canonical_json_bytes(wire), source_bytes=_OCCURRENCE_XML)


def test_historical_document_digest_cannot_be_reused_for_an_operative_body_claim() -> None:
    wire = _v1_wire_bytes(_occurrence_artifact())
    artifact = NZSourceArtifactV0.from_bytes(wire, source_bytes=_OCCURRENCE_XML)
    nodes = tuple(
        dataclasses.replace(node, body_text_spans=(NZTextSpan(0, len(node.text)),))
        if node.xml_id == "A1" else node
        for node in artifact.document.nodes
    )
    assert any(node.body_text_spans for node in nodes)
    with pytest.raises(NZSourceArtifactIntegrityError, match="document-v1.*operative body spans"):
        dataclasses.replace(artifact, document=dataclasses.replace(artifact.document, nodes=nodes))
    assert artifact.to_bytes() == wire


def test_source_artifact_v2_rejects_kind_with_different_governing_words() -> None:
    artifact = _occurrence_artifact()
    document = artifact.document
    amendment = next(node for node in document.nodes if node.xml_id == "A1")
    first, *remaining = amendment.amend_instructions
    mismatched = dataclasses.replace(first.occurrence, governing_words="in both places")
    changed_node = dataclasses.replace(
        amendment, amend_instructions=(dataclasses.replace(first, occurrence=mismatched), *remaining)
    )
    changed_document = dataclasses.replace(
        document,
        nodes=tuple(changed_node if node is amendment else node for node in document.nodes),
    )
    with pytest.raises(NZSourceArtifactIntegrityError, match="consistent instruction-word occurrence evidence"):
        NZSourceArtifactV0.from_document(_OCCURRENCE_XML, changed_document)

    wire = json.loads(artifact.to_bytes())
    source_node = next(node for node in wire["document"]["nodes"] if node["xml_id"] == "A1")
    source_node["amend_instructions"][0]["occurrence"]["governing_words"] = "in both places"
    wire["document_sha256"] = f"sha256:{hashlib.sha256(canonical_json_bytes(wire['document'])).hexdigest()}"
    with pytest.raises(NZSourceArtifactDecodeError, match="governing_words does not support first"):
        NZSourceArtifactV0.from_bytes(canonical_json_bytes(wire), source_bytes=_OCCURRENCE_XML)


@pytest.mark.parametrize("parser_schema", ["lawvm.new_zealand.source_tree.v2", "comparison.parser"])
def test_complete_typed_clause_from_a_different_original_cannot_be_paired(parser_schema: str) -> None:
    substituted = _OCCURRENCE_XML.replace(b"in the first place where it appears", b"if the Commissioner permits")
    document = parse_nz_source_document(substituted, xml_locator="loc/2.xml", version_id="v2")
    with pytest.raises(NZSourceArtifactIntegrityError, match="supplied XML source"):
        NZSourceArtifactV0.from_document(_OCCURRENCE_XML, document, parser_schema=parser_schema)

    wire = json.loads(NZSourceArtifactV0.from_source_bytes(
        substituted, xml_locator="loc/2.xml", version_id="v2", parser_schema=parser_schema,
    ).to_bytes())
    wire["identity"]["source_sha256"] = f"sha256:{hashlib.sha256(_OCCURRENCE_XML).hexdigest()}"
    wire["identity"]["source_byte_length"] = len(_OCCURRENCE_XML)
    with pytest.raises(NZSourceArtifactIntegrityError, match="supplied XML source"):
        NZSourceArtifactV0.from_bytes(canonical_json_bytes(wire), source_bytes=_OCCURRENCE_XML)


def test_source_artifact_v2_rejects_body_spans_outside_node_text() -> None:
    wire = json.loads(_artifact().to_bytes())
    source = next(node for node in wire["document"]["nodes"] if node["xml_id"] == "S1-1")
    source["body_text_spans"][0]["end"] = len(source["text"]) + 1
    wire["document_sha256"] = f"sha256:{hashlib.sha256(canonical_json_bytes(wire['document'])).hexdigest()}"
    with pytest.raises(NZSourceArtifactDecodeError, match="invalid body span"):
        NZSourceArtifactV0.from_bytes(canonical_json_bytes(wire), source_bytes=_XML)


def test_artifact_distinguishes_publisher_spaces_from_display_spaces() -> None:
    xml = _XML.replace(b"Original text.", b"Original text<emphasis>,</emphasis> continued.")
    document = parse_nz_source_document(xml, xml_locator="loc/1.xml", version_id="v1")
    artifact = NZSourceArtifactV0.from_document(xml, document)
    decoded = NZSourceArtifactV0.from_bytes(artifact.to_bytes(), source_bytes=xml)
    node = next(row for row in decoded.document.nodes if row.xml_id == "S1-1")
    assert node.text == "1 Original text , continued."
    assert node.operative_text() == ("Original text, continued.",)
    wire = json.loads(artifact.to_bytes())
    row = next(node for node in wire["document"]["nodes"] if node["xml_id"] == "S1-1")
    row["body_text_spans"][0]["layout_spaces"] = [8]  # publisher's space between words
    wire["document_sha256"] = f"sha256:{hashlib.sha256(canonical_json_bytes(wire['document'])).hexdigest()}"
    with pytest.raises(NZSourceArtifactDecodeError, match="invalid body span"):
        NZSourceArtifactV0.from_bytes(canonical_json_bytes(wire), source_bytes=xml)


def test_source_artifact_rejects_source_mismatch() -> None:
    artifact = _artifact()

    with pytest.raises(NZSourceArtifactIntegrityError, match="source bytes"):
        NZSourceArtifactV0.from_bytes(artifact.to_bytes(), source_bytes=_XML + b" ")


def test_source_artifact_rejects_unknown_fields_and_summary_drift() -> None:
    artifact = _artifact()
    payload = artifact.to_jsonable()

    payload["unexpected"] = "must not be ignored"
    with pytest.raises(NZSourceArtifactDecodeError, match="fields mismatch"):
        NZSourceArtifactV0.from_bytes(canonical_json_bytes(payload))

    payload = artifact.to_jsonable()
    document = cast(dict[str, object], payload["document"])
    assert isinstance(document, dict)
    summary = cast(dict[str, object], document["summary"])
    assert isinstance(summary, dict)
    summary_nodes = summary["nodes"]
    assert isinstance(summary_nodes, int)
    summary["nodes"] = summary_nodes + 1
    # Re-encode canonically so this assertion reaches the semantic summary
    # guard rather than stopping at the outer byte-format guard.
    with pytest.raises(NZSourceArtifactDecodeError, match="summary"):
        NZSourceArtifactV0.from_bytes(canonical_json_bytes(payload))


def test_source_artifact_rejects_document_digest_drift() -> None:
    artifact = _artifact()
    payload = artifact.to_jsonable()
    document = cast(dict[str, object], payload["document"])
    assert isinstance(document, dict)
    nodes = cast(list[dict[str, object]], document["nodes"])
    assert isinstance(nodes, list)
    nodes[0]["text"] = "tampered"  # type: ignore[index]

    with pytest.raises(NZSourceArtifactIntegrityError, match="document digest"):
        NZSourceArtifactV0.from_bytes(canonical_json_bytes(payload))


def test_source_artifact_comparator_reports_complete_document_difference() -> None:
    expected = _artifact()
    changed_document = dataclasses.replace(
        expected.document,
        metadata={**expected.document.metadata, "title": "Changed"},
    )
    actual = NZSourceArtifactV0.from_document(_XML, changed_document)

    comparison = compare_nz_source_artifacts(expected, actual)
    assert not comparison.equivalent
    assert {row.field for row in comparison.mismatches} == {"document", "document_digest"}


def test_source_artifact_duplicate_json_keys_are_not_silently_last_write_wins() -> None:
    artifact = _artifact()
    raw = artifact.to_bytes().replace(
        b'"artifact_schema":"lawvm.nz.source_artifact.v0"',
        b'"artifact_schema":"lawvm.nz.source_artifact.v0","artifact_schema":"lawvm.nz.source_artifact.v0"',
        1,
    )

    with pytest.raises(NZSourceArtifactDecodeError, match="duplicate JSON field"):
        NZSourceArtifactV0.from_bytes(raw)


def test_corpus_run_cache_reuses_complete_artifact_and_clears_per_work() -> None:
    with corpus_run_cache() as cache:
        first = cache.parse_source_artifact(
            _XML,
            xml_locator="loc/1.xml",
            version_id="v1",
            parser=_parse_nz_source_document_uncached,
            parser_schema="test.parser.v1",
        )
        second = cache.parse_source_artifact(
            _XML,
            xml_locator="loc/1.xml",
            version_id="v1",
            parser=_parse_nz_source_document_uncached,
            parser_schema="test.parser.v1",
        )
        assert second is first
        assert second.document.nodes == first.document.nodes

        cache.reset_parsed()
        third = cache.parse_source_artifact(
            _XML,
            xml_locator="loc/1.xml",
            version_id="v1",
            parser=_parse_nz_source_document_uncached,
            parser_schema="test.parser.v1",
        )
        assert third is not first
        assert compare_nz_source_artifacts(first, third).equivalent


def test_corpus_run_cache_artifact_key_includes_source_digest() -> None:
    changed_xml = _XML.replace(b"Original text.", b"Changed text.")
    calls = 0

    def counting_parser(
        data: bytes,
        *,
        xml_locator: str,
        version_id: str,
    ):
        nonlocal calls
        calls += 1
        return _parse_nz_source_document_uncached(
            data,
            xml_locator=xml_locator,
            version_id=version_id,
        )

    with corpus_run_cache() as cache:
        first = cache.parse_source_artifact(
            _XML,
            xml_locator="loc/1.xml",
            version_id="v1",
            parser=counting_parser,
            parser_schema="test.parser.v1",
        )
        second = cache.parse_source_artifact(
            changed_xml,
            xml_locator="loc/1.xml",
            version_id="v1",
            parser=counting_parser,
            parser_schema="test.parser.v1",
        )

    assert calls == 2
    assert first.source_sha256 != second.source_sha256
    assert first.document != second.document
