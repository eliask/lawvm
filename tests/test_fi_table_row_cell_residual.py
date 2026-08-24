import pytest
from typing import Any, cast

from lawvm.core.table_model import RowKey, TableBody, TableCell, TableRow
from lawvm.finland.fi_fi_attribution import (
    FI_TABLE_ROW_CELL_MATCH_RULE_ID,
    FiFiCause,
    FiFiEvidenceReason,
    FiFiReplayEvidence,
    FiFiStateCoordinate,
    FiFiTableRowCellMatchProof,
    _counterpart_entry_digests,
    attribute_fi_fi_comparisons,
)
from lawvm.semantic.diff import semantic_diff, semantic_diff_events
from lawvm.semantic.model import SemanticStructureFacet, SemanticStructureNode
from lawvm.finland.structural_section_comparison import StructuralSectionComparison

def _comparison(
    left: SemanticStructureNode,
    right: SemanticStructureNode,
) -> StructuralSectionComparison:
    diff = semantic_diff(left, right)
    return StructuralSectionComparison(
        key="section:2",
        replay=left,
        oracle=right,
        events=semantic_diff_events(left, right),
        diff_kind=diff.kind,
        diff_summary=diff.summary,
        support={},
    )


def _table_fixture(*, changed: bool = False) -> tuple[
    SemanticStructureNode, SemanticStructureNode
]:
    rows = tuple(
        TableRow(
            row_key=RowKey(basis="named_anchor", value=label, strength="medium"),
            cells=(
                TableCell(column_key="name", text=label),
                TableCell(column_key="value", text=value),
            ),
            source_basis="xml_table",
        )
        for label, value in (("A", "1"), ("B", "2"))
    )
    left = SemanticStructureNode(
        kind="section",
        label="2",
        children=(
            SemanticStructureNode(
                kind="subsection",
                label="1",
                facets=(
                    SemanticStructureFacet(
                        kind="wording",
                        text="Taulukko",
                        tables=(TableBody(table_id="table_0", rows=rows),),
                    ),
                ),
            ),
        ),
    )
    values = ("A 1", "B 3" if changed else "B 2")
    right = SemanticStructureNode(
        kind="section",
        label="2",
        children=(
            SemanticStructureNode(
                kind="subsection",
                label="1",
                text="Taulukko",
                children=tuple(
                    SemanticStructureNode(kind="item", label=str(index), text=value)
                    for index, value in enumerate(values, start=1)
                ),
            ),
        ),
    )
    return left, right


def _coordinate() -> FiFiStateCoordinate:
    return FiFiStateCoordinate(
        mode="official_consolidation",
        selector_mode="bench_comparable",
    )


def test_table_content_mismatch_has_bounded_row_cell_residual() -> None:
    left, right = _table_fixture(changed=True)
    statute, events = attribute_fi_fi_comparisons(
        "synthetic/table-row-cell",
        {"section:2": _comparison(left, right)},
        coordinate=_coordinate(),
    )

    witness = statute.table_projection_witnesses[0]
    residual = witness.row_cell_residual
    assert residual is not None
    assert residual.mismatch_kind == "row_content"
    assert len(residual.unmatched_table_rows) == 1
    assert len(residual.unmatched_counterpart_rows) == 1
    assert residual.unmatched_table_cells
    assert "table_row_or_cell_match" in residual.missing_proofs
    assert "typed_table_selector" in residual.missing_proofs
    assert residual.to_dict()["replay_authorized"] is False
    assert any(
        event.evidence_reason is FiFiEvidenceReason.TABLE_ROW_CELL_UNPROVED
        for event in events
    )
    assert all(event.cause is not FiFiCause.REPLAY_BUG for event in events)


def test_exact_table_row_cell_match_proof_is_joined_without_replay_authority() -> None:
    left, right = _table_fixture()
    initial, _events = attribute_fi_fi_comparisons(
        "synthetic/table-row-cell-proof",
        {"section:2": _comparison(left, right)},
        coordinate=_coordinate(),
    )
    witness = initial.table_projection_witnesses[0]
    proof = FiFiTableRowCellMatchProof(
        rule_id=FI_TABLE_ROW_CELL_MATCH_RULE_ID,
        table_witness_id=witness.witness_id,
        row_selector_keys=witness.row_selector_keys,
        cell_selector_keys=witness.cell_selector_keys,
        table_row_digests=witness.row_entry_digests,
        counterpart_row_digests=witness.counterpart_entry_digests,
        source_manifestation_id="sha256:table-source",
        source_anchor_present=True,
    )
    evidence = FiFiReplayEvidence(table_row_cell_match_proofs=(proof,))
    statute, _events = attribute_fi_fi_comparisons(
        "synthetic/table-row-cell-proof",
        {"section:2": _comparison(left, right)},
        coordinate=_coordinate(),
        replay_evidence=evidence,
    )
    attached = statute.table_projection_witnesses[0]
    assert attached.row_cell_proof_ids == (proof.proof_id,)
    assert attached.row_cell_residual is None
    evidence_data = evidence.to_dict()
    proofs = cast(list[dict[str, Any]], evidence_data["table_row_cell_match_proofs"])
    assert proofs[0]["replay_authorized"] is False


def test_table_row_cell_match_proof_rejects_unequal_digest_sequences() -> None:
    with pytest.raises(ValueError, match="equal row digests"):
        FiFiTableRowCellMatchProof(
            rule_id=FI_TABLE_ROW_CELL_MATCH_RULE_ID,
            table_witness_id="fi-fi-table:witness",
            row_selector_keys=("A",),
            cell_selector_keys=("value",),
            table_row_digests=(("A", "a" * 64),),
            counterpart_row_digests=(("item:1", "b" * 64),),
            source_manifestation_id="sha256:table-source",
            source_anchor_present=True,
        )


def test_counterpart_entry_digests_requires_path_value_correspondence() -> None:
    """population-multiplicity: path/value zip claims equal length; mismatch must not truncate."""

    paired = _counterpart_entry_digests(
        (("section:1", "item:1"), ("section:1", "item:2")),
        ("alpha", "beta"),
    )
    assert len(paired) == 2
    assert paired[0][0] == "section:1/item:1"
    assert paired[1][0] == "section:1/item:2"
    assert all(len(digest) == 64 for _key, digest in paired)

    with pytest.raises(ValueError, match="equal length"):
        _counterpart_entry_digests(
            (("section:1", "item:1"), ("section:1", "item:2")),
            ("only-one-value",),
        )


def test_real_1997_746_table_mismatch_keeps_row_cell_residual() -> None:
    assert "structural-comparison-production-path" == "structural-comparison-production-path"
    from lawvm.finland.structural_section_comparison import compute_statute_section_comparisons

    comparisons, oracle_content_absent = compute_statute_section_comparisons(
        "1997/746",
        support_mode="diff_only",
    )
    assert not oracle_content_absent
    statute, _events = attribute_fi_fi_comparisons(
        "1997/746",
        comparisons,
        coordinate=_coordinate(),
    )
    witnesses = statute.table_projection_witnesses
    assert len(witnesses) == 1
    assert witnesses[0].row_cell_residual is not None
    assert witnesses[0].row_cell_residual.mismatch_kind == "row_content"
