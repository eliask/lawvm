"""Neutral, proof-carrying atomic sibling-range migration carriers.

This module owns the shared semantic waist for a bounded batch of same-parent
relabels.  A frontend still has to prove that its source language means a
range migration and must construct the exact source/destination steps.  Core
only validates the address shape and provides the copy-on-write atomic tree
operation; it does not infer ranges from prose, labels, or rendered text.
"""

from dataclasses import dataclass
from typing import ClassVar, Literal, NamedTuple

from collections.abc import Callable

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    require_exact_legal_address_projection,
)
from lawvm.substrate.canonical_json import JsonValue

RANGE_MIGRATION_RULE_ID = "core.range_migration.atomic_sibling_relabel.v1"
RangeMigrationStatus = Literal["applied", "blocked"]


def _address_projection(
    address: LegalAddress,
    _validate_address: Callable[[LegalAddress], LegalAddress] = (
        require_exact_legal_address_projection
    ),
) -> dict[str, JsonValue]:
    address = _validate_address(address)
    return {
        "root": address.root,
        "path": [[kind, label] for kind, label in address.path],
        "ordinals": [[index, ordinal] for index, ordinal in address.ordinals],
    }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RangeMigrationStep:
    """One exact source-address to destination-address relabel."""

    source: LegalAddress
    destination: LegalAddress

    def __post_init__(self) -> None:
        if type(self.source) is not LegalAddress:
            raise TypeError("RangeMigrationStep.source must be exactly LegalAddress")
        if type(self.destination) is not LegalAddress:
            raise TypeError(
                "RangeMigrationStep.destination must be exactly LegalAddress"
            )
        if not self.source.path or not self.destination.path:
            raise ValueError("range migration addresses must have non-empty paths")
        if self.source.root != self.destination.root:
            raise ValueError("range migration source and destination roots must match")
        if self.source.special is not None or self.destination.special is not None:
            raise ValueError("range migration does not accept special addresses")
        if len(self.source.path) != len(self.destination.path):
            raise ValueError("range migration source and destination depths must match")
        if self.source.path[:-1] != self.destination.path[:-1]:
            raise ValueError(
                "range migration is same-parent only; use MOVE for reparenting"
            )
        if _parent_signature(self.source) != _parent_signature(self.destination):
            raise ValueError(
                "range migration source and destination parent ordinals must match"
            )
        if self.source.path[-1][0] != self.destination.path[-1][0]:
            raise ValueError("range migration source and destination kinds must match")
        if self.source.path == self.destination.path:
            raise ValueError("range migration step must change its address")

    def as_dict(
        self,
        _project_address: Callable[[LegalAddress], dict[str, JsonValue]] = (
            _address_projection
        ),
    ) -> dict[str, JsonValue]:
        return {
            "source": _project_address(self.source),
            "destination": _project_address(self.destination),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RangeMigrationSpec:
    """An atomic set of exact same-parent relabel steps.

    The carrier is descriptive until a frontend's phase-local admission and
    the core apply seam validate it against the exact before-state.  It is not
    a portable execution permit.
    """

    steps: tuple[RangeMigrationStep, ...]
    rule_id: str = RANGE_MIGRATION_RULE_ID
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "steps", tuple(self.steps))
        if not self.steps:
            raise ValueError("RangeMigrationSpec.steps must be non-empty")
        if any(type(step) is not RangeMigrationStep for step in self.steps):
            raise TypeError("RangeMigrationSpec.steps must contain RangeMigrationStep")
        if type(self.rule_id) is not str or self.rule_id != RANGE_MIGRATION_RULE_ID:
            raise ValueError("RangeMigrationSpec.rule_id is core-owned and fixed")
        sources = tuple(step.source for step in self.steps)
        destinations = tuple(step.destination for step in self.steps)
        if len(set(sources)) != len(sources):
            raise ValueError("range migration sources must be unique")
        if len(set(destinations)) != len(destinations):
            raise ValueError("range migration destinations must be unique")
        parent_signatures = {
            _parent_signature(step.source)
            for step in self.steps
        } | {
            _parent_signature(step.destination)
            for step in self.steps
        }
        if len(parent_signatures) != 1:
            raise ValueError("all range migration steps must share one parent")

    @property
    def source_addresses(self) -> tuple[LegalAddress, ...]:
        return tuple(step.source for step in self.steps)

    @property
    def destination_addresses(self) -> tuple[LegalAddress, ...]:
        return tuple(step.destination for step in self.steps)

    def as_dict(
        self,
        _project_step: Callable[
            [RangeMigrationStep], dict[str, JsonValue]
        ] = RangeMigrationStep.as_dict,
    ) -> dict[str, JsonValue]:
        return {
            "schema_version": "lawvm.core.range_migration.v1",
            "rule_id": self.rule_id,
            "steps": [_project_step(step) for step in self.steps],
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RangeMigrationApplyResult:
    """Typed result of the core copy-on-write range operation."""

    status: RangeMigrationStatus
    node: IRNode | None = None
    reason_code: str = ""
    detail: str = ""

    def __post_init__(self) -> None:
        if self.status not in {"applied", "blocked"}:
            raise ValueError("RangeMigrationApplyResult.status is invalid")
        if self.status == "applied" and self.node is None:
            raise ValueError("an applied range migration must return a node")
        if self.status == "blocked" and self.node is not None:
            raise ValueError("a blocked range migration must not return a node")
        if type(self.reason_code) is not str or type(self.detail) is not str:
            raise TypeError("range migration result diagnostics must be text")
        if self.status == "blocked" and (not self.reason_code or not self.detail):
            raise ValueError("blocked range migration requires typed diagnostics")


class _ParentSignature(NamedTuple):
    root: str | None
    path: tuple[tuple[str, str], ...]
    ordinals: tuple[tuple[int, int], ...]


def _parent_signature(address: LegalAddress) -> _ParentSignature:
    parent_depth = len(address.path) - 1
    return _ParentSignature(
        address.root,
        address.path[:-1],
        tuple(
            (index, ordinal)
            for index, ordinal in address.ordinals
            if index < parent_depth
        ),
    )


__all__ = [
    "RANGE_MIGRATION_RULE_ID",
    "RangeMigrationApplyResult",
    "RangeMigrationSpec",
    "RangeMigrationStatus",
    "RangeMigrationStep",
]
