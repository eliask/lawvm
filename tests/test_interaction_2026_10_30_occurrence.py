"""Explicit TextSelector selection versus each frontend's legacy integer."""

from __future__ import annotations

import pytest

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    TextOccurrenceSelection,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.korea.replay import _apply_korean_batch_operation, korea_occurrence_selection
from lawvm.new_zealand.dry_run import (
    NZTextSelectionError,
    _is_eligible_text_replace_operation,
    apply_nz_text_occurrence,
    nz_occurrence_selection,
)
from lawvm.uk_legislation.replay_executor import UKReplayExecutor
from lawvm.uk_legislation.replay_text_apply import uk_occurrence_selection
from lawvm.us_federal.dry_run import USDryRunRefusal, _materialize_one
from lawvm.us_federal.source_tree import (
    UscSection,
    UscStatutoryParagraph,
    split_statutory_subsections,
)
from lawvm.us_federal.structured_state import _apply_text_patch, us_occurrence_selection


def _selector(
    occurrence: int,
    selection: TextOccurrenceSelection | None = None,
    *,
    match_text: str = "cat",
) -> TextSelector:
    return TextSelector(
        match_text=match_text,
        occurrence=occurrence,
        selection=selection,
    )


def _text_op(
    occurrence: int,
    selection: TextOccurrenceSelection | None,
    *,
    target: LegalAddress,
    op_id: str,
    match_text: str = "cat",
    replacement: str = "dog",
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=target,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=_selector(occurrence, selection, match_text=match_text),
            replacement=replacement,
        ),
    )


def test_legacy_integers_keep_frontend_meanings() -> None:
    assert uk_occurrence_selection(-1) is TextOccurrenceSelection.LAST
    assert uk_occurrence_selection(0) is TextOccurrenceSelection.EACH
    assert us_occurrence_selection(-1) is TextOccurrenceSelection.EACH
    assert us_occurrence_selection(0) is TextOccurrenceSelection.FIRST
    assert nz_occurrence_selection(0) is TextOccurrenceSelection.EACH
    assert nz_occurrence_selection(1) is TextOccurrenceSelection.FIRST
    assert nz_occurrence_selection(-1) is None
    assert korea_occurrence_selection(-1) is TextOccurrenceSelection.EACH
    assert korea_occurrence_selection(0) is None


def _uk_apply(
    occurrence: int,
    selection: TextOccurrenceSelection | None = None,
) -> str:
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="cat cat")
    statute = IRStatute(statute_id="uk-synth", title="synth", body=node)
    executor = UKReplayExecutor(statute)
    rebuilt, applied = executor._apply_text_replace_on_node_text_only(
        node,
        "cat",
        "dog",
        occurrence,
        selection=selection,
    )
    assert applied
    return rebuilt.text


def test_uk_each_and_last_selectors() -> None:
    assert _uk_apply(-1) == "cat dog"
    assert _uk_apply(0) == "dog dog"
    assert _uk_apply(0, TextOccurrenceSelection.LAST) == "cat dog"
    assert _uk_apply(-1, TextOccurrenceSelection.EACH) == "dog dog"


def _us_section_text(
    occurrence: int,
    selection: TextOccurrenceSelection | None = None,
) -> str:
    target = LegalAddress(path=(("title", "1"), ("section", "1")))
    outcome = _materialize_one(
        _text_op(occurrence, selection, target=target, op_id="us-section"),
        "cat cat",
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    return materialized


def _us_structured_text(
    occurrence: int,
    selection: TextOccurrenceSelection | None = None,
) -> str:
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="cat cat")
    operation = _text_op(
        occurrence,
        selection,
        target=LegalAddress(path=(("section", "1"),)),
        op_id="us-structured",
    )
    return _apply_text_patch(node, operation).text


def test_us_each_and_last_selectors() -> None:
    assert _us_section_text(-1) == "dog dog"
    assert _us_section_text(0) == "dog cat"
    assert _us_section_text(0, TextOccurrenceSelection.EACH) == "dog dog"
    assert _us_section_text(-1, TextOccurrenceSelection.LAST) == "cat dog"
    assert _us_structured_text(-1) == "dog dog"
    assert _us_structured_text(0) == "dog cat"
    assert _us_structured_text(0, TextOccurrenceSelection.EACH) == "dog dog"
    assert _us_structured_text(-1, TextOccurrenceSelection.LAST) == "cat dog"


def test_us_second_identical_subsection_is_the_splice_target() -> None:
    paragraphs = (
        UscStatutoryParagraph(
            indent_depth=1,
            css_class="",
            text="(1) same words",
            source_parent_path=(("subsection", "a"),),
        ),
        UscStatutoryParagraph(
            indent_depth=1,
            css_class="",
            text="(1) same words",
            source_parent_path=(("subsection", "b"),),
        ),
    )
    section = UscSection(
        title=1,
        section="1",
        heading="",
        address=LegalAddress(path=(("title", "1"), ("section", "1"))),
        statutory_text="KEEP (1) same words KEEP (1) same words",
        source_credit_raw="",
        repealed=False,
        paragraphs=paragraphs,
    )
    nodes, findings = split_statutory_subsections(section)
    assert findings == []
    equal_nodes = tuple(node for node in nodes if node.text == "(1) same words")
    assert len(equal_nodes) == 2
    assert equal_nodes[0].address != equal_nodes[1].address
    operation = _text_op(
        0,
        None,
        target=equal_nodes[1].address,
        op_id="us-splice",
        match_text="same words",
        replacement="other words",
    )
    outcome = _materialize_one(
        operation,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(outcome, USDryRunRefusal), outcome
    materialized, signal_rule_id, disposition = outcome
    assert signal_rule_id == ""
    assert disposition == ""
    assert materialized == "KEEP (1) same words KEEP (1) other words"

    repeal = LegalOperation(
        op_id="us-repeal",
        sequence=2,
        action=StructuralAction.REPEAL,
        target=equal_nodes[1].address,
    )
    repealed = _materialize_one(
        repeal,
        section.statutory_text,
        before_section=section,
    )
    assert not isinstance(repealed, USDryRunRefusal), repealed
    repealed_text, signal_rule_id, disposition = repealed
    assert signal_rule_id == ""
    assert disposition == ""
    assert repealed_text.count("(1) same words") == 1
    assert repealed_text.startswith("KEEP (1) same words")


def test_nz_each_and_last_selectors() -> None:
    each = _selector(0)
    last = _selector(0, TextOccurrenceSelection.LAST)
    assert apply_nz_text_occurrence("cat cat", each, "dog") == "dog dog"
    assert apply_nz_text_occurrence("cat cat", last, "dog") == "cat dog"
    assert apply_nz_text_occurrence("cat", _selector(1), "dog") == "dog"
    with pytest.raises(NZTextSelectionError):
        apply_nz_text_occurrence("cat cat", _selector(1), "dog")
    with pytest.raises(NZTextSelectionError):
        apply_nz_text_occurrence("cat cat", _selector(-1), "dog")
    with pytest.raises(NZTextSelectionError):
        apply_nz_text_occurrence(
            "cat cat",
            _selector(2, TextOccurrenceSelection.NTH),
            "dog",
        )
    refused = _text_op(
        -1,
        None,
        target=LegalAddress(path=(("section", "1"),)),
        op_id="nz-refused",
    )
    explicit_last = _text_op(
        0,
        TextOccurrenceSelection.LAST,
        target=LegalAddress(path=(("section", "1"),)),
        op_id="nz-last",
    )
    assert _is_eligible_text_replace_operation(refused) is False
    assert _is_eligible_text_replace_operation(explicit_last) is True


def _korea_text(
    occurrence: int,
    selection: TextOccurrenceSelection | None = None,
) -> tuple[str, object]:
    root = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="cat cat"),),
    )
    operation = _text_op(
        occurrence,
        selection,
        target=LegalAddress(path=(("section", "1"),)),
        op_id="kr-1",
    )
    tree, finding = _apply_korean_batch_operation(root, operation)
    return tree.children[0].text, finding


def test_korea_each_and_last_selectors() -> None:
    each_text, each_finding = _korea_text(-1)
    assert each_text == "dog dog"
    assert each_finding is None or each_finding.blocking is False
    explicit_each, explicit_finding = _korea_text(0, TextOccurrenceSelection.EACH)
    assert explicit_each == "dog dog"
    assert explicit_finding is None or explicit_finding.blocking is False
    last_text, last_finding = _korea_text(-1, TextOccurrenceSelection.LAST)
    assert last_text == "cat dog"
    assert last_finding is None or last_finding.blocking is False
    unique_text, unique_finding = _korea_text(0)
    assert unique_text == "cat cat"
    assert unique_finding is not None
    assert unique_finding.blocking is True
    first_text, first_finding = _korea_text(0, TextOccurrenceSelection.FIRST)
    assert first_text == "cat cat"
    assert first_finding is not None
    assert first_finding.blocking is True
    nth_text, nth_finding = _korea_text(2, TextOccurrenceSelection.NTH)
    assert nth_text == "cat cat"
    assert nth_finding is not None
    assert nth_finding.blocking is True
    assert nth_finding.code == "kr.replay.batch_apply.selection_unapplied"
