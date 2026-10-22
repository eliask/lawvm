"""Pure synthetic W4E identity-continuity hostile minimizers (Gate 4 lab).

Incumbent ``lawvm.core`` occupancy slot identity, same-slot replace policy, and
transition validation only, plus a test-local continuity checker. Does not
claim ``ImportedIncarnationIdentity``, ``SameIncarnationVersionAdvanced``, or
serving identity cutover. Complements W4 topology and W4D finite-state labs.
"""

from dataclasses import dataclass
from enum import Enum

import pytest

from lawvm.core.ir import IRNode
from lawvm.core.occupancy import (
    OccupancyAction,
    OccupancyClass,
    OccupancyPolicy,
    SlotIdentity,
    validate_transition,
)
from lawvm.core.promotion_chain_carriers.transition_account_validation import (
    occupancy_slot_identity_for_resolver_path,
)
from lawvm.core.provision_identity import IdentityComputationStatus
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import find_provisions_parent


class _ContinuityOutcome(str, Enum):
    PRODUCED = "SameIncarnationContinuityProduced"
    WITHHELD = "IdentityContinuityWithheld"
    UNRESOLVED = "SameSlotUnresolved"
    CONTRADICTED = "IdentityContinuityContradicted"


@dataclass(frozen=True, slots=True)
class _HypotheticalSameSlotStep:
    """Minimal W4E lab step (test-local; not ``src/`` API)."""

    slot_before: SlotIdentity
    slot_after: SlotIdentity
    policy: OccupancyPolicy
    identity_subject_before: str | None
    identity_subject_after: str | None
    identity_status_before: IdentityComputationStatus
    identity_status_after: IdentityComputationStatus


def _check_same_slot_identity_continuity(step: _HypotheticalSameSlotStep) -> _ContinuityOutcome:
    """Reference checker: occupancy contract necessary; subject ref must be stable."""

    if step.policy != OccupancyPolicy.same_slot_replace():
        return _ContinuityOutcome.UNRESOLVED
    try:
        validate_transition(OccupancyAction.REPLACE, OccupancyClass.SUBSTANTIVE)
    except Exception:
        return _ContinuityOutcome.UNRESOLVED
    if step.slot_before != step.slot_after:
        return _ContinuityOutcome.UNRESOLVED
    if (
        step.identity_status_before is IdentityComputationStatus.IDENTITY_NOT_COMPUTED
        or step.identity_status_after is IdentityComputationStatus.IDENTITY_NOT_COMPUTED
    ):
        return _ContinuityOutcome.WITHHELD
    if step.identity_subject_before is None or step.identity_subject_after is None:
        return _ContinuityOutcome.WITHHELD
    if step.identity_subject_before != step.identity_subject_after:
        return _ContinuityOutcome.CONTRADICTED
    return _ContinuityOutcome.PRODUCED


def _provisions_wrapper(*children: IRNode) -> IRNode:
    return IRNode(
        kind=IRNodeKind.HCONTAINER,
        attrs={"name": "statuteProvisionsWrapper"},
        children=children,
    )


def test_w4e_id_syn_occupancy_ok_subject_flip_contradicted() -> None:
    """W4E-ID-SYN-occupancy-ok-subject-flip: REPLACE table ok; subject ref must not change."""
    slot = SlotIdentity(parent_path=("body",), kind="section", label="1")
    step = _HypotheticalSameSlotStep(
        slot_before=slot,
        slot_after=slot,
        policy=OccupancyPolicy.same_slot_replace(),
        identity_subject_before="imported_incarnation:sha256:aaa",
        identity_subject_after="imported_incarnation:sha256:bbb",
        identity_status_before=IdentityComputationStatus.BOUND,
        identity_status_after=IdentityComputationStatus.BOUND,
    )
    assert validate_transition(OccupancyAction.REPLACE, OccupancyClass.SUBSTANTIVE) is (
        OccupancyClass.SUBSTANTIVE
    )
    assert _check_same_slot_identity_continuity(step) is _ContinuityOutcome.CONTRADICTED


def test_w4e_id_syn_relabel_breaks_same_slot_unresolved() -> None:
    """W4E-ID-SYN-relabel-not-same-slot: occupancy policy cannot rescue label drift."""
    subject = "imported_incarnation:sha256:stable"
    step = _HypotheticalSameSlotStep(
        slot_before=SlotIdentity(parent_path=("body",), kind="section", label="1"),
        slot_after=SlotIdentity(parent_path=("body",), kind="section", label="1a"),
        policy=OccupancyPolicy.same_slot_replace(),
        identity_subject_before=subject,
        identity_subject_after=subject,
        identity_status_before=IdentityComputationStatus.BOUND,
        identity_status_after=IdentityComputationStatus.BOUND,
    )
    assert _check_same_slot_identity_continuity(step) is _ContinuityOutcome.UNRESOLVED


def test_w4e_id_syn_identity_not_computed_withholds() -> None:
    """W4E-ID-SYN-identity-not-computed: honest non-claim blocks continuity conclusion."""
    slot = SlotIdentity(parent_path=("body",), kind="section", label="2")
    step = _HypotheticalSameSlotStep(
        slot_before=slot,
        slot_after=slot,
        policy=OccupancyPolicy.same_slot_replace(),
        identity_subject_before=None,
        identity_subject_after=None,
        identity_status_before=IdentityComputationStatus.IDENTITY_NOT_COMPUTED,
        identity_status_after=IdentityComputationStatus.IDENTITY_NOT_COMPUTED,
    )
    assert _check_same_slot_identity_continuity(step) is _ContinuityOutcome.WITHHELD


def test_w4e_topo_ok_occ_ok_id_fail_paired_control() -> None:
    """W4E-TOPO-OK-OCC-OK-ID-FAIL: topology + occupancy green; identity checker alone fails."""
    body = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            _provisions_wrapper(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="before"),
            ),
        ),
    )
    assert find_provisions_parent(body) == (("hcontainer", ""),)

    slot = SlotIdentity(parent_path=("body",), kind="section", label="1")
    step = _HypotheticalSameSlotStep(
        slot_before=slot,
        slot_after=slot,
        policy=OccupancyPolicy.same_slot_replace(),
        identity_subject_before="imported_incarnation:sha256:witness",
        identity_subject_after="imported_incarnation:sha256:other",
        identity_status_before=IdentityComputationStatus.BOUND,
        identity_status_after=IdentityComputationStatus.BOUND,
    )
    assert validate_transition(OccupancyAction.REPLACE, OccupancyClass.SUBSTANTIVE) is (
        OccupancyClass.SUBSTANTIVE
    )
    assert _check_same_slot_identity_continuity(step) is _ContinuityOutcome.CONTRADICTED


def test_w4e_path_syn_parent_encoding_differs_slot_identity() -> None:
    """W4E-PATH-SYN-parent-encoding: path spelling aliases are not one slot identity."""
    first = occupancy_slot_identity_for_resolver_path(
        (("chapter", "1/section:2"), ("section", "3"))
    )
    second = occupancy_slot_identity_for_resolver_path(
        (("chapter:1", "section:2"), ("section", "3"))
    )
    assert first != second
    subject = "imported_incarnation:sha256:one"
    assert (
        _check_same_slot_identity_continuity(
            _HypotheticalSameSlotStep(
                slot_before=first,
                slot_after=second,
                policy=OccupancyPolicy.same_slot_replace(),
                identity_subject_before=subject,
                identity_subject_after=subject,
                identity_status_before=IdentityComputationStatus.BOUND,
                identity_status_after=IdentityComputationStatus.BOUND,
            )
        )
        is _ContinuityOutcome.UNRESOLVED
    )


def test_w4e_happy_same_slot_stable_subject_produced() -> None:
    """W4E-SYN-positive-control: stable slot + subject under same_slot_replace policy."""
    slot = SlotIdentity(parent_path=("body",), kind="section", label="9")
    subject = "imported_incarnation:sha256:positive"
    step = _HypotheticalSameSlotStep(
        slot_before=slot,
        slot_after=slot,
        policy=OccupancyPolicy.same_slot_replace(),
        identity_subject_before=subject,
        identity_subject_after=subject,
        identity_status_before=IdentityComputationStatus.BOUND,
        identity_status_after=IdentityComputationStatus.BOUND,
    )
    assert _check_same_slot_identity_continuity(step) is _ContinuityOutcome.PRODUCED


def test_same_slot_replace_policy_rejects_non_substantive_source() -> None:
    """Incumbent guard: same_slot_replace is not a tombstone or absent reinstatement path."""
    with pytest.raises(ValueError, match="primary_expected_from must be a subset"):
        OccupancyPolicy(
            primary_expected_from=frozenset({OccupancyClass.TOMBSTONE}),
            allowed_from=frozenset({OccupancyClass.SUBSTANTIVE}),
            result=OccupancyClass.SUBSTANTIVE,
        )
