"""Per-op apply-time closure sweeps (audit-registry wave 2: apply-authority closure).

This module hosts the per-op totality sweeps that run from inside the production
``_enforce_per_op_apply_authority`` boundary in :mod:`apply_resolved_op`, beside
the landed LS-01 / LS-03 / EV-05 per-op gates. Each sweep is the totality
assertion over one prime-directive fact that the wave-1 gates carry a *carrier*
for but did not yet *close*:

* **LS-05** — scope-confidence totality: every state-mutating op records HOW its
  scope was obtained (a typed :class:`ScopeConfidence`). An op that landed a write
  with an EMPTY scope-confidence reached apply with no scope-resolution witness.
  Non-blocking observation (corpus surfacing): a real op may legitimately carry no
  scope witness (a global unscoped target), so this records rather than blocks —
  tag-don't-guess. The blocking arm is the synthetic guard-liveness drill bite.
* **LS-06** — action-family conversion witness totality: every op whose emitted
  (resolved) action family differs from its originally-parsed action carries a
  named conversion witness (an extraction/target-guessing provenance tag). An
  unwitnessed verb conversion is swept against. Non-blocking observation.
* **LS-07** — granularity-escalation per-op: a descendant-granularity op
  (paragraph/item/special) that landed a write touching its host whole-unit is a
  granularity escalation. Strict-only blocking gate (mirrors LS-01/LS-03/EV-05):
  the bench/corpus replay runs permissive, so this stays 0-delta on bench by
  construction; strict mode BLOCKS the escalation.
* **LS-09** — payload-smuggling closure: every landed write's changed tree paths
  are admissible against the op's claimed target (a claim on a descendant child
  never authorizes its parent container). Reuses the per-op mutation-boundary
  verdict — a write that touched a STRICT ANCESTOR of the op's target is a
  parent-container smuggle. Non-blocking observation closure.
* **LS-10** — unstated-migration closure: a state-mutating op whose resolved
  target address differs from its originally-parsed (nominal) address — an
  address-key delta — is backed by a migration/lineage event OR a typed
  address-only-rekey witness; never a silent shortcut. Non-blocking observation.

All blocking arms fire ONLY under strict (``strict_profile is not None``), the
same firewall shape the wave-1 per-op gates use, so the permissive bench/corpus
replay stays byte-for-byte unchanged. The non-blocking observation arms record
regardless of profile (a permissive profile must not silently authorize an
unwitnessed conversion / smuggle / rekey) but never gate replay, so they are also
0-delta.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Mapping, Optional, cast

from lawvm.core.execution_authorization import ExecutionAuthorization
from lawvm.core.ir import LegalAddress
from lawvm.core.phase_result import Finding
from lawvm.core.resolver_binding import RUNG_SCOPED_FIND, ResolverBinding
from lawvm.core.semantic_types import FacetKind
from lawvm.finland.apply_policy import (
    SECTION_LADDER_POLICY_ID,
    FiSectionResolverAttempt,
    _OP_TYPE_TO_ACTION,
)
from lawvm.finland.migration_ledger import MigrationLedger
from lawvm.finland.op_provenance import Parsed, Recovered
from lawvm.finland.ops import ResolvedOp, _canonicalize_replay_address

# ---------------------------------------------------------------------------
# Registered finding codes (see core/observation_registry.py FINDING_REGISTRY).
# The literal constants live here at the production emit site so the
# registry/producer-consistency gate finds a real producer for each code.
# ---------------------------------------------------------------------------

# LS-05 (non-blocking observation): a landed op reached apply with no scope-
# resolution witness (empty ScopeConfidence).
SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE = "APPLY.SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP"
# T4b evidence closure (non-blocking observation): a no-recovery op whose
# canonical LegalOperation target reached the landed-write seam unchanged, or
# equivalent under the named FI address canonicalizer. This is evidence-only
# and never mutates / authorizes replay.
SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE = "APPLY.SCOPE_CONFIDENCE_EVIDENCE_AT_OP"
# LS-06 (non-blocking observation): the op's resolved action family differs from
# its originally-parsed action with no named conversion witness.
VERB_CONVERSION_UNWITNESSED_AT_OP_CODE = "LOWER.VERB_CONVERSION_UNWITNESSED_AT_OP"
# LS-07 (strict-blocking): a descendant-granularity op landed a write touching its
# host whole-unit.
GRANULARITY_ESCALATION_AT_OP_CODE = "APPLY.GRANULARITY_ESCALATION_AT_OP"
# LS-09 (non-blocking observation closure): a landed write touched a strict
# ancestor (parent container) of the op's claimed target.
PAYLOAD_SMUGGLING_AT_OP_CODE = "APPLY.PAYLOAD_SMUGGLING_AT_OP"
# LS-10 (non-blocking observation closure): a target address-key delta (nominal →
# resolved) with no migration/lineage event or typed rekey witness.
UNSTATED_MIGRATION_AT_OP_CODE = "APPLY.UNSTATED_MIGRATION_AT_OP"
# EV-06 (strict-blocking): a per-op ExecutionAuthorization that CITES an evidence
# policy id which is not in the known/pinned policy set.
UNKNOWN_ATTESTATION_POLICY_CODE = "EVID.UNKNOWN_ATTESTATION_POLICY"


def _cited_policy_id(authorization: ExecutionAuthorization) -> str:
    """The evidence-policy id an authorization cites, or "" if it cites none.

    The apply-path authorizations minted by ``_resolve_op_execution_authorization``
    do NOT cite a kernel evidence policy (they carry an op-id rule id and proof-
    name strings only), so this returns "" for them — the EV-06 gate is then a
    no-op on the production corpus (0-delta). An authorization projected from an
    EvidenceKernel result carries ``detail.evidence_kernel.policy_id``; that is the
    cited policy id EV-06 validates against the known set.
    """
    detail = authorization.detail
    if not isinstance(detail, Mapping):
        return ""
    kernel_value = detail.get("evidence_kernel")
    if isinstance(kernel_value, Mapping):
        kernel = cast("Mapping[str, object]", kernel_value)
        return str(kernel.get("policy_id") or "")
    return ""


def gate_unknown_attestation_policy(
    *,
    authorization: ExecutionAuthorization,
    known_policy_ids: frozenset[str],
    is_strict: bool,
    source_statute: str,
    op_id: str,
    findings_out: list[Finding],
) -> None:
    """EV-06: reject an ExecutionAuthorization citing an unknown policy id.

    Validates the authorization's CITED evidence-policy id (if any) against the
    ``known_policy_ids`` set. An authorization that cites no policy id, or whose
    cited id is in the known set, passes. An authorization that cites a policy id
    absent from the known set is an attestation-policy gap: under strict it
    BLOCKS. The apply-path authorizations cite no policy id, so the production
    corpus is 0-delta; the synthetic guard-liveness drill forges a cited unknown
    policy id to exercise the gate.
    """
    cited = _cited_policy_id(authorization)
    if not cited or cited in known_policy_ids:
        return
    if not is_strict:
        return
    findings_out.append(
        Finding(
            kind=UNKNOWN_ATTESTATION_POLICY_CODE,
            role="violation",
            stage="apply",
            blocking=True,
            source_statute=source_statute,
            detail={
                "message": (
                    "An ExecutionAuthorization reaching the apply gate cites an "
                    "evidence policy id that is not in the known/pinned policy set "
                    "(attestation-policy gap, EV-06)."
                ),
                "op_id": op_id,
                "cited_policy_id": cited,
                "known_policy_ids": sorted(known_policy_ids),
                "authorization_rule_id": authorization.authorization_rule_id,
            },
        )
    )


def run_per_op_closure_sweeps(
    *,
    rop: ResolvedOp,
    is_strict: bool,
    source_statute: str,
    findings_out: list[Finding],
    migration_ledger: Optional[MigrationLedger],
    section_attempt: FiSectionResolverAttempt | None = None,
) -> None:
    """Run all wave-2 per-op closure sweeps for one landed write.

    Called from ``_enforce_per_op_apply_authority`` after a write landed (the
    caller has already verified ``prev_state.ir is not new_state.ir``), so each
    sweep reasons over an op that genuinely mutated the legal-state tree.
    """
    _sweep_scope_confidence_totality(
        rop=rop,
        source_statute=source_statute,
        findings_out=findings_out,
        section_attempt=section_attempt,
    )
    _sweep_verb_conversion_witness(
        rop=rop, source_statute=source_statute, findings_out=findings_out
    )
    _sweep_granularity_escalation(
        rop=rop, is_strict=is_strict, source_statute=source_statute,
        findings_out=findings_out,
    )
    _sweep_payload_smuggling(
        rop=rop, source_statute=source_statute, findings_out=findings_out
    )
    _sweep_unstated_migration(
        rop=rop, source_statute=source_statute, findings_out=findings_out,
        migration_ledger=migration_ledger,
    )


# ---------------------------------------------------------------------------
# LS-05 — scope-confidence totality
# ---------------------------------------------------------------------------

# Producer-family value for a gap op that carries NO typed recovery stamp — a
# grammar-parsed / explicit-target op that reached apply with no scope witness
# (the legitimate "global unscoped target" majority, tag-don't-guess). Kept as a
# named constant so the census/T4b consumer groups on a stable literal, never a
# re-typed string.
SCOPE_GAP_PRODUCER_GRAMMAR_NO_RECOVERY = "grammar_no_recovery"
# scope_source value when the gap op carried no scope signal at all (no stored
# ScopeConfidence and no raw scope_provenance_tags).
SCOPE_GAP_SOURCE_ABSENT = "absent"
# scope_source prefix when the gap op carried raw scope_provenance_tags that did
# NOT resolve to a witness (they are, by construction, outside the recognized
# scope-tag namespace — else resolved_scope_confidence would not be None).
SCOPE_GAP_SOURCE_UNRESOLVED_TAGS_PREFIX = "unresolved_tags:"


@dataclass(frozen=True, slots=True)
class ScopeGapProvenance:
    """Typed provenance of ONE scope-confidence totality gap (LS-05).

    Additive census provenance (sol §C): a gap op carries no scope witness by
    construction, so its provenance is the typed op-provenance that produced it.
    These fields are purely derived from ``rop`` (no behaviour change, no scope
    resolution, no fabricated default) and are recorded on the finding detail so
    a downstream census can group the frozen gap population by PRODUCER FAMILY /
    FRONTEND PATH / SCOPE SOURCE without re-deriving them from op-id + target.

    * ``producer_family`` — which producer minted the op: ``recovered:<surface>``
      when a recovery recognizer guessed it, ``parsed:<grammar_rule_id>`` when a
      grammar rule owns it, or :data:`SCOPE_GAP_PRODUCER_GRAMMAR_NO_RECOVERY`
      when the op bears no recovery stamp (the majority). This is the coarse
      grouping axis T4b (the later FIX PR) partitions ownership on.
    * ``frontend_path`` — the fine lowering path within the producer family: the
      sorted recovery-recognizer chain (Recovered), the grammar rule id
      (Parsed), or ``grammar`` (no stamp).
    * ``scope_source`` — the (unresolved) scope signal the op carried:
      :data:`SCOPE_GAP_SOURCE_ABSENT` when it carried none, or
      ``unresolved_tags:<sorted,tags>`` when it carried raw scope tags that did
      not resolve to a typed witness.
    """

    producer_family: str
    frontend_path: str
    scope_source: str

    @classmethod
    def for_op(cls, rop: ResolvedOp) -> "ScopeGapProvenance":
        provenance = rop.provenance
        if isinstance(provenance, Recovered):
            producer_family = f"recovered:{provenance.surface.value}"
            recognizer_chain = "|".join(
                sorted(member.value for member in provenance.recognizer_ids)
            )
            if recognizer_chain:
                frontend_path = recognizer_chain
            elif provenance.from_fallback_provenance:
                frontend_path = "fallback_provenance"
            else:
                frontend_path = f"recovered:{provenance.surface.value}"
        elif isinstance(provenance, Parsed):
            producer_family = f"parsed:{provenance.grammar_rule_id}"
            frontend_path = provenance.grammar_rule_id or "parsed"
        else:
            producer_family = SCOPE_GAP_PRODUCER_GRAMMAR_NO_RECOVERY
            frontend_path = "grammar"
        scope_tags = tuple(
            sorted(tag for tag in rop.scope_provenance_tags if str(tag).strip())
        )
        scope_source = (
            f"{SCOPE_GAP_SOURCE_UNRESOLVED_TAGS_PREFIX}{','.join(scope_tags)}"
            if scope_tags
            else SCOPE_GAP_SOURCE_ABSENT
        )
        return cls(
            producer_family=producer_family,
            frontend_path=frontend_path,
            scope_source=scope_source,
        )


SCOPE_CONFIDENCE_TOTALITY_OWNER = (
    "lawvm.finland.apply_op_closure_sweeps.scope_confidence_totality"
)
SCOPE_CONFIDENCE_SELECTED_FIX_FAMILY = SCOPE_GAP_PRODUCER_GRAMMAR_NO_RECOVERY
# Recovery families are admitted one at a time, after their producer mints the
# same neutral LegalOperation waist as parsed operations.  The body lane was
# the first recovery family to cross that boundary.  The payload lane now has
# an equally narrow typed proof: its two recurrent rebase producers consume an
# explicit same-wave RENUMBER witness, and the remaining item-like production
# is guarded by the existing payload-shape tests.  This changes LS-05
# accounting only; recovered ops remain subject to the independent acceptance
# and strict-profile gates.
SCOPE_CONFIDENCE_SELECTED_FIX_FAMILIES = frozenset(
    {
        SCOPE_GAP_PRODUCER_GRAMMAR_NO_RECOVERY,
        "recovered:body",
        "recovered:payload",
    }
)
# These recovered-scope paths have independent typed source producers and real
# corpus witnesses whose canonical LegalOperation target is carried unchanged
# to apply.  Select the paths—not the heterogeneous ``recovered:scope`` family—
# so ceremonial/body-only and act-wide recoveries with no canonical target stay
# residuals until their own owner is proven.
SCOPE_CONFIDENCE_SELECTED_FIX_PATHS = frozenset(
    {
        "fi.historical_top_level_kohta_as_subsection",
        "item_and_moment_target_supplement",
        "repeal_reenact_normalized",
    }
)


class ScopeConfidenceEvidenceReason(StrEnum):
    """Closed reason vocabulary for producer-owned LS-05 evidence rows."""

    CANONICAL_TARGET_PASSTHROUGH = "canonical_legal_operation_target_passthrough"
    CANONICAL_TARGET_NORMALIZED_EQUIVALENT = (
        "canonical_legal_operation_target_normalized_equivalence"
    )
    CANONICAL_TARGET_FACET_NORMALIZED_EQUIVALENT = (
        "canonical_legal_operation_target_facet_normalized_equivalence"
    )
    CANONICAL_TARGET_RESOLVER_BOUND_EQUIVALENT = (
        "canonical_legal_operation_target_resolver_bound_equivalence"
    )


class ScopeConfidenceResidualReason(StrEnum):
    """Closed reason vocabulary for producer-owned LS-05 residuals."""

    PRODUCER_FAMILY_NOT_SELECTED = "producer_family_not_selected"
    CANONICAL_LEGAL_OPERATION_MISSING = "canonical_legal_operation_missing"
    CANONICAL_OPERATION_ID_MISSING = "canonical_operation_id_missing"
    CANONICAL_OPERATION_ID_MISMATCH = "canonical_operation_id_mismatch"
    SOURCE_WITNESS_MISSING = "source_witness_missing"
    SOURCE_STATUTE_MISMATCH = "source_statute_mismatch"
    CANONICAL_TARGET_EMPTY = "canonical_target_empty"
    RESOLVED_TARGET_MISSING = "resolved_target_missing"
    RESOLVED_TARGET_CHANGED = "resolved_target_changed"


def _address_detail(address: LegalAddress | None) -> dict[str, object]:
    """Stable JSON-safe projection of one typed legal address."""

    if address is None:
        return {
            "path": (),
            "special": "",
            "ordinals": (),
            "root": "",
        }
    return {
        "path": tuple(address.path),
        "special": address.special.value if address.special is not None else "",
        "ordinals": tuple(address.ordinals),
        "root": address.root or "",
    }


@dataclass(frozen=True, slots=True)
class ScopeConfidenceEvidence:
    """Real evidence that one missing-witness op needed no scope inference.

    Minted only at the post-write LS-05 audit seam: a producer-owned op's typed
    LegalOperation target and the exact ResolvedOp target consumed by apply are
    equal, either byte-for-byte or under an existing named FI address
    canonicalization (Roman-numeral part labels or the section-host heading
    projection). For a recovery producer this proves transport conservation
    only; it does not claim an explicit-source scope rung. It is evidence-only;
    it is not stored back onto the op and cannot influence target resolution.
    """

    owner: str
    reason: ScopeConfidenceEvidenceReason
    producer_family: str
    frontend_path: str
    scope_source: str
    op_id: str
    op_type: str
    target_unit_kind: str
    source_statute: str
    canonical_target: LegalAddress
    resolved_target: LegalAddress
    rung_id: str | None = None
    resolver_binding: ResolverBinding | None = None

    def as_detail(self) -> Mapping[str, object]:
        return {
            "owner": self.owner,
            "reason_code": self.reason.value,
            "producer_family": self.producer_family,
            "frontend_path": self.frontend_path,
            "scope_source": self.scope_source,
            "op_id": self.op_id,
            "op_type": self.op_type,
            "target_unit_kind": self.target_unit_kind,
            "source_statute": self.source_statute,
            "evidence_kind": {
                ScopeConfidenceEvidenceReason.CANONICAL_TARGET_PASSTHROUGH:
                    "canonical_target_passthrough",
                ScopeConfidenceEvidenceReason.CANONICAL_TARGET_NORMALIZED_EQUIVALENT:
                    "canonical_target_normalized_equivalence",
                ScopeConfidenceEvidenceReason.CANONICAL_TARGET_FACET_NORMALIZED_EQUIVALENT:
                    "canonical_target_facet_normalized_equivalence",
                ScopeConfidenceEvidenceReason.CANONICAL_TARGET_RESOLVER_BOUND_EQUIVALENT:
                    "canonical_target_resolver_bound_equivalence",
            }[self.reason],
            "rung_id": self.rung_id or "",
            "canonical_target": _address_detail(self.canonical_target),
            "resolved_target": _address_detail(self.resolved_target),
            "resolver_binding": (
                None
                if self.resolver_binding is None
                else {
                    "binding_id": self.resolver_binding.binding_id,
                    "policy_id": self.resolver_binding.policy_id,
                    "binding_status": self.resolver_binding.binding_status,
                    "rung_id": self.resolver_binding.rung_id or "",
                    "target_path": self.resolver_binding.target_path or (),
                    "candidate_count": self.resolver_binding.candidate_count,
                    "fallback_used": self.resolver_binding.fallback_used,
                    "fallback_rule_id": self.resolver_binding.fallback_rule_id or "",
                    "rejection_reasons": self.resolver_binding.rejection_reasons,
                    **(
                        {
                            "candidate_set": {
                                "paths": tuple(
                                    tuple(tuple(step) for step in path)
                                    for path in self.resolver_binding.candidate_set.paths
                                ),
                                "complete": self.resolver_binding.candidate_set.complete,
                            }
                        }
                        if self.resolver_binding.candidate_set is not None
                        else {}
                    ),
                }
            ),
            "evidence_only": True,
            "authorizes_replay": False,
        }


@dataclass(frozen=True, slots=True)
class ScopeConfidenceResidual:
    """Typed owner/reason row for a scope family that cannot prove confidence."""

    owner: str
    reason: ScopeConfidenceResidualReason
    producer_family: str
    frontend_path: str
    scope_source: str
    op_id: str
    op_type: str
    target_unit_kind: str
    source_statute: str
    canonical_target: LegalAddress | None = None
    resolved_target: LegalAddress | None = None
    # A producer-family residual is intentionally not admitted merely because
    # its target happens to look equivalent.  Keep the primary residual reason
    # (the policy family is not selected) while recording the next structural
    # blocker that a future promotion review would have to clear.  This is
    # evidence-only diagnostics; it never changes the assessment or replay.
    deferred_reason: ScopeConfidenceResidualReason | None = None

    def as_detail(self) -> Mapping[str, object]:
        return {
            "owner": self.owner,
            "reason_code": self.reason.value,
            "producer_family": self.producer_family,
            "frontend_path": self.frontend_path,
            "scope_source": self.scope_source,
            "op_id": self.op_id,
            "op_type": self.op_type,
            "target_unit_kind": self.target_unit_kind,
            "source_statute": self.source_statute,
            "canonical_target": _address_detail(self.canonical_target),
            "resolved_target": _address_detail(self.resolved_target),
            "deferred_reason_code": (
                self.deferred_reason.value
                if self.deferred_reason is not None
                else ""
            ),
            "blocking": False,
            "authorizes_replay": False,
        }


@dataclass(frozen=True, slots=True)
class ScopeConfidenceTotalityAssessment:
    """Exactly one typed LS-05 outcome: proved evidence OR an owned residual."""

    evidence: ScopeConfidenceEvidence | None = None
    residual: ScopeConfidenceResidual | None = None

    def __post_init__(self) -> None:
        if (self.evidence is None) == (self.residual is None):
            raise ValueError(
                "ScopeConfidenceTotalityAssessment requires exactly one of "
                "evidence or residual"
            )


@dataclass(frozen=True, slots=True)
class ScopeConfidenceTotalityFacts:
    """Typed, representation-neutral inputs to the canonical LS-05 rule."""

    scope_confidence_present: bool
    provenance: ScopeGapProvenance
    op_id: str
    op_type: str
    target_unit_kind: str
    target_norm: str
    source_statute: str
    legal_operation_present: bool
    canonical_operation_id: str
    bound_source_statute: str
    canonical_target: LegalAddress | None
    resolved_target: LegalAddress | None
    resolver_attempt: FiSectionResolverAttempt | None = None

    def __post_init__(self) -> None:
        if type(self.scope_confidence_present) is not bool:
            raise TypeError("scope_confidence_present must be exactly bool")
        if type(self.provenance) is not ScopeGapProvenance:
            raise TypeError("provenance must be exactly ScopeGapProvenance")
        if type(self.legal_operation_present) is not bool:
            raise TypeError("legal_operation_present must be exactly bool")
        for field_name in (
            "op_id",
            "op_type",
            "target_unit_kind",
            "target_norm",
            "source_statute",
            "canonical_operation_id",
            "bound_source_statute",
        ):
            if type(getattr(self, field_name)) is not str:
                raise TypeError(f"{field_name} must be exactly str")
        for field_name in ("canonical_target", "resolved_target"):
            value = getattr(self, field_name)
            if value is not None and type(value) is not LegalAddress:
                raise TypeError(f"{field_name} must be exactly LegalAddress or None")
        if self.resolver_attempt is not None and type(
            self.resolver_attempt
        ) is not FiSectionResolverAttempt:
            raise TypeError(
                "resolver_attempt must be exactly FiSectionResolverAttempt or None"
            )


def scope_confidence_totality_facts(
    *,
    rop: ResolvedOp,
    source_statute: str,
    resolver_attempt: FiSectionResolverAttempt | None = None,
) -> ScopeConfidenceTotalityFacts:
    """Detach the production ``ResolvedOp`` into the canonical LS-05 waist."""

    provenance = ScopeGapProvenance.for_op(rop)
    amendment_op = rop.op
    legal_op = amendment_op.lo if amendment_op is not None else None
    operation_source = (
        (legal_op.source or rop.resolved_op_source)
        if legal_op is not None
        else rop.resolved_op_source
    )
    return ScopeConfidenceTotalityFacts(
        scope_confidence_present=rop.resolved_scope_confidence is not None,
        provenance=provenance,
        op_id=rop.op_id or "",
        op_type=str(rop.resolved_action_type or ""),
        target_unit_kind=str(rop.target_unit_kind or ""),
        target_norm=str(rop.target_norm or ""),
        source_statute=source_statute,
        legal_operation_present=legal_op is not None,
        canonical_operation_id=legal_op.op_id if legal_op is not None else "",
        bound_source_statute=(
            str(operation_source.statute_id or "")
            if operation_source is not None
            else ""
        ),
        canonical_target=legal_op.target if legal_op is not None else None,
        resolved_target=rop.resolved_target_address,
        resolver_attempt=resolver_attempt,
    )


def _scope_residual(
    *,
    reason: ScopeConfidenceResidualReason,
    facts: ScopeConfidenceTotalityFacts,
    canonical_target: LegalAddress | None = None,
    resolved_target: LegalAddress | None = None,
    deferred_reason: ScopeConfidenceResidualReason | None = None,
) -> ScopeConfidenceTotalityAssessment:
    return ScopeConfidenceTotalityAssessment(
        residual=ScopeConfidenceResidual(
            owner=SCOPE_CONFIDENCE_TOTALITY_OWNER,
            reason=reason,
            producer_family=facts.provenance.producer_family,
            frontend_path=facts.provenance.frontend_path,
            scope_source=facts.provenance.scope_source,
            op_id=facts.op_id,
            op_type=facts.op_type,
            target_unit_kind=facts.target_unit_kind,
            source_statute=facts.source_statute,
            canonical_target=canonical_target,
            resolved_target=resolved_target,
            deferred_reason=deferred_reason,
        )
    )


def _deferred_scope_blocker(
    facts: ScopeConfidenceTotalityFacts,
) -> ScopeConfidenceResidualReason | None:
    """Return the next structural blocker for a non-selected producer family.

    ``PRODUCER_FAMILY_NOT_SELECTED`` remains the controlling LS-05 reason for
    recovery-owned operations.  This helper only explains what the existing
    canonical classifier would encounter after that policy boundary.  It is
    deliberately evidence-only: no family is promoted and no target is
    rewritten from this result.
    """

    if not facts.legal_operation_present:
        return ScopeConfidenceResidualReason.CANONICAL_LEGAL_OPERATION_MISSING
    if not facts.canonical_operation_id or not facts.op_id:
        return ScopeConfidenceResidualReason.CANONICAL_OPERATION_ID_MISSING
    if facts.canonical_operation_id != facts.op_id:
        return ScopeConfidenceResidualReason.CANONICAL_OPERATION_ID_MISMATCH
    if not facts.bound_source_statute:
        return ScopeConfidenceResidualReason.SOURCE_WITNESS_MISSING
    if facts.source_statute and facts.bound_source_statute != facts.source_statute:
        return ScopeConfidenceResidualReason.SOURCE_STATUTE_MISMATCH

    canonical_target = facts.canonical_target
    if canonical_target is None or not canonical_target.path:
        return ScopeConfidenceResidualReason.CANONICAL_TARGET_EMPTY
    resolved_target = facts.resolved_target
    if resolved_target is None:
        return ScopeConfidenceResidualReason.RESOLVED_TARGET_MISSING
    if canonical_target == resolved_target:
        return None
    if _canonicalize_replay_address(canonical_target) == resolved_target:
        return None
    if (
        canonical_target.path == resolved_target.path
        and canonical_target.ordinals == resolved_target.ordinals
        and canonical_target.root == resolved_target.root
        and canonical_target.special is FacetKind.HEADING
        and resolved_target.special is None
    ):
        return None
    if _resolver_bound_section_equivalence(
        canonical_target=canonical_target,
        resolved_target=resolved_target,
        resolver_attempt=facts.resolver_attempt,
    ):
        return None
    return ScopeConfidenceResidualReason.RESOLVED_TARGET_CHANGED


def assess_scope_confidence_totality_from_facts(
    facts: ScopeConfidenceTotalityFacts,
) -> ScopeConfidenceTotalityAssessment:
    """Apply the canonical LS-05 rule to detached typed facts."""

    if type(facts) is not ScopeConfidenceTotalityFacts:
        raise TypeError("facts must be exactly ScopeConfidenceTotalityFacts")
    selected_family = facts.provenance.producer_family in SCOPE_CONFIDENCE_SELECTED_FIX_FAMILIES
    selected_path = (
        facts.provenance.producer_family == "recovered:scope"
        and facts.provenance.frontend_path in SCOPE_CONFIDENCE_SELECTED_FIX_PATHS
    )
    if not (selected_family or selected_path):
        return _scope_residual(
            reason=ScopeConfidenceResidualReason.PRODUCER_FAMILY_NOT_SELECTED,
            facts=facts,
            canonical_target=facts.canonical_target,
            resolved_target=facts.resolved_target,
            deferred_reason=_deferred_scope_blocker(facts),
        )

    if not facts.legal_operation_present:
        return _scope_residual(
            reason=ScopeConfidenceResidualReason.CANONICAL_LEGAL_OPERATION_MISSING,
            facts=facts,
            resolved_target=facts.resolved_target,
        )

    if not facts.canonical_operation_id or not facts.op_id:
        return _scope_residual(
            reason=ScopeConfidenceResidualReason.CANONICAL_OPERATION_ID_MISSING,
            facts=facts,
            canonical_target=facts.canonical_target,
            resolved_target=facts.resolved_target,
        )
    if facts.canonical_operation_id != facts.op_id:
        return _scope_residual(
            reason=ScopeConfidenceResidualReason.CANONICAL_OPERATION_ID_MISMATCH,
            facts=facts,
            canonical_target=facts.canonical_target,
            resolved_target=facts.resolved_target,
        )

    if not facts.bound_source_statute:
        return _scope_residual(
            reason=ScopeConfidenceResidualReason.SOURCE_WITNESS_MISSING,
            facts=facts,
            canonical_target=facts.canonical_target,
            resolved_target=facts.resolved_target,
        )
    if (
        facts.source_statute
        and facts.bound_source_statute != facts.source_statute
    ):
        return _scope_residual(
            reason=ScopeConfidenceResidualReason.SOURCE_STATUTE_MISMATCH,
            facts=facts,
            canonical_target=facts.canonical_target,
            resolved_target=facts.resolved_target,
        )

    canonical_target = facts.canonical_target
    if canonical_target is None or not canonical_target.path:
        return _scope_residual(
            reason=ScopeConfidenceResidualReason.CANONICAL_TARGET_EMPTY,
            facts=facts,
            canonical_target=canonical_target,
            resolved_target=facts.resolved_target,
        )

    resolved_target = facts.resolved_target
    if resolved_target is None:
        return _scope_residual(
            reason=ScopeConfidenceResidualReason.RESOLVED_TARGET_MISSING,
            facts=facts,
            canonical_target=canonical_target,
        )
    if canonical_target == resolved_target:
        evidence_reason = ScopeConfidenceEvidenceReason.CANONICAL_TARGET_PASSTHROUGH
    elif _canonicalize_replay_address(canonical_target) == resolved_target:
        # The typed LegalOperation may preserve source-shaped part labels (for
        # example ``IV``), while the FI execution waist deliberately uses the
        # live-tree identity form (``4``).  This is a representation-only
        # equivalence owned by the existing address canonicalizer, not a target
        # search or a semantic fallback.  Keep the original target in the
        # evidence so the source spelling remains auditable.
        evidence_reason = (
            ScopeConfidenceEvidenceReason.CANONICAL_TARGET_NORMALIZED_EQUIVALENT
        )
    elif (
        # A section-level body replacement may be parsed against the section's
        # heading facet, then deliberately rebound to the same section host by
        # ``_section_payload_requires_root_replace``. This is a projection
        # change at one exact path, not a target search or scope widening. Do
        # not generalize it to INTRO/TABLE facets or to an added chapter/part
        # prefix: those remain typed residuals until their owning resolver
        # carries a witness.
        canonical_target.path == resolved_target.path
        and canonical_target.ordinals == resolved_target.ordinals
        and canonical_target.root == resolved_target.root
        and canonical_target.special is FacetKind.HEADING
        and resolved_target.special is None
    ):
        evidence_reason = (
            ScopeConfidenceEvidenceReason.CANONICAL_TARGET_FACET_NORMALIZED_EQUIVALENT
        )
    elif _resolver_bound_section_equivalence(
        canonical_target=canonical_target,
        resolved_target=resolved_target,
        resolver_attempt=facts.resolver_attempt,
    ):
        evidence_reason = (
            ScopeConfidenceEvidenceReason.CANONICAL_TARGET_RESOLVER_BOUND_EQUIVALENT
        )
    else:
        return _scope_residual(
            reason=ScopeConfidenceResidualReason.RESOLVED_TARGET_CHANGED,
            facts=facts,
            canonical_target=canonical_target,
            resolved_target=resolved_target,
        )

    return ScopeConfidenceTotalityAssessment(
        evidence=ScopeConfidenceEvidence(
            owner=SCOPE_CONFIDENCE_TOTALITY_OWNER,
            reason=evidence_reason,
            producer_family=facts.provenance.producer_family,
            frontend_path=facts.provenance.frontend_path,
            scope_source=facts.provenance.scope_source,
            op_id=facts.op_id,
            op_type=facts.op_type,
            target_unit_kind=facts.target_unit_kind,
            source_statute=facts.bound_source_statute,
            canonical_target=canonical_target,
            resolved_target=resolved_target,
            resolver_binding=(
                facts.resolver_attempt.binding
                if evidence_reason
                == ScopeConfidenceEvidenceReason.CANONICAL_TARGET_RESOLVER_BOUND_EQUIVALENT
                and facts.resolver_attempt is not None
                else None
            ),
            rung_id=(
                facts.resolver_attempt.binding.rung_id or ""
                if evidence_reason
                == ScopeConfidenceEvidenceReason.CANONICAL_TARGET_RESOLVER_BOUND_EQUIVALENT
                and facts.resolver_attempt is not None
                and facts.resolver_attempt.binding is not None
                else (
                    "explicit_source"
                    if facts.provenance.producer_family
                    == SCOPE_GAP_PRODUCER_GRAMMAR_NO_RECOVERY
                    else None
                )
            ),
        )
    )


def _resolver_bound_section_equivalence(
    *,
    canonical_target: LegalAddress,
    resolved_target: LegalAddress,
    resolver_attempt: FiSectionResolverAttempt | None,
) -> bool:
    """Prove the exact narrow section resolver equivalence.

    A bare path prefix is not evidence: the resolver's typed attempt must carry
    the exact section-ladder policy, the scoped-find rung, and a binding whose
    path agrees with both the attempt resolution and landed target.  The
    canonical target is deliberately limited to an unqualified plain section;
    any facet, chapter, or different suffix remains a residual.
    """

    if resolver_attempt is None or resolver_attempt.binding is None:
        return False
    binding = resolver_attempt.binding
    if type(binding) is not ResolverBinding:
        return False
    if binding.binding_status != "resolved":
        return False
    if binding.policy_id != SECTION_LADDER_POLICY_ID:
        return False
    if binding.rung_id != RUNG_SCOPED_FIND:
        return False
    if binding.fallback_used or binding.fallback_rule_id is not None:
        return False
    if binding.rejection_reasons:
        return False
    if canonical_target.special is not None or canonical_target.ordinals:
        return False
    if len(canonical_target.path) != 1 or canonical_target.path[0][0] != "section":
        return False
    if resolved_target.special is not None:
        return False
    if resolved_target.ordinals != canonical_target.ordinals:
        return False
    if resolved_target.root != canonical_target.root:
        return False
    prefix = (("hcontainer", ""), ("part", ""))
    if len(resolved_target.path) != len(prefix) + 1:
        return False
    if resolved_target.path[:2][0][0] != "hcontainer":
        return False
    if resolved_target.path[0] != prefix[0]:
        return False
    if resolved_target.path[1][0] != "part" or not resolved_target.path[1][1]:
        return False
    if resolved_target.path[2:] != canonical_target.path:
        return False
    return (
        resolver_attempt.resolution.path == resolved_target.path
        and binding.target_path == resolved_target.path
    )


def assess_scope_confidence_totality(
    *,
    rop: ResolvedOp,
    source_statute: str,
    resolver_attempt: FiSectionResolverAttempt | None = None,
) -> ScopeConfidenceTotalityAssessment:
    """Classify one missing-scope-witness op without changing replay."""

    return assess_scope_confidence_totality_from_facts(
        scope_confidence_totality_facts(
            rop=rop,
            source_statute=source_statute,
            resolver_attempt=resolver_attempt,
        )
    )


def scope_confidence_totality_finding_from_facts(
    facts: ScopeConfidenceTotalityFacts,
) -> Finding | None:
    """Project detached typed facts through the one canonical LS-05 owner."""

    if type(facts) is not ScopeConfidenceTotalityFacts:
        raise TypeError("facts must be exactly ScopeConfidenceTotalityFacts")
    if facts.scope_confidence_present:
        return None
    assessment = assess_scope_confidence_totality_from_facts(facts)
    base_detail = {
        "op_id": facts.op_id,
        "op_type": facts.op_type,
        "target_unit_kind": facts.target_unit_kind,
        "target_norm": facts.target_norm,
        "producer_family": facts.provenance.producer_family,
        "frontend_path": facts.provenance.frontend_path,
        "scope_source": facts.provenance.scope_source,
    }
    if assessment.evidence is not None:
        return Finding(
            kind=SCOPE_CONFIDENCE_EVIDENCE_AT_OP_CODE,
            role="observation",
            stage="apply",
            blocking=False,
            source_statute=facts.source_statute,
            detail={
                "message": (
                    "A no-recovery state-mutating op carried its canonical typed "
                    "LegalOperation target unchanged to the landed-write apply seam; "
                    "this is explicit source-scope evidence, not replay authority."
                ),
                **base_detail,
                "scope_evidence": assessment.evidence.as_detail(),
            },
        )

    residual = assessment.residual
    if residual is None:  # pragma: no cover - guarded by assessment invariant
        raise AssertionError("scope-confidence assessment had no evidence or residual")
    return Finding(
        kind=SCOPE_CONFIDENCE_TOTALITY_GAP_AT_OP_CODE,
        role="observation",
        stage="apply",
        blocking=False,
        source_statute=facts.source_statute,
        detail={
            "message": (
                "A state-mutating op landed with no typed scope-resolution "
                "witness and the producer could not prove canonical-target "
                "passthrough; the gap remains an owned typed residual (LS-05)."
            ),
            **base_detail,
            "scope_residual": residual.as_detail(),
        },
    )


def scope_confidence_totality_finding(
    *,
    rop: ResolvedOp,
    source_statute: str,
    resolver_attempt: FiSectionResolverAttempt | None = None,
) -> Finding | None:
    """Project the production op through the canonical typed LS-05 waist."""

    return scope_confidence_totality_finding_from_facts(
        scope_confidence_totality_facts(
            rop=rop,
            source_statute=source_statute,
            resolver_attempt=resolver_attempt,
        )
    )


def _sweep_scope_confidence_totality(
    *,
    rop: ResolvedOp,
    source_statute: str,
    findings_out: list[Finding],
    section_attempt: FiSectionResolverAttempt | None,
) -> None:
    """LS-05/T4b: conserve proved evidence or an owned residual for every gap."""

    finding = scope_confidence_totality_finding(
        rop=rop,
        source_statute=source_statute,
        resolver_attempt=section_attempt,
    )
    if finding is not None:
        findings_out.append(finding)


# ---------------------------------------------------------------------------
# LS-06 — action-family conversion witness totality
# ---------------------------------------------------------------------------


def _parsed_action_family(rop: ResolvedOp) -> Optional[str]:
    """The originally-parsed action family for the op, as a normalized family.

    Prefer the typed core ``LegalOperation.action`` (the strongest carrier of the
    originally-parsed verb); fall back to the AmendmentOp ``op_type``. Returns the
    normalized occupancy-action family for comparison with the resolved family.
    """
    amendment_op = rop.op
    legal_op = amendment_op.lo if amendment_op is not None else None
    if legal_op is not None and legal_op.action is not None:
        # core.semantic_types.StructuralAction value is the parsed verb family.
        return str(legal_op.action.value).upper()
    if amendment_op is not None and amendment_op.op_type:
        return str(amendment_op.op_type).upper()
    return None


def _resolved_action_family(rop: ResolvedOp) -> Optional[str]:
    resolved = rop.resolved_action_type
    return str(resolved).upper() if resolved else None


def _families_differ(parsed: Optional[str], resolved: Optional[str]) -> bool:
    """True iff the parsed and resolved action families are a genuine conversion.

    Both must be present and map to DIFFERENT occupancy-action families. The
    occupancy map normalizes synonyms (e.g. TEXT_REPLACE / REPLACE both lower to
    the replace family), so this does not over-flag a benign vocabulary alias.
    """
    if not parsed or not resolved or parsed == resolved:
        return False
    parsed_action = _OP_TYPE_TO_ACTION.get(parsed)
    resolved_action = _OP_TYPE_TO_ACTION.get(resolved)
    if parsed_action is not None and parsed_action == resolved_action:
        return False
    return True


def _has_conversion_witness(rop: ResolvedOp) -> bool:
    """A named conversion witness is any extraction/target-guessing provenance tag.

    The named verb-conversion findings (LOWER.BODY_CHAPTER_REPLACE_TO_INSERT_MOVE,
    PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER, …) stamp a provenance tag onto the op;
    a recovery-flagged op (uncovered-body / fallback) is likewise a witnessed
    non-source-authored move. Any such tag means the conversion is traceable.
    """
    return bool(
        rop.extraction_provenance_tags
        or rop.target_guessing_provenance_tags
        or rop.scope_provenance_tags
        or isinstance(rop.provenance, Recovered)
        or rop.uses_uncovered_body_recovery
        or rop.witness_rule_id
    )


def _sweep_verb_conversion_witness(
    *,
    rop: ResolvedOp,
    source_statute: str,
    findings_out: list[Finding],
) -> None:
    """LS-06: a verb conversion with no named witness is swept against."""
    parsed = _parsed_action_family(rop)
    resolved = _resolved_action_family(rop)
    if not _families_differ(parsed, resolved):
        return
    if _has_conversion_witness(rop):
        return
    findings_out.append(
        Finding(
            kind=VERB_CONVERSION_UNWITNESSED_AT_OP_CODE,
            role="observation",
            stage="apply",
            blocking=False,
            source_statute=source_statute,
            detail={
                "message": (
                    "A landed op's resolved action family differs from its "
                    "originally-parsed action with no named conversion witness; "
                    "every verb conversion must keep original intent traceable "
                    "(LS-06)."
                ),
                "op_id": rop.op_id or "",
                "parsed_action": parsed or "",
                "resolved_action": resolved or "",
            },
        )
    )


# ---------------------------------------------------------------------------
# LS-07 — granularity-escalation per-op (strict-blocking)
# ---------------------------------------------------------------------------


def _op_declares_descendant_granularity(rop: ResolvedOp) -> bool:
    """True iff the op was DECLARED (parsed) at a descendant slot granularity.

    Reads the DECLARED AmendmentOp target fields (not the resolved-address-derived
    ``effective_*`` accessors, which only reflect the post-rebind address): a
    paragraph / item / subitem / special-facet declared target is a descendant of
    the whole section/chapter unit it lives under; such an op must not overwrite
    its host.
    """
    amendment_op = rop.op
    if amendment_op is None:
        return False
    selector = amendment_op.target_selector
    return (
        any(
            segment.kind in {"subsection", "item", "subitem"}
            for segment in selector.relative_path
        )
        or selector.special_raw is not None
    )


def _sweep_granularity_escalation(
    *,
    rop: ResolvedOp,
    is_strict: bool,
    source_statute: str,
    findings_out: list[Finding],
) -> None:
    """LS-07: a descendant op whose resolved address LOST its descendant slot.

    A descendant-granularity op (declared at paragraph/item/special granularity)
    whose RESOLVED target address has no descendant step left under the host unit
    has escalated to overwrite its whole host — the host whole-unit, not the
    declared descendant slot, is what the apply would replace. Strict-only
    blocking gate (the bench/corpus replay runs permissive).
    """
    if not is_strict:
        return
    if not _op_declares_descendant_granularity(rop):
        return
    address = rop.resolved_target_address
    if address is None or not address.path:
        # No resolved address to reason over: the boundary gate (LS-01) and the
        # execution-authorization closure (EV-05) already police this op.
        return
    has_descendant_step = any(
        kind in ("subsection", "item", "subitem") for kind, _label in address.path
    ) or address.special is not None
    if has_descendant_step:
        return
    amendment_op = rop.op
    selector = amendment_op.target_selector
    declared_paragraph = next(
        (
            int(segment.label)
            for segment in selector.relative_path
            if segment.kind == "subsection"
        ),
        None,
    )
    declared_item = next(
        (segment.label for segment in selector.relative_path if segment.kind == "item"),
        "",
    )
    findings_out.append(
        Finding(
            kind=GRANULARITY_ESCALATION_AT_OP_CODE,
            role="violation",
            stage="apply",
            blocking=True,
            source_statute=source_statute,
            detail={
                "message": (
                    "Strict granularity gate blocked a descendant-granularity op "
                    "whose resolved target address carries no descendant slot — it "
                    "would overwrite its host whole-unit (LS-07)."
                ),
                "op_id": rop.op_id or "",
                "declared_paragraph": declared_paragraph,
                "declared_item": declared_item,
                "declared_special": selector.special_raw or "",
                "resolved_path": [
                    [str(kind), str(label)] for kind, label in address.path
                ],
            },
        )
    )


# ---------------------------------------------------------------------------
# LS-09 — payload-smuggling closure (parent-container smuggle)
# ---------------------------------------------------------------------------


def _sweep_payload_smuggling(
    *,
    rop: ResolvedOp,
    source_statute: str,
    findings_out: list[Finding],
) -> None:
    """LS-09: a claim on a descendant never authorizes its parent container.

    The per-op mutation-boundary gate (LS-01) already checks the changed paths
    are a SUBSET of the target boundary. The smuggle closure is the dual: when
    the op declares a descendant target (paragraph/item) but its resolved address
    was WIDENED to the bare host unit (no descendant step), an admitted write
    could touch the parent container the op never claimed. This records the
    widen-to-parent as a non-blocking closure observation (the boundary gate
    blocks the actual escape under strict; this surfaces the structural smuggle
    risk for ANY profile, tag-don't-guess).
    """
    amendment_op = rop.op
    selector = amendment_op.target_selector if amendment_op is not None else None
    declared_descendant = selector is not None and any(
        segment.kind in {"subsection", "item", "subitem"}
        for segment in selector.relative_path
    )
    if not declared_descendant:
        return
    address = rop.resolved_target_address
    if address is None or not address.path:
        return
    has_descendant_step = any(
        kind in ("subsection", "item", "subitem") for kind, _label in address.path
    )
    if has_descendant_step:
        return
    declared_paragraph = next(
        (
            int(segment.label)
            for segment in selector.relative_path
            if segment.kind == "subsection"
        ),
        None,
    )
    declared_item = next(
        (segment.label for segment in selector.relative_path if segment.kind == "item"),
        "",
    )
    findings_out.append(
        Finding(
            kind=PAYLOAD_SMUGGLING_AT_OP_CODE,
            role="observation",
            stage="apply",
            blocking=False,
            source_statute=source_statute,
            detail={
                "message": (
                    "A descendant-claiming op resolved to its bare host unit with "
                    "no descendant step; admitting the write could touch the parent "
                    "container the op never claimed (payload-smuggling closure, "
                    "LS-09)."
                ),
                "op_id": rop.op_id or "",
                "declared_paragraph": declared_paragraph,
                "declared_item": declared_item,
                "resolved_path": [
                    [str(kind), str(label)] for kind, label in address.path
                ],
            },
        )
    )


# ---------------------------------------------------------------------------
# LS-10 — unstated-migration closure
# ---------------------------------------------------------------------------


def _nominal_target_address(rop: ResolvedOp) -> Optional[LegalAddress]:
    """The originally-parsed (nominal) target address, before late-waist rebind."""
    amendment_op = rop.op
    legal_op = amendment_op.lo if amendment_op is not None else None
    if legal_op is not None and legal_op.target is not None:
        return legal_op.target
    return None


def _address_key(address: Optional[LegalAddress]) -> tuple[tuple[str, str], ...]:
    if address is None or not address.path:
        return ()
    return tuple((str(kind), str(label)) for kind, label in address.path)


def _migration_backs_delta(
    rop: ResolvedOp,
    migration_ledger: Optional[MigrationLedger],
) -> bool:
    """A migration/lineage event or a typed rekey witness backs the address delta.

    A scope-rewrite / carry-forward scope witness, a same-wave migration tag, or a
    migration ledger that resolves the op's target are all typed backings; an op
    flagged with a scope provenance tag has a recorded reason for its rebind.
    """
    if migration_ledger is not None and bool(migration_ledger):
        return True
    return bool(
        rop.scope_provenance_tags
        or rop.target_guessing_provenance_tags
        or rop.witness_rule_id
        or rop.body_chapter_move_from is not None
        or (rop.resolved_scope_confidence is not None
            and rop.resolved_scope_confidence.fallback_reason is not None)
    )


def _sweep_unstated_migration(
    *,
    rop: ResolvedOp,
    source_statute: str,
    findings_out: list[Finding],
    migration_ledger: Optional[MigrationLedger],
) -> None:
    """LS-10: an address-key delta is backed by a migration/rekey witness."""
    nominal = _address_key(_nominal_target_address(rop))
    resolved = _address_key(rop.resolved_target_address)
    if not nominal or not resolved or nominal == resolved:
        # No nominal address to compare, or no address-key delta to explain.
        return
    if _migration_backs_delta(rop, migration_ledger):
        return
    findings_out.append(
        Finding(
            kind=UNSTATED_MIGRATION_AT_OP_CODE,
            role="observation",
            stage="apply",
            blocking=False,
            source_statute=source_statute,
            detail={
                "message": (
                    "A state-mutating op's resolved target address differs from "
                    "its nominal (parsed) address with no migration/lineage event "
                    "or typed rekey witness (unstated-migration closure, LS-10)."
                ),
                "op_id": rop.op_id or "",
                "nominal_path": [[k, v] for k, v in nominal],
                "resolved_path": [[k, v] for k, v in resolved],
            },
        )
    )
