"""Tests for the source-pinned historical UK insertion seam."""

from __future__ import annotations

import hashlib
from pathlib import Path

from lawvm.core.semantic_types import StructuralAction
from lawvm.uk_legislation.historical_source_chain_claim import (
    HISTORICAL_SOURCE_CHAIN_INSERTION_CLAIM_KIND,
    HistoricalSourceChainInsertionClaim,
    claim_from_dict,
    _source_commencement_date,
    validate_historical_source_chain_insertion_claim,
)
from lawvm.uk_legislation.manual_claim_store import (
    BUCKET_HISTORICAL_SOURCE_CHAIN,
    buckets_from_rows,
)
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline


_SOURCE = b"""<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/2000/1/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/2000/1">
  <Body>
    <Schedule id="schedule-1">
      <P1 id="schedule-1-paragraph-1">
        <Pnumber>1</Pnumber>
        <P1para>
          <P2 id="schedule-1-paragraph-1-1">
            <Pnumber>1</Pnumber>
            <P2para>
              <Text>After section 1 there shall be inserted</Text>
              <BlockAmendment>
                <P1><Pnumber>2A</Pnumber><P1para><Text>Inserted.</Text></P1para></P1>
              </BlockAmendment>
            </P2para>
          </P2>
        </P1para>
      </P1>
      <Text>This Schedule shall come into force on 2nd February 2000.</Text>
      <Text>The appointed day governs this insertion.</Text>
    </Schedule>
  </Body>
</Legislation>"""
_SOURCE_HASH = hashlib.sha256(_SOURCE).hexdigest()

_MULTI_SOURCE = b"""<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/2000/3/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/2000/3">
  <DateText>[3rd March 2000]</DateText>
  <Body>
    <P1 id="section-150"><Pnumber>150</Pnumber><P1para><P2><Pnumber>1</Pnumber><P2para>
      <Text>The following sections shall be inserted after section 43 of the Taxes Management Act 1970</Text>
      <BlockAmendment>
        <P1><Pnumber>43A</Pnumber><P1para><Text>A.</Text></P1para></P1>
        <P1><Pnumber>43B</Pnumber><P1para><Text>B.</Text></P1para></P1>
      </BlockAmendment>
    </P2para></P2></P1para></P1>
  </Body>
</Legislation>"""
_MULTI_SOURCE_HASH = hashlib.sha256(_MULTI_SOURCE).hexdigest()

_COMMENCEMENT_SOURCE = b"""<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/uksi/2001/2/enacted"
    IdURI="http://www.legislation.gov.uk/id/uksi/2001/2">
  <Body>
    <P1 id="article-2">
      <Pnumber>2</Pnumber>
      <P1para>
        <P2><Pnumber>1</Pnumber><P2para><Text>The day appointed for section 1 of the Finance Act 2000 is 3rd March 2001.</Text></P2para></P2>
      </P1para>
    </P1>
  </Body>
</Legislation>"""
_COMMENCEMENT_SOURCE_HASH = hashlib.sha256(_COMMENCEMENT_SOURCE).hexdigest()


def _claim(**overrides: str) -> HistoricalSourceChainInsertionClaim:
    values = {
        "claim_id": "hist-test",
        "claim_kind": HISTORICAL_SOURCE_CHAIN_INSERTION_CLAIM_KIND,
        "statute_id": "ukpga/1999/1",
        "source_statute_id": "ukpga/2000/1",
        "source_provision": "Sch. 1 para. 1(1)",
        "effect_type": "inserted",
        "affected_provisions": "s. 2A",
        "effective_date": "2000-02-02",
        "source_snippet": "After section 1 there shall be inserted",
        "commencement_snippet": "This Schedule shall come into force on 2nd February 2000.",
        "source_sha256": _SOURCE_HASH,
    }
    values.update(overrides)
    return HistoricalSourceChainInsertionClaim(**values)


def test_claim_requires_exact_source_hash_and_shape() -> None:
    valid = validate_historical_source_chain_insertion_claim(
        _claim(), source_bytes=_SOURCE
    )
    assert valid.validated
    assert valid.rule_id == "uk_historical_source_chain_insertion_claim_validated"

    bad_hash = validate_historical_source_chain_insertion_claim(
        _claim(source_sha256="0" * 64), source_bytes=_SOURCE
    )
    assert not bad_hash.validated
    assert bad_hash.rule_id.endswith("source_hash")

    bad_target = validate_historical_source_chain_insertion_claim(
        _claim(affected_provisions="s. 2B"), source_bytes=_SOURCE
    )
    assert not bad_target.validated
    assert bad_target.rule_id.endswith("source_shape")


def test_claim_accepts_only_the_ordered_multi_section_payload() -> None:
    claim = _claim(
        claim_id="hist-multi",
        source_statute_id="ukpga/2000/3",
        source_provision="s. 150",
        affected_provisions="s. 43A, s. 43B",
        effective_date="2000-03-03",
        source_snippet=(
            "The following sections shall be inserted after section 43 of the "
            "Taxes Management Act 1970"
        ),
        commencement_snippet="[3rd March 2000]",
        source_sha256=_MULTI_SOURCE_HASH,
    )
    valid = validate_historical_source_chain_insertion_claim(
        claim, source_bytes=_MULTI_SOURCE
    )
    assert valid.validated
    assert valid.detail["payload_section_labels"] == ("43a", "43b")

    wrong_order = validate_historical_source_chain_insertion_claim(
        HistoricalSourceChainInsertionClaim(
            **{**claim.to_dict(), "affected_provisions": "s. 43B, s. 43A"}
        ),
        source_bytes=_MULTI_SOURCE,
    )
    assert not wrong_order.validated
    assert wrong_order.rule_id.endswith("source_shape")


def test_delegated_commencement_requires_a_second_hashed_source_witness() -> None:
    claim = _claim(
        effective_date="2001-03-03",
        commencement_snippet="The appointed day governs this insertion.",
        commencement_source_statute_id="uksi/2001/2",
        commencement_source_provision="art. 2",
        commencement_source_snippet=(
            "The day appointed for section 1 of the Finance Act 2000 is 3rd March 2001."
        ),
        commencement_source_sha256=_COMMENCEMENT_SOURCE_HASH,
    )
    valid = validate_historical_source_chain_insertion_claim(
        claim,
        source_bytes=_SOURCE,
        commencement_source_bytes=_COMMENCEMENT_SOURCE,
    )
    assert valid.validated
    assert valid.detail["commencement_source_sha256"] == _COMMENCEMENT_SOURCE_HASH

    withheld = validate_historical_source_chain_insertion_claim(
        claim,
        source_bytes=_SOURCE,
        commencement_source_bytes=None,
    )
    assert not withheld.validated
    assert withheld.rule_id.endswith("commencement_source")


def test_after_date_commencement_is_the_next_calendar_day() -> None:
    assert _source_commencement_date(
        "This section applies to notices given after 5th April 1990."
    ) == "1990-04-06"
    assert _source_commencement_date("date to be appointed") == ""


def test_tax_year_commencement_witness_is_typed_at_6_april() -> None:
    assert _source_commencement_date(
        "has effect as respects the year 1996-97 and subsequent years"
    ) == "1996-04-06"
    assert _source_commencement_date("the year 1996-97") == ""


def test_loader_routes_historical_claim_to_compile_bucket() -> None:
    loaded = buckets_from_rows("ukpga/1999/1", [_claim().to_dict()])
    assert loaded.total_claims() == 1
    assert len(loaded.historical_source_chain_claims) == 1
    assert loaded.compile_kwargs()[BUCKET_HISTORICAL_SOURCE_CHAIN] is loaded.historical_source_chain_claims

    round_trip = claim_from_dict(loaded.historical_source_chain_claims[0].to_dict())
    assert round_trip == loaded.historical_source_chain_claims[0]


class _Archive:
    def get(self, url: str) -> bytes | None:
        if url.endswith("/ukpga/2000/1/enacted/data.xml"):
            return _SOURCE
        if url.endswith("/uksi/2001/2/enacted/data.xml"):
            return _COMMENCEMENT_SOURCE
        return None


def test_valid_claim_enters_normal_production_effect_compiler() -> None:
    diagnostics: list[dict] = []
    pipeline = UKReplayPipeline(Path("."))
    ops = pipeline.compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_source_chain_claims=[_claim()],
        effect_diagnostics_out=diagnostics,
    )
    assert any(op.action is StructuralAction.INSERT for op in ops)
    assert any(op.target.leaf_label() == "2a" for op in ops)
    rules = {str(row.get("rule_id")) for row in diagnostics}
    assert "uk_historical_source_chain_insertion_claim_validated" in rules
    assert "uk_historical_source_chain_insertion_effect_emitted" in rules


def test_valid_multi_section_claim_enters_normal_production_effect_compiler() -> None:
    claim = _claim(
        claim_id="hist-multi-production",
        source_statute_id="ukpga/2000/3",
        source_provision="s. 150",
        affected_provisions="s. 43A, s. 43B",
        effective_date="2000-03-03",
        source_snippet=(
            "The following sections shall be inserted after section 43 of the "
            "Taxes Management Act 1970"
        ),
        commencement_snippet="[3rd March 2000]",
        source_sha256=_MULTI_SOURCE_HASH,
    )

    class _MultiArchive:
        def get(self, url: str) -> bytes | None:
            if url.endswith("/ukpga/2000/3/enacted/data.xml"):
                return _MULTI_SOURCE
            return None

    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_MultiArchive(),
        preloaded_effects=[],
        historical_source_chain_claims=[claim],
        effect_diagnostics_out=diagnostics,
    )
    assert [op.target.leaf_label() for op in ops] == ["43a", "43b"]
    assert all(op.action is StructuralAction.INSERT for op in ops)


def test_invalid_claim_is_withheld_and_default_is_empty() -> None:
    diagnostics: list[dict] = []
    pipeline = UKReplayPipeline(Path("."))
    ops = pipeline.compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_source_chain_claims=[_claim(source_sha256="0" * 64)],
        effect_diagnostics_out=diagnostics,
    )
    assert ops == []
    assert any(
        row.get("rule_id") == "uk_historical_source_chain_insertion_claim_rejected_source_hash"
        for row in diagnostics
    )
    assert not any(
        row.get("rule_id") == "uk_historical_source_chain_insertion_effect_emitted"
        for row in diagnostics
    )

    baseline = pipeline.compile_ops_for_statute(
        "ukpga/1999/1", archive=_Archive(), preloaded_effects=[]
    )
    assert baseline == []
