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
    (("", "1"),), ((" section", "1"),), (("section", "1 "),),
])
def test_parent_path_state_rejects_noncanonical_paths(
    path: tuple[tuple[str, str], ...],
) -> None:
    with pytest.raises((TypeError, ValueError)):
        TimelineParentAppliedPathState(path=path, before_node=None, after_node=None)


def test_parent_path_state_preserves_canonical_root_coordinate() -> None:
    path: tuple[tuple[str, str], ...] = ()
    before = IRNode(kind=IRNodeKind.BODY, text="before")
    after = IRNode(kind=IRNodeKind.BODY, text="after")
    state = TimelineParentAppliedPathState(path=path, before_node=before, after_node=after)
    assert state.path is path
    assert state.before_node is before
    assert state.after_node is after


def test_storage_root_admission_does_not_widen_exact_influence_scope() -> None:
    from lawvm.core.timeline_results import ExactInfluenceScope

    with pytest.raises(ValueError, match="non-empty exact path"):
        ExactInfluenceScope(write_region=(), dependency_paths=())


def test_archived_root_observation_preserves_actual_receipt_coordinates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Check an actual receipt-producer prefix, not complete replay qualification."""
    import os
    from pathlib import Path
    import lawvm.finland.apply_resolved_op as apply_owner
    from lawvm.finland.promotion_apply_occurrence import FiLandedPathState
    from lawvm.finland.consolidated_store import ConsolidatedArtifactSelector
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks
    from tests.corpus_pin_helpers import ORACLE_VERSIONS

    archive = os.environ.get("LAWVM_FARCHIVE_DB")
    if archive is None or not Path(archive).is_file():
        pytest.skip("configured archive required for the actual root receipt")
    monkeypatch.setenv("LAWVM_TEST_REPLAY_CACHE", "off")
    real_capture = apply_owner.FiLandedPathState
    observed: list[FiLandedPathState] = []

    class RootReceiptObserved(BaseException):
        """End the producer-prefix probe after retaining its actual observation."""

    def capture(
        *,
        path: tuple[tuple[str, str], ...],
        before_node: IRNode | None,
        after_node: IRNode | None,
    ) -> FiLandedPathState:
        row = real_capture(path=path, before_node=before_node, after_node=after_node)
        if row.path == ():
            assert row.before_node is not None and row.after_node is not None
            observed.append(row)
            raise RootReceiptObserved
        return row

    monkeypatch.setattr(apply_owner, "FiLandedPathState", capture)
    with pytest.raises(RootReceiptObserved):
        replay_xml(
            request=ReplayXmlRequest(
                parent_id="1982/710", mode="official_consolidation", quiet=True,
                oracle_selector=ConsolidatedArtifactSelector.exact_embedded_version(
                    ORACLE_VERSIONS["1982/710"],
                ),
            ),
            sinks=ReplayXmlSinks(write_receipts_out=[], lo_ops_out=[]),
        )
    assert len(observed) == 1
    row = observed[0]
    state = TimelineParentAppliedPathState(
        path=row.path, before_node=row.before_node, after_node=row.after_node,
    )
    assert state.path is row.path
    assert state.before_node is row.before_node
    assert state.after_node is row.after_node
    assert state.path == ()
