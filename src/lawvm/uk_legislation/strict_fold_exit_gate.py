"""Opt-in post-fold UK strict dossier admission gate.

The UK fold-exit probes were deliberately observation-only while their corpus
surface was being qualified.  This module is the next proof boundary: a named
strict profile may promote the hard invariant observations to a blocking
dossier result without changing the already-materialised IR.  The original
observations remain in the caller's ledger; the gate only adds one typed
admission record and, on rejection, raises a typed exception for callers that
must refuse publication.

The allowlist is intentionally explicit.  Wrapper-placement deltas and source
temporal/extent residuals are not hard fold invariants yet, so they remain
auditable observations rather than being swept into a generic strict bucket.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from collections.abc import MutableSequence

from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.phase_discipline import uk_phase_owner_for_diagnostic


UK_STRICT_DOSSIER_ACCEPTED_KIND = "uk_replay_strict_dossier_accepted"
UK_STRICT_DOSSIER_REJECTED_KIND = "uk_replay_strict_dossier_rejected"

# These are exact adjudication kinds emitted by the UK fold-exit probes. Do
# not replace this with a prefix/substring test: the gate is an admission
# policy over typed probe records, not a raw-surface predicate (§1.11).
UK_STRICT_FOLD_EXIT_BLOCKING_OBSERVED_KINDS = frozenset(
    {
        "uk_replay_materialization_totality_silent_drop_observed",
        "uk_replay_mutation_boundary_per_op_violation_observed",
        "uk_replay_positional_id_leak_observed",
        "uk_replay_synthetic_label_leak_observed",
        "uk_replay_lineage_cycle_observed",
        "uk_replay_commencement_effect_totality_observed",
        "uk_replay_overlay_unauthorized_promotion_observed",
        "uk_replay_observation_promoted_to_authority_observed",
        "uk_replay_unknown_attestation_policy_observed",
        "uk_replay_timeline_invariants_observed",
        "uk_replay_citation_graph_totality_observed",
    }
)

# A probe that could not run is a strict failure: the dossier cannot claim the
# corresponding invariant was checked. The source/extent and target-placement
# probes are deliberately absent until their residuals have an owned strict
# disposition.
UK_STRICT_FOLD_EXIT_BLOCKING_SKIPPED_KINDS = frozenset(
    {
        "uk_replay_materialization_totality_probe_skipped",
        "uk_replay_identity_intrinsic_probe_skipped",
        "uk_replay_lineage_acyclic_probe_skipped",
        "uk_replay_commencement_effect_totality_probe_skipped",
        "uk_replay_overlay_authorization_probe_skipped",
        "uk_replay_observation_promoted_to_authority_probe_skipped",
        "uk_replay_unknown_attestation_policy_probe_skipped",
        "uk_replay_timeline_invariants_probe_skipped",
        "uk_replay_citation_graph_totality_probe_skipped",
    }
)

UK_STRICT_FOLD_EXIT_GATE_RULE_ID = "uk_replay_strict_fold_exit_dossier_gate"
UK_STRICT_FOLD_EXIT_PROBE_FLAGS = (
    "LAWVM_UK_MATERIALIZE_TOTALITY_PROBE",
    "LAWVM_UK_MUTATION_BOUNDARY_PER_OP",
    "LAWVM_UK_IDENTITY_INTRINSIC_PROBE",
    "LAWVM_UK_LINEAGE_ACYCLIC_PROBE",
    "LAWVM_UK_COMMENCEMENT_EFFECT_TOTALITY_PROBE",
    "LAWVM_UK_OVERLAY_AUTHORIZATION_PROBE",
    "LAWVM_UK_OBSERVATION_PROMOTED_TO_AUTHORITY_PROBE",
    "LAWVM_UK_UNKNOWN_ATTESTATION_POLICY_PROBE",
    "LAWVM_UK_TIMELINE_INVARIANTS_PROBE",
    "LAWVM_UK_CITATION_GRAPH_TOTALITY_PROBE",
)


@dataclass(frozen=True, slots=True)
class UKStrictDossierTrigger:
    """One typed probe row that prevents strict dossier admission."""

    kind: str
    reason_code: str
    source_statute: str
    op_id: str


@dataclass(frozen=True, slots=True)
class UKStrictDossierAssessment:
    """The deterministic result of applying the UK strict admission policy."""

    source_statute: str
    profile_name: str
    observations_considered: int
    triggers: tuple[UKStrictDossierTrigger, ...]

    @property
    def admitted(self) -> bool:
        return not self.triggers


class UKStrictDossierRejected(RuntimeError):
    """Raised when an opt-in UK strict dossier contains hard probe findings."""

    def __init__(
        self,
        assessment: UKStrictDossierAssessment,
        *,
        adjudications: tuple[CompileAdjudication, ...] = (),
    ) -> None:
        self.assessment = assessment
        # A caller that did not provide a public sink still receives the
        # complete preserved ledger through the typed rejection.  No probe
        # observation is lost merely because publication was refused.
        self.adjudications = adjudications
        super().__init__(
            "UK strict dossier rejected for "
            f"{assessment.source_statute or '<unknown statute>'}: "
            f"{len(assessment.triggers)} hard fold-exit trigger(s)"
        )


def assess_uk_strict_dossier(
    adjudications: tuple[CompileAdjudication, ...] | list[CompileAdjudication],
    *,
    start_index: int,
    source_statute: str,
    profile_name: str,
) -> UKStrictDossierAssessment:
    """Classify the newly-emitted fold-exit rows under the strict allowlist."""

    if start_index < 0 or start_index > len(adjudications):
        raise ValueError(
            "start_index must point inside the adjudication ledger; "
            f"got {start_index} for {len(adjudications)} rows"
        )
    triggers: list[UKStrictDossierTrigger] = []
    for row in adjudications[start_index:]:
        if row.kind not in (
            UK_STRICT_FOLD_EXIT_BLOCKING_OBSERVED_KINDS
            | UK_STRICT_FOLD_EXIT_BLOCKING_SKIPPED_KINDS
        ):
            continue
        triggers.append(
            UKStrictDossierTrigger(
                kind=str(row.kind),
                reason_code=str(row.detail.get("reason_code") or ""),
                source_statute=str(row.source_statute or source_statute or ""),
                op_id=str(row.op_id or ""),
            )
        )
    return UKStrictDossierAssessment(
        source_statute=str(source_statute or ""),
        profile_name=str(profile_name or ""),
        observations_considered=len(adjudications) - start_index,
        triggers=tuple(triggers),
    )


def _trigger_detail(assessment: UKStrictDossierAssessment) -> dict[str, object]:
    counts = Counter(trigger.kind for trigger in assessment.triggers)
    reason_codes = Counter(
        trigger.reason_code or "<missing_reason_code>"
        for trigger in assessment.triggers
    )
    sample_limit = 20
    sample = tuple(
        {
            "kind": trigger.kind,
            "reason_code": trigger.reason_code,
            "source_statute": trigger.source_statute,
            "op_id": trigger.op_id,
        }
        for trigger in assessment.triggers[:sample_limit]
    )
    detail: dict[str, object] = {
        "rule_id": UK_STRICT_FOLD_EXIT_GATE_RULE_ID,
        "family": "strict_dossier_admission",
        "profile_name": assessment.profile_name,
        "observations_considered": assessment.observations_considered,
        "trigger_count": len(assessment.triggers),
        "trigger_kind_counts": dict(sorted(counts.items())),
        "trigger_reason_code_counts": dict(sorted(reason_codes.items())),
        "trigger_sample": sample,
        "trigger_sample_limit": sample_limit,
        "trigger_sample_truncated": len(assessment.triggers) > sample_limit,
        "authority": "dossier_admission_only",
        "replayed_state_preserved": True,
    }
    # The gate emits a replay-products admission record, but the invariant
    # evidence it classifies is owned by replay_invariants.  Keep that owner
    # explicit for downstream residual grouping; this never authorizes or
    # rewrites the already-materialized state.
    detail.setdefault("owner_phase", uk_phase_owner_for_diagnostic(detail))
    return detail


def enforce_uk_strict_dossier(
    adjudications_out: MutableSequence[CompileAdjudication],
    *,
    start_index: int,
    source_statute: str,
    profile_name: str,
) -> UKStrictDossierAssessment:
    """Append a typed admission record and reject a failed strict dossier."""

    assessment = assess_uk_strict_dossier(
        list(adjudications_out),
        start_index=start_index,
        source_statute=source_statute,
        profile_name=profile_name,
    )
    kind = (
        UK_STRICT_DOSSIER_ACCEPTED_KIND
        if assessment.admitted
        else UK_STRICT_DOSSIER_REJECTED_KIND
    )
    adjudications_out.append(
        CompileAdjudication(
            kind=kind,
            message=(
                "UK strict fold-exit dossier admitted: all selected hard "
                "invariant probes completed without a blocking trigger."
                if assessment.admitted
                else "UK strict fold-exit dossier rejected: one or more hard "
                "invariant probes produced a blocking trigger. The replayed "
                "IR state is preserved as evidence; no mutation is undone or "
                "authorized by this gate."
            ),
            source_statute=str(source_statute or ""),
            blocking=not assessment.admitted,
            phase="replay_products",
            detail=_trigger_detail(assessment),
        )
    )
    if not assessment.admitted:
        raise UKStrictDossierRejected(
            assessment,
            adjudications=tuple(adjudications_out),
        )
    return assessment


__all__ = [
    "UK_STRICT_DOSSIER_ACCEPTED_KIND",
    "UK_STRICT_DOSSIER_REJECTED_KIND",
    "UK_STRICT_FOLD_EXIT_BLOCKING_OBSERVED_KINDS",
    "UK_STRICT_FOLD_EXIT_BLOCKING_SKIPPED_KINDS",
    "UK_STRICT_FOLD_EXIT_GATE_RULE_ID",
    "UK_STRICT_FOLD_EXIT_PROBE_FLAGS",
    "UKStrictDossierAssessment",
    "UKStrictDossierRejected",
    "UKStrictDossierTrigger",
    "assess_uk_strict_dossier",
    "enforce_uk_strict_dossier",
]
