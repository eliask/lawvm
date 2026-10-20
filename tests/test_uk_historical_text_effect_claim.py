"""Tests for source-pinned omitted historical UK text effects."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.semantic_types import StructuralAction
from lawvm.uk_legislation.historical_text_effect_claim import (
    HISTORICAL_TEXT_EFFECT_CLAIM_KIND,
    HistoricalTextEffectClaim,
    claim_from_dict,
    validate_historical_text_effect_claim,
)
from lawvm.uk_legislation.manual_claim_store import (
    BUCKET_HISTORICAL_TEXT_EFFECT,
    buckets_from_rows,
)
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline

_INSERTED = (
    "or, if it is interest on tax which is not in fact assessed, as if it were "
    "tax charged and due and payable under an assessment"
)
_SOURCE_SNIPPET = (
    "At the end of section 69 of the Management Act (recovery of interest on tax) "
    "there shall be added the words “"
    + _INSERTED
    + "”."
)
_SOURCE = f"""<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/1987/51/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/1987/51">
  <DateText>[23rd July 1987]</DateText>
  <Body>
    <P1 id="section-86"><Pnumber>86</Pnumber><P1para>
      <P2 id="section-86-1"><Pnumber>1</Pnumber><P2para>
        <Text>1 {_SOURCE_SNIPPET}</Text>
      </P2para></P2>
    </P1para></P1>
  </Body>
</Legislation>""".encode()
_SOURCE_HASH = hashlib.sha256(_SOURCE).hexdigest()


_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]


def _claim(**overrides: str) -> HistoricalTextEffectClaim:
    values = {
        "claim_id": "hist-text-test",
        "claim_kind": HISTORICAL_TEXT_EFFECT_CLAIM_KIND,
        "statute_id": "ukpga/1970/9",
        "source_statute_id": "ukpga/1987/51",
        "source_provision": "s. 86(1)",
        "effect_type": "words inserted",
        "affected_provisions": "s. 69",
        "effective_date": "1987-07-23",
        "source_snippet": _SOURCE_SNIPPET,
        "commencement_snippet": "[23rd July 1987]",
        "source_sha256": _SOURCE_HASH,
        "inserted_text": _INSERTED,
    }
    values.update(overrides)
    return HistoricalTextEffectClaim(**values)


def test_validation_requires_exact_source_shape_and_payload() -> None:
    valid = validate_historical_text_effect_claim(_claim(), source_bytes=_SOURCE)
    assert valid.validated
    assert valid.detail["source_section_label"] == "69"
    assert valid.detail["inserted_text"] == _INSERTED

    bad_hash = validate_historical_text_effect_claim(
        _claim(source_sha256="0" * 64), source_bytes=_SOURCE
    )
    assert not bad_hash.validated
    assert bad_hash.rule_id.endswith("source_hash")

    bad_target = validate_historical_text_effect_claim(
        _claim(affected_provisions="s. 70"), source_bytes=_SOURCE
    )
    assert not bad_target.validated
    assert bad_target.rule_id.endswith("target")

    bad_payload = validate_historical_text_effect_claim(
        _claim(inserted_text="unwitnessed text"), source_bytes=_SOURCE
    )
    assert not bad_payload.validated
    assert bad_payload.rule_id.endswith("source_shape")


def test_loader_routes_claim_to_opt_in_bucket() -> None:
    loaded = buckets_from_rows("ukpga/1970/9", [_claim().to_dict()])
    assert loaded.total_claims() == 1
    assert loaded.historical_text_effect_claims == [_claim()]
    assert loaded.compile_kwargs()[BUCKET_HISTORICAL_TEXT_EFFECT] is (
        loaded.historical_text_effect_claims
    )
    assert claim_from_dict(_claim().to_dict()) == _claim()


class _Archive:
    def get(self, url: str) -> bytes | None:
        if url.endswith("/ukpga/1987/51/enacted/data.xml"):
            return _SOURCE
        return None


def test_valid_claim_enters_normal_compile_and_emits_text_end_patch() -> None:
    diagnostics: list[dict[str, Any]] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1970/9",
        archive=_Archive(),
        preloaded_effects=[],
        historical_text_effect_claims=[_claim()],
        effect_diagnostics_out=diagnostics,
        allow_metadata_backfill=False,
    )
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.TEXT_PATCH
    assert ops[0].text_patch is not None
    assert ops[0].text_patch.selector.match_text == "TEXT_END"
    assert ops[0].text_patch.replacement == _INSERTED
    rules = {str(row.get("rule_id")) for row in diagnostics}
    assert "uk_historical_text_effect_claim_validated" in rules
    assert "uk_historical_text_effect_emitted" in rules
    assert not any("sibling" in str(row).lower() for row in diagnostics)


def test_real_archive_claim_row_is_source_validated() -> None:
    db_path = _UK_ARCHIVE
    if not db_path.exists():
        pytest.skip("UK farchive is not available")
    from farchive import Farchive

    from lawvm.uk_legislation.manual_claim_store import statute_claim_path

    payload = json.loads(
        statute_claim_path("ukpga/1970/9").read_text(encoding="utf-8")
    )
    row = next(
        row
        for row in payload["claims"]
        if row.get("claim_kind") == HISTORICAL_TEXT_EFFECT_CLAIM_KIND
    )
    claim = claim_from_dict(row)
    archive = Farchive(str(db_path), readonly=True)
    try:
        source = archive.get(
            "https://www.legislation.gov.uk/ukpga/1987/51/enacted/data.xml"
        )
        validation = validate_historical_text_effect_claim(
            claim, source_bytes=source, expected_statute_id="ukpga/1970/9"
        )
        assert validation.validated
        assert validation.detail["source_provision_tag"] == "P2"
    finally:
        archive.close()
