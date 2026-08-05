"""Tests for the source-pinned historical table substitution seam."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.historical_table_chain_claim import (
    HISTORICAL_TABLE_CHAIN_SUBSTITUTION_CLAIM_KIND,
    HistoricalTableChainSubstitutionClaim,
    claim_from_dict,
    validate_historical_table_chain_substitution_claim,
)
from lawvm.uk_legislation.manual_claim_store import (
    BUCKET_HISTORICAL_TABLE_CHAIN_SUBSTITUTION,
    buckets_from_rows,
)
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline
from lawvm.uk_legislation.replay_executor import replay_uk_ops


_SOURCE = b"""<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"
    DocumentURI="http://www.legislation.gov.uk/ukpga/2000/1/enacted"
    IdURI="http://www.legislation.gov.uk/id/ukpga/2000/1">
  <DateText>[2nd February 2000]</DateText>
  <Body>
    <Schedule id="schedule-29">
      <P1 id="schedule-29-paragraph-9">
        <Pnumber>9</Pnumber>
        <P1para>
          <Text>The following Table shall be substituted for the Table in section 98</Text>
          <BlockAmendment>
            <Tabular>
              <Title>TABLE</Title>
              <table>
                <thead><tr><th>First column</th><th>Second column</th></tr></thead>
                <tbody><tr><td>section 234</td><td>section 234</td></tr></tbody>
                <tfoot><tr><td>tail</td><td>tail</td></tr></tfoot>
              </table>
            </Tabular>
          </BlockAmendment>
        </P1para>
      </P1>
    </Schedule>
    <P1 id="section-844">
      <Pnumber>844</Pnumber>
      <P1para>
        <P2><Pnumber>1</Pnumber><P2para>
          <Text>Schedule 29, which makes amendments to other enactments consequential on the passing of this Act, shall have effect.</Text>
        </P2para></P2>
      </P1para>
    </P1>
  </Body>
</Legislation>"""
_SOURCE_HASH = hashlib.sha256(_SOURCE).hexdigest()


def _claim(**overrides: str) -> HistoricalTableChainSubstitutionClaim:
    values = {
        "claim_id": "hist-table-test",
        "claim_kind": HISTORICAL_TABLE_CHAIN_SUBSTITUTION_CLAIM_KIND,
        "statute_id": "ukpga/1999/1",
        "source_statute_id": "ukpga/2000/1",
        "source_provision": "Sch. 29 para. 9",
        "effect_type": "substituted",
        "affected_provisions": "s. 98 Table",
        "effective_date": "2000-02-02",
        "source_snippet": (
            "The following Table shall be substituted for the Table in section 98"
        ),
        "commencement_snippet": "2nd February 2000",
        "source_sha256": _SOURCE_HASH,
        "commencement_source_statute_id": "ukpga/2000/1",
        "commencement_source_provision": "s. 844(1)",
        "commencement_source_snippet": (
            "Schedule 29, which makes amendments to other enactments consequential "
            "on the passing of this Act, shall have effect."
        ),
        "commencement_source_sha256": _SOURCE_HASH,
        "rationale": "synthetic source witness",
    }
    values.update(overrides)
    return HistoricalTableChainSubstitutionClaim(**values)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("source_provision", 9),
        ("effective_date", True),
        ("source_snippet", ["The following Table shall be substituted"]),
        ("source_sha256", None),
    ],
)
def test_claim_from_dict_rejects_coercive_scalar_carriers(
    field_name: str, value: object
) -> None:
    row = _claim().to_dict()
    row[field_name] = value

    with pytest.raises(ValueError, match=field_name):
        claim_from_dict(row)


def test_table_claim_requires_exact_hash_shape_and_commencement_witness() -> None:
    valid = validate_historical_table_chain_substitution_claim(
        _claim(), source_bytes=_SOURCE, commencement_source_bytes=_SOURCE
    )
    assert valid.validated
    assert valid.detail["table_target_section"] == "98"
    assert valid.detail["tbody_rows"] == 1

    bad_hash = validate_historical_table_chain_substitution_claim(
        _claim(source_sha256="0" * 64),
        source_bytes=_SOURCE,
        commencement_source_bytes=_SOURCE,
    )
    assert not bad_hash.validated
    assert bad_hash.rule_id.endswith("source_hash")

    bad_target = validate_historical_table_chain_substitution_claim(
        _claim(affected_provisions="s. 99 Table"),
        source_bytes=_SOURCE,
        commencement_source_bytes=_SOURCE,
    )
    assert not bad_target.validated
    assert bad_target.rule_id.endswith("source_shape")

    missing_commencement = validate_historical_table_chain_substitution_claim(
        _claim(commencement_source_snippet="not the named witness"),
        source_bytes=_SOURCE,
        commencement_source_bytes=_SOURCE,
    )
    assert not missing_commencement.validated
    assert missing_commencement.rule_id.endswith("commencement_source")


def test_loader_routes_table_claim_to_its_own_bucket() -> None:
    loaded = buckets_from_rows("ukpga/1999/1", [_claim().to_dict()])
    assert loaded.total_claims() == 1
    assert len(loaded.historical_table_chain_substitution_claims) == 1
    assert (
        loaded.compile_kwargs()[BUCKET_HISTORICAL_TABLE_CHAIN_SUBSTITUTION]
        is loaded.historical_table_chain_substitution_claims
    )


class _Archive:
    def get(self, url: str) -> bytes | None:
        if url.endswith("/ukpga/2000/1/enacted/data.xml"):
            return _SOURCE
        return None


def test_valid_table_claim_enters_normal_effect_compiler() -> None:
    diagnostics: list[dict] = []
    pipeline = UKReplayPipeline(Path("."))
    ops = pipeline.compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_chain_substitution_claims=[_claim()],
        effect_diagnostics_out=diagnostics,
    )
    assert any(op.action is StructuralAction.REPLACE for op in ops)
    assert any(
        op.target.path == (("section", "98"), ("subsection", "table"))
        and op.payload is not None
        and op.payload.kind is IRNodeKind.TABLE
        for op in ops
    )
    rules = {str(row.get("rule_id")) for row in diagnostics}
    assert "uk_historical_table_chain_substitution_claim_validated" in rules
    assert "uk_historical_table_chain_substitution_effect_emitted" in rules


def test_invalid_table_claim_is_withheld() -> None:
    diagnostics: list[dict] = []
    pipeline = UKReplayPipeline(Path("."))
    ops = pipeline.compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_chain_substitution_claims=[_claim(source_sha256="0" * 64)],
        effect_diagnostics_out=diagnostics,
    )
    assert ops == []
    assert any(
        row.get("rule_id")
        == "uk_historical_table_chain_substitution_claim_rejected_source_hash"
        for row in diagnostics
    )
    assert not any(
        row.get("rule_id") == "uk_historical_table_chain_substitution_effect_emitted"
        for row in diagnostics
    )


def _base_with_tables(table_count: int = 1) -> IRStatute:
    table_nodes = tuple(
        IRNode(
            kind=IRNodeKind.TABLE,
            children=(
                IRNode(
                    kind=IRNodeKind.ROW,
                    children=(IRNode(kind=IRNodeKind.CELL, text=f"old-{index}"),),
                ),
            ),
        )
        for index in range(table_count)
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="98",
        children=(
            IRNode(
                kind=IRNodeKind.SUBSECTION,
                label="3",
                children=table_nodes,
            ),
        ),
    )
    return IRStatute(
        statute_id="ukpga/1999/1",
        title="Synthetic table host",
        body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )


def test_replay_replaces_physical_descendant_without_pseudo_subsection_insert() -> None:
    pipeline = UKReplayPipeline(Path("."))
    ops = pipeline.compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_chain_substitution_claims=[_claim()],
    )
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        _base_with_tables(),
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    section = replayed.body.children[0]
    assert [child.label for child in section.children] == ["3"]
    assert section.children[0].children[0].kind is IRNodeKind.TABLE
    replaced_table = section.children[0].children[0]
    assert len(replaced_table.children) == 3
    assert any(
        cell.text == "section 234"
        for row in replaced_table.children
        for cell in row.children
    )
    rules = {str(getattr(row, "kind", "")) for row in adjudications}
    assert "uk_replay_historical_table_chain_substitution_applied" in rules
    assert "uk_replay_historical_table_chain_substitution_unresolved" not in rules
    assert "uk_replay_mutation_boundary_per_op_violation_observed" not in rules


def test_replay_withholds_historical_table_claim_when_physical_table_is_ambiguous() -> None:
    pipeline = UKReplayPipeline(Path("."))
    ops = pipeline.compile_ops_for_statute(
        "ukpga/1999/1",
        archive=_Archive(),
        preloaded_effects=[],
        historical_table_chain_substitution_claims=[_claim()],
    )
    adjudications: list[CompileAdjudication] = []
    replayed = replay_uk_ops(
        _base_with_tables(table_count=2),
        ops,
        adjudications_out=adjudications,
        allow_oracle_alignment=False,
    )
    section = replayed.body.children[0]
    assert len(section.children[0].children) == 2
    rules = {str(getattr(row, "kind", "")) for row in adjudications}
    assert "uk_replay_historical_table_chain_substitution_unresolved" in rules
