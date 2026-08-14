from lawvm.semantic.contracts import build_semantic_diff_support
from lawvm.semantic.event_identity import (
    SemanticDiffEventIdentityContext,
    semantic_diff_event_id,
    semantic_structure_digest,
)
from lawvm.semantic.model import SemanticDiffEvent, SemanticStructureNode


def _event() -> SemanticDiffEvent:
    return SemanticDiffEvent(
        kind="wording_text_changed",
        semantic_path=("section:1", "subsection:1"),
        match_basis="exact_label",
        unit_kind="subsection",
        unit_label="1",
        left_text="old",
        right_text="new",
    )


def test_semantic_event_id_is_stable_and_not_positional() -> None:
    left = SemanticStructureNode(kind="section", label="1", text="old")
    right = SemanticStructureNode(kind="section", label="1", text="new")
    context = SemanticDiffEventIdentityContext(
        work_id="2000/269",
        state_coordinate="9999-12-31",
        left_root_digest=semantic_structure_digest(left),
        right_root_digest=semantic_structure_digest(right),
    )

    first = semantic_diff_event_id(_event(), context=context)
    second = semantic_diff_event_id(_event(), context=context)

    assert first == second
    assert len(first) == 64
    assert first.islower()


def test_semantic_event_id_distinguishes_same_path_different_witnesses() -> None:
    left = SemanticStructureNode(kind="section", label="1", text="old")
    right = SemanticStructureNode(kind="section", label="1", text="new")
    context = SemanticDiffEventIdentityContext(
        work_id="2000/269",
        state_coordinate="9999-12-31",
        left_root_digest=semantic_structure_digest(left),
        right_root_digest=semantic_structure_digest(right),
        comparison_scope="section:1",
    )
    sibling = SemanticDiffEvent(
        kind="wording_text_changed",
        semantic_path=("section:1", "subsection:1"),
        match_basis="exact_label",
        unit_kind="subsection",
        unit_label="1",
        left_text="old sibling text",
        right_text="new sibling text",
    )

    assert semantic_diff_event_id(_event(), context=context) != semantic_diff_event_id(
        sibling, context=context
    )


def test_semantic_event_id_changes_with_state_or_side_root() -> None:
    event = _event()
    left = SemanticStructureNode(kind="section", label="1", text="old")
    right = SemanticStructureNode(kind="section", label="1", text="new")
    base = SemanticDiffEventIdentityContext(
        work_id="2000/269",
        state_coordinate="9999-12-31",
        left_root_digest=semantic_structure_digest(left),
        right_root_digest=semantic_structure_digest(right),
    )
    changed_state = SemanticDiffEventIdentityContext(
        work_id=base.work_id,
        state_coordinate="2001-01-01",
        left_root_digest=base.left_root_digest,
        right_root_digest=base.right_root_digest,
    )
    changed_right = SemanticDiffEventIdentityContext(
        work_id=base.work_id,
        state_coordinate=base.state_coordinate,
        left_root_digest=base.left_root_digest,
        right_root_digest=semantic_structure_digest(
            SemanticStructureNode(kind="section", label="1", text="other")
        ),
    )
    changed_scope = SemanticDiffEventIdentityContext(
        work_id=base.work_id,
        state_coordinate=base.state_coordinate,
        left_root_digest=base.left_root_digest,
        right_root_digest=base.right_root_digest,
        comparison_scope="chapter:2/section:1",
    )

    assert semantic_diff_event_id(event, context=base) != semantic_diff_event_id(
        event, context=changed_state
    )
    assert semantic_diff_event_id(event, context=base) != semantic_diff_event_id(
        event, context=changed_right
    )
    assert semantic_diff_event_id(event, context=base) != semantic_diff_event_id(
        event, context=changed_scope
    )


def test_contract_attaches_identity_only_when_context_is_supplied() -> None:
    left = SemanticStructureNode(kind="section", label="1", text="old")
    right = SemanticStructureNode(kind="section", label="1", text="new")
    context = SemanticDiffEventIdentityContext(
        work_id="2000/269",
        state_coordinate="9999-12-31",
        left_root_digest=semantic_structure_digest(left),
        right_root_digest=semantic_structure_digest(right),
    )

    plain = build_semantic_diff_support(left, right)
    identified = build_semantic_diff_support(
        left,
        right,
        event_identity_context=context,
    )

    plain_events = plain["semantic_diff"]["events"]
    identified_events = identified["semantic_diff"]["events"]
    assert plain_events
    assert all("event_id" not in event for event in plain_events)
    assert all(len(event["event_id"]) == 64 for event in identified_events)
