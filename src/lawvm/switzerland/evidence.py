"""Deterministic Swiss evidence/projection packet."""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Mapping
from typing import ClassVar

from lawvm.core.mutation_boundary import TreePath, TreePaths
from lawvm.core.mutation_boundary_proof import MutationBoundaryProof
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.write_receipt import WriteReceipt, receipt_address_string
from lawvm.substrate.roots import leaf_hash
from lawvm.switzerland.agreement import (
    CHExpressionAgreement,
    compare_replayed_to_observed,
)
from lawvm.switzerland.alignment import CHExpressionAlignment
from lawvm.switzerland.cross_language_admission import CHCrossLanguageOperationAdmission
from lawvm.switzerland.dry_run import CHDryRunResult
from lawvm.switzerland.effect_terminal_account import CHEffectTerminalRow
from lawvm.switzerland.replay import CHReplayResult
from lawvm.switzerland.source_dossier import CHSourceDossier


@dataclass(frozen=True, slots=True)
class CHEvidencePacket:
    dossier: CHSourceDossier
    alignment: CHExpressionAlignment | None
    admission: CHCrossLanguageOperationAdmission | None
    replay: CHReplayResult | None
    agreements: tuple[CHExpressionAgreement, ...]
    packet_id: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    @classmethod
    def build(
        cls,
        dossier: CHSourceDossier,
        *,
        alignment: CHExpressionAlignment | None = None,
        admission: CHCrossLanguageOperationAdmission | None = None,
        replay: CHReplayResult | None = None,
        agreements: tuple[CHExpressionAgreement, ...] = (),
    ) -> "CHEvidencePacket":
        packet_id = leaf_hash(
            "ch_evidence_packet",
            {
                "transition": dossier.transition.bundle_id,
                "alignment": alignment.alignment_id if alignment else None,
                "admission": admission.admission_id if admission else None,
                "replay": [result.dry_run_id for result in replay.dry_runs] if replay else (),
                "agreements": [agreement.agreement_id for agreement in agreements],
            },
        )
        return cls(dossier, alignment, admission, replay, agreements, packet_id)

    def to_jsonable(self) -> dict[str, object]:
        """Emit a projection without making it an input to replay."""

        replay_projection = (
            build_replay_evidence_projection(self.replay).to_jsonable()
            if self.replay is not None
            else None
        )
        return {
            "schema": "lawvm.ch.evidence_packet.v1",
            "packet_id": self.packet_id,
            "transition_id": self.dossier.transition.bundle_id,
            "source_complete": self.dossier.source_complete,
            "profile_complete": self.dossier.profile_complete,
            "finding_ids": sorted(finding.rule_id for finding in self.dossier.findings),
            "residual_ids": list(self.dossier.residual_ids),
            "alignment_id": self.alignment.alignment_id if self.alignment else None,
            "alignment": self.alignment.to_jsonable() if self.alignment else None,
            "admission_id": self.admission.admission_id if self.admission else None,
            "occurrence_source_binding": (
                self.admission.occurrence.source_binding.to_jsonable()
                if self.admission is not None
                and self.admission.occurrence is not None
                and self.admission.occurrence.source_binding is not None
                else None
            ),
            "replay_clean": self.replay.clean if self.replay else None,
            "replay_projection": replay_projection,
            "agreement_ids": [agreement.agreement_id for agreement in self.agreements],
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def build_evidence_packet(
    dossier: CHSourceDossier,
    *,
    alignment: CHExpressionAlignment | None = None,
    admission: CHCrossLanguageOperationAdmission | None = None,
    replay: CHReplayResult | None = None,
    agreements: tuple[CHExpressionAgreement, ...] = (),
) -> CHEvidencePacket:
    return CHEvidencePacket.build(
        dossier,
        alignment=alignment,
        admission=admission,
        replay=replay,
        agreements=agreements,
    )


def _path(path: TreePath | None) -> list[str] | None:
    if path is None:
        return None
    return [receipt_address_string(path)]


def _paths(paths: TreePaths) -> list[str]:
    return [receipt_address_string(path) for path in paths]


def _receipt(receipt: WriteReceipt | None) -> dict[str, object] | None:
    if receipt is None:
        return None
    return {
        "op_id": receipt.op_id,
        "helper": receipt.helper,
        "action": receipt.action,
        "bound_target_path": _path(receipt.bound_target_path),
        "landed_primary_path": _path(receipt.landed_primary_path),
        "declared_footprint": _paths(receipt.declared_footprint),
        "created_paths": _paths(receipt.created_paths),
        "replaced_paths": _paths(receipt.replaced_paths),
        "removed_paths": _paths(receipt.removed_paths),
        "consumed_paths": _paths(receipt.consumed_paths),
        "recovery_rule_ids": list(receipt.recovery_rule_ids),
        "migration_rule_ids": list(receipt.migration_rule_ids),
        "fallback_rule_ids": list(receipt.fallback_rule_ids),
        "pre_hashes": dict(sorted(receipt.pre_hashes.items())),
        "post_hashes": dict(sorted(receipt.post_hashes.items())),
        "divergence_kind": receipt.divergence_kind.value if receipt.divergence_kind else None,
    }


def _audit(audit: ObservedWriteAudit | None) -> dict[str, object] | None:
    if audit is None:
        return None
    return {
        "op_id": audit.op_id,
        "observed_changed_paths": _paths(audit.observed_changed_paths),
        "receipt_declared_paths": _paths(audit.receipt_declared_paths),
        "undeclared_paths": _paths(audit.undeclared_paths),
        "unobserved_declared_paths": _paths(audit.unobserved_declared_paths),
        "audit_status": audit.audit_status,
        "matched_rule_ids": list(audit.matched_rule_ids),
    }


@dataclass(frozen=True, slots=True)
class CHExpressionEvidenceProjection:
    """One expression's exact before/write/proof/after evidence row.

    This is a projection-only carrier.  In particular, a clean proof or
    agreement is not a portable replay permit and is never consumed by the
    replay fold.
    """

    expression_id: str
    occurrence_id: str
    dry_run: CHDryRunResult
    agreement: CHExpressionAgreement | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if self.expression_id != self.dry_run.expression_id:
            raise ValueError("expression evidence identity does not match dry-run")
        if not self.occurrence_id.strip():
            raise ValueError("expression evidence occurrence ID is required")
        if self.agreement is not None and self.agreement.expression_id != self.expression_id:
            raise ValueError("expression agreement identity does not match evidence row")

    def to_jsonable(self) -> dict[str, object]:
        proof: MutationBoundaryProof | None = self.dry_run.mutation_boundary_proof
        return {
            "schema": "lawvm.ch.expression_evidence_projection.v1",
            "expression_id": self.expression_id,
            "occurrence_id": self.occurrence_id,
            "operation_id": self.dry_run.operation_id,
            "dry_run_id": self.dry_run.dry_run_id,
            "status": self.dry_run.status.value,
            "before_state_root": self.dry_run.before_state.state_root,
            "before_address_universe_root": self.dry_run.before_state.address_universe_root,
            "after_state_root": self.dry_run.after_state.state_root if self.dry_run.after_state else None,
            "after_address_universe_root": (
                self.dry_run.after_state.address_universe_root
                if self.dry_run.after_state
                else None
            ),
            "residual_ids": list(self.dry_run.residual_ids),
            "clean_boundary": self.dry_run.clean_boundary,
            "write_receipt": _receipt(self.dry_run.write_outcome.receipt if self.dry_run.write_outcome else None),
            "observed_write_audit": _audit(self.dry_run.write_outcome.audit if self.dry_run.write_outcome else None),
            "mutation_boundary_proof": proof.to_dict() if proof else None,
            "agreement": (
                {
                    "agreement_id": self.agreement.agreement_id,
                    "relation": self.agreement.relation.value,
                    "observed_state_root": self.agreement.observed_state_root,
                    "replayed_state_root": self.agreement.replayed_state_root,
                    "residual_ids": list(self.agreement.residual_ids),
                }
                if self.agreement
                else None
            ),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class CHReplayEvidenceProjection:
    """Group-level replay evidence with one independent root per expression."""

    expression_rows: tuple[CHExpressionEvidenceProjection, ...]
    terminal_account_id: str
    residual_ids: tuple[str, ...]
    terminal_rows: tuple[CHEffectTerminalRow, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        expression_ids = tuple(row.expression_id for row in self.expression_rows)
        if len(set(expression_ids)) != len(expression_ids):
            raise ValueError("replay evidence expression rows must be unique")
        if not self.terminal_account_id.strip():
            raise ValueError("terminal account identity is required")
        roots = self.state_root_ids
        if len(set(roots)) != len(roots):
            raise ValueError("replay evidence must retain independent expression roots")

    @property
    def state_root_ids(self) -> tuple[str, ...]:
        return tuple(
            row.dry_run.after_state.state_root
            for row in self.expression_rows
            if row.dry_run.after_state is not None
        )

    def to_jsonable(self) -> dict[str, object]:
        roots = self.state_root_ids
        return {
            "schema": "lawvm.ch.replay_evidence_projection.v1",
            "terminal_account_id": self.terminal_account_id,
            "terminal_rows": [
                {
                    "source_occurrence_id": row.source_occurrence_id,
                    "operation_id": row.operation_id,
                    "status": row.status.value,
                    "reason": row.reason,
                    "witness_refs": list(row.witness_refs),
                }
                for row in self.terminal_rows
            ],
            "expression_rows": [row.to_jsonable() for row in self.expression_rows],
            "state_root_ids": list(roots),
            "independent_expression_root_count": len(roots),
            "merged_root": False,
            "residual_ids": list(self.residual_ids),
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def build_replay_evidence_projection(
    replay: CHReplayResult,
    *,
    observed_state_roots: Mapping[str, str] | None = None,
    blocked_residual_ids: tuple[str, ...] = (),
) -> CHReplayEvidenceProjection:
    """Project replay receipts and optional CC roots without semantic reach-back."""

    if not isinstance(replay, CHReplayResult):
        raise TypeError("replay must be CHReplayResult")
    observed = observed_state_roots or {}
    occurrence_by_operation = {
        event.write_receipt_op_id: event.occurrence_id
        for timeline in replay.timelines
        for event in timeline.events
    }
    occurrence_by_dry_run = {
        witness_ref: row.source_occurrence_id
        for row in replay.terminal_account.rows
        for witness_ref in row.witness_refs
    }
    rows: list[CHExpressionEvidenceProjection] = []
    agreements: list[CHExpressionAgreement] = []
    for result in replay.dry_runs:
        occurrence_id = occurrence_by_operation.get(
            result.operation_id,
            occurrence_by_dry_run.get(result.dry_run_id, result.operation_id),
        )
        agreement = compare_replayed_to_observed(
            result.after_state,
            observed.get(result.expression_id),
            expression_id=result.expression_id,
            blocked_residual_ids=(*result.residual_ids, *blocked_residual_ids),
        )
        agreements.append(agreement)
        rows.append(CHExpressionEvidenceProjection(result.expression_id, occurrence_id, result, agreement))
    terminal_account_id = leaf_hash(
        "ch.effect_terminal_account",
        {
            "expected": list(replay.terminal_account.expected_occurrence_ids),
            "rows": [row.source_occurrence_id for row in replay.terminal_account.rows],
            "missing": list(replay.terminal_account.missing_occurrence_ids),
            "duplicates": list(replay.terminal_account.duplicate_occurrence_ids),
            "orphans": list(replay.terminal_account.orphan_operation_ids),
        },
    )
    residual_ids = tuple(
        sorted(
            set(replay.residual_ids)
            | set(blocked_residual_ids)
            | {residual for agreement in agreements for residual in agreement.residual_ids}
        )
    )
    return CHReplayEvidenceProjection(
        tuple(rows),
        terminal_account_id,
        residual_ids,
        replay.terminal_account.rows,
    )


__all__ = [
    "CHEvidencePacket",
    "CHExpressionEvidenceProjection",
    "CHReplayEvidenceProjection",
    "build_evidence_packet",
    "build_replay_evidence_projection",
]
