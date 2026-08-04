"""Tests for source-pinned historical whole-section substitutions."""

from __future__ import annotations

import hashlib
from pathlib import Path

from lawvm.core.semantic_types import StructuralAction
from lawvm.uk_legislation.historical_source_chain_substitution_claim import (
    HISTORICAL_SOURCE_CHAIN_SUBSTITUTION_CLAIM_KIND,
    HistoricalSourceChainSubstitutionClaim,
    claim_from_dict,
    validate_historical_source_chain_substitution_claim,
)
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline


_SOURCE = b"""<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/2000/1/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/2000/1">
  <Body>
    <P1 id="section-2">
      <Pnumber>2</Pnumber><P1para><P2><Pnumber>1</Pnumber><P2para>
        <Text>The following sections shall be substituted for sections 1 and 2</Text>
        <BlockAmendment>
          <P1><Pnumber>1</Pnumber><P1para><P2><Pnumber>1</Pnumber><P2para><Text>One.</Text></P2para></P2></P1para></P1>
          <P1><Pnumber>2</Pnumber><P1para><P2><Pnumber>1</Pnumber><P2para><Text>Two.</Text></P2para></P2></P1para></P1>
        </BlockAmendment>
      </P2para></P2></P1para>
    </P1>
    <Text>This section applies to notices given after 5th April 2000.</Text>
  </Body>
</Legislation>"""
_SOURCE_HASH = hashlib.sha256(_SOURCE).hexdigest()

_LINKED_SOURCE = b"""<Legislation xmlns=\"http://www.legislation.gov.uk/namespaces/legislation\"
    DocumentURI=\"http://www.legislation.gov.uk/ukpga/1976/40/enacted\"
    IdURI=\"http://www.legislation.gov.uk/id/ukpga/1976/40\">
  <DateText>[29th July 1976]</DateText>
  <Body>
    <P1 id=\"section-57\"><Pnumber>57</Pnumber><P1para><P2><Pnumber>1</Pnumber><P2para>
      <Text>For section 20 of the Taxes Management Act 1970 (power to call for documents relating to business profits and tax liability thereon) there shall be substituted the sections 20, 20A, 20B, 20C and 20D set out in Schedule 6 to this Act.</Text>
    </P2para></P2></P1para></P1>
    <Schedule id=\"schedule-6\"><ScheduleBody><BlockAmendment>
      <P1><Pnumber>20</Pnumber><P1para><Text>Twenty.</Text></P1para></P1>
      <P1><Pnumber>20A</Pnumber><P1para><Text>Twenty A.</Text></P1para></P1>
      <P1><Pnumber>20B</Pnumber><P1para><Text>Twenty B.</Text></P1para></P1>
      <P1><Pnumber>20C</Pnumber><P1para><Text>Twenty C.</Text></P1para></P1>
      <P1><Pnumber>20D</Pnumber><P1para><Text>Twenty D.</Text></P1para></P1>
    </BlockAmendment></ScheduleBody></Schedule>
  </Body>
</Legislation>"""
_LINKED_SOURCE_HASH = hashlib.sha256(_LINKED_SOURCE).hexdigest()


def _claim(**overrides: str) -> HistoricalSourceChainSubstitutionClaim:
    values = {
        "claim_id": "hist-substitution-test",
        "claim_kind": HISTORICAL_SOURCE_CHAIN_SUBSTITUTION_CLAIM_KIND,
        "statute_id": "ukpga/1999/1",
        "source_statute_id": "ukpga/2000/1",
        "source_provision": "s. 2(1)",
        "effect_type": "substituted",
        "affected_provisions": "s. 1, 2",
        "effective_date": "2000-04-06",
        "source_snippet": "The following sections shall be substituted for sections 1 and 2",
        "commencement_snippet": "This section applies to notices given after 5th April 2000.",
        "source_sha256": _SOURCE_HASH,
    }
    values.update(overrides)
    return HistoricalSourceChainSubstitutionClaim(**values)


def test_claim_requires_exact_ordered_payload_and_after_date() -> None:
    valid = validate_historical_source_chain_substitution_claim(
        _claim(), source_bytes=_SOURCE
    )
    assert valid.validated
    assert valid.detail["payload_section_labels"] == ("1", "2")

    wrong_order = validate_historical_source_chain_substitution_claim(
        _claim(affected_provisions="s. 2, 1"), source_bytes=_SOURCE
    )
    assert not wrong_order.validated
    assert wrong_order.rule_id.endswith("source_shape")

    wrong_action = validate_historical_source_chain_substitution_claim(
        _claim(effect_type="inserted"), source_bytes=_SOURCE
    )
    assert not wrong_action.validated
    assert wrong_action.rule_id.endswith("schema")


def test_claim_enters_normal_compiler_and_round_trips() -> None:
    claim = _claim()
    assert claim_from_dict(claim.to_dict()) == claim

    class _Archive:
        def get(self, url: str) -> bytes | None:
            if url.endswith("/ukpga/2000/1/enacted/data.xml"):
                return _SOURCE
            return None

    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_source_chain_substitution_claims=[claim],
        effect_diagnostics_out=diagnostics,
    )
    assert [op.action for op in ops] == [
        StructuralAction.REPLACE,
        StructuralAction.REPLACE,
    ]
    assert {op.target.leaf_label() for op in ops} == {"1", "2"}
    assert any(
        row.get("rule_id") == "uk_historical_source_chain_substitution_effect_emitted"
        for row in diagnostics
    )


def test_missing_source_is_withheld() -> None:
    result = validate_historical_source_chain_substitution_claim(
        _claim(), source_bytes=None
    )
    assert not result.validated
    assert result.rule_id.endswith("source_missing")


def test_linked_schedule_payload_requires_and_records_source_citation() -> None:
    claim = _claim(
        claim_id="hist-linked",
        source_statute_id="ukpga/1976/40",
        source_provision="s. 57",
        payload_provision="Sch. 6",
        affected_provisions="s. 20, s. 20A, s. 20B, s. 20C, s. 20D",
        effective_date="1976-07-29",
        source_snippet=(
            "For section 20 of the Taxes Management Act 1970 (power to call for "
            "documents relating to business profits and tax liability thereon) "
            "there shall be substituted the sections 20, 20A, 20B, 20C and 20D "
            "set out in Schedule 6 to this Act."
        ),
        commencement_snippet="[29th July 1976]",
        source_sha256=_LINKED_SOURCE_HASH,
    )
    valid = validate_historical_source_chain_substitution_claim(
        claim, source_bytes=_LINKED_SOURCE
    )
    assert valid.validated
    assert valid.detail["payload_link_rule_id"].endswith("payload_link_validated")
    assert valid.detail["payload_provision"] == "Sch. 6"

    wrong_link = validate_historical_source_chain_substitution_claim(
        HistoricalSourceChainSubstitutionClaim(
            **{**claim.to_dict(), "payload_provision": "Sch. 7"}
        ),
        source_bytes=_LINKED_SOURCE,
    )
    assert not wrong_link.validated
    assert wrong_link.rule_id.endswith("source_shape")
