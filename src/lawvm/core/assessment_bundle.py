"""Total comparison-universe accounting and reason-projection receipt custody.

Enumerate source and reference occurrences before matching. Account for each
comparison unit with exactly one terminal disposition, including unmatched,
ambiguous and incomplete enumerations. An emitting boundary chooses its wire
format and supplies any reason projection for receipt accounting.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from lawvm.core.projection_loss import ProjectionLossReceipt, ReasonProjection
from lawvm.core.source_document.disposition import (
    Disposition,
    Unresolved,
    UnresolvedReason,
    census_key,
)

__all__ = ["Occurrence", "MatchedOutcome", "UnitRecord", "UniverseAccount", "assess_universe"]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Occurrence:
    """One op-occurrence lowered from ONE side (source or reference) BEFORE matching.

    ``local_id`` is a stable side-local id UNIQUE within its side (the completeness anchor);
    ``match_key`` the canonical key the two sides are paired on (e.g. a homograph-folded
    target); ``action`` the op verb; ``payload`` the op body (``None`` for a body-less op such
    as a repeal); ``raw_ref`` the side's own native locator (never normalized toward the other
    side — carried so a resolver can re-derive from this side's own reading).
    """

    side: str  # "source | reference"
    local_id: str
    match_key: str
    action: str
    payload: str | None
    raw_ref: str = ""


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MatchedOutcome:
    """A resolver's verdict for ONE matched (source, reference) cell.

    ``disposition`` is the terminal lawvm disposition (a ``ReferenceExact`` ONLY when the cell
    is byte-identical under two independent lineages); ``fired_difference_classes`` the
    replayable comparator receipt — EMPTY iff the payloads were byte-identical (the sole
    ReferenceExact-eligible case), else the inert-fold classes that FIRED; ``candidate_payload``
    / ``reference_payload`` the two independently-read bodies a ReferenceExact cell binds as its
    candidate + (independent-lineage) reference claims.
    """

    disposition: Disposition
    fired_difference_classes: tuple[str, ...] = ()
    candidate_payload: str | None = None
    reference_payload: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UnitRecord:
    """One comparison UNIT: a stable id, its classification, and its ONE terminal disposition."""

    unit_id: str
    classification: str
    disposition: Disposition
    source_occ: Occurrence | None = None
    reference_occ: Occurrence | None = None
    fired_difference_classes: tuple[str, ...] = ()
    candidate_payload: str | None = None
    reference_payload: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class UniverseAccount:
    """The TOTAL account: every unit with exactly one disposition + the two enumeration receipts.

    ``reference_enumeration_complete`` records whether the reference lowering lane ENUMERATED
    SUCCESSFULLY. A ``False`` (a lane that FAILED, distinct from a lane that legitimately produced
    no occurrences) is a BLOCKING incomplete-enumeration condition: the account carries a typed
    ``Unresolved(CENSUS_INCOMPLETE)`` sentinel unit for that side and the coverage receipt marks the
    universe non-clean — a failed lane never yields an empty-success "total" universe that looks
    complete (soundness hole #5). The source lane has no such state: a source lowering either
    returns its occurrences (with typed sentinels for what it could not lower) or raises.
    """

    units: tuple[UnitRecord, ...]
    source_occurrences: tuple[Occurrence, ...]
    reference_occurrences: tuple[Occurrence, ...]
    source_lowering_id: str
    reference_lowering_id: str
    reference_enumeration_complete: bool = True

    def lawvm_census(self) -> dict[str, int]:
        """The lawvm-native HEADLINE census — counts keyed by :func:`census_key` (precise reasons)."""
        out: dict[str, int] = {}
        for u in self.units:
            k = census_key(u.disposition)
            out[k] = (out[k] if k in out else 0) + 1
        return out

    def unresolved_reasons(self) -> tuple[UnresolvedReason, ...]:
        """The precise LawVM reason of every ``Unresolved`` unit, in unit order."""

        return tuple(
            unit.disposition.reason
            for unit in self.units
            if isinstance(unit.disposition, Unresolved)
        )

    def projection_loss_receipts(
        self, projection: ReasonProjection
    ) -> tuple[ProjectionLossReceipt, ...]:
        """Projection-loss receipts the declared reason projection owes for this account."""

        return projection.receipts(self.unresolved_reasons())

    def projection_loss_receipts_root(self, projection: ReasonProjection) -> str:
        """Permutation-stable root over :meth:`projection_loss_receipts`."""

        return projection.receipts_root(self.unresolved_reasons())


def _group_by_key(
    occurrences: Sequence[Occurrence],
) -> tuple[dict[str, Occurrence], list[tuple[Occurrence, UnresolvedReason]]]:
    """Split one side into (representative-per-key, duplicate occurrences + typed reason).

    A key occupied by EXACTLY ONE occurrence gets that occurrence as its representative. A key
    occupied by MORE THAN ONE occurrence is an AMBIGUOUS locus: it gets **NO representative**, and
    EVERY colliding occurrence becomes a typed duplicate unit — so the whole ambiguous locus is
    poisoned and can never be silently first-wins-ed into a ``ReferenceExact`` representative
    (soundness hole #6). The typed reason distinguishes the two ambiguity shapes:

      * >1 DISTINCT action at the key   → ``WITHIN_SOURCE_CONTRADICTION`` (a self-contradictory
        witness, e.g. a REPLACE and a REPEAL of the same target);
      * several SAME-action occurrences → ``OWNERSHIP_CONFLICT`` (two readings claim the same
        locus — one-to-one ownership violated, so neither is location-trustworthy).

    Order-invariant: the classification depends only on the occurrence SET at each key, never on
    reading order, and no occurrence is elected representative by arriving first.
    """
    by_key: dict[str, list[Occurrence]] = {}
    for occ in occurrences:
        by_key.setdefault(occ.match_key, []).append(occ)
    reps: dict[str, Occurrence] = {}
    dups: list[tuple[Occurrence, UnresolvedReason]] = []
    for _key, occs in by_key.items():
        if len(occs) == 1:
            reps[occs[0].match_key] = occs[0]
            continue
        # An ambiguous locus (>1 occurrence at one key): NO representative — every colliding
        # occurrence is a typed duplicate unit, so a first same-action duplicate never becomes a
        # ReferenceExact representative and the whole locus is typed-unresolved.
        reason = (
            UnresolvedReason.WITHIN_SOURCE_CONTRADICTION
            if len({o.action for o in occs}) > 1
            else UnresolvedReason.OWNERSHIP_CONFLICT
        )
        for o in occs:
            dups.append((o, reason))
    return reps, dups


def assess_universe(
    source: Sequence[Occurrence],
    reference: Sequence[Occurrence],
    *,
    resolve_matched: Callable[[Occurrence, Occurrence], MatchedOutcome],
    source_lowering_id: str,
    reference_lowering_id: str,
    reference_enumeration_complete: bool = True,
    extra_units: Sequence[UnitRecord] = (),
) -> UniverseAccount:
    """Enumerate the COMPLETE comparison universe and assign every unit ONE terminal disposition.

    ``resolve_matched(source_occ, reference_occ)`` is the caller's matched-cell resolver (the
    only place equivalence/promotion is decided); it is invoked ONLY for a same-action matched
    pair. A resolver is total: it returns a typed disposition (e.g. ``Unresolved``) for every data
    condition and must not raise; an exception it raises is a defect and propagates unchanged.
    ``source_lowering_id`` / ``reference_lowering_id`` are recorded in the replayable enumeration
    receipts.

    Classification (every occurrence maps to EXACTLY ONE unit):

      * ``matched``          — a representative on both sides, SAME action → ``resolve_matched``;
      * ``kind_mismatch``    — a representative on both sides, DIFFERENT action → witness disagreement;
      * ``source_only``      — a representative only on the source side → witness disagreement
                               (the reference unit is missing);
      * ``reference_only``   — a representative only on the reference side → census incomplete
                               (the source unit is missing);
      * ``duplicate``        — a within-side duplicate/contradiction occurrence (typed, never merged).

    ``reference_enumeration_complete`` — ``False`` marks a reference lane whose lowering FAILED
    (never merely empty). It contributes a BLOCKING typed ``Unresolved(CENSUS_INCOMPLETE)``
    sentinel unit (``enumeration:reference``), so a failed reference lane yields a
    visibly-incomplete universe rather than an empty-success "total" (soundness hole #5).

    ``extra_units`` are caller-supplied PRE-TYPED terminal units for op/clause candidates the
    lowering DETECTED but could NOT turn into a comparable op-occurrence — an enacting-clause span
    that lowered to no op (an unsupported construction), an op whose structural target could not be
    resolved (a targetless op). Rather than DROPPING such a
    candidate (which would silently shrink the denominator — the universal-census hole this closes),
    the caller mints it as a typed ``Unresolved`` unit and passes it here; it joins the account
    verbatim, so every detected candidate is inventoried and the census stays a TOTAL denominator.
    Each ``extra_units`` id must be unique and disjoint from the ``unit:``/``dup:``/``enumeration:``
    ids (the caller namespaces them, e.g. ``drop:source:targetless_op:<hash>``).
    """
    source_reps, source_dups = _group_by_key(source)
    reference_reps, reference_dups = _group_by_key(reference)

    units: list[UnitRecord] = list(extra_units)
    if not reference_enumeration_complete:
        units.append(
            UnitRecord(
                unit_id="enumeration:reference",
                classification="enumeration_incomplete",
                disposition=Unresolved(
                    reason=UnresolvedReason.CENSUS_INCOMPLETE,
                    required_action="reprocess_reference_lowering",
                ),
            )
        )
    for key in sorted(set(source_reps) | set(reference_reps)):
        s = source_reps.get(key)
        r = reference_reps.get(key)
        unit_id = f"unit:{key}"
        if s is not None and r is not None and s.action == r.action:
            outcome = resolve_matched(s, r)
            units.append(
                UnitRecord(
                    unit_id=unit_id,
                    classification="matched",
                    disposition=outcome.disposition,
                    source_occ=s,
                    reference_occ=r,
                    fired_difference_classes=outcome.fired_difference_classes,
                    candidate_payload=outcome.candidate_payload,
                    reference_payload=outcome.reference_payload,
                )
            )
        elif s is not None and r is not None:
            units.append(
                UnitRecord(
                    unit_id=unit_id,
                    classification="kind_mismatch",
                    disposition=Unresolved(
                        reason=UnresolvedReason.WITNESS_DISAGREEMENT,
                        required_action="adjudicate_op_kind",
                    ),
                    source_occ=s,
                    reference_occ=r,
                )
            )
        elif s is not None:
            units.append(
                UnitRecord(
                    unit_id=unit_id,
                    classification="source_only",
                    disposition=Unresolved(
                        reason=UnresolvedReason.WITNESS_DISAGREEMENT,
                        required_action="confirm_reference_omission",
                    ),
                    source_occ=s,
                )
            )
        else:
            units.append(
                UnitRecord(
                    unit_id=unit_id,
                    classification="reference_only",
                    disposition=Unresolved(
                        reason=UnresolvedReason.CENSUS_INCOMPLETE,
                        required_action="recover_source_unit",
                    ),
                    reference_occ=r,
                )
            )

    # Duplicate unit ids derive from the occurrence's STABLE (non-positional) local id; two
    # byte-identical twin occurrences share a local id, so an ordinal suffix (stable because
    # identical twins are interchangeable) keeps their unit ids distinct without reintroducing a
    # positional index.
    dup_ordinal: dict[tuple[str, str], int] = {}
    for occ, reason in (*source_dups, *reference_dups):
        dup_key = (occ.side, occ.local_id)
        n = dup_ordinal[dup_key] if dup_key in dup_ordinal else 0
        dup_ordinal[dup_key] = n + 1
        base = f"dup:{occ.side}:{occ.local_id}"
        unit_id = base if n == 0 else f"{base}#{n}"
        units.append(
            UnitRecord(
                unit_id=unit_id,
                classification="duplicate",
                disposition=Unresolved(reason=reason, required_action="deduplicate_occurrence"),
                source_occ=occ if occ.side == "source" else None,
                reference_occ=occ if occ.side == "reference" else None,
            )
        )

    return UniverseAccount(
        units=tuple(units),
        source_occurrences=tuple(source),
        reference_occurrences=tuple(reference),
        source_lowering_id=source_lowering_id,
        reference_lowering_id=reference_lowering_id,
        reference_enumeration_complete=reference_enumeration_complete,
    )
