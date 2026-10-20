"""Source-owned recovery for whitespace-only UK XML text-surface drift."""

from pathlib import Path

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.effects import load_effects_for_statute_from_archive
from lawvm.uk_legislation.uk_amendment_replay import UKReplayExecutor, UKReplayPipeline


_UK_ARCHIVE = resolve_farchive_path("uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB")[0]

def _source() -> OperationSource:
    return OperationSource(
        statute_id="ukpga/1998/36",
        title="Finance Act 1998",
        effective="1998-07-31",
    )


def _statute(text: str, *, nested: bool = False) -> IRStatute:
    text_node = IRNode(kind=IRNodeKind.PARAGRAPH, label="a", text=text)
    subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="6",
        text="",
        children=(text_node,),
    )
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="100",
        text="",
        children=(subsection,),
    )
    if not nested:
        section = IRNode(kind=IRNodeKind.SECTION, label="1", text=text)
    return IRStatute(
        statute_id="ukpga/1970/9",
        title="Taxes Management Act 1970",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(section,),
        ),
        supplements=(),
    )


def _apply(
    statute: IRStatute,
    *,
    match: str,
    replacement: str,
    provenance_tags: tuple[str, ...] = (),
) -> tuple[UKReplayExecutor, list[CompileAdjudication]]:
    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(statute, adjudications_out=adjudications)
    target = (
        LegalAddress(path=(("section", "100"), ("subsection", "6"), ("paragraph", "a")))
        if statute.body.children[0].label == "100"
        else LegalAddress(path=(("section", "1"),))
    )
    executor.apply_op(
        LegalOperation(
            op_id="uk_test_whitespace_elision",
            sequence=1,
            action=StructuralAction.TEXT_PATCH,
            target=target,
            text_patch=TextPatchSpec(
                kind=TextPatchKindEnum.REPLACE,
                selector=TextSelector(match_text=match, occurrence=0),
                replacement=replacement,
            ),
            source=_source(),
            provenance_tags=provenance_tags,
        )
    )
    return executor, adjudications


def test_unique_whitespace_elision_rewrites_nested_target_and_records_observation() -> None:
    executor, adjudications = _apply(
        _statute(
            "a determination under this section is of a penalty under section 94(6)above, and",
            nested=True,
        ),
        match="section 94(6) above",
        replacement="section 94(6) below",
    )

    paragraph = executor.statute.body.children[0].children[0].children[0]
    assert "section 94(6) below" in paragraph.text
    assert "section 94(6)above" not in paragraph.text
    assert len(adjudications) == 1
    finding = adjudications[0]
    assert finding.kind == "uk_replay_text_match_whitespace_elision_normalized"
    assert finding.detail["blocking"] is False
    assert finding.detail["strict_disposition"] == "record"
    assert finding.detail["source_shape"] == "whitespace_elision_preimage"
    assert finding.detail["applied_match"] == "section 94(6)above"


def test_whitespace_elision_rejects_ambiguous_candidates() -> None:
    executor, adjudications = _apply(
        _statute("section 94(6)above; section 94(6)above"),
        match="section 94(6) above",
        replacement="section 94(6) below",
    )

    assert executor.statute.body.children[0].text == "section 94(6)above; section 94(6)above"
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_normalized_preimage_present_gap"
    assert adjudications[0].detail["blocking"] is True


def test_whitespace_elision_does_not_authorize_punctuation_change() -> None:
    executor, adjudications = _apply(
        _statute("Data Protection Act 1998 c29 applies."),
        match="Data Protection Act 1998 (c. 29)",
        replacement="UK GDPR",
    )

    assert executor.statute.body.children[0].text == "Data Protection Act 1998 c29 applies."
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_normalized_preimage_present_gap"
    assert adjudications[0].detail["blocking"] is True


def test_terminology_table_quote_shape_recovery_rewrites_unique_target() -> None:
    executor, adjudications = _apply(
        _statute(
            '" The Communities ", " the Treaties " or " the Community Treaties " '
            "and other expressions have the meanings prescribed by that Act."
        ),
        match='“ The Communities ”, “ the Treaties ” or “ the Community Treaties ”',
        replacement='“ The EU ” or “ the EU Treaties ”',
        provenance_tags=(
            "text_rewrite_rule:uk_effect_schedule_terminology_table_word_substitution",
        ),
    )

    text = executor.statute.body.children[0].text
    assert '" The Communities "' not in text
    assert '“ The EU ” or “ the EU Treaties ”' in text
    assert len(adjudications) == 1
    finding = adjudications[0]
    assert finding.kind == "uk_replay_text_match_quote_shape_normalized"
    assert finding.detail["blocking"] is False
    assert finding.detail["strict_disposition"] == "record"
    assert finding.detail["source_shape"] == "terminology_table_quote_shape_preimage"


def test_terminology_table_quote_shape_recovery_rejects_ambiguous_target() -> None:
    executor, adjudications = _apply(
        _statute(
            '" The Communities ", " the Treaties " or " the Community Treaties "; '
            '" The Communities ", " the Treaties " or " the Community Treaties "'
        ),
        match='“ The Communities ”, “ the Treaties ” or “ the Community Treaties ”',
        replacement='“ The EU ” or “ the EU Treaties ”',
        provenance_tags=(
            "text_rewrite_rule:uk_effect_schedule_terminology_table_word_substitution",
        ),
    )

    text = executor.statute.body.children[0].text
    assert text.count('" The Communities "') == 2
    assert len(adjudications) == 1
    assert adjudications[0].kind == "uk_replay_text_match_multi_fragment_selector_gap"
    assert adjudications[0].detail["blocking"] is True


@pytest.mark.skipif(
    not _UK_ARCHIVE.exists(),
    reason="UK farchive is not present",
)
def test_real_finance_act_effect_uses_whitespace_elision_recovery() -> None:
    from farchive import Farchive

    archive = Farchive(str(_UK_ARCHIVE), readonly=True)
    try:
        effect = next(
            effect
            for effect in load_effects_for_statute_from_archive("ukpga/1970/9", archive)
            if effect.effect_id == "key-05a9b14783473c2e60b6ed184af06360"
        )
        operations = UKReplayPipeline(Path(".")).compile_ops_for_statute(
            "ukpga/1970/9",
            archive=archive,
            preloaded_effects=[effect],
            allow_metadata_backfill=False,
            applicability_mode="effective_date_plus_feed_applied",
            authority_mode="source_text_only",
            allow_metadata_only_effects=False,
        )
    finally:
        archive.close()

    assert len(operations) == 1
    operation = operations[0]
    assert operation.target == LegalAddress(
        path=(("section", "100"), ("subsection", "6"), ("paragraph", "a"))
    )
    assert operation.text_patch is not None
    assert operation.text_patch.selector.match_text == "section 94(6) above"

    adjudications: list[CompileAdjudication] = []
    executor = UKReplayExecutor(_statute(
        "a determination under this section is of a penalty under section 94(6)above, and",
        nested=True,
    ), adjudications_out=adjudications)
    executor.apply_op(operation)

    paragraph = executor.statute.body.children[0].children[0].children[0]
    assert "section 94(6)above" not in paragraph.text
    assert "paragraph 18(2) of Schedule 18" in paragraph.text
    assert [finding.kind for finding in adjudications] == [
        "uk_replay_text_match_whitespace_elision_normalized"
    ]
