"""Finland-local exact-prestate binding for closed whole-section Replace members.

Binds one accepted attrs-inclusive ``CanonicalIntent.Replace`` member to the
exact immediate legal state presented for that attempt.  Projection uses Core
``ImmutableIRStateSnapshot`` as the state-commitment owner.  Binding may only
select or reject among a finite plan-equivalent candidate population — it does
not rewrite action, time, dependency, membership, scope identity, or lineage.

Observation / evidence only.  Never authorizes mutation, serving, or a portable
permit.  ``ReplayState`` / cache / session / object identity are operational
route facts only and are never the prestate subject.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar

from lawvm.core.canonical_intent import IntentKind, NodeTarget, Replace
from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.occupancy import OccupancyClass, OccupancyPolicy
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    IRStateSnapshotError,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.amendment_member_effect import (
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffect,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

_BINDING_DOMAIN = "fi.exact_prestate_binding.v1"
_CANDIDATE_DOMAIN = "fi.exact_prestate_plan_equivalent_candidate.v1"
_OCCUPANCY_DOMAIN = "fi.exact_prestate_occupancy_fact.v1"
_ZERO_HASH = "sha256:" + ("00" * 32)

FINLAND_EXACT_PRESTATE_BINDING_RULE_ID = (
    "fi.exact_prestate_binding.plan_equivalent_select_reject.v1"
)


class FinlandExactPrestateBindingTerminal(StrEnum):
    """Exclusive binding-stage terminal for one Replace attempt."""

    CANDIDATE_SELECTED = "candidate_selected"
    BINDING_REJECTED = "binding_rejected"
    UNAVAILABLE = "unavailable"


def _require_hash(value: object, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _optional_hash(value: object, field_name: str) -> str | None:
    if value is None:
        return None
    return _require_hash(value, field_name)


def _path_json(path: tuple[tuple[str, str], ...]) -> list[list[str]]:
    return [list(step) for step in path]


def _declared_section_target(member: FinlandAmendmentMemberEffect) -> LegalAddress:
    intent = member.replace_intent
    if type(intent) is not Replace or type(intent.target) is not NodeTarget:
        return LegalAddress(path=(("section", member.label),))
    return intent.target.address


def _iter_section_paths(
    node: IRNode,
    path: tuple[tuple[str, str], ...] = (),
) -> list[tuple[tuple[tuple[str, str], ...], IRNode]]:
    kind = node.kind
    label = node.label
    kind_value = kind.value if type(kind) is IRNodeKind else str(kind)
    label_text = "" if label is None else str(label)
    current = path if kind_value == "body" else path + ((kind_value, label_text),)
    found: list[tuple[tuple[tuple[str, str], ...], IRNode]] = []
    if kind is IRNodeKind.SECTION or kind_value == "section":
        found.append((current, node))
    for child in node.children:
        found.extend(_iter_section_paths(child, current))
    return found


def _capture_state_snapshot(
    tree: IRNode,
) -> tuple[ImmutableIRStateSnapshot | None, str]:
    if type(tree) is not IRNode:
        return None, "immediate legal state is not an IRNode"
    try:
        snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=tree)
    except (IRStateSnapshotError, TypeError, ValueError) as error:
        detail = str(error)
        return None, (detail[:200] if detail else "ImmutableIRStateSnapshot capture failed")
    if snapshot.snapshot_root != snapshot.recompute_root():
        return None, "captured prestate snapshot root is not reproducible"
    return snapshot, "exact prestate snapshot captured"


def plan_equivalent_candidate_root(
    *,
    label: str,
    declared_target_path: tuple[tuple[str, str], ...],
    resolved_path: tuple[tuple[str, str], ...],
    target_subtree_root: str,
) -> str:
    """Recompute one plan-equivalent candidate commitment from detached fields."""

    _require_hash(target_subtree_root, "target_subtree_root")
    return leaf_hash(
        _CANDIDATE_DOMAIN,
        {
            "label": label,
            "declared_target_path": _path_json(declared_target_path),
            "resolved_path": _path_json(resolved_path),
            "target_subtree_root": target_subtree_root,
            "plan_equivalence": "closed_replace_node_target",
        },
    )


def occupancy_fact_root(
    *,
    label: str,
    affected_work_id: str,
    occupancy_class: OccupancyClass,
    resolved_path: tuple[tuple[str, str], ...],
) -> str:
    """Recompute occupancy facts used for select/reject from detached fields."""

    policy = OccupancyPolicy.same_slot_replace()
    return leaf_hash(
        _OCCUPANCY_DOMAIN,
        {
            "label": label,
            "affected_work_id": affected_work_id,
            "occupancy_class": occupancy_class.value,
            "resolved_path": _path_json(resolved_path),
            "primary_expected_from": sorted(
                item.value for item in policy.primary_expected_from
            ),
            "allowed_from": sorted(item.value for item in policy.allowed_from),
            "result": policy.result.value,
        },
    )


@dataclass(frozen=True, slots=True)
class FinlandPlanEquivalentCandidate:
    """One finite plan-equivalent Replace target candidate under a closed NodeTarget."""

    label: str
    declared_target_path: tuple[tuple[str, str], ...]
    resolved_path: tuple[tuple[str, str], ...]
    target_subtree_root: str
    occupancy_class: OccupancyClass
    candidate_root: str = field(init=False)

    def __post_init__(self) -> None:
        if type(self.label) is not str or not self.label:
            raise ValueError("candidate label must be non-empty text")
        if type(self.declared_target_path) is not tuple or not self.declared_target_path:
            raise ValueError("declared_target_path must be a non-empty path tuple")
        if type(self.resolved_path) is not tuple or not self.resolved_path:
            raise ValueError("resolved_path must be a non-empty path tuple")
        if self.resolved_path[-1] != ("section", self.label):
            raise ValueError("resolved path leaf must be the closed section label")
        if self.declared_target_path[-1] != ("section", self.label):
            raise ValueError("declared target leaf must be the closed section label")
        if type(self.occupancy_class) is not OccupancyClass:
            raise TypeError("occupancy_class must be exactly OccupancyClass")
        _require_hash(self.target_subtree_root, "target_subtree_root")
        expected = plan_equivalent_candidate_root(
            label=self.label,
            declared_target_path=self.declared_target_path,
            resolved_path=self.resolved_path,
            target_subtree_root=self.target_subtree_root,
        )
        object.__setattr__(self, "candidate_root", expected)


@dataclass(frozen=True, slots=True)
class FinlandExactPrestateBinding:
    """Exact-prestate select/reject account for one closed Replace member.

    Retained prestate identity is ``state_revision`` + Core snapshot commitment.
    Wrapper/cache/session/object identities are never subjects of this carrier.
    """

    label: str
    member_identity: str
    member_effect_root: str
    affected_work_id: str
    state_revision: int
    prestate_snapshot_root: str
    prestate_node_count: int | None
    declared_target_path: tuple[tuple[str, str], ...]
    candidate_population: tuple[FinlandPlanEquivalentCandidate, ...]
    selected_candidate: FinlandPlanEquivalentCandidate | None
    occupancy_root: str
    operation_identity: str
    transaction_identity: str
    branch_provenance: str
    terminal: FinlandExactPrestateBindingTerminal
    detail: str
    binding_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.label) is not str or not self.label:
            raise ValueError("binding label must be non-empty text")
        _require_hash(self.member_identity, "member_identity")
        _require_hash(self.member_effect_root, "member_effect_root")
        if type(self.affected_work_id) is not str or not self.affected_work_id:
            raise ValueError("affected_work_id must be non-empty text")
        if type(self.state_revision) is not int or self.state_revision < 0:
            raise TypeError("state_revision must be a non-negative int")
        _require_hash(self.prestate_snapshot_root, "prestate_snapshot_root")
        if self.prestate_node_count is not None and (
            type(self.prestate_node_count) is not int or self.prestate_node_count < 1
        ):
            raise TypeError("prestate_node_count must be a positive int when present")
        if type(self.declared_target_path) is not tuple or not self.declared_target_path:
            raise ValueError("declared_target_path must be a non-empty path tuple")
        if type(self.candidate_population) is not tuple:
            raise TypeError("candidate_population must be exactly tuple")
        if any(
            type(candidate) is not FinlandPlanEquivalentCandidate
            for candidate in self.candidate_population
        ):
            raise TypeError("candidate_population members must be typed candidates")
        candidate_roots = [candidate.candidate_root for candidate in self.candidate_population]
        if len(set(candidate_roots)) != len(candidate_roots):
            raise ValueError("plan-equivalent candidates must be identity-distinct")
        _require_hash(self.occupancy_root, "occupancy_root")
        _require_hash(self.operation_identity, "operation_identity")
        _require_hash(self.transaction_identity, "transaction_identity")
        if type(self.branch_provenance) is not str or not self.branch_provenance.strip():
            raise ValueError("branch_provenance must be non-empty operational text")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("binding detail must be non-empty text of at most 400 characters")
        if type(self.terminal) is not FinlandExactPrestateBindingTerminal:
            raise TypeError("binding terminal must be exactly typed")
        if self.terminal is FinlandExactPrestateBindingTerminal.CANDIDATE_SELECTED:
            if self.selected_candidate is None:
                raise ValueError("candidate_selected requires exactly one selected candidate")
            if len(self.candidate_population) != 1:
                raise ValueError("candidate_selected requires a singleton candidate population")
            if self.selected_candidate is not self.candidate_population[0]:
                raise ValueError("selected candidate must be the sole population member")
            if self.prestate_node_count is None:
                raise ValueError("candidate_selected requires prestate node count")
            if self.occupancy_root == _ZERO_HASH:
                raise ValueError("candidate_selected requires bound occupancy facts")
            expected_occupancy = occupancy_fact_root(
                label=self.label,
                affected_work_id=self.affected_work_id,
                occupancy_class=self.selected_candidate.occupancy_class,
                resolved_path=self.selected_candidate.resolved_path,
            )
            if self.occupancy_root != expected_occupancy:
                raise ValueError("occupancy root does not close the selected occupancy facts")
        else:
            if self.selected_candidate is not None:
                raise ValueError("non-selected terminals cannot carry a selected candidate")
            if self.terminal is FinlandExactPrestateBindingTerminal.BINDING_REJECTED:
                if self.prestate_snapshot_root == _ZERO_HASH:
                    raise ValueError("binding_rejected requires a captured prestate commitment")
            if self.terminal is FinlandExactPrestateBindingTerminal.UNAVAILABLE:
                if self.candidate_population:
                    raise ValueError("unavailable binding cannot retain candidates")
        object.__setattr__(
            self,
            "binding_root",
            leaf_hash(
                _BINDING_DOMAIN,
                {
                    "label": self.label,
                    "member_identity": self.member_identity,
                    "member_effect_root": self.member_effect_root,
                    "affected_work_id": self.affected_work_id,
                    "state_revision": self.state_revision,
                    "prestate_snapshot_root": self.prestate_snapshot_root,
                    "prestate_node_count": self.prestate_node_count,
                    "declared_target_path": _path_json(self.declared_target_path),
                    "candidate_roots": [
                        candidate.candidate_root for candidate in self.candidate_population
                    ],
                    "selected_candidate_root": (
                        None
                        if self.selected_candidate is None
                        else self.selected_candidate.candidate_root
                    ),
                    "occupancy_root": self.occupancy_root,
                    "operation_identity": self.operation_identity,
                    "transaction_identity": self.transaction_identity,
                    "branch_provenance": self.branch_provenance,
                    "terminal": self.terminal.value,
                    "detail": self.detail,
                    "rule_id": FINLAND_EXACT_PRESTATE_BINDING_RULE_ID,
                },
            ),
        )


def _operation_identity(*, member: FinlandAmendmentMemberEffect) -> str:
    replace_root = member.replace_action_root
    if replace_root is None:
        replace_root = _ZERO_HASH
    return leaf_hash(
        "fi.exact_prestate_operation_identity.v1",
        {
            "member_identity": member.member_identity,
            "member_effect_root": member.effect_root,
            "replace_action_root": replace_root,
            "label": member.label,
        },
    )


def _transaction_identity(
    *,
    member_effect_root: str,
    state_revision: int,
    prestate_snapshot_root: str,
    attempt_order: int,
) -> str:
    return leaf_hash(
        "fi.exact_prestate_transaction_identity.v1",
        {
            "member_effect_root": member_effect_root,
            "state_revision": state_revision,
            "prestate_snapshot_root": prestate_snapshot_root,
            "attempt_order": attempt_order,
        },
    )


def _residual_binding(
    *,
    member: FinlandAmendmentMemberEffect,
    affected_work_id: str,
    state_revision: int,
    attempt_order: int,
    declared_target_path: tuple[tuple[str, str], ...],
    prestate_snapshot_root: str,
    prestate_node_count: int | None,
    candidate_population: tuple[FinlandPlanEquivalentCandidate, ...],
    terminal: FinlandExactPrestateBindingTerminal,
    detail: str,
    branch_provenance: str,
) -> FinlandExactPrestateBinding:
    return FinlandExactPrestateBinding(
        label=member.label,
        member_identity=member.member_identity,
        member_effect_root=member.effect_root,
        affected_work_id=affected_work_id,
        state_revision=state_revision,
        prestate_snapshot_root=prestate_snapshot_root,
        prestate_node_count=prestate_node_count,
        declared_target_path=declared_target_path,
        candidate_population=candidate_population,
        selected_candidate=None,
        occupancy_root=_ZERO_HASH,
        operation_identity=_operation_identity(member=member),
        transaction_identity=_transaction_identity(
            member_effect_root=member.effect_root,
            state_revision=state_revision,
            prestate_snapshot_root=prestate_snapshot_root,
            attempt_order=attempt_order,
        ),
        branch_provenance=branch_provenance,
        terminal=terminal,
        detail=detail[:400],
    )


def bind_finland_exact_prestate(
    *,
    member: FinlandAmendmentMemberEffect,
    affected_work_id: str,
    immediate_state: IRNode | None,
    state_revision: int,
    attempt_order: int,
    branch_provenance: str = "fi.source_order.immediate",
) -> FinlandExactPrestateBinding:
    """Select or reject one plan-equivalent candidate under exact prestate.

    ``immediate_state`` is observed through the maintained source-order attempt
    presentation (typically ``ReplayState.ir``).  The live tree is snapshotted
    immediately and then released; later mutation of the live alias cannot
    alter the retained commitment.
    """

    if type(member) is not FinlandAmendmentMemberEffect:
        raise TypeError("member must be exactly FinlandAmendmentMemberEffect")
    if type(affected_work_id) is not str or not affected_work_id:
        raise ValueError("affected_work_id must be non-empty text")
    if type(state_revision) is not int or state_revision < 0:
        raise TypeError("state_revision must be a non-negative int")
    if type(attempt_order) is not int or attempt_order < 0:
        raise TypeError("attempt_order must be a non-negative int")
    if type(branch_provenance) is not str or not branch_provenance.strip():
        raise ValueError("branch_provenance must be non-empty text")

    declared_target = _declared_section_target(member)
    declared_target_path = tuple(declared_target.path)

    if member.disposition is not FinlandAmendmentMemberDisposition.ACCEPTED:
        return _residual_binding(
            member=member,
            affected_work_id=affected_work_id,
            state_revision=state_revision,
            attempt_order=attempt_order,
            declared_target_path=declared_target_path,
            prestate_snapshot_root=_ZERO_HASH,
            prestate_node_count=None,
            candidate_population=(),
            terminal=FinlandExactPrestateBindingTerminal.UNAVAILABLE,
            detail="member effect is not an accepted closed Replace",
            branch_provenance=branch_provenance,
        )
    intent = member.replace_intent
    if (
        type(intent) is not Replace
        or intent.kind is not IntentKind.REPLACE
        or type(intent.target) is not NodeTarget
        or intent.target.address != declared_target
        or member.payload is None
    ):
        return _residual_binding(
            member=member,
            affected_work_id=affected_work_id,
            state_revision=state_revision,
            attempt_order=attempt_order,
            declared_target_path=declared_target_path,
            prestate_snapshot_root=_ZERO_HASH,
            prestate_node_count=None,
            candidate_population=(),
            terminal=FinlandExactPrestateBindingTerminal.UNAVAILABLE,
            detail="accepted member lacks a closed whole-section Replace body",
            branch_provenance=branch_provenance,
        )

    if type(immediate_state) is not IRNode:
        return _residual_binding(
            member=member,
            affected_work_id=affected_work_id,
            state_revision=state_revision,
            attempt_order=attempt_order,
            declared_target_path=declared_target_path,
            prestate_snapshot_root=_ZERO_HASH,
            prestate_node_count=None,
            candidate_population=(),
            terminal=FinlandExactPrestateBindingTerminal.UNAVAILABLE,
            detail="immediate legal state presentation is unavailable",
            branch_provenance=branch_provenance,
        )
    snapshot, capture_detail = _capture_state_snapshot(immediate_state)
    if snapshot is None:
        return _residual_binding(
            member=member,
            affected_work_id=affected_work_id,
            state_revision=state_revision,
            attempt_order=attempt_order,
            declared_target_path=declared_target_path,
            prestate_snapshot_root=_ZERO_HASH,
            prestate_node_count=None,
            candidate_population=(),
            terminal=FinlandExactPrestateBindingTerminal.UNAVAILABLE,
            detail=capture_detail,
            branch_provenance=branch_provenance,
        )

    # Release the live alias: all further select/reject uses reconstructed state.
    owned_tree = snapshot.to_ir_node()
    prestate_root = snapshot.snapshot_root
    prestate_node_count = snapshot.node_count

    # Plan-equivalent population for closed whole-section Replace: unique
    # section nodes whose leaf label matches the closed NodeTarget leaf.
    # Nested chapter/part ancestors may extend the resolved path; label-equal
    # ambiguity or absence is a typed reject, never a sibling/facet hijack.
    label_matches = [
        (path, node)
        for path, node in _iter_section_paths(owned_tree)
        if str(node.label or "") == member.label
    ]
    if not label_matches:
        return _residual_binding(
            member=member,
            affected_work_id=affected_work_id,
            state_revision=state_revision,
            attempt_order=attempt_order,
            declared_target_path=declared_target_path,
            prestate_snapshot_root=prestate_root,
            prestate_node_count=prestate_node_count,
            candidate_population=(),
            terminal=FinlandExactPrestateBindingTerminal.BINDING_REJECTED,
            detail="no plan-equivalent section occupant matches the closed NodeTarget",
            branch_provenance=branch_provenance,
        )
    if len(label_matches) != 1:
        return _residual_binding(
            member=member,
            affected_work_id=affected_work_id,
            state_revision=state_revision,
            attempt_order=attempt_order,
            declared_target_path=declared_target_path,
            prestate_snapshot_root=prestate_root,
            prestate_node_count=prestate_node_count,
            candidate_population=(),
            terminal=FinlandExactPrestateBindingTerminal.BINDING_REJECTED,
            detail="plan-equivalent section matching the closed NodeTarget is not unique",
            branch_provenance=branch_provenance,
        )
    resolved_path, target_node = label_matches[0]
    if target_node.kind is not IRNodeKind.SECTION and str(target_node.kind) != "section":
        return _residual_binding(
            member=member,
            affected_work_id=affected_work_id,
            state_revision=state_revision,
            attempt_order=attempt_order,
            declared_target_path=declared_target_path,
            prestate_snapshot_root=prestate_root,
            prestate_node_count=prestate_node_count,
            candidate_population=(),
            terminal=FinlandExactPrestateBindingTerminal.BINDING_REJECTED,
            detail="matched node is not a section occupancy",
            branch_provenance=branch_provenance,
        )
    target_snapshot, target_detail = _capture_state_snapshot(target_node)
    if target_snapshot is None:
        return _residual_binding(
            member=member,
            affected_work_id=affected_work_id,
            state_revision=state_revision,
            attempt_order=attempt_order,
            declared_target_path=declared_target_path,
            prestate_snapshot_root=prestate_root,
            prestate_node_count=prestate_node_count,
            candidate_population=(),
            terminal=FinlandExactPrestateBindingTerminal.BINDING_REJECTED,
            detail=target_detail or "target subtree snapshot failed",
            branch_provenance=branch_provenance,
        )
    selected = FinlandPlanEquivalentCandidate(
        label=member.label,
        declared_target_path=declared_target_path,
        resolved_path=resolved_path,
        target_subtree_root=target_snapshot.snapshot_root,
        occupancy_class=OccupancyClass.SUBSTANTIVE,
    )
    return FinlandExactPrestateBinding(
        label=member.label,
        member_identity=member.member_identity,
        member_effect_root=member.effect_root,
        affected_work_id=affected_work_id,
        state_revision=state_revision,
        prestate_snapshot_root=prestate_root,
        prestate_node_count=prestate_node_count,
        declared_target_path=declared_target_path,
        candidate_population=(selected,),
        selected_candidate=selected,
        occupancy_root=occupancy_fact_root(
            label=member.label,
            affected_work_id=affected_work_id,
            occupancy_class=selected.occupancy_class,
            resolved_path=selected.resolved_path,
        ),
        operation_identity=_operation_identity(member=member),
        transaction_identity=_transaction_identity(
            member_effect_root=member.effect_root,
            state_revision=state_revision,
            prestate_snapshot_root=prestate_root,
            attempt_order=attempt_order,
        ),
        branch_provenance=branch_provenance,
        terminal=FinlandExactPrestateBindingTerminal.CANDIDATE_SELECTED,
        detail="exact prestate bound; one plan-equivalent candidate selected",
    )


def binding_projection(binding: FinlandExactPrestateBinding) -> dict[str, JsonValue]:
    """Detached JSON projection for independent checkers and roots."""

    if type(binding) is not FinlandExactPrestateBinding:
        raise TypeError("binding must be exactly FinlandExactPrestateBinding")
    return {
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
        "binding_root": binding.binding_root,
    }
