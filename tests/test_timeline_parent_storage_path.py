"""Parent apply observations preserve canonical physical storage paths."""

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline_results import TimelineParentAppliedPathState


def test_parent_path_state_preserves_unlabelled_storage_steps() -> None:
    path = (("chapter", "1"), ("section", "1"), ("content", ""))
    before = IRNode(kind=IRNodeKind.CONTENT, text="before")
    after = IRNode(kind=IRNodeKind.CONTENT, text="after")
    state = TimelineParentAppliedPathState(path=path, before_node=before, after_node=after)
    assert state.path is path
    assert state.before_node is before
    assert state.after_node is after


@pytest.mark.parametrize("path", [
    (), (("", "1"),), ((" section", "1"),), (("section", "1 "),),
])
def test_parent_path_state_rejects_noncanonical_paths(
    path: tuple[tuple[str, str], ...],
) -> None:
    with pytest.raises((TypeError, ValueError)):
        TimelineParentAppliedPathState(path=path, before_node=None, after_node=None)
