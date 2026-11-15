"""Replay occupancy type definitions for addressable legal provisions.

Typed enumeration of slot states and operation transitions used by the
replay layer when it wants to *describe* what an operation expects or
produces. Finland uses the table in three deliberately distinct ways:
ordinary permissive replay emits observations; strict apply records a
blocking authority finding for an invalid landed transition; and the FI
promotion runner emits an evidence-only pre-apply check after the
frontend-local policy owner has classified named exceptions. None of these
uses makes this table replay authority by itself.

So this module owns the shared operation-level occupancy policy and replay
transition table. The policy is still evidence/contract data rather than a
portable replay permit: a frontend must bind it to its exact operation and
state before an apply decision can consume it.

Current consumers:
- `src/lawvm/finland/apply_policy.py` — observational-only
- `src/lawvm/core/canonical_intent.py` — re-exports the canonical
  `OccupancyPolicy` contract (with `primary_expected_from`, `allowed_from`,
  `result`) for typed execution intents

Other frontends (Estonia, UK) carry their own tombstone / repeal
handling independently of this module. Norway and Sweden do not model
slot occupancy at all.

Promotion to a uniform enforcement surface still requires each frontend to
thread its replay through an occupancy-aware gate and to keep jurisdiction-local
tombstone exceptions explicit. The former two-type split is closed: canonical
intent and replay now share this module's policy class.

See `notes/OCCUPANCY_RESOLUTION_2026-04-15.md` for the investigation
that produced this downgrade.

API tier
--------
Typed vocabulary, not standalone replay authority. Frontends that need
replay-time enforcement must layer their named policy and exception rules
on top of tree_ops invariants; this module cannot by itself decide whether
a jurisdiction-local transition is legally applicable.
"""

from dataclasses import dataclass
from enum import Enum
from typing import override

class OccupancyAction(Enum):
    """Actions that cause occupancy transitions.

    These are the operations that change the occupancy state of a slot.
    Each member's .value matches the string used in VALID_TRANSITIONS.
    """

    REPLACE = "replace"
    INSERT = "insert"
    REPEAL = "repeal"
    REENACT = "reenact"

    @override
    def __str__(self) -> str:
        return self.value


class OccupancyClass(Enum):
    """What kind of content occupies an addressable slot."""

    ABSENT = "absent"  # never existed or not yet created
    SUBSTANTIVE = "substantive"  # live content
    TOMBSTONE = "tombstone"  # repealed, preserves addressability
    SCAFFOLD = "scaffold"  # temporary placeholder for ordering


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SlotIdentity:
    """Exact identity of an addressable slot in a statute.

    Replay identity is:
    - exact parent path
    - exact kind (section, subsection, item)
    - exact normalized label

    Separate from identity:
    - ordered sibling family (14a, 14b, 14c)
    - stem family (14, 14a)
    - presentation range family (14a-14c) — rendering only
    """

    parent_path: tuple[str, ...]
    kind: str
    label: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class SlotState:
    """Current state of an addressable slot."""

    identity: SlotIdentity
    occupancy: OccupancyClass
    last_modified_by: str | None = None  # amendment ID
    tombstone_text: str | None = None  # e.g. "82 a § on kumottu L:lla 13.11.2020/766"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OccupancyTransition:
    """A valid occupancy transition caused by an operation.

    Not all transitions are valid:
    - REPLACE: SUBSTANTIVE -> SUBSTANTIVE (content update)
    - INSERT: ABSENT -> SUBSTANTIVE (new content)
    - REPEAL: SUBSTANTIVE -> TOMBSTONE (preserves address)
    - REENACT: TOMBSTONE -> SUBSTANTIVE (reinstatement)
    """

    from_state: OccupancyClass
    to_state: OccupancyClass
    action: OccupancyAction


# This is the canonical operation-level occupancy contract.  It lives beside
# ``VALID_TRANSITIONS`` so the transition vocabulary and the richer
# expected/allowed/result policy cannot silently fork in another module.
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OccupancyPolicy:
    """Typed occupancy contract for one legal operation.

    ``primary_expected_from`` names the normal source occupancy;
    ``allowed_from`` names explicitly permitted alternatives; ``result`` is
    the resulting occupancy.  The class is defined in this module because it
    is the shared vocabulary owner for both canonical intent and replay
    transition validation.  Jurisdiction-local exceptions may still classify
    a transition before this policy is consumed, but they must not invent a
    second policy type.
    """

    primary_expected_from: frozenset[OccupancyClass]
    allowed_from: frozenset["OccupancyClass"]
    result: OccupancyClass

    def __post_init__(self) -> None:
        if not self.primary_expected_from <= self.allowed_from:
            raise ValueError(
                "primary_expected_from must be a subset of allowed_from"
            )

    @staticmethod
    def fresh_insert() -> "OccupancyPolicy":  # pep649-forward-ref: runtime-name
        """New content in a slot that has never existed."""
        return OccupancyPolicy(
            primary_expected_from=frozenset({OccupancyClass.ABSENT}),
            allowed_from=frozenset({OccupancyClass.ABSENT}),
            result=OccupancyClass.SUBSTANTIVE,
        )

    @staticmethod
    def reenact_insert() -> "OccupancyPolicy":  # pep649-forward-ref: runtime-name
        """Reinstatement of a repealed slot (or cleanup of a scaffold)."""
        return OccupancyPolicy(
            primary_expected_from=frozenset({OccupancyClass.TOMBSTONE}),
            allowed_from=frozenset(
                {
                    OccupancyClass.ABSENT,
                    OccupancyClass.TOMBSTONE,
                    OccupancyClass.SCAFFOLD,
                }
            ),
            result=OccupancyClass.SUBSTANTIVE,
        )

    @staticmethod
    def same_slot_replace() -> "OccupancyPolicy":  # pep649-forward-ref: runtime-name
        """Ordinary content update of a live node."""
        return OccupancyPolicy(
            primary_expected_from=frozenset({OccupancyClass.SUBSTANTIVE}),
            allowed_from=frozenset({OccupancyClass.SUBSTANTIVE}),
            result=OccupancyClass.SUBSTANTIVE,
        )

    @staticmethod
    def repeal_to_tombstone() -> "OccupancyPolicy":  # pep649-forward-ref: runtime-name
        """Repeal a live slot, retaining an addressable tombstone."""
        return OccupancyPolicy(
            primary_expected_from=frozenset({OccupancyClass.SUBSTANTIVE}),
            allowed_from=frozenset(
                {OccupancyClass.SUBSTANTIVE, OccupancyClass.TOMBSTONE}
            ),
            result=OccupancyClass.TOMBSTONE,
        )


# Valid transitions: (action, from_occupancy) -> to_occupancy
VALID_TRANSITIONS: dict[tuple[OccupancyAction, OccupancyClass], OccupancyClass] = {
    (OccupancyAction.REPLACE, OccupancyClass.SUBSTANTIVE): OccupancyClass.SUBSTANTIVE,
    (OccupancyAction.INSERT, OccupancyClass.ABSENT): OccupancyClass.SUBSTANTIVE,
    (OccupancyAction.INSERT, OccupancyClass.TOMBSTONE): OccupancyClass.SUBSTANTIVE,  # reenactment
    (OccupancyAction.INSERT, OccupancyClass.SCAFFOLD): OccupancyClass.SUBSTANTIVE,  # scaffold cleanup
    (OccupancyAction.REPEAL, OccupancyClass.SUBSTANTIVE): OccupancyClass.TOMBSTONE,
    (OccupancyAction.REPEAL, OccupancyClass.TOMBSTONE): OccupancyClass.TOMBSTONE,  # idempotent repeal
}


class InvalidOccupancyTransition(ValueError):
    """Raised when an operation is attempted on a slot with incompatible occupancy."""

    pass


def validate_transition(action: OccupancyAction, current: OccupancyClass) -> OccupancyClass:
    """Check if a proposed operation is valid given current occupancy.

    Args:
        action: The operation being applied — one of OccupancyAction members.
        current: The current occupancy class of the target slot.

    Returns:
        The resulting OccupancyClass if the transition is valid.

    Raises:
        InvalidOccupancyTransition: If the (action, current) pair is not permitted.
    """
    key = (action, current)
    if key not in VALID_TRANSITIONS:
        raise InvalidOccupancyTransition(
            f"Action '{action.value}' is not valid on a slot with occupancy {current.value!r}. "
            f"Valid transitions for '{action.value}': "
            + ", ".join(
                f"{from_occ.value} -> {to_occ.value}"
                for (act, from_occ), to_occ in VALID_TRANSITIONS.items()
                if act == action
            )
        )
    return VALID_TRANSITIONS[key]
