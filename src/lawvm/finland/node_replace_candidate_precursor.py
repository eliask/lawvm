"""FI node-REPLACE candidate PRECURSOR — the C3 typed population sidecar.

Sol 3.2b-ii C3 (``sol_3_2b_ii_d2_contract_2026-07-17.md``) freezes a typed
``FilterResult[FiNodeReplaceCandidatePrecursor]`` SIDECAR captured at the last
materiality-bearing site (the strict-rejected loop in
``frontend_compile._strict_rejected_op_findings``). This module owns the typed
precursor carrier + the ONE registered deterministic projector to
``CandidateRecord``.

EVIDENCE ONLY — authorizes nothing. The precursor is transported out of the FI
frontend via an OBSERVER out-param; it is NOT a second decline channel, is NOT
encoded in ``Finding.detail``, and does not touch the canonical-op decline
single-channel (``compile_amendment.build_canonical_op_stage`` /
``reconstruct_findings_from_canonical_op_stage`` stay byte-identical). Nothing
here mints replay authority; ``replay_authorized`` stays false.

The C3 contract (contract lines 234-244):

- each precursor is source-scope/root bound and carries a STABLE candidate id
  that is NOT derived from lane/list position (AGENTS.md identity rule:
  source-unit identity + canonical source span + construction family +
  normalized discriminator, never a row ordinal);
- it carries the original typed ``AmendmentOp``, producer phase,
  construction-family/lineage id, source unit/span, disposition reason code, and
  an explicit CLOSED set of ``unresolved_materiality_fields``;
- ONLY a precursor with ``unresolved_materiality_fields == frozenset()`` may be
  projected into ``CandidateRecord``; an incomplete precursor stays conserved
  (the D2 consumer emits ``fi_candidate_population_completeness_unproved``);
- accepted ops and earlier rejected precursors JOIN by the stable
  source/candidate identity, never by list position or finding message.

The strict-rejected fallback ops are captured BEFORE
``_enrich_ops_from_amendment_tree`` runs (the ceremonial node-REPLACE extractor
returns a bare target op — ``op_id=""``, ``source_statute=""``, ``lo.source is
None``). So the closed unresolved set MUST be computed from the LIVE op state at
capture, not from the call-site name (contract lines 87-107).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from lawvm.core.promotion_chain_carriers.hashing import content_address
from lawvm.finland.ops import AmendmentOp, OpType

if TYPE_CHECKING:
    from lawvm.core.promotion_chain_carriers.candidate_set import CandidateRecord


# --------------------------------------------------------------------------- #
# CLOSED materiality-field vocabulary
# --------------------------------------------------------------------------- #
# The closed set of materiality fields a strict-rejected node-REPLACE precursor
# can be missing at the capture site (pre-enrichment). ``unresolved_materiality_
# fields`` is always a SUBSET of this set; an empty subset == materiality-complete
# == projectable. These names are the frozen wire vocabulary.
MATERIALITY_FIELD_SOURCE_STATUTE = "source_statute"
MATERIALITY_FIELD_EFFECTIVE_TIME_SCOPE = "effective_time_scope"
MATERIALITY_FIELD_OP_ID = "op_id"

CLOSED_MATERIALITY_FIELDS: frozenset[str] = frozenset(
    {
        MATERIALITY_FIELD_SOURCE_STATUTE,
        MATERIALITY_FIELD_EFFECTIVE_TIME_SCOPE,
        MATERIALITY_FIELD_OP_ID,
    }
)

# The single disposition reason code carried by every strict-profile rejected
# node-REPLACE precursor (mirrors the ``ELAB.STRICT_REJECTED_OPERATION`` blocking
# obligation the same site emits, but as a stable typed CODE — never string-matched
# from the finding message).
STRICT_REJECTED_DISPOSITION_CODE = "fi_strict_profile_target_guessing_rejected"

# Pinned FI context for the projection into the neutral ``CandidateRecord``.
_FI_JURISDICTION = "fi"
_FI_AUTHORITY_REGIME = "fi_enacted"
_FI_DEFAULT_BRANCH_ID = "enacted"

# Domain separators for the deterministic content-addressed commitments the
# projector mints. Domain-separated so a payload commitment can never collide
# with an extent commitment or a candidate-id discriminator.
_DOMAIN_CANDIDATE_ID = "fi_node_replace_precursor_candidate_id"
_DOMAIN_PAYLOAD = "fi_node_replace_precursor_payload"
_DOMAIN_EXTENT = "fi_node_replace_precursor_extent"

# The closed OpType -> FI claim-action-family map (the FI-owned closed enum
# values). RENUMBER lowers to RELABEL, matching ``execution_subject_reconcile``.
_OP_TYPE_TO_ACTION_FAMILY: dict[OpType, str] = {
    OpType.REPLACE: "fi.replace",
    OpType.INSERT: "fi.insert",
    OpType.REPEAL: "fi.repeal",
    OpType.RENUMBER: "fi.relabel",
}

# OpTypes whose materiality is a tombstone (no positive payload).
_TOMBSTONE_OP_TYPES: frozenset[OpType] = frozenset({OpType.REPEAL})


class PrecursorNotMaterialityComplete(Exception):
    """Raised when a precursor with unresolved materiality fields is projected.

    Carries the typed ``unresolved`` set so a caller never has to string-match the
    message. A precursor may be projected into a ``CandidateRecord`` ONLY when it
    is materiality-complete (``unresolved_materiality_fields == frozenset()``);
    projecting an incomplete precursor is the forbidden "fabricate a record"
    move (contract line 238-240).
    """

    def __init__(self, candidate_id: str, unresolved: frozenset[str]) -> None:
        self.candidate_id = candidate_id
        self.unresolved = unresolved
        super().__init__(
            f"precursor {candidate_id!r} is not materiality-complete; "
            f"unresolved fields: {sorted(unresolved)!r}"
        )


def unresolved_materiality_fields_for_op(op: AmendmentOp) -> frozenset[str]:
    """Compute the CLOSED unresolved-materiality set from LIVE op state.

    Deterministic AST->materiality only: tests the actual op fields, never the
    call-site name. A bare pre-enrichment node-REPLACE op (``op_id=""``,
    ``source_statute=""``, ``lo.source is None``) yields all three fields; a
    strict-branch op fed post-enrichment yields ``frozenset()`` (projectable).
    """
    unresolved: set[str] = set()
    if op.source_statute == "":
        unresolved.add(MATERIALITY_FIELD_SOURCE_STATUTE)
    if op.lo is None or op.lo.source is None:
        unresolved.add(MATERIALITY_FIELD_EFFECTIVE_TIME_SCOPE)
    if op.op_id == "":
        unresolved.add(MATERIALITY_FIELD_OP_ID)
    return frozenset(unresolved)


def _source_span_for_op(op: AmendmentOp) -> tuple[int, int] | None:
    """Canonical byte span of the op's source clause, when an anchor is present.

    Returns ``None`` for a bare early precursor with no source anchor — never a
    fabricated span.
    """
    lo = op.lo
    if lo is None or lo.source is None:
        return None
    anchor = lo.source.source_anchor
    if anchor is None:
        return None
    return (anchor.byte_offset, anchor.byte_offset + anchor.byte_len)


def _normalized_discriminator(op: AmendmentOp) -> str:
    """A stable, position-INDEPENDENT surface/semantic discriminator for the op.

    Composed of the op's typed target address projection + op_type + rendered
    description + any row/table target riders. Two ops that are genuinely the same
    candidate collapse to the same discriminator; distinct candidates stay
    distinct without ever depending on lane/list position.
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
        "named_row_targets": list(op.named_row_targets),
        "numbered_table_targets": list(op.numbered_table_targets),
    }
    return content_address(_DOMAIN_CANDIDATE_ID, body)


@dataclass(frozen=True, slots=True)
class FiNodeReplaceCandidatePrecursor:
    """One typed rejected/accepted node-REPLACE candidate, pre-claim.

    Rides the FI frontend ``PhaseResult`` via an OBSERVER out-param. EVIDENCE
    ONLY — authorizes nothing. Only a precursor whose
    ``unresolved_materiality_fields`` is empty may be projected into a
    ``CandidateRecord`` via :func:`project_node_replace_precursor`.
    """

    candidate_id: str
    source_scope_id: str
    op: AmendmentOp
    producer_phase: str
    construction_family: str
    source_unit_id: str
    source_span: tuple[int, int] | None
    disposition_reason_code: str
    unresolved_materiality_fields: frozenset[str]

    def __post_init__(self) -> None:
        if not self.candidate_id:
            raise ValueError("candidate_id must not be empty")
        if not self.source_scope_id:
            raise ValueError("source_scope_id must not be empty")
        if not isinstance(self.op, AmendmentOp):
            raise TypeError("op must be an AmendmentOp")
        if not isinstance(self.unresolved_materiality_fields, frozenset):
            raise TypeError("unresolved_materiality_fields must be a frozenset")
        unknown = self.unresolved_materiality_fields - CLOSED_MATERIALITY_FIELDS
        if unknown:
            raise ValueError(
                "unresolved_materiality_fields must be a subset of the closed "
                f"vocabulary; unknown: {sorted(unknown)!r}"
            )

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
    """Build a precursor from a LIVE ``AmendmentOp`` at the capture site.

    The stable ``candidate_id`` is derived from the source-unit id + construction
    family + a normalized surface/semantic discriminator (never lane position).
    ``unresolved_materiality_fields`` is computed from the live op state.
    """
    construction_family = f"fi_node_{op.op_type.value.lower()}"
    discriminator = _normalized_discriminator(op)
    candidate_id = f"fi_nrp:{source_unit_id}:{construction_family}:{discriminator}"
    return FiNodeReplaceCandidatePrecursor(
        candidate_id=candidate_id,
        source_scope_id=source_scope_id,
        op=op,
        producer_phase=producer_phase,
        construction_family=construction_family,
        source_unit_id=source_unit_id,
        source_span=_source_span_for_op(op),
        disposition_reason_code=disposition_reason_code,
        unresolved_materiality_fields=unresolved_materiality_fields_for_op(op),
    )


def project_node_replace_precursor(
    precursor: FiNodeReplaceCandidatePrecursor,
) -> "CandidateRecord":
    """Deterministically project a materiality-COMPLETE precursor to a record.

    Raises :class:`PrecursorNotMaterialityComplete` unless
    ``precursor.unresolved_materiality_fields == frozenset()``. There is NO
    raw-prose rescan and NO singleton-defines-own-population shortcut: this is a
    pure deterministic AST->materiality map over the already-typed op (contract
    C2 lines 180-199). It is the ONE registered projector.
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

    op = precursor.op
    action_family = _OP_TYPE_TO_ACTION_FAMILY.get(op.op_type)
    if action_family is None:
        raise ValueError(
            f"op_type {op.op_type!r} is not in the closed node-family action map"
        )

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
        ("special", cols.target_special),
    ):
        if value:
            address_pairs.append((kind, value))
            region.append(f"{kind}:{value}")
    if not region:
        raise ValueError(
            f"precursor {precursor.candidate_id!r} projects an empty target region"
        )

    payload_kind = (
        PayloadMaterialityKind.TOMBSTONE
        if op.op_type in _TOMBSTONE_OP_TYPES
        else PayloadMaterialityKind.PAYLOAD
    )
    payload_commitment = content_address(
        _DOMAIN_PAYLOAD,
        {
            "op_type": op.op_type.value,
            "description": op.description(),
            "source_statute": op.source_statute,
            "target_address": [list(pair) for pair in address_pairs],
        },
    )
    extent_commitment = content_address(
        _DOMAIN_EXTENT,
        {"extent": "whole_node", "op_type": op.op_type.value},
    )

    # op.lo / op.lo.source are guaranteed non-None by materiality-completeness.
    assert op.lo is not None and op.lo.source is not None
    op_source = op.lo.source
    valid_from = op_source.effective or op_source.enacted
    if not valid_from:
        # Source present but no usable date: a genuine deterministic gap, not the
        # closed-set completeness gate. Fail loud rather than fabricate a time.
        raise ValueError(
            f"precursor {precursor.candidate_id!r} has a source with no "
            "effective/enacted date to bind as effective_time_scope"
        )
    effective_time_scope = EffectiveTimeScope(
        valid_from=valid_from,
        valid_to=op_source.expires,
        recorded_at=op_source.enacted,
    )
    branch_id = op_source.branch_id or _FI_DEFAULT_BRANCH_ID

    return CandidateRecord(
        candidate_id=precursor.candidate_id,
        action_family=action_family,
        target_address=tuple(address_pairs),
        target_region=tuple(region),
        payload_materiality_kind=payload_kind,
        payload_materiality_commitment=payload_commitment,
        effective_time_scope=effective_time_scope,
        extent_commitment=extent_commitment,
        branch_id=branch_id,
        authority_regime=_FI_AUTHORITY_REGIME,
        jurisdiction=_FI_JURISDICTION,
    )
