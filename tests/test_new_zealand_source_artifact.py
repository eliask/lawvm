from __future__ import annotations

import dataclasses
from typing import cast

import pytest

from lawvm.new_zealand.source_artifact import (
    NZSourceArtifactDecodeError,
    NZSourceArtifactIntegrityError,
    NZSourceArtifactV0,
    compare_nz_source_artifacts,
)
from lawvm.new_zealand.corpus_cache import corpus_run_cache
from lawvm.new_zealand.source_tree import _parse_nz_source_document_uncached, parse_nz_source_document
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


def _artifact() -> NZSourceArtifactV0:
    document = parse_nz_source_document(_XML, xml_locator="loc/1.xml", version_id="v1")
    return NZSourceArtifactV0.from_document(_XML, document)


def test_source_artifact_roundtrip_is_canonical_and_detached() -> None:
    artifact = _artifact()
    encoded = artifact.to_bytes()

    assert encoded == artifact.to_bytes()
    decoded = NZSourceArtifactV0.from_bytes(encoded, source_bytes=_XML)
    assert decoded == artifact
    assert decoded.cache_key == artifact.identity.digest
    assert decoded.artifact_digest == artifact.artifact_digest
    assert decoded.document.summary() == artifact.document.summary()
    with pytest.raises(TypeError):
        cast(dict[str, str], decoded.document.metadata)["new"] = "value"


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
