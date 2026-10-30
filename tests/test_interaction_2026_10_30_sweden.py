"""Sweden 2026-10-30 interaction repairs: unique section targets, confined text
replacement, and older-base / later-chain conservation.

Archive-free where the production function accepts an in-memory statute or a
hand-built plan. The publication check drives the real replay entry on a tiny
in-memory archive.
"""

from dataclasses import dataclass
import json

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextPatchKindEnum,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.sweden.fetch import (
    SE_REPLAY_OUTCOME_PRECONDITION_ISSUES_BLOCKING,
    _reverse_patch_se_available_later_chain,
    check_se_official_replay,
    rebuild_se_older_base_from_official_chain,
    se_official_act_locator,
    se_official_base_ir_locator,
    se_official_effects_plan_locator,
    se_official_ops_adjudications_locator,
    se_official_ops_locator,
    se_rk_current_json_locator,
)
from lawvm.sweden.grafter import (
    apply_se_ops_conserved,
    build_se_official_base_statute,
    se_legal_operation_to_dict,
)


@dataclass
class _MemArchive:
    stored: dict[str, bytes]

    def store(self, locator: str, data: bytes, *, storage_class: str | None = None) -> str:
        self.stored[locator] = data
        return "mem"

    def get(self, locator: str) -> bytes | None:
        return self.stored.get(locator)

    def has(self, locator: str, *, max_age_hours: float = float("inf")) -> bool:
        return locator in self.stored


def _section(label: str, *texts: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        children=tuple(IRNode(kind=IRNodeKind.SUBSECTION, text=text) for text in texts),
    )


def _statute(*sections: IRNode, body_text: str = "") -> IRStatute:
    return IRStatute(
        statute_id="se/2015:284",
        title="Base",
        body=IRNode(kind=IRNodeKind.BODY, text=body_text, children=tuple(sections)),
    )


def _full_text(node: IRNode) -> str:
    parts: list[str] = []
    if node.text:
        parts.append(node.text)
    for child in node.children:
        child_text = _full_text(child)
        if child_text:
            parts.append(child_text)
    return " ".join(parts)


def _direct_sections(statute: IRStatute) -> list[tuple[str, str]]:
    return [
        (child.label or "", _full_text(child))
        for child in statute.body.children
        if child.kind is IRNodeKind.SECTION
    ]


def _source(statute_id: str) -> OperationSource:
    return OperationSource(statute_id=statute_id, title=statute_id)


def _section_address(label: str) -> LegalAddress:
    return LegalAddress(path=(("section", label),))


def _ready_plan(*sfs_ids: str) -> dict[str, object]:
    return {
        "rebuild_ready": True,
        "seed_ready": True,
        "base_sfs_id": "2015:284",
        "pre_date": "2018-07-31",
        "chain": [{"sfs_id": sfs_id, "ops_status": "compiled"} for sfs_id in sfs_ids],
    }


def _base_ir() -> IRStatute:
    return build_se_official_base_statute(
        {
            "sfs_id": "2015:284",
            "title": "Förordning (2015:284) om något",
            "act_type": "förordning",
            "is_amending_act": False,
            "published_date": "2015-01-01",
            "issued_date": "2015-01-01",
            "provisions": [{"label": "1", "text": "Bas 1 §."}],
            "inserted_headings": [],
            "appendices": [],
        }
    )


def _archive_with_ops(ops_by_sfs: dict[str, list[LegalOperation]]) -> _MemArchive:
    base = _base_ir()
    stored = {
        se_official_base_ir_locator("2015:284"): json.dumps(
            base.to_jsonable_dict(),
            ensure_ascii=False,
        ).encode("utf-8"),
    }
    for sfs_id, ops in ops_by_sfs.items():
        stored[se_official_act_locator(sfs_id)] = json.dumps(
            {"sfs_id": sfs_id, "is_amending_act": True},
            ensure_ascii=False,
        ).encode("utf-8")
        stored[se_official_ops_locator(sfs_id)] = json.dumps(
            [se_legal_operation_to_dict(op) for op in ops],
            ensure_ascii=False,
        ).encode("utf-8")
    return _MemArchive(stored=stored)


def test_duplicate_section_label_rejects_repeal_replace_and_renumber() -> None:
    statute = _statute(
        _section("1", "First body."),
        _section("1", "Second body."),
    )
    repeal = LegalOperation(
        op_id="se_dup_repeal",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=_section_address("1"),
        source=_source("se/2018:1"),
    )
    replace = LegalOperation(
        op_id="se_dup_replace",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_section_address("1"),
        payload=_section("1", "Replacement."),
        source=_source("se/2018:1"),
    )
    renumber = LegalOperation(
        op_id="se_dup_renumber",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=_section_address("2"),
        destination=_section_address("1"),
        source=_source("se/2018:1"),
    )
    renumber_base = _statute(
        _section("2", "Source body."),
        _section("1", "Dest one."),
        _section("1", "Dest two."),
    )

    repeal_result = apply_se_ops_conserved(statute, [repeal])
    replace_result = apply_se_ops_conserved(statute, [replace])
    renumber_result = apply_se_ops_conserved(renumber_base, [renumber])

    assert _direct_sections(repeal_result.statute) == [("1", "First body."), ("1", "Second body.")]
    assert _direct_sections(replace_result.statute) == [("1", "First body."), ("1", "Second body.")]
    assert _direct_sections(renumber_result.statute) == [
        ("2", "Source body."),
        ("1", "Dest one."),
        ("1", "Dest two."),
    ]
    for result in (repeal_result, replace_result, renumber_result):
        assert result.applied_ops == ()
        assert len(result.skipped_items) == 1
        assert result.skipped_items[0].reason_code == "se_replay_target_ambiguous"


def test_single_admitted_occurrence_changes_one_hit_inside_the_section() -> None:
    statute = _statute(
        _section("1", "Alpha one.", "Alpha two."),
        _section("2", "Alpha sibling."),
        body_text="Alpha outside",
    )
    op = LegalOperation(
        op_id="se_phrase_once",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=_section_address("1"),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Alpha", occurrence=1),
            replacement="Beta",
        ),
        source=_source("se/2018:1"),
    )

    result = apply_se_ops_conserved(statute, [op])

    assert result.skipped_items == ()
    assert result.statute.body.text == "Alpha outside"
    assert _direct_sections(result.statute) == [
        ("1", "Beta one. Alpha two."),
        ("2", "Alpha sibling."),
    ]


def test_unqualified_occurrence_refuses_when_the_phrase_is_not_unique() -> None:
    statute = _statute(_section("1", "Alpha one.", "Alpha two."))
    op = LegalOperation(
        op_id="se_phrase_unqualified",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=_section_address("1"),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text="Alpha"),
            replacement="Beta",
        ),
        source=_source("se/2018:1"),
    )

    result = apply_se_ops_conserved(statute, [op])

    assert _direct_sections(result.statute) == [("1", "Alpha one. Alpha two.")]
    assert result.applied_ops == ()
    assert result.skipped_items[0].reason_code == "se_replay_text_replace_selection_mismatch"


def test_chain_op_without_a_target_is_rejected_and_not_a_complete_rebuild() -> None:
    op = LegalOperation(
        op_id="se_repeal_missing_99",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=_section_address("99"),
        source=_source("se/2016:13"),
    )
    archive = _archive_with_ops({"2016:13": [op]})

    rebuilt = rebuild_se_older_base_from_official_chain(
        archive,
        "2018:1381",
        plan=_ready_plan("2016:13"),
    )

    assert rebuilt.complete is False
    assert rebuilt.unpartitioned == ()
    assert len(rebuilt.rejected) == 1
    assert rebuilt.rejected[0].reason_code == "se_replay_target_not_found"
    assert rebuilt.skipped[0].item.op_id == "se_repeal_missing_99"
    assert _direct_sections(rebuilt.statute) == [("1", "Bas 1 §.")]


def test_check_does_not_publish_an_incomplete_older_base() -> None:
    prior = LegalOperation(
        op_id="se_repeal_missing_99",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=_section_address("99"),
        source=_source("se/2016:13"),
    )
    base_ir = _base_ir()
    current = {
        "beteckning": "2015:284",
        "rubrik": "Förordning (2015:284) om något",
        "ikraftDateTime": "2015-01-01T00:00:00",
        "ikraftOvergangsbestammelse": False,
        "organisation": {"namn": "Socialdepartementet", "namnOchEnhet": "Socialdepartementet"},
        "forfattningstypNamn": "Förordning",
        "register": {"forarbeten": None},
        "fulltext": {
            "utfardadDateTime": "2015-01-01T00:00:00",
            "andringInford": None,
            "forfattningstext": "9 § Already there.\n",
        },
        "publiceradDateTime": "2015-01-01T00:00:00",
        "andringsforfattningar": [
            {
                "beteckning": "2016:13",
                "rubrik": "Förordning om ändring i förordningen (2015:284) om något",
                "anteckningar": "upph. 99 §",
                "ikraftDateTime": "2016-03-01T00:00:00",
            },
            {
                "beteckning": "2018:1381",
                "rubrik": "Förordning om ändring i förordningen (2015:284) om något",
                "anteckningar": "ny 9 §",
                "ikraftDateTime": "2018-08-01T00:00:00",
            },
        ],
    }
    amending = {
        "sfs_id": "2018:1381",
        "title": "Förordning om ändring i förordningen (2015:284) om något",
        "act_type": "förordning",
        "amended_act_sfs_id": "2015:284",
        "is_amending_act": True,
        "published_date": "2018-07-31",
        "issued_date": "2018-07-26",
        "enacting_clause": (
            "Regeringen föreskriver i fråga om förordningen (2015:284) om något "
            "att det ska införas en ny paragraf, 9 §, av följande lydelse."
        ),
        "effective_clause": "Denna förordning träder i kraft den 1 augusti 2018.",
        "affected_section_labels": ["9"],
        "provisions": [{"label": "9", "text": "Ny text."}],
        "signatories": [],
        "footnotes": [],
    }
    archive = _MemArchive(
        stored={
            se_rk_current_json_locator("2015:284"): json.dumps(current, ensure_ascii=False).encode("utf-8"),
            se_official_base_ir_locator("2015:284"): json.dumps(
                base_ir.to_jsonable_dict(),
                ensure_ascii=False,
            ).encode("utf-8"),
            se_official_act_locator("2018:1381"): json.dumps(amending, ensure_ascii=False).encode("utf-8"),
            se_official_act_locator("2016:13"): json.dumps(
                {"sfs_id": "2016:13", "is_amending_act": True},
                ensure_ascii=False,
            ).encode("utf-8"),
            se_official_ops_locator("2016:13"): json.dumps(
                [se_legal_operation_to_dict(prior)],
                ensure_ascii=False,
            ).encode("utf-8"),
            se_official_ops_adjudications_locator("2016:13"): b"[]",
            se_official_effects_plan_locator("2016:13"): json.dumps(
                {"planned_operation_count": 1},
            ).encode("utf-8"),
        }
    )

    result = check_se_official_replay(archive, "2018:1381")

    assert result["outcome"] == SE_REPLAY_OUTCOME_PRECONDITION_ISSUES_BLOCKING
    assert result["reason_code"] == "se_older_base_rebuild_not_publishable"
    assert result["rows"] == []
    assert result["match_count"] == 0
    assert "se_replay_target_not_found" in result["outcome_detail"]["rejected_reason_codes"]
    assert any(row["kind"] == "se_replay_target_not_found" for row in result["adjudications"])


def test_empty_and_duplicate_chain_op_ids_are_rejected_without_raising() -> None:
    missing = LegalOperation(
        op_id="",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=_section_address("1"),
        source=_source("se/2016:13"),
    )
    first = LegalOperation(
        op_id="se_shared",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=_section_address("1"),
        source=_source("se/2016:14"),
    )
    second = LegalOperation(
        op_id="se_shared",
        sequence=2,
        action=StructuralAction.INSERT,
        target=_section_address("2"),
        payload=_section("2", "Should not land."),
        source=_source("se/2016:14"),
    )

    missing_rebuild = rebuild_se_older_base_from_official_chain(
        _archive_with_ops({"2016:13": [missing]}),
        "2018:1381",
        plan=_ready_plan("2016:13"),
    )
    duplicate_rebuild = rebuild_se_older_base_from_official_chain(
        _archive_with_ops({"2016:14": [first, second]}),
        "2018:1381",
        plan=_ready_plan("2016:14"),
    )

    assert missing_rebuild.complete is False
    assert missing_rebuild.rejected[0].reason_code == "se_older_base_chain_op_id_missing"
    assert _direct_sections(missing_rebuild.statute) == [("1", "Bas 1 §.")]
    assert duplicate_rebuild.complete is False
    assert [item.reason_code for item in duplicate_rebuild.rejected] == [
        "se_older_base_chain_op_id_duplicate",
        "se_older_base_chain_op_id_duplicate",
    ]
    assert _direct_sections(duplicate_rebuild.statute) == [("1", "Bas 1 §.")]


def test_missing_later_act_is_a_blocking_residual() -> None:
    statute = _statute(_section("1", "Unchanged."))
    archive = _MemArchive(stored={})

    patched = _reverse_patch_se_available_later_chain(
        archive,
        statute,
        "2018:1381",
        [{"source_sfs_id": "2020:10"}],
    )

    assert patched.metadata["later_chain_reverse_applied"] is True
    assert patched.metadata["later_chain_reverse_blocked"] is True
    residuals = patched.metadata["later_chain_reverse_blocking_residuals"]
    assert [row["kind"] for row in residuals] == ["se_later_chain_reverse_act_missing"]
    assert residuals[0]["blocking"] is True
    adjudications = patched.metadata["later_chain_reverse_adjudications"]
    assert [row["kind"] for row in adjudications] == ["se_later_chain_reverse_act_missing"]
    assert _direct_sections(patched) == [("1", "Unchanged.")]


def test_missing_later_ops_payload_is_a_blocking_residual() -> None:
    archive = _MemArchive(
        stored={
            se_official_act_locator("2020:10"): json.dumps(
                {"sfs_id": "2020:10", "is_amending_act": True},
                ensure_ascii=False,
            ).encode("utf-8"),
            se_official_ops_locator("2020:10"): b"[]",
        }
    )

    patched = _reverse_patch_se_available_later_chain(
        archive,
        _statute(_section("1", "Unchanged.")),
        "2018:1381",
        [{"source_sfs_id": "2020:10"}],
    )

    residuals = patched.metadata["later_chain_reverse_blocking_residuals"]
    assert [row["kind"] for row in residuals] == ["se_later_chain_reverse_ops_missing"]
    assert "se_later_chain_reverse_act_missing" not in {row["kind"] for row in residuals}


def test_ambiguous_later_chain_placeholder_is_not_the_first_hit() -> None:
    placeholder = "Har betecknats 16 § genom förordning (2020:10)."
    statute = _statute(
        _section("16", placeholder + " Keep one."),
        _section("16", placeholder + " Keep two."),
    )
    later = LegalOperation(
        op_id="se_later_renumber",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=_section_address("17"),
        destination=_section_address("16"),
        source=_source("se/2020:10"),
    )
    archive = _MemArchive(
        stored={
            se_official_ops_locator("2020:10"): json.dumps(
                [se_legal_operation_to_dict(later)],
                ensure_ascii=False,
            ).encode("utf-8"),
        }
    )

    patched = _reverse_patch_se_available_later_chain(
        archive,
        statute,
        "2018:1381",
        [{"source_sfs_id": "2020:10"}],
    )

    assert _direct_sections(patched) == [
        ("16", placeholder + " Keep one."),
        ("16", placeholder + " Keep two."),
    ]
    assert patched.metadata["later_chain_reverse_blocked"] is True
    assert patched.metadata["later_chain_reverse_blocking_residuals"][0]["kind"] == "se_replay_target_ambiguous"
