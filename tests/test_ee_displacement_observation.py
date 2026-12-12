"""Private item INSERT evidence through the EE conserved fold."""

from dataclasses import replace
from pathlib import Path

import pytest

from lawvm.core import tree_ops
from lawvm.core.apply_seam import AppliedOp, ApplyFailure, ApplyProfile, MaterializeResult
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, OperationSource, StructuralAction
from lawvm.core.operation_calculus import OperationOutcomeDisposition, OperationOutcomeSubtype
from lawvm.core.semantic_types import IRNodeKind
from lawvm.estonia import grafter
from lawvm.estonia.ee_instruction_waist import EESentenceTargetMeta, make_sentence_target_meta

_SUBSECTION = (("chapter", "9"), ("division", "1"), ("section", "105"), ("subsection", "6"))
_ITEM = (*_SUBSECTION, ("item", "1"))
_OLD = "Original clause;"


def _statute(text: str | None = _OLD) -> IRStatute:
    children = () if text is None else (IRNode(kind=IRNodeKind.ITEM, label="1", text=text),)
    for kind, label in reversed(_SUBSECTION):
        children = (IRNode(kind=IRNodeKind(kind), label=label, children=children),)
    return IRStatute(statute_id="ee/test", title="Test", body=IRNode(kind=IRNodeKind.BODY, children=children))


def _insert(
    text: str = "Following sentence;",
    *,
    sequence: int = 1,
    source: OperationSource | None = None,
    sentence_mode: str = "",
) -> LegalOperation:
    attrs = (
        {
            "sentence_target_meta": make_sentence_target_meta(
                sentence_indexes=(1,),
                mode=sentence_mode,
            )
        }
        if sentence_mode
        else {}
    )
    return LegalOperation(
        op_id=f"ee-occ-{sequence}",
        sequence=sequence,
        action=StructuralAction.INSERT,
        target=LegalAddress(path=_ITEM[2:]),
        payload=IRNode(kind=IRNodeKind.CONTENT, text=text, attrs=attrs),
        source=source,
    )


def _item_text(statute: IRStatute) -> str:
    item = tree_ops.resolve(statute.body, _ITEM)
    assert item is not None
    return item.text


def _observe(
    statute: IRStatute,
    *ops: LegalOperation,
) -> tuple[grafter.EEApplyResult, tuple[grafter._ItemInsertObservation, ...]]:
    return grafter._apply_ee_ops_conserved(statute, ops, observe_item_inserts=True)


@pytest.mark.parametrize(
    "source",
    [
        None,
        OperationSource(statute_id="ee/131012014006", effective="2014-04-01"),
        OperationSource(statute_id="ee/131012014006", effective="1900-01-01"),
        OperationSource(statute_id="ee/131012014006", enacted="2014-01-03"),
    ],
)
def test_destination_occupancy_does_not_establish_applicability(source: OperationSource | None) -> None:
    statute = _statute()
    op = _insert(source=source)
    result, (row,) = _observe(statute, op)
    assert result == grafter.apply_ee_ops_conserved(statute, [op])
    assert row.outcome.subtype is OperationOutcomeSubtype.LANDED
    assert row.proposal.path == _ITEM
    assert row.proposal.route is grafter._ItemInsertRoute.DESTINATION_ONLY
    assert row.proposal.prestate_occupied
    assert row.proposal.applicability == "unknown"
    assert row.proposal.prestate_excerpt == _OLD
    assert row.proposal.proposed_excerpt == "Original clause. Following sentence;"


def test_empty_slot_and_occupied_punctuation_have_distinct_coverage() -> None:
    empty = _statute(None)
    occupied = _statute()
    empty_op, punctuation_op = _insert(), _insert(", continuation")
    inserted, (empty_row,) = _observe(empty, empty_op)
    continued, (punctuation_row,) = _observe(occupied, punctuation_op)
    assert inserted == grafter.apply_ee_ops_conserved(empty, [empty_op])
    assert continued == grafter.apply_ee_ops_conserved(occupied, [punctuation_op])
    assert tree_ops.resolve(empty.body, _ITEM) is None
    assert _item_text(inserted.statute) == "Following sentence."
    assert empty_row.proposal.path == _ITEM
    assert empty_row.proposal.route is grafter._ItemInsertRoute.EMPTY_SLOT
    assert not empty_row.proposal.prestate_occupied
    assert empty_row.proposal.prestate_excerpt is None
    assert _item_text(continued.statute) == "Original clause;, continuation"
    assert punctuation_row.proposal.path == _ITEM
    assert punctuation_row.proposal.route is grafter._ItemInsertRoute.PUNCTUATION_UNMEASURED
    assert punctuation_row.proposal.prestate_occupied
    assert punctuation_row.proposal.prestate_excerpt == _OLD
    assert punctuation_row.proposal.proposed_excerpt is None
    assert punctuation_row.outcome.subtype is OperationOutcomeSubtype.LANDED


@pytest.mark.parametrize(
    ("mode", "payload", "expected"),
    [
        ("prepend_item", "New opening.", "New opening. Original clause;"),
        ("append_sentence_part", ", continuation", "Original clause, continuation"),
    ],
)
def test_typed_sentence_edit_retains_the_witness(mode: str, payload: str, expected: str) -> None:
    statute = _statute()
    op = _insert(payload, sentence_mode=mode)
    result, (row,) = _observe(statute, op)
    assert result == grafter.apply_ee_ops_conserved(statute, [op])
    assert row.proposal.route is grafter._ItemInsertRoute.TYPED_SENTENCE_EDIT
    assert row.proposal.sentence_target == EESentenceTargetMeta(sentence_indexes=(1,), mode=mode)
    assert row.proposal.proposed_excerpt == _item_text(result.statute) == expected


def test_equal_excerpts_at_the_same_position_do_not_identify_the_occurrence() -> None:
    prefix = "x" * 400
    op = _insert()
    first, (first_row,) = _observe(_statute(f"{prefix} first;"), op)
    second, (second_row,) = _observe(_statute(f"{prefix} second;"), op)
    assert first_row.proposal == second_row.proposal
    assert first_row.proposal.prestate_excerpt == first_row.proposal.proposed_excerpt == prefix
    assert _item_text(first.statute) != _item_text(second.statute)


def test_publication_failure_is_after_replay_and_same_id_can_be_used_again(tmp_path: Path) -> None:
    op = _insert()
    first_statute = _statute()
    first, (first_row,) = _observe(first_statute, op)
    with pytest.raises(IsADirectoryError):
        tmp_path.write_text(repr(first_row), encoding="utf-8")
    assert first == grafter.apply_ee_ops_conserved(first_statute, [op])

    second_statute = _statute("Another prestate;")
    second, (second_row,) = _observe(second_statute, op)
    assert second == grafter.apply_ee_ops_conserved(second_statute, [op])
    assert second_row.outcome.subtype is OperationOutcomeSubtype.LANDED
    assert first_row.proposal.prestate_excerpt == _OLD
    assert second_row.proposal.prestate_excerpt == "Another prestate;"


def test_interrupted_attempt_cannot_be_finalized_by_same_id_in_a_later_fold(monkeypatch: pytest.MonkeyPatch) -> None:
    op = _insert()

    def interrupt(
        body: IRNode, operation: LegalOperation, *, profile: ApplyProfile[IRNode], **_kw: object
    ) -> AppliedOp[IRNode]:
        candidate = profile.materializer(body, operation)
        changed = tree_ops.resolve(candidate.new_state, _ITEM)
        assert changed is not None and changed.text == "Original clause. Following sentence;"
        raise OSError("after capture, before apply disposition")

    with monkeypatch.context() as patch:
        patch.setattr(grafter, "apply_op", interrupt)
        with pytest.raises(OSError, match="before apply disposition"):
            _observe(_statute(), op)
    result, (row,) = _observe(_statute("Different prestate;"), op)
    assert row.proposal.prestate_excerpt == "Different prestate;"
    assert row.outcome.subtype is OperationOutcomeSubtype.LANDED
    assert _item_text(result.statute) == "Different prestate. Following sentence;"


def test_refused_candidate_keeps_its_proposal_and_next_write_starts_from_prestate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    statute = _statute()
    refused, following = _insert("Refuse me;"), _insert(sequence=2)
    apply = grafter.apply_op

    def refuse_candidate(
        body: IRNode,
        operation: LegalOperation,
        *,
        profile: ApplyProfile[IRNode],
        provenance: OperationSource | None,
        source_statute: str,
    ) -> AppliedOp[IRNode]:
        if operation.op_id == refused.op_id:
            materialize = profile.materializer

            def fail(before: IRNode, op: LegalOperation) -> MaterializeResult[IRNode]:
                proposal = materialize(before, op)
                return replace(
                    proposal,
                    failure=ApplyFailure(
                        op=op,
                        reason_code="ee_test_post_candidate_refusal",
                        message="Injected refusal.",
                        state=before,
                    ),
                )

            profile = replace(profile, materializer=fail)
        return apply(body, operation, profile=profile, provenance=provenance, source_statute=source_statute)

    monkeypatch.setattr(grafter, "apply_op", refuse_candidate)
    result, (refusal, success) = _observe(statute, refused, following)
    assert result == grafter.apply_ee_ops_conserved(statute, [refused, following])
    assert result.applied_ops == (following,)
    assert tuple(item.item for item in result.skipped_items) == (refused,)
    assert refusal.outcome.disposition is OperationOutcomeDisposition.REJECTED
    assert refusal.outcome.subtype is OperationOutcomeSubtype.FAILED_CANDIDATE_WRITE
    assert refusal.proposal.proposed_excerpt == "Original clause. Refuse me;"
    assert success.outcome.subtype is OperationOutcomeSubtype.LANDED
    assert refusal.proposal.prestate_excerpt == success.proposal.prestate_excerpt == _OLD
    assert success.proposal.proposed_excerpt == _item_text(result.statute) == "Original clause. Following sentence;"
