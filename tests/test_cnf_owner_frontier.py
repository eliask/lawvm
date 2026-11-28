"""Owner-frontier qualification for FI and UK replay products."""


import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.cnf_owner_frontier import (
    CNFOwnerBindingStatus,
    CNFReplayOwnerFrontierError,
    CNFReplayOwnerFrontierCode,
    qualify_cnf_replay_owner_frontier,
)
from lawvm.core.cnf_foundation import CNFIntrinsicIdentity
from lawvm.core.cnf_selected_state_adapter import CNFNodeIdentityBinding
from lawvm.core.cnf_selected_state_qualification import (
    CNFSelectedStateOwnerEvidence,
)
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.roots import leaf_hash
from lawvm.uk_legislation.cnf_replay_dossier import (
    replay_state_to_cnf_owner_frontier,
)
from lawvm.uk_legislation.uk_amendment_replay import replay_uk_ops

def _body() -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                text="A source-labelled section",
                attrs={"eId": "section-1"},
            ),
        ),
    )


def test_owner_frontier_keeps_identity_occupancy_and_account_heads_distinct() -> None:
    owner = CNFSelectedStateOwnerEvidence(
        owner_name="synthetic.replay-product",
        materialized_root=_body(),
    )
    report = qualify_cnf_replay_owner_frontier(owner)

    assert report.identity_status is CNFOwnerBindingStatus.MISSING
    assert report.occupancy_status is CNFOwnerBindingStatus.MISSING
    assert report.account_head_status is CNFOwnerBindingStatus.MISSING
    assert report.selected_state_root_present() is False
    assert {
        item.code for item in report.blockers
    } == {
        CNFReplayOwnerFrontierCode.INTRINSIC_IDENTITY_OWNER_MISSING,
        CNFReplayOwnerFrontierCode.OCCUPANCY_OWNER_MISSING,
        CNFReplayOwnerFrontierCode.SELECTED_STATE_ROOT_OWNER_MISSING,
        CNFReplayOwnerFrontierCode.ACCOUNT_HEAD_OWNER_MISSING,
        CNFReplayOwnerFrontierCode.EXACT_CONTEXT_OWNER_MISSING,
    }
    assert "IRNode.label" in report.evidence_only
    assert "IRNode.attrs[eId or id]" in report.evidence_only
    assert "rendered/source text" in report.evidence_only
    assert report.qualified() is False
    assert report.authorizes_mutation is False
    assert report.replay_authorized is False
    # This is an evidence report, not a fabricated selected-state commitment.
    assert report.to_canonical_dict()["selected_state_root"] is None


def test_owner_frontier_does_not_promote_partial_binding_or_address_lineage() -> None:
    root = _body()
    owner = CNFSelectedStateOwnerEvidence(
        owner_name="synthetic.partial-owner",
        materialized_root=root,
        # A binding for the body only cannot authorize its child from a label,
        # eId, text, or traversal position.
        identity_bindings=(
            CNFNodeIdentityBinding(
                root,
                CNFIntrinsicIdentity("entity:body", "inc:1"),
                "live",
            ),
        ),
    )
    report = qualify_cnf_replay_owner_frontier(owner)
    assert report.supplied_binding_count == 1
    assert report.identity_status is CNFOwnerBindingStatus.PARTIAL
    assert report.occupancy_status is CNFOwnerBindingStatus.PARTIAL
    assert report.lineage_event_count == 0
    assert report.timeline_row_count == 0


def test_owner_frontier_qualifies_occupancy_independently_from_identity() -> None:
    root = _body()
    section = root.children[0]
    bindings = [
        CNFNodeIdentityBinding(
            root,
            CNFIntrinsicIdentity("entity:body", "inc:1"),
            "live",
        ),
        CNFNodeIdentityBinding(
            section,
            CNFIntrinsicIdentity("entity:section", "inc:1"),
            "live",
        ),
    ]
    # Exercise the owner-frontier boundary as if a malformed external
    # deserializer bypassed the binding constructor's closed vocabulary.
    object.__setattr__(bindings[1], "occupancy", "future-occupancy")
    owner = CNFSelectedStateOwnerEvidence(
        owner_name="synthetic.occupancy-owner",
        materialized_root=root,
        identity_bindings=tuple(bindings),
    )
    report = qualify_cnf_replay_owner_frontier(owner)
    assert report.identity_status is CNFOwnerBindingStatus.BOUND
    assert report.occupancy_status is CNFOwnerBindingStatus.PARTIAL
    assert any(
        item.code is CNFReplayOwnerFrontierCode.OCCUPANCY_OWNER_INCOMPLETE
        for item in report.blockers
    )


def test_owner_frontier_rejects_unhashable_occupancy_without_identity_fallback() -> None:
    root = _body()
    section = root.children[0]
    bindings = [
        CNFNodeIdentityBinding(
            root,
            CNFIntrinsicIdentity("entity:body", "inc:1"),
            "live",
        ),
        CNFNodeIdentityBinding(
            section,
            CNFIntrinsicIdentity("entity:section", "inc:1"),
            "live",
        ),
    ]
    # A persisted carrier can be malformed after construction.  The frontier
    # must retain the identity join while classifying occupancy independently.
    object.__setattr__(bindings[1], "occupancy", [])
    owner = CNFSelectedStateOwnerEvidence(
        owner_name="synthetic.unhashable-occupancy-owner",
        materialized_root=root,
        identity_bindings=tuple(bindings),
    )

    report = qualify_cnf_replay_owner_frontier(owner)

    assert report.identity_status is CNFOwnerBindingStatus.BOUND
    assert report.occupancy_status is CNFOwnerBindingStatus.PARTIAL
    assert any(
        item.code is CNFReplayOwnerFrontierCode.OCCUPANCY_OWNER_INCOMPLETE
        for item in report.blockers
    )


def test_uk_replay_state_fold_exit_reports_owner_frontier() -> None:
    base = IRStatute(
        statute_id="ukpga/2026/99",
        title="Owner frontier fixture",
        body=_body(),
        supplements=(),
    )
    replayed = replay_uk_ops(base, [])

    report = replay_state_to_cnf_owner_frontier(replayed)

    assert report.owner_name == "lawvm.uk_legislation.UKReplayExecutor"
    assert report.materialized_node_count == 2
    assert report.identity_status is CNFOwnerBindingStatus.MISSING
    assert report.occupancy_status is CNFOwnerBindingStatus.MISSING
    assert report.account_head_status is CNFOwnerBindingStatus.MISSING
    assert report.selected_state_root_present() is False
    assert {
        item.code for item in report.blockers
    } >= {
        CNFReplayOwnerFrontierCode.INTRINSIC_IDENTITY_OWNER_MISSING,
        CNFReplayOwnerFrontierCode.OCCUPANCY_OWNER_MISSING,
        CNFReplayOwnerFrontierCode.ACCOUNT_HEAD_OWNER_MISSING,
    }
    assert report.replay_authorized is False


def test_uk_replay_owner_frontier_retains_exact_state_root_without_qualification() -> None:
    base = IRStatute(
        statute_id="ukpga/2026/99",
        title="Owner frontier fixture",
        body=_body(),
        supplements=(),
    )
    replayed = replay_uk_ops(base, [])
    selected_state_root = leaf_hash(
        "test.cnf.owner_frontier.selected_state",
        {"subject": "ukpga/2026/99"},
    )

    report = replay_state_to_cnf_owner_frontier(
        replayed,
        selected_state_root=selected_state_root,
    )

    # The production adapter preserves the exact owner-supplied commitment;
    # it does not replace it with the structural IR witness or a boolean.
    assert report.selected_state_root == selected_state_root
    assert report.selected_state_root_present() is True
    assert report.to_canonical_dict()["selected_state_root"] == selected_state_root
    assert any(
        item.code is CNFReplayOwnerFrontierCode.INTRINSIC_IDENTITY_OWNER_MISSING
        for item in report.blockers
    )
    assert report.qualified() is False
    assert report.authorizes_mutation is False
    assert report.replay_authorized is False


def test_uk_replay_owner_frontier_rejects_unhashed_state_root() -> None:
    base = IRStatute(
        statute_id="ukpga/2026/99",
        title="Owner frontier fixture",
        body=_body(),
        supplements=(),
    )
    replayed = replay_uk_ops(base, [])

    with pytest.raises(CNFReplayOwnerFrontierError, match="selected_state_root"):
        replay_state_to_cnf_owner_frontier(
            replayed,
            selected_state_root="structural-ir-hash-is-not-a-state-root",
        )


@pytest.mark.skipif(
    not resolve_farchive_path("finlex.farchive")[0].exists(),
    reason="data/finlex.farchive not present; skipping FI production owner-frontier audit",
)
def test_real_fi_replay_result_owner_frontier_preserves_lineage_and_timeline_evidence() -> None:
    from tests.corpus_pin_helpers import pinned_replay
    from lawvm.finland.cnf_replay_dossier import replay_result_to_cnf_owner_frontier

    replay = pinned_replay("2009/953", mode="legal_pit", quiet=True)
    report = replay_result_to_cnf_owner_frontier(replay)

    assert report.identity_status is CNFOwnerBindingStatus.MISSING
    assert report.occupancy_status is CNFOwnerBindingStatus.MISSING
    assert report.account_head_status is CNFOwnerBindingStatus.MISSING
    assert report.lineage_event_count == len(replay.identity_ledger.events)
    assert report.timeline_row_count == len(replay.products.timelines or {})
    assert report.replay_authorized is False
    assert report.authorizes_mutation is False
