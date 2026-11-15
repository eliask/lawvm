"""Guard-liveness state classifier over hard/strict finding codes.

A *guard* is a finding code registered with blocking enforcement that is
supposed to fire from the production pipeline when its guarded state occurs.
The recurring bug shape (guard-liveness failure) is a guard that exists, is
registered, and passes isolated unit tests, but is *structurally unsatisfiable
from production* — no live production call site can put the guard into its
firing state, so it gives false assurance.

This module is the small typed core of the "guard-liveness coverage gate". It
classifies each hard/strict finding code into exactly one of three states:

* ``live_drill`` — a production fire-drill exists that drives a real production
  builder/pipeline into the guarded state and asserts the finding reaches its
  consumer-visible surface. The set of drilled codes lives with the drills
  themselves (``tests/test_fi_guard_liveness.py``) and is passed in.
* ``recorded_dead`` — the guard's emit site has NO production call site today;
  it is reachable only from tests/drills. The deadness is OWNED here (named
  reason) rather than left silent. ``recorded_dead`` is an owned deadness, NOT
  a fix and NOT a deletion: the gate function is real, but nothing in the
  production execution path reaches it yet.
* ``no_drill_yet`` — declared, consciously-maintained debt: a blocking code
  that is genuinely drillable from production but does not yet have a drill
  (carries an owner/reason + last-reviewed date in the allowlist).

HONESTY BOUNDARY (constructive-invariant pattern)
-------------------------------------------------
* This classifier ranges over ``{hard_fail, strict_fail}`` finding codes ONLY.
  Codes that block solely via registry role (violation/obligation) without
  hard/strict enforcement are out of range — the wider blocking-partition
  ratchet in ``tests/test_fi_guard_liveness.py`` owns those.
* ``live_drill`` proves the guard FIRES from production. It does NOT prove the
  guard is semantically correct, nor that its threshold/disposition is right.
* ``recorded_dead`` is an OWNED deadness, not a fix. It asserts only that no
  production call site reaches the emit site today, with a named reason.
* ``no_drill_yet`` is declared debt with an owner; it is not a claim that the
  guard cannot fire.
* This module never asserts "all guards fire". The whole point is to make the
  three states exhaustive and mutually exclusive so that no hard/strict guard
  is silently un-accounted.

API tier
--------
Stable typed classifier surface. The state data (drilled set, allowlist) is
owned by the guard-liveness drill suite and injected; only the
``RECORDED_DEAD`` owned-deadness registry and the partition logic live here.
"""

from dataclasses import dataclass
from typing import Literal
from collections.abc import Mapping

from lawvm.core.observation_registry import FINDING_REGISTRY, FindingSpec

GuardLivenessState = Literal["live_drill", "recorded_dead", "no_drill_yet"]


# ---------------------------------------------------------------------------
# Owned guard-liveness debt entry (shared exemption-store record)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class GuardLivenessDebtEntry:
    """One owned guard-liveness debt row: owned debt WITH a stated exit plan.

    Every exemption from a guard-liveness ratchet (``RECORDED_DEAD`` here, and
    ``NO_FIRE_DRILL_YET`` / ``_KNOWN_NO_PRODUCTION_EMIT`` in the FI drill suite)
    must name three things so the debt is a debt-with-an-exit-plan rather than a
    permanent silent whitelist:

    * ``owner`` — the dotted production module that owns the finding's emit site
      (who would wire the drill or the production call site to retire the debt).
    * ``reason`` — why the debt exists / why no drill (or no emit site) yet.
    * ``deletion_condition`` — the concrete condition that retires this entry
      (what has to happen to delete it).

    ``last_reviewed`` is an optional ISO-8601 date for stores that consciously
    re-review their debt (``NO_FIRE_DRILL_YET``); it stays ``None`` for stores
    that do not track a review date (``RECORDED_DEAD``).
    """

    owner: str
    reason: str
    deletion_condition: str
    last_reviewed: str | None = None


# Owned-dead guards are temporary debt, not a parking lot for prospective
# production checks.  The prior promotion-chain entries were deleted with their
# test-only emitters under AGENTS.md §2.6a.
RECORDED_DEAD: dict[str, GuardLivenessDebtEntry] = {}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class GuardLivenessClassification:
    """The exhaustive, mutually-exclusive three-state partition over hard/strict codes."""

    live_drill: frozenset[str]
    recorded_dead: frozenset[str]
    no_drill_yet: frozenset[str]
    # Hard/strict codes that landed in NONE of the three states (a silent gap):
    # the gate exists with no account. Must always be empty for a consistent gate.
    unaccounted: frozenset[str]
    # Hard/strict codes that landed in MORE than one state (overlap): the states
    # must be mutually exclusive. Must always be empty for a consistent gate.
    overlapping: frozenset[str]

    def is_consistent(self) -> bool:
        return not self.unaccounted and not self.overlapping


def hard_or_strict_codes(
    registry: Mapping[str, FindingSpec] = FINDING_REGISTRY,
) -> frozenset[str]:
    """Return the in-range finding codes: default_enforcement in {hard_fail, strict_fail}."""
    return frozenset(
        code
        for code, spec in registry.items()
        if spec.default_enforcement in ("hard_fail", "strict_fail")
    )


def classify_guard_liveness(
    *,
    live_drill_codes: frozenset[str] | set[str],
    no_drill_yet_codes: frozenset[str] | set[str],
    recorded_dead_codes: frozenset[str] | set[str] = frozenset(RECORDED_DEAD),
    registry: Mapping[str, FindingSpec] = FINDING_REGISTRY,
) -> GuardLivenessClassification:
    """Partition every hard/strict finding code into the three guard-liveness states.

    The drilled set and the debt allowlist are owned by the guard-liveness drill
    suite and injected here; ``recorded_dead_codes`` defaults to the owned
    deadness registry in this module. The classification restricts every input
    set to the in-range (hard/strict) codes, then computes which codes are
    unaccounted (in zero states) or overlapping (in more than one state). A
    consistent gate has both empty.
    """
    in_range = hard_or_strict_codes(registry)
    live = frozenset(live_drill_codes) & in_range
    dead = frozenset(recorded_dead_codes) & in_range
    debt = frozenset(no_drill_yet_codes) & in_range

    accounted = live | dead | debt
    unaccounted = in_range - accounted

    overlapping = frozenset(
        code
        for code in in_range
        if sum(1 for bucket in (live, dead, debt) if code in bucket) > 1
    )
    return GuardLivenessClassification(
        live_drill=live,
        recorded_dead=dead,
        no_drill_yet=debt,
        unaccounted=unaccounted,
        overlapping=overlapping,
    )
