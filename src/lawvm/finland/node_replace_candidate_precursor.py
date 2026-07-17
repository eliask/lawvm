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

Reliance-critical design invariants (sol correctness reviews 2026-07-17, F1-F7):

* **Narrow capture (F3/F4).** Only a typed node-level structural REPLACE op may
  become a precursor: :func:`is_node_replace_family` guards ``op_type ==
  OpType.REPLACE`` AND a node-level target (no facet ``target_special``) AND a
  genuine node-structural ``lo.action`` (``StructuralAction.REPLACE`` with
  ``lo.text_patch is None`` — a ``TEXT_PATCH`` / ``META`` sub-node action that
  ``AmendmentOp.from_lo`` wraps as legacy ``OpType.REPLACE`` is NOT a node
  REPLACE). Every other op (INSERT / REPEAL / RENUMBER / facet REPLACE / text or
  meta sub-node action) is a typed ``excluded`` lane entry, never an ``accepted``
  precursor.
* **Immutable snapshot (F2).** Every identity- and materiality-relevant field is
  projected ONCE from the live ``AmendmentOp`` (and its optional payload-lookup
  verdict) at construction into a frozen :class:`_MaterialitySnapshot`; the
  projector consumes ONLY that snapshot and never re-reads the mutable op. There
  is no caller-supplied unresolved set or candidate id to forge, a post-build op
  mutation cannot change what a re-projection returns, and the public projector
  exact-types its argument (``type(precursor) is
  FiNodeReplaceCandidatePrecursor``) so a duck-typed forgery cannot emit a record.
* **Unique-source payload materiality (F1).** Payload PRESENCE (``lo.payload is not
  None``) is insufficient. Completeness clears the ``payload`` field ONLY when an
  opt-in caller supplies a :class:`SourcePayloadLookupResult` whose
  ``lookup_status == "unique"``, whose ``payload_ir`` is not None, whose
  ``payload_basis`` is not ``"none"``, and whose ``payload_ir`` is the SAME closed
  projection as ``lo.payload``. The committed payload is taken from that verdict
  and its basis is folded into the commitment, so an ``ambiguous`` / ``missing`` /
  basis-``none`` payload can never masquerade as a unique source payload. Absent a
  verdict (the automatic strict-rejection capture site passes ``None``) the
  payload stays UNRESOLVED → incomplete.
* **Distinct material identity (F4).** The committed payload, the source
  occurrence/span, the effective-time scope, and the ``lo.applicability`` extent
  all fold into ``candidate_id`` so two payload / time / applicability
  alternatives at one address — and one op at two source spans — get DISTINCT ids;
  ``extent_commitment`` is derived from ``lo.applicability`` (not a constant);
  set-valued riders are deduplicated + order-normalized so a reordering or a
  duplicate keeps the SAME id; and a COMPLETE precursor must carry a source span
  (no anchor → ``source_span`` unresolved → incomplete).
* **Usable temporal + target footing (F5).** ``effective_time_scope`` stays
  unresolved until a REAL parseable effective/enacted date exists (non-emptiness
  is not enough), and an empty target region stays unresolved; a complete
  precursor therefore never triggers a projector ``ValueError``.
* **Totality (F6/F7).** :class:`NodeReplaceCandidateObserver` converts every
  constructor-accepted boundary op — including one carrying a non-``OpType``
  ``op_type`` — into a typed lane entry with a closed reason code (an op-shape
  defect becomes an ``excluded`` boundary rejection, never a raw exception that
  aborts the observer). A caller/configuration error (empty
  ``source_scope_id`` / ``source_unit_id`` / ``producer_phase``) is a DISTINCT
  raised :class:`NodeReplaceObserverConfigurationError`, never mislabelled as an
  excluded malformed op. Every observed op lands in EXACTLY one lane — accepted /
  rejected / excluded — with conservation
  (:meth:`NodeReplaceCandidateObserver.is_conserved`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from lawvm.core.filter_result import FilterResult, RejectedItem
from lawvm.core.promotion_chain_carriers.hashing import (
    CanonicalJsonError,
    content_address,
)
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.ops import AmendmentOp, OpType

if TYPE_CHECKING:
    from lawvm.core.promotion_chain_carriers.candidate_set import CandidateRecord
    from lawvm.finland.source_model import SourcePayloadLookupResult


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
# A COMPLETE node-REPLACE must carry a source span (F4): without an anchor a
# distinct same-unit occurrence cannot be proved, so a missing anchor keeps this
# field unresolved (→ incomplete), never fabricates a span.
MATERIALITY_FIELD_SOURCE_SPAN = "source_span"

CLOSED_MATERIALITY_FIELDS: frozenset[str] = frozenset(
    {
        MATERIALITY_FIELD_SOURCE_STATUTE,
        MATERIALITY_FIELD_EFFECTIVE_TIME_SCOPE,
        MATERIALITY_FIELD_OP_ID,
        MATERIALITY_FIELD_PAYLOAD,
        MATERIALITY_FIELD_TARGET_REGION,
        MATERIALITY_FIELD_SOURCE_SPAN,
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
#     facet REPLACE, a typed text/meta sub-node action) or that is malformed at a
#     constructor-accepted boundary; conserved in the disjoint ``excluded`` lane.
REASON_CODE_INCOMPLETE_MATERIALITY = "fi_candidate_population_completeness_unproved"
REASON_CODE_EXCLUDED_NON_REPLACE_FAMILY = "fi_node_replace_precursor_excluded_non_replace_family"
REASON_CODE_EXCLUDED_FACET_TARGET = "fi_node_replace_precursor_excluded_facet_target"
REASON_CODE_EXCLUDED_SUBNODE_ACTION = "fi_node_replace_precursor_excluded_subnode_action"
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


class NodeReplaceObserverConfigurationError(Exception):
    """Raised for a caller/configuration error at :meth:`observe` (F7).

    Empty ``source_scope_id`` / ``source_unit_id`` / ``producer_phase`` is a
    programming error by the party wiring the observer, NOT a defect in the
    observed op. It is raised to the caller (loud) instead of being silently
    mislabelled an ``excluded`` "malformed op"; the op-shape ``try`` is narrowed to
    op-field derivation only.
    """


def _lo_is_node_structural_replace(op: AmendmentOp) -> bool:
    """True iff the op's lowered action (when present) is a genuine node REPLACE.

    ``AmendmentOp.from_lo`` deliberately wraps ``StructuralAction.TEXT_PATCH`` and
    ``StructuralAction.META`` as legacy ``OpType.REPLACE`` (``ops.py`` from_lo map);
    the semantic sub-node action then lives on ``lo.action`` / ``lo.text_patch``,
    not on the op-type axis. A section-scoped text patch therefore has a falsy
    ``target_special`` and would otherwise pass the node-family gate (F3). Require
    the lowered op — when present — to be a real node-structural REPLACE with no
    text-patch payload. A bare op with no ``lo`` (pre-enrichment) cannot yet be a
    text/meta sub-node action, so it is left to the payload/span materiality gate
    (it is incomplete anyway) rather than excluded here.
    """
    lo = op.lo
    if lo is None:
        return True
    if lo.text_patch is not None:
        return False
    return lo.action is StructuralAction.REPLACE


def is_node_replace_family(op: AmendmentOp) -> bool:
    """True iff ``op`` is a node-level structural REPLACE (the only capturable family).

    Guards on the TYPED op fields, never the call-site name: ``op_type`` must be
    :attr:`OpType.REPLACE`, the target must be node-level (no facet
    ``target_special`` such as heading/intro), AND the lowered action must be a
    genuine node-structural REPLACE with no text-patch payload (F3 — a typed
    ``TEXT_PATCH`` / ``META`` sub-node action wrapped as legacy ``OpType.REPLACE``
    is NOT a node REPLACE). An INSERT/REPEAL/RENUMBER op, a facet REPLACE, or a
    text/meta sub-node action is not a node-REPLACE candidate.
    """
    if not isinstance(op, AmendmentOp):
        return False
    if not isinstance(op.op_type, OpType):
        return False
    if op.op_type != OpType.REPLACE:
        return False
    if op.target_cols.target_special:
        return False
    if not _lo_is_node_structural_replace(op):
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


def _resolved_payload(
    op: AmendmentOp,
    payload_lookup: SourcePayloadLookupResult | None,
) -> tuple[object, str] | None:
    """The UNIQUE-source payload (closed projection, basis) for the op, or None (F1).

    Presence of ``lo.payload`` is NOT sufficient. A payload is resolved only when:

    * a :class:`SourcePayloadLookupResult` verdict was supplied
      (``payload_lookup is not None``);
    * ``lookup_status == "unique"`` and ``payload_ir is not None`` (mirrors the
      real consumer at ``compile_group_surface.py`` lines 165-175);
    * the verdict's ``payload_basis`` is not ``"none"`` (a basis-``none`` verdict
      carries no source-owned payload);
    * ``op.lo.payload`` is present AND is the SAME closed projection as the
      verdict's ``payload_ir`` (consistency — the committed payload comes from the
      verdict, but must match the op it materializes).

    Returns ``(closed_projection, payload_basis)`` from the verdict, so the payload
    commitment is bound to the unique verdict + its basis.
    """
    if payload_lookup is None:
        return None
    if payload_lookup.lookup_status != "unique":
        return None
    if payload_lookup.payload_ir is None:
        return None
    if payload_lookup.payload_basis == "none":
        return None
    if op.lo is None or op.lo.payload is None:
        return None
    from lawvm.core.promotion_chain_carriers.execution_subject import (
        closed_ir_projection,
    )

    op_projection = closed_ir_projection(op.lo.payload)
    lookup_projection = closed_ir_projection(payload_lookup.payload_ir)
    if op_projection != lookup_projection:
        return None
    return lookup_projection, payload_lookup.payload_basis


def _has_usable_date(op: AmendmentOp) -> bool:
    """True iff the op carries a REAL parseable effective or enacted date (F5).

    Reuses the FI canonical ISO-date parser (``helpers._parse_iso_date``); a merely
    non-empty string such as ``"not-a-date"`` does NOT qualify.
    """
    source = op.lo.source if op.lo is not None else None
    if source is None:
        return False
    from lawvm.finland.helpers import _parse_iso_date

    return _parse_iso_date(source.effective) is not None or _parse_iso_date(source.enacted) is not None


def unresolved_materiality_fields_for_op(
    op: AmendmentOp,
    payload_lookup: SourcePayloadLookupResult | None = None,
) -> frozenset[str]:
    """Compute the CLOSED unresolved-materiality set from LIVE op state.

    Deterministic AST->materiality only; tests the actual op fields. A field is
    unresolved unless a USABLE closed value is present:

    * ``source_statute`` — a non-empty statute id;
    * ``op_id`` — a non-empty op id;
    * ``effective_time_scope`` — a REAL parseable effective OR enacted date (a
      non-empty but unparseable string is NOT enough, F5);
    * ``payload`` — a UNIQUE typed payload-lookup verdict consistent with
      ``op.lo.payload`` (presence of a raw ``lo.payload`` is NOT enough, F1);
    * ``target_region`` — a non-empty node-level target region;
    * ``source_span`` — a source anchor is present so the occurrence can be pinned
      (F4).
    """
    unresolved: set[str] = set()
    if op.source_statute == "":
        unresolved.add(MATERIALITY_FIELD_SOURCE_STATUTE)
    if op.op_id == "":
        unresolved.add(MATERIALITY_FIELD_OP_ID)
    if not _has_usable_date(op):
        unresolved.add(MATERIALITY_FIELD_EFFECTIVE_TIME_SCOPE)
    if _resolved_payload(op, payload_lookup) is None:
        unresolved.add(MATERIALITY_FIELD_PAYLOAD)
    _, region = _node_address(op)
    if not region:
        unresolved.add(MATERIALITY_FIELD_TARGET_REGION)
    if _source_span_for_op(op) is None:
        unresolved.add(MATERIALITY_FIELD_SOURCE_SPAN)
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


def _dedup_sorted(values: Any) -> list[str]:
    """Normalize a set-valued rider to a SORTED, DEDUPLICATED list of strings (F4).

    The riders are declared ``tuple[str, ...]`` set-valued, so ``("a", "b")`` and
    ``("a", "a", "b")`` must normalize to the same value (same candidate id). A
    non-``str`` element is a genuine op-shape defect at a constructor-accepted
    boundary; it raises here and the observer converts it to a typed ``excluded``
    malformed rejection (F6) rather than silently coercing it.
    """
    normalized: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            raise TypeError(f"set-valued rider must be str, got {type(value).__name__}")
        normalized.add(value)
    return sorted(normalized)


def _applicability_key(op: AmendmentOp) -> list[list[object]]:
    """Order-independent canonical projection of ``lo.applicability`` (F4).

    Each ``ScopePredicate`` becomes ``[dimension, sorted(includes)]``; the whole
    list is sorted, so two ops whose applicability differs (``territory={FI}`` vs
    ``{AX}``) get a DISTINCT extent commitment and a DISTINCT candidate id.
    """
    lo = op.lo
    if lo is None:
        return []
    predicates: list[list[object]] = []
    for predicate in lo.applicability:
        predicates.append([predicate.dimension, sorted(predicate.includes)])
    predicates.sort(key=lambda entry: (str(entry[0]), tuple(entry[1])))
    return predicates


def _source_time_fields(op: AmendmentOp) -> tuple[str, str, str, str]:
    """(valid_from, valid_to, recorded_at, branch_id) projected from ``lo.source``."""
    source = op.lo.source if op.lo is not None else None
    if source is None:
        return "", "", "", _FI_DEFAULT_BRANCH_ID
    valid_from = source.effective or source.enacted or ""
    valid_to = source.expires or ""
    recorded_at = source.enacted or ""
    branch_id = source.branch_id or _FI_DEFAULT_BRANCH_ID
    return valid_from, valid_to, recorded_at, branch_id


def _discriminator(
    op: AmendmentOp,
    payload_commitment: str | None,
    time_key: list[str],
    applicability_key: list[list[object]],
) -> str:
    """Order-independent surface/semantic discriminator for the op (F3/F4).

    Composed of the op's typed target address + op_type + rendered description +
    the committed payload + effective-time scope + applicability extent +
    CANONICALLY NORMALIZED (order-independent, deduplicated) row/table riders. Two
    genuinely-same candidates collapse to the same discriminator; a payload / time
    / applicability alternative or a distinct target stays distinct; a rider
    reordering or duplicate is normalized away. Never depends on lane/list position.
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
        # Effective-time and applicability are first-class materiality (F4): two
        # otherwise-identical ops that differ only in effective date, or only in
        # applicability, must get DISTINCT candidate ids.
        "effective_time_scope": time_key,
        "applicability": applicability_key,
        # Set-valued riders: dedup + sort so an equivalent set in a different order
        # or with duplicates gets the SAME discriminator (F4). Evidence-only —
        # apply order is untouched.
        "named_row_targets": _dedup_sorted(op.named_row_targets),
        "numbered_table_targets": _dedup_sorted(op.numbered_table_targets),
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


def _materiality_snapshot(
    op: AmendmentOp,
    payload_lookup: SourcePayloadLookupResult | None,
) -> _MaterialitySnapshot:
    """Project the immutable materiality snapshot from a LIVE node-REPLACE op."""
    address_pairs, region = _node_address(op)
    resolved = _resolved_payload(op, payload_lookup)
    if resolved is None:
        payload_commitment: str | None = None
    else:
        payload_projection, payload_basis = resolved
        payload_commitment = content_address(
            _DOMAIN_PAYLOAD,
            {
                "source_statute": op.source_statute,
                "payload": payload_projection,
                # Fold the lookup basis into the commitment so a basis change can
                # never be mistaken for the same unique-source payload (F1).
                "payload_basis": payload_basis,
            },
        )
    valid_from, valid_to, recorded_at, branch_id = _source_time_fields(op)
    # Extent is DERIVED from applicability (F4), never a constant, so two ops with
    # distinct applicability commit differently.
    extent_commitment = content_address(
        _DOMAIN_EXTENT,
        {"extent": "whole_node", "applicability": _applicability_key(op)},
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
    from the live op (and the optional payload-lookup verdict) ONCE at construction
    and frozen (F2): there is no caller-supplied unresolved set or candidate id to
    forge, and the projector reads only the immutable :class:`_MaterialitySnapshot`.
    Only a precursor whose ``unresolved_materiality_fields`` is empty may be
    projected into a ``CandidateRecord`` via :func:`project_node_replace_precursor`.
    """

    op: AmendmentOp
    source_scope_id: str
    source_unit_id: str
    producer_phase: str
    disposition_reason_code: str = STRICT_REJECTED_DISPOSITION_CODE
    # Optional typed payload-lookup verdict (F1). ``None`` (the automatic capture
    # default) keeps ``payload`` unresolved; only a ``unique`` verdict consistent
    # with ``op.lo.payload`` clears it.
    payload_lookup: "SourcePayloadLookupResult | None" = None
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
        # Narrow guard (F3/F4, defense in depth): only a node-level structural
        # REPLACE op may become a precursor. The observer already excludes
        # non-members with a typed reason; a direct constructor misuse fails loud.
        if not is_node_replace_family(self.op):
            raise ValueError(
                "FiNodeReplaceCandidatePrecursor requires a node-level structural "
                f"REPLACE op (got op_type={self.op.op_type!r}, "
                f"target_special={self.op.target_cols.target_special!r})"
            )
        # Snapshot + identity are derived ONCE from live op state. Any malformed
        # boundary value raises here and is converted to a typed excluded rejection
        # by the observer (F6); nothing is fabricated.
        snapshot = _materiality_snapshot(self.op, self.payload_lookup)
        source_span = _source_span_for_op(self.op)
        unresolved = unresolved_materiality_fields_for_op(self.op, self.payload_lookup)
        time_key = [snapshot.valid_from, snapshot.valid_to, snapshot.recorded_at]
        discriminator = _discriminator(
            self.op,
            snapshot.payload_commitment,
            time_key,
            _applicability_key(self.op),
        )
        candidate_id = "fi_nrp:" + content_address(
            _DOMAIN_CANDIDATE_ID,
            {
                "source_unit_id": self.source_unit_id,
                "construction_family": _CONSTRUCTION_FAMILY,
                # source occurrence discriminator (F4)
                "source_span": None if source_span is None else [source_span[0], source_span[1]],
                # candidate-alternative discriminator, incl. committed payload +
                # effective time + applicability extent (F4)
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
    payload_lookup: SourcePayloadLookupResult | None = None,
) -> FiNodeReplaceCandidatePrecursor:
    """Build a precursor from a LIVE node-REPLACE ``AmendmentOp``.

    All identity/materiality is derived inside the frozen carrier (F2). ``payload_lookup``
    is the optional typed unique-payload verdict (F1); ``None`` keeps ``payload``
    unresolved. Raises for a non-node-REPLACE op or a malformed boundary value; the
    observer converts those into typed lane entries rather than aborting (F6).
    Prefer :class:`NodeReplaceCandidateObserver` at a capture site for total
    accounting.
    """
    return FiNodeReplaceCandidatePrecursor(
        op=op,
        source_scope_id=source_scope_id,
        source_unit_id=source_unit_id,
        producer_phase=producer_phase,
        disposition_reason_code=disposition_reason_code,
        payload_lookup=payload_lookup,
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
      family / facet target / typed text-or-meta sub-node action) or that is
      malformed at a constructor-accepted boundary (F6). Representing a non-member
      as a node-REPLACE precursor would be the over-capture F3/F4 forbid, so it is
      conserved in this disjoint op-typed lane rather than fabricated.

    An empty ``source_scope_id`` / ``source_unit_id`` / ``producer_phase`` is a
    caller/configuration error: :meth:`observe` raises
    :class:`NodeReplaceObserverConfigurationError` (never an ``excluded`` malformed
    op, F7). Pending is unused here: the canonical-op stage has no pending candidate
    lane (contract lines 247-254). EVIDENCE ONLY — authorizes nothing.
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
        payload_lookup: SourcePayloadLookupResult | None = None,
    ) -> None:
        """Classify one considered op into its typed lane. Never raises on op shape.

        Raises :class:`NodeReplaceObserverConfigurationError` for a caller/config
        error (empty scope/unit/phase) BEFORE the op is counted (F7). Every other
        outcome — including a non-``OpType`` ``op_type`` (F6) — is a typed lane
        entry, so ``is_conserved`` holds.
        """
        # F7: validate caller metadata BEFORE counting or classifying. This is a
        # programming error by the observer's wiring, not an op-shape defect, and
        # must not be mislabelled ``excluded_malformed_op``.
        if not source_scope_id or not source_unit_id or not producer_phase:
            raise NodeReplaceObserverConfigurationError(
                "observer requires non-empty source_scope_id, source_unit_id, and "
                f"producer_phase (got source_scope_id={source_scope_id!r}, "
                f"source_unit_id={source_unit_id!r}, producer_phase={producer_phase!r})"
            )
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
        # F6: op_type enum guard BEFORE any ``.value`` access. A constructor-accepted
        # non-``OpType`` value is excluded with a typed code (never a raw
        # ``AttributeError`` from ``op.op_type.value``).
        if not isinstance(op.op_type, OpType):
            self._excluded.append(
                RejectedItem(
                    item=op,
                    reason=f"op_type is not a valid OpType: {op.op_type!r}",
                    reason_code=REASON_CODE_EXCLUDED_MALFORMED_OP,
                )
            )
            return
        # F3/F4 narrowing on TYPED op fields (safe ``.value`` access now).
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
        if not _lo_is_node_structural_replace(op):
            lo = op.lo
            lo_action = None if lo is None else lo.action
            has_text_patch = lo is not None and lo.text_patch is not None
            self._excluded.append(
                RejectedItem(
                    item=op,
                    reason=(
                        "typed sub-node action wrapped as legacy OpType.REPLACE is not "
                        f"a node-structural REPLACE (lo.action={lo_action!r}, "
                        f"lo.text_patch_present={has_text_patch})"
                    ),
                    reason_code=REASON_CODE_EXCLUDED_SUBNODE_ACTION,
                )
            )
            return
        # F7: NARROW the try to op-field-dependent derivation only (rider/anchor
        # canonicalization, snapshot/identity build). Caller/config errors are
        # already handled above, so a caught exception here is a genuine op-shape
        # defect, not a mislabelled configuration error.
        try:
            precursor = build_node_replace_precursor(
                op,
                source_scope_id=source_scope_id,
                source_unit_id=source_unit_id,
                producer_phase=producer_phase,
                disposition_reason_code=disposition_reason_code,
                payload_lookup=payload_lookup,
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

    Requires an EXACT :class:`FiNodeReplaceCandidatePrecursor` (F2): a duck-typed
    object that merely exposes ``is_materiality_complete`` / ``candidate_id`` /
    ``_snapshot`` raises :class:`TypeError` and never emits a record. Raises
    :class:`PrecursorNotMaterialityComplete` unless
    ``precursor.unresolved_materiality_fields == frozenset()``. Consumes ONLY the
    immutable snapshot taken at build time (F2) — no raw-prose rescan, no re-read
    of the mutable op, no singleton-defines-own-population shortcut. This is the
    ONE registered projector. A complete precursor is guaranteed to carry a bound
    payload commitment, a non-empty target region, and a usable date, so this never
    raises a ``ValueError`` for a complete precursor (F5).
    """
    # F2: exact-type the public boundary. ``isinstance`` would admit a subclass;
    # ``type(...) is ...`` rejects any duck-typed forgery outright.
    if type(precursor) is not FiNodeReplaceCandidatePrecursor:
        raise TypeError(
            "project_node_replace_precursor requires a FiNodeReplaceCandidatePrecursor, "
            f"got {type(precursor).__name__}"
        )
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
