"""Independent checker for Finland exact-prestate binding accounts.

Revalidates roots, candidate exclusivity, occupancy facts, and Core snapshot
identity correspondence from detached fields.  Must not import or call the
binding builder, target resolver as semantic authority, executor, timeline,
PIT, oracle, or serving route.
"""

from __future__ import annotations

from lawvm.core.occupancy import OccupancyClass
from lawvm.finland.exact_prestate_binding import (
    FINLAND_EXACT_PRESTATE_BINDING_RULE_ID,
    FinlandExactPrestateBinding,
    FinlandExactPrestateBindingTerminal,
    FinlandPlanEquivalentCandidate,
    occupancy_fact_root,
    plan_equivalent_candidate_root,
)
from lawvm.substrate.roots import leaf_hash

_BINDING_DOMAIN = "fi.exact_prestate_binding.v1"
_ZERO_HASH = "sha256:" + ("00" * 32)


def _require_hash(value: object, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _path_json(path: tuple[tuple[str, str], ...]) -> list[list[str]]:
    return [list(step) for step in path]


def recompute_finland_exact_prestate_binding_root(
    binding: FinlandExactPrestateBinding,
) -> str:
    """Recompute the binding root from retained detached fields."""

    if type(binding) is not FinlandExactPrestateBinding:
        raise TypeError("binding must be exactly FinlandExactPrestateBinding")
    return leaf_hash(
        _BINDING_DOMAIN,
        {
            "label": binding.label,
            "member_identity": binding.member_identity,
            "member_effect_root": binding.member_effect_root,
            "affected_work_id": binding.affected_work_id,
            "state_revision": binding.state_revision,
            "prestate_snapshot_root": binding.prestate_snapshot_root,
            "prestate_node_count": binding.prestate_node_count,
            "declared_target_path": _path_json(binding.declared_target_path),
            "candidate_roots": [
                candidate.candidate_root for candidate in binding.candidate_population
            ],
            "selected_candidate_root": (
                None
                if binding.selected_candidate is None
                else binding.selected_candidate.candidate_root
            ),
            "occupancy_root": binding.occupancy_root,
            "operation_identity": binding.operation_identity,
            "transaction_identity": binding.transaction_identity,
            "branch_provenance": binding.branch_provenance,
            "terminal": binding.terminal.value,
            "detail": binding.detail,
            "rule_id": FINLAND_EXACT_PRESTATE_BINDING_RULE_ID,
        },
    )


def check_finland_exact_prestate_binding(
    binding: FinlandExactPrestateBinding,
) -> None:
    """Independent validation of one exact-prestate binding account."""

    if type(binding) is not FinlandExactPrestateBinding:
        raise TypeError("binding must be exactly FinlandExactPrestateBinding")
    _require_hash(binding.member_identity, "member_identity")
    _require_hash(binding.member_effect_root, "member_effect_root")
    _require_hash(binding.prestate_snapshot_root, "prestate_snapshot_root")
    _require_hash(binding.occupancy_root, "occupancy_root")
    _require_hash(binding.operation_identity, "operation_identity")
    _require_hash(binding.transaction_identity, "transaction_identity")

    for candidate in binding.candidate_population:
        if type(candidate) is not FinlandPlanEquivalentCandidate:
            raise TypeError("candidate must be exactly FinlandPlanEquivalentCandidate")
        expected_candidate = plan_equivalent_candidate_root(
            label=candidate.label,
            declared_target_path=candidate.declared_target_path,
            resolved_path=candidate.resolved_path,
            target_subtree_root=candidate.target_subtree_root,
        )
        if candidate.candidate_root != expected_candidate:
            raise ValueError("candidate root does not close candidate fields")
        if candidate.resolved_path[-1] != ("section", candidate.label):
            raise ValueError("candidate is not plan-equivalent to the declared target")
        if candidate.declared_target_path[-1] != ("section", candidate.label):
            raise ValueError("declared target leaf is not the closed section label")

    if binding.terminal is FinlandExactPrestateBindingTerminal.CANDIDATE_SELECTED:
        if binding.selected_candidate is None or len(binding.candidate_population) != 1:
            raise ValueError("selected terminal lacks a singleton selected candidate")
        if binding.selected_candidate.occupancy_class is not OccupancyClass.SUBSTANTIVE:
            raise ValueError("selected occupancy must be substantive")
        expected_occupancy = occupancy_fact_root(
            label=binding.label,
            affected_work_id=binding.affected_work_id,
            occupancy_class=binding.selected_candidate.occupancy_class,
            resolved_path=binding.selected_candidate.resolved_path,
        )
        if binding.occupancy_root != expected_occupancy:
            raise ValueError("occupancy root does not close occupancy fields")
        if binding.prestate_snapshot_root == _ZERO_HASH:
            raise ValueError("selected binding lacks exact prestate commitment")
    elif binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_REJECTED:
        if binding.selected_candidate is not None:
            raise ValueError("binding_rejected cannot retain a selected candidate")
        if binding.prestate_snapshot_root == _ZERO_HASH:
            raise ValueError("binding_rejected requires a captured prestate commitment")
    elif binding.terminal is FinlandExactPrestateBindingTerminal.UNAVAILABLE:
        if binding.selected_candidate is not None or binding.candidate_population:
            raise ValueError("unavailable binding cannot retain candidates")
    else:
        raise ValueError(f"unknown binding terminal {binding.terminal!r}")

    recomputed = recompute_finland_exact_prestate_binding_root(binding)
    if recomputed != binding.binding_root:
        raise ValueError("binding_root does not recompute from detached fields")
    if binding.authorizes_mutation or binding.replay_authorized or binding.grants_execution_permit:
        raise ValueError("exact-prestate binding must remain nonauthorizing")
