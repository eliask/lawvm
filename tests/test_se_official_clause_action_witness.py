"""Sweden official-act lowering needs an action phrase for each effect it plans.

A section the enacting clause names under no action phrase is a blocking
residual, never a default replacement. A word substitution lowers only with
exactly one quoted pair and explicitly named plain sections; otherwise the act
is an unsupported effect plan whose frontier detail names the refusal.
"""

from pathlib import Path

import pytest

from lawvm.core.semantic_types import StructuralAction
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.sweden.grafter import SeCapabilityGap, compile_se_official_act_compilation


def _act(sfs_id: str, enacting_clause: str, affected: list[str], provisions: list[dict] | None = None) -> dict:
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
        "provisions": provisions or [],
        "inserted_headings": [],
        "appendices": [],
        "signatories": [],
        "footnotes": [],
    }


def _section_without_action_rows(rows: list[CompileAdjudication]) -> list[CompileAdjudication]:
    return [row for row in rows if row.detail.get("rule_id") == "se_official_clause_section_without_action"]


def test_section_named_without_action_is_a_residual_not_a_replace() -> None:
    # 6 a § is inserted; 7 § is named by the clause under no action phrase and
    # has no payload. Nothing witnesses a replacement of 7 §.
    act = _act(
        "2020:1",
        "Regeringen föreskriver att det i förordningen (1999:1) ska införas en ny paragraf, 6 a §, "
        "av följande lydelse, och att 7 § ska tillämpas på ärenden som inletts före ikraftträdandet.",
        ["6a", "7"],
        provisions=[{"label": "6 a", "text": "6 a § Ny paragraf."}],
    )
    rows: list[CompileAdjudication] = []

    compilation = compile_se_official_act_compilation(act, source_id="2020:1", adjudications_out=rows)

    assert [(op.action, op.target.leaf_label()) for op in compilation.operations] == [
        (StructuralAction.INSERT, "6a")
    ]
    assert [row.detail.get("rule_id") for row in rows if row.kind == "se_official_effect_lowering_skipped"] == [
        "se_official_clause_section_without_action"
    ]
    [row] = _section_without_action_rows(rows)
    assert row.blocking is True
    assert row.detail["strict_disposition"] == "block"
    assert row.detail["section_label"] == "7"
    assert "7 § ska tillämpas" in str(row.detail["clause_text"])


def test_lydelse_clause_still_lowers_replace() -> None:
    act = _act(
        "2020:2",
        "Regeringen föreskriver att 3 § förordningen (1999:1) ska ha följande lydelse.",
        ["3"],
        provisions=[{"label": "3", "text": "3 § Ny lydelse."}],
    )
    rows: list[CompileAdjudication] = []

    compilation = compile_se_official_act_compilation(act, source_id="2020:2", adjudications_out=rows)

    assert [(op.action, op.target.leaf_label()) for op in compilation.operations] == [
        (StructuralAction.REPLACE, "3")
    ]
    assert _section_without_action_rows(rows) == []


def test_word_substitution_with_one_pair_and_named_sections_lowers() -> None:
    act = _act(
        "2002:1162",
        "Regeringen föreskriver att i 2 och 6 §§ förordningen (1991:978) om statsbidrag till produktion av "
        "vissa läromedel ordet ”Skolverket” skall bytas ut mot ”Myndigheten för skolutveckling”.",
        ["2", "6"],
    )

    compilation = compile_se_official_act_compilation(act, source_id="2002:1162")

    assert [(op.action, op.target.leaf_label()) for op in compilation.operations] == [
        (StructuralAction.TEXT_PATCH, "2"),
        (StructuralAction.TEXT_PATCH, "6"),
    ]
    for op in compilation.operations:
        assert op.text_patch is not None and op.text_patch.selector is not None
        assert op.text_patch.selector.match_text == "Skolverket"
        assert op.text_patch.replacement == "Myndigheten för skolutveckling"


@pytest.mark.parametrize(
    ("clause", "affected", "refusal"),
    [
        (
            # Two old texts, one new text: the first two quotes are not a pair.
            "Regeringen föreskriver att i 11 § förordningen (1984:247) ordet ”tullmyndighet” i olika "
            "böjningsformer och ordet ”Generaltullstyrelsen” skall bytas ut mot ”Tullverket”.",
            ["11"],
            "not_exactly_one_quoted_pair",
        ),
        (
            # Chapter-scoped: 2 kap. 11 § is not sections 2 and 11.
            "Enligt riksdagens beslut föreskrivs att i 2 kap. 11 § lagen (1996:764) om företagsrekonstruktion "
            "ordet ”kronofogdemyndighet” skall bytas ut mot ”Kronofogdemyndigheten”.",
            ["2", "11"],
            "sections_not_named",
        ),
        (
            # 4–9 §§ names six sections; the act surface carries only two.
            "Regeringen föreskriver att i 4–9 §§ förordningen (2002:989) ordet ”Ungdomsstyrelsen” ska bytas "
            "ut mot ”Myndigheten för ungdoms- och civilsamhällesfrågor”.",
            ["4", "9"],
            "named_sections_disagree_with_affected_labels",
        ),
    ],
)
def test_refused_word_substitution_is_an_unsupported_plan(clause: str, affected: list[str], refusal: str) -> None:
    rows: list[CompileAdjudication] = []

    with pytest.raises(SeCapabilityGap):
        compile_se_official_act_compilation(_act("2020:3", clause, affected), source_id="2020:3", adjudications_out=rows)

    [row] = [row for row in rows if row.kind == "se_official_effect_plan_unsupported"]
    assert row.blocking is True
    assert row.detail["strict_disposition"] == "block"
    assert row.detail["frontier_detail"] == f"word_substitution_{refusal}"


def _se_archive() -> Path | None:
    from lawvm.sweden.fetch import _default_sweden_archive

    candidate = _default_sweden_archive()
    return candidate if candidate.exists() else None


_ARCHIVE = _se_archive()
_needs_archive = pytest.mark.skipif(_ARCHIVE is None, reason="sweden.farchive not available")


def _compile_real(sfs_id: str):
    from lawvm.sweden.fetch import load_se_official_act_from_archive, open_se_archive

    archive = open_se_archive(_ARCHIVE, readonly=True)
    try:
        act = load_se_official_act_from_archive(archive, sfs_id)
    finally:
        archive.close()
    assert act is not None
    rows: list[CompileAdjudication] = []
    try:
        compilation = compile_se_official_act_compilation(act, source_id=sfs_id, adjudications_out=rows)
    except SeCapabilityGap:
        return None, rows
    return compilation, rows


@_needs_archive
def test_real_single_section_word_substitution_lowers() -> None:
    # SFS 1999:479: "att i 10 § livsmedelsförordningen (1971:807) ordet
    # ”Generaltullstyrelsen” skall bytas ut mot ”Tullverket”."
    compilation, _rows = _compile_real("1999:479")

    assert compilation is not None
    assert [
        (op.action, op.target.leaf_label(), op.text_patch.selector.match_text, op.text_patch.replacement)
        for op in compilation.operations
        if op.text_patch is not None and op.text_patch.selector is not None
    ] == [(StructuralAction.TEXT_PATCH, "10", "Generaltullstyrelsen", "Tullverket")]


@_needs_archive
@pytest.mark.parametrize(
    ("sfs_id", "refusal"),
    [
        # "ordet ”tullmyndighet” i olika böjningsformer och ordet
        # ”Generaltullstyrelsen” skall bytas ut mot ”Tullverket”": two old texts.
        ("1999:497", "not_exactly_one_quoted_pair"),
        # "i 12 kap. 6 § samt 20 kap. 3 och 5 §§": chapter-scoped sections.
        ("2003:1028", "sections_not_named"),
    ],
)
def test_real_refused_word_substitution(sfs_id: str, refusal: str) -> None:
    compilation, rows = _compile_real(sfs_id)

    assert compilation is None
    [row] = [row for row in rows if row.kind == "se_official_effect_plan_unsupported"]
    assert row.detail["frontier_detail"] == f"word_substitution_{refusal}"


@_needs_archive
def test_real_heading_anchor_section_is_not_planned_as_replace() -> None:
    # SFS 2025:1300: "dels att rubriken närmast före 3 § ska utgå, dels att det
    # ska införas två nya paragrafer, 2 a och 15 d §§ ...". 3 § only anchors a
    # removed heading; no clause replaces it.
    compilation, rows = _compile_real("2025:1300")

    assert compilation is not None
    assert "3" not in {
        op.target.leaf_label() for op in compilation.operations if op.action is StructuralAction.REPLACE
    }
    assert {op.target.leaf_label() for op in compilation.operations if op.action is StructuralAction.INSERT} >= {
        "2a",
        "15d",
    }
    assert [row.detail["section_label"] for row in _section_without_action_rows(rows)] == ["3"]
    assert [row for row in rows if row.detail.get("rule_id") == "se_official_effect_payload_not_found"] == []
