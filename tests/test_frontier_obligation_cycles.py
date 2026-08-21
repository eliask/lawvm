"""Evidence-only frontier obligation dependency-cycle detector falsifiers."""

import pytest

from lawvm.core.frontier_obligation_cycles import (
    ObligationCycleResidualCode,
    ProgressObligation,
    detect_obligation_dependency_cycles,
    progress_obligation_from_frontier_fields,
)
from lawvm.core.frontier_work_item import (
    FrontierWorkItem,
    frontier_work_item_obligation_cycle_account,
)


def _obligation(
    obligation_id: str,
    *depends_on: str,
    missing_proofs: tuple[str, ...] = ("mutation_boundary_proof",),
) -> ProgressObligation:
    return ProgressObligation(
        obligation_id=obligation_id,
        work_item_id=obligation_id,
        depends_on=depends_on,
        owner_phase="typed_elaboration",
        missing_proofs=missing_proofs,
        frontier_family="manual_frontier",
    )


def _frontier_item(work_item_id: str) -> FrontierWorkItem:
    return FrontierWorkItem(
        work_item_id=work_item_id,
        jurisdiction="fi",
        source_artifact_id="2020/1",
        source_unit_id="section:2",
        owner_phase="typed_elaboration",
        frontier_family="fi_manual_frontier",
        frontier_status="manual_claim_needed",
        required_claim_kind="fi.v1.SPARSE_SLOT_PAYLOAD_RESOLUTION",
        safe_default="block_until_validated_claim_authorizes_replay",
        required_proofs=("mutation_boundary_proof",),
        forbidden_shortcuts=("manual_claim_as_replay_authorization",),
        authorization_status="blocked_manual_claim_required",
    )


def test_mutual_wait_emits_obligation_dependency_cycle_residual() -> None:
    account = detect_obligation_dependency_cycles(
        (_obligation("obl-a", "obl-b"), _obligation("obl-b", "obl-a"))
    )
    assert account.account_status == "cycles_present"
    assert len(account.residuals) == 1
    residual = account.residuals[0]
    assert residual.code is ObligationCycleResidualCode.OBLIGATION_DEPENDENCY_CYCLE
    assert residual.cycle_obligation_ids == ("obl-a", "obl-b")
    assert residual.blocking is True
    assert account.replay_authorized is False
    assert account.effect_execution_authorization is False
    wire = account.to_dict()
    assert wire["closes_claims"] is False
    assert wire["invalidates_artifacts"] is False
    assert wire["replay_authorized"] is False


def test_acyclic_chain_is_clean() -> None:
    account = detect_obligation_dependency_cycles(
        (
            _obligation("obl-a", "obl-b"),
            _obligation("obl-b", "obl-c"),
            _obligation("obl-c"),
        )
    )
    assert account.account_status == "clean"
    assert account.residuals == ()
    assert account.dependency_edges == (("obl-a", "obl-b"), ("obl-b", "obl-c"))


def test_shared_dependency_diamond_is_not_a_cycle() -> None:
    """Negative nearby shape: A→C and B→C share a dependency without a cycle."""
    account = detect_obligation_dependency_cycles(
        (
            _obligation("obl-a", "obl-c"),
            _obligation("obl-b", "obl-c"),
            _obligation("obl-c"),
        )
    )
    assert account.account_status == "clean"
    assert account.residuals == ()
    assert account.dependency_edges == (("obl-a", "obl-c"), ("obl-b", "obl-c"))


def test_self_loop_emits_cycle_residual() -> None:
    account = detect_obligation_dependency_cycles((_obligation("obl-self", "obl-self"),))
    assert account.account_status == "cycles_present"
    assert account.residuals[0].cycle_obligation_ids == ("obl-self",)


def test_unknown_depends_on_target_does_not_invent_cycle_nodes() -> None:
    account = detect_obligation_dependency_cycles(
        (_obligation("obl-a", "obl-missing"), _obligation("obl-b"))
    )
    assert account.account_status == "clean"
    assert account.dependency_edges == ()
    assert account.examined_obligation_ids == ("obl-a", "obl-b")


def test_duplicate_obligation_id_is_rejected() -> None:
    with pytest.raises(ValueError, match="duplicate ProgressObligation.obligation_id"):
        detect_obligation_dependency_cycles(
            (_obligation("obl-a"), _obligation("obl-a"))
        )


def test_frontier_work_item_projection_reports_mutual_cycle() -> None:
    items = (_frontier_item("fi-a"), _frontier_item("fi-b"))
    account = frontier_work_item_obligation_cycle_account(
        items,
        depends_on_by_work_item_id={"fi-a": ("fi-b",), "fi-b": ("fi-a",)},
    )
    assert account.account_status == "cycles_present"
    assert account.residuals[0].cycle_obligation_ids == ("fi-a", "fi-b")
    assert account.replay_authorized is False


def test_frontier_work_item_projection_acyclic_is_clean() -> None:
    items = (_frontier_item("fi-a"), _frontier_item("fi-b"))
    account = frontier_work_item_obligation_cycle_account(
        items,
        depends_on_by_work_item_id={"fi-a": ("fi-b",)},
    )
    assert account.account_status == "clean"
    assert account.residuals == ()


def test_progress_obligation_from_frontier_fields_defaults_id() -> None:
    row = progress_obligation_from_frontier_fields(
        work_item_id="fi-1",
        depends_on=("fi-2",),
        owner_phase="adjudicate",
        missing_proofs=("source_identity",),
        frontier_family="uk_manual_frontier",
    )
    assert row.obligation_id == "fi-1"
    assert row.depends_on == ("fi-2",)
    assert row.replay_authorized is False
    assert row.effect_execution_authorization is False
