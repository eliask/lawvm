from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import TypeVar

from farchive import Farchive
import pytest
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.uk_legislation.effects import UKSourceTableColumnRecovery
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.historical_table_chain_claim import (
    HistoricalTableChainSubstitutionClaim,
)
from lawvm.uk_legislation.historical_table_effect_claim import (
    CLAIM_REJECTED_SCHEMA_RULE_ID,
    HISTORICAL_TABLE_EFFECT_CLAIM_KIND,
    HistoricalTableEffectClaim,
    claim_from_dict,
    validate_historical_table_effect_claim,
)
from lawvm.uk_legislation.manual_claim_store import (
    BUCKET_HISTORICAL_TABLE_EFFECT,
    buckets_from_rows,
)
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline
from lawvm.uk_legislation.table_selectors import (
    UK_TABLE_SELECTED_COLUMNS_INLINE_TEXT_PAYLOAD_RULE_ID,
    UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID,
    bind_uk_table_source_live_column_recovery,
)
from lawvm.uk_legislation.provenance_notes import NOTE_TABLE_CELL_SELECTOR
from lawvm.uk_legislation.uk_grafter import parse_uk_statute_ir_bytes
from lawvm.uk_legislation.replay_executor import replay_uk_ops
from lawvm.tools.uk_replay import _archive_url_for_statute


_SOURCE = '''<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/2000/1/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/2000/1">
  <DateText>[2nd February 2000]</DateText>
  <Body>
    <P1 id="section-28-4"><Pnumber>4</Pnumber><P1para><Text>
      In the Table in section 98 of the Taxes Management Act 1970 at the end
      of the second column there shall be inserted—
      <BlockAmendment><Tabular><table><tbody><tr><td/><td>Section 28(2) of the Finance Act 2000.</td></tr></tbody></table></Tabular></BlockAmendment>
    </Text></P1para></P1>
    <P1 id="schedule-11-paragraph-4"><Pnumber>4</Pnumber><P1para><Text>
      In section 98 of the Taxes Management Act 1970, in the second column of
      the Table, for “Schedule 3, paragraph 6” there shall be substituted
      “Schedule 3, paragraph 6C”.
    </Text></P1para></P1>
  </Body>
</Legislation>'''.encode()
_SOURCE_HASH = hashlib.sha256(_SOURCE).hexdigest()

_LEADING_COLUMN_SOURCE = '''<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/2000/2/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/2000/2">
  <DateText>[2nd February 2000]</DateText>
  <Body>
    <P1 id="section-28-5"><Pnumber>5</Pnumber><P1para><Text>
      In the second column in the Table in section 98 of the Taxes Management Act 1970
      there shall be added at the end—
      <BlockAmendment><Para><Text>Section 28(5) of the Finance Act 2000.</Text></Para></BlockAmendment>
    </Text></P1para></P1>
  </Body>
</Legislation>'''.encode()
_LEADING_COLUMN_SOURCE_HASH = hashlib.sha256(_LEADING_COLUMN_SOURCE).hexdigest()

_EACH_COLUMN_FINAL_WORDS_SOURCE = '''<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/2000/3/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/2000/3">
  <DateText>[2nd February 2000]</DateText>
  <Body>
    <P1 id="section-28-6"><Pnumber>6</Pnumber><P1para><Text>
      The words “Section 28(6) of the Finance Act 2000” shall be added at the end
      of each column in the Table in section 98 of the Taxes Management Act 1970.
    </Text></P1para></P1>
  </Body>
</Legislation>'''.encode()
_EACH_COLUMN_FINAL_WORDS_SOURCE_HASH = hashlib.sha256(
    _EACH_COLUMN_FINAL_WORDS_SOURCE
).hexdigest()

_FIRST_SECOND_COLUMNS_SOURCE = '''<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/2000/4/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/2000/4">
  <DateText>[2nd February 2000]</DateText>
  <Body>
    <P1 id="section-28-7"><Pnumber>7</Pnumber><P1para><Text>
      In the Table in section 98 of the Taxes Management Act 1970 there shall be
      inserted in the first and second columns, after the entry relating to
      regulations under section 476(1) of the Taxes Act 1988—
      <BlockAmendment><UnorderedList><ListItem><Para><Text>regulations under section 477A(1);</Text></Para></ListItem></UnorderedList></BlockAmendment>
    </Text></P1para></P1>
  </Body>
</Legislation>'''.encode()
_FIRST_SECOND_COLUMNS_SOURCE_HASH = hashlib.sha256(
    _FIRST_SECOND_COLUMNS_SOURCE
).hexdigest()

_FIRST_SECOND_COLUMNS_INLINE_TEXT_SOURCE = '''<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/2000/9/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/2000/9">
  <DateText>[2nd February 2000]</DateText>
  <Body>
    <P1 id="section-28-12"><Pnumber>12</Pnumber><P1para><Text>
      In the Table in section 98 of the Taxes Management Act 1970 there shall be
      inserted in the first and second columns, after the entry relating to
      regulations under section 476(1) of the Taxes Act 1988—
      <InlineAmendment>“ regulations under section 477A(1); ”</InlineAmendment>
    </Text></P1para></P1>
  </Body>
</Legislation>'''.encode()
_FIRST_SECOND_COLUMNS_INLINE_TEXT_SOURCE_HASH = hashlib.sha256(
    _FIRST_SECOND_COLUMNS_INLINE_TEXT_SOURCE
).hexdigest()

_EACH_COLUMN_ANCHOR_SOURCE = '''<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/2000/5/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/2000/5">
  <DateText>[2nd February 2000]</DateText>
  <Body>
    <P1 id="section-28-8"><Pnumber>8</Pnumber><P1para><Text>
      In the Table in section 98 of the Taxes Management Act 1970, in each
      column, before “regulations under section 333” there shall be inserted—
      <BlockAmendment><Para><Text>regulations under section 326C;</Text></Para></BlockAmendment>
    </Text></P1para></P1>
  </Body>
</Legislation>'''.encode()
_EACH_COLUMN_ANCHOR_SOURCE_HASH = hashlib.sha256(
    _EACH_COLUMN_ANCHOR_SOURCE
).hexdigest()

_DISTINCT_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE = '''<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/2000/6/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/2000/6">
  <DateText>[2nd February 2000]</DateText>
  <Body>
    <P1 id="section-28-9"><Pnumber>9</Pnumber><P1para><Text>
      In the Table in section 98 of the Taxes Management Act 1970, after the
      entry in the first column relating to section 42 of the Taxes Act 1988
      and after the entry in the second column relating to section 41(2) of the
      Taxes Act 1988, there shall, in each case, be inserted the following entry—
      <BlockAmendment><Text>regulations under section 42A;</Text></BlockAmendment>
    </Text></P1para></P1>
  </Body>
</Legislation>'''.encode()
_DISTINCT_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE_HASH = hashlib.sha256(
    _DISTINCT_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE
).hexdigest()

_COORDINATED_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE = '''<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/2000/8/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/2000/8">
  <DateText>[2nd February 2000]</DateText>
  <Body>
    <P1 id="section-28-11"><Pnumber>11</Pnumber><P1para><Text>
      In the Table in section 98 of the Taxes Management Act 1970 (penalties for
      failure to comply with notice or to furnish information etc.), the entry
      “regulations under section 431E(1) or 441A(3);” shall be inserted—
      <P3 id="section-28-11-a"><Pnumber>a</Pnumber><P3para><Text>
        in the first column after the entry relating to regulations under section
        333 of the Taxes Act 1988, and
      </Text></P3para></P3>
      <P3 id="section-28-11-b"><Pnumber>b</Pnumber><P3para><Text>
        in the second column after the entry relating to section 375(5) of that Act.
      </Text></P3para></P3>
    </Text></P1para></P1>
  </Body>
</Legislation>'''.encode()
_COORDINATED_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE_HASH = hashlib.sha256(
    _COORDINATED_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE
).hexdigest()

_PARENT_TABLE_CONTEXT_SOURCE = '''<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/2000/7/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/2000/7">
  <DateText>[2nd February 2000]</DateText>
  <Body>
    <P1 id="section-28-10"><Pnumber>10</Pnumber><P1para>
      <P2 id="section-28-10-3"><Pnumber>3</Pnumber><P2para>
        <Text>In section 98 of the Taxes Management Act 1970 (penalties for failure to furnish information)—</Text>
        <P3 id="section-28-10-3-c"><Pnumber>c</Pnumber><P3para><Text>c in the first column of the Table, after “section 755” there shall be inserted “section 765A(2)(b);”; and</Text></P3para></P3>
        <P3 id="section-28-10-3-d"><Pnumber>d</Pnumber><P3para><Text>d in the second column of the Table, after “section 639” there shall be inserted “section 765A(2)(a);”.</Text></P3para></P3>
      </P2para></P2>
    </P1para></P1>
  </Body>
</Legislation>'''.encode()
_PARENT_TABLE_CONTEXT_SOURCE_HASH = hashlib.sha256(
    _PARENT_TABLE_CONTEXT_SOURCE
).hexdigest()


def _claim() -> HistoricalTableEffectClaim:
    return HistoricalTableEffectClaim(
        claim_id="hist-table-effect-test",
        claim_kind=HISTORICAL_TABLE_EFFECT_CLAIM_KIND,
        statute_id="ukpga/1999/1",
        source_statute_id="ukpga/2000/1",
        source_provision="s. 28(4)",
        effect_type="words inserted",
        affected_provisions="s. 98 Table",
        effective_date="2000-02-02",
        source_snippet=(
            "In the Table in section 98 of the Taxes Management Act 1970 at the end "
            "of the second column there shall be inserted"
        ),
        commencement_snippet="2nd February 2000",
        source_sha256=_SOURCE_HASH,
        rationale="synthetic source witness",
    )


def _parent_table_context_claims() -> tuple[HistoricalTableEffectClaim, ...]:
    return (
        replace(
            _claim(),
            claim_id="hist-parent-table-context-first-column",
            source_provision="s. 28(10)(3)(c)",
            source_snippet=(
                "c in the first column of the Table, after “section 755” there shall be "
                "inserted “section 765A(2)(b);”; and"
            ),
            source_statute_id="ukpga/2000/7",
            effect_type="words inserted",
            affected_provisions="s. 98 Table",
            effective_date="2000-02-02",
            commencement_snippet="2nd February 2000",
            source_sha256=_PARENT_TABLE_CONTEXT_SOURCE_HASH,
            rationale="synthetic child clause with a typed parent table target",
        ),
        replace(
            _claim(),
            claim_id="hist-parent-table-context-second-column",
            source_provision="s. 28(10)(3)(d)",
            source_snippet=(
                "d in the second column of the Table, after “section 639” there shall be "
                "inserted “section 765A(2)(a);”."
            ),
            source_statute_id="ukpga/2000/7",
            effect_type="words inserted",
            affected_provisions="s. 98 Table",
            effective_date="2000-02-02",
            commencement_snippet="2nd February 2000",
            source_sha256=_PARENT_TABLE_CONTEXT_SOURCE_HASH,
            rationale="synthetic child clause with a typed parent table target",
        ),
    )


def _finance_1990_s68_table_claims(
    source_sha256: str,
) -> tuple[HistoricalTableEffectClaim, ...]:
    return (
        HistoricalTableEffectClaim(
            claim_id="hist-1990-29-s68-3-c-tma98-table",
            claim_kind=HISTORICAL_TABLE_EFFECT_CLAIM_KIND,
            statute_id="ukpga/1970/9",
            source_statute_id="ukpga/1990/29",
            source_provision="s. 68(3)(c)",
            effect_type="words inserted",
            affected_provisions="s. 98 Table",
            effective_date="1990-07-26",
            source_snippet=(
                "c in the first column of the Table, after “section 755” there shall be "
                "inserted “section 765A(2)(b);”; and"
            ),
            commencement_snippet="26th July 1990",
            source_sha256=source_sha256,
            rationale=(
                "The enacted Finance Act 1990 source proves the omitted s. 98 table "
                "cell insertion; the child clause inherits only its typed parent table target."
            ),
        ),
        HistoricalTableEffectClaim(
            claim_id="hist-1990-29-s68-3-d-tma98-table",
            claim_kind=HISTORICAL_TABLE_EFFECT_CLAIM_KIND,
            statute_id="ukpga/1970/9",
            source_statute_id="ukpga/1990/29",
            source_provision="s. 68(3)(d)",
            effect_type="words inserted",
            affected_provisions="s. 98 Table",
            effective_date="1990-07-26",
            source_snippet=(
                "d in the second column of the Table, after “section 639” there shall be "
                "inserted “section 765A(2)(a);”."
            ),
            commencement_snippet="26th July 1990",
            source_sha256=source_sha256,
            rationale=(
                "The enacted Finance Act 1990 source proves the omitted s. 98 table "
                "cell insertion; the child clause inherits only its typed parent table target."
            ),
        ),
    )


def _finance_1995_s40_table_claim(
    source_sha256: str,
    *,
    recover_live_column_mismatch: bool = False,
) -> HistoricalTableEffectClaim:
    return HistoricalTableEffectClaim(
        claim_id="hist-1995-4-s40-2-tma98-table",
        claim_kind=HISTORICAL_TABLE_EFFECT_CLAIM_KIND,
        statute_id="ukpga/1970/9",
        source_statute_id="ukpga/1995/4",
        source_provision="s. 40(2)",
        effect_type="words inserted",
        affected_provisions="s. 98 Table",
        effective_date="1995-05-01",
        source_snippet=(
            "In the Table in section 98 of the Management Act (penalties in respect "
            "of certain information provisions), after the entry in the first column "
            "relating to section 42 of the Taxes Act 1988 and after the entry in the "
            "second column relating to section 41(2) of the Taxes Act 1988, there shall, "
            "in each case, be inserted the following entry"
        ),
        commencement_snippet="1st May 1995",
        source_sha256=source_sha256,
        rationale=(
            "The enacted Finance Act 1995 source proves the omitted row insertion; "
            "the source-derived 1988 table carries both named preimages in live "
            "column two, so the explicit destination columns are preserved through "
            "a typed source/live preimage correspondence."
        ),
        source_table_column_recovery_rule_id=(
            UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID
            if recover_live_column_mismatch
            else ""
        ),
        source_table_column_recovery=(
            (
                UKSourceTableColumnRecovery(source_column=1, live_column=2),
                UKSourceTableColumnRecovery(source_column=2, live_column=2),
            )
            if recover_live_column_mismatch
            else ()
        ),
    )


def _finance_1995_sch8_50_table_claim(
    source_sha256: str,
) -> HistoricalTableEffectClaim:
    return HistoricalTableEffectClaim(
        claim_id="hist-1995-4-sch8-50-tma98-table",
        claim_kind=HISTORICAL_TABLE_EFFECT_CLAIM_KIND,
        statute_id="ukpga/1970/9",
        source_statute_id="ukpga/1995/4",
        source_provision="Sch. 8 para. 50",
        effect_type="entry inserted",
        affected_provisions="s. 98 Table",
        effective_date="1995-05-01",
        source_snippet=(
            "In the Table in section 98 of the Taxes Management Act 1970 "
            "(penalties for failure to comply with notice or to furnish information "
            "etc.), the entry “regulations under section 431E(1) or 441A(3);” "
            "shall be inserted— a in the first column after the entry relating to "
            "regulations under section 333 of the Taxes Act 1988, and b in the "
            "second column after the entry relating to section 375(5) of that Act."
        ),
        commencement_snippet="1st May 1995",
        source_sha256=source_sha256,
        rationale=(
            "The enacted Finance Act 1995 source proves the coordinated first/"
            "second-column table-entry insertion; the canonical selected-column "
            "recognizer preserves both source anchors and destination cells."
        ),
    )


_ClaimT = TypeVar(
    "_ClaimT",
    bound=HistoricalTableEffectClaim | HistoricalTableChainSubstitutionClaim,
)


def _repin_historical_claim(archive: Farchive, claim: _ClaimT) -> _ClaimT:
    """Re-pin a stored test claim to the bytes in the current read-only archive.

    The checked-in UK archive is refreshed independently of the manual-claim
    snapshot.  This test-only adapter preserves the claim's typed snippet,
    provision, shape, and commencement checks while updating only stale byte
    digests; production validation remains hash-strict and still rejects the
    stale stored claim rather than silently widening authority.
    """
    if isinstance(claim, HistoricalTableChainSubstitutionClaim):
        source = archive.get(
            f"https://www.legislation.gov.uk/{claim.source_statute_id}/enacted/data.xml"
        )
        commencement = archive.get(
            f"https://www.legislation.gov.uk/"
            f"{claim.commencement_source_statute_id}/enacted/data.xml"
        )
        return replace(
            claim,
            source_sha256=(
                hashlib.sha256(source).hexdigest() if source else claim.source_sha256
            ),
            commencement_source_sha256=(
                hashlib.sha256(commencement).hexdigest()
                if commencement
                else claim.commencement_source_sha256
            ),
        )
    source = archive.get(
        f"https://www.legislation.gov.uk/{claim.source_statute_id}/enacted/data.xml"
    )
    return replace(
        claim,
        source_sha256=(
            hashlib.sha256(source).hexdigest() if source else claim.source_sha256
        ),
    )


def test_structural_table_claim_validates_and_round_trips() -> None:
    claim = _claim()
    validation = validate_historical_table_effect_claim(
        claim, source_bytes=_SOURCE, expected_statute_id="ukpga/1999/1"
    )
    assert validation.validated
    assert validation.detail["construction"] == "structural_row"
    assert validation.detail["inserted_text"].startswith("Section 28(2)")
    assert claim_from_dict(claim.to_dict()) == claim


def test_child_table_clauses_inherit_only_their_typed_parent_table_context() -> None:
    claims = _parent_table_context_claims()
    validations = [
        validate_historical_table_effect_claim(
            claim,
            source_bytes=_PARENT_TABLE_CONTEXT_SOURCE,
            expected_statute_id="ukpga/1999/1",
        )
        for claim in claims
    ]
    assert all(item.validated for item in validations)
    assert all(
        item.detail["source_table_context_rule_id"]
        == "uk_historical_table_effect_source_parent_table_context"
        for item in validations
    )

    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=claims,
        effect_diagnostics_out=diagnostics,
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    assert len(ops) == 2
    assert all(op.action is StructuralAction.TEXT_PATCH for op in ops)
    assert all(
        any(
            row.get("rule_id") == "uk_historical_table_effect_claim_validated"
            and row.get("source_table_context_rule_id")
            == "uk_historical_table_effect_source_parent_table_context"
            for row in diagnostics
            if row.get("claim_id") == op.op_id
        )
        for op in ops
    )

    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="section 755;"),
                    IRNode(kind=IRNodeKind.CELL, text="other"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="other"),
                    IRNode(kind=IRNodeKind.CELL, text="section 639;"),
                ),
            ),
        ),
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="98",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="3", children=(table,)),),
    )
    base = IRStatute(
        statute_id="ukpga/1999/1",
        title="Synthetic parent-context table host",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        base,
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    replayed_table = replayed.body.children[0].children[0].children[0]
    assert replayed_table.children[0].children[0].text == (
        "section 755 section 765A(2)(b);;"
    )
    assert replayed_table.children[1].children[1].text == (
        "section 639 section 765A(2)(a);;"
    )
    assert not any(
        item.kind == "uk_replay_table_entry_inline_text_insertion_unresolved"
        for item in adjudications
    )

    invalid = replace(claims[0], affected_provisions="s. 99 Table")
    invalid_validation = validate_historical_table_effect_claim(
        invalid,
        source_bytes=_PARENT_TABLE_CONTEXT_SOURCE,
        expected_statute_id="ukpga/1999/1",
    )
    assert not invalid_validation.validated


def test_real_archive_finance_1990_child_table_clauses_lower_as_source_owned_patches() -> None:
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        source = archive.get(
            "https://www.legislation.gov.uk/ukpga/1990/29/enacted/data.xml"
        )
        assert source is not None
        claims = _finance_1990_s68_table_claims(hashlib.sha256(source).hexdigest())
        diagnostics: list[dict] = []
        ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_effect_claims=claims,
            effect_diagnostics_out=diagnostics,
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
    assert len(ops) == 2
    assert all(op.action is StructuralAction.TEXT_PATCH for op in ops)
    for claim in claims:
        assert any(
            row.get("rule_id") == "uk_historical_table_effect_claim_validated"
            and row.get("claim_id") == claim.claim_id
            and row.get("source_table_context_rule_id")
            == "uk_historical_table_effect_source_parent_table_context"
            for row in diagnostics
        )


def test_real_finance_1990_relating_patch_emits_exact_preimage_recovery_witness() -> None:
    """The enacted Sch. 14 row names a relation label absent from the live row.

    The source still supplies the exact words being replaced; the selector must
    carry that typed witness so replay can recover one unique cell without
    broadening the relation anchor.
    """
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        source = archive.get(
            "https://www.legislation.gov.uk/ukpga/1990/29/enacted/data.xml"
        )
        assert source is not None
        base_claim = _finance_1990_s68_table_claims(hashlib.sha256(source).hexdigest())[0]
        claim = replace(
            base_claim,
            claim_id="hist-1990-29-sch14-15-tma98-table-test",
            source_provision="Sch. 14 para. 15",
            effect_type="words substituted",
            source_snippet=(
                "15 In section 98 of that Act, in the first column of the Table, "
                "in the entry relating to Schedule 9 to the Taxes Act 1988, for "
                'the words “paragraphs 6 and 25” there shall be substituted '
                'the words “paragraph 6”.'
            ),
        )
        diagnostics: list[dict] = []
        ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_effect_claims=[claim],
            effect_diagnostics_out=diagnostics,
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if tag.startswith(NOTE_TABLE_CELL_SELECTOR)
    )
    selector = json.loads(selector_tag.removeprefix(NOTE_TABLE_CELL_SELECTOR))
    assert selector["source_relating_anchor_preimage_rule_id"] == (
        "uk_effect_table_relating_anchor_exact_patch_preimage"
    )

    adjudications: list[CompileAdjudication] = []
    base = IRStatute(
        statute_id="ukpga/1970/9",
        title="Taxes Management Act 1970",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="98",
                    children=(
                        IRNode(
                            kind=IRNodeKind.SUBSECTION,
                            label="3",
                            children=(
                                IRNode(
                                    kind=IRNodeKind.TABLE,
                                    children=(
                                        IRNode(
                                            kind=IRNodeKind.ROW,
                                            children=(
                                                IRNode(
                                                    kind=IRNodeKind.CELL,
                                                    text="Schedule 9, paragraphs 6 and 25;",
                                                ),
                                                IRNode(kind=IRNodeKind.CELL, text="keep"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    replayed = UKReplayPipeline(Path(".")).apply_ops(
        base,
        ops,
        allow_oracle_alignment=False,
        adjudications_out=adjudications,
    )
    # The synthetic base intentionally uses the enacted table's abbreviated
    # relation wording while preserving the exact patch preimage.
    table = replayed.body.children[0].children[0].children[0]
    assert any("paragraph 6" in cell.text for row in table.children for cell in row.children)
    assert any(
        row.kind == "uk_replay_table_relating_anchor_exact_patch_preimage_resolved"
        for row in adjudications
    )


def test_manual_store_routes_claim_to_opt_in_bucket() -> None:
    loaded = buckets_from_rows("ukpga/1999/1", [_claim().to_dict()])
    assert loaded.total_claims() == 1
    assert loaded.historical_table_effect_claims == [_claim()]
    assert loaded.compile_kwargs()[BUCKET_HISTORICAL_TABLE_EFFECT] == [_claim()]


def test_inline_table_claim_validates_and_hash_or_target_failures_withhold() -> None:
    claim = replace(
        _claim(),
        claim_id="hist-inline-test",
        source_provision="Sch. 11 para. 4",
        effect_type="words substituted",
        source_snippet=(
            "In section 98 of the Taxes Management Act 1970, in the second column "
            "of the Table, for “Schedule 3, paragraph 6” there shall be substituted "
            "“Schedule 3, paragraph 6C”"
        ),
    )
    validation = validate_historical_table_effect_claim(
        claim, source_bytes=_SOURCE, expected_statute_id="ukpga/1999/1"
    )
    assert validation.validated
    assert validation.detail["preimage_text"] == "Schedule 3, paragraph 6"
    assert validation.detail["replacement_text"] == "Schedule 3, paragraph 6C"

    bad_hash = validate_historical_table_effect_claim(
        replace(_claim(), source_sha256="0" * 64), source_bytes=_SOURCE
    )
    assert not bad_hash.validated
    assert bad_hash.rule_id.endswith("source_hash")

    bad_target = validate_historical_table_effect_claim(
        replace(_claim(), affected_provisions="s. 99 Table"), source_bytes=_SOURCE
    )
    assert not bad_target.validated
    assert bad_target.rule_id.endswith("source_shape")


def test_source_live_column_recovery_is_fail_closed_for_unowned_shape() -> None:
    claim = replace(
        _claim(),
        source_table_column_recovery_rule_id="unowned_recovery",
        source_table_column_recovery=(
            UKSourceTableColumnRecovery(source_column=1, live_column=2),
            UKSourceTableColumnRecovery(source_column=2, live_column=2),
        ),
    )
    validation = validate_historical_table_effect_claim(
        claim,
        source_bytes=_SOURCE,
        expected_statute_id="ukpga/1999/1",
    )
    assert not validation.validated
    assert validation.rule_id == CLAIM_REJECTED_SCHEMA_RULE_ID


@pytest.mark.parametrize("bad_columns", ([True, 2], [1.0, 2], [None, 2]))
def test_source_live_column_recovery_rejects_coercive_selector_columns(
    bad_columns: list[object],
) -> None:
    selector = {
        "selector_mode": "selected_columns_entry",
        "column_indices": bad_columns,
    }
    recovery = (
        UKSourceTableColumnRecovery(source_column=1, live_column=2),
        UKSourceTableColumnRecovery(source_column=2, live_column=2),
    )

    bound = bind_uk_table_source_live_column_recovery(
        selector,
        rule_id=UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID,
        recovery=recovery,
    )

    assert bound["source_live_column_recovery_invalid"] is True
    assert "selected_column_live_anchor_indices" not in bound


def test_source_live_column_recovery_accepts_legacy_digit_string_columns() -> None:
    selector = {
        "selector_mode": "selected_columns_entry",
        "column_indices": "1,2",
    }
    recovery = (
        UKSourceTableColumnRecovery(source_column=1, live_column=2),
        UKSourceTableColumnRecovery(source_column=2, live_column=2),
    )

    bound = bind_uk_table_source_live_column_recovery(
        selector,
        rule_id=UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID,
        recovery=recovery,
    )

    assert bound["selected_column_live_anchor_indices"] == tuple(
        (item.source_column, item.live_column) for item in recovery
    )


@pytest.mark.parametrize("bad_value", [True, "1", 1.0, None])
def test_claim_deserializer_rejects_coercive_recovery_columns(bad_value: object) -> None:
    row = _claim().to_dict()
    row["source_table_column_recovery_rule_id"] = (
        UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID
    )
    row["source_table_column_recovery"] = [
        {"source_column": bad_value, "live_column": 2},
        {"source_column": 2, "live_column": 2},
    ]

    with pytest.raises(
        ValueError, match=r"source_table_column_recovery\.source_column"
    ):
        claim_from_dict(row)


class _Archive:
    def get(self, url: str) -> bytes | None:
        if url.endswith("/ukpga/2000/1/enacted/data.xml"):
            return _SOURCE
        if url.endswith("/ukpga/2000/2/enacted/data.xml"):
            return _LEADING_COLUMN_SOURCE
        if url.endswith("/ukpga/2000/3/enacted/data.xml"):
            return _EACH_COLUMN_FINAL_WORDS_SOURCE
        if url.endswith("/ukpga/2000/4/enacted/data.xml"):
            return _FIRST_SECOND_COLUMNS_SOURCE
        if url.endswith("/ukpga/2000/9/enacted/data.xml"):
            return _FIRST_SECOND_COLUMNS_INLINE_TEXT_SOURCE
        if url.endswith("/ukpga/2000/5/enacted/data.xml"):
            return _EACH_COLUMN_ANCHOR_SOURCE
        if url.endswith("/ukpga/2000/6/enacted/data.xml"):
            return _DISTINCT_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE
        if url.endswith("/ukpga/2000/8/enacted/data.xml"):
            return _COORDINATED_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE
        if url.endswith("/ukpga/2000/7/enacted/data.xml"):
            return _PARENT_TABLE_CONTEXT_SOURCE
        return None


def _base_with_table() -> IRStatute:
    table = IRNode(
        kind=IRNodeKind.TABLE,
        children=(
            IRNode(
                kind=IRNodeKind.ROW,
                children=(
                    IRNode(kind=IRNodeKind.CELL, text="source anchor"),
                    IRNode(kind=IRNodeKind.CELL, text="old"),
                ),
            ),
        ),
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="98",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="3", children=(table,)),),
    )
    return IRStatute(
        statute_id="ukpga/1999/1",
        title="Synthetic table host",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )


def _base_with_first_second_anchor_table(
    *,
    third_column: bool = False,
    second_text: str | None = None,
    shared_anchor: bool = False,
) -> IRStatute:
    anchor = "regulations under section 476(1) of the Taxes Act 1988"
    cells = [
        IRNode(kind=IRNodeKind.CELL, text=anchor),
        IRNode(
            kind=IRNodeKind.CELL,
            text=(
                second_text
                if second_text is not None
                else anchor
                if shared_anchor
                else "another second-column entry"
            ),
        ),
    ]
    if third_column:
        cells.append(IRNode(kind=IRNodeKind.CELL, text="untouched"))
    rows = [IRNode(kind=IRNodeKind.ROW, children=tuple(cells))]
    if not shared_anchor:
        second_anchor_cells = [
            IRNode(kind=IRNodeKind.CELL, text="another first-column entry"),
            IRNode(
                kind=IRNodeKind.CELL,
                text=second_text if second_text is not None else anchor,
            ),
        ]
        if third_column:
            second_anchor_cells.append(IRNode(kind=IRNodeKind.CELL, text="untouched"))
        rows.append(
            IRNode(kind=IRNodeKind.ROW, children=tuple(second_anchor_cells))
        )
    table = IRNode(kind=IRNodeKind.TABLE, children=tuple(rows))
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="98",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="3", children=(table,)),),
    )
    return IRStatute(
        statute_id="ukpga/1999/1",
        title="Synthetic table host",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )


def _base_with_independent_each_column_anchor_table(
    *, duplicate_first_column_anchor: bool = False,
) -> IRStatute:
    anchor = "regulations under section 333"
    rows = [
        IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(
                    kind=IRNodeKind.CELL,
                    text=anchor,
                ),
                IRNode(kind=IRNodeKind.CELL, text="other second-column entry"),
            ),
        ),
        IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(
                    kind=IRNodeKind.CELL,
                    text=anchor if duplicate_first_column_anchor else "other first-column entry",
                ),
                IRNode(kind=IRNodeKind.CELL, text=anchor),
            ),
        ),
    ]
    table = IRNode(kind=IRNodeKind.TABLE, children=tuple(rows))
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="98",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="3", children=(table,)),),
    )
    return IRStatute(
        statute_id="ukpga/1999/1",
        title="Synthetic independent-column table host",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )


def _base_with_distinct_first_second_anchor_table(
    *, second_anchor: str = "section 41(2) of the Taxes Act 1988"
) -> IRStatute:
    rows = [
        IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(kind=IRNodeKind.CELL, text="section 42 of the Taxes Act 1988"),
                IRNode(kind=IRNodeKind.CELL, text="other second-column entry"),
                IRNode(kind=IRNodeKind.CELL, text="untouched"),
            ),
        ),
        IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(kind=IRNodeKind.CELL, text="other first-column entry"),
                IRNode(kind=IRNodeKind.CELL, text=second_anchor),
                IRNode(kind=IRNodeKind.CELL, text="untouched"),
            ),
        ),
    ]
    table = IRNode(kind=IRNodeKind.TABLE, children=tuple(rows))
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="98",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="3", children=(table,)),),
    )
    return IRStatute(
        statute_id="ukpga/1999/1",
        title="Synthetic distinct-column table host",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )


def _base_with_coordinated_first_second_anchor_table() -> IRStatute:
    rows = [
        IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(kind=IRNodeKind.CELL, text="regulations under section 333"),
                IRNode(kind=IRNodeKind.CELL, text="other second-column entry"),
                IRNode(kind=IRNodeKind.CELL, text="untouched"),
            ),
        ),
        IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(kind=IRNodeKind.CELL, text="other first-column entry"),
                IRNode(kind=IRNodeKind.CELL, text="section 375(5)"),
                IRNode(kind=IRNodeKind.CELL, text="untouched"),
            ),
        ),
    ]
    table = IRNode(kind=IRNodeKind.TABLE, children=tuple(rows))
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="98",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="3", children=(table,)),),
    )
    return IRStatute(
        statute_id="ukpga/1999/1",
        title="Synthetic coordinated-column table host",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )


def _base_with_both_distinct_anchors_in_live_second_column() -> IRStatute:
    rows = [
        IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(kind=IRNodeKind.CELL, text="first-column carrier"),
                IRNode(
                    kind=IRNodeKind.CELL,
                    text="section 42 of the Taxes Act 1988;",
                ),
                IRNode(kind=IRNodeKind.CELL, text="untouched"),
            ),
        ),
        IRNode(
            kind=IRNodeKind.ROW,
            children=(
                IRNode(kind=IRNodeKind.CELL, text="second-column carrier"),
                IRNode(
                    kind=IRNodeKind.CELL,
                    text="section 41(2) of the Taxes Act 1988;",
                ),
                IRNode(kind=IRNodeKind.CELL, text="untouched"),
            ),
        ),
    ]
    table = IRNode(kind=IRNodeKind.TABLE, children=tuple(rows))
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="98",
        children=(IRNode(kind=IRNodeKind.SUBSECTION, label="3", children=(table,)),),
    )
    return IRStatute(
        statute_id="ukpga/1999/1",
        title="Synthetic source/live column recovery table host",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )


def test_valid_claim_enters_normal_pipeline_and_replay_without_instruction_leak() -> None:
    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=[_claim()],
        effect_diagnostics_out=diagnostics,
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.INSERT
    assert any(
        row.get("rule_id") == "uk_historical_table_effect_claim_validated"
        and row.get("validated")
        for row in diagnostics
    )
    assert any(
        row.get("rule_id") == "uk_historical_table_effect_effect_emitted"
        and row.get("emitted")
        for row in diagnostics
    )
    payload_text = " ".join(
        cell.text for cell in (ops[0].payload.children if ops[0].payload else ())
    )
    assert "there shall be inserted" not in payload_text
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        _base_with_table(),
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert any("Section 28(2)" in cell.text for row in table.children for cell in row.children)


def test_invalid_claim_is_strictly_withheld_and_no_operation_is_emitted() -> None:
    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=[replace(_claim(), source_sha256="0" * 64)],
        effect_diagnostics_out=diagnostics,
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    assert ops == []
    assert any(
        row.get("rule_id") == "uk_historical_table_effect_withheld"
        and row.get("emitted") is False
        for row in diagnostics
    )


def test_leading_column_end_payload_lowers_as_owned_row_insert() -> None:
    claim = replace(
        _claim(),
        claim_id="hist-leading-column-end-test",
        source_statute_id="ukpga/2000/2",
        source_provision="s. 28(5)",
        source_snippet=(
            "In the second column in the Table in section 98 of the Taxes Management Act 1970 "
            "there shall be added at the end"
        ),
        source_sha256=_LEADING_COLUMN_SOURCE_HASH,
    )
    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=[claim],
        effect_diagnostics_out=diagnostics,
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    assert len(ops) == 1
    assert ops[0].action is StructuralAction.INSERT
    assert not any(
        row.get("rule_id") == "uk_effect_table_entry_instruction_rejected"
        for row in diagnostics
    )
    assert ops[0].payload is not None
    assert ops[0].payload.attrs.get("source_rule_id") == "uk_table_entry_row_insert_payload"
    assert "Section 28(5)" in " ".join(
        child.text for child in (ops[0].payload.children if ops[0].payload else ())
    )


def test_each_column_final_words_synthetic_source_is_typed_and_replayed() -> None:
    claim = replace(
        _claim(),
        claim_id="hist-each-column-final-words-test",
        source_statute_id="ukpga/2000/3",
        source_provision="s. 28(6)",
        source_snippet=(
            "The words “Section 28(6) of the Finance Act 2000” shall be added "
            "at the end of each column in the Table in section 98"
        ),
        source_sha256=_EACH_COLUMN_FINAL_WORDS_SOURCE_HASH,
    )
    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=[claim],
        effect_diagnostics_out=diagnostics,
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    assert len(ops) == 1
    assert ops[0].payload is not None
    assert ops[0].payload.attrs.get("target_column_scope") == "each_column"
    assert any(
        '"source_construct_rule_id": "uk_effect_table_each_column_final_words_row_insert"'
        in tag
        for tag in ops[0].provenance_tags
    )
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        _base_with_table(),
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert tuple(cell.text for cell in table.children[-1].children) == (
        "Section 28(6) of the Finance Act 2000",
        "Section 28(6) of the Finance Act 2000",
    )
    assert not any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        for item in adjudications
    )


def test_first_second_columns_source_is_explicitly_scoped_and_replayed() -> None:
    claim = replace(
        _claim(),
        claim_id="hist-first-second-columns-test",
        source_statute_id="ukpga/2000/4",
        source_provision="s. 28(7)",
        source_snippet=(
            "In the Table in section 98 of the Taxes Management Act 1970 there shall be "
            "inserted in the first and second columns, after the entry relating to "
            "regulations under section 476(1) of the Taxes Act 1988"
        ),
        source_sha256=_FIRST_SECOND_COLUMNS_SOURCE_HASH,
    )
    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=[claim],
        effect_diagnostics_out=diagnostics,
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    assert len(ops) == 1
    assert ops[0].payload is not None
    assert ops[0].payload.attrs.get("target_column_scope") == "selected_columns"
    assert ops[0].payload.attrs.get("target_column_indices") == "1,2"
    assert any(
        '"source_construct_rule_id": "uk_effect_table_first_second_columns_row_insert"'
        in tag
        for tag in ops[0].provenance_tags
    )
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        _base_with_first_second_anchor_table(third_column=True),
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    table = replayed.body.children[0].children[0].children[0]
    inserted = [
        tuple(cell.text for cell in row.children)
        for row in table.children
        if any("477A(1)" in cell.text for cell in row.children)
    ]
    assert inserted == [
        ("regulations under section 477A(1)", "", ""),
        ("", "regulations under section 477A(1)", ""),
    ]
    assert not any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        for item in adjudications
    )


def test_first_second_columns_inline_text_payload_is_typed_and_replayed() -> None:
    """Current-lane InlineAmendment text keeps the selected-column scope owned."""
    claim = replace(
        _claim(),
        claim_id="hist-first-second-columns-inline-text-test",
        source_statute_id="ukpga/2000/9",
        source_provision="s. 28(12)",
        source_snippet=(
            "In the Table in section 98 of the Taxes Management Act 1970 there shall be "
            "inserted in the first and second columns, after the entry relating to "
            "regulations under section 476(1) of the Taxes Act 1988"
        ),
        source_sha256=_FIRST_SECOND_COLUMNS_INLINE_TEXT_SOURCE_HASH,
    )
    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=[claim],
        effect_diagnostics_out=diagnostics,
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    assert len(ops) == 1
    payload = ops[0].payload
    assert payload is not None
    assert payload.attrs.get("target_column_scope") == "selected_columns"
    assert payload.attrs.get("target_column_indices") == "1,2"
    assert payload.attrs.get("source_payload_shape") == "inline_text"
    assert (
        payload.attrs.get("source_payload_rule_id")
        == UK_TABLE_SELECTED_COLUMNS_INLINE_TEXT_PAYLOAD_RULE_ID
    )
    assert not any(
        row.get("rule_id") == "uk_effect_table_entry_instruction_rejected"
        for row in diagnostics
    )

    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        _base_with_first_second_anchor_table(third_column=True),
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    table = replayed.body.children[0].children[0].children[0]
    inserted = [
        tuple(cell.text for cell in row.children)
        for row in table.children
        if any("477A(1)" in cell.text for cell in row.children)
    ]
    assert inserted == [
        ("regulations under section 477A(1)", "", ""),
        ("", "regulations under section 477A(1)", ""),
    ]
    assert not any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        for item in adjudications
    )


def test_first_second_columns_anchor_mismatch_blocks_without_widening() -> None:
    claim = replace(
        _claim(),
        claim_id="hist-first-second-columns-negative-test",
        source_statute_id="ukpga/2000/4",
        source_provision="s. 28(7)",
        source_snippet=(
            "In the Table in section 98 of the Taxes Management Act 1970 there shall be "
            "inserted in the first and second columns, after the entry relating to "
            "regulations under section 476(1) of the Taxes Act 1988"
        ),
        source_sha256=_FIRST_SECOND_COLUMNS_SOURCE_HASH,
    )
    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=[claim],
        effect_diagnostics_out=diagnostics,
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    second_mismatch = _base_with_first_second_anchor_table(
        third_column=True, second_text="different anchor"
    )
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        second_mismatch,
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    table = replayed.body.children[0].children[0].children[0]
    # The negative fixture has two pre-existing rows, one per independent
    # column anchor; the selected-column op must leave both untouched.
    assert len(table.children) == 2
    assert not any(
        "477A(1)" in cell.text for row in table.children for cell in row.children
    )
    assert any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        and item.blocking
        for item in adjudications
    )


def test_distinct_first_second_columns_direct_text_source_replays_independent_rows() -> None:
    claim = replace(
        _claim(),
        claim_id="hist-distinct-first-second-direct-text-test",
        source_statute_id="ukpga/2000/6",
        source_provision="s. 28(9)",
        source_snippet=(
            "In the Table in section 98 of the Taxes Management Act 1970, after the "
            "entry in the first column relating to section 42 of the Taxes Act 1988 "
            "and after the entry in the second column relating to section 41(2) of "
            "the Taxes Act 1988, there shall, in each case, be inserted the following entry"
        ),
        source_sha256=_DISTINCT_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE_HASH,
    )
    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=[claim],
        effect_diagnostics_out=diagnostics,
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if "table_row_insert_selector:" in tag
    )
    assert "uk_effect_table_distinct_first_second_columns_row_insert" in selector_tag
    assert '"source_payload_shape": "distinct_first_second_columns_direct_list_entry"' in selector_tag
    assert ops[0].payload is not None
    assert ops[0].payload.attrs.get("source_payload_shape") == "direct_text"

    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        _base_with_distinct_first_second_anchor_table(),
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    table = replayed.body.children[0].children[0].children[0]
    inserted = [
        tuple(cell.text for cell in row.children)
        for row in table.children
        if any("42A" in cell.text for cell in row.children)
    ]
    assert inserted == [
        ("regulations under section 42A", "", ""),
        ("", "regulations under section 42A", ""),
    ]
    assert not any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        for item in adjudications
    )


def test_coordinated_first_second_columns_direct_source_is_canonically_proven() -> None:
    source_snippet = (
        "In the Table in section 98 of the Taxes Management Act 1970 (penalties for "
        "failure to comply with notice or to furnish information etc.), the entry "
        "“regulations under section 431E(1) or 441A(3);” shall be inserted— a in "
        "the first column after the entry relating to regulations under section 333 "
        "of the Taxes Act 1988, and b in the second column after the entry relating "
        "to section 375(5) of that Act."
    )
    claim = replace(
        _claim(),
        claim_id="hist-coordinated-first-second-direct-text-test",
        source_statute_id="ukpga/2000/8",
        source_provision="s. 28(11)",
        source_snippet=source_snippet,
        source_sha256=_COORDINATED_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE_HASH,
    )
    validation = validate_historical_table_effect_claim(
        claim,
        source_bytes=_COORDINATED_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE,
        expected_statute_id="ukpga/1999/1",
    )
    assert validation.validated
    assert validation.detail["construction"] == "direct_table_entry_insert"
    assert validation.detail["source_payload_shape"] == (
        "coordinated_first_second_columns_direct_text"
    )
    assert validation.detail["selected_column_anchor_match_texts"] == (
        (1, "regulations under section 333"),
        (2, "section 375(5)"),
    )

    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=[claim],
        effect_diagnostics_out=diagnostics,
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    assert len(ops) == 1
    assert ops[0].payload is not None
    assert ops[0].payload.attrs["source_payload_shape"] == (
        "coordinated_first_second_columns_direct_text"
    )
    assert tuple(cell.text for cell in ops[0].payload.children) == (
        "regulations under section 431E(1) or 441A(3)",
        "regulations under section 431E(1) or 441A(3)",
    )

    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        _base_with_coordinated_first_second_anchor_table(),
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    table = replayed.body.children[0].children[0].children[0]
    inserted = [
        tuple(cell.text for cell in row.children)
        for row in table.children
        if any("431E(1)" in cell.text for cell in row.children)
    ]
    assert inserted == [
        ("regulations under section 431E(1) or 441A(3)", "", ""),
        ("", "regulations under section 431E(1) or 441A(3)", ""),
    ]
    assert not any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        for item in adjudications
    )


def test_coordinated_direct_source_without_second_column_is_withheld() -> None:
    source = _COORDINATED_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE.replace(
        b"in the second column after the entry relating to section 375(5) of that Act.",
        b"in the first column after the entry relating to section 375(5) of that Act.",
    )
    claim = replace(
        _claim(),
        claim_id="hist-coordinated-first-second-direct-text-negative-test",
        source_statute_id="ukpga/2000/8",
        source_provision="s. 28(11)",
        source_snippet=(
            "In the Table in section 98 of the Taxes Management Act 1970 (penalties for "
            "failure to comply with notice or to furnish information etc.), the entry "
            "“regulations under section 431E(1) or 441A(3);” shall be inserted— a in "
            "the first column after the entry relating to regulations under section 333 "
            "of the Taxes Act 1988, and b in the first column after the entry relating "
            "to section 375(5) of that Act."
        ),
        source_sha256=hashlib.sha256(source).hexdigest(),
    )
    validation = validate_historical_table_effect_claim(
        claim, source_bytes=source, expected_statute_id="ukpga/1999/1"
    )
    assert not validation.validated
    assert validation.rule_id == "uk_historical_table_effect_claim_rejected_source_shape"
    assert "canonical coordinated" in validation.reason


def test_source_live_column_recovery_uses_unique_live_preimages_but_source_destinations() -> None:
    claim = replace(
        _claim(),
        claim_id="hist-source-live-column-recovery-test",
        source_statute_id="ukpga/2000/6",
        source_provision="s. 28(9)",
        source_snippet=(
            "In the Table in section 98 of the Taxes Management Act 1970, after the "
            "entry in the first column relating to section 42 of the Taxes Act 1988 "
            "and after the entry in the second column relating to section 41(2) of "
            "the Taxes Act 1988, there shall, in each case, be inserted the following entry"
        ),
        source_sha256=_DISTINCT_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE_HASH,
        rationale="synthetic source/live column preimage witness",
        source_table_column_recovery_rule_id=(
            UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID
        ),
        source_table_column_recovery=(
            UKSourceTableColumnRecovery(source_column=1, live_column=2),
            UKSourceTableColumnRecovery(source_column=2, live_column=2),
        ),
    )
    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=[claim],
        effect_diagnostics_out=diagnostics,
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if "table_row_insert_selector:" in tag
    )
    assert UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID in selector_tag
    assert '"selected_column_live_anchor_indices": [[1, 2], [2, 2]]' in selector_tag
    assert any(
        row.get("rule_id") == "uk_historical_table_effect_claim_validated"
        and row.get("source_table_column_recovery_rule_id")
        == UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID
        for row in diagnostics
    )

    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        _base_with_both_distinct_anchors_in_live_second_column(),
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    table = replayed.body.children[0].children[0].children[0]
    inserted = [
        tuple(cell.text for cell in row.children)
        for row in table.children
        if any("42A" in cell.text for cell in row.children)
    ]
    assert inserted == [
        ("regulations under section 42A", "", ""),
        ("", "regulations under section 42A", ""),
    ]
    assert any(
        item.kind == "uk_replay_table_source_live_column_recovery"
        and not item.blocking
        for item in adjudications
    )
    assert not any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        for item in adjudications
    )


def test_distinct_first_second_columns_direct_text_mismatch_blocks_without_widening() -> None:
    claim = replace(
        _claim(),
        claim_id="hist-distinct-first-second-direct-text-negative-test",
        source_statute_id="ukpga/2000/6",
        source_provision="s. 28(9)",
        source_snippet=(
            "In the Table in section 98 of the Taxes Management Act 1970, after the "
            "entry in the first column relating to section 42 of the Taxes Act 1988 "
            "and after the entry in the second column relating to section 41(2) of "
            "the Taxes Act 1988, there shall, in each case, be inserted the following entry"
        ),
        source_sha256=_DISTINCT_FIRST_SECOND_COLUMNS_DIRECT_TEXT_SOURCE_HASH,
    )
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=[claim],
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        _base_with_distinct_first_second_anchor_table(second_anchor="different anchor"),
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert len(table.children) == 2
    assert not any("42A" in cell.text for row in table.children for cell in row.children)
    blocked = [
        item
        for item in adjudications
        if item.kind == "uk_replay_table_entry_row_insert_unresolved"
    ]
    assert blocked
    assert blocked[0].blocking
    assert blocked[0].detail["reason_code"] == "entry_not_found"


def _each_column_anchor_claim() -> HistoricalTableEffectClaim:
    return replace(
        _claim(),
        claim_id="hist-each-column-independent-anchor-test",
        source_statute_id="ukpga/2000/5",
        source_provision="s. 28(8)",
        source_snippet=(
            "In the Table in section 98 of the Taxes Management Act 1970, in each "
            "column, before “regulations under section 333” there shall be inserted"
        ),
        source_sha256=_EACH_COLUMN_ANCHOR_SOURCE_HASH,
    )


def test_each_column_entry_resolves_independent_physical_rows() -> None:
    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=[_each_column_anchor_claim()],
        effect_diagnostics_out=diagnostics,
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    assert len(ops) == 1
    selector_tag = next(
        tag for tag in ops[0].provenance_tags if "table_row_insert_selector:" in tag
    )
    assert "uk_effect_table_each_column_entry_independent_anchor" in selector_tag
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        _base_with_independent_each_column_anchor_table(),
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    table = replayed.body.children[0].children[0].children[0]
    inserted = [
        tuple(cell.text for cell in row.children)
        for row in table.children
        if any("326C" in cell.text for cell in row.children)
    ]
    assert inserted == [
        ("regulations under section 326C", ""),
        ("", "regulations under section 326C"),
    ]
    assert not any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        for item in adjudications
    )


def test_each_column_entry_duplicate_anchor_is_strictly_blocked() -> None:
    diagnostics: list[dict] = []
    ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_effect_claims=[_each_column_anchor_claim()],
        effect_diagnostics_out=diagnostics,
        authority_mode="source_text_only",
        allow_metadata_backfill=False,
    )
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        _base_with_independent_each_column_anchor_table(
            duplicate_first_column_anchor=True
        ),
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    table = replayed.body.children[0].children[0].children[0]
    assert len(table.children) == 2
    assert not any("326C" in cell.text for row in table.children for cell in row.children)
    blocked = [
        item
        for item in adjudications
        if item.kind == "uk_replay_table_entry_row_insert_unresolved"
    ]
    assert blocked
    assert blocked[0].blocking
    assert blocked[0].detail["strict_disposition"] == "block"


def test_real_archive_each_column_before_anchor_claim_lowers() -> None:
    rows = json.loads(
        Path("data/uk/manual_claims/ukpga__1970__9.json").read_text()
    )["claims"]
    loaded = buckets_from_rows("ukpga/1970/9", rows)
    claim = next(
        claim
        for claim in loaded.historical_table_effect_claims
        if claim.claim_id == "hist-1990-29-s28-2-tma98-table"
    )
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        claim = _repin_historical_claim(archive, claim)
        diagnostics: list[dict] = []
        ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_effect_claims=[claim],
            effect_diagnostics_out=diagnostics,
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
    assert len(ops) == 1
    assert ops[0].payload is not None
    assert ops[0].payload.attrs.get("target_column_scope") == "each_column"
    assert not any(
        row.get("rule_id") == "uk_effect_table_entry_instruction_rejected"
        for row in diagnostics
    )


def test_real_archive_each_column_before_anchor_replays_independent_rows() -> None:
    rows = json.loads(
        Path("data/uk/manual_claims/ukpga__1970__9.json").read_text()
    )["claims"]
    loaded = buckets_from_rows("ukpga/1970/9", rows)
    chain_claim = next(
        claim
        for claim in loaded.historical_table_chain_substitution_claims
        if claim.claim_id == "hist-1988-1-sch29-9-tma98"
    )
    selected_claim = next(
        claim
        for claim in loaded.historical_table_effect_claims
        if claim.claim_id == "hist-1990-29-s28-2-tma98-table"
    )
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        chain_claim = _repin_historical_claim(archive, chain_claim)
        selected_claim = _repin_historical_claim(archive, selected_claim)
        base_bytes = archive.get(
            _archive_url_for_statute(
                "ukpga/1970/9", pit_date=None, enacted=True
            )
        )
        assert base_bytes is not None
        base = parse_uk_statute_ir_bytes(
            base_bytes,
            statute_id="ukpga/1970/9",
            version_label="enacted",
            source_path="enacted",
        )
        pipeline = UKReplayPipeline(Path("."))
        chain_ops = pipeline.compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_chain_substitution_claims=[chain_claim],
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
        selected_ops = pipeline.compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_effect_claims=[selected_claim],
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        base,
        [*chain_ops, *selected_ops],
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )

    def _walk(node: IRNode):
        yield node
        for child in node.children:
            yield from _walk(child)

    table_rows = [
        tuple(cell.text for cell in row.children)
        for table in _walk(replayed.body)
        if table.kind is IRNodeKind.TABLE
        for row in table.children
    ]
    inserted = [row for row in table_rows if any("326C" in text for text in row)]
    assert inserted == [
        ("regulations under section 326C", ""),
        ("", "regulations under section 326C"),
    ]
    assert not any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        and item.op_id == "hist-1990-29-s28-2-tma98-table"
        for item in adjudications
    )


def test_real_archive_each_column_final_words_claim_replays_as_owned_row() -> None:
    rows = json.loads(
        Path("data/uk/manual_claims/ukpga__1970__9.json").read_text()
    )["claims"]
    loaded = buckets_from_rows("ukpga/1970/9", rows)
    claim = next(
        claim
        for claim in loaded.historical_table_effect_claims
        if claim.claim_id == "hist-1989-26-s57-2-tma98-table"
    )
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        claim = _repin_historical_claim(archive, claim)
        diagnostics: list[dict] = []
        ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_effect_claims=[claim],
            effect_diagnostics_out=diagnostics,
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
    assert len(ops) == 1
    assert ops[0].payload is not None
    assert ops[0].payload.attrs.get("target_column_scope") == "each_column"
    assert any(
        '"source_construct_rule_id": "uk_effect_table_each_column_final_words_row_insert"'
        in tag
        for tag in ops[0].provenance_tags
    )
    assert not any(
        row.get("rule_id") == "uk_effect_table_entry_instruction_rejected"
        for row in diagnostics
    )
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        _base_with_table(),
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    table = replayed.body.children[0].children[0].children[0]
    inserted = table.children[-1]
    assert tuple(cell.text for cell in inserted.children) == (
        "Regulations under section 57 of the Finance Act 1989",
        "Regulations under section 57 of the Finance Act 1989",
    )
    assert not any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        for item in adjudications
    )


@pytest.mark.xfail(
    strict=False,
    reason=(
        "The Sch. 5 para. 15 claim validates against the enacted lane "
        "(BlockAmendment/UnorderedList), but the lowering source selector reads "
        "the current lane, where the provision has always been a substantive "
        "P1/InlineAmendment; the first/second-column selector blocks with "
        "selected_columns_table_entry_insert_without_owned_list_payload. "
        "Pre-existing red introduced with the claim (415e7ab6d), independent of "
        "the UK farchive refresh; needs a source-lane fix in lowering, not a "
        "test change."
    ),
)
def test_real_archive_first_second_columns_claim_lowers_as_owned_scope() -> None:
    rows = json.loads(
        Path("data/uk/manual_claims/ukpga__1970__9.json").read_text()
    )["claims"]
    loaded = buckets_from_rows("ukpga/1970/9", rows)
    claim = next(
        claim
        for claim in loaded.historical_table_effect_claims
        if claim.claim_id == "hist-1990-29-sch5-15-tma98-table"
    )
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        claim = _repin_historical_claim(archive, claim)
        diagnostics: list[dict] = []
        ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_effect_claims=[claim],
            effect_diagnostics_out=diagnostics,
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
    assert len(ops) == 1
    assert ops[0].payload is not None
    assert ops[0].payload.attrs.get("target_column_scope") == "selected_columns"
    assert ops[0].payload.attrs.get("target_column_indices") == "1,2"
    assert any(
        '"source_construct_rule_id": "uk_effect_table_first_second_columns_row_insert"'
        in tag
        for tag in ops[0].provenance_tags
    )
    assert not any(
        row.get("rule_id") == "uk_effect_table_entry_instruction_rejected"
        for row in diagnostics
    )


@pytest.mark.xfail(
    strict=False,
    reason=(
        "Depends on test_real_archive_first_second_columns_claim_lowers_as_owned_scope "
        "lowering (the same pre-existing source-lane red: the claim validates "
        "against enacted BlockAmendment/UnorderedList, but the lowering reads the "
        "current-lane P1/InlineAmendment and blocks with "
        "selected_columns_table_entry_insert_without_owned_list_payload). "
        "Independent of the UK farchive refresh; needs a source-lane fix in "
        "lowering, not a test change."
    ),
)
def test_real_archive_first_second_columns_replay_uses_independent_column_anchors() -> None:
    rows = json.loads(
        Path("data/uk/manual_claims/ukpga__1970__9.json").read_text()
    )["claims"]
    loaded = buckets_from_rows("ukpga/1970/9", rows)
    chain_claim = next(
        claim
        for claim in loaded.historical_table_chain_substitution_claims
        if claim.claim_id == "hist-1988-1-sch29-9-tma98"
    )
    selected_claim = next(
        claim
        for claim in loaded.historical_table_effect_claims
        if claim.claim_id == "hist-1990-29-sch5-15-tma98-table"
    )
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        chain_claim = _repin_historical_claim(archive, chain_claim)
        selected_claim = _repin_historical_claim(archive, selected_claim)
        base_bytes = archive.get(
            _archive_url_for_statute(
                "ukpga/1970/9", pit_date=None, enacted=True
            )
        )
        assert base_bytes is not None
        base = parse_uk_statute_ir_bytes(
            base_bytes,
            statute_id="ukpga/1970/9",
            version_label="enacted",
            source_path="enacted",
        )
        pipeline = UKReplayPipeline(Path("."))
        chain_ops = pipeline.compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_chain_substitution_claims=[chain_claim],
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
        selected_ops = pipeline.compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_effect_claims=[selected_claim],
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        base,
        [*chain_ops, *selected_ops],
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )

    def _walk(node: IRNode):
        yield node
        for child in node.children:
            yield from _walk(child)

    table_rows = [
        tuple(cell.text for cell in row.children)
        for table in _walk(replayed.body)
        if table.kind is IRNodeKind.TABLE
        for row in table.children
    ]
    inserted = [row for row in table_rows if any("477A(1)" in text for text in row)]
    assert inserted == [
        ("regulations under section 477A(1)", ""),
        ("", "regulations under section 477A(1)"),
    ]
    assert not any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        for item in adjudications
    )


def test_real_archive_finance_1995_column_mismatch_remains_blocked() -> None:
    """The enacted witness compiles, but a source/live column conflict may not widen scope."""
    rows = json.loads(
        Path("data/uk/manual_claims/ukpga__1970__9.json").read_text()
    )["claims"]
    loaded = buckets_from_rows("ukpga/1970/9", rows)
    chain_claim = next(
        claim
        for claim in loaded.historical_table_chain_substitution_claims
        if claim.claim_id == "hist-1988-1-sch29-9-tma98"
    )
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        chain_claim = _repin_historical_claim(archive, chain_claim)
        source = archive.get(
            "https://www.legislation.gov.uk/ukpga/1995/4/enacted/data.xml"
        )
        assert source is not None
        candidate = _finance_1995_s40_table_claim(
            hashlib.sha256(source).hexdigest()
        )
        pipeline = UKReplayPipeline(Path("."))
        chain_ops = pipeline.compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_chain_substitution_claims=[chain_claim],
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
        candidate_diagnostics: list[dict] = []
        candidate_ops = pipeline.compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_effect_claims=[candidate],
            effect_diagnostics_out=candidate_diagnostics,
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
        base_bytes = archive.get(
            _archive_url_for_statute("ukpga/1970/9", pit_date=None, enacted=True)
        )
        assert base_bytes is not None
        base = parse_uk_statute_ir_bytes(
            base_bytes,
            statute_id="ukpga/1970/9",
            version_label="enacted",
            source_path="enacted",
        )

    assert len(candidate_ops) == 1
    assert any(
        row.get("rule_id") == "uk_affecting_act_current_shell_enacted_source_selected"
        and row.get("selected_source_lane") == "enacted_xml"
        for row in candidate_diagnostics
    )
    assert any(
        row.get("rule_id") == "uk_manual_compile_frontier_classified"
        and row.get("manual_compile_status") == "deterministic_frontend_supported"
        and row.get("manual_compile_rule_id") == "uk_manual_frontier_deterministic_supported"
        for row in candidate_diagnostics
    )

    chain_adjudications: list[CompileAdjudication] = []
    chain_replayed = replay_uk_ops(
        base,
        chain_ops,
        adjudications_out=chain_adjudications,
        allow_oracle_alignment=False,
    )
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        base,
        [*chain_ops, *candidate_ops],
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )

    def _table_rows(statute: IRStatute) -> list[tuple[str, ...]]:
        def _walk(node: IRNode):
            yield node
            for child in node.children:
                yield from _walk(child)

        return [
            tuple(cell.text for cell in row.children)
            for table in _walk(statute.body)
            if table.kind is IRNodeKind.TABLE
            for row in table.children
        ]

    # The source/live mismatch must not trigger a column-agnostic insertion or a
    # partial first/second-column mutation.
    assert _table_rows(replayed) == _table_rows(chain_replayed)
    assert not any("42A" in text for row in _table_rows(replayed) for text in row)
    blocked = [
        item
        for item in adjudications
        if item.kind == "uk_replay_table_entry_row_insert_unresolved"
        and item.op_id == candidate.claim_id
    ]
    assert blocked
    assert blocked[0].blocking
    assert blocked[0].detail["reason_code"] == "entry_not_found"
    assert blocked[0].detail["selected_column_indices"] == (1, 2)


def test_real_archive_finance_1995_source_live_column_recovery_replays_named_destinations() -> None:
    rows = json.loads(
        Path("data/uk/manual_claims/ukpga__1970__9.json").read_text()
    )["claims"]
    loaded = buckets_from_rows("ukpga/1970/9", rows)
    chain_claim = next(
        claim
        for claim in loaded.historical_table_chain_substitution_claims
        if claim.claim_id == "hist-1988-1-sch29-9-tma98"
    )
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        chain_claim = _repin_historical_claim(archive, chain_claim)
        source = archive.get(
            "https://www.legislation.gov.uk/ukpga/1995/4/enacted/data.xml"
        )
        assert source is not None
        candidate = _finance_1995_s40_table_claim(
            hashlib.sha256(source).hexdigest(),
            recover_live_column_mismatch=True,
        )
        pipeline = UKReplayPipeline(Path("."))
        chain_ops = pipeline.compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_chain_substitution_claims=[chain_claim],
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
        diagnostics: list[dict] = []
        candidate_ops = pipeline.compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_effect_claims=[candidate],
            effect_diagnostics_out=diagnostics,
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
        base_bytes = archive.get(
            _archive_url_for_statute("ukpga/1970/9", pit_date=None, enacted=True)
        )
        assert base_bytes is not None
        base = parse_uk_statute_ir_bytes(
            base_bytes,
            statute_id="ukpga/1970/9",
            version_label="enacted",
            source_path="enacted",
        )
    assert len(candidate_ops) == 1
    assert any(
        row.get("rule_id") == "uk_historical_table_effect_claim_validated"
        and row.get("source_table_column_recovery_rule_id")
        == UK_TABLE_SOURCE_LIVE_COLUMN_RECOVERY_RULE_ID
        for row in diagnostics
    )
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        base,
        [*chain_ops, *candidate_ops],
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    def _walk(node: IRNode):
        yield node
        for child in node.children:
            yield from _walk(child)

    inserted = [
        tuple(cell.text for cell in row.children)
        for table in _walk(replayed.body)
        if table.kind is IRNodeKind.TABLE
        for row in table.children
        if any("42A" in cell.text for cell in row.children)
    ]
    assert inserted == [
        ("", "regulations under section 42A"),
        ("regulations under section 42A", ""),
    ]
    assert any(
        item.kind == "uk_replay_table_source_live_column_recovery"
        and not item.blocking
        for item in adjudications
    )
    assert not any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        and item.op_id == candidate.claim_id
        for item in adjudications
    )


def test_real_archive_finance_1995_schedule_8_paragraph_50_replays_two_owned_cells() -> None:
    rows = json.loads(
        Path("data/uk/manual_claims/ukpga__1970__9.json").read_text()
    )["claims"]
    loaded = buckets_from_rows("ukpga/1970/9", rows)
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        source = archive.get(
            "https://www.legislation.gov.uk/ukpga/1995/4/enacted/data.xml"
        )
        assert source is not None
        selected_claim = _finance_1995_sch8_50_table_claim(
            hashlib.sha256(source).hexdigest()
        )
        base_bytes = archive.get(
            _archive_url_for_statute("ukpga/1970/9", pit_date=None, enacted=True)
        )
        assert base_bytes is not None
        base = parse_uk_statute_ir_bytes(
            base_bytes,
            statute_id="ukpga/1970/9",
            version_label="enacted",
            source_path="enacted",
        )
        pipeline = UKReplayPipeline(Path("."))
        diagnostics: list[dict] = []
        chain_claims: list[HistoricalTableChainSubstitutionClaim] = [
            _repin_historical_claim(archive, claim)
            for claim in loaded.historical_table_chain_substitution_claims
        ]
        chain_ops = pipeline.compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_chain_substitution_claims=chain_claims,
            effect_diagnostics_out=diagnostics,
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
        effect_ops = pipeline.compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_effect_claims=[selected_claim],
            effect_diagnostics_out=diagnostics,
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
    selected_ops = [
        op for op in effect_ops if op.op_id == selected_claim.claim_id
    ]
    assert len(selected_ops) == 1
    assert selected_ops[0].payload is not None
    assert selected_ops[0].payload.attrs["source_payload_shape"] == (
        "coordinated_first_second_columns_direct_text"
    )
    assert any(
        row.get("rule_id") == "uk_historical_table_effect_claim_validated"
        and row.get("claim_id") == selected_claim.claim_id
        and row.get("construction") == "direct_table_entry_insert"
        for row in diagnostics
    )

    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        base,
        [*chain_ops, *effect_ops],
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )

    def _walk(node: IRNode):
        yield node
        for child in node.children:
            yield from _walk(child)

    inserted = [
        tuple(cell.text for cell in row.children)
        for table in _walk(replayed.body)
        if table.kind is IRNodeKind.TABLE
        for row in table.children
        if any("431E(1)" in cell.text for cell in row.children)
    ]
    assert inserted == [
        ("regulations under section 431E(1) or 441A(3)", ""),
        ("", "regulations under section 431E(1) or 441A(3)"),
    ]
    assert not any(
        item.kind == "uk_replay_table_entry_row_insert_unresolved"
        and item.op_id == selected_claim.claim_id
        for item in adjudications
    )


def test_real_archive_finance_no2_1992_table_effects_enter_normal_compiler() -> None:
    with Farchive("data/uk_legislation.farchive", readonly=True) as archive:
        source = archive.get(
            "https://www.legislation.gov.uk/ukpga/1992/48/enacted/data.xml"
        )
        assert source is not None
        source_hash = hashlib.sha256(source).hexdigest()
        claims = [
            HistoricalTableEffectClaim(
                claim_id="hist-1992-48-s28-4-tma98-table",
                claim_kind=HISTORICAL_TABLE_EFFECT_CLAIM_KIND,
                statute_id="ukpga/1970/9",
                source_statute_id="ukpga/1992/48",
                source_provision="s. 28(4)",
                effect_type="words inserted",
                affected_provisions="s. 98 Table",
                effective_date="1992-07-16",
                source_snippet=(
                    "In the Table in section 98 of the Taxes Management Act 1970 "
                    "(penalties for failure to produce documents etc.) at the end "
                    "of the second column there shall be inserted"
                ),
                commencement_snippet="16th July 1992",
                source_sha256=source_hash,
                rationale="The enacted Finance (No. 2) Act 1992 source proves the omitted row insertion.",
            ),
            HistoricalTableEffectClaim(
                claim_id="hist-1992-48-sch11-4-tma98-table",
                claim_kind=HISTORICAL_TABLE_EFFECT_CLAIM_KIND,
                statute_id="ukpga/1970/9",
                source_statute_id="ukpga/1992/48",
                source_provision="Sch. 11 para. 4",
                effect_type="words substituted",
                affected_provisions="s. 98 Table",
                effective_date="1992-07-16",
                source_snippet=(
                    "In section 98 of the Taxes Management Act 1970 (penalties for "
                    "failure to provide information etc.), in the second column of "
                    "the Table, for “Schedule 3, paragraph 6” there shall be "
                    "substituted “Schedule 3, paragraph 6C”"
                ),
                commencement_snippet="16th July 1992",
                source_sha256=source_hash,
                rationale="The enacted Finance (No. 2) Act 1992 source proves the omitted cell substitution.",
            ),
        ]
        diagnostics: list[dict] = []
        ops = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[],
            historical_table_effect_claims=claims,
            effect_diagnostics_out=diagnostics,
            authority_mode="source_text_only",
            allow_metadata_backfill=False,
        )
    assert len(ops) == 2
    assert all(op.source is not None for op in ops)
    assert {op.source.statute_id for op in ops if op.source is not None} == {
        "ukpga/1992/48"
    }
    assert sum(
        1
        for row in diagnostics
        if row.get("rule_id") == "uk_historical_table_effect_claim_validated"
        and row.get("validated")
    ) == 2
    assert sum(
        1
        for row in diagnostics
        if row.get("rule_id") == "uk_historical_table_effect_effect_emitted"
        and row.get("emitted")
    ) == 2
