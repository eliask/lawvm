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

* **Narrow capture (F3/F4/P7).** Only a typed node-level structural REPLACE op may
  become a precursor: :func:`is_node_replace_family` guards ``op_type ==
  OpType.REPLACE`` AND a node-level target read from the TYPED ``lo.target.special``
  (a facet ``HEADING`` / ``INTRO`` / ``TABLE`` / ``FOOTNOTE`` / … is NOT node-level;
  the lossy legacy ``target_special`` column maps only heading/intro, P7-F3) AND a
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
* **Unique-source payload materiality, target-bound + basis-coherent (F1/P4-F1).**
  Payload PRESENCE (``lo.payload is not None``) is insufficient. Completeness clears
  the ``payload`` field ONLY when an opt-in caller supplies an EXACT
  :class:`SourcePayloadLookupResult` (``type(...) is`` — a duck-typed lookup is
  rejected) whose ``lookup_status == "unique"``, whose ``payload_ir`` is not None,
  whose ``payload_basis`` is in the CLOSED sanctioned producer set
  (``{"body_inventory", "coverage_payload_ref"}`` — ``"none"`` / ``"forged"`` /
  unknown carries no source-owned payload), which is INTERNALLY COHERENT for its
  basis (a ``"body_inventory"`` payload requires ``body_lookup_status == "unique"``
  AND exactly one ``body_candidate`` — the dataclass validates none of its fields at
  runtime, so an impossible ``unique`` payload over a ``missing`` body lookup must
  not complete; ``"coverage_payload_ref"`` is the sanctioned non-body-unique case),
  whose ``query`` is BOUND to this op's resolved target (a unique verdict for a
  DIFFERENT unit does NOT complete), and whose ``payload_ir`` is the SAME closed
  projection as ``lo.payload``. Absent a verdict (the automatic strict-rejection
  capture site passes ``None``) the payload stays UNRESOLVED → incomplete. The
  verdict carrier has no source-model identity, so the query key proves TARGET
  equality, NOT source-occurrence provenance (typed carrier residual).
* **Non-empty string source identity (F2).** ``source_statute`` and ``op_id`` clear
  materiality only as genuine non-empty, non-whitespace STRINGS; ``None`` /
  whitespace stays UNRESOLVED (``AmendmentOp`` does not runtime-validate them).
* **Validated temporal projection (F3/F5).** A SINGLE validator
  (:func:`_validated_source_dates`) drives BOTH the completeness gate and the
  projected ``EffectiveTimeScope``, so they can never disagree: every non-empty
  temporal field (``effective`` / ``enacted`` / ``expires``) must parse (a
  non-empty invalid one → incomplete, never silently projected), ``valid_from`` is
  the validated ``effective`` else validated ``enacted`` date, and the record
  commits the parser's CANONICAL date — never a raw op string. An empty target
  region also stays unresolved; a complete precursor never triggers a projector
  ``ValueError``.
* **Distinct material identity via CANONICAL commitments (F4).** The committed
  payload, the FULL source occurrence (artifact id + quote hash + byte span, not
  just ``(start, end)``), the branch, the effective-time scope, and the ordered
  ``lo.applicability`` extent all fold into ``candidate_id`` so two payload / time /
  applicability / branch alternatives at one address — and one op at two distinct
  source occurrences — get DISTINCT ids. ``extent_commitment`` is the CANONICAL
  ``applicability_extent_commitment`` over the CANONICAL ordered applicability
  projection (order significant), so a later claim/verifier binds the SAME
  commitment. The evidence lookup ``payload_basis`` is provenance, NOT legal
  materiality: it is EXCLUDED from the candidate id and the payload-materiality
  commitment (kept only on ``payload_evidence_basis`` for audit), so two identical
  legal candidates from different bases collapse identically. Set-valued riders are
  deduplicated + order-normalized; a COMPLETE precursor must carry a source anchor.
* **Totality with narrowed op-shape catch (F5/F6/F7).**
  :class:`NodeReplaceCandidateObserver` converts every constructor-accepted
  boundary op — including one carrying a non-``OpType`` ``op_type`` — into a typed
  lane entry with a closed reason code. ALL caller configuration (empty
  ``source_scope_id`` / ``source_unit_id`` / ``producer_phase`` / empty
  ``disposition_reason_code`` / mistyped ``payload_lookup``) is validated BEFORE the
  op-shape check and raises a DISTINCT
  :class:`NodeReplaceObserverConfigurationError`, never mislabelled as an excluded
  malformed op nor counted. The op-shape ``try`` encloses ONLY the narrow
  :func:`_check_op_shape` adapter and catches ONLY its dedicated exception, so a
  genuine op-field defect becomes ``excluded`` while any INTERNAL build defect
  propagates loudly. Every observed op lands in EXACTLY one lane — accepted /
  rejected / excluded — with conservation
  (:meth:`NodeReplaceCandidateObserver.is_conserved`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any

from lawvm.core.branch_authority import ENACTED_AUTHORITY
from lawvm.core.filter_result import FilterResult, RejectedItem
from lawvm.core.ir import LegalAddress, ScopePredicate
from lawvm.core.promotion_chain_carriers.hashing import content_address
from lawvm.core.provenance import SourceAnchor
from lawvm.core.semantic_types import StructuralAction
from lawvm.finland.ops import AmendmentOp, OpType

if TYPE_CHECKING:
    from lawvm.core.promotion_chain_carriers.candidate_set import CandidateRecord
    from lawvm.finland.body_pairing import ObservedBodyUnit
    from lawvm.finland.source_model import (
        SourceBodyUnitQuery,
        SourcePayloadLookupResult,
    )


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
# This sidecar hard-codes ``authority_regime="fi_enacted"`` and the enacted default
# branch (P5-F3): a precursor may only complete when the op's source PROVES enacted
# authority (``authority_layer == "enacted"``). A proposal / draft / consultation /
# editorial / oracle op — or one with no source — leaves this field unresolved, so a
# genuinely non-enacted op is never projected under a false ``fi_enacted`` regime.
MATERIALITY_FIELD_AUTHORITY_REGIME = "authority_regime"

CLOSED_MATERIALITY_FIELDS: frozenset[str] = frozenset(
    {
        MATERIALITY_FIELD_SOURCE_STATUTE,
        MATERIALITY_FIELD_EFFECTIVE_TIME_SCOPE,
        MATERIALITY_FIELD_OP_ID,
        MATERIALITY_FIELD_PAYLOAD,
        MATERIALITY_FIELD_TARGET_REGION,
        MATERIALITY_FIELD_SOURCE_SPAN,
        MATERIALITY_FIELD_AUTHORITY_REGIME,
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

# The CLOSED set of payload-lookup bases a source-model producer actually emits for
# a source-OWNED payload (P4-F1). These are the exact ``payload_basis`` literals the
# two producers name — ``lookup_payload_ir`` emits ``"body_inventory"`` and
# ``lookup_payload_ir_for_coverage_ref`` emits ``"coverage_payload_ref"``
# (``source_model.py`` 1100-1156); ``"none"`` (and any other / forged value) carries
# no source-owned payload. A basis NOT in this set → payload stays unresolved.
_SANCTIONED_PAYLOAD_BASES: frozenset[str] = frozenset(
    {"body_inventory", "coverage_payload_ref"}
)

# The CLOSED set of typed ``LegalAddress.path`` kinds the FI legacy target
# representation (``ops._lo_target_record`` + ``TargetSelectorCodecV1``) can carry
# faithfully: the primary units {part, chapter, section} plus the descendant units
# {subsection, item, subitem}. Any OTHER path kind is silently DROPPED by
# ``_lo_target_record`` (which only reads those keys), so a typed target carrying it
# cannot be faithfully represented — the address derivation returns no usable node
# region (→ incomplete), never a silently-widened ancestor (P7-F2).
_FI_PRIMARY_PATH_KINDS: frozenset[str] = frozenset({"part", "chapter", "section"})
_FI_DESCENDANT_PATH_KINDS: frozenset[str] = frozenset({"subsection", "item", "subitem"})
_FI_NODE_PATH_KINDS: frozenset[str] = _FI_PRIMARY_PATH_KINDS | _FI_DESCENDANT_PATH_KINDS

# Source dates commit in strict EXTENDED-calendar ISO form ``YYYY-MM-DD`` only
# (P3-F3 residual decision). ``date.fromisoformat`` ALSO accepts ISO basic
# (``20200201``) and week (``2020-W05-6``) forms and canonicalizes them to
# ``2020-02-01``; a legal date must not silently change spelling that way, so those
# forms are rejected here as temporally incomplete. This fixed-width shape check
# is clearer than a classifier regex and admits ASCII ``YYYY-MM-DD`` only.


def _parse_strict_extended_iso_date(raw: str) -> date | None:
    """Parse ``raw`` strictly as extended-calendar ``YYYY-MM-DD``, else ``None``.

    A source date is committed only in ``YYYY-MM-DD`` form (P3-F3 residual). ISO
    basic / week forms that ``date.fromisoformat`` would accept and re-spell are
    rejected (``None``) so a non-``YYYY-MM-DD`` spelling can never silently
    canonicalize into a projected record.
    """
    if type(raw) is not str or len(raw) != 10:
        return None
    digits = raw[:4] + raw[5:7] + raw[8:]
    if (
        raw[4] != "-"
        or raw[7] != "-"
        or not digits.isascii()
        or not digits.isdigit()
    ):
        return None
    from lawvm.finland.helpers import _parse_iso_date

    return _parse_iso_date(raw)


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

    Empty ``source_scope_id`` / ``source_unit_id`` / ``producer_phase``, an empty
    ``disposition_reason_code``, or a mistyped ``payload_lookup`` is a programming
    error by the party wiring the observer, NOT a defect in the observed op (F5). It
    is raised to the caller (loud) instead of being silently mislabelled an
    ``excluded`` "malformed op"; ALL caller config is validated BEFORE the op-shape
    check, which is narrowed to op-field derivation only.
    """


class _MalformedNodeReplaceOpError(Exception):
    """Internal: a genuine op-FIELD-shape defect at a constructor-accepted boundary.

    Raised ONLY by :func:`_check_op_shape` (the narrow op-field-access adapter) for
    a boundary value the op-type/family gates could not reject — a non-``str``
    set-valued rider, a non-``SourceAnchor`` source anchor, or a non-``ScopePredicate``
    applicability element. The observer catches EXACTLY this type and converts it to
    a typed ``excluded`` malformed rejection (F5/F6). Every OTHER exception raised
    while building a precursor is an internal defect and propagates loudly, never
    mislabelled as a malformed op.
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


def _typed_target_facet(op: AmendmentOp) -> object | None:
    """The op's target FACET, read from the TYPED ``lo.target`` when available (P7-F3).

    Node-family membership is a property of the TYPED target, not the LOSSY legacy
    ``target_special`` column. ``ops._lo_target_record`` maps ONLY heading/intro into
    ``target_special``; every OTHER typed ``FacetKind`` (``TABLE``, ``FOOTNOTE``,
    ``EDITORIAL_NOTICE`` …) falls through to ``None``, so a facet REPLACE would slip
    the column-based gate and be admitted as a node REPLACE (the P7-F3 hole).

    Returns the typed ``lo.target.special`` (a ``FacetKind`` or ``None``) whenever the
    op carries a lowered ``LegalAddress`` target; ``None`` == a whole-node target.
    Falls back to the legacy column ONLY for a bare pre-enrichment op with no lowered
    target (or a non-``LegalAddress`` typed target that could not be trusted), where
    the column is the sole representation. ANY non-``None`` result means the target is
    a facet / sub-node target, i.e. NOT a node-level REPLACE.
    """
    lo = op.lo
    if lo is not None and type(lo.target) is LegalAddress:
        return lo.target.special
    return op.target_cols.target_special or None


def is_node_replace_family(op: AmendmentOp) -> bool:
    """True iff ``op`` is a node-level structural REPLACE (the only capturable family).

    Guards on the TYPED op fields, never the call-site name: ``op_type`` must be
    :attr:`OpType.REPLACE`, the target must be node-level (no typed facet
    ``lo.target.special`` — heading/intro/table/footnote/… are all facet targets,
    P7-F3), AND the lowered action must be a genuine node-structural REPLACE with no
    text-patch payload (F3 — a typed ``TEXT_PATCH`` / ``META`` sub-node action wrapped
    as legacy ``OpType.REPLACE`` is NOT a node REPLACE). An INSERT/REPEAL/RENUMBER op,
    a facet REPLACE, or a text/meta sub-node action is not a node-REPLACE candidate.
    """
    if not isinstance(op, AmendmentOp):
        return False
    if not isinstance(op.op_type, OpType):
        return False
    if op.op_type != OpType.REPLACE:
        return False
    if _typed_target_facet(op) is not None:
        return False
    if not _lo_is_node_structural_replace(op):
        return False
    return True


def _present_label(value: object) -> str | None:
    """The label when it is a genuine non-whitespace ``str``, else ``None`` (P5-F4).

    A target column read for an address segment clears materiality ONLY as a real
    non-empty, non-whitespace string. ``target_cols`` does not runtime-validate its
    columns, so a whitespace-only label would be truthy-present under a bare ``or ""``
    test yet be rejected by ``CandidateRecord`` (which strips it and requires
    non-empty) — the P5-F4 "complete but un-projectable" hole. Mirror the
    ``_is_nonempty_str`` discipline for every emitted address label.
    """
    if type(value) is str and value.strip():
        return value
    return None


def _node_address_from_typed_target(target: LegalAddress) -> tuple[list[tuple[str, str]], list[str]]:
    """Ordered node-level (address_pairs, region) DERIVED FROM the typed LegalAddress.

    The typed ``lo.target`` is the source of truth (P7-F2): the lossy legacy
    ``op.target_cols`` erase valid typed facets before any check runs — a blank/
    non-digit subsection collapses to ``target_paragraph=None``, an empty-string
    enclosing chapter/part is dropped by the codec's truthiness admission, and
    ``LegalAddress.ordinals`` / ``LegalAddress.root`` are never read at all. Deriving
    the address here from ``target.path`` (with ``ordinals`` / ``root`` / ``special``
    inspected directly) means any typed target richness the emitted
    :class:`CandidateRecord` — and the FI column/lookup representation it must round-
    trip through — cannot faithfully carry makes the target INCOMPLETE (empty region),
    never a silently-widened ancestor/body address.

    Rejects (→ ``[], []`` == no usable node region → incomplete):

    * a facet ``special`` (a non-node target — also excluded upstream by the family
      gate; defense in depth);
    * a non-empty ``ordinals`` disambiguator or a non-``None`` ``root`` compartment —
      first-class typed identity the legacy columns cannot carry;
    * a path segment whose ``kind`` is outside the closed set the legacy target
      representation supports ({part, chapter, section, subsection, item, subitem}) —
      an unsupported kind is dropped by ``_lo_target_record`` and cannot be pinned;
    * a present-but-blank / non-``str`` label on ANY segment (mirrors
      ``CandidateRecord``'s own strip-empty rejection);
    * a NON-digit subsection label — the legacy ``target_paragraph`` column is
      ``int(sub)`` only, so a non-digit subsection cannot be faithfully carried;
    * a path with no primary FI unit (part/chapter/section).
    """
    if target.special is not None:
        return [], []
    if target.ordinals:
        return [], []
    if target.root is not None:
        return [], []
    address_pairs: list[tuple[str, str]] = []
    saw_primary = False
    for element in target.path:
        if type(element) is not tuple or len(element) != 2:
            return [], []
        kind, label = element
        if type(kind) is not str or kind not in _FI_NODE_PATH_KINDS:
            return [], []
        if _present_label(label) is None:
            return [], []
        if kind == "subsection" and not label.isdigit():
            return [], []
        if kind in _FI_PRIMARY_PATH_KINDS:
            saw_primary = True
        address_pairs.append((kind, label))
    if not saw_primary or not address_pairs:
        return [], []
    region = [f"{pair_kind}:{value}" for pair_kind, value in address_pairs]
    return address_pairs, region


def _node_address(op: AmendmentOp) -> tuple[list[tuple[str, str]], list[str]]:
    """Ordered node-level (address_pairs, region) for the op's target.

    Prefers the TYPED ``lo.target`` (:func:`_node_address_from_typed_target`, P7-F2)
    as the source of truth. Falls back to the lossy legacy columns
    (:func:`_node_address_from_cols`) ONLY for a bare pre-enrichment op with no
    lowered target (or a non-``LegalAddress`` typed target) — the sole case where the
    columns are the only representation and a typed target cannot be read.
    """
    lo = op.lo
    if lo is not None and type(lo.target) is LegalAddress:
        return _node_address_from_typed_target(lo.target)
    return _node_address_from_cols(op)


def _node_address_from_cols(op: AmendmentOp) -> tuple[list[tuple[str, str]], list[str]]:
    """Ordered node-level (address_pairs, region) from the LEGACY columns (fallback).

    Used ONLY for a bare op with no lowered ``LegalAddress`` target (:func:`_node_address`
    dispatches the typed path otherwise). The FI compat record ALWAYS carries the
    primary focus label in
    ``target_section`` and labels its kind on ``target_unit_kind``: a chapter
    REPLACE has ``target_unit_kind="chapter"``, ``target_section="7"``,
    ``target_chapter=None`` (``ops.py:_lo_target_record`` 715-766). So the focus
    segment must be labelled by ``target_unit_kind`` — emitting ``section:7`` for a
    chapter REPLACE is the P4-F2 mislabel. This mirrors
    ``TargetSelectorCodecV1.from_legacy`` (``target_selector_codec.py`` 91-119):
    a part / chapter focus lives in ``target_section`` under its own kind, with the
    enclosing ``part`` / ``chapter`` columns as scope; a section focus carries
    optional enclosing part+chapter scope. Excludes the facet ``target_special``
    (a facet target is excluded upstream); an empty result means no usable node
    target region.
    """
    cols = op.target_cols
    # P6-F4: distinguish a segment that is ABSENT (``None`` — fine) from one that is
    # PRESENT-but-BLANK (a whitespace/empty/non-str label that yields no usable
    # segment). Silently DROPPING a present-but-blank descendant/scope while keeping
    # its ancestor WIDENS the malformed target to a less-specific address that then
    # looks resolved (sol's ``(("section","5"),("item","   "))`` → ``(("section","5"),)``).
    # Instead, ANY present-but-blank consumed segment — over the WHOLE path (focus +
    # every enclosing scope + every descendant) — means there is NO usable node target
    # region, so materiality stays unresolved (incomplete), never widened. This mirrors
    # ``CandidateRecord``'s own strip-empty rejection, keeping "complete ⟹ projects".
    for raw_segment in (
        cols.target_part,
        cols.target_chapter,
        cols.target_section,
        cols.target_item,
        cols.target_subitem,
    ):
        if raw_segment is not None and _present_label(raw_segment) is None:
            return [], []
    # ``target_paragraph`` is consumed via ``str(...)`` and is normally an ``int``; a
    # present paragraph that is not a genuine ``int`` or non-blank ``str`` is likewise a
    # malformed, droppable segment (never ``str()``-dispatched on a lying value).
    paragraph_raw = cols.target_paragraph
    if paragraph_raw is not None:
        if type(paragraph_raw) is int:
            pass  # ``str(int)`` is always a usable non-blank label
        elif type(paragraph_raw) is str:
            if _present_label(paragraph_raw) is None:
                return [], []
        else:
            return [], []
    kind = str(cols.target_unit_kind or "")
    focus_label = _present_label(cols.target_section)
    part_scope = _present_label(cols.target_part)
    chapter_scope = _present_label(cols.target_chapter)
    item_label = _present_label(cols.target_item)
    subitem_label = _present_label(cols.target_subitem)
    address_pairs: list[tuple[str, str]] = []
    if kind == "part":
        # A part is the focus; the redundant ``target_part`` column mirrors the
        # focus and collapses into it (codec W2), so emit only the part focus.
        if focus_label is not None:
            address_pairs.append(("part", focus_label))
    elif kind == "chapter":
        # Optional enclosing part scope; the chapter is the focus.
        if part_scope is not None:
            address_pairs.append(("part", part_scope))
        if focus_label is not None:
            address_pairs.append(("chapter", focus_label))
    else:
        # Section focus (any other / empty unit kind defaults to section, mirroring
        # the codec): enclosing part then chapter scope, then the section focus.
        if part_scope is not None:
            address_pairs.append(("part", part_scope))
        if chapter_scope is not None:
            address_pairs.append(("chapter", chapter_scope))
        if focus_label is not None:
            address_pairs.append(("section", focus_label))
    # Descendant focus segments (momentti / kohta / alakohta) apply to any focus. Any
    # present-but-blank segment already returned an empty region above (P6-F4), so a
    # present column here is guaranteed to yield a usable label — a blank one can never
    # be silently dropped-and-widened into a projectable ancestor-only record.
    if cols.target_paragraph is not None:
        paragraph_label = _present_label(str(cols.target_paragraph))
        if paragraph_label is not None:
            address_pairs.append(("paragraph", paragraph_label))
    if item_label is not None:
        address_pairs.append(("item", item_label))
    if subitem_label is not None:
        address_pairs.append(("subitem", subitem_label))
    region = [f"{pair_kind}:{value}" for pair_kind, value in address_pairs]
    return address_pairs, region


def _norm_token_or_none(value: object) -> str | None:
    """``_norm_num_token`` of an EXACT non-blank ``str``, else ``None`` (P6, total).

    Total over adversarial DATA: a non-``str`` label/scope (a lying scalar), or one
    that normalizes to empty/whitespace, is treated as ABSENT rather than dispatching
    string ops on a lying value or crashing ``re.sub`` on a non-``str``. Used
    symmetrically by both query-key derivations and the candidate/query binding so a
    forged verdict field cannot slip past a ``==`` on a lying value.
    """
    if type(value) is not str:
        return None
    from lawvm.finland.helpers import _norm_num_token

    normalized = _norm_num_token(value)
    return normalized or None


# Sentinel: a scope scalar that is PRESENT but is NOT a producer-emittable concrete
# scope (a non-``str``, or a ``str`` that normalizes empty). It is DISTINCT from
# ``None`` (absent) — collapsing present-invalid into absent is the P7-F1 hole, where
# a present-but-blank query scope was silently reclassified as an unscoped query and
# then matched an actually-unscoped op. Present-invalid must be a typed rejection.
_PRESENT_INVALID: object = object()


def _classify_query_scope(value: object) -> object | None:
    """Classify an OPTIONAL query scope scalar (``SourceBodyUnitQuery.chapter`` / ``part``).

    * ``None``             → ABSENT (an unscoped query names no such scope);
    * a non-blank ``str``  → PRESENT-VALID (returns the ``_norm_num_token`` token);
    * anything else        → ``_PRESENT_INVALID`` (a non-``str``, or a whitespace/empty
      ``str`` that normalizes away — NOT a value the real query producer emits, so it
      can never be silently treated as absence, P7-F1).
    """
    if value is None:
        return None
    if type(value) is not str:
        return _PRESENT_INVALID
    from lawvm.finland.helpers import _norm_num_token

    normalized = _norm_num_token(value)
    return normalized or _PRESENT_INVALID


def _classify_candidate_scope(value: object) -> object | None:
    """Classify an OPTIONAL candidate scope scalar (``ObservedBodyUnit.chapter_label`` /
    ``part_label``).

    An ``ObservedBodyUnit`` uses the empty string ``""`` as its UNSCOPED default, and
    the real source index treats a falsy ``chapter_label`` / ``part_label`` as absent
    (``source_model.py`` 304-305). So ``None`` OR ``""`` → ABSENT here. A non-blank
    ``str`` → PRESENT-VALID (normalized token). A NON-``str`` (or a whitespace ``str``
    that normalizes empty) is not a producer-emittable concrete scope →
    ``_PRESENT_INVALID`` (P7-F1: a ``chapter_label=object()`` candidate must fail to
    bind, not relax an unscoped query as if it were absent).
    """
    if value is None:
        return None
    if type(value) is not str:
        return _PRESENT_INVALID
    if value == "":
        return None
    from lawvm.finland.helpers import _norm_num_token

    normalized = _norm_num_token(value)
    return normalized or _PRESENT_INVALID


def _query_scalar_grammar_ok(query: SourceBodyUnitQuery) -> bool:
    """Validate the COMPLETE query scalar grammar with EXACT types (P7-F1).

    Run BEFORE any status branching / normalization / key derivation on a
    caller-supplied verdict query: the required ``unit_kind`` and ``label`` must be
    genuine usable ``str``s (NO ``str(x or "")`` dispatch on a lying value), and each
    optional ``chapter`` / ``part`` scope must be ABSENT (``None``) or a valid concrete
    ``str`` — a PRESENT-INVALID scope (non-``str`` or whitespace) is not
    producer-emittable and fails the whole grammar rather than collapsing to absence.
    """
    if type(query.unit_kind) is not str or query.unit_kind == "":
        return False
    if _norm_token_or_none(query.label) is None:
        return False
    for scope in (query.chapter, query.part):
        if _classify_query_scope(scope) is _PRESENT_INVALID:
            return False
    return True


def _source_query_key_for_op(op: AmendmentOp) -> tuple[str, str, str | None, str | None]:
    """The normalized source-body query key (unit_kind, label, chapter, part) the
    real payload consumer would derive for THIS op's resolved target (F1/P4-F2).

    Mirrors how the canonical group key + ``AmendmentSourceModel.lookup_body_unit``
    derive the query (``group_ops.py`` 190-195, ``source_model.py`` 902-931,
    1061-1081): the FOCUS label is ALWAYS ``target_section`` (the FI compat record
    writes even a chapter/part focus into ``target_section`` with
    ``target_chapter=None`` — reading ``target_chapter`` here was the P4-F2 defect),
    the unit kind is ``target_unit_kind``, and ``target_chapter`` / ``target_part``
    are the enclosing scope QUALIFIERS. Every token is normalized with
    ``_norm_token_or_none`` (total over adversarial data); a missing / blank / non-str
    chapter/part is ``None``. Kept TOTAL and SYMMETRIC with
    :func:`_source_query_key_for_verdict` (same spellings, same None-vs-missing).
    """
    cols = op.target_cols
    return (
        str(cols.target_unit_kind or ""),
        _norm_token_or_none(cols.target_section) or "",
        _norm_token_or_none(cols.target_chapter),
        _norm_token_or_none(cols.target_part),
    )


def _source_query_key_for_verdict(
    query: SourceBodyUnitQuery,
) -> tuple[str, str, str | None, str | None]:
    """The normalized query key carried by a ``SourcePayloadLookupResult.query`` (F1).

    SYMMETRIC with :func:`_source_query_key_for_op` and total over adversarial data:
    a non-``str`` / blank label or scope on the (already exact-typed
    ``SourceBodyUnitQuery``) verdict query is normalized to ``None`` rather than
    crashing or trusting a lying value.
    """
    return (
        str(query.unit_kind or ""),
        _norm_token_or_none(query.label) or "",
        _norm_token_or_none(query.chapter),
        _norm_token_or_none(query.part),
    )


def _candidate_binds_query(candidate: ObservedBodyUnit, query: SourceBodyUnitQuery) -> bool:
    """True iff ``candidate`` is a body unit the real index could return for ``query``.

    A body verdict's candidates all come from the same query-specific
    ``lookup_body_unit`` call (``source_model.py`` 902-931, 1128-1156), so EVERY
    candidate — under EVERY body-status — must bind the query (P5-F1 / P6-F1 / P6-F2).
    The binding mirrors the source inventory index exactly (``source_model.py``
    301-313): a unit is indexed under its ``(kind, label, own_chapter, own_part)`` and
    the three scope-relaxed keys, so ``lookup_body_unit`` returns a unit for a query
    key ONLY when

    * ``kind`` and ``label`` match exactly (same ``_norm_num_token`` normalization), AND
    * for EVERY scope the QUERY names (chapter / part), the candidate CARRIES that
      scope AND it matches. A candidate MISSING a query-named scope FAILS — an
      unscoped ``section:5`` cannot be the indexed result for a ``chapter:7/section:5``
      query (P6-F1). Relaxation is legitimate ONLY in the opposite direction: an
      UNSCOPED query (chapter/part ``None``) accepts a candidate that carries concrete
      scopes.

    Total over adversarial DATA (the candidate is an exact ``ObservedBodyUnit`` but its
    scalar fields are unvalidated): a non-``str`` ``kind`` / ``label`` is treated as
    non-matching, and a PRESENT-INVALID candidate scope (a non-``str`` / whitespace
    ``chapter_label`` / ``part_label``) FAILS binding rather than relaxing an unscoped
    query as if it were absent (P7-F1). A lying scalar can only make binding FAIL,
    never spuriously succeed.
    """
    # Unit IDENTITY (kind, label): both sides genuine non-blank strings that match.
    if type(candidate.kind) is not str or type(query.unit_kind) is not str:
        return False
    if candidate.kind != query.unit_kind:
        return False
    cand_label = _norm_token_or_none(candidate.label)
    query_label = _norm_token_or_none(query.label)
    if cand_label is None or query_label is None or cand_label != query_label:
        return False
    # Scope binding, chapter then part. A PRESENT-INVALID scope on EITHER side is not a
    # producer-emittable concrete scope → binding FAILS (never treated as absence). For
    # every scope the QUERY names (present-valid), the candidate MUST carry AND match
    # it; an UNSCOPED query (absent) accepts a candidate that is absent OR carries a
    # valid concrete scope (legitimate relaxation only), but NOT a present-invalid one.
    for query_scope_value, candidate_scope_value in (
        (query.chapter, candidate.chapter_label),
        (query.part, candidate.part_label),
    ):
        query_scope = _classify_query_scope(query_scope_value)
        candidate_scope = _classify_candidate_scope(candidate_scope_value)
        if query_scope is _PRESENT_INVALID or candidate_scope is _PRESENT_INVALID:
            return False
        if query_scope is not None:
            if candidate_scope is None or candidate_scope != query_scope:
                return False
    return True


def _body_candidates_coherent(
    payload_lookup: SourcePayloadLookupResult,
    query: SourceBodyUnitQuery,
) -> bool:
    """UNCONDITIONAL body status↔candidate coherence, over BOTH bases (P5-F1/P5-F2).

    Both producers carry ``body_candidates = body_lookup.candidates`` and
    ``body_lookup_status = body_lookup.lookup_status`` (``source_model`` 1082-1114,
    1128-1156), so the cardinality/binding relation the ``lookup_body_unit`` producer
    can emit (``source_model`` 917-931) must hold WHATEVER the basis — a
    ``coverage_payload_ref`` verdict does not get to skip it (the P5-F2 hole was
    that all body checks were conditional on ``basis == "body_inventory"``):

    * ``body_candidates`` is an EXACT ``tuple`` (``type(...) is tuple`` rejects an
      empty tuple SUBCLASS whose ``__len__`` lies about its size);
    * every element is an EXACT :class:`ObservedBodyUnit`;
    * ``body_lookup_status`` is one of the three producer-emittable verdicts, and its
      cardinality is consistent AND its candidates are ALL query-bound: ``unique`` ⟺
      exactly one candidate that BINDS the query; ``missing`` ⟺ zero candidates;
      ``ambiguous`` ⟺ two or more candidates that EACH bind the query (P6-F2 — the
      producer's ambiguous candidates all come from the same query key, so cardinality
      alone is not enough; every candidate must bind).

    The ONLY thing that legitimately differs by basis (applied by the caller, not
    here) is whether body-uniqueness is REQUIRED for payload uniqueness.
    """
    from lawvm.finland.body_pairing import ObservedBodyUnit

    candidates = payload_lookup.body_candidates
    if type(candidates) is not tuple:
        return False
    if any(type(candidate) is not ObservedBodyUnit for candidate in candidates):
        return False
    status = payload_lookup.body_lookup_status
    # Exact-type the caller-supplied status BEFORE comparing (P6-F3 sibling): a lying
    # ``__eq__`` on a non-``str`` status must not relabel the cardinality/binding
    # relation. A non-``str`` status is not a producer-emittable verdict.
    if type(status) is not str:
        return False
    if status == "unique":
        return len(candidates) == 1 and _candidate_binds_query(candidates[0], query)
    if status == "missing":
        return len(candidates) == 0
    if status == "ambiguous":
        return len(candidates) >= 2 and all(
            _candidate_binds_query(candidate, query) for candidate in candidates
        )
    # Any other body_lookup_status is not a value the producer can emit.
    return False


def _resolved_payload(
    op: AmendmentOp,
    payload_lookup: SourcePayloadLookupResult | None,
) -> tuple[object, str] | None:
    """The UNIQUE-source payload (closed projection, basis) for the op, or None (F1).

    Presence of ``lo.payload`` is NOT sufficient. A payload is resolved only when:

    * an EXACT :class:`SourcePayloadLookupResult` verdict was supplied
      (``type(payload_lookup) is SourcePayloadLookupResult`` — a duck-typed object
      exposing the same attributes is rejected outright);
    * ``lookup_status == "unique"`` and ``payload_ir is not None`` (mirrors the
      real consumer at ``compile_group_surface.py`` lines 165-175);
    * the verdict's ``payload_basis`` is in the CLOSED sanctioned set the producers
      actually emit (``{"body_inventory", "coverage_payload_ref"}``); ``"none"`` /
      ``"forged"`` / any unknown basis carries no source-owned payload (P4-F1);
    * the verdict is INTERNALLY COHERENT for its basis (P4-F1): the exact
      ``SourcePayloadLookupResult`` dataclass runtime-validates none of its fields,
      so a ``"body_inventory"`` payload is trusted ONLY when the body lookup it is
      derived from is itself unique (``body_lookup_status == "unique"`` AND exactly
      one ``body_candidate`` — ``source_model.py`` 902-931, 1082-1114). A
      ``"coverage_payload_ref"`` payload is the distinct legitimate case where the
      payload may be unique even though the ordinary body lookup is not
      (``source_model.py`` 1117-1156), so no body-lookup uniqueness is required for
      it;
    * the verdict's ``query`` is bound to THIS op's resolved target (a ``unique``
      verdict for a DIFFERENT section/unit must not complete — verdict/target
      mismatch, not just IR equality);
    * ``op.lo.payload`` is present AND is the SAME closed projection as the
      verdict's ``payload_ir`` (consistency — the committed payload comes from the
      verdict, but must match the op it materializes).

    Returns ``(closed_projection, payload_basis)`` from the verdict, so the payload
    commitment is bound to the unique verdict for this target.

    CARRIER LIMITATION (typed residual, P4-F1): ``SourcePayloadLookupResult`` has NO
    source-artifact / source-model identity (``source_model.py`` 96-106). A genuine
    same-query, same-payload verdict obtained from a DIFFERENT source model is
    indistinguishable from one obtained from THIS op's source model. The query key
    below proves TARGET equality, NOT source-occurrence provenance; closing that gap
    needs a source-model identity on the verdict carrier and cannot be done from this
    lane (surfaced as a cross-lane carrier limitation).
    """
    from lawvm.finland.source_model import (
        SourceBodyUnitQuery,
        SourcePayloadLookupResult,
    )

    if payload_lookup is None:
        return None
    # Exact-type the verdict boundary: a duck-typed forgery cannot complete (F1).
    if type(payload_lookup) is not SourcePayloadLookupResult:
        return None
    # Exact-type the caller-supplied ``lookup_status`` BEFORE comparing (P6-F3 sibling):
    # a lying ``__ne__`` on a non-``str`` status must not pass the ``!= "unique"`` gate.
    if type(payload_lookup.lookup_status) is not str or payload_lookup.lookup_status != "unique":
        return None
    if payload_lookup.payload_ir is None:
        return None
    # Basis ALLOWLIST (P4-F1): only a basis a producer actually emits is source-owned.
    # Exact-type before the set-membership test (P6-F3 sibling): a lying ``__hash__`` /
    # ``__eq__`` on a non-``str`` basis must not spoof membership in the sanctioned set.
    basis = payload_lookup.payload_basis
    if type(basis) is not str or basis not in _SANCTIONED_PAYLOAD_BASES:
        return None
    # Exact-type the verdict's query BEFORE consuming it (the body-coherence and the
    # op-target binding both read it): a forged non-``SourceBodyUnitQuery`` query
    # cannot bind (F1).
    if type(payload_lookup.query) is not SourceBodyUnitQuery:
        return None
    # Validate the COMPLETE query scalar grammar with EXACT types BEFORE any status
    # branching, normalization, or key derivation (P7-F1): a present-but-invalid
    # ``unit_kind`` / ``label`` / ``chapter`` / ``part`` (a non-``str``, a ``str(x or "")``
    # dispatch target, or a whitespace scope) is a typed rejection, NEVER silently
    # reclassified as absence. Without this, a present-blank query scope would collapse
    # to an unscoped key and fabricate an exact match against an actually-unscoped op,
    # and the ``str(query.unit_kind or "")`` key derivation below would dispatch a lying
    # ``__str__``.
    if not _query_scalar_grammar_ok(payload_lookup.query):
        return None
    # UNCONDITIONAL body status↔candidate coherence over BOTH bases (P5-F1/P5-F2):
    # whatever ``body_lookup_status`` claims, the ``body_candidates`` cardinality +
    # query-binding must be consistent with what the ``lookup_body_unit`` producer
    # can emit. This is NOT skipped for ``coverage_payload_ref`` (the P5-F2 hole).
    if not _body_candidates_coherent(payload_lookup, payload_lookup.query):
        return None
    # Basis-CONDITIONAL requirement (the ONLY per-basis difference, P4-F1/P5-F2): a
    # ``body_inventory`` payload is unique ONLY over a unique single-candidate body
    # lookup, so it additionally REQUIRES ``body_lookup_status == "unique"``.
    # ``coverage_payload_ref`` is the sanctioned case where the payload may be unique
    # even though the ordinary body lookup is not, so it imposes no extra requirement.
    if basis == "body_inventory" and payload_lookup.body_lookup_status != "unique":
        return None
    # Bind the verdict to this op's target: a unique verdict whose query addresses a
    # different unit must NOT be consumed as this op's payload (F1).
    if _source_query_key_for_verdict(payload_lookup.query) != _source_query_key_for_op(op):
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


def _validated_source_dates(op: AmendmentOp) -> tuple[str, str, str] | None:
    """(valid_from, valid_to, recorded_at) as VALIDATED canonical ISO dates, or None.

    Single source of truth for both the completeness gate and the projection (F3/F5),
    so the gate and the record can never disagree on which date is used:

    * EVERY non-empty temporal field (``effective`` / ``enacted`` / ``expires``) MUST
      parse; a non-empty but unparseable one (e.g. ``"not-a-date"``) makes the op
      temporally incomplete (``None``) — it is never silently projected. This closes
      the case where an invalid ``effective`` hid behind a valid ``enacted``, and the
      case where a non-empty invalid ``expires`` silently became ``valid_to``.
    * ``valid_from`` is the validated ``effective`` date when present, else the
      validated ``enacted`` date; at least one must be present-and-valid.
    * ``recorded_at`` is the validated ``enacted`` date (``""`` when absent).
    * ``valid_to`` is the validated ``expires`` date (``""`` when absent).

    Every returned field is the parser's canonical ``date.isoformat()`` form (never a
    raw op string), so the projection commits the validated date the gate accepted.
    """
    source = op.lo.source if op.lo is not None else None
    if source is None:
        return None

    # A non-``str`` temporal field is a MALFORMED op (the observer excludes it via
    # ``_check_op_shape`` before build); on the direct-build path treat it as
    # temporally incomplete rather than crashing ``date.fromisoformat`` (P4-F3).
    for temporal_value in (source.effective, source.enacted, source.expires):
        if temporal_value is not None and type(temporal_value) is not str:
            return None

    effective_raw = source.effective or ""
    enacted_raw = source.enacted or ""
    expires_raw = source.expires or ""

    effective_date = _parse_strict_extended_iso_date(effective_raw) if effective_raw else None
    if effective_raw and effective_date is None:
        return None
    enacted_date = _parse_strict_extended_iso_date(enacted_raw) if enacted_raw else None
    if enacted_raw and enacted_date is None:
        return None
    expires_date = _parse_strict_extended_iso_date(expires_raw) if expires_raw else None
    if expires_raw and expires_date is None:
        return None

    from_date = effective_date or enacted_date
    if from_date is None:
        return None
    # INTERVAL COHERENCE (P5-F5): the exclusive ``valid_to`` (source ``expires``)
    # must not fall BEFORE ``valid_from``. ``EffectiveTimeScope`` does not order-check,
    # so an inverted interval (``effective=2020-02-01`` / ``expires=2019-12-31``) would
    # otherwise project ``valid_from > valid_to``. Mirror the kernel's rejection
    # (``core/ir.py`` ``ProvisionVersion`` ``effective > expires``): an inverted
    # interval is temporally INCOMPLETE. An equal boundary (zero-day exclusive window)
    # is permitted, as in the kernel.
    if expires_date is not None and from_date > expires_date:
        return None
    valid_from = from_date.isoformat()
    valid_to = expires_date.isoformat() if expires_date is not None else ""
    recorded_at = enacted_date.isoformat() if enacted_date is not None else ""
    return valid_from, valid_to, recorded_at


def _is_nonempty_str(value: object) -> bool:
    """True iff ``value`` is a non-empty, non-whitespace ``str`` (F2).

    ``AmendmentOp`` does not runtime-validate ``source_statute`` / ``op_id`` at
    construction, so ``None`` or a whitespace string would clear materiality under a
    bare ``!= ""`` test; require a genuine non-empty string instead.
    """
    return type(value) is str and value.strip() != ""


def _source_is_enacted_authority(op: AmendmentOp) -> bool:
    """True iff the op's source proves ENACTED authority (P5-F3).

    The projected record hard-codes ``authority_regime="fi_enacted"`` and the enacted
    default branch, so completeness must REQUIRE the source to be on the enacted
    authority layer (``authority_layer == "enacted"``). A proposal / draft /
    consultation / editorial / oracle op — or one with no ``lo.source`` at all — is
    NOT enacted, so its ``authority_regime`` materiality stays unresolved and it never
    projects under a false ``fi_enacted`` regime.

    Adversarial-total (P6-F3): ``authority_layer`` is EXACT-TYPED as a genuine ``str``
    BEFORE the equality, with the trusted ``ENACTED_AUTHORITY`` constant on the RIGHT
    only AFTER the type guard. A non-``str`` ``LyingAuthority`` whose ``__eq__`` returns
    true for ``"enacted"`` therefore never dispatches — it is not a ``str``, so it is
    not enacted. The whitespace-branch enacted DEFAULT (``_source_branch_id``) is thus
    only ever applied to a source that is genuinely enacted.
    """
    source = op.lo.source if op.lo is not None else None
    if source is None:
        return False
    authority = getattr(source, "authority_layer", None)
    return type(authority) is str and authority == ENACTED_AUTHORITY


def unresolved_materiality_fields_for_op(
    op: AmendmentOp,
    payload_lookup: SourcePayloadLookupResult | None = None,
) -> frozenset[str]:
    """Compute the CLOSED unresolved-materiality set from LIVE op state.

    Deterministic AST->materiality only; tests the actual op fields. A field is
    unresolved unless a USABLE closed value is present:

    * ``source_statute`` — a non-empty STRING statute id (``None`` / whitespace is
      NOT resolved, F2);
    * ``op_id`` — a non-empty STRING op id (``None`` / whitespace is NOT resolved,
      F2);
    * ``effective_time_scope`` — a REAL parseable effective/enacted date with every
      non-empty temporal field valid (a non-empty but unparseable string is NOT
      enough, F3/F5);
    * ``payload`` — a UNIQUE typed payload-lookup verdict bound to this target and
      consistent with ``op.lo.payload`` (presence of a raw ``lo.payload`` is NOT
      enough, F1);
    * ``target_region`` — a non-empty node-level target region (every emitted address
      label must be a genuine non-whitespace string, P5-F4);
    * ``source_span`` — a source anchor is present so the occurrence can be pinned
      (F4);
    * ``authority_regime`` — the op's source is on the ENACTED authority layer, so the
      hard-coded ``fi_enacted`` regime is truthful (a proposal/draft/etc. or
      source-less op is NOT enacted, P5-F3).
    """
    unresolved: set[str] = set()
    if not _is_nonempty_str(op.source_statute):
        unresolved.add(MATERIALITY_FIELD_SOURCE_STATUTE)
    if not _is_nonempty_str(op.op_id):
        unresolved.add(MATERIALITY_FIELD_OP_ID)
    if _validated_source_dates(op) is None:
        unresolved.add(MATERIALITY_FIELD_EFFECTIVE_TIME_SCOPE)
    if _resolved_payload(op, payload_lookup) is None:
        unresolved.add(MATERIALITY_FIELD_PAYLOAD)
    _, region = _node_address(op)
    if not region:
        unresolved.add(MATERIALITY_FIELD_TARGET_REGION)
    if _source_span_for_op(op) is None:
        unresolved.add(MATERIALITY_FIELD_SOURCE_SPAN)
    if not _source_is_enacted_authority(op):
        unresolved.add(MATERIALITY_FIELD_AUTHORITY_REGIME)
    return frozenset(unresolved)


def _op_source_anchor(op: AmendmentOp) -> SourceAnchor | None:
    """The op's canonical :class:`SourceAnchor` when present, else ``None``.

    ``_check_op_shape`` has already rejected a non-``SourceAnchor`` anchor as a typed
    malformed op, so a value returned here is a genuine ``SourceAnchor``.
    """
    lo = op.lo
    if lo is None or lo.source is None:
        return None
    return lo.source.source_anchor


def _source_span_for_op(op: AmendmentOp) -> tuple[int, int] | None:
    """Canonical byte span of the op's source clause, when an anchor is present.

    Returns ``None`` for a bare early precursor with no source anchor — never a
    fabricated span.
    """
    anchor = _op_source_anchor(op)
    if anchor is None:
        return None
    return (anchor.byte_offset, anchor.byte_offset + anchor.byte_len)


def _source_occurrence_key(op: AmendmentOp) -> dict[str, object] | None:
    """FULL source-anchor identity for the occurrence discriminator (F4).

    The byte ``(start, end)`` span is NOT a sufficient occurrence identity: two
    anchors at the same offsets in DIFFERENT artifacts, or over different verbatim
    quotes, are distinct source occurrences. Include ``source_artifact_id`` and
    ``quote_hash`` (the anchor's own identity fields, ``provenance.py`` 55-77), so
    those do not collide to one candidate id. ``None`` when no anchor is present.
    """
    anchor = _op_source_anchor(op)
    if anchor is None:
        return None
    return {
        "source_artifact_id": anchor.source_artifact_id,
        "byte_offset": anchor.byte_offset,
        "byte_len": anchor.byte_len,
        "quote_hash": anchor.quote_hash,
    }


def _check_op_shape(op: AmendmentOp) -> None:
    """Narrow op-FIELD-access adapter (F5): raise for a genuine boundary defect.

    The op-type / family gates have already run. This validates TOTALLY over the
    constructor-accepted boundary values the later build consumes — the set-valued
    rider CONTAINERS and their elements, the source anchor, the temporal fields and
    the branch id, and the applicability predicates — raising
    :class:`_MalformedNodeReplaceOpError` for a defect the observer converts to a
    typed ``excluded`` malformed rejection. Everything else in the build is internal
    logic: a defect there propagates loudly rather than being mislabelled malformed.
    """
    # Validate the rider CONTAINER itself before iterating (P4-F3): a
    # constructor-accepted ``named_row_targets=None`` must be a typed malformed op,
    # not a raw ``TypeError: 'NoneType' object is not iterable`` from the build.
    for rider_name in ("named_row_targets", "numbered_table_targets"):
        container = getattr(op, rider_name)
        if not isinstance(container, (tuple, list)):
            raise _MalformedNodeReplaceOpError(
                f"{rider_name} must be a tuple/list, got {type(container).__name__}"
            )
        for value in container:
            if not isinstance(value, str):
                raise _MalformedNodeReplaceOpError(
                    f"{rider_name} element must be str, got {type(value).__name__}"
                )
    lo = op.lo
    if lo is None:
        return
    if lo.source is not None:
        anchor = lo.source.source_anchor
        if anchor is not None and type(anchor) is not SourceAnchor:
            raise _MalformedNodeReplaceOpError(
                f"source_anchor must be a SourceAnchor, got {type(anchor).__name__}"
            )
        # Temporal + branch fields are consumed by the build (dates → the validated
        # temporal projection; branch_id → the projected/required branch identity);
        # ``OperationSource`` does not type-check them, so a non-``str`` there is a
        # MALFORMED op, not a raw ``TypeError: fromisoformat`` / bad-branch abort
        # (P4-F3).
        for temporal_name in ("effective", "enacted", "expires"):
            value = getattr(lo.source, temporal_name)
            if value is not None and type(value) is not str:
                raise _MalformedNodeReplaceOpError(
                    f"source.{temporal_name} must be a str or None, "
                    f"got {type(value).__name__}"
                )
        branch_id = lo.source.branch_id
        if branch_id is not None and type(branch_id) is not str:
            raise _MalformedNodeReplaceOpError(
                f"source.branch_id must be a str or None, got {type(branch_id).__name__}"
            )
        # Authority/status fields drive the enacted-authority materiality gate
        # (``_source_is_enacted_authority``). ``OperationSource`` does not type-check
        # them, so a non-``str`` authority (e.g. an adversarial ``LyingAuthority``) is a
        # MALFORMED op — excluded here rather than reaching the equality gate (P6-F3).
        for authority_name in ("authority_layer", "legal_status"):
            value = getattr(lo.source, authority_name, None)
            if value is not None and type(value) is not str:
                raise _MalformedNodeReplaceOpError(
                    f"source.{authority_name} must be a str or None, "
                    f"got {type(value).__name__}"
                )
    for index, predicate in enumerate(lo.applicability):
        if type(predicate) is not ScopePredicate:
            raise _MalformedNodeReplaceOpError(
                f"applicability[{index}] must be a ScopePredicate, got {type(predicate).__name__}"
            )


def _dedup_sorted(values: Any) -> list[str]:
    """Normalize a set-valued rider to a SORTED, DEDUPLICATED list of strings (F4).

    The riders are declared ``tuple[str, ...]`` set-valued, so ``("a", "b")`` and
    ``("a", "a", "b")`` must normalize to the same value (same candidate id). A
    non-``str`` element is a genuine op-shape defect; the observer's
    :func:`_check_op_shape` pre-check rejects it as a typed ``excluded`` malformed
    op BEFORE the build (F5/F6), so this guard is defense-in-depth for a direct
    :func:`build_node_replace_precursor` caller rather than the observer path.
    """
    normalized: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            raise TypeError(f"set-valued rider must be str, got {type(value).__name__}")
        normalized.add(value)
    return sorted(normalized)


def _applicability_projection(op: AmendmentOp) -> Any:
    """CANONICAL ordered applicability projection (F4).

    Delegates to the canonical owner
    :func:`lawvm.core.promotion_chain_carriers.execution_subject.closed_scope_predicate_projection`
    — outer predicate ORDER is significant and preserved (only the ``includes`` set
    within each predicate is sorted). This is the exact projection a later
    ``CandidateClaim`` / verifier binds via ``applicability_extent_commitment``, so
    the sidecar's extent commitment matches theirs; and ordered alternatives
    (``territory`` then ``person`` vs the reverse) get DISTINCT extents + ids.
    """
    lo = op.lo
    if lo is None:
        return []
    from lawvm.core.promotion_chain_carriers.execution_subject import (
        closed_scope_predicate_projection,
    )

    return closed_scope_predicate_projection(lo.applicability)


def _source_branch_id(op: AmendmentOp) -> str:
    """The op's branch id (first-class candidate materiality, F4), defaulted.

    A WHITESPACE-only ``branch_id`` is treated as ABSENT → the canonical enacted
    default (P4-F3): ``BranchContext`` accepts an empty branch for enacted authority
    (``branch_authority.py`` 136-155), but ``CandidateRecord`` strips required fields
    and rejects a blank one (``candidate_set.py`` 120-123). Preserving truthy
    whitespace here made a precursor "materiality-complete" yet un-projectable,
    breaking the "complete ⟹ projects without raising" invariant; canonicalizing
    whitespace to the enacted default keeps the gate and the projector consistent.
    """
    source = op.lo.source if op.lo is not None else None
    if source is None:
        return _FI_DEFAULT_BRANCH_ID
    branch_id = source.branch_id
    if type(branch_id) is str and branch_id.strip():
        return branch_id
    return _FI_DEFAULT_BRANCH_ID


def _discriminator(
    op: AmendmentOp,
    payload_commitment: str | None,
    time_key: list[str],
    applicability_key: Any,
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
    ``payload_evidence_basis`` is EVIDENCE PROVENANCE only (F4): it is NOT part of
    the payload-materiality commitment or the candidate id — it never splits two
    otherwise-identical legal candidates — and is kept solely for audit.
    """

    action_family: str
    target_address: tuple[tuple[str, str], ...]
    target_region: tuple[str, ...]
    payload_commitment: str | None
    payload_evidence_basis: str | None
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
        payload_evidence_basis: str | None = None
    else:
        payload_projection, payload_evidence_basis = resolved
        # The payload-MATERIALITY commitment carries only legal materiality — the
        # source statute + the exact closed payload. The evidence lookup BASIS is
        # provenance, NOT legal materiality, so it is deliberately EXCLUDED here (F4):
        # two identical legal candidates sourced via different bases must commit and
        # id-collapse identically. The basis is retained separately for audit.
        payload_commitment = content_address(
            _DOMAIN_PAYLOAD,
            {
                "source_statute": op.source_statute,
                "payload": payload_projection,
            },
        )
    dates = _validated_source_dates(op)
    if dates is None:
        valid_from, valid_to, recorded_at = "", "", ""
    else:
        valid_from, valid_to, recorded_at = dates
    branch_id = _source_branch_id(op)
    # Extent binds the CANONICAL applicability commitment owner (F4), so a later
    # claim/verifier computing ``applicability_extent_commitment`` over the same
    # applicability projection binds the SAME commitment; ordered applicability
    # alternatives commit differently.
    from lawvm.core.promotion_chain_carriers.execution_subject import (
        applicability_extent_commitment,
    )

    extent_commitment = applicability_extent_commitment(_applicability_projection(op))
    return _MaterialitySnapshot(
        action_family=_FI_REPLACE_ACTION_FAMILY,
        target_address=tuple(address_pairs),
        target_region=tuple(region),
        payload_commitment=payload_commitment,
        payload_evidence_basis=payload_evidence_basis,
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
        # P4-F4: validate caller config by its DECLARED type (non-empty ``str``),
        # mirroring the observer — including ``producer_phase``, which was previously
        # unvalidated here. Truthy non-strings / whitespace do not clear the public
        # ``str`` signature.
        if not _is_nonempty_str(self.source_scope_id):
            raise ValueError("source_scope_id must be a non-empty string")
        if not _is_nonempty_str(self.source_unit_id):
            raise ValueError("source_unit_id must be a non-empty string")
        if not _is_nonempty_str(self.producer_phase):
            raise ValueError("producer_phase must be a non-empty string")
        if not _is_nonempty_str(self.disposition_reason_code):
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
            _applicability_projection(self.op),
        )
        candidate_id = "fi_nrp:" + content_address(
            _DOMAIN_CANDIDATE_ID,
            {
                "source_unit_id": self.source_unit_id,
                "construction_family": _CONSTRUCTION_FAMILY,
                # FULL source-occurrence identity (F4): artifact id + quote hash +
                # byte span, so two anchors at the same offsets in different
                # artifacts / over different quotes do NOT collide to one id.
                "source_occurrence": _source_occurrence_key(self.op),
                # branch is first-class candidate materiality (F4): branch-a vs
                # branch-b alternatives must get DISTINCT ids.
                "branch_id": snapshot.branch_id,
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

    @property
    def payload_evidence_basis(self) -> str | None:
        """The payload lookup basis kept for AUDIT only (F4).

        Evidence provenance, NOT legal materiality: it is deliberately absent from
        ``candidate_id`` and the payload-materiality commitment, so it never splits
        two otherwise-identical legal candidates. ``None`` when the payload is
        unresolved.
        """
        return self._snapshot.payload_evidence_basis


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

        Raises :class:`NodeReplaceObserverConfigurationError` for ANY caller/config
        error (empty scope/unit/phase, empty ``disposition_reason_code``, or a
        mistyped ``payload_lookup``) BEFORE the op is counted (F5/F7). Every other
        outcome — including a non-``OpType`` ``op_type`` (F6) — is a typed lane
        entry, so ``is_conserved`` holds.
        """
        # F5/F7 + P4-F4: validate ALL caller metadata BY ITS DECLARED TYPE BEFORE
        # counting or classifying. Each is a programming error by the observer's
        # wiring, not an op-shape defect, and must not be mislabelled
        # ``excluded_malformed_op`` (nor inflate the considered count). Truthiness is
        # insufficient — a truthy non-string (e.g. ``source_scope_id=1``) or a
        # whitespace-only value must NOT pass the public ``str`` signature, so each
        # required field is checked with ``_is_nonempty_str`` (exact ``type(x) is
        # str`` + non-whitespace).
        if not (
            _is_nonempty_str(source_scope_id)
            and _is_nonempty_str(source_unit_id)
            and _is_nonempty_str(producer_phase)
        ):
            raise NodeReplaceObserverConfigurationError(
                "observer requires non-empty string source_scope_id, source_unit_id, "
                f"and producer_phase (got source_scope_id={source_scope_id!r}, "
                f"source_unit_id={source_unit_id!r}, producer_phase={producer_phase!r})"
            )
        if not _is_nonempty_str(disposition_reason_code):
            raise NodeReplaceObserverConfigurationError(
                "observer requires a non-empty string disposition_reason_code "
                f"(got {disposition_reason_code!r})"
            )
        if payload_lookup is not None:
            from lawvm.finland.source_model import SourcePayloadLookupResult

            if type(payload_lookup) is not SourcePayloadLookupResult:
                raise NodeReplaceObserverConfigurationError(
                    "payload_lookup must be a SourcePayloadLookupResult or None "
                    f"(got {type(payload_lookup).__name__})"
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
        typed_facet = _typed_target_facet(op)
        if typed_facet is not None:
            self._excluded.append(
                RejectedItem(
                    item=op,
                    reason=(
                        "facet/text sub-node REPLACE "
                        f"(target facet={typed_facet!r}) is not a node-level REPLACE"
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
        # F5: NARROW op-field validation. The try encloses ONLY the op-field-access
        # adapter, and catches ONLY its dedicated exception, so a genuine boundary
        # defect (non-str rider / non-SourceAnchor anchor / non-ScopePredicate
        # applicability) becomes a typed excluded rejection, while any INTERNAL
        # defect in the build below propagates loudly instead of being mislabelled
        # a malformed op. Caller/config errors were already handled above.
        try:
            _check_op_shape(op)
        except _MalformedNodeReplaceOpError as exc:
            self._excluded.append(
                RejectedItem(
                    item=op,
                    reason=f"malformed node-REPLACE op rejected at a typed boundary: {exc}",
                    reason_code=REASON_CODE_EXCLUDED_MALFORMED_OP,
                )
            )
            return
        precursor = build_node_replace_precursor(
            op,
            source_scope_id=source_scope_id,
            source_unit_id=source_unit_id,
            producer_phase=producer_phase,
            disposition_reason_code=disposition_reason_code,
            payload_lookup=payload_lookup,
        )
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
