"""Sweden official-act lowering does not invent a replacement.

A provision a clause without ``följande lydelse`` does not name is unclaimed
payload. A word substitution beside another effect is not lowered; the clause
keeps a blocking residual. SFS 2008:1217 is that mixed clause.
"""

from pathlib import Path

import pytest

from lawvm.core.ir import LegalOperation
from lawvm.core.semantic_types import StructuralAction
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.sweden.grafter import compile_se_official_act_compilation


def _act(
    sfs_id: str,
    enacting_clause: str,
    affected: list[str],
    provisions: list[dict[str, str]],
) -> dict[str, object]:
    return {
        "sfs_id": sfs_id,
        "title": "Förordning om ändring i förordningen (1999:1)",
        "act_type": "förordning",
        "amended_act_sfs_id": "1999:1",
        "is_amending_act": True,
        "published_date": "2020-01-01",
        "issued_date": "2020-01-01",
        "enacting_clause": enacting_clause,
        "effective_clause": "Denna förordning träder i kraft den 1 februari 2020.",
        "affected_section_labels": affected,
        "provisions": provisions,
        "inserted_headings": [],
        "appendices": [],
        "signatories": [],
        "footnotes": [],
    }


def _compile(act: dict[str, object]) -> tuple[list[LegalOperation], list[CompileAdjudication]]:
    rows: list[CompileAdjudication] = []
    compilation = compile_se_official_act_compilation(
        act,
        source_id=str(act["sfs_id"]),
        adjudications_out=rows,
    )
    return list(compilation.operations), rows


def _rows(rows: list[CompileAdjudication], rule_id: str) -> list[CompileAdjudication]:
    return [row for row in rows if row.detail.get("rule_id") == rule_id]


def test_unnamed_provision_without_lydelse_is_unclaimed_not_replaced() -> None:
    # 6 a § is inserted. 8 § is payload the clause does not name, and the
    # clause has no ``följande lydelse``, so 8 § is not a replacement.
    clause = (
        "Regeringen föreskriver att det i förordningen (1999:1) ska införas en ny paragraf, 6 a §."
    )
    ops, rows = _compile(
        _act(
            "2020:8",
            clause,
            ["6a"],
            [
                {"label": "6 a", "text": "6 a § Ny paragraf."},
                {"label": "8", "text": "8 § Text som klausulen inte nämner."},
            ],
        )
    )

    assert [(op.action, op.target.leaf_label()) for op in ops] == [(StructuralAction.INSERT, "6a")]
    [row] = _rows(rows, "se_official_effect_plan_unclaimed_payload")
    assert row.kind == "se_official_unclaimed_payload_skipped"
    assert row.blocking is True
    assert row.detail["strict_disposition"] == "block"
    assert row.detail["payload_kind"] == "provision"
    assert row.detail["payload_label"] == "8"
    assert "Text som klausulen inte nämner" in str(row.detail["payload_text"])
    assert _rows(rows, "se_official_clause_section_without_action") == []


def test_lydelse_clause_claims_only_the_provision_it_names() -> None:
    ops, rows = _compile(
        _act(
            "2020:9",
            "Regeringen föreskriver att 8 § förordningen (1999:1) ska ha följande lydelse.",
            ["8", "9"],
            [{"label": "8", "text": "8 § Ny lydelse."}, {"label": "9", "text": "9 § Annan text."}],
        )
    )

    assert [(op.action, op.target.leaf_label()) for op in ops] == [(StructuralAction.REPLACE, "8")]
    [unclaimed] = _rows(rows, "se_official_effect_plan_unclaimed_payload")
    assert unclaimed.detail["payload_label"] == "9"
    assert unclaimed.blocking


def test_mixed_clause_does_not_lower_the_word_substitution() -> None:
    clause = (
        "Regeringen föreskriver i fråga om förordningen (1999:1) "
        "dels att i 3 § ordet ”Vägverket” ska bytas ut mot ”Transportstyrelsen”, "
        "dels att 4 § ska ha följande lydelse."
    )
    ops, rows = _compile(
        _act("2020:10", clause, ["3", "4"], [{"label": "4", "text": "4 § Ny lydelse."}])
    )

    assert [(op.action, op.target.leaf_label()) for op in ops] == [(StructuralAction.REPLACE, "4")]
    assert [op.action for op in ops].count(StructuralAction.TEXT_PATCH) == 0
    [row] = _rows(rows, "se_official_word_substitution_not_lowered")
    assert row.kind == "se_official_effect_lowering_skipped"
    assert row.blocking is True
    assert row.detail["strict_disposition"] == "block"
    assert "Vägverket" in str(row.detail["clause_text"])
    assert "Transportstyrelsen" in str(row.detail["clause_text"])
    assert len(str(row.detail["clause_text"])) <= 400


def test_sole_word_substitution_still_lowers() -> None:
    clause = (
        "Regeringen föreskriver att i 2 och 6 §§ förordningen (1999:1) "
        "ordet ”Skolverket” skall bytas ut mot ”Myndigheten för skolutveckling”."
    )
    ops, rows = _compile(_act("2020:11", clause, ["2", "6"], []))

    assert [(op.action, op.target.leaf_label()) for op in ops] == [
        (StructuralAction.TEXT_PATCH, "2"),
        (StructuralAction.TEXT_PATCH, "6"),
    ]
    assert _rows(rows, "se_official_word_substitution_not_lowered") == []


def _se_archive() -> Path | None:
    from lawvm.sweden.fetch import _default_sweden_archive

    candidate = _default_sweden_archive()
    return candidate if candidate.exists() else None


_ARCHIVE = _se_archive()
_needs_archive = pytest.mark.skipif(_ARCHIVE is None, reason="sweden.farchive not available")


@_needs_archive
def test_real_mixed_clause_2008_1217_keeps_the_substitution_as_a_residual() -> None:
    # SFS 2008:1217: "dels att i 3 § ordet ”Vägverket” ska bytas ut mot
    # ”Transportstyrelsen”, dels att 4 och 7 §§ ska ha följande lydelse."
    from lawvm.sweden.fetch import load_se_official_act_from_archive, open_se_archive

    archive = open_se_archive(_ARCHIVE, readonly=True)
    try:
        act = load_se_official_act_from_archive(archive, "2008:1217")
    finally:
        archive.close()
    assert act is not None
    rows: list[CompileAdjudication] = []
    compilation = compile_se_official_act_compilation(act, source_id="2008:1217", adjudications_out=rows)

    replace_labels = {
        op.target.leaf_label() for op in compilation.operations if op.action is StructuralAction.REPLACE
    }
    assert replace_labels == {"4", "7"}
    [unclaimed] = _rows(rows, "se_official_effect_plan_unclaimed_payload")
    assert unclaimed.detail["payload_label"] == "2"
    assert unclaimed.blocking and unclaimed.detail["strict_disposition"] == "block"
    assert unclaimed in compilation.residuals
    assert "3" not in {op.target.leaf_label() for op in compilation.operations}
    assert not any(op.action is StructuralAction.TEXT_PATCH for op in compilation.operations)
    [row] = _rows(rows, "se_official_word_substitution_not_lowered")
    assert row.blocking is True
    assert row.detail["strict_disposition"] == "block"
    assert "Vägverket" in str(row.detail["clause_text"])
    assert "4 och 7 §§" in str(row.detail["clause_text"])
    assert row in compilation.residuals
