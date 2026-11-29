"""Sweden official-act lowering needs an action phrase for each effect it plans.

A section the enacting clause names under no action phrase is a blocking
residual, never a default replacement. A word substitution lowers only with
exactly one quoted pair and explicitly named plain sections; otherwise the act
is an unsupported effect plan whose frontier detail names the refusal.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.semantic_types import FacetKind, IRNodeKind, StructuralAction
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
@pytest.mark.parametrize(("sfs_id", "base", "chapter", "section", "text"), [
    ("2023:641", "2011:1261", "9", "1a", "Betaltjänstleverantörer"),
    ("2025:934", "2009:400", "10", "15a", "Uppgift om enskilds personliga eller ekonomiska förhållanden"),
])
def test_real_heading_and_new_section_share_the_printed_chapter(sfs_id, base, chapter, section, text) -> None:
    from lawvm.sweden.fetch import _se_resolve_chain_step_effects, open_se_archive
    from lawvm.sweden.grafter import (
        apply_se_ops_conserved,
        se_legal_operation_from_dict,
        se_legal_operation_to_dict,
    )

    with open_se_archive(_ARCHIVE, readonly=True) as archive:
        effects = _se_resolve_chain_step_effects(archive, sfs_id, replay_base_sfs_id=base)
    assert not effects.population_gap()
    insert, heading = (se_legal_operation_from_dict(row) for row in effects.ops_json or ())
    path = (("chapter", chapter), ("section", section))
    assert insert.target == heading.anchor == LegalAddress(path=path)
    assert heading.target == LegalAddress(path=path, special=FacetKind.HEADING)
    assert heading.payload is not None and heading.payload.text == text

    decoy = IRNode(kind=IRNodeKind.SECTION, label=section, text="En paragraf i det andra kapitlet.")
    chapter_1 = IRNode(kind=IRNodeKind.CHAPTER, label="1", children=(decoy,))
    chapter_target = IRNode(kind=IRNodeKind.CHAPTER, label=chapter, children=(
        IRNode(kind=IRNodeKind.SECTION, label="2", text="Befintlig paragraf i det namngivna kapitlet."),
    ))
    statute = IRStatute(
        statute_id=base, title="Replay control",
        body=IRNode(kind=IRNodeKind.BODY, children=(chapter_1, chapter_target)),
    )
    replay = apply_se_ops_conserved(statute, (insert, heading), emit_receipts=True)
    assert replay.applied_ops == (insert, heading)
    assert {receipt.op_id for receipt in replay.write_receipts} == {insert.op_id, heading.op_id}
    decoy_after, scope = replay.statute.body.children
    assert decoy_after is chapter_1
    at = next(i for i, node in enumerate(scope.children) if node.label == section)
    assert scope.children[at - 1].text == text
    assert scope.children[at] == insert.payload
    for unsupported in (
        replace(insert.target, ordinals=((0, 2),)),
        replace(insert.target, root="supplements"),
    ):
        requested = replace(insert, target=unsupported)
        from_archive = se_legal_operation_from_dict(se_legal_operation_to_dict(requested))
        assert from_archive.target == requested.target
        refused = apply_se_ops_conserved(statute, (from_archive, heading), emit_receipts=True)
        assert refused.statute.body is statute.body
        assert refused.applied_ops == refused.write_receipts == ()
        assert len(refused.skipped_items) == 2

    occupied = apply_se_ops_conserved(replay.statute, (insert, heading), emit_receipts=True)
    assert occupied.statute.body is replay.statute.body
    assert occupied.applied_ops == occupied.write_receipts == ()
    assert [item.reason_code for item in occupied.skipped_items] == [
        "se_replay_unsupported_action", "se_replay_target_not_found",
    ]


@_needs_archive
@pytest.mark.parametrize("sfs_id", ["2007:495", "2023:641"])
def test_public_official_compiler_rejects_a_caller_derived_printed_target(sfs_id: str) -> None:
    from inspect import signature

    from lawvm.sweden.fetch import _se_read_archived_official_act, open_se_archive

    with open_se_archive(_ARCHIVE, readonly=True) as archive:
        archived = _se_read_archived_official_act(archive, sfs_id)
    assert archived.act is not None and archived.printed_act is not None
    addresses = archived.printed_act.printed_independent_insertions or (
        archived.printed_act.printed_chapter_heading_target,
    )
    [address] = addresses
    assert address is not None
    forged = replace(address, path=(("chapter", "99"), address.path[-1]))
    supplied = replace(
        archived.printed_act, printed_independent_insertions=(forged,), printed_chapter_heading_target=forged,
    )
    with pytest.raises(TypeError, match="printed_act"):
        signature(compile_se_official_act_compilation).bind(archived.act, printed_act=supplied)
    amended_json = dict(archived.act, printed_independent_insertions=(forged,), printed_chapter_heading_target=forged)
    result = compile_se_official_act_compilation(amended_json)
    assert not result.operations
    assert any(row.blocking for row in result.residuals)


@_needs_archive
@pytest.mark.parametrize(("source", "base", "chapter", "section", "prefix", "withheld"), [
    ("2004:389", "2003:37", "", "3", "Meddelande till socialnämnden", {("insert_section", "4")}),
    ("2007:495", "1957:297", "11", "9", "Regeringen får meddela föreskrifter", {
        ("replace_section", "7"), ("insert_section", "8"), ("insert_heading", "8"), ("insert_section", "10"),
    }),
    ("2010:320", "2003:1223", "4", "6", "För att uppfylla konkursboets förpliktelser", {
        ("replace_section", "3"), ("insert_section", "5"), ("insert_heading", "5"),
        ("insert_section", "7"), ("insert_section", "8"),
    }),
])
def test_real_closed_interior_section_survives_unproved_siblings(
    source, base, chapter, section, prefix, withheld,
) -> None:
    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.sweden.fetch import _se_resolve_chain_step_effects, open_se_archive
    from lawvm.sweden.grafter import apply_se_ops_conserved, se_legal_operation_from_dict

    with open_se_archive(_ARCHIVE, readonly=True) as archive:
        effects = _se_resolve_chain_step_effects(archive, source)
    assert effects.population_gap()
    assert {(row.detail.get("item_kind"), row.detail.get("target_label")) for row in effects.residuals or ()
            if row.blocking} == withheld
    [insert] = list(map(se_legal_operation_from_dict, effects.ops_json or ()))
    expected = (("chapter", chapter), ("section", section)) if chapter else (("section", section),)
    assert insert.target == LegalAddress(path=expected)
    previous = IRNode(kind=IRNodeKind.SECTION, label="2", text="Befintlig paragraf.")
    children = (previous,)
    if chapter:
        children = (IRNode(kind=IRNodeKind.CHAPTER, label=chapter, children=children),)
    statute = IRStatute(statute_id=base, title="Replay control", body=IRNode(kind=IRNodeKind.BODY, children=children))
    applied = apply_se_ops_conserved(statute, (insert,), emit_receipts=True)
    assert applied.applied_ops == (insert,)
    container = applied.statute.body.children[0] if chapter else applied.statute.body
    assert [node.label for node in container.children] == ["2", section]
    assert irnode_to_text(container.children[1]).strip().startswith(prefix)


@_needs_archive
def test_real_chapter_heading_does_not_replay_at_a_date_from_its_payload() -> None:
    from lawvm.sweden.fetch import _se_resolve_chain_step_effects, open_se_archive

    with open_se_archive(_ARCHIVE, readonly=True) as archive:
        effects = _se_resolve_chain_step_effects(archive, "2008:690")
    assert not effects.ops_json
    assert effects.population_gap()
    [refusal] = [row for row in effects.residuals or () if row.blocking]
    assert refusal.detail["frontier_detail"] == "chapter_heading_commencement_scope_unproved"
    assert refusal.detail["extracted_date"] == "2006-01-18"
    assert "träder i kraft den 1 augusti 2008" in refusal.detail["clause_text"]
    assert "30 juni 2008" in refusal.detail["clause_text"]


@_needs_archive
def test_real_appendix_apply_requires_the_requested_compartment_and_exact_label() -> None:
    import json

    from lawvm.sweden.fetch import _se_resolve_chain_step_effects, open_se_archive
    from lawvm.sweden.grafter import (
        apply_se_ops_conserved,
        se_legal_operation_from_dict,
        se_legal_operation_to_dict,
    )

    with open_se_archive(_ARCHIVE, readonly=True) as archive:
        effects = _se_resolve_chain_step_effects(archive, "2026:290")
    [appendix] = [
        op for op in map(se_legal_operation_from_dict, effects.ops_json or ()) if op.target.leaf_kind() == "appendix"
    ]
    assert appendix.target == LegalAddress(path=(("appendix", "3"),), root="supplements")
    assert appendix.payload is not None
    occupied = IRNode(kind=IRNodeKind.APPENDIX, label="3", text="Oberoende äldre lydelse.")
    section = IRNode(kind=IRNodeKind.SECTION, label="2", text="Gällande bestämmelse.")
    statute = IRStatute(
        statute_id="2023:676", title="Replay control", body=IRNode(kind=IRNodeKind.BODY, children=(section,)),
    )
    bad_ordinal = replace(appendix, target=replace(appendix.target, ordinals=((0, 2),)))
    bad_payload = replace(appendix, payload=replace(appendix.payload, label="9"))
    wrong_compartment = replace(
        appendix, action=StructuralAction.REPLACE, target=LegalAddress(path=(("section", "2"),), root="unknown"),
        payload=replace(section, text="Otillåten lydelse."),
    )
    for operation, base, reason in (
        (appendix, statute, ""),
        (appendix, replace(statute, supplements=(occupied,)), "se_replay_unsupported_action"),
        (bad_ordinal, statute, "se_replay_target_not_found"),
        (bad_payload, statute, "se_replay_payload_missing"),
        (wrong_compartment, statute, "se_replay_unsupported_target_kind"),
    ):
        wire = se_legal_operation_from_dict(json.loads(json.dumps(se_legal_operation_to_dict(operation))))
        assert wire.target == operation.target
        for selected in (operation, wire):
            replay = apply_se_ops_conserved(base, (selected,))
            assert replay.statute.body is base.body
            if reason:
                assert replay.statute.supplements == base.supplements
                assert not replay.applied_ops
                assert [row.reason_code for row in replay.skipped_items] == [reason]
            else:
                assert replay.statute.supplements == (appendix.payload,)
                assert replay.applied_ops == (selected,)


@_needs_archive
def test_real_unscoped_heading_is_served_by_official_replay() -> None:
    from lawvm.sweden.fetch import check_se_official_replay, open_se_archive

    with open_se_archive(_ARCHIVE, readonly=True) as archive:
        replay = check_se_official_replay(archive, "2026:290")
    assert replay["outcome"] == "replay_feasible"
    [heading] = [row for row in replay["rows"] if row["target_kind"] == "heading"]
    assert heading["section"] == "7a"
    assert heading["match"] and heading["classification"] == "exact"
    assert heading["replay_text"] == "Kriterier för funktionsprestanda"


@_needs_archive
@pytest.mark.parametrize("sfs_id", ["2021:463", "2022:1255"])
def test_real_truncated_printed_heading_leaves_its_pair_unlowered(sfs_id: str) -> None:
    from lawvm.sweden.fetch import _se_resolve_chain_step_effects, open_se_archive

    with open_se_archive(_ARCHIVE, readonly=True) as archive:
        effects = _se_resolve_chain_step_effects(archive, sfs_id)
    assert not effects.ops_json
    assert effects.population_gap()
    assert any(
        row.blocking and row.detail.get("rule_id") == "se_official_effect_plan_unsupported"
        and "närmast före" in str(row.detail.get("clause_text"))
        for row in effects.residuals or ()
    )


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


@_needs_archive
def test_real_mixed_appendix_actions_account_for_declared_labels_and_tables() -> None:
    from lawvm.sweden.fetch import _se_resolve_chain_step_effects, check_se_official_replay, open_se_archive
    from lawvm.sweden.grafter import apply_se_ops_conserved, se_legal_operation_from_dict

    with open_se_archive(_ARCHIVE, readonly=True) as archive:
        effects = _se_resolve_chain_step_effects(archive, "2006:927")
        report = check_se_official_replay(archive, "2006:927")
    ops = tuple(map(se_legal_operation_from_dict, effects.ops_json or ()))
    assert ops and all(op.target.leaf_kind() == "section" for op in ops)
    inserts = [
        row for row in effects.residuals or ()
        if row.blocking and row.detail.get("item_kind") == "insert_appendix"
    ]
    assert [row.detail["target_label"] for row in inserts] == ["4", "5"]
    assert all(row.detail["rule_id"] == "se_official_effect_payload_not_found" for row in inserts)
    assert all("två nya bilagor, bilaga 4 och bilaga 5" in row.detail["clause_text"] for row in inserts)
    replaced = [
        row for row in effects.residuals or ()
        if row.blocking and row.detail.get("item_kind") == "replace_appendix"
    ]
    assert [row.detail["target_label"] for row in replaced] == ["2", "3"]
    assert all("bilaga 2 och bilaga 3 skall ha följande lydelse" in row.detail["clause_text"] for row in replaced)
    assert {
        row.detail["payload_label"] for row in effects.residuals or ()
        if row.blocking and row.detail.get("payload_kind") == "appendix"
    } == {"214", "315"}

    occupied = tuple(IRNode(kind=IRNodeKind.APPENDIX, label=label, text="Äldre lydelse.") for label in ("2", "3"))
    statute = IRStatute(
        statute_id="2001:1080", title="Replay control", supplements=occupied,
        body=IRNode(kind=IRNodeKind.BODY, children=tuple(
            IRNode(kind=IRNodeKind.SECTION, label=label, text="Äldre lydelse.") for label in ("2", "23")
        )),
    )
    folded = apply_se_ops_conserved(statute, ops, emit_receipts=True)
    assert folded.applied_ops == ops
    assert folded.statute.supplements == occupied
    assert report["outcome"] == "precondition_issues_blocking"
    assert report["reason_code"] == "se_replay_effect_population_unaccounted"
    assert report["match_count"] == 0


@_needs_archive
@pytest.mark.parametrize(("sfs_id", "ghost"), [("2001:283", "52"), ("2004:382", "35"), ("2007:125", "124")])
def test_real_appendix_replacements_never_insert_footnote_labels(sfs_id: str, ghost: str) -> None:
    from lawvm.sweden.fetch import _se_resolve_chain_step_effects, check_se_official_replay, open_se_archive

    with open_se_archive(_ARCHIVE, readonly=True) as archive:
        effects = _se_resolve_chain_step_effects(archive, sfs_id)
        report = check_se_official_replay(archive, sfs_id)
    assert not any(op["target"]["path"][0][0] == "appendix" for op in effects.ops_json or ())
    [row] = [
        row for row in effects.residuals or ()
        if row.blocking and row.detail.get("payload_label") == ghost
    ]
    assert "följande lydelse" in row.detail["clause_text"]
    assert report["outcome"] == "precondition_issues_blocking"
    assert report["reason_code"] == "se_replay_effect_population_unaccounted"


def test_appendix_insertion_cannot_escape_an_unproved_coordinated_clause() -> None:
    act = _act(
        "2020:1",
        "Regeringen föreskriver i fråga om förordningen (1999:1) dels att det ska införas en ny bilaga, "
        "bilaga 3, av följande lydelse, dels att detta endast ska tillämpas på äldre beslut.",
        [],
    )
    act["appendices"] = [{"label": "3", "title": "", "text": "En bilaga."}]
    findings: list[CompileAdjudication] = []
    with pytest.raises(SeCapabilityGap):
        compile_se_official_act_compilation(act, source_id="2020:1", adjudications_out=findings)
    assert any(
        row.blocking and row.detail.get("payload_label") == "3"
        and "endast ska tillämpas" in row.detail["clause_text"]
        for row in findings
    )


@_needs_archive
def test_real_appendix_insert_with_map_stays_blocked_as_incomplete_text() -> None:
    from lawvm.sweden.fetch import _se_resolve_chain_step_effects, open_se_archive

    with open_se_archive(_ARCHIVE, readonly=True) as archive:
        effects = _se_resolve_chain_step_effects(archive, "2018:312")
    assert effects.population_gap()
    assert not any(op["target"]["path"][0][0] == "appendix" for op in effects.ops_json or ())
    [refusal] = [
        row for row in effects.residuals or ()
        if row.blocking and row.detail.get("item_kind") == "insert_appendix"
    ]
    assert refusal.detail["target_label"] == "30"
    assert "en ny bilaga, bilaga 30" in refusal.detail["clause_text"]


@_needs_archive
def test_real_undated_appendix_amendment_does_not_expose_a_mixed_word_patch() -> None:
    from lawvm.sweden.fetch import _se_resolve_chain_step_effects, check_se_official_replay, open_se_archive

    with open_se_archive(_ARCHIVE, readonly=True) as archive:
        effects = _se_resolve_chain_step_effects(archive, "2000:906")
        with pytest.raises(SeCapabilityGap) as report:
            check_se_official_replay(archive, "2000:906")
    assert not effects.ops_json
    assert report.value.gap_code == "se_capability_gap__effect_plan_empty"
    assert any(
        row.blocking and row.detail.get("payload_kind") == "appendix"
        for row in report.value.residuals
    )
    assert any(
        row.blocking and row.detail.get("rule_id") == "se_official_word_substitution_not_lowered"
        for row in report.value.residuals
    )


@_needs_archive
@pytest.mark.parametrize("sfs_id", ["2006:927", "2018:312", "2026:290"])
def test_caller_supplied_official_act_cannot_authorize_an_appendix_write(sfs_id: str) -> None:
    import json

    from lawvm.sweden.fetch import load_se_official_act_from_archive, open_se_archive
    from lawvm.sweden.grafter import apply_se_ops_conserved, compile_se_official_act_ops, parse_se_amendment_ops

    with open_se_archive(_ARCHIVE, readonly=True) as archive:
        act = load_se_official_act_from_archive(archive, sfs_id)
    assert act is not None
    known_appendices = [row["label"] for row in act["appendices"]]
    assert known_appendices
    act["printed_appendix_labels"] = known_appendices
    act["archived_appendix_labels"] = known_appendices
    if sfs_id == "2026:290":
        act["appendices"][0]["text"] = "Fält som saknas i den tryckta bilagan."

    compiled = compile_se_official_act_compilation(act, source_id=sfs_id)
    assert any(
        row.blocking and row.detail.get("item_kind") == "insert_appendix"
        and row.detail.get("rule_id") == "se_official_effect_payload_not_found"
        for row in compiled.residuals
    )
    base = IRStatute(
        statute_id=act["amended_act_sfs_id"], title="Replay control", body=IRNode(kind=IRNodeKind.BODY),
    )
    for proposed in (
        compiled.operations,
        compile_se_official_act_ops(act, source_id=sfs_id),
        parse_se_amendment_ops(json.dumps(act).encode(), source_id=sfs_id),
    ):
        assert all(op.target.leaf_kind() != "appendix" for op in proposed)
        assert not apply_se_ops_conserved(base, proposed).statute.supplements
