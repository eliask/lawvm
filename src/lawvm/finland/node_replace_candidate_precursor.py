"""FI node-REPLACE candidate PRECURSOR — the C3 typed population sidecar.

Sol 3.2b-ii C3 (``sol_3_2b_ii_d2_contract_2026-07-17.md``) freezes a typed
``FilterResult[FiNodeReplaceCandidatePrecursor]`` SIDECAR captured at the last
materiality-bearing site (the strict-rejected loop in
``frontend_compile.normalize_and_compile_ops``). This module owns the typed
precursor carrier, the typed lane account (:class:`NodeReplaceCandidateObserver`),
and the ONE registered deterministic projector to ``CandidateRecord``.

EVIDENCE ONLY — authorizes nothing. The precursor is transported out of the FI
frontend via an OBSERVER out-param; it is NOT a second decline channel, is NOT
encoded in ``Finding.detail``, and does not touch the canonical-op decline
single-channel (``compile_amendment.build_canonical_op_stage`` /
``reconstruct_findings_from_canonical_op_stage`` stay byte-identical). Nothing
here mints replay authority; ``replay_authorized`` stays false.

Reliance-critical design invariants (sol correctness review 2026-07-17):

* **Narrow capture (F4).** Only a typed node-level REPLACE op may become a
  precursor: :func:`is_node_replace_family` guards ``op_type == OpType.REPLACE``
  AND a node-level target (no facet/heading/intro sub-node ``target_special``).
  Every other op (INSERT / REPEAL / RENUMBER / facet REPLACE) is a typed
  ``excluded`` lane entry, never an ``accepted`` precursor.
* **Immutable snapshot (F2, design (a)).** Every identity- and
  materiality-relevant field is projected ONCE from the live ``AmendmentOp`` at
  construction into a frozen :class:`_MaterialitySnapshot`; the projector consumes
  ONLY that snapshot and never re-reads the mutable op. There is no
  caller-supplied unresolved set or candidate id to forge, and a post-build op
  mutation cannot change what a re-projection returns.
* **Payload-bound identity + commitment (F1/F3).** Completeness requires the exact
  ``op.lo.payload`` to be present; the payload commitment hashes its closed
  lossless representation (mirroring
  ``execution_subject.elaborated_payload_commitment``), and the committed payload
  plus the source occurrence/span both fold into ``candidate_id`` so two payload
  alternatives at one address — and one op at two source spans — get DISTINCT ids,
  while set-valued riders are order-normalized so a reordering keeps the SAME id.
* **Usable temporal + target footing (F5).** ``effective_time_scope`` stays
  unresolved until a real effective/enacted date exists, and an empty target
  region stays unresolved; ``is_materiality_complete`` is therefore never followed
  by a projector ``ValueError``.
* **Totality (F6/F7).** :class:`NodeReplaceCandidateObserver` converts every
  constructor-accepted boundary op into a typed lane entry with a closed reason
  code (a malformed op becomes an ``excluded`` boundary rejection, never a raw
  ``CanonicalJsonError``/``AttributeError`` that aborts the observer). Every
  observed op lands in EXACTLY one lane — accepted / rejected / excluded — with
  conservation (:meth:`NodeReplaceCandidateObserver.is_conserved`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from lawvm.core.filter_result import FilterResult, RejectedItem
from lawvm.core.promotion_chain_carriers.hashing import (
    CanonicalJsonError,
    content_address,
)
from lawvm.finland.ops import AmendmentOp, OpType

if TYPE_CHECKING:
    from lawvm.core.promotion_chain_carriers.candidate_set import CandidateRecord


# --------------------------------------------------------------------------- #
# CLOSED materiality-field vocabulary
# --------------------------------------------------------------------------- #
# The closed set of materiality fields a node-REPLACE precursor can be missing.
# ``unresolved_materiality_fields`` is always a SUBSET of this set; an empty subset
# == materiality-complete == projectable. These names are the frozen wire
# vocabulary; each is derived from LIVE op state, never a call-site string.
MATERIALITY_FIELD_SOURCE_STATUTE = "source_statute"
MATERIALITY_FIELD_EFFECTIVE_TIME_SCOPE = "effective_time_scope"
MATERIALITY_FIELD_OP_ID = "op_id"
MATERIALITY_FIELD_PAYLOAD = "payload"
MATERIALITY_FIELD_TARGET_REGION = "target_region"

CLOSED_MATERIALITY_FIELDS: frozenset[str] = frozenset(
    {
        MATERIALITY_FIELD_SOURCE_STATUTE,
        MATERIALITY_FIELD_EFFECTIVE_TIME_SCOPE,
        MATERIALITY_FIELD_OP_ID,
        MATERIALITY_FIELD_PAYLOAD,
        MATERIALITY_FIELD_TARGET_REGION,
    }
)

# The single disposition reason code carried by every strict-profile rejected
# node-REPLACE precursor (mirrors the ``ELAB.STRICT_REJECTED_OPERATION`` blocking
# obligation the same site emits, but as a stable typed CODE — never string-matched
# from the finding message).
STRICT_REJECTED_DISPOSITION_CODE = "fi_strict_profile_target_guessing_rejected"

# Closed lane reason-code vocabulary (typed, never string-matched from prose).
#   * INCOMPLETE  — a node-REPLACE precursor with unresolved materiality; conserved
#     in the rejected lane and surfaced by the D2 consumer as
#     ``fi_candidate_population_completeness_unproved`` (contract lines 243-244).
#   * EXCLUDED_*  — an op that is NOT a node-REPLACE candidate (a non-REPLACE op, a
#     facet/text sub-node REPLACE) or that is malformed at a constructor-accepted
#     boundary; conserved in the disjoint ``excluded`` lane.
REASON_CODE_INCOMPLETE_MATERIALITY = "fi_candidate_population_completeness_unproved"
REASON_CODE_EXCLUDED_NON_REPLACE_FAMILY = "fi_node_replace_precursor_excluded_non_replace_family"
REASON_CODE_EXCLUDED_FACET_TARGET = "fi_node_replace_precursor_excluded_facet_target"
REASON_CODE_EXCLUDED_MALFORMED_OP = "fi_node_replace_precursor_excluded_malformed_op"

# Pinned FI context for the projection into the neutral ``CandidateRecord``.
_FI_JURISDICTION = "fi"
_FI_AUTHORITY_REGIME = "fi_enacted"
_FI_DEFAULT_BRANCH_ID = "enacted"

# This sidecar is node-REPLACE ONLY (F4): the projector advertises exactly one
# action family. There is no INSERT/REPEAL/RENUMBER mapping to over-capture into.
_FI_REPLACE_ACTION_FAMILY = "fi.replace"
_CONSTRUCTION_FAMILY = "fi_node_replace"

# Domain separators for the deterministic content-addressed commitments. Domain-
# separated so a payload commitment can never collide with an extent commitment,
# a candidate-id discriminator, or the candidate id itself.
_DOMAIN_DISCRIMINATOR = "fi_node_replace_precursor_discriminator"
_DOMAIN_CANDIDATE_ID = "fi_node_replace_precursor_candidate_id"
_DOMAIN_PAYLOAD = "fi_node_replace_precursor_payload"
_DOMAIN_EXTENT = "fi_node_replace_precursor_extent"


class PrecursorNotMaterialityComplete(Exception):
    """Raised when a precursor with unresolved materiality fields is projected.

    Carries the typed ``unresolved`` set so a caller never has to string-match the
    message. A precursor may be projected into a ``CandidateRecord`` ONLY when it
    is materiality-complete (``unresolved_materiality_fields == frozenset()``);
    projecting an incomplete precursor is the forbidden "fabricate a record" move.
    """

    def __init__(self, candidate_id: str, unresolved: frozenset[str]) -> None:
        self.candidate_id = candidate_id
        self.unresolved = unresolved
        super().__init__(
            f"precursor {candidate_id!r} is not materiality-complete; "
            f"unresolved fields: {sorted(unresolved)!r}"
        )


def is_node_replace_family(op: AmendmentOp) -> bool:
    """True iff ``op`` is a node-level REPLACE (the only capturable family, F4).

    Guards on the TYPED op fields, never the call-site name: ``op_type`` must be
    :attr:`OpType.REPLACE` AND the target must be node-level (no facet/text
    sub-node ``target_special`` such as heading/intro). An INSERT/REPEAL/RENUMBER
    op, or a facet REPLACE, is not a node-REPLACE candidate.
    """
    if not isinstance(op, AmendmentOp):
        return False
    if op.op_type != OpType.REPLACE:
        return False
    if op.target_cols.target_special:
        return False
    return True


def _node_address(op: AmendmentOp) -> tuple[list[tuple[str, str]], list[str]]:
    """Ordered node-level (address_pairs, region) for the op's target.

    Excludes the facet ``target_special`` (a facet target is excluded upstream);
    an empty result means the op has no usable node target region.
    """
    cols = op.target_cols
    address_pairs: list[tuple[str, str]] = []
    region: list[str] = []
    for kind, value in (
        ("chapter", cols.target_chapter),
        ("part", cols.target_part),
        ("section", cols.target_section),
        (
            "paragraph",
            None if cols.target_paragraph is None else str(cols.target_paragraph),
        ),
        ("item", cols.target_item),
        ("subitem", cols.target_subitem),
    ):
        if value:
            address_pairs.append((kind, value))
            region.append(f"{kind}:{value}")
    return address_pairs, region


def _closed_payload_projection(op: AmendmentOp) -> object | None:
    """The exact closed lossless projection of ``op.lo.payload`` (F1), or None.

    Mirrors ``execution_subject.closed_ir_projection`` (attrs + child order
    preserved) so payload ``A`` and payload ``B`` commit to different bytes.
    """
    if op.lo is None or op.lo.payload is None:
        return None
    from lawvm.core.promotion_chain_carriers.execution_subject import (
        closed_ir_projection,
    )

    return closed_ir_projection(op.lo.payload)


def unresolved_materiality_fields_for_op(op: AmendmentOp) -> frozenset[str]:
    """Compute the CLOSED unresolved-materiality set from LIVE op state.

    Deterministic AST->materiality only; tests the actual op fields. A field is
    unresolved unless a USABLE closed value is present:

    * ``source_statute`` — a non-empty statute id;
    * ``op_id`` — a non-empty op id;
    * ``effective_time_scope`` — a real effective OR enacted date (presence of an
      empty ``lo.source`` is NOT enough, F5);
    * ``payload`` — the exact ``op.lo.payload`` node (F1);
    * ``target_region`` — a non-empty node-level target region (F5).
    """
    unresolved: set[str] = set()
    if op.source_statute == "":
        unresolved.add(MATERIALITY_FIELD_SOURCE_STATUTE)
    if op.op_id == "":
        unresolved.add(MATERIALITY_FIELD_OP_ID)
    source = op.lo.source if op.lo is not None else None
    if source is None or not (source.effective or source.enacted):
        unresolved.add(MATERIALITY_FIELD_EFFECTIVE_TIME_SCOPE)
    if op.lo is None or op.lo.payload is None:
        unresolved.add(MATERIALITY_FIELD_PAYLOAD)
    _, region = _node_address(op)
    if not region:
        unresolved.add(MATERIALITY_FIELD_TARGET_REGION)
    return frozenset(unresolved)


def _source_span_for_op(op: AmendmentOp) -> tuple[int, int] | None:
    """Canonical byte span of the op's source clause, when an anchor is present.

    Returns ``None`` for a bare early precursor with no source anchor — never a
    fabricated span. A malformed anchor (constructor-accepted boundary value)
    raises here and is converted to a typed ``excluded`` rejection by the observer
    (F6); it never fabricates a span.
    """
    lo = op.lo
    if lo is None or lo.source is None:
        return None
    anchor = lo.source.source_anchor
    if anchor is None:
        return None
    return (anchor.byte_offset, anchor.byte_offset + anchor.byte_len)


def _discriminator(op: AmendmentOp, payload_commitment: str | None) -> str:
    """Order-independent surface/semantic discriminator for the op (F3).

    Composed of the op's typed target address + op_type + rendered description +
    the committed payload + CANONICALLY NORMALIZED (order-independent) row/table
    riders. Two genuinely-same candidates collapse to the same discriminator; a
    payload alternative or a distinct target stays distinct; a rider reordering is
    normalized away. Never depends on lane/list position.
    """
    cols = op.target_cols
    address = [
        ["chapter", cols.target_chapter or ""],
        ["part", cols.target_part or ""],
        ["section", cols.target_section or ""],
        [
            "paragraph",
            "" if cols.target_paragraph is None else str(cols.target_paragraph),
        ],
        ["item", cols.target_item or ""],
        ["subitem", cols.target_subitem or ""],
        ["special", cols.target_special or ""],
        ["unit_kind", str(cols.target_unit_kind)],
    ]
    body = {
        "op_type": op.op_type.value,
        "target_address": address,
        "description": op.description(),
        "payload_commitment": payload_commitment,
        # Set-valued riders: sort so an equivalent set in a different order gets
        # the SAME discriminator (F3). Evidence-only — apply order is untouched.
        "named_row_targets": sorted(op.named_row_targets),
        "numbered_table_targets": sorted(op.numbered_table_targets),
    }
    return content_address(_DOMAIN_DISCRIMINATOR, body)


@dataclass(frozen=True, slots=True)
class _MaterialitySnapshot:
    """Immutable projection of an op's materiality, taken ONCE at build time (F2).

    The projector consumes ONLY this snapshot; it never re-reads the mutable
    ``AmendmentOp``, so a post-build op mutation cannot change the projected
    record. ``payload_commitment`` is ``None`` iff the payload is unresolved.
    """

    action_family: str
    target_address: tuple[tuple[str, str], ...]
    target_region: tuple[str, ...]
    payload_commitment: str | None
    extent_commitment: str
    valid_from: str
    valid_to: str
    recorded_at: str
    branch_id: str


def _materiality_snapshot(op: AmendmentOp) -> _MaterialitySnapshot:
    """Project the immutable materiality snapshot from a LIVE node-REPLACE op."""
    address_pairs, region = _node_address(op)
    payload_projection = _closed_payload_projection(op)
    if payload_projection is None:
        payload_commitment: str | None = None
    else:
        payload_commitment = content_address(
            _DOMAIN_PAYLOAD,
            {
                "op_type": op.op_type.value,
                "source_statute": op.source_statute,
                "payload": payload_projection,
            },
        )
    source = op.lo.source if op.lo is not None else None
    valid_from = ""
    valid_to = ""
    recorded_at = ""
    branch_id = _FI_DEFAULT_BRANCH_ID
    if source is not None:
        valid_from = source.effective or source.enacted or ""
        valid_to = source.expires or ""
        recorded_at = source.enacted or ""
        branch_id = source.branch_id or _FI_DEFAULT_BRANCH_ID
    extent_commitment = content_address(
        _DOMAIN_EXTENT,
        {"extent": "whole_node", "op_type": op.op_type.value},
    )
    return _MaterialitySnapshot(
        action_family=_FI_REPLACE_ACTION_FAMILY,
        target_address=tuple(address_pairs),
        target_region=tuple(region),
        payload_commitment=payload_commitment,
        extent_commitment=extent_commitment,
        valid_from=valid_from,
        valid_to=valid_to,
        recorded_at=recorded_at,
        branch_id=branch_id,
    )


@dataclass(frozen=True, slots=True)
class FiNodeReplaceCandidatePrecursor:
    """One typed node-REPLACE candidate, pre-claim.

    Rides the FI frontend via the :class:`NodeReplaceCandidateObserver` out-param.
    EVIDENCE ONLY — authorizes nothing. Every identity/materiality field is DERIVED
    from the live op ONCE at construction and frozen (F2): there is no
    caller-supplied unresolved set or candidate id to forge, and the projector
    reads only the immutable :class:`_MaterialitySnapshot`. Only a precursor whose
    ``unresolved_materiality_fields`` is empty may be projected into a
    ``CandidateRecord`` via :func:`project_node_replace_precursor`.
    """

    op: AmendmentOp
    source_scope_id: str
    source_unit_id: str
    producer_phase: str
    disposition_reason_code: str = STRICT_REJECTED_DISPOSITION_CODE
    # Derived, immutable (init=False): computed from ``op`` in ``__post_init__``.
    construction_family: str = field(init=False)
    candidate_id: str = field(init=False)
    source_span: tuple[int, int] | None = field(init=False)
    unresolved_materiality_fields: frozenset[str] = field(init=False)
    _snapshot: _MaterialitySnapshot = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.op, AmendmentOp):
            raise TypeError("op must be an AmendmentOp")
        if not self.source_scope_id:
            raise ValueError("source_scope_id must not be empty")
        if not self.source_unit_id:
            raise ValueError("source_unit_id must not be empty")
        if not isinstance(self.disposition_reason_code, str) or not self.disposition_reason_code:
            raise ValueError("disposition_reason_code must be a non-empty string")
        # Narrow guard (F4, defense in depth): only a node-level REPLACE op may
        # become a precursor. The observer already excludes non-members with a
        # typed reason; a direct constructor misuse fails loud here.
        if not is_node_replace_family(self.op):
            raise ValueError(
                "FiNodeReplaceCandidatePrecursor requires a node-level REPLACE op "
                f"(got op_type={self.op.op_type.value!r}, "
                f"target_special={self.op.target_cols.target_special!r})"
            )
        # Snapshot + identity are derived ONCE from live op state. Any malformed
        # boundary value raises here and is converted to a typed excluded rejection
        # by the observer (F6); nothing is fabricated.
        snapshot = _materiality_snapshot(self.op)
        source_span = _source_span_for_op(self.op)
        unresolved = unresolved_materiality_fields_for_op(self.op)
        discriminator = _discriminator(self.op, snapshot.payload_commitment)
        candidate_id = "fi_nrp:" + content_address(
            _DOMAIN_CANDIDATE_ID,
            {
                "source_unit_id": self.source_unit_id,
                "construction_family": _CONSTRUCTION_FAMILY,
                # source occurrence discriminator (F3)
                "source_span": None if source_span is None else [source_span[0], source_span[1]],
                # candidate-alternative discriminator, incl. committed payload (F3)
                "discriminator": discriminator,
            },
        )
        object.__setattr__(self, "construction_family", _CONSTRUCTION_FAMILY)
        object.__setattr__(self, "candidate_id", candidate_id)
        object.__setattr__(self, "source_span", source_span)
        object.__setattr__(self, "unresolved_materiality_fields", unresolved)
        object.__setattr__(self, "_snapshot", snapshot)

    @property
    def is_materiality_complete(self) -> bool:
        """True iff no materiality field is unresolved (projectable)."""
        return self.unresolved_materiality_fields == frozenset()


def build_node_replace_precursor(
    op: AmendmentOp,
    *,
    source_scope_id: str,
    source_unit_id: str,
    producer_phase: str,
    disposition_reason_code: str = STRICT_REJECTED_DISPOSITION_CODE,
) -> FiNodeReplaceCandidatePrecursor:
    """Build a precursor from a LIVE node-REPLACE ``AmendmentOp``.

    All identity/materiality is derived inside the frozen carrier (F2). Raises for
    a non-node-REPLACE op or a malformed boundary value; the observer converts
    those into typed lane entries rather than aborting (F6). Prefer
    :class:`NodeReplaceCandidateObserver` at a capture site for total accounting.
    """
    return FiNodeReplaceCandidatePrecursor(
        op=op,
        source_scope_id=source_scope_id,
        source_unit_id=source_unit_id,
        producer_phase=producer_phase,
        disposition_reason_code=disposition_reason_code,
    )


@dataclass
class NodeReplaceCandidateObserver:
    """Mutable opt-in sink: a typed accepted/rejected/excluded lane account (F7).

    Every observed op lands in EXACTLY one lane with a closed reason code — never
    dropped, never double-counted (:meth:`is_conserved`):

    * ``accepted``  — a materiality-complete node-REPLACE precursor (projectable);
    * ``rejected``  — a node-REPLACE precursor with unresolved materiality
      (conserved; surfaced as ``fi_candidate_population_completeness_unproved``);
    * ``excluded``  — an op that is not a node-REPLACE candidate (non-REPLACE
      family / facet target) or that is malformed at a constructor-accepted
      boundary (F6). Representing a non-member as a node-REPLACE precursor would be
      the over-capture F4 forbids, so it is conserved in this disjoint op-typed
      lane rather than fabricated into a precursor.

    Pending is unused here: the canonical-op stage has no pending candidate lane
    (contract lines 247-254). EVIDENCE ONLY — authorizes nothing.
    """

    _accepted: list[FiNodeReplaceCandidatePrecursor] = field(default_factory=list)
    _rejected: list[RejectedItem[FiNodeReplaceCandidatePrecursor]] = field(default_factory=list)
    _excluded: list[RejectedItem[AmendmentOp]] = field(default_factory=list)
    _considered: int = 0

    def observe(
        self,
        op: AmendmentOp,
        *,
        source_scope_id: str,
        source_unit_id: str,
        producer_phase: str,
        disposition_reason_code: str = STRICT_REJECTED_DISPOSITION_CODE,
    ) -> None:
        """Classify one considered op into its typed lane. Never raises on op shape."""
        self._considered += 1
        if not isinstance(op, AmendmentOp):
            self._excluded.append(
                RejectedItem(
                    item=op,
                    reason=f"observed object is not an AmendmentOp: {type(op).__name__}",
                    reason_code=REASON_CODE_EXCLUDED_MALFORMED_OP,
                )
            )
            return
        # F4 narrowing on TYPED op fields.
        if op.op_type != OpType.REPLACE:
            self._excluded.append(
                RejectedItem(
                    item=op,
                    reason=f"op_type {op.op_type.value!r} is not the node-REPLACE family",
                    reason_code=REASON_CODE_EXCLUDED_NON_REPLACE_FAMILY,
                )
            )
            return
        if op.target_cols.target_special:
            self._excluded.append(
                RejectedItem(
                    item=op,
                    reason=(
                        "facet/text sub-node REPLACE "
                        f"(target_special={op.target_cols.target_special!r}) is not a node-level REPLACE"
                    ),
                    reason_code=REASON_CODE_EXCLUDED_FACET_TARGET,
                )
            )
            return
        # F6 totality: convert a constructor-accepted boundary op into a typed
        # excluded rejection rather than letting a raw exception abort the observer.
        try:
            precursor = build_node_replace_precursor(
                op,
                source_scope_id=source_scope_id,
                source_unit_id=source_unit_id,
                producer_phase=producer_phase,
                disposition_reason_code=disposition_reason_code,
            )
        except (CanonicalJsonError, AttributeError, TypeError, ValueError) as exc:
            self._excluded.append(
                RejectedItem(
                    item=op,
                    reason=(
                        "malformed node-REPLACE op rejected at a typed boundary: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                    reason_code=REASON_CODE_EXCLUDED_MALFORMED_OP,
                )
            )
            return
        if precursor.is_materiality_complete:
            self._accepted.append(precursor)
        else:
            self._rejected.append(
                RejectedItem(
                    item=precursor,
                    reason=(
                        "node-REPLACE candidate has unresolved materiality fields: "
                        f"{sorted(precursor.unresolved_materiality_fields)}"
                    ),
                    reason_code=REASON_CODE_INCOMPLETE_MATERIALITY,
                )
            )

    def candidate_population(self) -> FilterResult[FiNodeReplaceCandidatePrecursor]:
        """The node-REPLACE candidate population as a frozen ``FilterResult``.

        ``accepted`` = complete precursors, ``rejected`` = incomplete precursors,
        ``pending`` = () (no pending candidate lane in the canonical-op stage).
        """
        return FilterResult(
            accepted_items=tuple(self._accepted),
            rejected_items=tuple(self._rejected),
            pending_items=(),
        )

    def excluded(self) -> tuple[RejectedItem[AmendmentOp], ...]:
        """Ops that never entered the node-REPLACE population (non-member/malformed)."""
        return tuple(self._excluded)

    def accepted_precursors(self) -> tuple[FiNodeReplaceCandidatePrecursor, ...]:
        """The complete, projectable node-REPLACE precursors."""
        return tuple(self._accepted)

    def all_rejected_items(self) -> tuple[RejectedItem[Any], ...]:
        """Full typed rejected log: incomplete precursors + excluded ops."""
        return (*self._rejected, *self._excluded)

    @property
    def considered_count(self) -> int:
        return self._considered

    @property
    def is_conserved(self) -> bool:
        """True iff every considered op landed in exactly one lane (no drop/dup)."""
        return (
            len(self._accepted) + len(self._rejected) + len(self._excluded)
            == self._considered
        )


def project_node_replace_precursor(
    precursor: FiNodeReplaceCandidatePrecursor,
) -> "CandidateRecord":
    """Deterministically project a materiality-COMPLETE precursor to a record.

    Raises :class:`PrecursorNotMaterialityComplete` unless
    ``precursor.unresolved_materiality_fields == frozenset()``. Consumes ONLY the
    immutable snapshot taken at build time (F2) — no raw-prose rescan, no re-read
    of the mutable op, no singleton-defines-own-population shortcut. This is the
    ONE registered projector. A complete precursor is guaranteed to carry a bound
    payload commitment, a non-empty target region, and a usable date, so this
    never raises a ``ValueError`` for a complete precursor (F5).
    """
    if not precursor.is_materiality_complete:
        raise PrecursorNotMaterialityComplete(
            precursor.candidate_id, precursor.unresolved_materiality_fields
        )

    # Local import: keep the frontend import cone light; the projector is the
    # only path that needs the promotion-carrier stack.
    from lawvm.core.promotion_chain_carriers.candidate_set import CandidateRecord
    from lawvm.core.promotion_chain_carriers.types import (
        EffectiveTimeScope,
        PayloadMaterialityKind,
    )

    snapshot = precursor._snapshot
    # Completeness guarantees these; the asserts are defensive and cannot fire.
    assert snapshot.payload_commitment is not None
    assert snapshot.target_region
    assert snapshot.valid_from

    effective_time_scope = EffectiveTimeScope(
        valid_from=snapshot.valid_from,
        valid_to=snapshot.valid_to,
        recorded_at=snapshot.recorded_at,
    )
    return CandidateRecord(
        candidate_id=precursor.candidate_id,
        action_family=snapshot.action_family,
        target_address=snapshot.target_address,
        target_region=snapshot.target_region,
        payload_materiality_kind=PayloadMaterialityKind.PAYLOAD,
        payload_materiality_commitment=snapshot.payload_commitment,
        effective_time_scope=effective_time_scope,
        extent_commitment=snapshot.extent_commitment,
        branch_id=snapshot.branch_id,
        authority_regime=_FI_AUTHORITY_REGIME,
        jurisdiction=_FI_JURISDICTION,
    )
