"""Proof-directed Finland timeline-export authorization."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Literal
from collections.abc import Sequence

from lawvm.contracts import WireValue
from lawvm.core.payload_surface import TargetUnitKind
from lawvm.core.semantic_types import FacetKind

if TYPE_CHECKING:
    from lawvm.finland.ops import ResolvedOp


class TimelineExportMode(StrEnum):
    """How a group of resolved Finland ops should be exported to timelines."""

    EXACT_DESCENDANT_OPS = "exact_descendant_ops"
    RECEIPT_DIRECTED_OPS = "receipt_directed_ops"
    NO_EXPORT = "no_export"


TIMELINE_EXPORT_ADDRESS_IDENTITY_UNSUPPORTED_REASON = (
    "timeline_export_address_identity_unsupported"
)


@dataclass(frozen=True, slots=True)
class TimelineExportPlan:
    """Typed proof summary for replay-product timeline export."""

    mode: TimelineExportMode
    reasons: tuple[str, ...] = ()
    exact_descendant_targets: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "mode": self.mode.value,
            "reasons": list(self.reasons),
            "exact_descendant_targets": list(self.exact_descendant_targets),
        }


@dataclass(frozen=True, slots=True)
class ExactDescendantTarget:
    """One FI typed target narrow enough for descendant-only timeline export."""

    kind: Literal[
        "subsection",
        "item",
        "subitem",
        "intro",
        "section_intro",
        "heading",
    ]
    subsection_label: str = ""
    item_label: str = ""
    subitem_label: str = ""
    target_id: str = ""


@dataclass(frozen=True, slots=True)
class TimelineExportMemberPartition:
    """Set-exact address-identity partition for one apply group.

    An unsupported facet on one member cannot erase independently projectable
    peers.  The unsupported member remains a localized typed refusal while the
    supported population continues through its own proof lanes.
    """

    supported: tuple["ResolvedOp", ...]
    unsupported_address_identity: tuple["ResolvedOp", ...]

    def __post_init__(self) -> None:
        members = (*self.supported, *self.unsupported_address_identity)
        if len({id(member) for member in members}) != len(members):
            raise ValueError(
                "timeline export member partition contains a duplicate member"
            )


def partition_timeline_export_members(
    group_rops: Sequence["ResolvedOp"],
) -> TimelineExportMemberPartition:
    """Account every member as supported or address-identity unsupported."""

    supported: list[ResolvedOp] = []
    unsupported: list[ResolvedOp] = []
    for rop in group_rops:
        (
            unsupported
            if has_unsupported_timeline_address_identity(rop)
            else supported
        ).append(rop)
    partition = TimelineExportMemberPartition(
        supported=tuple(supported),
        unsupported_address_identity=tuple(unsupported),
    )
    if len(partition.supported) + len(
        partition.unsupported_address_identity
    ) != len(group_rops):
        raise RuntimeError("timeline export member partition lost an input")
    return partition


@dataclass(frozen=True, slots=True)
class ExactDescendantRenumberPartition:
    """Typed action-family partition for a mixed exact/migration group.

    Exact descendant writes and RENUMBER writes have different proof owners.
    Keeping the partition explicit prevents a migration member from demoting a
    source-owned child to a broad parent snapshot.  ``other`` is deliberately
    retained so callers can stay on the conservative receipt-directed lane
    whenever a third action family is present.
    """

    exact_descendant: tuple["ResolvedOp", ...]
    renumber: tuple["ResolvedOp", ...]
    other: tuple["ResolvedOp", ...]

    def __post_init__(self) -> None:
        members = (*self.exact_descendant, *self.renumber, *self.other)
        if len({id(member) for member in members}) != len(members):
            raise ValueError(
                "exact/renumber timeline partition contains a duplicate member"
            )

    @property
    def is_mixed_exact_renumber(self) -> bool:
        return bool(self.exact_descendant) and bool(self.renumber) and not self.other


def partition_exact_descendant_and_renumber_members(
    group_rops: Sequence["ResolvedOp"],
) -> ExactDescendantRenumberPartition:
    """Partition exact descendant actions from typed migration actions.

    This is an action-family decision only; it does not authorize a row.  Each
    resulting subset must still pass its own receipt/audit/exact-state proof.
    """

    exact: list[ResolvedOp] = []
    renumber: list[ResolvedOp] = []
    other: list[ResolvedOp] = []
    for rop in group_rops:
        if rop.is_renumber_action:
            renumber.append(rop)
        elif (
            resolve_exact_descendant_target(rop) is not None
            and rop.resolved_action_type in {"REPLACE", "INSERT", "REPEAL"}
        ):
            exact.append(rop)
        else:
            other.append(rop)
    partition = ExactDescendantRenumberPartition(
        exact_descendant=tuple(exact),
        renumber=tuple(renumber),
        other=tuple(other),
    )
    if sum(
        len(members)
        for members in (
            partition.exact_descendant,
            partition.renumber,
            partition.other,
        )
    ) != len(group_rops):
        raise RuntimeError("exact/renumber timeline partition lost an input")
    return partition


def resolve_exact_descendant_target(
    rop: "ResolvedOp",
) -> ExactDescendantTarget | None:
    address = rop.resolved_target_address
    subsection = str(rop.resolved_target_subsection_label or "").strip()
    item = str(rop.resolved_target_item_label or "").strip()
    subitem = str(rop.resolved_target_subitem_label or "").strip()
    if (
        address is None
        or not address.path
        or address.root is not None
        or bool(address.ordinals)
    ):
        return None
    if (
        address.special is FacetKind.HEADING
        and rop.resolved_target_special == "otsikko"
        and rop.resolved_action_type == "REPLACE"
        and not subsection
        and not item
        and address.path[-1][0] == "section"
    ):
        return ExactDescendantTarget(
            kind="heading",
            target_id=f"{address.path}/heading:",
        )
    if (
        address.special is FacetKind.INTRO
        and rop.resolved_target_special == "johd"
        and rop.resolved_action_type == "REPLACE"
        and not subsection
        and not item
        and address.path[-1][0] == "section"
    ):
        return ExactDescendantTarget(
            kind="section_intro",
            target_id=f"{address.path}/section_intro:",
        )
    if not subsection:
        return None
    if (
        address.special is FacetKind.INTRO
        and rop.resolved_target_special == "johd"
        and rop.resolved_action_type == "REPLACE"
        and not item
        and address.path[-1] == ("subsection", subsection)
    ):
        return ExactDescendantTarget(
            kind="intro",
            subsection_label=subsection,
            target_id=f"{address.path}/intro:",
        )
    if (
        address.special is not None
        or rop.resolved_target_special is not None
    ):
        return None
    if item:
        if subitem:
            # The late FI compatibility waist exposes a combined item label
            # (e.g. ``32``) for legacy executors, while the resolved legal
            # address remains the authoritative ``item:3/subitem:2`` path.
            # Export must consume that typed path directly; splitting the
            # combined projection would re-derive identity from a lossy field.
            address_item = next(
                (
                    label
                    for kind, label in reversed(address.path)
                    if kind == "item"
                ),
                "",
            )
            if (
                not address_item
                or address.path[-2:] != (
                    ("item", address_item),
                    ("subitem", subitem),
                )
            ):
                return None
            return ExactDescendantTarget(
                kind="subitem",
                subsection_label=subsection,
                item_label=address_item,
                subitem_label=subitem,
                target_id=str(address),
            )
        if address.path[-1] != ("item", item):
            return None
        return ExactDescendantTarget(
            kind="item",
            subsection_label=subsection,
            item_label=item,
            target_id=str(address),
        )
    if (
        not rop.targets_subsection_only()
        or address.path[-1] != ("subsection", subsection)
    ):
        return None
    return ExactDescendantTarget(
        kind="subsection",
        subsection_label=subsection,
        target_id=str(address),
    )


def classify_timeline_export_plan(
    group_rops: Sequence["ResolvedOp"],
    *,
    target_unit_kind: TargetUnitKind,
) -> TimelineExportPlan:
    """Classify the strongest export plan justified by typed op witnesses.

    The classifier is intentionally conservative:

    - exact descendant operations export only their typed descendant rows;
    - whole-unit writes require the existing receipt/audit/path-state lane;
    - temporary status never widens descendant authority to the parent.
    """
    rops = tuple(group_rops)
    if not rops:
        return TimelineExportPlan(
            TimelineExportMode.NO_EXPORT,
            reasons=("empty_group",),
        )

    if any(
        has_unsupported_timeline_address_identity(rop)
        for rop in rops
    ):
        return TimelineExportPlan(
            TimelineExportMode.NO_EXPORT,
            reasons=(
                TIMELINE_EXPORT_ADDRESS_IDENTITY_UNSUPPORTED_REASON,
            ),
        )

    descendant_targets = tuple(
        target.target_id
        if (target := resolve_exact_descendant_target(rop)) is not None
        else ""
        for rop in rops
    )
    if (
        target_unit_kind == "section"
        and all(descendant_targets)
        and all(_is_supported_descendant_action(rop) for rop in rops)
    ):
        return TimelineExportPlan(
            TimelineExportMode.EXACT_DESCENDANT_OPS,
            reasons=("typed_exact_descendant_targets",),
            exact_descendant_targets=descendant_targets,
        )

    return TimelineExportPlan(
        TimelineExportMode.RECEIPT_DIRECTED_OPS,
        reasons=("requires_landed_receipt_audit_and_path_state",),
    )


def _is_supported_descendant_action(rop: "ResolvedOp") -> bool:
    return rop.resolved_action_type in {"REPLACE", "INSERT", "REPEAL"}


def has_unsupported_timeline_address_identity(
    rop: "ResolvedOp",
) -> bool:
    target = rop.resolved_target_address
    destination = rop.resolved_destination_address
    exact_target = resolve_exact_descendant_target(rop)
    exact_intro = (
        exact_target is not None
        and exact_target.kind in {"intro", "section_intro"}
    )
    exact_heading = (
        exact_target is not None
        and exact_target.kind == "heading"
    )
    landed_heading_insert = (
        rop.resolved_action_type == "INSERT"
        and target is not None
        and target.special is FacetKind.HEADING
        and bool(target.path)
        and target.path[-1][0] == "section"
    )
    return (
        (
            rop.resolved_target_special is not None
            or (
                target is not None
                and target.special is not None
            )
        )
        and not exact_intro
        and not exact_heading
        and not landed_heading_insert
    ) or (
        target is not None
        and (
            target.root is not None
            or bool(target.ordinals)
        )
    ) or (
        destination is not None
        and (
            destination.special is not None
            or destination.root is not None
            or bool(destination.ordinals)
        )
    )
