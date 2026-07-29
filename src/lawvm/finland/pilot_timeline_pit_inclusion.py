"""Exact FI pilot inclusion through the production timeline/PIT product seam.

AGENTS.md §2.6a lifecycle: stop at the pinned singleton section replacement,
one fixed commencement, and no migrations. Bank proof that the exact published
terminal is present in ``build_replay_products`` output. This is not full-runner
equivalence, history inclusion, finality, adjudication, or current reliance.
Delete this FI-local composition when a shared replay-product inclusion receipt
has survived heterogeneous migration, collision, repeal/no-op, and branch cases.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import ClassVar

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    ProvisionVersion,
)
from lawvm.core.ir_helpers import irnode_content_hash, structural_subtree_hash
from lawvm.core.promotion_chain_carriers.hashing import (
    canonical_json_hash,
    is_content_hash,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
)
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal import TemporalEvent, TemporalEventBindingMode
from lawvm.finland.pilot_execution_admission import (
    FiPilotMainFoldPublicationReceipt,
)
from lawvm.finland.promotion_apply_batch import FiPromotionApplyBatchClosed
from lawvm.finland.process_compile_signals import (
    lower_typed_amendment_commencement_event,
)
from lawvm.finland.pilot_text_occurrence import FI_PILOT_AMENDING_WORK_ID
from lawvm.finland.replay_products import ReplayProducts

FI_PILOT_TIMELINE_PIT_INCLUSION_RULE_ID = (
    "fi.2000_1021.timeline_pit_exact_inclusion.v0"
)
_PILOT_TIMELINE_PIT_SEAL = object()
_PILOT_TARGET = LegalAddress(path=(("section", "2"),))


def _resolve_pilot_target(root: IRNode) -> IRNode | None:
    """Resolve the unscoped pilot address only when globally unique."""

    matches: list[IRNode] = []

    def visit(node: IRNode) -> None:
        if node.kind is IRNodeKind.SECTION and node.label == "2":
            matches.append(node)
        for child in node.children:
            visit(child)

    visit(root)
    return matches[0] if len(matches) == 1 else None


def _node_state_root(node: IRNode) -> str:
    return ImmutableIRStateSnapshot(exclusively_owned_root=node).snapshot_root


def _expected_landed_timeline_operation(
    publication: FiPilotMainFoldPublicationReceipt,
) -> LegalOperation:
    """Recompute the landed export from the publication's typed write proof."""

    batch = publication.local_commit.admitted_attempt.actual_result.batch_result
    if (
        type(batch) is not FiPromotionApplyBatchClosed
        or len(batch.ordered_occurrences) != 1
        or len(batch.write_receipts) != 1
    ):
        raise ValueError("pilot publication does not retain one closed landed write")
    occurrence = batch.ordered_occurrences[0]
    landed = occurrence.landed_write_evidence
    if landed is None or len(landed.path_states) != 1:
        raise ValueError("pilot publication lacks one exact landed path state")
    receipt_record = batch.write_receipts[0]
    receipt = landed.receipt
    path_state = landed.path_states[0]
    template = occurrence.operation_frame.legal_operation
    source = occurrence.resolved_op.resolved_op_source
    target_path = receipt.bound_target_path
    if (
        source is None
        or target_path is None
        or template.source != source
        or receipt_record.receipt != receipt
        or receipt_record.receipt_ordinal != 0
        or receipt.op_id != publication.scheduled_op_id
        or receipt.action != "replace"
        or receipt.declared_footprint != (target_path,)
        or receipt.landed_primary_path != target_path
        or receipt.recovery_rule_ids
        or receipt.migration_rule_ids
        or receipt.fallback_rule_ids
        or landed.audit.audit_status != "clean"
        or landed.audit.observed_changed_paths != (target_path,)
        or landed.audit.receipt_declared_paths != (target_path,)
        or landed.audit.undeclared_paths
        or landed.audit.unobserved_declared_paths
        or landed.audit.matched_rule_ids
        or path_state.path != target_path
        or path_state.before_node is None
        or path_state.after_node is None
    ):
        raise ValueError(
            "pilot publication's typed landed-write evidence is not exact"
        )
    return replace(
        template,
        op_id=f"landed_exact_timeline_{publication.scheduled_op_id}",
        sequence=receipt_record.receipt_ordinal + 1,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=target_path),
        payload=path_state.after_node,
        anchor=None,
        destination=None,
        source=source,
        group_id=f"finland-johto:{publication.amendment_id}",
    )


def _matching_pilot_versions(
    *,
    products: ReplayProducts,
    operation: LegalOperation,
    temporal_event: TemporalEvent,
    expected_target: IRNode,
) -> tuple[ProvisionVersion, ...]:
    source = operation.source
    if products.timelines is None or source is None:
        return ()
    timeline = products.timelines.get(operation.target)
    if timeline is None:
        return ()
    return tuple(
        version
        for version in timeline.versions
        if version.source == operation.source
        and version.effective == temporal_event.effective
        and version.enacted == source.enacted
        and version.expires == ""
        and version.variant_kind == "permanent"
        and version.operation_sequence == operation.sequence
        and tuple(version.applicability) == operation.applicability
        and version.content == expected_target
        and version.content_hash == irnode_content_hash(expected_target)
    )


def _timeline_version_commitment(version: ProvisionVersion) -> str:
    source = version.source
    if source is None:
        raise ValueError("pilot timeline version must retain its operation source")
    return canonical_json_hash(
        {
            "schema": "lawvm.fi.pilot.timeline_version_inclusion.v0",
            "effective": version.effective,
            "enacted": version.enacted,
            "expires": version.expires,
            "variant_kind": version.variant_kind,
            "operation_sequence": version.operation_sequence,
            "content_root": (
                _node_state_root(version.content)
                if version.content is not None
                else None
            ),
            "stored_content_hash": version.content_hash,
            "source_statute": source.statute_id,
            "source_effective": source.effective,
            "source_anchor": (
                source.source_anchor.as_jsonable()
                if source.source_anchor is not None
                else None
            ),
        }
    )


@dataclass(frozen=True, slots=True, init=False)
class FiPilotTimelinePitInclusionVerified:
    """Live-recomputable postcondition over the real replay-products output."""

    publication: FiPilotMainFoldPublicationReceipt
    operation: LegalOperation
    temporal_event: TemporalEvent
    products: ReplayProducts
    replay_fold_state_root: str
    published_target_root: str
    timeline_version_commitment: str
    materialized_state_root: str
    materialized_target_root: str
    materialization_as_of: str
    lineage_mode: str

    rule_id: ClassVar[str] = FI_PILOT_TIMELINE_PIT_INCLUSION_RULE_ID
    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    publishes_state: ClassVar[bool] = False
    proves_timeline_inclusion: ClassVar[bool] = True
    proves_pit_target_inclusion: ClassVar[bool] = True
    proves_pit_materialization: ClassVar[bool] = False
    proves_full_runner_equivalence: ClassVar[bool] = False
    proves_history_inclusion: ClassVar[bool] = False
    proves_finality: ClassVar[bool] = False
    proves_current_reliance: ClassVar[bool] = False
    proves_adjudication: ClassVar[bool] = False

    def __init__(
        self,
        *,
        publication: FiPilotMainFoldPublicationReceipt,
        operation: LegalOperation,
        temporal_event: TemporalEvent,
        products: ReplayProducts,
        replay_fold_state_root: str,
        published_target_root: str,
        timeline_version_commitment: str,
        materialized_state_root: str,
        materialized_target_root: str,
        materialization_as_of: str,
        lineage_mode: str,
        _seal: object,
    ) -> None:
        if _seal is not _PILOT_TIMELINE_PIT_SEAL:
            raise TypeError(
                "FI pilot timeline/PIT inclusion is created only by the "
                "production-product validator"
            )
        object.__setattr__(self, "publication", publication)
        object.__setattr__(self, "operation", operation)
        object.__setattr__(self, "temporal_event", temporal_event)
        object.__setattr__(self, "products", products)
        object.__setattr__(
            self, "replay_fold_state_root", replay_fold_state_root
        )
        object.__setattr__(self, "published_target_root", published_target_root)
        object.__setattr__(
            self, "timeline_version_commitment", timeline_version_commitment
        )
        object.__setattr__(
            self, "materialized_state_root", materialized_state_root
        )
        object.__setattr__(
            self, "materialized_target_root", materialized_target_root
        )
        object.__setattr__(self, "materialization_as_of", materialization_as_of)
        object.__setattr__(self, "lineage_mode", lineage_mode)
        self.recompute_validation()

    def recompute_validation(self) -> None:
        if type(self.publication) is not FiPilotMainFoldPublicationReceipt:
            raise TypeError("publication has the wrong exact type")
        self.publication.recompute_validation()
        if type(self.operation) is not LegalOperation:
            raise TypeError("operation must be exactly LegalOperation")
        if type(self.temporal_event) is not TemporalEvent:
            raise TypeError("temporal_event must be exactly TemporalEvent")
        if type(self.products) is not ReplayProducts:
            raise TypeError("products must be exactly ReplayProducts")
        artifacts = (
            self.publication.local_commit.admitted_attempt.actual_result.artifacts
        )
        terminal = artifacts.apply_results[0]
        published_target = _resolve_pilot_target(terminal.state.ir)
        materialized_target = _resolve_pilot_target(
            self.products.materialized_state.ir
        )
        if published_target is None or materialized_target is None:
            raise ValueError(
                "FI pilot publication or materialized product lacks section 2"
            )
        fold_snapshot = ImmutableIRStateSnapshot(
            exclusively_owned_root=self.products.replay_fold_state.ir
        )
        materialized_snapshot = ImmutableIRStateSnapshot(
            exclusively_owned_root=self.products.materialized_state.ir
        )
        published_target_root = _node_state_root(published_target)
        materialized_target_root = _node_state_root(materialized_target)
        matches = _matching_pilot_versions(
            products=self.products,
            operation=self.operation,
            temporal_event=self.temporal_event,
            expected_target=published_target,
        )
        spec = self.products.materialization_spec
        coverage = self.products.materialization_coverage
        stage = self.products.materialization_stage
        environment = (
            self.publication.local_commit.admitted_attempt.actual_result.environment
        )
        batch = (
            self.publication.local_commit.admitted_attempt.actual_result.batch_result
        )
        if (
            type(batch) is not FiPromotionApplyBatchClosed
            or len(batch.ordered_occurrences) != 1
        ):
            raise ValueError(
                "FI pilot publication lacks one closed temporal occurrence"
            )
        temporal_authority = (
            self.publication.local_commit.admitted_attempt.verification.agreement
            .upstream_join.qualification.candidate_account.temporal_authority
        )
        expected_temporal_event = lower_typed_amendment_commencement_event(
            temporal_authority,
            amendment_id=self.publication.amendment_id,
            target_statute=environment.statute_id,
            resolved=(batch.ordered_occurrences[0].resolved_op,),
        )
        if (
            self.operation != _expected_landed_timeline_operation(self.publication)
            or self.operation.op_id
            != f"landed_exact_timeline_{self.publication.scheduled_op_id}"
            or self.operation.action is not StructuralAction.REPLACE
            or self.operation.target != _PILOT_TARGET
            or self.operation.source is None
            or self.operation.source.statute_id != FI_PILOT_AMENDING_WORK_ID
            or self.products.temporal_events != (self.temporal_event,)
            or self.temporal_event != expected_temporal_event
            or self.temporal_event.kind != "commence"
            or self.temporal_event.binding_mode
            is not TemporalEventBindingMode.OPERATION_GROUP
            or self.temporal_event.group_id != self.operation.group_id
            or self.temporal_event.effective != self.operation.source.effective
            or self.temporal_event.expires
            or self.temporal_event.scope.target_statute != environment.statute_id
            or self.temporal_event.scope.exact_addresses
            or self.temporal_event.scope.address_prefixes
            or self.temporal_event.scope.predicates
            or self.temporal_event.scope.include_future_descendants
            or self.temporal_event.source is None
            or self.temporal_event.source.statute_id
            != FI_PILOT_AMENDING_WORK_ID
            or self.temporal_event.activation_rule is None
            or self.temporal_event.activation_rule.kind != "fixed_date"
            or self.temporal_event.activation_rule.effective_date
            != self.temporal_event.effective
            or self.products.migration_events
            or fold_snapshot.snapshot_root
            != self.publication.executor_after_state_root
            or self.products.replay_fold_state.revision
            != self.publication.executor_after_revision
            or published_target is None
            or materialized_target is None
            or len(matches) != 1
            or materialized_target != published_target
            or spec is None
            or spec.as_of < self.temporal_event.effective
            or coverage is None
            or coverage.as_of != spec.as_of
            or coverage.ambiguous_address_count != 0
            or coverage.required_dimensions
            or self.products.materialization_issues
            or self.products.fold_timeline_authority_residuals
            or stage is None
            or stage.residuals
            or any(finding.blocking for finding in stage.findings)
            or not stage.coverage.is_partition()
            or not stage.coverage.is_clean
        ):
            raise ValueError(
                "FI pilot publication is not exactly included in one clean "
                "production timeline/PIT product"
            )
        live_timeline_commitment = _timeline_version_commitment(matches[0])
        if (
            self.replay_fold_state_root != fold_snapshot.snapshot_root
            or self.published_target_root != published_target_root
            or self.timeline_version_commitment != live_timeline_commitment
            or self.materialized_state_root
            != materialized_snapshot.snapshot_root
            or self.materialized_target_root != materialized_target_root
            or self.materialization_as_of != spec.as_of
            or self.lineage_mode != spec.lineage_plan.mode
        ):
            raise ValueError(
                "FI pilot timeline/PIT inclusion commitments are stale"
            )
        for field_name, value in (
            ("replay_fold_state_root", self.replay_fold_state_root),
            ("published_target_root", self.published_target_root),
            ("timeline_version_commitment", self.timeline_version_commitment),
            ("materialized_state_root", self.materialized_state_root),
            ("materialized_target_root", self.materialized_target_root),
        ):
            if not is_content_hash(value):
                raise ValueError(f"{field_name} must be a canonical content hash")


def verify_fi_pilot_timeline_pit_inclusion(
    *,
    publication: FiPilotMainFoldPublicationReceipt,
    operation: LegalOperation,
    temporal_event: TemporalEvent,
    products: ReplayProducts,
) -> FiPilotTimelinePitInclusionVerified:
    """Compose one explicit publication with the real Finland PIT products."""

    publication.recompute_validation()
    if type(operation) is not LegalOperation:
        raise TypeError("operation must be exactly LegalOperation")
    if type(temporal_event) is not TemporalEvent:
        raise TypeError("temporal_event must be exactly TemporalEvent")
    if type(products) is not ReplayProducts:
        raise TypeError("products must be exactly ReplayProducts")
    terminal = (
        publication.local_commit.admitted_attempt.actual_result.artifacts
        .apply_results[0]
    )
    published_target = _resolve_pilot_target(terminal.state.ir)
    materialized_target = _resolve_pilot_target(products.materialized_state.ir)
    if published_target is None or materialized_target is None:
        raise ValueError(
            "FI pilot publication or materialized product lacks section 2"
        )
    matches = _matching_pilot_versions(
        products=products,
        operation=operation,
        temporal_event=temporal_event,
        expected_target=published_target,
    )
    spec = products.materialization_spec
    if len(matches) != 1 or spec is None:
        timeline = (
            products.timelines.get(operation.target)
            if products.timelines is not None
            else None
        )
        version_diagnostics = tuple(
            (
                version.effective,
                version.operation_sequence,
                version.source.statute_id if version.source is not None else "",
                structural_subtree_hash(version.content),
            )
            for version in (timeline.versions if timeline is not None else ())
        )
        raise ValueError(
            "FI pilot production products do not contain one exact timeline "
            f"version: expected={(temporal_event.effective, operation.sequence, operation.source.statute_id if operation.source is not None else '', structural_subtree_hash(published_target))!r}; "
            f"actual={version_diagnostics!r}; issues={products.materialization_issues!r}"
        )
    return FiPilotTimelinePitInclusionVerified(
        publication=publication,
        operation=operation,
        temporal_event=temporal_event,
        products=products,
        replay_fold_state_root=ImmutableIRStateSnapshot(
            exclusively_owned_root=products.replay_fold_state.ir
        ).snapshot_root,
        published_target_root=_node_state_root(published_target),
        timeline_version_commitment=_timeline_version_commitment(matches[0]),
        materialized_state_root=ImmutableIRStateSnapshot(
            exclusively_owned_root=products.materialized_state.ir
        ).snapshot_root,
        materialized_target_root=_node_state_root(materialized_target),
        materialization_as_of=spec.as_of,
        lineage_mode=spec.lineage_plan.mode,
        _seal=_PILOT_TIMELINE_PIT_SEAL,
    )


__all__ = [
    "FI_PILOT_TIMELINE_PIT_INCLUSION_RULE_ID",
    "FiPilotTimelinePitInclusionVerified",
    "verify_fi_pilot_timeline_pit_inclusion",
]
