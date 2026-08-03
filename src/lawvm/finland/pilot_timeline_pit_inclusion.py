"""Exact FI pilot inclusion through the production timeline/PIT product seam.

AGENTS.md §2.6a lifecycle: stop at the pinned singleton section replacement,
one fixed pilot-group commencement, and no migrations. Earlier unrelated
commencement groups may remain in the same replay history. Bank proof that the
exact published terminal is present in ``build_replay_products`` output. This
is not full-runner equivalence, history inclusion, finality, adjudication, or
current reliance.
Delete this FI-local composition when a shared replay-product inclusion receipt
has survived heterogeneous migration, collision, repeal/no-op, and branch cases.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import ClassVar, TypeAlias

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
from lawvm.core.stage_result import CoverageCertificate, Residual
from lawvm.core.temporal import TemporalEvent, TemporalEventBindingMode
from lawvm.core.timeline_results import TimelineIssue, timeline_issues_to_findings
from lawvm.core.timeline_temporal_events import temporal_event_execution_date
from lawvm.finland.pilot_execution_admission import (
    FiPilotLocalAdmissionRejected,
    FiPilotLocalCommitRejected,
    FiPilotLocalCommitResult,
    FiPilotLocalNamespaceHeadSwapReceipt,
    FiPilotMainFoldPublicationReceipt,
    FiPilotMainFoldPublicationResult,
)
from lawvm.finland.replay_fold_timeline_audit import (
    FoldTimelineAuthorityResidual,
)
from lawvm.finland.promotion_apply_batch import FiPromotionApplyBatchClosed
from lawvm.finland.process_compile_signals import (
    lower_typed_amendment_commencement_event,
)
from lawvm.finland.pilot_text_occurrence import (
    FI_PILOT_AMENDING_WORK_ID,
    FI_PILOT_TARGET_WORK_ID,
)
from lawvm.finland.replay_products import ReplayProducts
from lawvm.substrate.canonical_json import nfc

FI_PILOT_TIMELINE_PIT_INCLUSION_RULE_ID = (
    "fi.2000_1021.timeline_pit_exact_inclusion.v0"
)
_PILOT_TIMELINE_PIT_SEAL = object()
_PILOT_TARGET = LegalAddress(path=(("section", "2"),))


class FiPilotReplayEntrypointInclusionRejectionCode(StrEnum):
    INPUTS_MISSING = "inputs_missing"
    PARENT_OUT_OF_SCOPE = "parent_out_of_scope"
    MODE_OUT_OF_SCOPE = "mode_out_of_scope"
    FULL_PRODUCTS_REQUIRED = "full_products_required"
    AMENDMENT_NOT_IN_LINEAGE = "amendment_not_in_lineage"
    EXECUTION_TERMINAL_NOT_UNIQUE = "execution_terminal_not_unique"
    EXECUTION_REJECTED = "execution_rejected"
    PUBLICATION_NOT_ESTABLISHED = "publication_not_established"
    OPERATION_NOT_UNIQUE = "operation_not_unique"
    TEMPORAL_EVENT_NOT_UNIQUE = "temporal_event_not_unique"
    PRODUCT_INCLUSION_REJECTED = "product_inclusion_rejected"


@dataclass(frozen=True, slots=True)
class FiPilotReplayEntrypointInclusionRejected:
    """One typed terminal when the production entrypoint proof cannot close."""

    code: FiPilotReplayEntrypointInclusionRejectionCode
    diagnostic: str
    parent_id: str
    amendment_id: str = FI_PILOT_AMENDING_WORK_ID
    execution_terminal: FiPilotLocalCommitResult | None = None
    publication: FiPilotMainFoldPublicationReceipt | None = None

    authorizes_mutation: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    publishes_state: ClassVar[bool] = False
    proves_timeline_inclusion: ClassVar[bool] = False
    proves_pit_target_inclusion: ClassVar[bool] = False
    proves_pit_materialization: ClassVar[bool] = False
    proves_full_runner_equivalence: ClassVar[bool] = False
    proves_history_inclusion: ClassVar[bool] = False
    proves_finality: ClassVar[bool] = False
    proves_current_reliance: ClassVar[bool] = False
    proves_adjudication: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.code) is not FiPilotReplayEntrypointInclusionRejectionCode:
            raise TypeError("code must be an exact FI replay inclusion rejection")
        if (
            type(self.diagnostic) is not str
            or not self.diagnostic
            or self.diagnostic != self.diagnostic.strip()
            or self.diagnostic != nfc(self.diagnostic)
            or len(self.diagnostic) > 400
        ):
            raise ValueError("diagnostic must be bounded canonical NFC text")
        if (
            type(self.parent_id) is not str
            or not self.parent_id
            or self.parent_id != self.parent_id.strip()
            or self.parent_id != nfc(self.parent_id)
        ):
            raise ValueError("parent_id must be canonical non-empty text")
        if self.amendment_id != FI_PILOT_AMENDING_WORK_ID:
            raise ValueError("amendment_id must be the pinned FI pilot amendment")
        if self.execution_terminal is not None and type(
            self.execution_terminal
        ) not in (
            FiPilotLocalNamespaceHeadSwapReceipt,
            FiPilotLocalCommitRejected,
            FiPilotLocalAdmissionRejected,
        ):
            raise TypeError("execution_terminal has the wrong exact type")
        if self.publication is not None:
            if type(self.publication) is not FiPilotMainFoldPublicationReceipt:
                raise TypeError("publication has the wrong exact type")
            self.publication.recompute_validation()
            if (
                type(self.execution_terminal)
                is not FiPilotLocalNamespaceHeadSwapReceipt
                or self.publication.local_commit != self.execution_terminal
            ):
                raise ValueError(
                    "publication must retain the carried successful execution "
                    "terminal"
                )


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


def _pilot_group_temporal_events(
    products: ReplayProducts,
    operation: LegalOperation,
) -> tuple[TemporalEvent, ...]:
    """Return the exact production events bound to the pilot operation group."""

    return tuple(
        event
        for event in products.temporal_events
        if event.group_id == operation.group_id
    )


def _issue_is_proven_unrelated_unmatched_group(
    *,
    products: ReplayProducts,
    issue: TimelineIssue,
    pilot_event: TemporalEvent,
) -> bool:
    """Prove one exact typed unmatched-group issue cannot affect the pilot.

    This is deliberately fail-closed.  A foreign source label alone is not an
    irrelevance proof.  The only admitted exception is the core diagnostic for
    a uniquely retained, different operation-group event that was withheld
    rather than widened into standalone temporal authority.
    """

    if (
        issue.kind != "temporal_group_event_unmatched"
        or issue.address is not None
        or len(issue.witness_event_ids) != 1
    ):
        return False
    matches = tuple(
        event
        for event in products.temporal_events
        if event.event_id == issue.witness_event_ids[0]
    )
    if len(matches) != 1:
        return False
    event = matches[0]
    source = event.source
    pilot_source = pilot_event.source
    if (
        event.binding_mode is not TemporalEventBindingMode.OPERATION_GROUP
        or source is None
        or not source.statute_id
        or event.event_id == pilot_event.event_id
        or event.group_id == pilot_event.group_id
        or source.statute_id == FI_PILOT_AMENDING_WORK_ID
        or (
            pilot_source is not None
            and source.statute_id == pilot_source.statute_id
        )
    ):
        return False
    return (
        issue.source_statute == source.statute_id
        and issue.witness_source_statutes == (source.statute_id,)
        and issue.witness_execution_dates
        == (temporal_event_execution_date(event),)
    )


def _pilot_relevant_materialization_issues(
    *,
    products: ReplayProducts,
    temporal_event: TemporalEvent,
) -> tuple[TimelineIssue, ...]:
    """Return every issue not affirmatively proven unrelated to the pilot."""

    return tuple(
        issue
        for issue in products.materialization_issues
        if not _issue_is_proven_unrelated_unmatched_group(
            products=products,
            issue=issue,
            pilot_event=temporal_event,
        )
    )


_FOLD_RESIDUAL_ADDRESS_KINDS = frozenset(
    {
        "part",
        "chapter",
        "hcontainer",
        "section",
        "subsection",
        "paragraph",
        "item",
        "subparagraph",
        "content",
        "intro",
        "heading",
        "num",
    }
)


def _parse_rendered_fold_residual_address(
    value: str,
) -> LegalAddress | None:
    """Parse the audit carrier's canonical ``LegalAddress`` rendering.

    ``FoldTimelineAuthorityResidual`` predates a typed address field and keeps
    the stable rendered form for the evidence/projection seam.  This parser is
    deliberately narrower than a general address grammar: an unknown or
    malformed rendering returns ``None`` so the caller fails closed instead of
    treating an unowned residual as unrelated.
    """

    if type(value) is not str or not value or value != value.strip():
        return None
    path: list[tuple[str, str]] = []
    for segment in value.split("/"):
        if ":" not in segment:
            return None
        kind, label = segment.split(":", 1)
        if kind not in _FOLD_RESIDUAL_ADDRESS_KINDS:
            return None
        if kind != "hcontainer" and not label:
            return None
        path.append((kind, label))
    try:
        return LegalAddress(path=tuple(path))
    except (TypeError, ValueError):
        return None


def _pilot_relevant_fold_timeline_authority_residuals(
    residuals: tuple[FoldTimelineAuthorityResidual, ...],
    *,
    target: LegalAddress,
) -> tuple[FoldTimelineAuthorityResidual, ...]:
    """Retain only residuals that can affect the exact pilot target.

    This is an evidence-scope filter, not a timeline-authority decision.  A
    residual is retained unless its canonical address is parsed and proven
    disjoint from the target.  The pinned pilot target is globally unique, so
    a wrapper-qualified ``section:2`` rendering is also related even when the
    target operation carries its unqualified address.
    """

    relevant: list[FoldTimelineAuthorityResidual] = []
    for residual in residuals:
        parsed = _parse_rendered_fold_residual_address(residual.address)
        if parsed is None:
            relevant.append(residual)
            continue
        if (
            parsed.has_path_prefix(target)
            or target.has_path_prefix(parsed)
            or (
                target == _PILOT_TARGET
                and parsed.leaf_kind() == "section"
                and parsed.leaf_label() == "2"
            )
        ):
            relevant.append(residual)
    return tuple(relevant)


def _materialization_stage_conserves_issues(
    products: ReplayProducts,
) -> bool:
    """Check the live issue → residual/finding/coverage projection exactly."""

    stage = products.materialization_stage
    coverage = products.materialization_coverage
    if stage is None or coverage is None or coverage.ambiguous_address_count:
        return False
    blocking_issues = tuple(
        issue for issue in products.materialization_issues if issue.blocking
    )
    expected_residuals = tuple(
        Residual(
            kind="unowned_violation",
            reason=issue.rule_id,
            scope=(
                str(issue.address)
                if issue.address is not None
                else issue.source_statute or stage.value.statute_id
            ),
            text=issue.message,
            blocking=True,
        )
        for issue in blocking_issues
    )
    expected_coverage = CoverageCertificate(
        unit="addresses",
        total=coverage.selected_address_count + len(blocking_issues),
        owned=coverage.selected_address_count,
        violation=len(blocking_issues),
        totality_claimed=True,
    )
    return (
        stage.residuals == expected_residuals
        and stage.findings
        == timeline_issues_to_findings(products.materialization_issues)
        and stage.coverage == expected_coverage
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
        fold_target = _resolve_pilot_target(
            self.products.replay_fold_state.ir
        )
        if fold_target is None:
            raise ValueError("FI pilot replay-fold product lacks section 2")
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
            target_statute=FI_PILOT_TARGET_WORK_ID,
            resolved=(batch.ordered_occurrences[0].resolved_op,),
        )
        operation_source = self.operation.source
        event_source = self.temporal_event.source
        activation_rule = self.temporal_event.activation_rule
        pilot_relevant_issues = _pilot_relevant_materialization_issues(
            products=self.products,
            temporal_event=self.temporal_event,
        )
        pilot_relevant_fold_residuals = (
            _pilot_relevant_fold_timeline_authority_residuals(
                self.products.fold_timeline_authority_residuals,
                target=self.operation.target,
            )
            if self.operation.target is not None
            else self.products.fold_timeline_authority_residuals
        )
        violations = tuple(
            name
            for name, violated in (
                (
                    "operation_not_exact_publication_export",
                    self.operation
                    != _expected_landed_timeline_operation(self.publication),
                ),
                (
                    "operation_id_mismatch",
                    self.operation.op_id
                    != (
                        "landed_exact_timeline_"
                        f"{self.publication.scheduled_op_id}"
                    ),
                ),
                (
                    "operation_action_not_replace",
                    self.operation.action is not StructuralAction.REPLACE,
                ),
                ("operation_target_mismatch", self.operation.target != _PILOT_TARGET),
                ("operation_source_missing", operation_source is None),
                (
                    "operation_source_mismatch",
                    operation_source is not None
                    and operation_source.statute_id
                    != FI_PILOT_AMENDING_WORK_ID,
                ),
                (
                    "pilot_group_temporal_event_not_unique",
                    _pilot_group_temporal_events(
                        self.products, self.operation
                    )
                    != (self.temporal_event,),
                ),
                (
                    "temporal_event_not_expected",
                    self.temporal_event != expected_temporal_event,
                ),
                ("temporal_kind_not_commence", self.temporal_event.kind != "commence"),
                (
                    "temporal_binding_not_operation_group",
                    self.temporal_event.binding_mode
                    is not TemporalEventBindingMode.OPERATION_GROUP,
                ),
                (
                    "temporal_group_mismatch",
                    self.temporal_event.group_id != self.operation.group_id,
                ),
                (
                    "temporal_effective_mismatch",
                    operation_source is None
                    or self.temporal_event.effective
                    != operation_source.effective,
                ),
                ("temporal_expires_present", bool(self.temporal_event.expires)),
                (
                    "temporal_target_work_mismatch",
                    self.temporal_event.scope.target_statute
                    != FI_PILOT_TARGET_WORK_ID,
                ),
                (
                    "temporal_scope_not_law_wide",
                    bool(
                        self.temporal_event.scope.exact_addresses
                        or self.temporal_event.scope.address_prefixes
                        or self.temporal_event.scope.predicates
                        or self.temporal_event.scope.include_future_descendants
                    ),
                ),
                ("temporal_source_missing", event_source is None),
                (
                    "temporal_source_mismatch",
                    event_source is not None
                    and event_source.statute_id
                    != FI_PILOT_AMENDING_WORK_ID,
                ),
                ("activation_rule_missing", activation_rule is None),
                (
                    "activation_rule_not_fixed_date",
                    activation_rule is not None
                    and activation_rule.kind != "fixed_date",
                ),
                (
                    "activation_rule_date_mismatch",
                    activation_rule is None
                    or activation_rule.effective_date
                    != self.temporal_event.effective,
                ),
                ("migration_events_present", bool(self.products.migration_events)),
                (
                    "normalized_fold_target_mismatch",
                    fold_target != published_target,
                ),
                ("timeline_version_not_unique", len(matches) != 1),
                (
                    "materialized_target_mismatch",
                    materialized_target != published_target,
                ),
                ("materialization_spec_missing", spec is None),
                (
                    "materialization_precedes_commencement",
                    spec is not None
                    and spec.as_of < self.temporal_event.effective,
                ),
                ("materialization_coverage_missing", coverage is None),
                (
                    "materialization_coverage_as_of_mismatch",
                    coverage is not None
                    and spec is not None
                    and coverage.as_of != spec.as_of,
                ),
                (
                    "materialization_coverage_ambiguous",
                    coverage is not None
                    and coverage.ambiguous_address_count != 0,
                ),
                (
                    "materialization_dimensions_unresolved",
                    coverage is not None and bool(coverage.required_dimensions),
                ),
                (
                    "pilot_relevant_materialization_issues_present",
                    bool(pilot_relevant_issues),
                ),
                (
                    "fold_timeline_authority_residuals_present",
                    bool(pilot_relevant_fold_residuals),
                ),
                ("materialization_stage_missing", stage is None),
                (
                    "materialization_stage_coverage_not_partitioned",
                    stage is not None and not stage.coverage.is_partition(),
                ),
                (
                    "materialization_stage_issue_projection_mismatch",
                    not _materialization_stage_conserves_issues(self.products),
                ),
            )
            if violated
        )
        if violations:
            issue_details = ";".join(
                (
                    f"{issue.kind}@{issue.source_statute or '<unknown>'}:"
                    f"{issue.address or '<global>'}"
                )
                for issue in pilot_relevant_issues
            )
            stage_residual_details = (
                ";".join(
                    (
                        f"{residual.kind}@{residual.scope or '<global>'}:"
                        f"{residual.reason[:120]}"
                    )
                    for residual in stage.residuals
                )
                if stage is not None
                else ""
            )
            stage_blocking_finding_details = (
                ";".join(
                    (
                        f"{finding.kind}@"
                        f"{finding.source_statute or '<unknown>'}"
                    )
                    for finding in stage.findings
                    if finding.blocking
                )
                if stage is not None
                else ""
            )
            fold_residual_details = ";".join(
                (
                    f"{residual.address}:{residual.reason_code}"
                    for residual in pilot_relevant_fold_residuals
                )
            )
            raise ValueError(
                "FI pilot publication is not exactly included in one "
                "pilot-relevant clean "
                "production timeline/PIT product: "
                + ",".join(violations)
                + f";issues={issue_details or '<none>'}"
                + f";stage_residuals={stage_residual_details or '<none>'}"
                + f";fold_residuals={fold_residual_details or '<none>'}"
                + (
                    ";stage_blocking_findings="
                    f"{stage_blocking_finding_details or '<none>'}"
                )
            )
        assert spec is not None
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


FiPilotReplayEntrypointInclusionResult: TypeAlias = (
    FiPilotTimelinePitInclusionVerified
    | FiPilotReplayEntrypointInclusionRejected
)


def reject_fi_pilot_replay_entrypoint_inclusion(
    *,
    code: FiPilotReplayEntrypointInclusionRejectionCode,
    diagnostic: str,
    parent_id: str,
    execution_terminal: FiPilotLocalCommitResult | None = None,
    publication: FiPilotMainFoldPublicationReceipt | None = None,
) -> FiPilotReplayEntrypointInclusionResult:
    if type(code) is not FiPilotReplayEntrypointInclusionRejectionCode:
        raise TypeError("code must be an exact FI replay inclusion rejection")
    if (
        type(diagnostic) is not str
        or not diagnostic
        or diagnostic != diagnostic.strip()
    ):
        raise ValueError("diagnostic must be exact non-empty text")
    if type(parent_id) is not str or not parent_id or parent_id != parent_id.strip():
        raise ValueError("parent_id must be exact non-empty text")
    bounded_diagnostic = nfc(diagnostic)
    if len(bounded_diagnostic) > 400:
        bounded_diagnostic = f"{bounded_diagnostic[:397].rstrip()}..."
    return FiPilotReplayEntrypointInclusionRejected(
        code=code,
        diagnostic=bounded_diagnostic,
        parent_id=parent_id,
        execution_terminal=execution_terminal,
        publication=publication,
    )


def verify_fi_pilot_replay_entrypoint_inclusion(
    *,
    parent_id: str,
    replay_mode: str,
    build_full_products: bool,
    amendment_ids: tuple[str, ...],
    execution_terminals: tuple[FiPilotLocalCommitResult, ...],
    publications: tuple[FiPilotMainFoldPublicationResult, ...],
    operations: tuple[LegalOperation, ...],
    products: ReplayProducts,
) -> FiPilotReplayEntrypointInclusionResult:
    """Bind the real replay entrypoint's exact pilot artifacts post-products.

    Stop at the existing singleton, fixed-date, no-migration pilot. This
    sidecar observes replay; it never changes plan selection, folding, product
    assembly, or authority. Delete it once a shared inclusion receipt survives
    atomic-group, repeal/no-op, migration, temporal, collision, and branch
    cases.
    """

    if parent_id != FI_PILOT_TARGET_WORK_ID:
        return reject_fi_pilot_replay_entrypoint_inclusion(
            code=(
                FiPilotReplayEntrypointInclusionRejectionCode
                .PARENT_OUT_OF_SCOPE
            ),
            diagnostic="replay parent is outside the pinned FI pilot work",
            parent_id=parent_id,
        )
    if replay_mode != "legal_pit":
        return reject_fi_pilot_replay_entrypoint_inclusion(
            code=FiPilotReplayEntrypointInclusionRejectionCode.MODE_OUT_OF_SCOPE,
            diagnostic="FI pilot entrypoint proof requires legal_pit replay",
            parent_id=parent_id,
        )
    if not build_full_products:
        return reject_fi_pilot_replay_entrypoint_inclusion(
            code=(
                FiPilotReplayEntrypointInclusionRejectionCode
                .FULL_PRODUCTS_REQUIRED
            ),
            diagnostic="FI pilot entrypoint proof requires full replay products",
            parent_id=parent_id,
        )
    if FI_PILOT_AMENDING_WORK_ID not in amendment_ids:
        return reject_fi_pilot_replay_entrypoint_inclusion(
            code=(
                FiPilotReplayEntrypointInclusionRejectionCode
                .AMENDMENT_NOT_IN_LINEAGE
            ),
            diagnostic="pinned FI pilot amendment is absent from replay lineage",
            parent_id=parent_id,
        )
    if len(execution_terminals) != 1:
        return reject_fi_pilot_replay_entrypoint_inclusion(
            code=(
                FiPilotReplayEntrypointInclusionRejectionCode
                .EXECUTION_TERMINAL_NOT_UNIQUE
            ),
            diagnostic=(
                "replay did not emit exactly one FI pilot execution terminal"
            ),
            parent_id=parent_id,
        )
    execution_terminal = execution_terminals[0]
    if type(execution_terminal) is not FiPilotLocalNamespaceHeadSwapReceipt:
        if type(execution_terminal) is FiPilotLocalCommitRejected:
            detail = execution_terminal.code.value
        elif type(execution_terminal) is FiPilotLocalAdmissionRejected:
            detail = execution_terminal.code.value
        else:
            detail = type(execution_terminal).__name__
        return reject_fi_pilot_replay_entrypoint_inclusion(
            code=(
                FiPilotReplayEntrypointInclusionRejectionCode
                .EXECUTION_REJECTED
            ),
            diagnostic=(
                "FI pilot execution did not commit its isolated namespace "
                f"transition: {detail}"
            ),
            parent_id=parent_id,
            execution_terminal=execution_terminal,
        )
    if len(publications) != 1:
        return reject_fi_pilot_replay_entrypoint_inclusion(
            code=(
                FiPilotReplayEntrypointInclusionRejectionCode
                .PUBLICATION_NOT_ESTABLISHED
            ),
            diagnostic=(
                "replay did not emit exactly one admitted FI pilot publication"
            ),
            parent_id=parent_id,
            execution_terminal=execution_terminal,
        )
    publication = publications[0]
    if type(publication) is not FiPilotMainFoldPublicationReceipt:
        if type(publication) is FiPilotLocalCommitRejected:
            detail = publication.code.value
        elif type(publication) is FiPilotLocalAdmissionRejected:
            detail = publication.code.value
        else:
            detail = type(publication).__name__
        return reject_fi_pilot_replay_entrypoint_inclusion(
            code=(
                FiPilotReplayEntrypointInclusionRejectionCode
                .PUBLICATION_NOT_ESTABLISHED
            ),
            diagnostic=(
                "FI pilot main-fold publication remained blocked: "
                f"{detail}"
            ),
            parent_id=parent_id,
            execution_terminal=execution_terminal,
        )
    if publication.local_commit != execution_terminal:
        return reject_fi_pilot_replay_entrypoint_inclusion(
            code=(
                FiPilotReplayEntrypointInclusionRejectionCode
                .PUBLICATION_NOT_ESTABLISHED
            ),
            diagnostic=(
                "FI pilot publication does not retain the exact successful "
                "execution terminal"
            ),
            parent_id=parent_id,
            execution_terminal=execution_terminal,
        )
    try:
        expected_operation = _expected_landed_timeline_operation(publication)
    except (TypeError, ValueError) as error:
        return reject_fi_pilot_replay_entrypoint_inclusion(
            code=(
                FiPilotReplayEntrypointInclusionRejectionCode
                .PUBLICATION_NOT_ESTABLISHED
            ),
            diagnostic=(
                "FI pilot publication cannot reconstruct its exact operation: "
                f"{str(error) or type(error).__name__}"
            ),
            parent_id=parent_id,
            execution_terminal=execution_terminal,
            publication=publication,
        )
    matching_operations = tuple(
        operation
        for operation in operations
        if operation == expected_operation
    )
    if len(matching_operations) != 1:
        return reject_fi_pilot_replay_entrypoint_inclusion(
            code=(
                FiPilotReplayEntrypointInclusionRejectionCode
                .OPERATION_NOT_UNIQUE
            ),
            diagnostic=(
                "replay did not retain exactly one canonical operation for "
                "the FI pilot publication"
            ),
            parent_id=parent_id,
            execution_terminal=execution_terminal,
            publication=publication,
        )
    operation = matching_operations[0]
    matching_events = tuple(
        event
        for event in products.temporal_events
        if event.kind == "commence"
        and event.group_id == operation.group_id
        and event.source is not None
        and event.source.statute_id == FI_PILOT_AMENDING_WORK_ID
    )
    if len(matching_events) != 1:
        return reject_fi_pilot_replay_entrypoint_inclusion(
            code=(
                FiPilotReplayEntrypointInclusionRejectionCode
                .TEMPORAL_EVENT_NOT_UNIQUE
            ),
            diagnostic=(
                "replay did not retain exactly one typed commencement event "
                "for the FI pilot operation"
            ),
            parent_id=parent_id,
            execution_terminal=execution_terminal,
            publication=publication,
        )
    try:
        verified = verify_fi_pilot_timeline_pit_inclusion(
            publication=publication,
            operation=operation,
            temporal_event=matching_events[0],
            products=products,
        )
        return verified
    except (TypeError, ValueError) as error:
        return reject_fi_pilot_replay_entrypoint_inclusion(
            code=(
                FiPilotReplayEntrypointInclusionRejectionCode
                .PRODUCT_INCLUSION_REJECTED
            ),
            diagnostic=(
                "FI pilot replay-product inclusion rejected: "
                f"{str(error) or type(error).__name__}"
            ),
            parent_id=parent_id,
            execution_terminal=execution_terminal,
            publication=publication,
        )


__all__ = [
    "FI_PILOT_TIMELINE_PIT_INCLUSION_RULE_ID",
    "FiPilotReplayEntrypointInclusionRejectionCode",
    "FiPilotReplayEntrypointInclusionRejected",
    "FiPilotReplayEntrypointInclusionResult",
    "FiPilotTimelinePitInclusionVerified",
    "reject_fi_pilot_replay_entrypoint_inclusion",
    "verify_fi_pilot_replay_entrypoint_inclusion",
    "verify_fi_pilot_timeline_pit_inclusion",
]
