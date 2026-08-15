"""False-locality witnesses for the FI/Japan IAE-03 transfer profile."""

from __future__ import annotations

from typing import cast

from lawvm.core.source_witness import SourceWitness
from lawvm.japan.amendment_xml import parse_japanese_xml_amendments
from lawvm.japan.law_xml import parse_japanese_law_xml
from lawvm.japan.models import JPRevisionId


def _document_with_neighbouring_containers():
    revision = JPRevisionId.parse("401AC0000000001_20240101_000000000000000")
    return parse_japanese_law_xml(
        b"""<Law><LawBody><MainProvision>
          <AmendProvision AmendLawNum='A'><AmendProvisionSentence>one</AmendProvisionSentence></AmendProvision>
          <NewProvision><Article Num='9'><Sentence>two</Sentence></Article></NewProvision>
        </MainProvision></LawBody></Law>""",
        law_id="401AC0000000001",
        revision_id=revision,
        source_locator="jp://xml/false-locality.xml",
    )


def test_japan_local_container_claim_fails_when_neighbour_is_omitted() -> None:
    """A one-container scan cannot claim the document's complete denominator."""

    result = parse_japanese_xml_amendments(_document_with_neighbouring_containers())
    assert result.coverage.total == 2
    assert result.coverage.owned == 2

    # A proposed local verification that inspects only the first candidate has
    # a locally balanced account, but it is not the producer-owned document
    # account: the omitted neighbouring container is an unowned universe member.
    local_total = 1
    local_owned = 1
    assert local_owned == local_total
    assert local_total != result.coverage.total
    assert local_total != result.value.scanned_container_count


def test_japan_local_claim_must_retain_source_identity_dependency() -> None:
    result = parse_japanese_xml_amendments(_document_with_neighbouring_containers())
    witness = cast(SourceWitness, result.evidence.witnesses[0])
    assert witness.locator == "jp://xml/false-locality.xml"
    assert witness.version_id == "401AC0000000001_20240101_000000000000000"
    assert witness.digest is not None

    # The source identity/hash is not derivable from a candidate's XML path. A
    # local candidate-only projection that drops this witness cannot establish
    # the same preservation subject, even though candidate values remain equal.
    candidate_only_subject = (
        result.value.candidates[0].candidate_id,
        result.value.candidates[0].source_path,
    )
    digest = witness.digest
    assert digest is not None
    full_subject = (witness.locator, witness.version_id, digest.digest)
    assert candidate_only_subject != full_subject


__all__ = []
