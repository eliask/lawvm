"""Japan phrase replacement writes only the resolved target occurrence.

Synthetic IR only. Ancestor surfaces that repeat a sentence are not a second
write, and a second hit is not rewritten unless the operation admits
each occurrence.
"""

from dataclasses import replace

import pytest

from lawvm.core.apply_seam import ApplySeamRecoveryRaised
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.japan.replay import _materialize_japanese_operation, replay_japanese_operation

_NEEDLE = "旧文言"
_REPLACEMENT = "新文言"


def _sentence(label: str, text: str) -> IRNode:
    return IRNode(kind=IRNodeKind.SENTENCE, label=label, text=text)


def _statute_with_shared_surface(
    *,
    addressed: str,
    sibling: str,
    addressed_label: str = "2",
) -> tuple[IRStatute, LegalAddress]:
    """Paragraph and item surfaces repeat both sentences; the target is one."""

    sibling_node = _sentence("1", sibling)
    addressed_node = _sentence(addressed_label, addressed)
    surface = sibling + addressed
    content = IRNode(
        kind=IRNodeKind.CONTENT,
        text=surface,
        children=(sibling_node, addressed_node),
    )
    item = IRNode(kind=IRNodeKind.ITEM, label="1", text=surface, children=(content,))
    paragraph = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        text=surface,
        children=(item,),
    )
    article = IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        children=(paragraph,),
    )
    statute = IRStatute(
        statute_id="401AC0000000001",
        title="語句置換試験法",
        body=IRNode(kind=IRNodeKind.BODY, children=(article,)),
    )
    address = LegalAddress(
        path=(
            (IRNodeKind.SECTION.value, "5"),
            (IRNodeKind.SUBSECTION.value, "1"),
            (IRNodeKind.ITEM.value, "1"),
            (IRNodeKind.CONTENT.value, ""),
            (IRNodeKind.SENTENCE.value, addressed_label),
        )
    )
    return statute, address


def _operation(
    address: LegalAddress,
    *,
    occurrence: int,
    op_id: str,
) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.TEXT_PATCH,
        target=address,
        text_patch=TextPatchSpec(
            kind=TextPatchKindEnum.REPLACE,
            selector=TextSelector(match_text=_NEEDLE, occurrence=occurrence),
            replacement=_REPLACEMENT,
        ),
    )


def _addressed_sentence(statute: IRStatute) -> IRNode:
    return statute.body.children[0].children[0].children[0].children[0].children[1]


def _sibling_sentence(statute: IRStatute) -> IRNode:
    return statute.body.children[0].children[0].children[0].children[0].children[0]


def _content(statute: IRStatute) -> IRNode:
    return statute.body.children[0].children[0].children[0].children[0]


def _item(statute: IRStatute) -> IRNode:
    return statute.body.children[0].children[0].children[0]


def _paragraph(statute: IRStatute) -> IRNode:
    return statute.body.children[0].children[0]


def test_addressed_sentence_replacement_leaves_ancestor_surface_unchanged() -> None:
    statute, address = _statute_with_shared_surface(
        sibling=f"前文に{_NEEDLE}がある。",
        addressed=f"後文に{_NEEDLE}がある。",
    )
    operation = _operation(address, occurrence=0, op_id="jp-test:phrase-ancestor")

    replay = replay_japanese_operation(statute, operation, authorize=True, strict=True)

    assert replay.applied
    assert _addressed_sentence(replay.after).text == f"後文に{_REPLACEMENT}がある。"
    assert _sibling_sentence(replay.after).text == _sibling_sentence(statute).text
    assert _content(replay.after).text == _content(statute).text
    assert _item(replay.after).text == _item(statute).text
    assert _paragraph(replay.after).text == _paragraph(statute).text
    assert _NEEDLE in _content(replay.after).text
    assert _REPLACEMENT not in _content(replay.after).text


@pytest.mark.parametrize("occurrence", [0, 1])
def test_two_hits_in_the_addressed_node_refuse_a_single_admission(
    occurrence: int,
) -> None:
    addressed = f"{_NEEDLE}および{_NEEDLE}"
    statute, address = _statute_with_shared_surface(
        sibling=f"前文に{_NEEDLE}がある。",
        addressed=addressed,
    )
    operation = _operation(address, occurrence=occurrence, op_id="jp-test:phrase-two-hits")

    replay = replay_japanese_operation(statute, operation, authorize=True)

    assert not replay.applied
    assert replay.after == statute
    assert replay.invariant_account is not None
    assert replay.invariant_account.recovery_reason_code == ("japan_replay_quote_precondition")
    with pytest.raises(ApplySeamRecoveryRaised):
        replay_japanese_operation(statute, operation, authorize=True, strict=True)


def test_unique_single_hit_replaces_only_the_addressed_sentence() -> None:
    statute, address = _statute_with_shared_surface(
        sibling="前文には当該語句がない。",
        addressed=f"後文に{_NEEDLE}がある。",
    )
    # The container surface still contains the needle once, via the sentence.
    assert _content(statute).text.count(_NEEDLE) == 1
    operation = _operation(address, occurrence=0, op_id="jp-test:phrase-unique")

    replay = replay_japanese_operation(statute, operation, authorize=True)

    assert replay.applied
    assert _addressed_sentence(replay.after).text == f"後文に{_REPLACEMENT}がある。"
    assert _sibling_sentence(replay.after).text == "前文には当該語句がない。"
    assert _content(replay.after).text == _content(statute).text
    assert _item(replay.after).text == _item(statute).text
    assert _paragraph(replay.after).text == _paragraph(statute).text


def test_each_occurrence_rewrites_every_hit_in_the_addressed_node_only() -> None:
    statute, address = _statute_with_shared_surface(
        sibling=f"前文に{_NEEDLE}がある。",
        addressed=f"{_NEEDLE}および{_NEEDLE}",
    )
    operation = _operation(address, occurrence=-1, op_id="jp-test:phrase-each")

    replay = replay_japanese_operation(statute, operation, authorize=True, strict=True)

    assert replay.applied
    assert _addressed_sentence(replay.after).text == f"{_REPLACEMENT}および{_REPLACEMENT}"
    assert _sibling_sentence(replay.after).text == _sibling_sentence(statute).text
    assert _content(replay.after).text == _content(statute).text


def test_content_target_does_not_rewrite_a_second_descendant_sentence() -> None:
    first = _sentence("1", f"甲{_NEEDLE}")
    second = _sentence("2", f"乙{_NEEDLE}")
    content = IRNode(
        kind=IRNodeKind.CONTENT,
        text=f"表層は{_NEEDLE}だけ。",
        children=(first, second),
    )
    article = IRNode(
        kind=IRNodeKind.SECTION,
        label="5",
        text=f"条の表層にも{_NEEDLE}がある。",
        children=(content,),
    )
    statute = IRStatute(
        statute_id="401AC0000000001",
        title="語句置換試験法",
        body=IRNode(kind=IRNodeKind.BODY, children=(article,)),
    )
    address = LegalAddress(
        path=(
            (IRNodeKind.SECTION.value, "5"),
            (IRNodeKind.CONTENT.value, ""),
        )
    )
    operation = _operation(address, occurrence=0, op_id="jp-test:phrase-content-scope")

    replay = replay_japanese_operation(statute, operation, authorize=True, strict=True)

    assert replay.applied
    written = replay.after.body.children[0].children[0]
    assert written.text == f"表層は{_REPLACEMENT}だけ。"
    assert written.children[0].text == first.text
    assert written.children[1].text == second.text
    assert replay.after.body.children[0].text == article.text


def test_duplicate_sentence_path_refuses_instead_of_first_match() -> None:
    statute, address = _statute_with_shared_surface(
        sibling=f"甲{_NEEDLE}",
        addressed=f"乙{_NEEDLE}",
        addressed_label="1",
    )
    operation = _operation(address, occurrence=0, op_id="jp-test:phrase-ambiguous")

    replay = replay_japanese_operation(statute, operation, authorize=True)

    assert not replay.applied
    assert replay.after == statute
    assert replay.invariant_account is not None
    assert replay.invariant_account.recovery_reason_code == ("japan_replay_target_path_ambiguous")
    assert _sibling_sentence(replay.after).text == f"甲{_NEEDLE}"
    assert _addressed_sentence(replay.after).text == f"乙{_NEEDLE}"
    with pytest.raises(ApplySeamRecoveryRaised):
        replay_japanese_operation(statute, operation, authorize=True, strict=True)


def test_ordinal_selects_one_duplicate_sentence_without_editing_the_other() -> None:
    statute, address = _statute_with_shared_surface(
        sibling=f"甲{_NEEDLE}",
        addressed=f"乙{_NEEDLE}",
        addressed_label="1",
    )
    sentence_depth = len(address.path) - 1
    operation = _operation(
        replace(address, ordinals=((sentence_depth, 2),)),
        occurrence=0,
        op_id="jp-test:phrase-ordinal",
    )

    candidate = _materialize_japanese_operation(statute, operation)
    assert candidate.applied
    assert _sibling_sentence(candidate.new_state).text == f"甲{_NEEDLE}"
    assert _addressed_sentence(candidate.new_state).text == f"乙{_REPLACEMENT}"
    assert _content(candidate.new_state).text == _content(statute).text

    replay = replay_japanese_operation(statute, operation, authorize=True)

    assert not replay.applied
    assert replay.after is statute
    assert replay.invariant_account is not None
    assert replay.invariant_account.mutation_boundary_status == "violated"
    assert "phase_local_admission_required" in (
        replay.invariant_account.invariant_rejection_codes
    )
