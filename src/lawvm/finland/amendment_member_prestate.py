"""Exact immediate-prestate facts for a closed Finland member effect.

This owner binds one already-closed member effect to the affected tree
that would receive a same-slot Replace.  It does not admit, apply, choose a
candidate, or write serving legal state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from lawvm.core.canonical_intent import NodeTarget, Replace
from lawvm.core.ir import IRNode
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.occupancy import OccupancyClass, OccupancyPolicy
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.amendment_member_effect import (
    SEEDED_MEMBER_LABELS,
    FinlandAmendmentMemberEffect,
)
from lawvm.substrate.roots import leaf_hash

_PRESTATE_DOMAIN = "fi.amendment_member_prestate.v1"
_OCCUPANCY_DOMAIN = "fi.amendment_member_occupancy.v1"
_BINDING_DOMAIN = "fi.amendment_member_selected_binding.v1"
_ZERO_HASH = "sha256:" + ("00" * 32)


class FinlandMemberPrestateDisposition(StrEnum):
    """One exact-prestate terminal for one seeded member."""

    VERIFIED = "verified"
    PRESTATE_UNAVAILABLE = "prestate_unavailable"
    ABSENT = "absent"
    AMBIGUOUS = "ambiguous"
    OCCUPANCY_MISMATCH = "occupancy_mismatch"


def _require_hash(value: object, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _hash_digest(value: str) -> str:
    if value.startswith("sha256:"):
        return value
    return f"sha256:{value}"


def _node_kind(node: IRNode) -> str:
    kind = node.kind
    if type(kind) is IRNodeKind:
        return kind.value
    return str(kind)


def _path_json(path: tuple[tuple[str, str], ...]) -> list[list[str]]:
    return [list(step) for step in path]


def _iter_section_nodes(
    node: IRNode,
    path: tuple[tuple[str, str], ...] = (),
) -> list[tuple[tuple[tuple[str, str], ...], IRNode]]:
    kind = _node_kind(node)
    label = str(node.label or "")
    current = path if kind == "body" else path + ((kind, label),)
    found: list[tuple[tuple[tuple[str, str], ...], IRNode]] = []
    if kind == "section":
        found.append((current, node))
    for child in node.children:
        found.extend(_iter_section_nodes(child, current))
    return found


def _declared_target_path(member: FinlandAmendmentMemberEffect) -> tuple[tuple[str, str], ...]:
    action = member.action
    if type(action) is Replace and type(action.target) is NodeTarget:
        return tuple(action.target.address.path)
    return (("section", member.label),)


def occupancy_root_from_fields(
    *,
    label: str,
    affected_work_id: str,
    occupancy_class: OccupancyClass | None,
    resolved_path: tuple[tuple[str, str], ...] | None,
) -> str:
    """Recompute the occupancy root from detached occupancy fields."""

    if occupancy_class is None or resolved_path is None:
        return _ZERO_HASH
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


def selected_binding_root_from_fields(
    *,
    label: str,
    affected_work_id: str,
    declared_target_path: tuple[tuple[str, str], ...],
    resolved_path: tuple[tuple[str, str], ...] | None,
    target_subtree_hash: str | None,
) -> str:
    """Recompute the selected-binding root from detached binding fields."""

    if resolved_path is None or target_subtree_hash is None:
        return _ZERO_HASH
    return leaf_hash(
        _BINDING_DOMAIN,
        {
            "label": label,
            "affected_work_id": affected_work_id,
            "declared_target_path": _path_json(declared_target_path),
            "resolved_path": _path_json(resolved_path),
            "target_subtree_hash": target_subtree_hash,
        },
    )


@dataclass(frozen=True, slots=True)
class FinlandMemberExactPrestateFacts:
    """Immediate prestate, occupancy, and selected binding for one member."""

    label: str
    member_identity: str
    affected_work_id: str
    declared_target_path: tuple[tuple[str, str], ...]
    resolved_path: tuple[tuple[str, str], ...] | None
    target_subtree_hash: str | None
    prestate_root: str
    occupancy_class: OccupancyClass | None
    occupancy_root: str
    selected_binding_root: str
    disposition: FinlandMemberPrestateDisposition
    detail: str
    facts_root: str = field(init=False)

    def __post_init__(self) -> None:
        if self.label not in SEEDED_MEMBER_LABELS:
            raise ValueError("prestate facts label is outside the seeded universe")
        _require_hash(self.member_identity, "member_identity")
        _require_hash(self.prestate_root, "prestate_root")
        _require_hash(self.occupancy_root, "occupancy_root")
        _require_hash(self.selected_binding_root, "selected_binding_root")
        if type(self.affected_work_id) is not str or not self.affected_work_id:
            raise ValueError("affected_work_id must be non-empty text")
        if type(self.detail) is not str or not self.detail.strip() or len(self.detail) > 400:
            raise ValueError("prestate detail must be non-empty text of at most 400 characters")
        if self.disposition is FinlandMemberPrestateDisposition.VERIFIED:
            if (
                self.resolved_path is None
                or self.target_subtree_hash is None
                or self.occupancy_class is None
            ):
                raise ValueError("verified prestate requires occupancy and selected binding")
            expected_occupancy = occupancy_root_from_fields(
                label=self.label,
                affected_work_id=self.affected_work_id,
                occupancy_class=self.occupancy_class,
                resolved_path=self.resolved_path,
            )
            if self.occupancy_root != expected_occupancy:
                raise ValueError("occupancy root does not close the occupancy fields")
            expected_binding = selected_binding_root_from_fields(
                label=self.label,
                affected_work_id=self.affected_work_id,
                declared_target_path=self.declared_target_path,
                resolved_path=self.resolved_path,
                target_subtree_hash=self.target_subtree_hash,
            )
            if self.selected_binding_root != expected_binding:
                raise ValueError("selected binding root does not close the binding fields")
        object.__setattr__(
            self,
            "facts_root",
            leaf_hash(
                _PRESTATE_DOMAIN,
                {
                    "label": self.label,
                    "member_identity": self.member_identity,
                    "affected_work_id": self.affected_work_id,
                    "declared_target_path": _path_json(self.declared_target_path),
                    "resolved_path": (
                        None if self.resolved_path is None else _path_json(self.resolved_path)
                    ),
                    "target_subtree_hash": self.target_subtree_hash,
                    "prestate_root": self.prestate_root,
                    "occupancy_class": (
                        None if self.occupancy_class is None else self.occupancy_class.value
                    ),
                    "occupancy_root": self.occupancy_root,
                    "selected_binding_root": self.selected_binding_root,
                    "disposition": self.disposition.value,
                    "detail": self.detail,
                },
            ),
        )

    @property
    def authorizes_mutation(self) -> bool:
        return False


def _residual_facts(
    *,
    member: FinlandAmendmentMemberEffect,
    affected_work_id: str,
    declared_target_path: tuple[tuple[str, str], ...],
    prestate_root: str,
    disposition: FinlandMemberPrestateDisposition,
    detail: str,
) -> FinlandMemberExactPrestateFacts:
    return FinlandMemberExactPrestateFacts(
        label=member.label,
        member_identity=member.member_identity,
        affected_work_id=affected_work_id,
        declared_target_path=declared_target_path,
        resolved_path=None,
        target_subtree_hash=None,
        prestate_root=prestate_root,
        occupancy_class=None,
        occupancy_root=_ZERO_HASH,
        selected_binding_root=_ZERO_HASH,
        disposition=disposition,
        detail=detail[:400],
    )


def build_finland_member_exact_prestate(
    *,
    member: FinlandAmendmentMemberEffect,
    affected_work_id: str,
    affected_tree: IRNode | None,
) -> FinlandMemberExactPrestateFacts:
    """Bind one closed member to unique occupancy and selected binding."""

    if type(member) is not FinlandAmendmentMemberEffect:
        raise TypeError("member must be exactly FinlandAmendmentMemberEffect")
    if type(affected_work_id) is not str or not affected_work_id:
        raise ValueError("affected_work_id must be non-empty text")
    declared_target_path = _declared_target_path(member)
    if type(affected_tree) is not IRNode:
        return _residual_facts(
            member=member,
            affected_work_id=affected_work_id,
            declared_target_path=declared_target_path,
            prestate_root=_ZERO_HASH,
            disposition=FinlandMemberPrestateDisposition.PRESTATE_UNAVAILABLE,
            detail="immediate affected tree is unavailable",
        )
    digest = structural_subtree_hash(affected_tree)
    if type(digest) is not str or not digest:
        return _residual_facts(
            member=member,
            affected_work_id=affected_work_id,
            declared_target_path=declared_target_path,
            prestate_root=_ZERO_HASH,
            disposition=FinlandMemberPrestateDisposition.PRESTATE_UNAVAILABLE,
            detail="immediate prestate root is unavailable",
        )
    prestate_root = _hash_digest(digest)
    matches = [
        (path, node)
        for path, node in _iter_section_nodes(affected_tree)
        if str(node.label or "") == member.label
    ]
    if not matches:
        return _residual_facts(
            member=member,
            affected_work_id=affected_work_id,
            declared_target_path=declared_target_path,
            prestate_root=prestate_root,
            disposition=FinlandMemberPrestateDisposition.ABSENT,
            detail="no unique occupied section matches the member label",
        )
    if len(matches) != 1:
        return _residual_facts(
            member=member,
            affected_work_id=affected_work_id,
            declared_target_path=declared_target_path,
            prestate_root=prestate_root,
            disposition=FinlandMemberPrestateDisposition.AMBIGUOUS,
            detail="occupied section matching the member label is not unique",
        )
    resolved_path, target_node = matches[0]
    if _node_kind(target_node) != "section":
        return _residual_facts(
            member=member,
            affected_work_id=affected_work_id,
            declared_target_path=declared_target_path,
            prestate_root=prestate_root,
            disposition=FinlandMemberPrestateDisposition.OCCUPANCY_MISMATCH,
            detail="matched node is not a section occupancy",
        )
    target_digest = structural_subtree_hash(target_node)
    if type(target_digest) is not str or not target_digest:
        return _residual_facts(
            member=member,
            affected_work_id=affected_work_id,
            declared_target_path=declared_target_path,
            prestate_root=prestate_root,
            disposition=FinlandMemberPrestateDisposition.PRESTATE_UNAVAILABLE,
            detail="selected target subtree hash is unavailable",
        )
    occupancy_class = OccupancyClass.SUBSTANTIVE
    target_subtree_hash = _hash_digest(target_digest)
    return FinlandMemberExactPrestateFacts(
        label=member.label,
        member_identity=member.member_identity,
        affected_work_id=affected_work_id,
        declared_target_path=declared_target_path,
        resolved_path=resolved_path,
        target_subtree_hash=target_subtree_hash,
        prestate_root=prestate_root,
        occupancy_class=occupancy_class,
        occupancy_root=occupancy_root_from_fields(
            label=member.label,
            affected_work_id=affected_work_id,
            occupancy_class=occupancy_class,
            resolved_path=resolved_path,
        ),
        selected_binding_root=selected_binding_root_from_fields(
            label=member.label,
            affected_work_id=affected_work_id,
            declared_target_path=declared_target_path,
            resolved_path=resolved_path,
            target_subtree_hash=target_subtree_hash,
        ),
        disposition=FinlandMemberPrestateDisposition.VERIFIED,
        detail="exact prestate, occupancy, and selected binding are closed",
    )


def build_finland_member_exact_prestates(
    *,
    members: tuple[FinlandAmendmentMemberEffect, ...],
    affected_work_id: str,
    affected_tree: IRNode | None,
) -> tuple[FinlandMemberExactPrestateFacts, ...] | None:
    """Build source-order prestates, or None when the affected tree is absent."""

    if type(affected_tree) is not IRNode:
        return None
    if type(members) is not tuple or len(members) != 2:
        raise ValueError("exact prestates require the two seeded members")
    return tuple(
        build_finland_member_exact_prestate(
            member=member,
            affected_work_id=affected_work_id,
            affected_tree=affected_tree,
        )
        for member in members
    )
