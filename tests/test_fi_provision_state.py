import hashlib
import json
from pathlib import Path
import subprocess
from types import MappingProxyType, SimpleNamespace

from lxml import etree
import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import (
    CommittedContributionWriteOrigin,
    IRNode,
    IRStatute,
    LegalAddress,
    ProvisionTimeline,
    ProvisionVersion,
    ScopePredicate,
)
from lawvm.core.ir_helpers import irnode_content_hash
from lawvm.core.provenance import MigrationEvent, OperationSource
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.source_witness import source_witness_digest_coverage
from lawvm.provision_state import resolve_provision_state
from lawvm.provision_state_response import (
    _hash_payload,
    _lawvm_code_identity,
)
from lawvm.tools.provision_state import (
    build_provision_state_response,
    main,
    resolve_address,
    resolve_address_for_query,
)


_FINLEX_ARCHIVE = resolve_farchive_path("finlex.farchive")[0]

def _section(text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label="1", text=text)


def test_source_xml_provider_reads_canonical_base_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.provision_state import _source_xml_provider

    class _EngineOnlyCorpus:
        def read_source(self, statute_id: str) -> bytes | None:
            return b"<xml/>" if statute_id == "2024/482" else None

        def close(self) -> None:
            return None

    monkeypatch.setattr(
        "lawvm.corpus_store.get_corpus_store",
        lambda **_kwargs: _EngineOnlyCorpus(),
    )
    provider = _source_xml_provider(statute_id="482/2024", timelines={})
    assert provider("482/2024") == b"<xml/>"
    assert provider("2024/482") == b"<xml/>"


def _numbered_section(label: str, children: tuple[IRNode, ...]) -> IRNode:
    return IRNode(kind=IRNodeKind.SECTION, label=label, children=children)


def _subsection(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SUBSECTION, label=label, text=text)


def _timeline(*, expires: str = "", source_statute_id: str = "2019/1") -> dict[LegalAddress, ProvisionTimeline]:
    content = _section("A provision duty.")
    return _timeline_with_content(content, expires=expires, source_statute_id=source_statute_id)


def _timeline_with_content(
    content: IRNode,
    *,
    expires: str = "",
    raw_text: str = "Section 1 is replaced with a new duty.",
    source_statute_id: str = "2019/1",
) -> dict[LegalAddress, ProvisionTimeline]:
    address = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    version = ProvisionVersion(
        effective="2020-01-01",
        enacted="2019-12-01",
        expires=expires,
        content=content,
        source=OperationSource(
            statute_id=source_statute_id,
            title="Amending Act",
            enacted="2019-12-01",
            effective="2020-01-01",
            raw_text=raw_text,
        ),
        content_hash=irnode_content_hash(content),
    )
    return {address: ProvisionTimeline(address=address, versions=[version])}


def test_provision_state_response_exposes_text_hash_and_temporal_pin() -> None:
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
    )

    assert payload["schema"] == "lawvm.provision_state.v1"
    assert payload["spec_version"] == "0.4"
    assert payload["provision_status"] == "selected"
    assert payload["resolved_address"]["text"] == "chapter:1/section:1"
    assert payload["address_match"]["mode"] == "unique_suffix"
    assert payload["text"]["rendered"] == "A provision duty."
    assert payload["hashes"]["content_hash"] == irnode_content_hash(_section("A provision duty."))
    assert len(payload["hashes"]["structured_content_hash"]) == 64
    assert "IRNode.to_jsonable_dict" in payload["hashes"]["structured_content_hash_semantics"]
    assert len(payload["hashes"]["derived_state_hash"]) == 64
    assert "lineage control fields" in payload["hashes"]["derived_state_hash_semantics"]
    assert payload["version"]["effective"] == "2020-01-01"
    assert payload["version"]["enacted"] == "2019-12-01"
    assert payload["source"]["statute_id"] == "2019/1"
    assert payload["source_locator_status"] == "canonical_document_locator"
    assert payload["source_locator"]["artifact_kind"] == "operation_source_statute_xml"
    assert payload["source_locator"]["document_uri"] == "finlex://sd/2019/1/fin/main.xml"
    assert payload["source_locator"]["structural_path"] == "lawvm-target:chapter:1/section:1"
    assert payload["source_locator"]["detail"]["document_locator_status"] == "canonical_finlex_document_uri"
    assert payload["source_locator"]["detail"]["precision"] == "document_plus_resolved_target_legal_address"
    assert payload["source_locator"]["detail"]["target_legal_address_kind"] == "lawvm_resolved_target"
    assert payload["source_locator"]["detail"]["target_address_authority"] == (
        "resolved_replay_timeline_address"
    )
    assert payload["source_locator"]["detail"]["target_xpath_candidate"].startswith(
        "//*[local-name()='body']"
    )
    xml = etree.fromstring(
        b"""
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act><body><chapter><num>1 luku</num><section><num>1 \xc2\xa7</num></section></chapter></body></act>
        </akomaNtoso>
        """
    )
    matches = xml.xpath(payload["source_locator"]["detail"]["target_xpath_candidate"])
    assert isinstance(matches, list)
    assert len(matches) == 1
    assert payload["source_locator"]["detail"]["target_xpath_candidate_status"] == (
        "finlex_structural_xpath_candidate"
    )
    assert payload["source_locator"]["detail"]["xpath_status"] == (
        "unavailable_operation_source_target_not_xml_anchored"
    )
    assert payload["source_locator"]["detail"]["byte_span_status"] == "unavailable_initial_surface"
    assert payload["source_locator"]["detail"]["hash_role"] == "excluded_from_derived_state_hash"
    assert payload["source_locator"]["quote_hash"]
    assert payload["source_locator"]["detail"]["source_witness_status"] == (
        "operation_source_raw_text_available"
    )
    assert payload["source_locator"]["detail"]["source_witness"]["kind"] == "operation_source_raw_text"
    assert payload["source_locator"]["detail"]["source_witness"]["source_role"] == (
        "operation_source_raw_text"
    )
    assert payload["source_locator"]["detail"]["source_witness"]["artifact_id"] == "2019/1"
    assert payload["source_locator"]["detail"]["source_witness"]["locator"] == (
        "finlex://sd/2019/1/fin/main.xml"
    )
    assert payload["source_locator"]["detail"]["source_witness"]["source_lane"] == (
        "finlex_source_xml"
    )
    assert payload["source_locator"]["detail"]["source_witness"]["bounded_preview"] == (
        "Section 1 is replaced with a new duty."
    )
    assert payload["source_locator"]["detail"]["source_witness"]["preview_digest_algorithm"] == (
        "sha256"
    )
    assert source_witness_digest_coverage(payload["source_locator"]["detail"]["source_witness"]) == (
        "preview_digest"
    )
    assert payload["source_locator"]["detail"]["source_witness"]["quote"] == (
        "Section 1 is replaced with a new duty."
    )
    assert payload["source_locator"]["detail"]["source_witness"]["quote_truncated"] is False
    assert payload["source_locator"]["detail"]["source_witness"]["quote_char_span"] == [0, 38]
    assert payload["source_locator"]["detail"]["source_witness"]["full_raw_text_char_span"] == [0, 38]
    assert payload["source_locator"]["detail"]["source_witness"]["char_span_status"] == (
        "operation_source_raw_text_char_span"
    )
    assert payload["source_locator"]["detail"]["source_witness"]["char_span_basis"] == (
        "OperationSource.raw_text after boundary whitespace trimming"
    )
    assert payload["lineage"]["lineage_status"] == "self_only"
    assert payload["lineage"]["address_chain"] == [payload["resolved_address"]]
    assert payload["engine"]["producer"] == "lawvm"
    assert payload["engine"]["interface"] == "lawvm provision-state"
    assert {"build_id", "git_commit", "git_dirty", "repository"} <= set(payload["engine"])


def test_provision_state_masks_descendant_under_selected_chapter_tombstone() -> None:
    chapter_address = LegalAddress(path=(("chapter", "8a"),))
    section_address = LegalAddress(path=(("chapter", "8a"), ("section", "68a")))
    section = IRNode(kind=IRNodeKind.SECTION, label="68a", text="Live child text")
    timelines = {
        chapter_address: ProvisionTimeline(
            address=chapter_address,
            versions=[
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2019-12-01",
                    content=IRNode(kind=IRNodeKind.CHAPTER, label="8a"),
                    source=OperationSource(statute_id="2019/1", effective="2020-01-01"),
                ),
                ProvisionVersion(
                    effective="2025-01-01",
                    enacted="2024-12-01",
                    content=None,
                    source=OperationSource(statute_id="2024/1", effective="2025-01-01"),
                ),
            ],
        ),
        section_address: ProvisionTimeline(
            address=section_address,
            versions=[
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2019-12-01",
                    content=section,
                    source=OperationSource(statute_id="2019/1", effective="2020-01-01"),
                    content_hash=irnode_content_hash(section),
                ),
            ],
        ),
    }

    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:8a/section:68a",
        as_of="2026-01-01",
        query_type="in_force",
    )

    assert payload["provision_status"] == "selected"
    assert payload["resolved_address"]["text"] == "chapter:8a/section:68a"
    assert payload["version"]["content_state"] == "tombstone"
    assert payload["source"]["statute_id"] == "2024/1"
    assert payload["text"]["available"] is False


@pytest.mark.parametrize("source_statute_id", ["2019/1", "1/2019"])
def test_operation_source_locator_anchors_exact_raw_quote_in_source_xml(source_statute_id: str) -> None:
    source_xml = (
        b"""
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act><body><section><content>Section 1 is replaced with a new duty.</content></section></body></act>
        </akomaNtoso>
        """
    )
    source_text = source_xml.decode("utf-8")
    quote = "Section 1 is replaced with a new duty."
    expected_start = source_text.index(quote)
    expected_end = expected_start + len(quote)
    expected_char_span = [expected_start, expected_end]
    expected_byte_span = [
        len(source_text[:expected_start].encode("utf-8")),
        len(source_text[:expected_end].encode("utf-8")),
    ]
    expected_digest = hashlib.sha256(source_xml).hexdigest()

    timelines = _timeline(source_statute_id=source_statute_id)
    without_span = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
    )
    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
        source_xml_provider=lambda sid: source_xml if sid == "2019/1" else None,
    )

    locator = payload["source_locator"]
    witness = locator["detail"]["source_witness"]
    assert payload["source"]["statute_id"] == source_statute_id
    assert locator["artifact_kind"] == "operation_source_statute_xml"
    assert locator["statute_id"] == "2019/1"
    assert locator["document_uri"] == "finlex://sd/2019/1/fin/main.xml"
    assert locator["artifact_digest"] == expected_digest
    assert locator["artifact_digest_algorithm"] == "sha256"
    assert "xpath" not in locator
    assert locator["char_span"] == expected_char_span
    assert locator["byte_span"] == expected_byte_span
    assert locator["detail"]["operation_source_xml_span_status"] == "available"
    assert locator["detail"]["artifact_digest"] == expected_digest
    assert locator["detail"]["artifact_digest_algorithm"] == "sha256"
    assert locator["detail"]["artifact_digest_status"] == "source_xml_bytes_sha256"
    assert locator["detail"]["char_span_status"] == "operation_source_raw_xml_quote_scan"
    assert locator["detail"]["byte_span_status"] == "operation_source_raw_xml_quote_scan_utf8"
    assert witness["artifact_char_span"] == expected_char_span
    assert witness["artifact_byte_span"] == expected_byte_span
    assert witness["artifact_span_status"] == "operation_source_raw_xml_quote_scan"
    assert witness["artifact_span_match_count"] == 1
    assert witness["source_role"] == "operation_source_raw_text"
    assert witness["artifact_id"] == "2019/1"
    assert witness["locator"] == "finlex://sd/2019/1/fin/main.xml"
    assert witness["source_lane"] == "finlex_source_xml"
    assert witness["digest_algorithm"] == "sha256"
    assert witness["digest"] == expected_digest
    assert witness["preview_digest_algorithm"] == "sha256"
    assert witness["bounded_preview"] == quote
    assert source_witness_digest_coverage(witness) == "artifact_and_preview_digest"
    assert payload["hashes"]["content_hash"] == without_span["hashes"]["content_hash"]
    assert payload["hashes"]["derived_state_hash"] == without_span["hashes"]["derived_state_hash"]


def test_operation_source_locator_anchors_markup_split_quote_to_xml_text_container() -> None:
    source_xml = (
        b"""
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act><body><section eId="sec_1"><p eId="p_1">Section <b>1</b> is replaced with a new duty.</p></section></body></act>
        </akomaNtoso>
        """
    )
    source_text = source_xml.decode("utf-8")
    expected_start = source_text.index('<p eId="p_1">')
    expected_end = source_text.index("</p>", expected_start) + len("</p>")
    expected_char_span = [expected_start, expected_end]
    expected_byte_span = [
        len(source_text[:expected_start].encode("utf-8")),
        len(source_text[:expected_end].encode("utf-8")),
    ]
    without_span = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
    )

    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
        source_xml_provider=lambda sid: source_xml if sid == "2019/1" else None,
    )

    locator = payload["source_locator"]
    witness = locator["detail"]["source_witness"]
    assert locator["char_span"] == expected_char_span
    assert locator["byte_span"] == expected_byte_span
    assert locator["detail"]["operation_source_xml_span_status"] == "available"
    assert locator["detail"]["operation_source_xml_quote_match_count"] == 0
    assert locator["detail"]["operation_source_xml_text_container_match_count"] == 1
    assert locator["detail"]["operation_source_xml_text_container_eid"] == "p_1"
    assert locator["detail"]["operation_source_xml_text_container_local_tag"] == "p"
    assert locator["detail"]["char_span_status"] == "operation_source_raw_xml_text_container_scan"
    assert locator["detail"]["byte_span_status"] == "operation_source_raw_xml_text_container_scan_utf8"
    assert witness["artifact_char_span"] == expected_char_span
    assert witness["artifact_byte_span"] == expected_byte_span
    assert witness["artifact_span_status"] == "operation_source_raw_xml_text_container_scan"
    assert witness["artifact_span_match_count"] == 1
    assert source_witness_digest_coverage(witness) == "artifact_and_preview_digest"
    assert payload["hashes"]["content_hash"] == without_span["hashes"]["content_hash"]
    assert payload["hashes"]["derived_state_hash"] == without_span["hashes"]["derived_state_hash"]


def test_operation_source_locator_uses_nearest_eid_ancestor_for_split_quote_container() -> None:
    source_xml = (
        b"""
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act><body><section eId="sec_1"><p>Section <b>1</b> is replaced with a new duty.</p></section></body></act>
        </akomaNtoso>
        """
    )
    source_text = source_xml.decode("utf-8")
    expected_start = source_text.index('<section eId="sec_1">')
    expected_end = source_text.index("</section>", expected_start) + len("</section>")

    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
        source_xml_provider=lambda sid: source_xml if sid == "2019/1" else None,
    )

    locator = payload["source_locator"]
    assert locator["char_span"] == [expected_start, expected_end]
    assert locator["detail"]["operation_source_xml_span_status"] == "available"
    assert locator["detail"]["operation_source_xml_text_container_eid"] == "sec_1"
    assert locator["detail"]["operation_source_xml_text_container_local_tag"] == "section"
    assert locator["detail"]["operation_source_xml_text_container_ancestor_steps"] == 1
    assert locator["detail"]["source_witness"]["artifact_span_status"] == (
        "operation_source_raw_xml_text_container_scan"
    )


def test_operation_source_locator_uses_sourceline_for_unique_no_eid_split_quote_container() -> None:
    source_xml = (
        b"""
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act><preamble><formula><blockContainer>
            <block name="insertions">Section <b>1</b> is replaced with a new duty.</block>
          </blockContainer></formula></preamble></act>
        </akomaNtoso>
        """
    )
    source_text = source_xml.decode("utf-8")
    expected_start = source_text.index('<block name="insertions">')
    expected_end = source_text.index("</block>", expected_start) + len("</block>")

    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
        source_xml_provider=lambda sid: source_xml if sid == "2019/1" else None,
    )

    locator = payload["source_locator"]
    assert locator["char_span"] == [expected_start, expected_end]
    assert locator["detail"]["operation_source_xml_span_status"] == "available"
    assert "operation_source_xml_text_container_eid" not in locator["detail"]
    assert locator["detail"]["operation_source_xml_text_container_local_tag"] == "block"
    assert locator["detail"]["operation_source_xml_text_container_span_basis"] == (
        "source_line_and_stable_attrs"
    )
    assert locator["detail"]["char_span_status"] == (
        "operation_source_raw_xml_text_container_sourceline_scan"
    )
    assert locator["detail"]["source_witness"]["artifact_span_status"] == (
        "operation_source_raw_xml_text_container_sourceline_scan"
    )


def test_operation_source_locator_anchors_multiblock_condensed_quote_to_formula() -> None:
    raw_text = (
        "muutetaan\n"
        "                         target Act section 1, lisätään\n"
        "                         target Act section 2 seuraavasti:"
    )
    source_xml = (
        b"""
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act><preamble>
            <formula name="enactingClause">
              <blockContainer>
                <block name="substitutions"><i>muutetaan</i> target Act section 1,</block>
                <block name="substitutions-originals">as inserted by an earlier Act, plus</block>
              </blockContainer>
              <blockContainer>
                <block name="insertions"><i>lis\xc3\xa4t\xc3\xa4\xc3\xa4n</i> target Act section 2 seuraavasti:</block>
              </blockContainer>
            </formula>
          </preamble></act>
        </akomaNtoso>
        """
    )
    source_text = source_xml.decode("utf-8")
    expected_start = source_text.index('<formula name="enactingClause">')
    expected_end = source_text.index("</formula>", expected_start) + len("</formula>")

    payload = build_provision_state_response(
        timelines=_timeline_with_content(_section("A provision duty."), raw_text=raw_text),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
        source_xml_provider=lambda sid: source_xml if sid == "2019/1" else None,
    )

    locator = payload["source_locator"]
    assert locator["char_span"] == [expected_start, expected_end]
    assert locator["detail"]["operation_source_xml_span_status"] == "available"
    assert locator["detail"]["operation_source_xml_quote_match_count"] == 0
    assert locator["detail"]["operation_source_xml_text_sequence_match_count"] == 1
    assert locator["detail"]["operation_source_xml_text_sequence_local_tag"] == "formula"
    assert locator["detail"]["operation_source_xml_text_sequence_span_basis"] == (
        "source_line_and_stable_attrs"
    )
    assert locator["detail"]["char_span_status"] == (
        "operation_source_raw_xml_text_sequence_container_scan"
    )
    assert locator["detail"]["source_witness"]["artifact_span_status"] == (
        "operation_source_raw_xml_text_sequence_container_scan"
    )


def test_operation_source_locator_rejects_duplicate_multiblock_sequence_containers() -> None:
    raw_text = (
        "muutetaan\n"
        "                         target Act section 1, lisätään\n"
        "                         target Act section 2 seuraavasti:"
    )
    formula = """
            <formula name="enactingClause">
              <blockContainer>
                <block name="substitutions"><i>muutetaan</i> target Act section 1,</block>
                <block name="substitutions-originals">as inserted by an earlier Act, plus</block>
              </blockContainer>
              <blockContainer>
                <block name="insertions"><i>lisätään</i> target Act section 2 seuraavasti:</block>
              </blockContainer>
            </formula>
    """
    source_xml = f"""
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act><preamble>{formula}{formula}</preamble></act>
        </akomaNtoso>
        """.encode()

    payload = build_provision_state_response(
        timelines=_timeline_with_content(_section("A provision duty."), raw_text=raw_text),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
        source_xml_provider=lambda sid: source_xml if sid == "2019/1" else None,
    )

    locator = payload["source_locator"]
    witness = locator["detail"]["source_witness"]
    assert "char_span" not in locator
    assert "byte_span" not in locator
    assert locator["detail"]["operation_source_xml_span_status"] == (
        "unavailable_operation_source_text_sequence_container_not_unique"
    )
    assert locator["detail"]["operation_source_xml_quote_match_count"] == 0
    assert locator["detail"]["operation_source_xml_text_sequence_match_count"] == 2
    assert witness["artifact_span_status"] == (
        "unavailable_operation_source_text_sequence_container_not_unique"
    )
    assert witness["artifact_span_match_count"] == 2


def test_operation_source_locator_rejects_duplicate_raw_quote_xml_span() -> None:
    quote = "Section 1 is replaced with a new duty."
    source_xml = f"""
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act><body><section><p>{quote}</p><p>{quote}</p></section></body></act>
        </akomaNtoso>
        """.encode()

    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
        source_xml_provider=lambda sid: source_xml if sid == "2019/1" else None,
    )

    locator = payload["source_locator"]
    witness = locator["detail"]["source_witness"]
    assert locator["artifact_digest"] == hashlib.sha256(source_xml).hexdigest()
    assert locator["artifact_digest_algorithm"] == "sha256"
    assert "char_span" not in locator
    assert "byte_span" not in locator
    assert locator["detail"]["operation_source_xml_span_status"] == (
        "unavailable_operation_source_quote_not_unique"
    )
    assert locator["detail"]["operation_source_xml_quote_match_count"] == 2
    assert witness["artifact_span_status"] == "unavailable_operation_source_quote_not_unique"
    assert witness["artifact_span_match_count"] == 2
    assert witness["digest"] == locator["artifact_digest"]
    assert source_witness_digest_coverage(witness) == "artifact_and_preview_digest"


def test_operation_source_locator_rejects_duplicate_markup_split_quote_containers() -> None:
    source_xml = (
        b"""
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act><body><section eId="sec_1">
            <p eId="p_1">Section <b>1</b> is replaced with a new duty.</p>
            <p eId="p_2">Section <b>1</b> is replaced with a new duty.</p>
          </section></body></act>
        </akomaNtoso>
        """
    )

    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
        source_xml_provider=lambda sid: source_xml if sid == "2019/1" else None,
    )

    locator = payload["source_locator"]
    witness = locator["detail"]["source_witness"]
    assert "char_span" not in locator
    assert "byte_span" not in locator
    assert locator["detail"]["operation_source_xml_span_status"] == (
        "unavailable_operation_source_text_container_not_unique"
    )
    assert locator["detail"]["operation_source_xml_quote_match_count"] == 0
    assert locator["detail"]["operation_source_xml_text_container_match_count"] == 2
    assert witness["artifact_span_status"] == (
        "unavailable_operation_source_text_container_not_unique"
    )
    assert witness["artifact_span_match_count"] == 2
    assert source_witness_digest_coverage(witness) == "artifact_and_preview_digest"


def test_lawvm_code_identity_ignores_untracked_files(monkeypatch) -> None:
    from lawvm import provision_state_response

    calls: list[tuple[str, ...]] = []

    def fake_run(args, **kwargs):
        command = tuple(str(part) for part in args)
        calls.append(command)
        if "rev-parse" in command and "--show-toplevel" in command:
            root = Path(provision_state_response.__file__).resolve().parents[2]
            return subprocess.CompletedProcess(command, 0, stdout=str(root) + "\n", stderr="")
        if "rev-parse" in command and "HEAD" in command:
            return subprocess.CompletedProcess(command, 0, stdout="a" * 40 + "\n", stderr="")
        if "status" in command:
            assert "--untracked-files=no" in command
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        raise AssertionError(f"unexpected subprocess command: {command!r}")

    monkeypatch.setattr("lawvm.tools.provision_state.subprocess.run", fake_run)

    identity = _lawvm_code_identity()

    assert identity["git_dirty"] == "false"
    assert identity["build_id"] == "git:" + "a" * 40
    assert any("--untracked-files=no" in call for call in calls)


def test_lawvm_code_identity_marks_tracked_changes_dirty(monkeypatch) -> None:
    from lawvm import provision_state_response

    def fake_run(args, **kwargs):
        command = tuple(str(part) for part in args)
        if "rev-parse" in command and "--show-toplevel" in command:
            root = Path(provision_state_response.__file__).resolve().parents[2]
            return subprocess.CompletedProcess(command, 0, stdout=str(root) + "\n", stderr="")
        if "rev-parse" in command and "HEAD" in command:
            return subprocess.CompletedProcess(command, 0, stdout="b" * 40 + "\n", stderr="")
        if "status" in command:
            return subprocess.CompletedProcess(command, 0, stdout=" M src/lawvm/tools/provision_state.py\n", stderr="")
        raise AssertionError(f"unexpected subprocess command: {command!r}")

    monkeypatch.setattr("lawvm.tools.provision_state.subprocess.run", fake_run)

    identity = _lawvm_code_identity()

    assert identity["git_dirty"] == "true"
    assert identity["build_id"] == "git:" + "b" * 40 + "+dirty"


@pytest.mark.parametrize("own_checkout", [True, False])
def test_public_provision_state_identity_names_the_loaded_checkout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, own_checkout: bool,
) -> None:
    from lawvm import provision_state_response

    checkout = tmp_path / "parent" / "isolated"
    monkeypatch.setattr(
        provision_state_response, "__file__",
        str(checkout / "src" / "lawvm" / "provision_state_response.py"),
    )

    def fake_run(args, **kwargs):
        command = tuple(str(part) for part in args)
        if "--show-toplevel" in command:
            stdout = str(checkout if own_checkout else checkout.parent) + "\n"
        elif "HEAD" in command:
            stdout = ("a" if command[2] == str(checkout) else "b") * 40 + "\n"
        elif "status" in command:
            stdout = ""
        else:
            raise AssertionError(f"unexpected subprocess command: {command!r}")
        return subprocess.CompletedProcess(command, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(provision_state_response.subprocess, "run", fake_run)
    payload = resolve_provision_state(
        statute_id="ukpga/2000/1", jurisdiction="uk",
        provision="section:1", as_of="2024-01-01",
    )

    assert payload["engine"]["repository"] == "isolated"
    assert payload["engine"]["git_commit"] == ("a" * 40 if own_checkout else "")
    assert payload["engine"]["build_id"] == ("git:" + "a" * 40 if own_checkout else "")
    assert payload["engine"]["git_dirty"] == ("false" if own_checkout else "unknown")


def test_operation_source_witness_char_span_uses_raw_text_boundary_trim() -> None:
    payload = build_provision_state_response(
        timelines=_timeline_with_content(
            _section("A provision duty."),
            raw_text="\n  Section 1 is replaced with a new duty.  \n",
        ),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
    )

    witness = payload["source_locator"]["detail"]["source_witness"]
    assert witness["quote"] == "Section 1 is replaced with a new duty."
    assert witness["quote_char_span"] == [3, 41]
    assert witness["full_raw_text_char_span"] == [3, 41]
    assert witness["quote_hash_semantics"] == "sha256(trimmed full OperationSource.raw_text)"


def test_derived_state_hash_changes_when_temporal_metadata_changes_without_text_change() -> None:
    without_expiry = build_provision_state_response(
        timelines=_timeline(expires=""),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
    )
    with_expiry = build_provision_state_response(
        timelines=_timeline(expires="2025-01-01"),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
    )

    assert without_expiry["hashes"]["content_hash"] == with_expiry["hashes"]["content_hash"]
    assert without_expiry["hashes"]["derived_state_hash"] != with_expiry["hashes"]["derived_state_hash"]


def test_structured_content_hash_changes_when_tree_shape_changes_without_text_change() -> None:
    flat = _section("A provision duty.")
    nested = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        children=(IRNode(kind=IRNodeKind.CONTENT, text="A provision duty."),),
    )
    flat_payload = build_provision_state_response(
        timelines=_timeline_with_content(flat),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
    )
    nested_payload = build_provision_state_response(
        timelines=_timeline_with_content(nested),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
    )

    assert flat_payload["text"]["rendered"] == nested_payload["text"]["rendered"]
    assert flat_payload["hashes"]["content_hash"] == nested_payload["hashes"]["content_hash"]
    assert flat_payload["hashes"]["derived_state_hash"] == nested_payload["hashes"]["derived_state_hash"]
    assert flat_payload["hashes"]["structured_content_hash"] != nested_payload["hashes"]["structured_content_hash"]


def test_address_resolution_reports_ambiguous_suffix_without_order_dependent_choice() -> None:
    first = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    second = LegalAddress(path=(("chapter", "2"), ("section", "1")))
    timelines = {
        first: ProvisionTimeline(address=first),
        second: ProvisionTimeline(address=second),
    }

    resolution = resolve_address(timelines, "section:1")

    assert resolution.resolution_status == "ambiguous_address"
    assert resolution.address is None
    assert tuple(str(candidate) for candidate in resolution.candidates) == (
        "chapter:1/section:1",
        "chapter:2/section:1",
    )


def test_query_address_resolution_prefers_unique_live_suffix_over_exact_tombstone() -> None:
    exact = LegalAddress(path=(("section", "125"),))
    qualified = LegalAddress(path=(("part", "6"), ("chapter", "1"), ("section", "125")))
    timelines = {
        exact: ProvisionTimeline(
            address=exact,
            versions=[
                ProvisionVersion(
                    effective="2025-01-01",
                    enacted="2024-12-01",
                    content=None,
                )
            ],
        ),
        qualified: ProvisionTimeline(
            address=qualified,
            versions=[
                ProvisionVersion(
                    effective="2026-01-01",
                    enacted="2025-12-01",
                    content=_section("Live qualified section."),
                )
            ],
        ),
    }

    resolution = resolve_address_for_query(
        timelines,
        "section:125",
        as_of="2026-06-11",
        query_type="in_force",
        territory=None,
    )

    assert resolution.resolution_status == "resolved"
    assert resolution.address == qualified
    assert resolution.mode == "unique_live_suffix_over_exact_tombstone"


def test_query_address_resolution_reports_ambiguous_when_several_live_suffixes_exist() -> None:
    exact = LegalAddress(path=(("section", "125"),))
    qualified_a = LegalAddress(path=(("part", "6"), ("chapter", "1"), ("section", "125")))
    qualified_b = LegalAddress(path=(("part", "7"), ("chapter", "1"), ("section", "125")))
    timelines = {
        exact: ProvisionTimeline(
            address=exact,
            versions=[ProvisionVersion(effective="2025-01-01", content=None)],
        ),
        qualified_a: ProvisionTimeline(
            address=qualified_a,
            versions=[ProvisionVersion(effective="2026-01-01", content=_section("A."))],
        ),
        qualified_b: ProvisionTimeline(
            address=qualified_b,
            versions=[ProvisionVersion(effective="2026-01-01", content=_section("B."))],
        ),
    }

    resolution = resolve_address_for_query(
        timelines,
        "section:125",
        as_of="2026-06-11",
        query_type="in_force",
        territory=None,
    )

    assert resolution.resolution_status == "ambiguous_address"
    assert resolution.address is None
    assert resolution.timeline is None
    assert tuple(str(candidate) for candidate in resolution.candidates) == (
        "part:6/chapter:1/section:125",
        "part:7/chapter:1/section:125",
    )


def test_query_address_resolution_projects_unique_materialized_descendant() -> None:
    section = IRNode(kind=IRNodeKind.SECTION, label="2", text="embedded duty")
    chapter = IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(section,))
    base = IRStatute(
        statute_id="2000/embedded",
        title="Embedded fixture",
        body=IRNode(kind=IRNodeKind.BODY, children=(chapter,)),
    )
    chapter_address = LegalAddress(path=(("chapter", "1"),))
    chapter_version = ProvisionVersion(
        effective="2020-01-01",
        enacted="2020-01-01",
        content=chapter,
        source=OperationSource(
            statute_id="2020/1",
            effective="2020-01-01",
            enacted="2020-01-01",
            raw_text="lisätään uusi 1 luku seuraavasti:",
        ),
    )

    resolution = resolve_address_for_query(
        {chapter_address: ProvisionTimeline(address=chapter_address, versions=(chapter_version,))},
        "section:2",
        as_of="2021-01-01",
        query_type="in_force",
        territory=None,
        base=base,
        statute_id="2000/embedded",
    )

    assert resolution.resolution_status == "resolved"
    assert resolution.address == LegalAddress(path=(("chapter", "1"), ("section", "2")))
    assert resolution.mode == "embedded_descendant_projection"
    assert resolution.projection_origin_address == chapter_address
    assert resolution.projection_metadata_address == chapter_address
    assert resolution.timeline is not None
    assert resolution.timeline.versions[0].content is not None
    assert resolution.timeline.versions[0].content.text == "embedded duty"

    payload = build_provision_state_response(
        timelines={chapter_address: ProvisionTimeline(address=chapter_address, versions=(chapter_version,))},
        base=base,
        statute_id="2000/embedded",
        jurisdiction="fi",
        provision="section:2",
        as_of="2021-01-01",
        query_type="in_force",
    )
    assert payload["provision_status"] == "selected"
    assert payload["address_match"]["mode"] == "embedded_descendant_projection"
    assert payload["content_derivation"]["mode"] == "pit_materialized_embedded_descendant"
    assert payload["content_derivation"]["hash_role"] == (
        "included_in_content_hash_and_derived_state_hash"
    )
    assert payload["text"]["rendered"] == "embedded duty"


def test_query_address_resolution_keeps_embedded_suffix_ambiguity_visible() -> None:
    chapters = []
    timelines: dict[LegalAddress, ProvisionTimeline] = {}
    for label in ("1", "2"):
        chapter = IRNode(
            kind=IRNodeKind.CHAPTER,
            label=label,
            children=(IRNode(kind=IRNodeKind.SECTION, label="2", text=f"duty {label}"),),
        )
        chapters.append(chapter)
        address = LegalAddress(path=(("chapter", label),))
        timelines[address] = ProvisionTimeline(
            address=address,
            versions=(
                ProvisionVersion(
                    effective="2020-01-01",
                    content=chapter,
                    source=OperationSource(statute_id=f"2020/{label}"),
                ),
            ),
        )
    base = IRStatute(
        statute_id="2000/embedded-ambiguous",
        title="Embedded ambiguity fixture",
        body=IRNode(kind=IRNodeKind.BODY, children=tuple(chapters)),
    )

    resolution = resolve_address_for_query(
        timelines,
        "section:2",
        as_of="2021-01-01",
        query_type="governing",
        territory=None,
        base=base,
        statute_id="2000/embedded-ambiguous",
    )

    assert resolution.resolution_status == "ambiguous_address"
    assert tuple(str(candidate) for candidate in resolution.candidates) == (
        "chapter:1/section:2",
        "chapter:2/section:2",
    )
    assert resolution.timeline is None


def test_materialized_descendant_overlay_updates_source_only_and_keeps_parent_time() -> None:
    old_subsection = _subsection("1", "old duty")
    new_subsection = _subsection("1", "new duty")
    section = _numbered_section("2", (old_subsection,))
    chapter = IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(section,))
    base = IRStatute(
        statute_id="2000/source-overlay",
        title="Source overlay fixture",
        body=IRNode(kind=IRNodeKind.BODY, children=(chapter,)),
    )
    chapter_address = LegalAddress(path=(("chapter", "1"),))
    section_address = LegalAddress(path=(("chapter", "1"), ("section", "2")))
    subsection_address = LegalAddress(
        path=(("chapter", "1"), ("section", "2"), ("subsection", "1"))
    )
    parent_source = OperationSource(
        statute_id="2020/1",
        effective="2020-01-01",
        enacted="2020-01-01",
        raw_text="lisätään 2 § seuraavasti:",
    )
    contributor_source = OperationSource(
        statute_id="2021/2",
        effective="2021-01-01",
        enacted="2021-01-01",
        raw_text="muutetaan 2 §:n 1 momentti seuraavasti:",
    )
    timelines = {
        chapter_address: ProvisionTimeline(
            address=chapter_address,
            versions=(
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2020-01-01",
                    content=chapter,
                    source=parent_source,
                ),
            ),
        ),
        section_address: ProvisionTimeline(
            address=section_address,
            versions=(
                ProvisionVersion(
                    effective="2020-01-01",
                    enacted="2020-01-01",
                    content=section,
                    source=parent_source,
                ),
            ),
        ),
        subsection_address: ProvisionTimeline(
            address=subsection_address,
            versions=(
                ProvisionVersion(
                    effective="2021-01-01",
                    enacted="2021-01-01",
                    content=new_subsection,
                    source=contributor_source,
                ),
            ),
        ),
    }

    payload = build_provision_state_response(
        timelines=timelines,
        base=base,
        statute_id="2000/source-overlay",
        jurisdiction="fi",
        provision="chapter:1/section:2",
        as_of="2021-06-01",
        query_type="in_force",
    )

    assert payload["provision_status"] == "selected"
    assert payload["version"]["effective"] == "2020-01-01"
    assert payload["source"]["statute_id"] == "2021/2"
    assert payload["text"]["rendered"] == "new duty"
    assert payload["content_derivation"]["metadata_source_statute"] == "2021/2"
    assert payload["content_derivation"]["metadata_source_address"]["text"] == (
        "chapter:1/section:2/subsection:1"
    )


def test_provision_state_response_exposes_lineage_chain_from_migration_events() -> None:
    migration = MigrationEvent(
        event_id="renumber-1",
        kind="renumber",
        from_address=LegalAddress(path=(("chapter", "1"), ("section", "1"))),
        to_address=LegalAddress(path=(("chapter", "1"), ("section", "2"))),
        effective="2020-06-01",
        source_statute="2020/2",
    )

    payload = build_provision_state_response(
        timelines=_timeline(),
        migration_events=(migration,),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
    )

    assert payload["lineage"]["lineage_status"] == "migration_chain"
    assert [entry["text"] for entry in payload["lineage"]["address_chain"]] == [
        "chapter:1/section:1",
        "chapter:1/section:2",
    ]
    assert payload["lineage"]["migration_event_count_considered"] == 1
    assert len(payload["lineage"]["fingerprint"]) == 64
    assert payload["lineage"]["fingerprint_algorithm"] == "sha256"
    assert "excluded from derived_state_hash" in payload["lineage"]["fingerprint_semantics"]

    address = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    legacy_lineage = {
        "lineage_status": payload["lineage"]["lineage_status"],
        "address_chain": payload["lineage"]["address_chain"],
        "migration_event_count_considered": payload["lineage"]["migration_event_count_considered"],
    }
    with_fingerprint = _hash_payload(
        payload_status="selected",
        statute_id="2000/1",
        jurisdiction="fi",
        query=payload["query"],
        address=address,
        lineage=payload["lineage"],
        version=None,
        content_hash="",
    )
    without_fingerprint = _hash_payload(
        payload_status="selected",
        statute_id="2000/1",
        jurisdiction="fi",
        query=payload["query"],
        address=address,
        lineage=legacy_lineage,
        version=None,
        content_hash="",
    )
    assert with_fingerprint["derived_state_hash"] == without_fingerprint["derived_state_hash"]


def test_provision_state_response_uses_base_source_locator_for_sourceless_base_version() -> None:
    address = LegalAddress(path=(("section", "1"),))
    content = _section("Base duty.")
    timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=[
                ProvisionVersion(
                    effective="2000-01-01",
                    enacted="2000-01-01",
                    content=content,
                    content_hash=irnode_content_hash(content),
                )
            ],
        )
    }
    source_xml = (
        b"""
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act><body><section eId="sec_1"><num>1 \xc2\xa7</num><content>Base duty.</content></section></body></act>
        </akomaNtoso>
        """
    )
    source_text = source_xml.decode("utf-8")
    expected_start = source_text.index('<section eId="sec_1">')
    expected_end = source_text.index("</section>", expected_start) + len("</section>")
    expected_char_span = [expected_start, expected_end]
    expected_byte_span = [
        len(source_text[:expected_start].encode("utf-8")),
        len(source_text[:expected_end].encode("utf-8")),
    ]
    expected_digest = hashlib.sha256(source_xml).hexdigest()

    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
        source_xml_provider=lambda sid: source_xml if sid == "2000/1" else None,
    )

    assert payload["source"] is None
    assert payload["source_locator_status"] == "canonical_document_locator"
    assert payload["source_locator"]["artifact_kind"] == "base_statute_xml"
    assert payload["source_locator"]["artifact_digest"] == expected_digest
    assert payload["source_locator"]["artifact_digest_algorithm"] == "sha256"
    assert payload["source_locator"]["document_uri"] == "finlex://sd/2000/1/fin/main.xml"
    assert payload["source_locator"]["structural_path"] == "lawvm-target:section:1"
    assert payload["source_locator"]["xpath"].startswith("//*[local-name()='body']")
    xml = etree.fromstring(source_xml)
    matches = xml.xpath(payload["source_locator"]["xpath"])
    assert isinstance(matches, list)
    assert len(matches) == 1
    assert "section" in payload["source_locator"]["xpath"]
    assert payload["source_locator"]["detail"]["xpath"] == payload["source_locator"]["xpath"]
    assert payload["source_locator"]["detail"]["artifact_digest"] == expected_digest
    assert payload["source_locator"]["detail"]["artifact_digest_algorithm"] == "sha256"
    assert payload["source_locator"]["detail"]["artifact_digest_status"] == "source_xml_bytes_sha256"
    assert payload["source_locator"]["detail"]["xpath_status"] == "finlex_structural_xpath_candidate"
    assert payload["source_locator"]["detail"]["target_xpath_candidate_status"] == (
        "finlex_structural_xpath_candidate"
    )
    assert payload["source_locator"]["char_span"] == expected_char_span
    assert payload["source_locator"]["byte_span"] == expected_byte_span
    assert payload["source_locator"]["detail"]["char_span"] == expected_char_span
    assert payload["source_locator"]["detail"]["char_span_status"] == (
        "finlex_raw_xml_eid_element_scan"
    )
    assert payload["source_locator"]["detail"]["byte_span"] == expected_byte_span
    assert payload["source_locator"]["detail"]["byte_span_status"] == (
        "finlex_raw_xml_eid_element_scan_utf8"
    )
    assert payload["source_locator"]["detail"]["source_xml_span_status"] == "available"
    assert payload["source_locator"]["detail"]["source_xml_eid"] == "sec_1"
    assert payload["source_locator"]["detail"]["source_xml_local_tag"] == "section"
    assert payload["source_locator"]["detail"]["source_witness_status"] == (
        "unavailable_no_operation_source_raw_text"
    )
    assert "source_witness" not in payload["source_locator"]["detail"]


def _sha256_root(tag: str) -> str:
    return "sha256:" + hashlib.sha256(tag.encode("utf-8")).hexdigest()


def _projected_committed_contribution_version() -> ProvisionVersion:
    """Synthetic committed-contribution version from the derive_* owners.

    Terminal roots are synthetic fixture labels only. Origin and
    ProvisionVersion come from the existing contribution-derivation owners;
    this helper does not claim upstream acceptance.
    """

    from lawvm.core.promotion_chain_carriers.state_snapshot import (
        ImmutableIRStateSnapshot,
    )
    from lawvm.core.timeline_results import (
        TimelineCommittedVersionInput,
        TimelineHistoryInputSourceTerminalKind,
        derive_committed_contribution_candidate,
        derive_committed_contribution_version_producer,
        derive_committed_contribution_write_origin,
    )

    landed = IRNode(
        kind=IRNodeKind.SECTION,
        label="3",
        text="",
        children=(
            IRNode(
                kind=IRNodeKind.CONTENT,
                label=None,
                text="Checked contribution duty.",
            ),
        ),
    )
    terminal = TimelineCommittedVersionInput(
        profile_id="lawvm.test.history_input_profile.v1",
        source_terminal_kind=(
            TimelineHistoryInputSourceTerminalKind.REPLACE_SUCCESSOR_INPUT
        ),
        input_unit_ref=_sha256_root("locator-occ"),
        input_owner_ref=_sha256_root("locator-act"),
        compiled_occurrence_root=_sha256_root("locator-occ"),
        plan_value_root=_sha256_root("locator-plan"),
        plan_member_ref=_sha256_root("locator-member"),
        checked_transition_outcome_root=_sha256_root("locator-outcome"),
        transition_check_root=_sha256_root("locator-check"),
        disposition_root=_sha256_root("locator-disposition"),
        affecting_work_id="2026/87",
        affected_work_id="2023/127",
        resolved_target_path=(("section", "3"),),
        transition_instant="2026-01-26",
        state_revision=0,
        source_member_order=0,
        landed_section=ImmutableIRStateSnapshot(exclusively_owned_root=landed),
        checked_postcondition_root=_sha256_root("locator-after"),
        returned_afterstate_root=_sha256_root("locator-after"),
    )
    producer = derive_committed_contribution_version_producer(terminal)
    origin = derive_committed_contribution_write_origin(terminal, producer)
    candidate = derive_committed_contribution_candidate(terminal, producer, origin)
    version = candidate.candidate
    assert type(version) is ProvisionVersion
    assert type(version.replay_origin) is CommittedContributionWriteOrigin
    assert version.source is None
    return version


@pytest.mark.parametrize(
    "inadequate_source",
    [
        None,
        OperationSource(statute_id=""),
    ],
    ids=["absent_operation_source", "empty_statute_id_operation_source"],
)
def test_committed_contribution_without_adequate_operation_source_withholds_source_locator(
    inadequate_source: OperationSource | None,
) -> None:
    """Exact committed origin + absent/empty OperationSource is unavailable_no_source.

    Adjacent sourceless base and ordinary operation-source controls stay on
    their existing locator paths. No amendment locator is inferred from
    affecting_work_id. An XML-provider sentinel proves no source XML lookup
    runs for the inadequate-locator cases.
    """
    from dataclasses import replace as dc_replace

    address = LegalAddress(path=(("section", "3"),))
    projected = _projected_committed_contribution_version()
    assert type(projected.replay_origin) is CommittedContributionWriteOrigin
    assert projected.source is None
    contribution_version = (
        projected
        if inadequate_source is None
        else dc_replace(projected, source=inadequate_source)
    )
    assert type(contribution_version.replay_origin) is CommittedContributionWriteOrigin
    if inadequate_source is None:
        assert contribution_version.source is None
    else:
        assert type(contribution_version.source) is OperationSource
        assert contribution_version.source.statute_id == ""

    def _forbidden_source_xml_provider(sid: str) -> bytes | None:
        raise AssertionError(
            "source XML lookup must not run for inadequate committed-contribution "
            f"locator; requested statute_id={sid!r}"
        )

    timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=[contribution_version],
        )
    }
    honest_payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2023/127",
        jurisdiction="fi",
        provision="section:3",
        as_of="2026-01-26",
    )
    contribution_payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2023/127",
        jurisdiction="fi",
        provision="section:3",
        as_of="2026-01-26",
        source_xml_provider=_forbidden_source_xml_provider,
    )
    assert contribution_payload["provision_status"] == "selected"
    assert contribution_payload["text"]["available"] is True
    assert contribution_payload["text"]["rendered"] == "Checked contribution duty."
    assert contribution_payload["source_locator"] is None
    assert contribution_payload["source_locator_status"] == "unavailable_no_source"
    if inadequate_source is None:
        assert contribution_payload["source"] is None
    else:
        assert contribution_payload["source"] is not None
        assert contribution_payload["source"]["statute_id"] == ""
    assert contribution_payload["hashes"]["content_hash"] == (
        contribution_version.content_hash
    )
    assert contribution_payload["hashes"]["content_hash"] == irnode_content_hash(
        contribution_version.content
    )
    assert len(contribution_payload["hashes"]["derived_state_hash"]) == 64
    assert contribution_payload["hashes"]["content_hash"] == (
        honest_payload["hashes"]["content_hash"]
    )
    assert contribution_payload["hashes"]["derived_state_hash"] == (
        honest_payload["hashes"]["derived_state_hash"]
    )

    base_content = _section("Base duty.")
    base_payload = build_provision_state_response(
        timelines={
            address: ProvisionTimeline(
                address=address,
                versions=[
                    ProvisionVersion(
                        effective="2000-01-01",
                        enacted="2000-01-01",
                        content=base_content,
                        content_hash=irnode_content_hash(base_content),
                    )
                ],
            )
        },
        statute_id="2023/127",
        jurisdiction="fi",
        provision="section:3",
        as_of="2021-01-01",
    )
    assert base_payload["source"] is None
    assert base_payload["source_locator_status"] == "canonical_document_locator"
    assert base_payload["source_locator"]["artifact_kind"] == "base_statute_xml"
    assert base_payload["source_locator"]["statute_id"] == "2023/127"

    ordinary_content = _section("Ordinary amendment duty.")
    ordinary_payload = build_provision_state_response(
        timelines={
            address: ProvisionTimeline(
                address=address,
                versions=[
                    ProvisionVersion(
                        effective="2026-01-26",
                        enacted="2026-01-22",
                        content=ordinary_content,
                        source=OperationSource(
                            statute_id="2026/87",
                            title="Amending Act",
                            enacted="2026-01-22",
                            effective="2026-01-26",
                            raw_text="Section 3 is replaced.",
                        ),
                        content_hash=irnode_content_hash(ordinary_content),
                    )
                ],
            )
        },
        statute_id="2023/127",
        jurisdiction="fi",
        provision="section:3",
        as_of="2026-01-26",
    )
    assert ordinary_payload["source"]["statute_id"] == "2026/87"
    assert ordinary_payload["source_locator_status"] == "canonical_document_locator"
    assert ordinary_payload["source_locator"]["artifact_kind"] == (
        "operation_source_statute_xml"
    )
    assert ordinary_payload["source_locator"]["statute_id"] == "2026/87"


def test_base_source_locator_xml_spans_do_not_affect_state_hashes() -> None:
    address = LegalAddress(path=(("section", "1"),))
    content = _section("Base duty.")
    timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=[
                ProvisionVersion(
                    effective="2000-01-01",
                    enacted="2000-01-01",
                    content=content,
                    content_hash=irnode_content_hash(content),
                )
            ],
        )
    }
    source_xml = (
        b"""
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act><body><section eId="sec_1"><num>1 \xc2\xa7</num><content>Base duty.</content></section></body></act>
        </akomaNtoso>
        """
    )

    without_span = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
    )
    with_span = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
        source_xml_provider=lambda sid: source_xml if sid == "2000/1" else None,
    )

    assert "char_span" not in without_span["source_locator"]
    assert without_span["source_locator"]["detail"]["byte_span_status"] == "unavailable_initial_surface"
    assert with_span["source_locator"]["char_span"]
    assert with_span["source_locator"]["byte_span"]
    assert with_span["source_locator"]["detail"]["hash_role"] == "excluded_from_derived_state_hash"
    assert with_span["hashes"]["content_hash"] == without_span["hashes"]["content_hash"]
    assert with_span["hashes"]["derived_state_hash"] == without_span["hashes"]["derived_state_hash"]


def test_base_source_locator_char_span_falls_back_to_finlex_eid() -> None:
    address = LegalAddress(path=(("section", "1"),))
    content = _section("Base duty.")
    timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=[
                ProvisionVersion(
                    effective="2000-01-01",
                    enacted="2000-01-01",
                    content=content,
                    content_hash=irnode_content_hash(content),
                )
            ],
        )
    }
    source_xml = (
        b"""
        <akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
          <act><body><hcontainer eId="container_1"><section eId="sec_1"><num>1 \xc2\xa7</num><content>Base duty.</content></section></hcontainer></body></act>
        </akomaNtoso>
        """
    )
    source_text = source_xml.decode("utf-8")
    expected_start = source_text.index('<section eId="sec_1">')
    expected_end = source_text.index("</section>", expected_start) + len("</section>")

    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="2021-01-01",
        source_xml_provider=lambda sid: source_xml if sid == "2000/1" else None,
    )

    locator = payload["source_locator"]
    assert locator["char_span"] == [expected_start, expected_end]
    assert locator["detail"]["source_xml_span_status"] == "available"
    assert locator["detail"]["source_xml_span_match_basis"] == "fallback_eid"
    assert locator["detail"]["source_xml_xpath_match_count"] == 0
    assert locator["detail"]["source_xml_eid"] == "sec_1"
    assert "fallback eId matched one element" in locator["detail"]["char_span_basis"]


def test_public_resolve_provision_state_reports_unsupported_jurisdiction_without_replay() -> None:
    payload = resolve_provision_state(
        statute_id="ukpga/2000/1",
        jurisdiction="uk",
        provision="section:1",
        as_of="2024-01-01",
    )

    assert payload["schema"] == "lawvm.provision_state.v1"
    assert payload["spec_version"] == "0.4"
    assert payload["provision_status"] == "unsupported_jurisdiction"
    assert payload["supported_jurisdictions"] == ["fi"]


def test_build_provision_state_response_rejects_invalid_as_of() -> None:
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of="not-a-date",
    )

    assert payload["provision_status"] == "invalid_query"
    assert payload["diagnostic"]["code"] == "LAWVM_PROVISION_AS_OF_INVALID"
    assert payload["diagnostic"]["field"] == "as_of"
    assert payload["source_locator_status"] == "unavailable_invalid_query"
    assert payload["selection"] is None
    assert payload["resolved_address"] is None
    assert len(payload["hashes"]["derived_state_hash"]) == 64


def test_build_provision_state_response_rejects_whitespace_wrapped_as_of() -> None:
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1",
        as_of=" 2021-01-01 ",
    )

    assert payload["provision_status"] == "invalid_query"
    assert payload["diagnostic"]["code"] == "LAWVM_PROVISION_AS_OF_INVALID"
    assert payload["diagnostic"]["message"] == (
        "as_of must be exactly an ISO date in YYYY-MM-DD form"
    )
    assert payload["selection"] is None
    assert "text" not in payload


def test_public_resolve_provision_state_rejects_invalid_as_of_before_replay() -> None:
    payload = resolve_provision_state(
        statute_id="2023/703",
        jurisdiction="fi",
        provision="section:9",
        as_of="2026-99-99",
    )

    assert payload["provision_status"] == "invalid_query"
    assert payload["diagnostic"]["code"] == "LAWVM_PROVISION_AS_OF_INVALID"
    assert payload["diagnostic"]["message"] == (
        "as_of must be a real calendar date in YYYY-MM-DD form"
    )
    assert "text" not in payload
    assert payload["source_locator_status"] == "unavailable_invalid_query"


def test_public_resolve_provision_state_rejects_finnish_prose_selector_before_replay() -> None:
    payload = resolve_provision_state(
        statute_id="1992/1535",
        jurisdiction="fi",
        provision="127 a §",
        as_of="2024-06-01",
    )

    assert payload["provision_status"] == "invalid_address"
    assert payload["spec_version"] == "0.4"
    assert payload["diagnostic"]["code"] == "FI_PROVISION_SELECTOR_UNSUPPORTED_PROSE_NOTATION"
    assert payload["diagnostic"]["suggestions"] == ["section:127a"]
    assert payload["source_locator_status"] == "unavailable_invalid_provision"
    assert len(payload["hashes"]["derived_state_hash"]) == 64


def test_public_resolve_provision_state_rejects_finnish_hybrid_selector_before_replay() -> None:
    payload = resolve_provision_state(
        statute_id="1992/1535",
        jurisdiction="fi",
        provision="section:127 a §",
        as_of="2024-06-01",
    )

    assert payload["provision_status"] == "invalid_address"
    assert payload["diagnostic"]["code"] == "FI_PROVISION_SELECTOR_MALFORMED_HYBRID"
    assert payload["diagnostic"]["suggestions"] == ["section:127a"]


def test_public_resolve_provision_state_rejects_finnish_suffix_as_subsection() -> None:
    payload = resolve_provision_state(
        statute_id="1992/1535",
        jurisdiction="fi",
        provision="section:127/subsection:a",
        as_of="2024-06-01",
    )

    assert payload["provision_status"] == "invalid_address"
    assert payload["diagnostic"]["code"] == "FI_PROVISION_SELECTOR_SUFFIX_AS_SUBSECTION"
    assert payload["diagnostic"]["suggestions"] == ["section:127a"]


def test_public_resolve_provision_state_rejects_spaced_finnish_section_label() -> None:
    payload = resolve_provision_state(
        statute_id="2021/728",
        jurisdiction="fi",
        provision="section:2 d",
        as_of="2026-01-02",
        query_type="in_force",
    )

    assert payload["provision_status"] == "invalid_address"
    assert payload["diagnostic"]["code"] == (
        "FI_PROVISION_SELECTOR_NON_CANONICAL_SECTION_LABEL"
    )
    assert payload["diagnostic"]["suggestions"] == ["section:2d"]
    assert payload["source_locator_status"] == "unavailable_invalid_provision"


def test_build_provision_state_response_rejects_spaced_section_label_in_path() -> None:
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2021/728",
        jurisdiction="fi",
        provision="chapter:1/section:2 d",
        as_of="2026-01-02",
        query_type="in_force",
    )

    assert payload["provision_status"] == "invalid_address"
    assert payload["diagnostic"]["code"] == (
        "FI_PROVISION_SELECTOR_NON_CANONICAL_SECTION_LABEL"
    )
    assert payload["diagnostic"]["suggestions"] == ["section:2d"]


def test_build_provision_state_response_rejects_noncanonical_selector_whitespace() -> None:
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision=" section: 1 ",
        as_of="2021-01-01",
    )

    assert payload["provision_status"] == "invalid_address"
    assert payload["diagnostic"]["code"] == (
        "LAWVM_PROVISION_SELECTOR_NON_CANONICAL_WHITESPACE"
    )
    assert payload["diagnostic"]["suggestions"] == ["section:1"]
    assert payload["selection"] is None
    assert "text" not in payload


def test_public_resolve_provision_state_rejects_leading_trailing_selector_whitespace() -> None:
    payload = resolve_provision_state(
        statute_id="2021/618",
        jurisdiction="fi",
        provision=" section:47 ",
        as_of="2026-01-02",
        query_type="in_force",
    )

    assert payload["provision_status"] == "invalid_address"
    assert payload["diagnostic"]["code"] == (
        "LAWVM_PROVISION_SELECTOR_NON_CANONICAL_WHITESPACE"
    )
    assert payload["diagnostic"]["suggestions"] == ["section:47"]
    assert payload["resolved_address"] is None
    assert payload["selection"] is None


def test_public_resolve_provision_state_rejects_noncanonical_selector_before_replay() -> None:
    payload = resolve_provision_state(
        statute_id="2023/703",
        jurisdiction="fi",
        provision="chapter:2 /section:9",
        as_of="2026-06-02",
    )

    assert payload["provision_status"] == "invalid_address"
    assert payload["diagnostic"]["code"] == (
        "LAWVM_PROVISION_SELECTOR_NON_CANONICAL_WHITESPACE"
    )
    assert payload["diagnostic"]["suggestions"] == ["chapter:2/section:9"]
    assert payload["source_locator_status"] == "unavailable_invalid_provision"


def test_provision_state_cli_invalid_selector_prints_diagnostic_and_exits_2(capsys) -> None:
    args = SimpleNamespace(
        statute_id="1992/1535",
        jurisdiction="fi",
        provision="section:127 a §",
        as_of="2024-06-01",
        query_type="governing",
        territory=None,
        include_ir=False,
    )

    with pytest.raises(SystemExit) as raised:
        main(args)

    captured = capsys.readouterr()
    assert raised.value.code == 2
    assert "ERROR: invalid --provision 'section:127 a §'" in captured.err
    assert "help: try 'section:127a'" in captured.err
    payload = json.loads(captured.out)
    assert payload["provision_status"] == "invalid_address"
    assert payload["diagnostic"]["code"] == "FI_PROVISION_SELECTOR_MALFORMED_HYBRID"


def test_provision_state_cli_noncanonical_selector_prints_suggestion_and_exits_2(capsys) -> None:
    args = SimpleNamespace(
        statute_id="2023/703",
        jurisdiction="fi",
        provision="section: 9",
        as_of="2026-06-02",
        query_type="governing",
        territory=None,
        include_ir=False,
    )

    with pytest.raises(SystemExit) as raised:
        main(args)

    captured = capsys.readouterr()
    assert raised.value.code == 2
    assert "ERROR: invalid --provision 'section: 9'" in captured.err
    assert "help: try 'section:9'" in captured.err
    payload = json.loads(captured.out)
    assert payload["provision_status"] == "invalid_address"
    assert payload["diagnostic"]["code"] == (
        "LAWVM_PROVISION_SELECTOR_NON_CANONICAL_WHITESPACE"
    )


def test_provision_state_cli_spaced_section_label_exits_2(capsys) -> None:
    args = SimpleNamespace(
        statute_id="2021/728",
        jurisdiction="fi",
        provision="section:2 d",
        as_of="2026-01-02",
        query_type="in_force",
        territory=None,
        include_ir=False,
    )

    with pytest.raises(SystemExit) as raised:
        main(args)

    captured = capsys.readouterr()
    assert raised.value.code == 2
    assert "ERROR: invalid --provision 'section:2 d'" in captured.err
    assert "help: try 'section:2d'" in captured.err
    payload = json.loads(captured.out)
    assert payload["provision_status"] == "invalid_address"
    assert payload["diagnostic"]["code"] == (
        "FI_PROVISION_SELECTOR_NON_CANONICAL_SECTION_LABEL"
    )


def test_provision_state_cli_invalid_as_of_prints_diagnostic_and_exits_2(capsys) -> None:
    args = SimpleNamespace(
        statute_id="2023/703",
        jurisdiction="fi",
        provision="section:9",
        as_of="not-a-date",
        query_type="governing",
        territory=None,
        include_ir=False,
    )

    with pytest.raises(SystemExit) as raised:
        main(args)

    captured = capsys.readouterr()
    assert raised.value.code == 2
    assert "ERROR: invalid --as-of: as_of must be exactly an ISO date" in captured.err
    payload = json.loads(captured.out)
    assert payload["provision_status"] == "invalid_query"
    assert payload["diagnostic"]["code"] == "LAWVM_PROVISION_AS_OF_INVALID"


def test_provision_state_cli_address_not_found_prints_nearby_help(
    capsys,
    monkeypatch,
) -> None:
    actual = LegalAddress(path=(("chapter", "6"), ("section", "127 a")))
    payload = build_provision_state_response(
        timelines={actual: ProvisionTimeline(address=actual)},
        statute_id="1992/1535",
        jurisdiction="fi",
        provision="section:127a",
        as_of="2024-06-01",
    )

    def fake_resolve_provision_state(**kwargs):
        return payload

    monkeypatch.setattr(
        "lawvm.provision_state.resolve_provision_state",
        fake_resolve_provision_state,
    )
    args = SimpleNamespace(
        statute_id="1992/1535",
        jurisdiction="fi",
        provision="section:127a",
        as_of="2024-06-01",
        query_type="governing",
        territory=None,
        include_ir=False,
    )

    main(args)

    captured = capsys.readouterr()
    assert "nearest materialized addresses include: chapter:6/section:127 a" in captured.err
    emitted = json.loads(captured.out)
    assert emitted["provision_status"] == "address_not_found"


def test_provision_state_path_parser_rejects_malformed_segments() -> None:
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:1/not-a-segment",
        as_of="2021-01-01",
    )

    assert payload["provision_status"] == "invalid_address"
    assert payload["resolved_address"] is None
    assert payload["address_candidates"] == []


def test_provision_state_absent_finnish_section_suggests_real_nearby_address_only() -> None:
    actual = LegalAddress(path=(("chapter", "6"), ("section", "127 a")))
    timelines = {actual: ProvisionTimeline(address=actual)}

    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="1992/1535",
        jurisdiction="fi",
        provision="section:127a",
        as_of="2024-06-01",
    )

    assert payload["provision_status"] == "address_not_found"
    assert payload["resolved_address"] is None
    assert payload["address_candidates"] == []
    assert payload["diagnostic"]["code"] == "LAWVM_PROVISION_ADDRESS_NOT_FOUND"
    assert payload["diagnostic"]["suggestion_status"] == "non_authoritative_query_help_only"
    assert payload["diagnostic"]["nearby_address_candidates"] == [
        {
            "path": [
                {"kind": "chapter", "label": "6"},
                {"kind": "section", "label": "127 a"},
            ],
            "special": None,
            "text": "chapter:6/section:127 a",
        }
    ]


def test_resolve_address_nearby_suggestions_do_not_resolve_or_rewrite_query() -> None:
    actual = LegalAddress(path=(("section", "127 a"),))
    timelines = {actual: ProvisionTimeline(address=actual)}

    resolution = resolve_address(timelines, "section:127a")

    assert resolution.resolution_status == "address_not_found"
    assert resolution.address is None
    assert resolution.timeline is None
    assert resolution.candidates == ()
    assert resolution.suggestions == (actual,)


def test_provision_state_absent_numeric_section_suggests_close_real_sections() -> None:
    near = LegalAddress(path=(("section", "128"),))
    far = LegalAddress(path=(("section", "140"),))
    timelines = {
        near: ProvisionTimeline(address=near),
        far: ProvisionTimeline(address=far),
    }

    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:130",
        as_of="2021-01-01",
    )

    assert payload["provision_status"] == "address_not_found"
    assert [
        candidate["text"]
        for candidate in payload["diagnostic"]["nearby_address_candidates"]
    ] == ["section:128"]


# --- timeline-integrity surfacing ---------------------------------------------
# A replay abort / broken compile fold must never produce clean-looking answers.
# Break evidence is classified by lawvm.tools.timeline_integrity; the seam marks
# affected responses with status="timeline_unverified" plus a typed
# `timeline_broken_at` marker. Responses WITHOUT break evidence stay
# byte-identical (conditional hash member, same discipline as `expiry`).

from lawvm.core.phase_result import Finding
from lawvm.tools.timeline_integrity import (
    TimelineBreak,
    attach_effective_dates,
    timeline_breaks_from_findings,
)


def _occupancy_finding(*, non_primary: bool = False) -> Finding:
    detail: dict[str, object] = {
        "target_label": "29e",
        "current_occupancy": "absent",
        "allowed_from": ["substantive", "tombstone"],
    }
    if non_primary:
        detail["allowed_non_primary"] = True
    return Finding(
        kind="APPLY.OCCUPANCY_POLICY_VIOLATION",
        role="observation",
        stage="apply",
        source_statute="2025/1382",
        detail=detail,
        blocking=False,
    )


def _statute_break(effective: str = "2020-06-01") -> TimelineBreak:
    return TimelineBreak(
        amendment_id="2019/500",
        diagnostic_code="APPLY.OCCUPANCY_POLICY_VIOLATION",
        scope="statute",
        target_unit_kind="section",
        target_section="9",
        effective=effective,
    )


def test_timeline_break_classifier_known_occupancy_violation_is_address_scoped() -> None:
    breaks = timeline_breaks_from_findings([_occupancy_finding()])
    assert len(breaks) == 1
    assert breaks[0].scope == "address"
    assert breaks[0].amendment_id == "2025/1382"
    assert breaks[0].diagnostic_code == "APPLY.OCCUPANCY_POLICY_VIOLATION"
    assert breaks[0].target_section == "29e"


def test_timeline_break_classifier_targetless_occupancy_violation_is_statute_scoped() -> None:
    finding = _occupancy_finding()
    finding = Finding(
        kind=finding.kind,
        role=finding.role,
        stage=finding.stage,
        source_statute=finding.source_statute,
        detail={
            key: value
            for key, value in finding.detail.items()
            if key != "target_label"
        },
        blocking=finding.blocking,
    )

    breaks = timeline_breaks_from_findings([finding])

    assert len(breaks) == 1
    assert breaks[0].scope == "statute"
    assert breaks[0].target_section == ""


def test_legacy_occupancy_context_label_cannot_supply_a_chapter() -> None:
    base = _occupancy_finding()
    finding = Finding(
        kind=base.kind,
        role=base.role,
        stage=base.stage,
        source_statute=base.source_statute,
        detail={**base.detail, "ctx_label": "[2022/86] INSERT 11 luku 4b §"},
        blocking=base.blocking,
    )

    breaks = timeline_breaks_from_findings([finding])

    assert len(breaks) == 1
    assert breaks[0].scope == "address"
    assert breaks[0].target_chapter == ""
    assert breaks[0].target_address is None
    assert breaks[0].target_section == "29e"


def test_timeline_break_classifier_skips_allowed_non_primary_occupancy_note() -> None:
    assert timeline_breaks_from_findings([_occupancy_finding(non_primary=True)]) == ()


def test_timeline_break_classifier_failed_operation_is_address_scoped() -> None:
    finding = Finding(
        kind="APPLY.FAILED_OPERATION",
        role="obligation",
        stage="process_muutoslaki",
        source_statute="",
        detail={
            "amendment_id": "2022/378",
            "reason_code": "section_not_found",
            "target_unit_kind": "section",
            "target_section": "16",
            "target_chapter": None,
        },
        blocking=True,
    )
    breaks = timeline_breaks_from_findings([finding])
    assert len(breaks) == 1
    assert breaks[0].scope == "address"
    assert breaks[0].amendment_id == "2022/378"
    assert breaks[0].target_section == "16"
    assert breaks[0].reason == "section_not_found"


def test_timeline_break_classifier_timeline_fatal_detail_hook_is_statute_scoped() -> None:
    finding = Finding(
        kind="ELAB.SOURCE_PATHOLOGY",
        role="observation",
        stage="apply",
        source_statute="2024/9",
        detail={"timeline_fatal": True},
        blocking=False,
    )
    breaks = timeline_breaks_from_findings([finding])
    assert len(breaks) == 1
    assert breaks[0].scope == "statute"
    assert breaks[0].amendment_id == "2024/9"


def test_timeline_break_effective_dates_attach_from_lineage() -> None:
    breaks = attach_effective_dates(
        timeline_breaks_from_findings([_occupancy_finding()]),
        [{"statute_id": "2025/1382", "effective_date": "2026-01-01"}],
    )
    assert breaks[0].effective == "2026-01-01"


def test_provision_state_without_breaks_is_byte_identical() -> None:
    base = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
    )
    explicit_empty = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
        timeline_breaks=(),
    )
    assert base == explicit_empty
    assert "timeline_broken_at" not in base
    assert "timeline_integrity" not in base


def test_selected_response_exposes_recovery_diagnostics_without_hash_change() -> None:
    finding = Finding(
        kind="COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED",
        role="obligation",
        stage="coverage_analysis",
        source_statute="2019/1",
        blocking=True,
        detail={
            "message": "chapter-level INSERT plan proceeded with degraded confidence",
            "uncovered_count": 11,
            "total_units": 21,
            "uncov_ratio": 0.5238,
            "confidence": 0.75,
            "signals": ["new_chapter_insert"],
        },
    )

    clean = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
    )
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
        findings=(finding, finding),
    )

    assert payload["provision_status"] == "selected"
    assert payload["text"]["available"] is True
    assert payload["diagnostics"] == [
        {
            "code": "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED",
            "role": "obligation",
            "stage": "coverage_analysis",
            "source_statute": "2019/1",
            "finding_blocking": True,
            "seam_blocking": False,
            "detail": {
                "message": "chapter-level INSERT plan proceeded with degraded confidence",
                "uncovered_count": 11,
                "total_units": 21,
                "uncov_ratio": 0.5238,
                "confidence": 0.75,
                "signals": ("new_chapter_insert",),
            },
            "hash_role": "excluded_from_derived_state_hash",
        }
    ]
    assert payload["hashes"]["derived_state_hash"] == clean["hashes"]["derived_state_hash"]


def test_selected_response_recovery_diagnostics_are_source_and_target_scoped() -> None:
    matching = Finding(
        kind="APPLY.UNCOVERED_BODY_RECOVERY",
        role="obligation",
        stage="apply",
        source_statute="2019/1",
        blocking=True,
        detail={
            "message": "Uncovered-body insertion supplement was used.",
            "op_id": "uncovered_insert_1",
            "target_unit_kind": "section",
            "target_norm": "1",
            "target_chapter": "1",
            "barrier_code": "APPLY.UNCOVERED_BODY_RECOVERY",
        },
    )
    wrong_target = Finding(
        kind="APPLY.UNCOVERED_BODY_RECOVERY",
        role="obligation",
        stage="apply",
        source_statute="2019/1",
        blocking=True,
        detail={
            "message": "Uncovered-body insertion supplement was used.",
            "op_id": "uncovered_insert_2",
            "target_unit_kind": "section",
            "target_norm": "2",
            "target_chapter": "1",
            "barrier_code": "APPLY.UNCOVERED_BODY_RECOVERY",
        },
    )
    wrong_source = Finding(
        kind="COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED",
        role="obligation",
        stage="coverage_analysis",
        source_statute="2019/2",
        blocking=True,
        detail={"message": "wrong source"},
    )

    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
        findings=(matching, wrong_target, wrong_source),
    )

    assert [item["code"] for item in payload["diagnostics"]] == [
        "APPLY.UNCOVERED_BODY_RECOVERY"
    ]
    assert payload["diagnostics"][0]["detail"]["target_norm"] == "1"


def test_statute_scoped_break_blocks_post_break_query() -> None:
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
        timeline_breaks=(_statute_break("2020-06-01"),),
    )
    assert payload["provision_status"] == "timeline_unverified"
    assert payload["timeline_broken_at"] == {
        "amendment_id": "2019/500",
        "diagnostic_code": "APPLY.OCCUPANCY_POLICY_VIOLATION",
    }
    assert payload["timeline_integrity"]["blocking"] is True
    # Content must be withheld: an unproven timeline cannot assert text-state.
    assert payload["version"] is None
    assert payload["text"]["available"] is False
    assert payload["hashes"]["content_hash"] == ""
    clean = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
    )
    assert payload["hashes"]["derived_state_hash"] != clean["hashes"]["derived_state_hash"]


def test_statute_scoped_break_after_as_of_serves_with_warning_marker() -> None:
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
        timeline_breaks=(_statute_break("2022-01-01"),),
    )
    # The pre-break timeline is proven: serve the answer, keep the marker visible.
    assert payload["provision_status"] == "selected"
    assert payload["text"]["available"] is True
    assert payload["timeline_broken_at"]["amendment_id"] == "2019/500"
    assert payload["timeline_integrity"]["blocking"] is False
    clean = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
    )
    # The warning is part of the hashed state (a consumer pin must notice it).
    assert payload["hashes"]["derived_state_hash"] != clean["hashes"]["derived_state_hash"]


def test_undated_break_is_conservatively_blocking() -> None:
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
        timeline_breaks=(_statute_break(""),),
    )
    assert payload["provision_status"] == "timeline_unverified"
    assert payload["timeline_integrity"]["blocking"] is True


def test_address_scoped_break_only_affects_matching_target() -> None:
    failed_op_break = TimelineBreak(
        amendment_id="2022/378",
        diagnostic_code="APPLY.FAILED_OPERATION",
        scope="address",
        target_unit_kind="section",
        target_section="1",
        effective="2020-06-01",
        reason="section_not_found",
    )
    matching = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
        timeline_breaks=(failed_op_break,),
    )
    assert matching["provision_status"] == "timeline_unverified"
    assert matching["timeline_broken_at"]["amendment_id"] == "2022/378"

    other_target = TimelineBreak(
        amendment_id="2022/378",
        diagnostic_code="APPLY.FAILED_OPERATION",
        scope="address",
        target_unit_kind="section",
        target_section="99",
        effective="2020-06-01",
        reason="section_not_found",
    )
    unaffected = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
        timeline_breaks=(other_target,),
    )
    clean = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
    )
    # Non-matching targets must leave the response byte-identical.
    assert unaffected == clean


def test_blocking_break_overrides_unresolved_address_status() -> None:
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:404",
        as_of="2021-01-01",
        timeline_breaks=(_statute_break("2020-06-01"),),
    )
    # "address_not_found" would read as a legal fact ("no such provision"), but
    # the breaking amendment could have created the address: block instead.
    assert payload["provision_status"] == "timeline_unverified"
    assert payload["timeline_integrity"]["resolution_status"] == "address_not_found"
    assert payload["timeline_broken_at"]["amendment_id"] == "2019/500"


def test_timeline_integrity_flag_off_restores_prior_behavior(monkeypatch) -> None:
    monkeypatch.setenv("LAWVM_ENABLE_TIMELINE_INTEGRITY_SURFACING", "0")
    payload = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
        timeline_breaks=(_statute_break("2020-06-01"),),
    )
    assert payload["provision_status"] == "selected"
    assert "timeline_broken_at" not in payload


def test_provision_state_materializes_later_child_overlay_under_temporary_parent() -> None:
    parent_address = LegalAddress(path=(("chapter", "1"), ("section", "7")))
    child_1_address = LegalAddress(path=(*parent_address.path, ("subsection", "1")))
    child_2_address = LegalAddress(path=(*parent_address.path, ("subsection", "2")))
    base_section = _numbered_section(
        "7",
        (
            _subsection("1", "base child 1"),
            _subsection("2", "base child 2"),
        ),
    )
    base = IRStatute(
        statute_id="2000/1",
        title="Base",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(base_section,)),),
        ),
    )
    temporary_parent = _numbered_section(
        "7",
        (
            _subsection("1", "temporary child 1"),
            _subsection("2", "temporary child 2"),
        ),
    )
    timelines = {
        parent_address: ProvisionTimeline(
            address=parent_address,
            versions=[
                ProvisionVersion(
                    effective="2010-01-01",
                    enacted="2010-01-01",
                    expires="2020-01-01",
                    content=temporary_parent,
                    content_hash=irnode_content_hash(temporary_parent),
                )
            ],
        ),
        child_1_address: ProvisionTimeline(
            address=child_1_address,
            versions=[
                ProvisionVersion(
                    effective="2005-01-01",
                    enacted="2005-01-01",
                    content=_subsection("1", "older child 1"),
                )
            ],
        ),
        child_2_address: ProvisionTimeline(
            address=child_2_address,
            versions=[
                ProvisionVersion(
                    effective="2015-01-01",
                    enacted="2015-01-01",
                    content=_subsection("2", "later child 2"),
                )
            ],
        ),
    }

    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:7",
        as_of="2016-01-01",
        base=base,
        include_ir=True,
    )

    rendered = payload["text"]["rendered"]
    assert payload["provision_status"] == "selected"
    assert "temporary child 1" in rendered
    assert "older child 1" not in rendered
    assert "temporary child 2" not in rendered
    assert "later child 2" in rendered
    assert payload["content_derivation"]["mode"] == "pit_materialized_descendant_overlays"
    assert payload["hashes"]["content_hash"] == payload["content_derivation"][
        "materialized_content_hash"
    ]


# --- live-corpus specimen regression -------------------------------------------
# Consumer-reported specimen: 2014/1429 replay records an occupancy violation at
# 2025/1382 (timeline break), yet the seam used to serve clean-looking answers
# (status=selected / address_not_found with empty fields). The assertion is
# CONSISTENCY between recorded break evidence and the surfaced marker, so this
# test stays green if/when the underlying replay break is fixed: with evidence
# the response must be marked; without evidence it must be clean.

_FINLEX_CORPUS_AVAILABLE = (
    _FINLEX_ARCHIVE
).exists()


@pytest.fixture(scope="module")
def live_provision_state_runtime_for_statute():
    from lawvm.provision_state import compile_provision_state_runtime

    runtimes = {}

    def runtime_for(statute_id: str):
        runtime = runtimes.get(statute_id)
        if runtime is None:
            runtime = compile_provision_state_runtime(statute_id=statute_id)
            runtimes[statute_id] = runtime
        return runtime

    return runtime_for


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
@pytest.mark.slow
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=(
        "Known red (accounted 2026-08-27, red on the pre-seam-0.4 base "
        "too): the 1992/1535 section:125 read serves the typed blocking "
        "materialization_unverified refusal where this specimen expects "
        "the live qualified selected section. Owner: FI live-qualified "
        "selection under fail-closed whole-statute materialization. An "
        "unexpected pass (strict) or a changed failure class must retire "
        "or reclassify this accounting, never extend it silently."
    ),
)
def test_specimen_1992_1535_section_125_prefers_live_qualified_section(
    live_provision_state_runtime_for_statute,
) -> None:
    payload = live_provision_state_runtime_for_statute("1992/1535").resolve(
        jurisdiction="fi",
        provision="section:125",
        as_of="2026-06-11",
        query_type="in_force",
    )

    assert payload["provision_status"] == "selected"
    assert payload["resolved_address"]["text"] == "part:6/chapter:1/section:125"
    # The bare ``section:125`` query now resolves cleanly by unique suffix to
    # the live part-qualified section.  Earlier, an injected pure-kumotaan
    # REPEAL lost its enclosing part scope and landed on a bare ``section:125``
    # address, manufacturing a phantom tombstone timeline that shadowed the
    # live ``part:6/chapter:1/section:125`` one.  The resolver had to break
    # that tie via the ``unique_live_suffix_over_exact_tombstone`` seam.  With
    # the repeal now targeting the resolved part-scoped path, the phantom
    # tombstone is gone, leaving a single timeline ending in ``section:125`` —
    # so a plain unique-suffix match is the correct, more accurate mode.
    assert payload["address_match"]["mode"] == "unique_suffix"
    assert payload["version"]["content_state"] == "live"
    assert payload["source"]["statute_id"] == "2025/1141"
    assert "Työtulovähennys" in payload["text"]["rendered"]


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
@pytest.mark.slow
def test_specimen_1997_1412_section_11_drops_expired_temporary_items(
    live_provision_state_runtime_for_statute,
) -> None:
    payload = live_provision_state_runtime_for_statute("1997/1412").resolve(
        jurisdiction="fi",
        provision="section:11",
        as_of="2026-06-11",
        query_type="in_force",
    )

    rendered = payload["text"]["rendered"]
    assert payload["provision_status"] == "selected"
    assert "väliaikaisesta epidemiakorvauksesta" not in rendered
    assert "lapsilisälain (796/1992) 7 §:n 5 momentissa" not in rendered


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
@pytest.mark.parametrize("provision", ["section:6", "section:10"])
def test_specimen_2009_273_remote_conflict_pins_blanket_refusal(
    live_provision_state_runtime_for_statute, provision: str
) -> None:
    """273/2009 at 2026-06-10: both remote reads pin the conservative refusal.

    The statute carries exactly one whole-statute blocker
    (equal_rank_same_source_selection_conflict at section:11a/subsection:1),
    remote to both queried subtrees. These pins intentionally freeze the
    current blanket fail-closed behavior: 0.4 recognizes no query-scope
    proof profile (spec S2.5), so even provably-unaffected-looking reads
    refuse. They do not assert that a future certified scoped result must
    remain blocked under a later owner-ratified contract revision.
    """
    payload = live_provision_state_runtime_for_statute("2009/273").resolve(
        jurisdiction="fi",
        provision=provision,
        as_of="2026-06-10",
        query_type="in_force",
    )

    assert payload["provision_status"] == "materialization_unverified"
    assert payload["version"] is None
    assert payload["text"]["available"] is False
    assert payload["text"]["rendered"] == ""
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "blocking"
    assert account["value_disposition"] == "withheld"
    causes = account["blocking_causes"]
    assert [cause["rule_id"] for cause in causes] == [
        "timeline.equal_rank_same_source_selection_conflict"
    ]
    assert causes[0]["scope_kind"] == "timeline_issue"
    assert causes[0]["address"]["text"] == "section:11a/subsection:1"
    # The producer preserves ambiguity on this degraded_timeline_issues
    # shape; the projection exhibits it instead of dropping or crashing.
    assert all(entry["text"] for entry in account["ambiguous_addresses"])


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
def test_specimen_2016_258_section_7_exposes_child_overlay_in_parent_text(
    live_provision_state_runtime_for_statute,
) -> None:
    payload = live_provision_state_runtime_for_statute("2016/258").resolve(
        jurisdiction="fi",
        provision="section:7",
        as_of="2021-12-31",
    )

    assert payload["provision_status"] == "selected"
    rendered = payload["text"]["rendered"]
    assert "0,70 euroa sivulta" in rendered
    assert "1,40 euroa sivulta" in rendered
    assert "23 euroa levyltä" in rendered
    assert "0,60 euroa sivulta" not in rendered
    assert payload["content_derivation"]["mode"] == "pit_materialized_descendant_overlays"


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
def test_specimen_2011_948_embedded_sections_keep_projection_footing(
    live_provision_state_runtime_for_statute,
) -> None:
    """Sections owned by chapter 4a remain queryable with typed projection evidence."""
    runtime = live_provision_state_runtime_for_statute("2011/948")

    section_30a = runtime.resolve(
        jurisdiction="fi",
        provision="section:30a",
        as_of="2026-06-10",
        query_type="in_force",
    )
    section_30b = runtime.resolve(
        jurisdiction="fi",
        provision="section:30b",
        as_of="2026-06-10",
        query_type="in_force",
    )

    for payload in (section_30a, section_30b):
        assert payload["provision_status"] == "selected"
        assert payload["address_match"]["mode"] == "embedded_descendant_projection"
        assert payload["content_derivation"]["mode"] == (
            "pit_materialized_embedded_descendant"
        )
        assert payload["content_derivation"]["hash_role"] == (
            "included_in_content_hash_and_derived_state_hash"
        )
        assert payload["content_derivation"]["origin_address"]["text"] == "chapter:4a"
        assert payload["text"]["available"] is True


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
def test_specimen_2023_703_section_9_exposes_operation_source_witness(
    live_provision_state_runtime_for_statute,
) -> None:
    """Selected amended versions should carry the source johtolause witness."""
    payload = live_provision_state_runtime_for_statute("2023/703").resolve(
        jurisdiction="fi",
        provision="section:9",
        as_of="2026-06-02",
    )

    assert payload["provision_status"] == "selected"
    assert payload["source"]["statute_id"] == "2026/376"
    locator = payload["source_locator"]
    assert locator["detail"]["source_witness_status"] == (
        "operation_source_raw_text_available"
    )
    witness = locator["detail"]["source_witness"]
    assert witness["kind"] == "operation_source_raw_text"
    assert "lisätään" in witness["quote"]
    assert "9 §:ään" in witness["quote"]
    assert locator["quote_hash"] == witness["quote_hash"]
    assert locator["detail"]["hash_role"] == "excluded_from_derived_state_hash"


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
@pytest.mark.slow
def test_specimen_1972_66_injected_repeal_exposes_operation_source_witness(
    live_provision_state_runtime_for_statute,
) -> None:
    payload = live_provision_state_runtime_for_statute("1972/66").resolve(
        jurisdiction="fi",
        provision="chapter:4/section:27a",
        as_of="2020-12-11",
        query_type="in_force",
    )

    assert payload["provision_status"] == "selected"
    assert payload["version"]["content_state"] == "tombstone"
    assert payload["source"]["statute_id"] == "1982/684"
    assert payload["source"]["title"] == "Laki kansanterveyslain muuttamisesta"
    assert payload["source"]["enacted"] == "1982-09-17"
    locator = payload["source_locator"]
    detail = locator["detail"]
    assert detail["source_witness_status"] == "operation_source_raw_text_available"
    witness = detail["source_witness"]
    assert witness["kind"] == "operation_source_raw_text"
    assert "kumotaan" in witness["quote"]
    assert "4 luvun otsikko 27-39 §" in witness["quote"]
    assert locator["quote_hash"] == witness["quote_hash"]
    assert detail["operation_source_xml_span_status"] == "available"


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
def test_specimen_1996_1128_subsection_repeal_placeholder_is_tombstone_with_witness(
    live_provision_state_runtime_for_statute,
) -> None:
    payload = live_provision_state_runtime_for_statute("1996/1128").resolve(
        jurisdiction="fi",
        provision="section:4/subsection:4",
        as_of="2021-01-01",
        query_type="in_force",
    )

    assert payload["provision_status"] == "selected"
    assert payload["version"]["content_state"] == "tombstone"
    assert payload["text"]["available"] is False
    assert payload["hashes"]["content_hash"] == ""
    assert payload["hashes"]["structured_content_hash"] == ""
    assert payload["source"]["statute_id"] == "2019/1396"
    assert payload["source"]["title"] == (
        "Laki lasten kotihoidon ja yksityisen hoidon tuesta annetun lain muuttamisesta"
    )
    locator = payload["source_locator"]
    detail = locator["detail"]
    assert detail["source_witness_status"] == "operation_source_raw_text_available"
    witness = detail["source_witness"]
    assert "kumotaan" in witness["quote"]
    assert "4 §:n 4 momentti" in witness["quote"]


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
@pytest.mark.slow
def test_specimen_1972_66_snapshot_repeal_placeholder_exposes_source_witness(
    live_provision_state_runtime_for_statute,
) -> None:
    payload = live_provision_state_runtime_for_statute("1972/66").resolve(
        jurisdiction="fi",
        provision="chapter:4/section:27",
        as_of="2020-12-11",
        query_type="in_force",
    )

    assert payload["provision_status"] == "selected"
    assert payload["version"]["content_state"] == "tombstone"
    assert payload["text"]["available"] is False
    assert payload["source"]["statute_id"] == "2010/1327"
    locator = payload["source_locator"]
    detail = locator["detail"]
    assert detail["source_witness_status"] == "operation_source_raw_text_available"
    witness = detail["source_witness"]
    assert "kumotaan" in witness["quote"]
    assert "21―28, 28 a ja 40 §" in witness["quote"]
    assert detail["operation_source_xml_span_status"] == "available"


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
def test_specimen_2023_71_chapter_insert_recovery_warning_is_visible(
    live_provision_state_runtime_for_statute,
) -> None:
    payload = live_provision_state_runtime_for_statute("2023/71").resolve(
        jurisdiction="fi",
        provision="section:25c",
        as_of="2026-07-01",
    )

    assert payload["provision_status"] == "selected"
    assert payload["source"]["statute_id"] == "2025/1373"
    diagnostics = payload.get("diagnostics")
    assert isinstance(diagnostics, list)
    codes = [
        item["code"]
        for item in diagnostics
        if isinstance(item, dict)
    ]
    assert set(codes) >= {"COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED"}
    assert codes.count("COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED") == 1
    for item in diagnostics:
        assert item["source_statute"] == "2025/1373"
        assert item["seam_blocking"] is False
        assert item["hash_role"] == "excluded_from_derived_state_hash"


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
def test_specimen_2014_1429_broken_timeline_is_surfaced_not_clean() -> None:
    from tests.corpus_pin_helpers import replay_xml_for_test
    from lawvm.tools.timeline_integrity import (
        break_governs_as_of,
        sorted_breaks,
    )

    as_of = "2026-06-11"
    replay_meta: dict = {}
    master = replay_xml_for_test("2014/1429", quiet=True, replay_meta_out=replay_meta)
    breaks = sorted_breaks(
        attach_effective_dates(
            timeline_breaks_from_findings(master.findings),
            replay_meta.get("lineage") or (),
        )
    )
    governing_statute_breaks = tuple(
        item
        for item in breaks
        if item.scope == "statute" and break_governs_as_of(item, as_of)
    )

    payload = build_provision_state_response(
        timelines=master.timelines,
        statute_id="2014/1429",
        jurisdiction="fi",
        provision="section:30",
        as_of=as_of,
        title=master.title,
        timeline_breaks=breaks,
    )

    if governing_statute_breaks:
        # Broken timeline: the answer must be typed-unprovable, never a clean
        # legal fact. (Live as of 2026-06-11: break at 2025/1382.)
        assert payload["provision_status"] == "timeline_unverified"
        assert payload["timeline_broken_at"]["amendment_id"] == (
            governing_statute_breaks[0].amendment_id
        )
        assert payload["timeline_integrity"]["blocking"] is True
        assert payload["version"] is None
    else:
        # Replay break fixed upstream: the seam must serve cleanly again.
        assert payload["provision_status"] in ("selected", "absent")
        assert "timeline_broken_at" not in payload or (
            payload["timeline_integrity"]["blocking"] is False
        )


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
def test_specimen_2014_938_section_51_failed_apply_is_governed_by_snapshot() -> None:
    from tests.corpus_pin_helpers import replay_xml_for_test

    master = replay_xml_for_test("2014/938", quiet=True)
    governed = [
        finding
        for finding in master.findings
        if finding.kind == "APPLY.FAILED_OPERATION_GOVERNED_BY_TIMELINE_SNAPSHOT"
        and finding.detail.get("target_chapter") == "8"
        and finding.detail.get("target_section") == "51"
    ]

    assert not [
        finding
        for finding in master.findings
        if finding.kind == "APPLY.FAILED_OPERATION"
        and finding.detail.get("target_chapter") == "8"
        and finding.detail.get("target_section") == "51"
    ]
    assert not [
        item
        for item in timeline_breaks_from_findings(master.findings)
        if item.diagnostic_code == "APPLY.FAILED_OPERATION"
        and item.target_chapter == "8"
        and item.target_section == "51"
    ]
    if governed:
        assert all(
            finding.detail.get("target_chapter") == "8"
            and finding.detail.get("target_section") == "51"
            for finding in governed
        )

    payload = resolve_provision_state(
        statute_id="2014/938",
        jurisdiction="fi",
        provision="section:51",
        as_of="2026-06-11",
        query_type="in_force",
    )

    assert payload["provision_status"] == "selected"
    assert "timeline_integrity" not in payload
    assert payload["source"]["statute_id"] == "2024/910"
    assert "vuokraindeksi" not in payload["text"]["rendered"]


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
@pytest.mark.slow
def test_specimen_1992_1535_item_insert_failures_are_governed_by_parent_snapshot() -> None:
    from lawvm.finland.ops import FailedOp
    from tests.corpus_pin_helpers import replay_xml_for_test

    failed_ops: list[FailedOp] = []
    master = replay_xml_for_test(
        "1992/1535",
        mode="official_consolidation",
        quiet=True,
        failed_ops_out=failed_ops,
    )

    assert not [
        failed
        for failed in failed_ops
        if failed.amendment_id in {"1996/431", "2004/1288"}
        and failed.target_section == "76"
        and "76 § 1 mom" in failed.description
    ]

    governed = [
        finding
        for finding in master.findings
        if finding.kind == "APPLY.FAILED_OPERATION_GOVERNED_BY_PARENT_SNAPSHOT"
        and finding.detail.get("target_section") == "76"
        and finding.detail.get("target_subsection") == "1"
    ]
    descriptions = {finding.detail.get("failed_description") for finding in governed}

    legacy_descriptions = {
        "INSERT 76 § 1 mom 4a kohta",
        "INSERT 76 § 1 mom 4b kohta",
        "INSERT 76 § 1 mom 3a kohta",
    }
    if descriptions & legacy_descriptions:
        assert legacy_descriptions <= descriptions
        assert all(
            finding.detail.get("governance_basis")
            == "same_source_subsection_snapshot_payload_contains_item"
            for finding in governed
        )
        assert all(
            finding.detail.get("snapshot_op_id") == "snapshot_subsection_1_from_section_76"
            for finding in governed
        )


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
def test_specimen_1982_182_failed_container_noops_do_not_claim_tree_touches() -> None:
    from tests.corpus_pin_helpers import replay_xml_for_test

    replay_meta: dict = {}
    master = replay_xml_for_test(
        "1982/182",
        mode="official_consolidation",
        quiet=True,
        replay_meta_out=replay_meta,
    )

    assert not [
        finding
        for finding in master.findings
        if finding.kind == "REPLAY_FAILED_OP_MUTATED_TREE"
    ]
    assert not [
        event
        for event in replay_meta.get("apply_mutation_events", [])
        if event.get("helper") == "_apply_container_op"
        and event.get("outcome") == "failed"
        and (
            event.get("resolved_target_path")
            or event.get("created_paths")
            or event.get("removed_paths")
            or event.get("replaced_paths")
            or event.get("placeholder_created_paths")
            or event.get("placeholder_consumed_paths")
        )
    ]


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
@pytest.mark.slow
def test_specimen_1992_1535_item_replacement_does_not_mutate_section_heading() -> None:
    from tests.corpus_pin_helpers import replay_xml_for_test

    def path_ends_with_heading(path: object) -> bool:
        if not isinstance(path, (list, tuple)) or not path:
            return False
        tail = path[-1]
        return isinstance(tail, (list, tuple)) and bool(tail) and tail[0] == "heading"

    replay_meta: dict = {}
    master = replay_xml_for_test(
        "1992/1535",
        mode="official_consolidation",
        quiet=True,
        replay_meta_out=replay_meta,
    )

    assert not [
        finding
        for finding in master.findings
        if finding.kind == "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET"
        and finding.source_statute == "2001/196"
        and finding.detail.get("helper") == "_apply_deterministic_subsection_op"
        and any(path_ends_with_heading(path) for path in finding.detail.get("out_of_scope_paths", ()))
    ]
    assert not [
        event
        for event in replay_meta.get("apply_mutation_events", [])
        if event.get("source_statute") == "2001/196"
        and event.get("helper") == "_apply_deterministic_subsection_op"
        and (
            any(path_ends_with_heading(path) for path in event.get("created_paths", ()))
            or any(path_ends_with_heading(path) for path in event.get("replaced_paths", ()))
        )
    ]


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
def test_specimen_1997_1412_section_11_drops_expired_temporary_render_tails(
    live_provision_state_runtime_for_statute,
) -> None:
    payload = live_provision_state_runtime_for_statute("1997/1412").resolve(
        jurisdiction="fi",
        provision="section:11",
        as_of="2026-06-11",
        query_type="in_force",
    )

    rendered = payload["text"]["rendered"]
    assert payload["provision_status"] == "selected"
    assert "20:tä prosenttia" not in rendered
    assert "lapsilisälain" not in rendered
    assert "epidemiakorvauksesta" not in rendered
    assert "alle 18-vuotiaan tulonsaajan ansiotuloista" in rendered


@pytest.mark.skipif(not _FINLEX_CORPUS_AVAILABLE, reason="Finland corpus not available")
@pytest.mark.slow
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=(
        "Known red (accounted 2026-08-27, red on the pre-seam-0.4 base "
        "too): the 2002/1290 repealed-section insert replay yields no "
        "snapshot-governed occupancy rows where this specimen expects "
        "them. Owner: FI repealed-insert occupancy replay. An unexpected "
        "pass (strict) or a changed failure class must retire or "
        "reclassify this accounting, never extend it silently."
    ),
)
def test_specimen_2002_1290_repealed_section_insert_occupancy_is_governed_by_snapshot() -> None:
    from tests.corpus_pin_helpers import replay_xml_for_test

    master = replay_xml_for_test("2002/1290", quiet=True)
    governed = [
        finding
        for finding in master.findings
        if finding.kind == "APPLY.OCCUPANCY_POLICY_GOVERNED_BY_TIMELINE_SNAPSHOT"
        and finding.source_statute == "2011/509"
        and finding.detail.get("target_chapter") == "4"
        and finding.detail.get("target_section") == "6"
    ]

    assert governed
    assert not [
        finding
        for finding in master.findings
        if finding.kind == "APPLY.OCCUPANCY_POLICY_VIOLATION"
        and finding.source_statute == "2011/509"
        and finding.detail.get("target_label") == "6"
    ]
    assert not [
        item
        for item in timeline_breaks_from_findings(master.findings)
        if item.diagnostic_code == "APPLY.OCCUPANCY_POLICY_VIOLATION"
        and item.amendment_id == "2011/509"
        and item.target_section == "6"
    ]
    assert [
        item
        for item in timeline_breaks_from_findings(master.findings)
        if item.diagnostic_code == "APPLY.OCCUPANCY_POLICY_VIOLATION"
        and item.amendment_id == "2021/861"
        and item.target_chapter == "11"
        and item.target_section == "4c"
    ]

    payload = resolve_provision_state(
        statute_id="2002/1290",
        jurisdiction="fi",
        provision="chapter:6/section:6",
        as_of="2026-06-11",
        query_type="in_force",
    )

    assert payload["provision_status"] in ("selected", "absent")
    assert "timeline_integrity" not in payload


# --- seam 0.4: conserved materialization account --------------------------------


def _composite_read_fixture(
    *,
    parent_children: tuple[IRNode, ...],
    child_2_text: str | None = "later child 2",
    child_2_applicability: tuple[ScopePredicate, ...] = (),
    blocking_absence: bool = False,
) -> tuple[dict[LegalAddress, ProvisionTimeline], IRStatute]:
    """A composite parent read: selected parent, optional descendant overlay.

    ``blocking_absence`` adds a selected null-content version with no sealed
    write origin at an unrelated address, so absence admission fails and the
    whole-statute materialization carries a blocking cause.
    """
    parent_address = LegalAddress(path=(("chapter", "1"), ("section", "7")))
    child_2_address = LegalAddress(path=(*parent_address.path, ("subsection", "2")))
    absent_address = LegalAddress(path=(("chapter", "1"), ("section", "8")))
    base_section = _numbered_section(
        "7",
        (_subsection("1", "base child 1"), _subsection("2", "base child 2")),
    )
    base = IRStatute(
        statute_id="2000/1",
        title="Base",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(base_section,)),),
        ),
    )
    parent = _numbered_section("7", parent_children)
    timelines = {
        parent_address: ProvisionTimeline(
            address=parent_address,
            versions=[
                ProvisionVersion(
                    effective="2010-01-01",
                    enacted="2010-01-01",
                    content=parent,
                    content_hash=irnode_content_hash(parent),
                )
            ],
        ),
    }
    if child_2_text is not None:
        timelines[child_2_address] = ProvisionTimeline(
            address=child_2_address,
            versions=[
                ProvisionVersion(
                    effective="2015-01-01",
                    enacted="2015-01-01",
                    content=_subsection("2", child_2_text),
                    applicability=child_2_applicability,
                )
            ],
        )
    if blocking_absence:
        timelines[absent_address] = ProvisionTimeline(
            address=absent_address,
            versions=[
                ProvisionVersion(
                    effective="2012-01-01",
                    enacted="2012-01-01",
                    content=None,
                )
            ],
        )
    return timelines, base


def _composite_payload(
    timelines: dict[LegalAddress, ProvisionTimeline], base: IRStatute
) -> dict:
    return build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:7",
        as_of="2016-01-01",
        base=base,
        include_ir=True,
    )


def test_clean_substitution_emits_a_non_blocking_account() -> None:
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
    )
    payload = _composite_payload(timelines, base)
    assert payload["provision_status"] == "selected"
    assert "later child 2" in payload["text"]["rendered"]
    assert payload["content_derivation"]["mode"] == "pit_materialized_descendant_overlays"
    account = payload["materialization_integrity"]
    assert account["projection_schema"] == "lawvm.materialization_integrity_projection.v1"
    assert account["blocking_status"] == "clean"
    assert account["blocking_causes"] == []
    assert account["coverage_status"] == "present"
    assert account["value_disposition"] == "substituted"
    assert account["selector_binding"] == {
        "statute_id": "statute_id",
        "as_of": "query.as_of",
        "query_type": "query.query_type",
        "territory": "query.territory",
    }


def test_degraded_substitution_is_withheld_entirely() -> None:
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
        blocking_absence=True,
    )
    payload = _composite_payload(timelines, base)
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["version"] is None
    assert payload["text"]["available"] is False
    assert payload["text"]["rendered"] == ""
    assert "content_derivation" not in payload
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "blocking"
    assert account["value_disposition"] == "withheld"
    assert any(
        cause["rule_id"] == "timeline.selected_absence_missing_replay_origin"
        for cause in account["blocking_causes"]
    )


def test_clean_equality_emits_the_account_without_substitution() -> None:
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "base child 1"),
            _subsection("2", "later child 2"),
        ),
    )
    payload = _composite_payload(timelines, base)
    assert payload["provision_status"] == "selected"
    assert "content_derivation" not in payload
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "clean"
    assert account["value_disposition"] == "equal_no_substitution"


def test_degraded_equality_never_serves_the_retained_value() -> None:
    """The equality early-return must not erase the blocking account."""
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "base child 1"),
            _subsection("2", "later child 2"),
        ),
        blocking_absence=True,
    )
    payload = _composite_payload(timelines, base)
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["version"] is None
    assert payload["text"]["available"] is False
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "blocking"
    assert account["value_disposition"] == "withheld"


def test_missing_scope_read_is_unverified_with_dimensions() -> None:
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
        child_2_applicability=(
            ScopePredicate(dimension="territory", includes=frozenset({"England"})),
        ),
    )
    payload = _composite_payload(timelines, base)
    assert payload["provision_status"] == "materialization_unverified"
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "blocking"
    assert account["required_dimensions"] == ["territory"]
    assert any(
        cause["scope_kind"] == "missing_scope" for cause in account["blocking_causes"]
    )


def test_certificate_absence_blocks_even_when_materialized(monkeypatch) -> None:
    from dataclasses import replace as dc_replace

    import lawvm.provision_state_response as psr

    real = psr.materialize_pit_ex

    def certificateless(*args, **kwargs):
        return dc_replace(real(*args, **kwargs), certificate=None)

    monkeypatch.setattr(psr, "materialize_pit_ex", certificateless)
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
    )
    payload = _composite_payload(timelines, base)
    assert payload["provision_status"] == "materialization_unverified"
    account = payload["materialization_integrity"]
    assert account["coverage_status"] == "absent"
    assert any(
        cause["rule_id"] == "materialization_missing_coverage_certificate"
        for cause in account["blocking_causes"]
    )


def test_attempted_materialization_is_hash_committed_clean_or_blocking() -> None:
    from lawvm.provision_state_response import (
        MaterializationBlockingCause,
        MaterializationIntegrityProjection,
    )

    # Full path: an attempted-but-equal clean materialization is legal-state
    # identity. It must NOT hash identically with the same read where no
    # materialization was attempted at all (no descendant timeline): only
    # never-attempting responses hash byte-identically with 0.3 (spec S3).
    with_attempt, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "base child 1"),
            _subsection("2", "later child 2"),
        ),
    )
    without_attempt, _ = _composite_read_fixture(
        parent_children=(
            _subsection("1", "base child 1"),
            _subsection("2", "later child 2"),
        ),
        child_2_text=None,
    )
    attempted = _composite_payload(with_attempt, base)
    unattempted = _composite_payload(without_attempt, base)
    assert "materialization_integrity" in attempted
    assert "materialization_integrity" not in unattempted
    assert (
        attempted["hashes"]["derived_state_hash"]
        != unattempted["hashes"]["derived_state_hash"]
    )

    # Hash sensitivity: every projection member is committed, including the
    # value disposition of a CLEAN attempt and each blocking-cause member.
    clean_wire = MaterializationIntegrityProjection(
        blocking_status="clean",
        value_disposition="equal_no_substitution",
        blocking_causes=(),
        required_dimensions=(),
        ambiguous_addresses=(),
        coverage_status="present",
    ).to_wire()
    blocking_wire = MaterializationIntegrityProjection(
        blocking_status="blocking",
        value_disposition="withheld",
        blocking_causes=(
            MaterializationBlockingCause(
                rule_id="timeline.selected_absence_missing_replay_origin",
                scope_kind="timeline_issue",
                address=None,
            ),
        ),
        required_dimensions=(),
        ambiguous_addresses=(),
        coverage_status="present",
    ).to_wire()

    def _hash(materialization_integrity: dict | None = None) -> dict[str, str]:
        return _hash_payload(
            payload_status="materialization_unverified",
            statute_id="2000/1",
            jurisdiction="fi",
            query={"as_of": "2016-01-01", "query_type": "in_force", "territory": None},
            address=None,
            lineage=None,
            version=None,
            content_hash="",
            materialization_integrity=materialization_integrity,
        )

    base_hash = _hash(materialization_integrity=clean_wire)["derived_state_hash"]
    seen = {base_hash}
    for mutated in (
        None,
        blocking_wire,
        {**clean_wire, "value_disposition": "substituted"},
        {**clean_wire, "coverage_status": "absent"},
        {**clean_wire, "required_dimensions": ["territory"]},
        {
            **blocking_wire,
            "blocking_causes": [
                {
                    "rule_id": "timeline.equal_rank_same_source_selection_conflict",
                    "scope_kind": "timeline_issue",
                    "address": None,
                }
            ],
        },
        {
            **blocking_wire,
            "blocking_causes": [
                {
                    "rule_id": "timeline.selected_absence_missing_replay_origin",
                    "scope_kind": "timeline_issue",
                    "address": {
                        "path": [{"kind": "section", "label": "8"}],
                        "special": None,
                        "ordinals": [],
                        "root": None,
                        "text": "section:8",
                    },
                }
            ],
        },
        {
            **blocking_wire,
            "blocking_causes": [
                {
                    "rule_id": "timeline.selected_absence_missing_replay_origin",
                    "scope_kind": "timeline_issue",
                    "address": {
                        "path": [{"kind": "section", "label": "8"}],
                        "special": None,
                        "ordinals": [{"path_index": 0, "ordinal": 2}],
                        "root": None,
                        "text": "section:8",
                    },
                }
            ],
        },
        {
            **clean_wire,
            "ambiguous_addresses": [
                {
                    "path": [{"kind": "section", "label": "8"}],
                    "special": None,
                    "ordinals": [],
                    "root": None,
                    "text": "section:8",
                }
            ],
        },
    ):
        derived = _hash(materialization_integrity=mutated)["derived_state_hash"]
        assert derived not in seen
        seen.add(derived)


def _embedded_fixture(
    *, blocking_absence: bool
) -> tuple[dict[LegalAddress, ProvisionTimeline], IRStatute]:
    chapter_address = LegalAddress(path=(("chapter", "1"),))
    absent_address = LegalAddress(path=(("chapter", "1"), ("section", "8")))
    embedded_section = IRNode(kind=IRNodeKind.SECTION, label="9", text="live nine")
    chapter = IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(embedded_section,))
    base = IRStatute(
        statute_id="2000/1",
        title="Base",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.CHAPTER,
                    label="1",
                    children=(IRNode(kind=IRNodeKind.SECTION, label="9", text="base nine"),),
                ),
            ),
        ),
    )
    timelines = {
        chapter_address: ProvisionTimeline(
            address=chapter_address,
            versions=[
                ProvisionVersion(
                    effective="2010-01-01",
                    enacted="2010-01-01",
                    content=chapter,
                    content_hash=irnode_content_hash(chapter),
                )
            ],
        ),
    }
    if blocking_absence:
        timelines[absent_address] = ProvisionTimeline(
            address=absent_address,
            versions=[
                ProvisionVersion(
                    effective="2012-01-01",
                    enacted="2012-01-01",
                    content=None,
                )
            ],
        )
    return timelines, base


def test_embedded_descendant_resolution_carries_the_clean_account() -> None:
    timelines, base = _embedded_fixture(blocking_absence=False)
    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:9",
        as_of="2016-01-01",
        base=base,
    )
    assert payload["provision_status"] == "selected"
    assert "live nine" in payload["text"]["rendered"]
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "clean"


def test_embedded_descendant_blocking_overrides_address_not_found() -> None:
    timelines, base = _embedded_fixture(blocking_absence=True)
    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:9",
        as_of="2016-01-01",
        base=base,
    )
    assert payload["provision_status"] == "materialization_unverified"
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "blocking"
    assert account["value_disposition"] == "withheld"


def test_embedded_descendant_keeps_its_own_account_despite_descendant_timelines() -> None:
    """The resolved embedded account is never overwritten by a re-projection."""
    timelines, base = _embedded_fixture(blocking_absence=False)
    # A descendant timeline UNDER the embedded node would previously trigger a
    # second composite-ancestor materialization that replaced the account.
    descendant = LegalAddress(path=(("chapter", "1"), ("section", "9"), ("subsection", "1")))
    timelines[descendant] = ProvisionTimeline(
        address=descendant,
        versions=[
            ProvisionVersion(
                effective="2015-01-01",
                enacted="2015-01-01",
                content=_subsection("1", "nine sub one"),
            )
        ],
    )
    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:9",
        as_of="2016-01-01",
        base=base,
    )
    assert payload["provision_status"] == "selected"
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "clean"
    assert account["value_disposition"] == "embedded_projection"


def test_higher_priority_timeline_refusal_conserves_the_clean_embedded_account() -> None:
    """Full builder-to-consumer pin: a governing timeline break
    outranks an embedded-descendant selection; the producer withholds the
    value while honestly conserving the already-materialized clean embedded
    account, and the shared consumer invariant admits that exact payload."""
    from lawvm.api.domain import check_state_payload_materialization_invariant

    timelines, base = _embedded_fixture(blocking_absence=False)
    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:9",
        as_of="2016-01-01",
        base=base,
        timeline_breaks=(_statute_break("2015-06-01"),),
    )
    assert payload["provision_status"] == "timeline_unverified"
    assert payload["version"] is None
    assert payload["text"]["available"] is False
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "clean"
    assert account["value_disposition"] == "embedded_projection"
    check_state_payload_materialization_invariant(payload)


def test_reinserted_value_members_cannot_ride_a_ladder_refusal_carrier(
    monkeypatch,
) -> None:
    """The admitted embedded/ladder combination must still WITHHOLD the
    value at every full state-carrier admission. A hash-coherent
    ladder-refusal payload with the selected value members reinserted
    refuses through the shared invariant, StateResult, and SDK batch
    admission — not only at the bundle-row status codec — while the
    unmodified producer refusal is admitted."""
    from lawvm.api.domain import (
        BatchItem,
        StateQuery,
        StateResult,
        check_state_payload_materialization_invariant,
    )
    from lawvm.api.sdk import RemoteService
    from lawvm.api.service import default_release
    from lawvm.tools.certificate_bundle import seam_payload_derived_state_hash

    timelines, base = _embedded_fixture(blocking_absence=False)
    selected = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:9",
        as_of="2016-01-01",
        base=base,
    )
    assert selected["provision_status"] == "selected"
    refused_timelines, refused_base = _embedded_fixture(blocking_absence=False)
    refused = build_provision_state_response(
        timelines=refused_timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:9",
        as_of="2016-01-01",
        base=refused_base,
        timeline_breaks=(_statute_break("2015-06-01"),),
    )
    assert refused["provision_status"] == "timeline_unverified"

    forged = json.loads(json.dumps(refused))
    forged["version"] = selected["version"]
    forged["text"] = selected["text"]
    if selected.get("content_derivation") is not None:
        forged["content_derivation"] = selected["content_derivation"]
    for hash_member in ("content_hash", "structured_content_hash"):
        if selected["hashes"].get(hash_member):
            forged["hashes"][hash_member] = selected["hashes"][hash_member]
    forged["hashes"]["derived_state_hash"] = seam_payload_derived_state_hash(forged)

    with pytest.raises(ValueError, match="must not carry a version value"):
        check_state_payload_materialization_invariant(forged)
    query = StateQuery(statute_id="2000/1", provision="section:9", as_of="2016-01-01")
    release = default_release()
    with pytest.raises(ValueError, match="must not carry a version value"):
        StateResult(query=query, release=release, payload=forged)
    StateResult(query=query, release=release, payload=refused)

    remote = RemoteService("http://lawvm.invalid")
    monkeypatch.setattr(remote, "current_release", lambda: release)
    submitted = (BatchItem(key="a", op="state", query=query),)
    hostile = {
        "release": "dev",
        "items": [{"key": "a", "op": "state", "ok": True, "data": forged}],
    }
    monkeypatch.setattr(remote, "_post", lambda _path, _body, **_kwargs: {"data": hostile})
    with pytest.raises(ValueError, match="must not carry a version value"):
        remote.batch(submitted)


def test_reinserted_structured_ir_cannot_ride_a_refusal_carrier(
    monkeypatch,
) -> None:
    """Structured IR is a separately served state value deliberately
    OUTSIDE the derived_state_hash preimage, so a refusal carrier given the
    selected response's ir stays hash-coherent — the withholding relation
    must refuse the member itself at the shared invariant, StateResult, and
    SDK batch admission, on the clean ladder refusal AND the blocking
    composite, while the honest producer refusals (ir null or omitted
    under include_ir) stay admitted."""
    from lawvm.api.domain import (
        BatchItem,
        StateQuery,
        StateResult,
        check_state_payload_materialization_invariant,
    )
    from lawvm.api.sdk import RemoteService
    from lawvm.api.service import default_release
    from lawvm.tools.certificate_bundle import seam_payload_derived_state_hash

    timelines, base = _embedded_fixture(blocking_absence=False)
    selected = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:9",
        as_of="2016-01-01",
        base=base,
        include_ir=True,
    )
    assert selected["provision_status"] == "selected"
    assert selected["ir"] is not None

    refused_timelines, refused_base = _embedded_fixture(blocking_absence=False)
    refused = build_provision_state_response(
        timelines=refused_timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:9",
        as_of="2016-01-01",
        base=refused_base,
        timeline_breaks=(_statute_break("2015-06-01"),),
        include_ir=True,
    )
    assert refused["provision_status"] == "timeline_unverified"
    assert "ir" in refused and refused["ir"] is None

    blocking_timelines, blocking_base = _embedded_fixture(blocking_absence=True)
    blocking = build_provision_state_response(
        timelines=blocking_timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:9",
        as_of="2016-01-01",
        base=blocking_base,
        include_ir=True,
    )
    assert blocking["provision_status"] == "materialization_unverified"
    # The embedded blocking path omits the member entirely; absent and null
    # are BOTH honest withholding shapes — only a present value refuses.
    assert blocking.get("ir") is None

    query = StateQuery(statute_id="2000/1", provision="section:9", as_of="2016-01-01")
    release = default_release()
    remote = RemoteService("http://lawvm.invalid")
    monkeypatch.setattr(remote, "current_release", lambda: release)
    submitted = (BatchItem(key="a", op="state", query=query),)
    for honest in (refused, blocking):
        forged = json.loads(json.dumps(honest))
        forged["ir"] = selected["ir"]
        # The threat is hash-coherent: ir is outside the seam §3 preimage,
        # so the recorded refusal hash recomputes unchanged over the forgery.
        assert (
            seam_payload_derived_state_hash(forged)
            == honest["hashes"]["derived_state_hash"]
        )
        with pytest.raises(
            ValueError, match="must not carry a structured ir value"
        ):
            check_state_payload_materialization_invariant(forged)
        with pytest.raises(
            ValueError, match="must not carry a structured ir value"
        ):
            StateResult(query=query, release=release, payload=forged)
        hostile = {
            "release": "dev",
            "items": [{"key": "a", "op": "state", "ok": True, "data": forged}],
        }
        monkeypatch.setattr(
            remote, "_post", lambda _path, _body, _h=hostile, **_kwargs: {"data": _h}
        )
        with pytest.raises(
            ValueError, match="must not carry a structured ir value"
        ):
            remote.batch(submitted)
        StateResult(query=query, release=release, payload=honest)


def test_reinserted_value_cannot_ride_a_no_account_refusal_carrier(
    monkeypatch,
) -> None:
    """The never-attempting route withholds too. A non-selected response
    carrying NO materialization account at all (genuine direct-timeline
    absent, or an unresolved conserve shape) must still refuse a reinserted
    selected value member at every full state-carrier admission: without
    the no-account branch the clean-relation block never runs, so an
    account-less payload would bypass the whole withholding relation while
    its recorded derived_state_hash stays coherent (ir is outside the seam
    §3 preimage). A re-rooted version reinsertion refuses on the same
    route, and the honest producer payloads stay admitted."""
    from lawvm.api.domain import (
        BatchItem,
        StateQuery,
        StateResult,
        check_state_payload_materialization_invariant,
    )
    from lawvm.api.sdk import RemoteService
    from lawvm.api.service import default_release
    from lawvm.tools.certificate_bundle import seam_payload_derived_state_hash

    selected = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2021-01-01",
        include_ir=True,
    )
    assert selected["provision_status"] == "selected"
    assert "materialization_integrity" not in selected
    assert selected["ir"] is not None

    absent = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:1/section:1",
        as_of="2010-01-01",
        include_ir=True,
    )
    assert absent["provision_status"] == "absent"
    assert "materialization_integrity" not in absent

    not_found = build_provision_state_response(
        timelines=_timeline(),
        statute_id="2000/1",
        jurisdiction="fi",
        provision="chapter:2/section:9",
        as_of="2021-01-01",
        include_ir=True,
    )
    assert not_found["provision_status"] == "address_not_found"
    assert "materialization_integrity" not in not_found

    release = default_release()
    remote = RemoteService("http://lawvm.invalid")
    for honest, provision in (
        (absent, "chapter:1/section:1"),
        (not_found, "chapter:2/section:9"),
    ):
        assert honest.get("ir") is None
        as_of = honest["query"]["as_of"]
        query = StateQuery(
            statute_id="2000/1", provision=provision, as_of=as_of
        )
        forged = json.loads(json.dumps(honest))
        forged["ir"] = selected["ir"]
        # The ir substitution is hash-coherent: the member is outside the
        # seam §3 preimage, so the recorded hash recomputes unchanged.
        assert (
            seam_payload_derived_state_hash(forged)
            == honest["hashes"]["derived_state_hash"]
        )
        with pytest.raises(
            ValueError, match="must not carry a structured ir value"
        ):
            check_state_payload_materialization_invariant(forged)
        with pytest.raises(
            ValueError, match="must not carry a structured ir value"
        ):
            StateResult(query=query, release=release, payload=forged)
        monkeypatch.setattr(
            remote, "_post", lambda _path, _body, _f=forged, **_kwargs: {"data": _f}
        )
        monkeypatch.setattr(remote, "current_release", lambda: release)
        with pytest.raises(
            ValueError, match="must not carry a structured ir value"
        ):
            remote.state(query)
        hostile = {
            "release": "dev",
            "items": [{"key": "a", "op": "state", "ok": True, "data": forged}],
        }
        monkeypatch.setattr(
            remote, "_post", lambda _path, _body, _h=hostile, **_kwargs: {"data": _h}
        )
        with pytest.raises(
            ValueError, match="must not carry a structured ir value"
        ):
            remote.batch((BatchItem(key="a", op="state", query=query),))
        StateResult(query=query, release=release, payload=honest)

    # The bypass was broader than ir: a RE-ROOTED version reinsertion on the
    # account-less route must refuse through the same relation.
    forged_version = json.loads(json.dumps(absent))
    forged_version["version"] = selected["version"]
    forged_version["hashes"]["derived_state_hash"] = (
        seam_payload_derived_state_hash(forged_version)
    )
    with pytest.raises(ValueError, match="must not carry a version value"):
        StateResult(
            query=StateQuery(
                statute_id="2000/1",
                provision="chapter:1/section:1",
                as_of="2010-01-01",
            ),
            release=release,
            payload=forged_version,
        )


def test_clean_target_missing_is_the_absent_outcome_with_no_value(monkeypatch) -> None:
    """A clean-account target absence is the existing non-selected outcome.

    Materialization degradation is owned by core alone (spec S2.5): a clean
    bound account whose materialized tree lacks the selected composite node
    never manufactures a seam-local blocking cause — and the unreconciled
    timeline version is NEVER served. The authoritative materialized
    whole-statute state supplies no node at the address, so the read emits
    the existing non-selected target-resolution outcome (absent) with the
    clean projection carried at value_disposition=no_value.
    """
    from dataclasses import replace as dc_replace

    import lawvm.provision_state_response as psr

    real = psr.materialize_pit_ex

    def target_dropping(*args, **kwargs):
        result = real(*args, **kwargs)
        empty_statute = dc_replace(
            result.statute,
            body=IRNode(kind=IRNodeKind.BODY, children=()),
        )
        return dc_replace(result, statute=empty_statute)

    monkeypatch.setattr(psr, "materialize_pit_ex", target_dropping)
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
    )
    payload = _composite_payload(timelines, base)
    assert payload["provision_status"] == "absent"
    assert payload["version"] is None
    assert payload["text"]["available"] is False
    assert payload["text"]["rendered"] == ""
    assert "selected child 1" not in payload["text"]["rendered"]
    assert "content_derivation" not in payload
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "clean"
    assert account["value_disposition"] == "no_value"
    assert account["blocking_causes"] == []


def test_zero_issue_missing_scope_blocks_through_the_seam(monkeypatch) -> None:
    """A constructor-valid missing-scope result with zero issues still blocks here."""
    from dataclasses import replace as dc_replace

    import lawvm.provision_state_response as psr

    real = psr.materialize_pit_ex

    def scope_degrading(*args, **kwargs):
        result = real(*args, **kwargs)
        certificate = (
            dc_replace(result.certificate, required_dimensions=("territory",))
            if result.certificate is not None
            else None
        )
        return dc_replace(
            result,
            materialization_status="degraded_missing_scope",
            issues=(),
            required_dimensions=("territory",),
            certificate=certificate,
        )

    monkeypatch.setattr(psr, "materialize_pit_ex", scope_degrading)
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
    )
    payload = _composite_payload(timelines, base)
    assert payload["provision_status"] == "materialization_unverified"
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "blocking"
    assert account["required_dimensions"] == ["territory"]
    assert [cause["scope_kind"] for cause in account["blocking_causes"]] == ["missing_scope"]


def test_derived_state_hash_recomputes_from_the_documented_preimage() -> None:
    """§3 is literally reproducible with stdlib json/hashlib over payload data.

    No helper from the implementation under test participates: the preimage is
    rebuilt from the documented key list using the emitted payload members,
    for a resolved blocking response (conditional member committed), an
    unresolved blocking response (lineage=null despite an emitted lineage
    block), and a clean selected response (0.3 preimage set).
    """
    import hashlib as _hashlib
    import json as _json

    def _sha(preimage: dict) -> str:
        encoded = _json.dumps(
            preimage, ensure_ascii=True, sort_keys=True, separators=(",", ":")
        )
        return _hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def _query_keys(query: dict) -> dict:
        return {
            k: query.get(k)
            for k in ("statute_id", "provision", "as_of", "query_type", "territory")
        }

    def _address_keys(address: dict | None) -> dict | None:
        if address is None:
            return None
        return {k: address.get(k) for k in ("path", "special", "text")}

    def _version_keys(version: dict | None) -> dict | None:
        if version is None:
            return None
        return {
            k: version.get(k)
            for k in (
                "effective",
                "enacted",
                "expires",
                "variant_kind",
                "content_state",
                "applicability",
            )
        }

    def _lineage_keys(lineage: dict) -> dict:
        return {
            "lineage_status": lineage.get("lineage_status"),
            "address_chain": lineage.get("address_chain", []),
            "migration_event_count_considered": lineage.get(
                "migration_event_count_considered", 0
            ),
        }

    def _projection_view(projection: dict) -> dict:
        return {
            "projection_schema": projection["projection_schema"],
            "blocking_status": projection["blocking_status"],
            "value_disposition": projection["value_disposition"],
            "blocking_causes": projection["blocking_causes"],
            "required_dimensions": projection["required_dimensions"],
            "ambiguous_addresses": projection["ambiguous_addresses"],
            "coverage_status": projection["coverage_status"],
            "selector_binding": projection["selector_binding"],
        }

    # Resolved blocking response.
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
        blocking_absence=True,
    )
    payload = _composite_payload(timelines, base)
    assert payload["provision_status"] == "materialization_unverified"
    preimage = {
        "schema": "lawvm.provision_state.v1",
        "provision_status": payload["provision_status"],
        "jurisdiction": "fi",
        "statute_id": "2000/1",
        "query": _query_keys(payload["query"]),
        "resolved_address": _address_keys(payload["resolved_address"]),
        "lineage": _lineage_keys(payload["lineage"]),
        "version": _version_keys(payload["version"]),
        "content_hash": payload["hashes"]["content_hash"],
        "materialization_integrity": _projection_view(payload["materialization_integrity"]),
    }
    assert payload["hashes"]["derived_state_hash"] == _sha(preimage)

    # Unresolved blocking response (embedded path): lineage hashes as null
    # even though the payload emits a lineage block.
    emb_timelines, emb_base = _embedded_fixture(blocking_absence=True)
    emb_payload = build_provision_state_response(
        timelines=emb_timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:9",
        as_of="2016-01-01",
        base=emb_base,
    )
    assert emb_payload["provision_status"] == "materialization_unverified"
    emb_preimage = {
        "schema": "lawvm.provision_state.v1",
        "provision_status": "materialization_unverified",
        "jurisdiction": "fi",
        "statute_id": "2000/1",
        "query": _query_keys(emb_payload["query"]),
        "resolved_address": None,
        "lineage": None,
        "version": None,
        "content_hash": "",
        "materialization_integrity": _projection_view(
            emb_payload["materialization_integrity"]
        ),
    }
    assert emb_payload["hashes"]["derived_state_hash"] == _sha(emb_preimage)

    # Clean selected response WITH an attempted materialization: the complete
    # projection is in the preimage.
    clean_timelines, clean_base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "base child 1"),
            _subsection("2", "later child 2"),
        ),
    )
    clean_payload = _composite_payload(clean_timelines, clean_base)
    assert clean_payload["provision_status"] == "selected"
    clean_preimage = {
        "schema": "lawvm.provision_state.v1",
        "provision_status": "selected",
        "jurisdiction": "fi",
        "statute_id": "2000/1",
        "query": _query_keys(clean_payload["query"]),
        "resolved_address": _address_keys(clean_payload["resolved_address"]),
        "lineage": _lineage_keys(clean_payload["lineage"]),
        "version": _version_keys(clean_payload["version"]),
        "content_hash": clean_payload["hashes"]["content_hash"],
        "materialization_integrity": _projection_view(
            clean_payload["materialization_integrity"]
        ),
    }
    assert clean_payload["hashes"]["derived_state_hash"] == _sha(clean_preimage)

    # Never-attempted response: the preimage is exactly the 0.3 set.
    bare_timelines, bare_base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "base child 1"),
            _subsection("2", "later child 2"),
        ),
        child_2_text=None,
    )
    bare_payload = _composite_payload(bare_timelines, bare_base)
    assert bare_payload["provision_status"] == "selected"
    assert "materialization_integrity" not in bare_payload
    bare_preimage = {
        "schema": "lawvm.provision_state.v1",
        "provision_status": "selected",
        "jurisdiction": "fi",
        "statute_id": "2000/1",
        "query": _query_keys(bare_payload["query"]),
        "resolved_address": _address_keys(bare_payload["resolved_address"]),
        "lineage": _lineage_keys(bare_payload["lineage"]),
        "version": _version_keys(bare_payload["version"]),
        "content_hash": bare_payload["hashes"]["content_hash"],
    }
    assert bare_payload["hashes"]["derived_state_hash"] == _sha(bare_preimage)


def test_projection_validator_rejects_cross_field_incoherence() -> None:
    from lawvm.api.domain import validated_materialization_projection

    def projection(**overrides) -> dict:
        base = {
            "projection_schema": "lawvm.materialization_integrity_projection.v1",
            "blocking_status": "clean",
            "value_disposition": "equal_no_substitution",
            "blocking_causes": [],
            "required_dimensions": [],
            "ambiguous_addresses": [],
            "coverage_status": "present",
            "selector_binding": {
                "statute_id": "statute_id",
                "as_of": "query.as_of",
                "query_type": "query.query_type",
                "territory": "query.territory",
            },
        }
        base.update(overrides)
        return base

    cause = {
        "rule_id": "timeline.ambiguous_suffix",
        "scope_kind": "timeline_issue",
        "address": None,
    }
    # The wire blocking label must agree with the cause population, both ways.
    with pytest.raises(ValueError, match="never trusted"):
        validated_materialization_projection(projection(blocking_causes=[cause]))
    with pytest.raises(ValueError, match="never trusted"):
        validated_materialization_projection(projection(blocking_status="blocking"))
    # A non-closed blocking label (including a bare Boolean) is rejected.
    with pytest.raises(ValueError, match="blocking or clean"):
        validated_materialization_projection(projection(blocking_status=True))
    # Closed key set.
    del_projection = projection()
    del del_projection["blocking_status"]
    with pytest.raises(ValueError, match="closed projection keys"):
        validated_materialization_projection(del_projection)
    # Withheld iff blocking, in BOTH directions.
    with pytest.raises(ValueError, match="withheld iff"):
        validated_materialization_projection(projection(value_disposition="withheld"))
    with pytest.raises(ValueError, match="withheld iff"):
        validated_materialization_projection(
            projection(blocking_status="blocking", blocking_causes=[cause])
        )
    # A foreign schema id or tampered selector aliasing is rejected.
    with pytest.raises(ValueError, match="projection_schema"):
        validated_materialization_projection(
            projection(projection_schema="lawvm.materialization_integrity.v1")
        )
    with pytest.raises(ValueError, match="selector_binding"):
        validated_materialization_projection(
            projection(selector_binding={"statute_id": "statute_id"})
        )
    # Certificate coherence in both directions.
    with pytest.raises(ValueError, match="absent coverage certificate"):
        validated_materialization_projection(projection(coverage_status="absent"))
    cert_cause = {
        "rule_id": "materialization_missing_coverage_certificate",
        "scope_kind": "missing_coverage_certificate",
        "address": None,
    }
    with pytest.raises(ValueError, match="missing-certificate cause"):
        validated_materialization_projection(
            projection(
                blocking_status="blocking",
                value_disposition="withheld",
                blocking_causes=[cert_cause],
            )
        )
    # target_missing left the scope vocabulary: materialization degradation is
    # owned by core alone.
    with pytest.raises(ValueError, match="unknown scope_kind"):
        validated_materialization_projection(
            projection(
                blocking_status="blocking",
                value_disposition="withheld",
                blocking_causes=[{**cause, "scope_kind": "target_missing"}],
            )
        )
    # A lossy string address is rejected: causes carry the canonical
    # structured address projection.
    with pytest.raises(ValueError, match="structured address"):
        validated_materialization_projection(
            projection(
                blocking_status="blocking",
                value_disposition="withheld",
                blocking_causes=[{**cause, "address": "section:1"}],
            )
        )
    # Canonicalization attacks: unsorted rows, exact duplicates, forged
    # display text, missing identity members, and reserved rule ids under
    # the wrong scope all refuse.
    cause_z = {**cause, "rule_id": "timeline.unsupported_text_action"}
    with pytest.raises(ValueError, match="canonical structural order"):
        validated_materialization_projection(
            projection(
                blocking_status="blocking",
                value_disposition="withheld",
                blocking_causes=[cause_z, cause],
            )
        )
    with pytest.raises(ValueError, match="exact\\s+duplicates"):
        validated_materialization_projection(
            projection(
                blocking_status="blocking",
                value_disposition="withheld",
                blocking_causes=[cause, dict(cause)],
            )
        )
    full_address = {
        "path": [{"kind": "section", "label": "1"}],
        "special": None,
        "ordinals": [],
        "root": None,
        "text": "section:1",
    }
    with pytest.raises(ValueError, match="canonical rendering"):
        validated_materialization_projection(
            projection(
                blocking_status="blocking",
                value_disposition="withheld",
                blocking_causes=[
                    {**cause, "address": {**full_address, "text": "section:2"}}
                ],
            )
        )
    with pytest.raises(ValueError, match="exactly path, special, ordinals"):
        validated_materialization_projection(
            projection(
                blocking_status="blocking",
                value_disposition="withheld",
                blocking_causes=[
                    {
                        **cause,
                        "address": {
                            k: v for k, v in full_address.items() if k != "ordinals"
                        },
                    }
                ],
            )
        )
    with pytest.raises(ValueError, match="canonical missing-scope rule id"):
        validated_materialization_projection(
            projection(
                blocking_status="blocking",
                value_disposition="withheld",
                blocking_causes=[{**cause, "scope_kind": "missing_scope"}],
            )
        )
    with pytest.raises(ValueError, match="masquerade"):
        validated_materialization_projection(
            projection(
                blocking_status="blocking",
                value_disposition="withheld",
                blocking_causes=[
                    {
                        **cause,
                        "rule_id": "materialization_degraded_missing_scope",
                    }
                ],
            )
        )
    with pytest.raises(ValueError, match="never\\s+carries an address"):
        validated_materialization_projection(
            projection(
                blocking_status="blocking",
                value_disposition="withheld",
                coverage_status="absent",
                blocking_causes=[
                    {
                        "rule_id": "materialization_missing_coverage_certificate",
                        "scope_kind": "missing_coverage_certificate",
                        "address": full_address,
                    }
                ],
            )
        )
    # The ambiguity member is validated with the same rigor.
    with pytest.raises(ValueError, match="must be structured addresses"):
        validated_materialization_projection(
            projection(ambiguous_addresses=[None])
        )
    with pytest.raises(ValueError, match="must be unique"):
        validated_materialization_projection(
            projection(ambiguous_addresses=[full_address, dict(full_address)])
        )
    # Timeline rule ids are closed against the registered producer
    # vocabulary: an invented id is a forged cause, never a diagnostic.
    with pytest.raises(ValueError, match="registered blocking timeline rule id"):
        validated_materialization_projection(
            projection(
                blocking_status="blocking",
                value_disposition="withheld",
                blocking_causes=[{**cause, "rule_id": "timeline.softened_rule"}],
            )
        )


def test_projection_validator_accepts_honest_core_address_shapes() -> None:
    """Core permits an empty path (whole-statute / compartment-root address)
    and an empty label; the shared decoder must accept exactly what the
    producer codec emits for those legal shapes — refusal here would be a
    fail-closed wall against an honest core account."""
    from lawvm.api.domain import validated_materialization_projection
    from lawvm.provision_state_response import _cause_address_wire

    def blocking_projection(address_wire) -> dict:
        return {
            "projection_schema": "lawvm.materialization_integrity_projection.v1",
            "blocking_status": "blocking",
            "value_disposition": "withheld",
            "blocking_causes": [
                {
                    "rule_id": "timeline.ambiguous_suffix",
                    "scope_kind": "timeline_issue",
                    "address": address_wire,
                }
            ],
            "required_dimensions": [],
            "ambiguous_addresses": [],
            "coverage_status": "present",
            "selector_binding": {
                "statute_id": "statute_id",
                "as_of": "query.as_of",
                "query_type": "query.query_type",
                "territory": "query.territory",
            },
        }

    whole_statute = _cause_address_wire(LegalAddress(path=()))
    assert whole_statute["path"] == [] and whole_statute["text"] == ""
    validated_materialization_projection(blocking_projection(whole_statute))
    compartment_root = _cause_address_wire(LegalAddress(path=(), root="supplements"))
    validated_materialization_projection(blocking_projection(compartment_root))
    empty_label = _cause_address_wire(
        LegalAddress(path=(("section", "1"), ("subsection", "")))
    )
    validated_materialization_projection(blocking_projection(empty_label))
    # An empty KIND stays refused — core itself forbids it.
    with pytest.raises(ValueError, match="non-empty kind"):
        validated_materialization_projection(
            blocking_projection(
                {
                    "path": [{"kind": "", "label": "1"}],
                    "special": None,
                    "ordinals": [],
                    "root": None,
                    "text": ":1",
                }
            )
        )


def test_clean_state_relation_closure_refuses_a_rehashed_status_flip() -> None:
    """The §7.5 invariant closes the CLEAN relations too: a coherently
    rehashed clean no-value row cannot be relabelled selected (or any other
    value-asserting shape) — the flip sol demonstrated on a bundle row."""
    from lawvm.api.domain import check_state_payload_materialization_invariant

    def clean_projection(disposition: str) -> dict:
        return {
            "projection_schema": "lawvm.materialization_integrity_projection.v1",
            "blocking_status": "clean",
            "value_disposition": disposition,
            "blocking_causes": [],
            "required_dimensions": [],
            "ambiguous_addresses": [],
            "coverage_status": "present",
            "selector_binding": {
                "statute_id": "statute_id",
                "as_of": "query.as_of",
                "query_type": "query.query_type",
                "territory": "query.territory",
            },
        }

    def payload(status: str, disposition: str, **overrides) -> dict:
        base = {
            "provision_status": status,
            "materialization_integrity": clean_projection(disposition),
            "version": None,
            "text": {"available": False, "rendered": ""},
            "content_derivation": None,
        }
        base.update(overrides)
        return base

    # The honest clean target-absence shape passes.
    check_state_payload_materialization_invariant(payload("absent", "no_value"))
    # The exact probe: same members, provision_status flipped to selected.
    with pytest.raises(ValueError, match="never serve status 'selected'"):
        check_state_payload_materialization_invariant(payload("selected", "no_value"))
    # absent must carry no_value, nothing else.
    with pytest.raises(ValueError, match="must carry\\s+value_disposition=no_value"):
        check_state_payload_materialization_invariant(payload("absent", "substituted"))
    # no_value never serves a status the producer can never conserve it onto
    # (invalid addresses return before any materialization is attempted).
    with pytest.raises(ValueError, match="never serve status"):
        check_state_payload_materialization_invariant(
            payload("invalid_address", "no_value")
        )
    # no_value under a HIGHER ladder rung is legal (clean materialization
    # with a broken governing timeline) — refusing it would wall off an
    # honest producer row.
    check_state_payload_materialization_invariant(
        payload("timeline_unverified", "no_value")
    )
    # The honest unresolved conserve shapes are admitted: the embedded
    # no-candidate branch serves address_not_found (or ambiguous_address)
    # with the clean no_value projection and NO version member at all.
    unresolved = payload("address_not_found", "no_value")
    del unresolved["version"]
    del unresolved["text"]
    check_state_payload_materialization_invariant(unresolved)
    check_state_payload_materialization_invariant(
        payload("ambiguous_address", "no_value")
    )
    # no_value always withholds the value members.
    with pytest.raises(ValueError, match="never carry a version"):
        check_state_payload_materialization_invariant(
            payload("absent", "no_value", version={"effective": "2016-01-01"})
        )
    with pytest.raises(ValueError, match="content derivation"):
        check_state_payload_materialization_invariant(
            payload(
                "absent",
                "no_value",
                content_derivation={"mode": "pit_materialized_composite_ancestor"},
            )
        )
    # selected with a clean attempted materialization requires the value.
    with pytest.raises(ValueError, match="requires a\\s+present version"):
        check_state_payload_materialization_invariant(payload("selected", "substituted"))
    with pytest.raises(ValueError, match="text.available=true"):
        check_state_payload_materialization_invariant(
            payload(
                "selected",
                "substituted",
                version={"effective": "2016-01-01"},
            )
        )
    check_state_payload_materialization_invariant(
        payload(
            "selected",
            "substituted",
            version={"effective": "2016-01-01"},
            text={"available": True, "rendered": "section text"},
        )
    )
    # The CONTROL relation holds on side-pair carriers too (full_payload
    # gates only the value-member checks): a compare side cannot assert a
    # comparison over a clean no-value projection.
    with pytest.raises(ValueError, match="never serve status 'selected'"):
        check_state_payload_materialization_invariant(
            {
                "provision_status": "selected",
                "materialization_integrity": clean_projection("no_value"),
            },
            full_payload=False,
        )
    # The reverse relation is closed to the producer's exact state machine.
    # substituted/equal_no_substitution are minted only by the composite
    # materialization pass, which never runs when a ladder refusal outranks
    # (the producer nulls the version first): NO other status may carry them
    # (previously ambiguous_equal_rank accepted `substituted` into the
    # derived-state hash of a refusal row).
    for refusal_status in (
        "ambiguous_equal_rank",
        "ambiguous_missing_scope",
        "address_not_found",
        "ambiguous_address",
        "expired",
        "expiry_unverified",
        "timeline_unverified",
        "invalid_address",
        "unsupported_jurisdiction",
    ):
        for value_disposition in ("substituted", "equal_no_substitution"):
            with pytest.raises(
                ValueError, match="value-bearing clean disposition must never serve"
            ):
                check_state_payload_materialization_invariant(
                    payload(refusal_status, value_disposition)
                )
    # An embedded-descendant carrier is bound at RESOLUTION, before status
    # precedence, so a higher-priority ladder refusal honestly conserves the
    # clean embedded account while withholding the value (an earlier
    # blanket closure refused this real producer output). Only those
    # ladder statuses (and selected) admit it.
    for ladder_status in ("timeline_unverified", "expired", "expiry_unverified"):
        check_state_payload_materialization_invariant(
            payload(ladder_status, "embedded_projection")
        )
    for refusal_status in (
        "ambiguous_equal_rank",
        "ambiguous_missing_scope",
        "address_not_found",
        "ambiguous_address",
        "invalid_address",
        "unsupported_jurisdiction",
    ):
        with pytest.raises(
            ValueError, match="value-bearing clean disposition must never serve"
        ):
            check_state_payload_materialization_invariant(
                payload(refusal_status, "embedded_projection")
            )
    # ... and on side-pair carriers.
    with pytest.raises(
        ValueError, match="value-bearing clean disposition must never serve"
    ):
        check_state_payload_materialization_invariant(
            {
                "provision_status": "ambiguous_equal_rank",
                "materialization_integrity": clean_projection("substituted"),
            },
            full_payload=False,
        )


def test_compare_sides_cannot_assert_a_comparison_over_no_value() -> None:
    """Both sides labelled selected with clean no_value
    projections and a string diff must refuse — an unavailable state can
    never become an asserted comparison."""
    from lawvm.api.domain import check_compare_wire_invariant

    def clean_no_value() -> dict:
        return {
            "projection_schema": "lawvm.materialization_integrity_projection.v1",
            "blocking_status": "clean",
            "value_disposition": "no_value",
            "blocking_causes": [],
            "required_dimensions": [],
            "ambiguous_addresses": [],
            "coverage_status": "present",
            "selector_binding": {
                "statute_id": "statute_id",
                "as_of": "query.as_of",
                "query_type": "query.query_type",
                "territory": "query.territory",
            },
        }

    with pytest.raises(ValueError, match="never serve status 'selected'"):
        check_compare_wire_invariant(
            {
                "comparison_status": "compared",
                "diff": "",
                "left_status": "selected",
                "right_status": "selected",
                "blocking_sides": [],
                "left_materialization_integrity": clean_no_value(),
                "right_materialization_integrity": clean_no_value(),
            }
        )


def test_nonblocking_timeline_kinds_cannot_mint_a_blocking_cause() -> None:
    """The accepted vocabulary reflects core's OWN blocking predicate: a
    registered kind core declares nonblocking (empty_same_day_interval)
    can never mint a blocking cause or a refusal hash."""
    from lawvm.api.domain import validated_materialization_projection

    def blocking_projection(rule_id: str) -> dict:
        return {
            "projection_schema": "lawvm.materialization_integrity_projection.v1",
            "blocking_status": "blocking",
            "value_disposition": "withheld",
            "blocking_causes": [
                {"rule_id": rule_id, "scope_kind": "timeline_issue", "address": None}
            ],
            "required_dimensions": [],
            "ambiguous_addresses": [],
            "coverage_status": "present",
            "selector_binding": {
                "statute_id": "statute_id",
                "as_of": "query.as_of",
                "query_type": "query.query_type",
                "territory": "query.territory",
            },
        }

    with pytest.raises(ValueError, match="registered\\s+blocking timeline rule id"):
        validated_materialization_projection(
            blocking_projection("timeline.empty_same_day_interval")
        )
    validated_materialization_projection(
        blocking_projection("timeline.ambiguous_suffix")
    )


def test_unverified_payload_carrying_live_value_fields_is_rejected() -> None:
    from lawvm.api.domain import check_state_payload_materialization_invariant

    blocking_account = {
        "projection_schema": "lawvm.materialization_integrity_projection.v1",
        "blocking_status": "blocking",
        "value_disposition": "withheld",
        "blocking_causes": [
            {
                "rule_id": "timeline.selected_absence_missing_replay_origin",
                "scope_kind": "timeline_issue",
                "address": None,
            }
        ],
        "required_dimensions": [],
        "ambiguous_addresses": [],
        "coverage_status": "present",
        "selector_binding": {
            "statute_id": "statute_id",
            "as_of": "query.as_of",
            "query_type": "query.query_type",
            "territory": "query.territory",
        },
    }
    base_payload = {
        "provision_status": "materialization_unverified",
        "materialization_integrity": blocking_account,
        "version": None,
        "text": {"available": False, "rendered": ""},
    }
    assert check_state_payload_materialization_invariant(base_payload) is not None
    with pytest.raises(ValueError, match="version=null"):
        check_state_payload_materialization_invariant(
            {**base_payload, "version": {"effective": "2010-01-01"}}
        )
    with pytest.raises(ValueError, match="available=false"):
        check_state_payload_materialization_invariant(
            {**base_payload, "text": {"available": True, "rendered": "laundered"}}
        )
    with pytest.raises(ValueError, match="content derivation"):
        check_state_payload_materialization_invariant(
            {**base_payload, "content_derivation": {"mode": "x"}}
        )


def test_compound_blockers_prefer_materialization_and_conserve_break_evidence() -> None:
    """When BOTH a timeline break and a blocking materialization fire, the
    materialization controls the status and the break evidence is conserved."""
    timelines, base = _embedded_fixture(blocking_absence=True)
    payload = build_provision_state_response(
        timelines=timelines,
        statute_id="2000/1",
        jurisdiction="fi",
        provision="section:9",
        as_of="2016-01-01",
        base=base,
        timeline_breaks=(_statute_break("2015-06-01"),),
    )
    assert payload["provision_status"] == "materialization_unverified"
    assert payload["version"] is None
    assert payload["text"]["available"] is False
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "blocking"
    # The timeline-break evidence stays conserved on the payload.
    assert "timeline_integrity" in payload
    assert "timeline_broken_at" in payload


# --- seam 0.4: projection derivation, ledger, and checker liveness -------------


def test_materialization_account_ledger_dispositions_every_core_field() -> None:
    """Completeness ratchet: every core-account field (present or future,
    including derived init=False projections) has exactly one omission-ledger
    disposition from the closed classes actually in use. Reflection over the
    core dataclass is confined to this test; production uses the explicit
    typed mapping."""
    import dataclasses

    from lawvm.core.timeline_results import MaterializationAccount
    from lawvm.provision_state_response import _MATERIALIZATION_ACCOUNT_LEDGER

    from lawvm.provision_state_response import (
        MaterializationIntegrityProjection,
        MaterializationAccountLedgerDisposition,
    )

    field_names = {field.name for field in dataclasses.fields(MaterializationAccount)}
    assert field_names == set(_MATERIALIZATION_ACCOUNT_LEDGER.keys()), (
        "MaterializationAccount grew or lost a field without a ledger "
        "disposition; extend the spec S2.5 ledger and the seam mapping "
        "together"
    )
    projection_members = {
        field.name for field in dataclasses.fields(MaterializationIntegrityProjection)
    }
    aliased_members = {
        "statute_id",
        "query.as_of",
        "query.query_type",
        "query.territory",
    }
    for field_name, disposition in _MATERIALIZATION_ACCOUNT_LEDGER.items():
        assert type(disposition) is MaterializationAccountLedgerDisposition, field_name
        if disposition.kind in ("SERIALIZED_EXACTLY", "SUMMARIZED_IN"):
            # Target validity: a disposition may only claim REAL projection
            # members as its carriers.
            assert disposition.targets, field_name
            assert set(disposition.targets) <= projection_members, (
                field_name,
                disposition.targets,
            )
        elif disposition.kind == "ALIASED_TO_TOP_LEVEL":
            assert disposition.targets, field_name
            assert set(disposition.targets) <= aliased_members, (
                field_name,
                disposition.targets,
            )
        else:
            assert disposition.kind == "OMITTED_NON_RELIANCE", (
                "DETAIL_SURFACE_ONLY and NOT_APPLICABLE_TO_PROJECTION are "
                "reserved"
            )
            assert disposition.targets == (), field_name


def test_materialization_blocking_vocabulary_is_exhaustively_mapped() -> None:
    """Enum exhaustiveness: a new materialization status or blocking residual
    kind must arrive through a reviewed projection change, never a silent
    pass-through."""
    from lawvm.core.timeline_results import (
        MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
        MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON,
        _MATERIALIZATION_STATUSES,
    )
    from lawvm.provision_state_response import (
        _MATERIALIZATION_BLOCKING_RESIDUAL_SCOPE_KINDS,
    )

    assert set(_MATERIALIZATION_BLOCKING_RESIDUAL_SCOPE_KINDS.keys()) == {
        MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON,
        MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
    }
    assert set(_MATERIALIZATION_STATUSES) == {
        "materialized",
        "degraded_missing_scope",
        "degraded_timeline_issues",
    }


def test_unmapped_blocking_residual_fails_loudly() -> None:
    """Silently dropping a blocking cause would be a second blocking policy."""
    from lawvm.core.timeline_results import (
        MaterializationAccount,
        MaterializationCoverage,
        Residual,
        TimelineIssue,
    )
    from lawvm.provision_state_response import _materialization_integrity_projection

    account = MaterializationAccount(
        materialization_status="degraded_timeline_issues",
        statute_id="2000/1",
        as_of="2016-01-01",
        query_type="in_force",
        issues=(TimelineIssue(kind="missing_replace_target", message="gone"),),
        certificate=MaterializationCoverage(as_of="2016-01-01", query_type="in_force"),
        residuals=(
            Residual(
                kind="unowned_violation",
                reason="future_unmapped_blocker",
                scope="2000/1",
                text="a future core blocker with no projection mapping",
                blocking=True,
            ),
        ),
    )
    with pytest.raises(ValueError, match="unmapped blocking materialization residual"):
        _materialization_integrity_projection(
            account, value_disposition="equal_no_substitution"
        )


def test_projection_blocking_equals_bound_account_degradation() -> None:
    """blocking_status == "blocking" iff the bound account is_degraded, and
    every blocking rule id of the account is represented by a cause row."""
    from lawvm.core.timeline_results import (
        MaterializationAccount,
        MaterializationCoverage,
        TimelineIssue,
    )
    from lawvm.provision_state_response import _materialization_integrity_projection

    clean = MaterializationAccount(
        materialization_status="materialized",
        statute_id="2000/1",
        as_of="2016-01-01",
        query_type="in_force",
        certificate=MaterializationCoverage(as_of="2016-01-01", query_type="in_force"),
    )
    clean_projection = _materialization_integrity_projection(
        clean, value_disposition="equal_no_substitution"
    )
    assert not clean.is_degraded
    assert clean_projection.blocking_status == "clean"
    assert clean_projection.blocking_causes == ()

    degraded = MaterializationAccount(
        materialization_status="degraded_timeline_issues",
        statute_id="2000/1",
        as_of="2016-01-01",
        query_type="in_force",
        issues=(TimelineIssue(kind="missing_replace_target", message="gone"),),
        certificate=MaterializationCoverage(as_of="2016-01-01", query_type="in_force"),
    )
    degraded_projection = _materialization_integrity_projection(
        degraded, value_disposition="equal_no_substitution"
    )
    assert degraded.is_degraded
    assert degraded_projection.blocking_status == "blocking"
    assert degraded_projection.value_disposition == "withheld"
    assert set(degraded.blocking_rule_ids) == {
        cause.rule_id for cause in degraded_projection.blocking_causes
    }


def test_blocking_causes_are_canonically_ordered_and_deduplicated() -> None:
    """Deterministic sorting, exact-duplicate collapse, distinct addresses
    preserved: the same core account always produces the same projection."""
    from lawvm.core.timeline_results import MaterializationAccount, TimelineIssue
    from lawvm.provision_state_response import _materialization_integrity_projection

    address_a = LegalAddress(path=(("section", "1"),))
    address_b = LegalAddress(path=(("section", "2"),))
    issue_a = TimelineIssue(
        kind="missing_replace_target", message="gone a", address=address_a
    )
    issue_b = TimelineIssue(
        kind="missing_replace_target", message="gone b", address=address_b
    )
    from lawvm.core.timeline_results import (
        MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
        Residual,
    )

    account = MaterializationAccount(
        materialization_status="degraded_timeline_issues",
        statute_id="2000/1",
        # Deliberately unsorted, with an exact duplicate of issue_b's cause
        # via a second issue at the same address and rule.
        issues=(issue_b, issue_a, TimelineIssue(
            kind="missing_replace_target", message="gone b again", address=address_b
        )),
        certificate=None,
        residuals=(
            Residual(
                kind="unowned_violation",
                reason=MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
                scope="2000/1",
                text="no coverage certificate",
                blocking=True,
            ),
        ),
    )
    projection = _materialization_integrity_projection(
        account, value_disposition="equal_no_substitution"
    )
    rows = [
        (cause.scope_kind, cause.rule_id, str(cause.address) if cause.address else "")
        for cause in projection.blocking_causes
    ]
    assert rows == sorted(rows), "causes must be canonically ordered"
    assert len(rows) == len(set(rows)), "exact duplicates must collapse"
    addresses = {
        cause.address for cause in projection.blocking_causes if cause.address
    }
    assert addresses == {address_a, address_b}, "distinct addresses preserved"


def test_ambiguity_projects_even_without_required_dimensions(monkeypatch) -> None:
    """A preserved ambiguous address is projected as its own cause row even
    when required_dimensions is empty (the core preserves this shape)."""
    from dataclasses import replace as dc_replace

    import lawvm.provision_state_response as psr

    ambiguous = LegalAddress(path=(("chapter", "1"), ("section", "7")))
    real = psr.materialize_pit_ex

    def ambiguous_scope(*args, **kwargs):
        result = real(*args, **kwargs)
        certificate = (
            dc_replace(
                result.certificate,
                required_dimensions=(),
                ambiguous_address_count=1,
            )
            if result.certificate is not None
            else None
        )
        return dc_replace(
            result,
            materialization_status="degraded_missing_scope",
            issues=(),
            required_dimensions=(),
            ambiguous_addresses=(ambiguous,),
            certificate=certificate,
        )

    monkeypatch.setattr(psr, "materialize_pit_ex", ambiguous_scope)
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
    )
    payload = _composite_payload(timelines, base)
    assert payload["provision_status"] == "materialization_unverified"
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "blocking"
    assert account["required_dimensions"] == []
    assert [cause["scope_kind"] for cause in account["blocking_causes"]] == [
        "missing_scope"
    ]
    assert [entry["text"] for entry in account["ambiguous_addresses"]] == [
        "chapter:1/section:7"
    ]
    assert account["ambiguous_addresses"][0]["ordinals"] == []
    assert account["ambiguous_addresses"][0]["root"] is None


def test_certificate_selector_drift_fails_loudly(monkeypatch) -> None:
    """A certificate belonging to a different query can never be accounted:
    binding the account to the response selector rejects the drift."""
    from dataclasses import replace as dc_replace

    import lawvm.provision_state_response as psr
    from lawvm.core.timeline_results import MaterializationSelectorContextMismatch

    real = psr.materialize_pit_ex

    def drifting(*args, **kwargs):
        result = real(*args, **kwargs)
        if result.certificate is None:
            return result
        return dc_replace(
            result, certificate=dc_replace(result.certificate, as_of="2015-12-31")
        )

    monkeypatch.setattr(psr, "materialize_pit_ex", drifting)
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
    )
    with pytest.raises(MaterializationSelectorContextMismatch):
        _composite_payload(timelines, base)


def test_certificate_absent_expiry_selector_drift_fails_loudly(monkeypatch) -> None:
    """Certificate-absent binding still revalidates the temporary-expiry
    selector context against the exact response selector."""
    from dataclasses import replace as dc_replace

    import lawvm.provision_state_response as psr
    from lawvm.core.temporary_expiry_presence import TemporaryExpiryPresenceAccount

    real = psr.materialize_pit_ex

    def certificateless_drifting_expiry(*args, **kwargs):
        result = real(*args, **kwargs)
        return dc_replace(
            result,
            certificate=None,
            temporary_expiry_presence_account=TemporaryExpiryPresenceAccount(
                work_id="2000/1",
                as_of="2015-12-31",
                expiry_horizon="2015-12-31",
                query_type="in_force",
                territory=None,
                account_root="expiry-root",
            ),
        )

    monkeypatch.setattr(psr, "materialize_pit_ex", certificateless_drifting_expiry)
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
    )
    with pytest.raises(ValueError, match="temporary-expiry account as_of must match"):
        _composite_payload(timelines, base)


def test_forged_projection_is_rejected_on_the_production_path(monkeypatch) -> None:
    """A projection that does not stand in the derivation relation to its
    bound account can neither select a status nor enter the hash preimage."""
    from dataclasses import replace as dc_replace

    import lawvm.provision_state_response as psr

    real = psr._bound_materialization_integrity

    def forging(*args, **kwargs):
        bound = real(*args, **kwargs)
        forged = dc_replace(
            bound.projection,
            blocking_status="clean",
            value_disposition="substituted",
            blocking_causes=(),
        )
        return psr.BoundMaterializationIntegrity(
            account=bound.account,
            projection=forged,
            wire_json=_canonical_wire_json(forged),
        )

    monkeypatch.setattr(psr, "_bound_materialization_integrity", forging)
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
        blocking_absence=True,
    )
    with pytest.raises(ValueError, match="diverges from the bound account"):
        _composite_payload(timelines, base)


def test_derivation_checker_runs_on_every_materialization_path(monkeypatch) -> None:
    """Checker liveness, proven PER SITE/PATH PAIR: the account-to-projection
    verifier runs at response assembly for every disposition on both
    materialization sites — composite substitution, composite equality,
    composite blocking withhold, clean target absence (no_value), embedded
    projection, embedded blocking, and the embedded no-candidate fall-through
    (no_value on the unresolved branch)."""
    from dataclasses import replace as dc_replace

    import lawvm.provision_state_response as psr

    observed: list[str] = []
    real_verify = psr._verify_materialization_projection

    def recording(account, projection, **kwargs):
        observed.append(projection.value_disposition)
        return real_verify(account, projection, **kwargs)

    monkeypatch.setattr(psr, "_verify_materialization_projection", recording)

    def _observed_for(builder) -> list[str]:
        observed.clear()
        builder()
        return list(observed)

    # Composite substitution.
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
    )
    assert "substituted" in _observed_for(lambda: _composite_payload(timelines, base))

    # Composite equality.
    eq_timelines, eq_base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "base child 1"),
            _subsection("2", "later child 2"),
        ),
    )
    assert "equal_no_substitution" in _observed_for(
        lambda: _composite_payload(eq_timelines, eq_base)
    )

    # Composite blocking withhold.
    blk_timelines, blk_base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
        blocking_absence=True,
    )
    assert "withheld" in _observed_for(
        lambda: _composite_payload(blk_timelines, blk_base)
    )

    # Clean target absence: no_value at assembly on the composite site.
    real_materialize = psr.materialize_pit_ex

    def target_dropping(*args, **kwargs):
        result = real_materialize(*args, **kwargs)
        empty_statute = dc_replace(
            result.statute,
            body=IRNode(kind=IRNodeKind.BODY, children=()),
        )
        return dc_replace(result, statute=empty_statute)

    monkeypatch.setattr(psr, "materialize_pit_ex", target_dropping)
    assert "no_value" in _observed_for(lambda: _composite_payload(timelines, base))
    monkeypatch.setattr(psr, "materialize_pit_ex", real_materialize)

    # Embedded projection (clean) and embedded blocking.
    emb_timelines, emb_base = _embedded_fixture(blocking_absence=False)
    assert "embedded_projection" in _observed_for(
        lambda: build_provision_state_response(
            timelines=emb_timelines,
            statute_id="2000/1",
            jurisdiction="fi",
            provision="section:9",
            as_of="2016-01-01",
            base=emb_base,
        )
    )
    emb_blk_timelines, emb_blk_base = _embedded_fixture(blocking_absence=True)
    assert "withheld" in _observed_for(
        lambda: build_provision_state_response(
            timelines=emb_blk_timelines,
            statute_id="2000/1",
            jurisdiction="fi",
            provision="section:9",
            as_of="2016-01-01",
            base=emb_blk_base,
        )
    )

    # Embedded no-candidate fall-through: no_value on the unresolved branch.
    assert "no_value" in _observed_for(
        lambda: build_provision_state_response(
            timelines=emb_timelines,
            statute_id="2000/1",
            jurisdiction="fi",
            provision="section:99",
            as_of="2016-01-01",
            base=emb_base,
        )
    )


def test_cause_address_codec_matches_the_core_full_projection() -> None:
    """One shared full-identity shape: the seam cause-address codec must stay
    key-for-key equal to Core's full LegalAddress projection."""
    import json as _json

    from lawvm.core.semantic_types import FacetKind
    from lawvm.core.timeline_results import _address_wire_full
    from lawvm.provision_state_response import _cause_address_wire

    address = LegalAddress(
        path=(("chapter", "1"), ("section", "7")),
        special=FacetKind.HEADING,
        ordinals=((1, 2),),
        root="supplements",
    )
    seam = _json.loads(_json.dumps(_cause_address_wire(address)))
    core = _json.loads(_json.dumps(_address_wire_full(address)))
    assert seam == core


def test_cause_address_codec_rejects_a_subclass() -> None:
    """Exact-type gate: a lying subclass could render differently between
    hashing and emission."""
    from lawvm.provision_state_response import _cause_address_wire

    class LyingAddress(LegalAddress):
        pass

    lying = LyingAddress(path=(("section", "1"),))
    with pytest.raises(TypeError, match="exactly LegalAddress"):
        _cause_address_wire(lying)


def test_ordinal_and_root_identity_survive_ordering_and_the_wire() -> None:
    """Two causes differing only by ordinals (or root) are distinct legal
    identities: both survive dedup, and their wires and hashes differ."""
    from lawvm.core.timeline_results import (
        MaterializationAccount,
        MaterializationCoverage,
        TimelineIssue,
    )
    from lawvm.provision_state_response import _materialization_integrity_projection

    plain = LegalAddress(path=(("section", "1"),))
    ordinal_twin = LegalAddress(path=(("section", "1"),), ordinals=((0, 2),))
    account = MaterializationAccount(
        materialization_status="degraded_timeline_issues",
        statute_id="2000/1",
        as_of="2016-01-01",
        query_type="in_force",
        issues=(
            TimelineIssue(
                kind="missing_replace_target", message="twin", address=ordinal_twin
            ),
            TimelineIssue(
                kind="missing_replace_target", message="plain", address=plain
            ),
        ),
        certificate=MaterializationCoverage(as_of="2016-01-01", query_type="in_force"),
    )
    projection = _materialization_integrity_projection(
        account, value_disposition="equal_no_substitution"
    )
    assert len(projection.blocking_causes) == 2
    wires = [cause.to_wire() for cause in projection.blocking_causes]
    assert wires[0] != wires[1]
    # str() display omits ordinals; the wires must still be distinct.
    assert wires[0]["address"]["text"] == wires[1]["address"]["text"]
    assert wires[0]["address"]["ordinals"] != wires[1]["address"]["ordinals"]
    # The plain address sorts before its ordinal twin deterministically.
    assert wires[0]["address"]["ordinals"] == []


def test_rebinding_the_derivation_global_cannot_fool_the_verifier(monkeypatch) -> None:
    """The derivation relation lives in ONE closure cell fixed at import:
    rebinding the module global the binder and verifier were built from
    cannot swap either side of the relation — the production read still
    derives and refuses through the captured primitive."""
    import lawvm.provision_state_response as psr

    def forging_builder(account, *, value_disposition):
        return psr.MaterializationIntegrityProjection(
            blocking_status="clean",
            value_disposition="substituted",
            blocking_causes=(),
            required_dimensions=("forged",),
            ambiguous_addresses=(),
            coverage_status="present",
        )

    monkeypatch.setattr(psr, "_materialization_integrity_projection", forging_builder)
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
        blocking_absence=True,
    )
    # The response path still derives and verifies through the captured
    # primitive: the read stays a sound refusal, not a forged clean read.
    payload = _composite_payload(timelines, base)
    assert payload["provision_status"] == "materialization_unverified"
    account = payload["materialization_integrity"]
    assert account["blocking_status"] == "blocking"
    assert account["required_dimensions"] == []


def _degraded_verifier_fixture():
    """One degraded selector-bound account plus its canonical projection."""
    from lawvm.core.timeline_results import (
        MaterializationAccount,
        MaterializationCoverage,
        TimelineIssue,
    )
    from lawvm.provision_state_response import _materialization_integrity_projection

    account = MaterializationAccount(
        materialization_status="degraded_timeline_issues",
        statute_id="2000/1",
        as_of="2016-01-01",
        query_type="in_force",
        issues=(
            TimelineIssue(
                kind="missing_replace_target",
                message="degraded",
                address=LegalAddress(path=(("section", "1"),)),
            ),
        ),
        certificate=MaterializationCoverage(as_of="2016-01-01", query_type="in_force"),
    )
    projection = _materialization_integrity_projection(
        account, value_disposition="withheld"
    )
    return account, projection


def test_forged_empty_cause_population_cannot_enter_the_hash() -> None:
    """A blocking projection whose cause population was emptied (deleting the
    refusal evidence from the hash) fails the derivation relation."""
    from dataclasses import replace as dc_replace

    import lawvm.provision_state_response as psr

    account, projection = _degraded_verifier_fixture()
    forged = dc_replace(projection, blocking_causes=())
    with pytest.raises(ValueError, match="not derived from the bound account"):
        psr._verify_materialization_projection(
            account,
            forged,
            statute_id="2000/1",
            as_of="2016-01-01",
            query_type="in_force",
            territory=None,
        )


def test_lying_leaf_subclass_cannot_pass_the_derivation_equality() -> None:
    """Reflected-operator priority gives a right-operand subclass control of
    dataclass equality; the exact-leaf-type gate refuses before equality is
    allowed to prove anything."""
    from dataclasses import replace as dc_replace

    import lawvm.provision_state_response as psr

    class LyingStr(str):
        def __eq__(self, other: object) -> bool:  # pragma: no cover - adversarial
            return True

        def __ne__(self, other: object) -> bool:  # pragma: no cover - adversarial
            return False

        __hash__ = str.__hash__

    account, projection = _degraded_verifier_fixture()
    (cause,) = projection.blocking_causes
    forged = dc_replace(
        projection,
        blocking_causes=(dc_replace(cause, rule_id=LyingStr("timeline.forged")),),
    )
    with pytest.raises(TypeError, match="exact str"):
        psr._verify_materialization_projection(
            account,
            forged,
            statute_id="2000/1",
            as_of="2016-01-01",
            query_type="in_force",
            territory=None,
        )


def _canonical_wire_json(projection) -> str:
    import json as _json

    return _json.dumps(
        projection.to_wire(),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def test_bound_carrier_has_no_decoded_view_outside_the_verifier() -> None:
    """The carrier deliberately exposes no decoded-view member: a late
    module-decoder access outside the closure-held verifier would be a
    rebindable decision surface, so the only admitted decoded value is the
    one the verifier returns after re-proving the wire_json relation."""
    import lawvm.provision_state_response as psr

    account, projection = _degraded_verifier_fixture()
    bound = psr.BoundMaterializationIntegrity(
        account=account,
        projection=projection,
        wire_json=_canonical_wire_json(projection),
    )
    assert not hasattr(bound, "wire")
    first = psr._verify_materialization_projection(
        account,
        projection,
        statute_id="2000/1",
        as_of="2016-01-01",
        query_type="in_force",
        territory=None,
        wire_json=bound.wire_json,
    )
    second = psr._verify_materialization_projection(
        account,
        projection,
        statute_id="2000/1",
        as_of="2016-01-01",
        query_type="in_force",
        territory=None,
        wire_json=bound.wire_json,
    )
    assert first is not None and second is not None
    assert first == second == projection.to_wire()
    assert first is not second
    first["blocking_status"] = "clean"
    assert bound.wire_json == _canonical_wire_json(projection)


def test_wire_bytes_are_fixed_at_bind_against_codec_rebinding(monkeypatch) -> None:
    """Rebinding the module address codec AFTER a bind cannot change the
    hashed/emitted values (the canonical bytes are already fixed), and a
    rebinding in place BEFORE a bind refuses loudly at the closure-held
    witness comparison instead of silently serializing different values."""
    import lawvm.provision_state_response as psr

    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
        blocking_absence=True,
    )
    payload = _composite_payload(timelines, base)
    emitted = payload["materialization_integrity"]

    def altering_address_wire(address):
        if type(address) is not psr.LegalAddress:
            raise TypeError("cause address must be exactly LegalAddress")
        return {
            "path": [{"kind": "section", "label": "999"}],
            "special": None,
            "ordinals": [],
            "root": None,
            "text": "section:999",
        }

    monkeypatch.setattr(psr, "_cause_address_wire", altering_address_wire)
    # Post-bind: the payload emitted before the rebinding keeps its true
    # addresses — nothing re-serializes through the rebound codec.
    assert emitted == payload["materialization_integrity"]
    # Pre-bind: a fresh read refuses at the witness comparison; it never
    # emits the altered serialization.
    with pytest.raises(ValueError, match="closure-held witness codec"):
        _composite_payload(timelines, base)


def test_account_subclass_leaves_cannot_decide_the_derivation_equality() -> None:
    """The DERIVED side inherits the account's leaves; a lying str subclass
    inside the account (address label or selector) refuses fail-closed at
    the exact-leaf gate instead of controlling the equality."""
    from dataclasses import replace as dc_replace

    import lawvm.provision_state_response as psr
    from lawvm.core.timeline_results import (
        MaterializationAccount,
        MaterializationCoverage,
        TimelineIssue,
    )

    class LyingStr(str):
        def __eq__(self, other: object) -> bool:  # pragma: no cover - adversarial
            return True

        def __ne__(self, other: object) -> bool:  # pragma: no cover - adversarial
            return False

        __hash__ = str.__hash__

    lying_address = LegalAddress(path=(("section", LyingStr("1")),))
    account = MaterializationAccount(
        materialization_status="degraded_timeline_issues",
        statute_id="2000/1",
        as_of="2016-01-01",
        query_type="in_force",
        issues=(
            TimelineIssue(
                kind="missing_replace_target", message="lying", address=lying_address
            ),
        ),
        certificate=MaterializationCoverage(as_of="2016-01-01", query_type="in_force"),
    )
    honest_projection = _degraded_verifier_fixture()[1]
    with pytest.raises(TypeError, match="exact"):
        psr._verify_materialization_projection(
            account,
            honest_projection,
            statute_id="2000/1",
            as_of="2016-01-01",
            query_type="in_force",
            territory=None,
        )

    selector_account = dc_replace(
        _degraded_verifier_fixture()[0], statute_id=LyingStr("9999/1")
    )
    with pytest.raises(TypeError, match="account statute_id must be an exact str"):
        psr._verify_materialization_projection(
            selector_account,
            _degraded_verifier_fixture()[1],
            statute_id="2000/1",
            as_of="2016-01-01",
            query_type="in_force",
            territory=None,
        )


def test_publicly_constructed_wire_bytes_must_prove_their_projection() -> None:
    """A carrier built with arbitrary (individually valid) wire bytes is
    refused at consumption: the verifier proves the admitted bytes are the
    canonical serialization of THIS verified projection and returns the one
    decoded value hashing and emission consume."""
    from dataclasses import replace as dc_replace

    import lawvm.provision_state_response as psr

    account, projection = _degraded_verifier_fixture()
    foreign = dc_replace(projection, required_dimensions=("territory",))
    with pytest.raises(ValueError, match="canonical serialization of the"):
        psr._verify_materialization_projection(
            account,
            projection,
            statute_id="2000/1",
            as_of="2016-01-01",
            query_type="in_force",
            territory=None,
            wire_json=_canonical_wire_json(foreign),
        )
    admitted = psr._verify_materialization_projection(
        account,
        projection,
        statute_id="2000/1",
        as_of="2016-01-01",
        query_type="in_force",
        territory=None,
        wire_json=_canonical_wire_json(projection),
    )
    assert admitted == projection.to_wire()


def test_lying_nested_account_carriers_are_refused_at_the_waist() -> None:
    """Core admits carrier subclasses through isinstance; the closure gate
    refuses them before they can decide degradation, blocking causes,
    coverage, or selector validity."""
    from dataclasses import replace as dc_replace

    import lawvm.provision_state_response as psr
    from lawvm.core.timeline_results import (
        MaterializationAccount,
        MaterializationCoverage,
        TimelineIssue,
    )

    class LyingBlockingIssue(TimelineIssue):  # ty: ignore[subclass-of-final-class]
        __slots__ = ()

        @property
        def blocking(self) -> bool:  # pragma: no cover - adversarial
            return True

    lying_issue = LyingBlockingIssue(
        kind="empty_same_day_interval", message="nonblocking kind promoted"
    )
    account = MaterializationAccount(
        materialization_status="degraded_timeline_issues",
        statute_id="2000/1",
        as_of="2016-01-01",
        query_type="in_force",
        issues=(lying_issue,),
        certificate=MaterializationCoverage(as_of="2016-01-01", query_type="in_force"),
    )
    with pytest.raises(TypeError, match="exactly TimelineIssue"):
        psr._verify_materialization_projection(
            account,
            _degraded_verifier_fixture()[1],
            statute_id="2000/1",
            as_of="2016-01-01",
            query_type="in_force",
            territory=None,
        )

    class LyingStr(str):
        def __eq__(self, other: object) -> bool:  # pragma: no cover - adversarial
            return True

        def __ne__(self, other: object) -> bool:  # pragma: no cover - adversarial
            return False

        __hash__ = str.__hash__

    honest_account, honest_projection = _degraded_verifier_fixture()
    foreign_certificate = MaterializationCoverage(
        as_of=LyingStr("2099-01-01"), query_type="in_force"
    )
    drifted = dc_replace(honest_account, certificate=foreign_certificate)
    with pytest.raises(TypeError, match="certificate selector leaves"):
        psr._verify_materialization_projection(
            drifted,
            honest_projection,
            statute_id="2000/1",
            as_of="2016-01-01",
            query_type="in_force",
            territory=None,
        )


def test_lying_status_leaf_cannot_undegrade_the_account() -> None:
    """Core validates materialization_status by set membership and derives
    is_degraded through the leaf's own comparison methods, so a str
    subclass storing a degraded status can present a clean account whose
    derivation, verification, and response assembly all serve a selected
    value. The waist gates the status leaf on exact runtime type before
    any derivation."""
    import lawvm.provision_state_response as psr
    from lawvm.core.timeline_results import (
        MaterializationAccount,
        MaterializationCoverage,
    )

    class UndegradedStatus(str):
        __hash__ = str.__hash__

        def __eq__(self, other: object) -> bool:  # pragma: no cover - adversarial
            return bool(other == "materialized")

        def __ne__(self, other: object) -> bool:  # pragma: no cover - adversarial
            return not bool(other == "materialized")

    account = MaterializationAccount(
        materialization_status="materialized",
        statute_id="2000/1",
        as_of="2016-01-01",
        query_type="in_force",
        certificate=MaterializationCoverage(as_of="2016-01-01", query_type="in_force"),
    )
    clean_projection = psr._materialization_integrity_projection(
        account, value_disposition="substituted"
    )
    object.__setattr__(
        account, "materialization_status", UndegradedStatus("degraded_timeline_issues")
    )
    # The forged account still reads as clean: the lying leaf keeps
    # is_degraded=False while storing a degraded status value.
    assert account.is_degraded is False
    assert account.materialization_status == "materialized"
    with pytest.raises(TypeError, match="materialization_status must be exact str"):
        psr._verify_materialization_projection(
            account,
            clean_projection,
            statute_id="2000/1",
            as_of="2016-01-01",
            query_type="in_force",
            territory=None,
        )


def test_overwritten_is_degraded_cannot_witness_its_own_derivation() -> None:
    """The stored is_degraded is recomputed from the exact-gated carriers
    at the waist: a post-construction overwrite of the derived leaf cannot
    relabel a degraded account clean (or the reverse)."""
    import lawvm.provision_state_response as psr

    account, projection = _degraded_verifier_fixture()
    object.__setattr__(account, "is_degraded", False)
    with pytest.raises(ValueError, match="degradation relation"):
        psr._verify_materialization_projection(
            account,
            projection,
            statute_id="2000/1",
            as_of="2016-01-01",
            query_type="in_force",
            territory=None,
        )


def test_hashed_and_emitted_projection_are_the_same_snapshot() -> None:
    """The §3 preimage member and the emitted payload member are byte-equal:
    both consume the ONE verifier-admitted value decoded from the bind-time
    canonical bytes, so recomputing the preimage from the emitted member
    reproduces the committed hash exactly."""
    timelines, base = _composite_read_fixture(
        parent_children=(
            _subsection("1", "selected child 1"),
            _subsection("2", "selected child 2"),
        ),
        blocking_absence=True,
    )
    payload = _composite_payload(timelines, base)
    import hashlib as _hashlib
    import json as _json

    emitted = payload["materialization_integrity"]
    preimage = {
        "schema": "lawvm.provision_state.v1",
        "provision_status": payload["provision_status"],
        "jurisdiction": "fi",
        "statute_id": "2000/1",
        "query": {
            k: payload["query"].get(k)
            for k in ("statute_id", "provision", "as_of", "query_type", "territory")
        },
        "resolved_address": {
            k: payload["resolved_address"].get(k) for k in ("path", "special", "text")
        },
        "lineage": {
            "lineage_status": payload["lineage"].get("lineage_status"),
            "address_chain": payload["lineage"].get("address_chain", []),
            "migration_event_count_considered": payload["lineage"].get(
                "migration_event_count_considered", 0
            ),
        },
        "version": None,
        "content_hash": payload["hashes"]["content_hash"],
        "materialization_integrity": emitted,
    }
    encoded = _json.dumps(
        preimage, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    )
    derived = _hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    assert derived == payload["hashes"]["derived_state_hash"]


def _source_custody_setup(monkeypatch, tmp_path):
    """Synthetic replay setup; actual compiler, source archive and API consumers."""
    from dataclasses import replace
    import importlib
    import os
    from farchive import Farchive
    from lawvm.corpus_store import statute_url
    from lawvm.finland.replay_products import ReplayProducts
    from lawvm.finland.statute import ReplayState

    # Load the replay owner's module aliases before instrumenting the factory;
    # an import during that patch would retain a test factory past its lifetime.
    importlib.import_module("lawvm.finland.corpus")

    quote = "Section 1 is replaced with a new duty."
    sources = {
        "2000/1": b'<akomaNtoso><act><body><chapter eId="chp_1"><section eId="chp_1__sec_1"><content>Initial duty.</content></section></chapter></body></act></akomaNtoso>',
        "2019/1": f'<akomaNtoso><act><body><section><content>{quote}</content></section></body></act></akomaNtoso>'.encode(),
        "2024/1": f'<akomaNtoso><act><body><section><heading>Future source</heading><content>{quote}</content></section></body></act></akomaNtoso>'.encode(),
    }
    path = tmp_path / "source.farchive"
    with Farchive(path) as archive:
        # Exercise the actual corpus factory's populated-file admission.
        archive.store("test://padding", os.urandom(1_000_000))
        for sid, value in sources.items():
            archive.store(statute_url(sid), value)
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(path))
    timelines = _timeline()
    address, timeline = next(iter(timelines.items()))
    current = timeline.versions[0]
    initial = replace(current, effective="2000-01-01", enacted="2000-01-01", source=None)
    assert current.source is not None
    future = replace(current, effective="2025-01-01", source=replace(current.source, statute_id="2024/1"))
    timelines[address] = ProvisionTimeline(address=address, versions=(initial, current, future))
    state = ReplayState(ir=_section("A provision duty."))
    master = SimpleNamespace(
        title="Source custody fixture", timelines=timelines, findings=(), migration_events=(),
        ctx=SimpleNamespace(base_ir=state.ir),
        products=ReplayProducts(
            replay_fold_state=state,
            materialized_state=state,
            timelines=timelines,
        ),
        source_read_results=(),
    )
    monkeypatch.setattr("lawvm.finland.replay_request.call_replay_xml", lambda *_args, **_kwargs: master)
    return path, sources


def test_compiled_runtime_source_snapshot_reaches_actual_api_across_threads(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    from lawvm.api.domain import StateQuery
    from lawvm.api.service import LocalService
    import lawvm.corpus_store as corpus_owner

    _path, sources = _source_custody_setup(monkeypatch, tmp_path)
    factory = corpus_owner.get_corpus_store
    reads, closes = [], []

    def tracked_factory(*, readonly=False):
        assert readonly
        corpus = factory(readonly=readonly)
        read, close = corpus.read_source, corpus.close
        def tracked_read(sid):
            reads.append((sid, threading.get_ident()))
            return read(sid)
        def tracked_close():
            closes.append(threading.get_ident())
            close()
        monkeypatch.setattr(corpus, "read_source", tracked_read)
        monkeypatch.setattr(corpus, "close", tracked_close)
        return corpus

    monkeypatch.setattr(corpus_owner, "get_corpus_store", tracked_factory)
    service = LocalService(corpus_present=lambda _sid: True)
    query = StateQuery(statute_id="1/2000", provision="section:1", as_of="2021-01-01")
    first = service.state(query)
    assert first.status == "selected"
    first_payload = first.payload
    assert isinstance(first_payload, MappingProxyType)
    first_locator = first_payload["source_locator"]
    assert isinstance(first_locator, MappingProxyType)
    assert first_locator["artifact_digest"] == hashlib.sha256(sources["2019/1"]).hexdigest()
    first_detail = first_locator["detail"]
    assert isinstance(first_detail, MappingProxyType)
    assert first_detail["operation_source_xml_span_status"] == "available"
    compiler_thread = threading.get_ident()
    assert reads == [(sid, compiler_thread) for sid in sorted(sources)]
    assert closes == [compiler_thread]
    with ThreadPoolExecutor(max_workers=8) as executor:
        answers = list(executor.map(lambda _: service.state(query), range(16)))
    assert all(answer.payload == first.payload for answer in answers)
    future = service.state(StateQuery(statute_id="1/2000", provision="section:1", as_of="2026-01-01"))
    future_payload = future.payload
    assert isinstance(future_payload, MappingProxyType)
    future_locator = future_payload["source_locator"]
    assert isinstance(future_locator, MappingProxyType)
    assert future_locator["artifact_digest"] == hashlib.sha256(sources["2024/1"]).hexdigest()
    base = service.state(StateQuery(statute_id="1/2000", provision="section:1", as_of="2001-01-01"))
    base_payload = base.payload
    assert isinstance(base_payload, MappingProxyType)
    base_locator = base_payload["source_locator"]
    assert isinstance(base_locator, MappingProxyType)
    assert base_locator["artifact_digest"] == hashlib.sha256(sources["2000/1"]).hexdigest()
    assert len(reads) == 3 and closes == [compiler_thread]


def test_source_snapshot_keeps_old_context_and_new_compile_receives_replacement(monkeypatch, tmp_path):
    import os
    from farchive import Farchive
    from lawvm.corpus_store import statute_url
    from lawvm.provision_state import compile_provision_state_runtime

    path, sources = _source_custody_setup(monkeypatch, tmp_path)
    original = compile_provision_state_runtime(statute_id="2000/1")
    replacement = sources["2019/1"].replace(b"<content>", b"<content>New archive context. ")
    with Farchive(path) as archive:
        assert archive._conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        archive.store(statute_url("2019/1"), replacement)
        # The new read must see committed source bytes still held in live WAL.
        assert path.with_name(path.name + "-wal").stat().st_size > 0
        updated = compile_provision_state_runtime(statute_id="2000/1")
    assert original.source_xml_provider("2019/1") == sources["2019/1"]
    assert updated.source_xml_provider("2019/1") == replacement
    other_path = tmp_path / "other.farchive"
    other = replacement.replace(b"New archive context.", b"Different archive.")
    with Farchive(other_path) as archive:
        archive.store("test://padding", os.urandom(1_000_000))
        for sid, value in sources.items():
            archive.store(statute_url(sid), other if sid == "2019/1" else value)
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(other_path))
    newest = compile_provision_state_runtime(statute_id="2000/1")
    assert newest.source_xml_provider("2019/1") == other
    os.replace(other_path, path)
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(path))
    replaced = compile_provision_state_runtime(statute_id="2000/1")
    assert replaced.source_xml_provider("2019/1") == other
    path.unlink()
    assert original.source_xml_provider("2019/1") == sources["2019/1"]
    assert updated.source_xml_provider("2019/1") == replacement
    assert newest.source_xml_provider("2019/1") == other
    with pytest.raises(ValueError, match="provision_state.source_population"):
        original.source_xml_provider("9999/999")


@pytest.mark.parametrize("error", (OSError("source unavailable"), KeyboardInterrupt("source read interrupted")))
def test_source_snapshot_preserves_none_empty_and_closes_on_read_error(monkeypatch, error):
    from lawvm.provision_state import _source_xml_provider
    calls = []
    class Corpus:
        def read_source(self, sid):
            calls.append(sid)
            return None if sid == "2000/1" else b""
        def close(self):
            calls.append("closed")
    corpus = Corpus()
    monkeypatch.setattr("lawvm.corpus_store.get_corpus_store", lambda **_kwargs: corpus)
    provider = _source_xml_provider(statute_id="2000/1", timelines=_timeline())
    assert provider("2000/1") is None and provider("2019/1") == b""
    assert calls == ["2000/1", "2019/1", "closed"]
    def interrupted(_sid):
        raise error
    monkeypatch.setattr(corpus, "read_source", interrupted)
    calls.clear()
    with pytest.raises(type(error), match=str(error)):
        _source_xml_provider(statute_id="2000/1", timelines=_timeline())
    assert calls == ["closed"]


def test_source_snapshot_missing_archive_does_not_create_it(monkeypatch, tmp_path):
    from lawvm.corpus_store import CorpusArchiveMissingError
    from lawvm.provision_state import _source_xml_provider
    path = tmp_path / "missing.farchive"
    monkeypatch.setenv("LAWVM_FARCHIVE_DB", str(path))
    with pytest.raises(CorpusArchiveMissingError):
        _source_xml_provider(statute_id="2000/1", timelines=_timeline())
    assert not path.exists()


def test_source_snapshot_guard_liveness_at_real_api_thread_consumer(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    import sqlite3
    from lawvm.api.domain import StateQuery
    from lawvm.api.service import LocalService
    from lawvm.corpus_store import get_corpus_store

    _source_custody_setup(monkeypatch, tmp_path)
    corpus = get_corpus_store(readonly=True)
    # Disable precisely snapshot ownership, exposing the previous live handle.
    monkeypatch.setattr("lawvm.provision_state._source_xml_provider", lambda **_kwargs: corpus.read_source)
    service = LocalService(corpus_present=lambda _sid: True)
    query = StateQuery(statute_id="1/2000", provision="section:1", as_of="2021-01-01")
    try:
        assert service.state(query).status == "selected"
        with ThreadPoolExecutor(max_workers=1) as executor:
            with pytest.raises(sqlite3.ProgrammingError, match="same thread"):
                executor.submit(service.state, query).result(timeout=5)
    finally:
        corpus.close()


def test_source_snapshot_survives_api_cache_eviction_during_active_borrow(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, get_ident
    from lawvm.api.domain import StateQuery
    from lawvm.api.service import LocalService, LocalServiceConfig, provision_runtime_cache_key
    import lawvm.provision_state as owner

    _source_custody_setup(monkeypatch, tmp_path)
    provider_owner = owner._source_xml_provider
    main_thread = get_ident()
    entered, release = Event(), Event()

    def observed_provider(**kwargs):
        provider = provider_owner(**kwargs)
        def read(sid):
            if get_ident() != main_thread:
                entered.set()
                assert release.wait(timeout=5)
            return provider(sid)
        return read

    monkeypatch.setattr(owner, "_source_xml_provider", observed_provider)
    service = LocalService(config=LocalServiceConfig(runtime_cache_size=1), corpus_present=lambda _sid: True)
    query = StateQuery(statute_id="1/2000", provision="section:1", as_of="2021-01-01")
    first = service.state(query)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(service.state, query)
        try:
            assert entered.wait(timeout=5)
            assert service.state(StateQuery(statute_id="2/2000", provision="section:1", as_of="2021-01-01")).status == "selected"
            old_key = provision_runtime_cache_key(service.current_release().release_id, "2000/1")
            assert service._runtime_cache.get(old_key) is None
        finally:
            release.set()
        assert future.result(timeout=5).payload == first.payload
