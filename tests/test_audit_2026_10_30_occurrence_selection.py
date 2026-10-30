"""Explicit occurrence selection survives selector rebuilds and UK text apply."""

from __future__ import annotations

from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    TextOccurrenceSelection,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.promotion_chain_carriers.transition_account_validation import (
    _detach_text_selector,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.timeline_frozen_detachment import _detach_timeline_frozen_text_selector
from lawvm.uk_legislation.replay_executor import UKReplayExecutor


def _detached(selector: TextSelector) -> tuple[TextSelector, TextSelector]:
    return (
        _detach_timeline_frozen_text_selector(selector),
        _detach_text_selector(selector),
    )


def test_explicit_last_survives_detach_beside_integer_zero() -> None:
    selector = TextSelector(
        match_text="cat",
        occurrence=0,
        selection=TextOccurrenceSelection.LAST,
    )
    for detached in _detached(selector):
        assert detached is not selector
        assert detached.selection is TextOccurrenceSelection.LAST
        assert detached.occurrence == 0


def test_absent_selection_keeps_only_the_legacy_integer() -> None:
    selector = TextSelector(match_text="cat", occurrence=-1)
    for detached in _detached(selector):
        assert detached is not selector
        assert detached.selection is None
        assert detached.occurrence == -1


def _uk_action_text(
    occurrence: int,
    selection: TextOccurrenceSelection | None,
) -> str:
    node = IRNode(kind=IRNodeKind.SECTION, label="1", text="cat cat")
    statute = IRStatute(statute_id="uk-synth", title="synth", body=node)
    executor = UKReplayExecutor(statute)
    operation = LegalOperation(
        op_id="uk-text",
        sequence=1,
        action=StructuralAction.TEXT_PATCH,
        target=LegalAddress(path=(("section", "1"),)),
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(
                match_text="cat",
                occurrence=occurrence,
                selection=selection,
            ),
            replacement="dog",
        ),
    )
    executor._apply_text_action_op(operation, operation.target, node, None)
    return executor.statute.body.text or ""


def test_uk_action_apply_uses_explicit_selection() -> None:
    assert _uk_action_text(0, None) == "dog dog"
    assert _uk_action_text(-1, None) == "cat dog"
    assert _uk_action_text(-1, TextOccurrenceSelection.EACH) == "dog dog"
    assert _uk_action_text(0, TextOccurrenceSelection.FIRST) == "dog cat"
