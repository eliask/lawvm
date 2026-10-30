"""Thin Japan adapter over the shared core apply seam.

Reliance nonclaim: see JAPAN_REPLAY_RELIANCE_NONCLAIM — this adapter materializes experimental/corpus state only; it does not make a reliance-grade legal-state mutation claim.
"""

from dataclasses import dataclass, replace
from collections.abc import Callable

from lawvm.core.apply_seam import (
    ApplyFailure,
    ApplyProfile,
    ApplyInvariantAccount,
    MaterializeResult,
    RecoveryDecision,
    apply_op,
    default_phase_local_admission,
    read_op_execution_authorization,
    IR_STATUTE_PATH_METRIC,
)
from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation, TextSelector
from lawvm.core.insert_order import InsertOrder
from lawvm.core.operation_group import (
    OperationGroup,
    OperationGroupResult,
    OperationGroupStatus,
    apply_operation_group,
)
from lawvm.core.operation_account import NeutralTransitionAccount
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.provenance import MigrationEvent
from lawvm.core.range_migration import RangeMigrationSpec
from lawvm.core.quirks_disposition import QuirksDisposition
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.stage_result import Residual
from lawvm.core import tree_ops

# Japan replay can materialize statutes for experimental/corpus work, but it is
# not a reliance-grade legal-state mutation lane. Phase-local admission stays in
# observe mode so boundary residuals remain visible without pretending the lane
# closes a production reliance claim (phase-local admission policy).
JAPAN_REPLAY_RELIANCE_NONCLAIM = (
    "japan.replay.nonclaim.not_reliance_grade_legal_state_mutation.v1"
)



@dataclass(frozen=True, slots=True)
class JPReplayResult:
    operation: LegalOperation
    before: IRStatute
    after: IRStatute
    applied: bool
    receipt: object | None
    findings: tuple[object, ...]
    observations: tuple[object, ...]
    residuals: tuple[Residual, ...]
    migration_events: tuple[MigrationEvent, ...] = ()
    admission: "JPReplayAdmission | None" = None
    invariant_account: ApplyInvariantAccount | None = None
    transition_account: NeutralTransitionAccount | None = None
    observed_audit: ObservedWriteAudit | None = None


@dataclass(frozen=True, slots=True)
class JPReplayGroupResult:
    """Japan adapter result for one atomic source-clause operation group."""

    group: OperationGroup
    before: IRStatute
    after: IRStatute
    committed: bool
    result: OperationGroupResult[IRStatute]
    residuals: tuple[Residual, ...]
    migration_events: tuple[MigrationEvent, ...] = ()

    def __post_init__(self) -> None:
        if type(self.group) is not OperationGroup:
            raise TypeError("JPReplayGroupResult.group must be OperationGroup")
        if type(self.before) is not IRStatute or type(self.after) is not IRStatute:
            raise TypeError("JPReplayGroupResult states must be IRStatute")
        if type(self.result) is not OperationGroupResult:
            raise TypeError("JPReplayGroupResult.result must be OperationGroupResult")
        if self.result.group_id != self.group.group_id:
            raise ValueError("group result identity does not match the candidate group")
        if self.committed != (self.result.status is OperationGroupStatus.COMMITTED):
            raise ValueError("group committed flag does not match terminal status")
        object.__setattr__(self, "residuals", tuple(self.residuals))
        object.__setattr__(self, "migration_events", tuple(self.migration_events))

    @property
    def applied(self) -> bool:
        """Compatibility projection for corpus receipts."""

        return self.committed

    @property
    def receipt(self) -> OperationGroupResult[IRStatute]:
        return self.result

    @property
    def findings(self) -> tuple[object, ...]:
        return ()

    @property
    def observations(self) -> tuple[object, ...]:
        return ()

    @property
    def admission(self) -> None:
        # Operation-group admission is deliberately evidence-only; it is not
        # the per-operation execution admission used by source replay.
        return None

    @property
    def invariant_account(self) -> None:
        return None

    @property
    def transition_account(self) -> None:
        return None

    @property
    def observed_audit(self) -> None:
        return None


@dataclass(frozen=True, slots=True)
class JPReplayAdmission:
    """Exact-subject, phase-local proof assessment for one operation."""

    operation_id: str
    target: LegalAddress
    rule_id: str
    source_artifact_id: str
    source_quote_hash: str
    temporal_branch_id: str
    proof_ids: tuple[str, ...]
    compatibility_alias: bool = False

    def __post_init__(self) -> None:
        if not self.operation_id.strip() or not self.rule_id.strip():
            raise ValueError("JPReplayAdmission requires operation_id and rule_id")
        if not isinstance(self.target, LegalAddress):
            raise TypeError("JPReplayAdmission.target must be LegalAddress")
        if not self.compatibility_alias and (
            not self.temporal_branch_id.strip()
            or not self.proof_ids
            or not self.source_artifact_id.strip()
            or not self.source_quote_hash.strip()
        ):
            raise ValueError(
                "a non-compatibility admission requires an exact source anchor, "
                "temporal branch and proofs"
            )
        object.__setattr__(self, "proof_ids", tuple(self.proof_ids))
        if any(type(item) is not str or not item.strip() for item in self.proof_ids):
            raise ValueError("JPReplayAdmission.proof_ids must contain non-empty text")

    @classmethod
    def from_operation(
        cls,
        operation: LegalOperation,
        *,
        compatibility_alias: bool = False,
        temporal_branch_id: str = "",
        proof_ids: tuple[str, ...] = (),
    ) -> "JPReplayAdmission":
        source = operation.source
        anchor = source.source_anchor if source is not None else None
        return cls(
            operation_id=operation.op_id,
            target=operation.target,
            rule_id=(
                "japan.replay.compatibility_alias.v1"
                if compatibility_alias
                else "japan.replay.source_chain.v1"
            ),
            source_artifact_id=anchor.source_artifact_id if anchor is not None else "",
            source_quote_hash=anchor.quote_hash if anchor is not None else "",
            temporal_branch_id=temporal_branch_id,
            proof_ids=proof_ids,
            compatibility_alias=compatibility_alias,
        )

    def matches(self, operation: LegalOperation) -> bool:
        if operation.op_id != self.operation_id or operation.target != self.target:
            return False
        if not self.source_artifact_id and not self.source_quote_hash:
            return self.compatibility_alias
        source = operation.source
        anchor = source.source_anchor if source is not None else None
        return (
            anchor is not None
            and anchor.source_artifact_id == self.source_artifact_id
            and anchor.quote_hash == self.source_quote_hash
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "operation_id": self.operation_id,
            "target": str(self.target),
            "rule_id": self.rule_id,
            "source_artifact_id": self.source_artifact_id,
            "source_quote_hash": self.source_quote_hash,
            "temporal_branch_id": self.temporal_branch_id,
            "proof_ids": list(self.proof_ids),
            "compatibility_alias": self.compatibility_alias,
            "portable_execution_authorization": False,
        }


def replay_japanese_operation(
    statute: IRStatute,
    operation: LegalOperation,
    *,
    admission: JPReplayAdmission | None = None,
    authorize: bool = False,
    strict: bool = False,
    migration_events: tuple[MigrationEvent, ...] = (),
) -> JPReplayResult:
    """Apply one typed operation and expose the core receipts/audit products.

    ``admission`` is the preferred exact-subject, phase-local proof carrier.
    It is checked against this operation before the core seam is entered and
    its evidence is projected into an ephemeral, non-portable assessment.  The
    legacy ``authorize=True`` spelling remains only as an explicit compatibility
    alias for existing callers; it creates a typed compatibility admission and
    is never itself interpreted as legal authority.
    """

    if type(statute) is not IRStatute:
        raise TypeError("statute must be exactly IRStatute")
    if type(operation) is not LegalOperation:
        raise TypeError("operation must be exactly LegalOperation")

    if authorize:
        if admission is not None and not admission.compatibility_alias:
            raise ValueError(
                "authorize=True cannot override a non-compatibility JPReplayAdmission"
            )
        admission = admission or JPReplayAdmission.from_operation(
            operation, compatibility_alias=True
        )
    if admission is not None and not admission.matches(operation):
        return JPReplayResult(
            operation=operation,
            before=statute,
            after=statute,
            applied=False,
            receipt=None,
            findings=(),
            observations=(),
            residuals=(
                Residual(
                    kind="japan_replay_admission_subject_mismatch",
                    reason=(
                        "typed replay admission is not bound to the exact operation "
                        "subject and source witness"
                    ),
                    scope=operation.op_id,
                    blocking=True,
                ),
            ),
            migration_events=tuple(migration_events),
            admission=admission,
        )
    prepared = (
        replace(
            operation,
            execution_authorization=_positive_assessment(admission),
        )
        if admission is not None
        else operation
    )
    profile = ApplyProfile(
        jurisdiction="JP",
        materializer=_materialize_japanese_operation,
        region_metric=IR_STATUTE_PATH_METRIC,
        boundary_mode="block" if strict else "observe",
        closure_mode="observe",
        footprint_mode="observe",
        recover=_raise_recovery if strict else _skip_recovery,
        emit_receipts=True,
        authorization_resolver=read_op_execution_authorization,
        phase_local_admission_validator=default_phase_local_admission,
        phase_local_admission_mode="observe",
        renumber_migration_rule_ids=(
            (operation.range_migration.rule_id,)
            if operation.range_migration is not None
            else ("japan.renumber.migration.v1",)
        ),
    )
    applied = apply_op(
        statute,
        prepared,
        provenance=prepared.source,
        profile=profile,
        source_statute=statute.statute_id,
    )
    residuals: list[Residual] = []
    if not applied.applied:
        residuals.append(
            Residual(
                kind="japan_replay_write_not_landed",
                reason="core apply seam did not land the candidate operation",
                scope=prepared.op_id,
                blocking=True,
            )
        )
    return JPReplayResult(
        operation=prepared,
        before=statute,
        after=applied.new_state,
        applied=applied.applied,
        receipt=applied.write_receipt,
        findings=applied.findings,
        observations=applied.observations,
        residuals=tuple(residuals),
        migration_events=tuple(migration_events),
        admission=admission,
        invariant_account=applied.invariant_account,
        transition_account=applied.transition_account,
        observed_audit=(
            applied.transition_account.observed_audit
            if applied.transition_account is not None
            else None
        ),
    )


def replay_japanese_operation_group(
    statute: IRStatute,
    group: OperationGroup,
    *,
    strict: bool = False,
    migration_events: tuple[MigrationEvent, ...] = (),
) -> JPReplayGroupResult:
    """Replay one source-owned compound clause atomically through core.

    The group is admitted before any member writes.  A failed member returns
    the exact pre-group statute and every member disposition remains in the
    core result; this adapter only translates those typed issues into Japan
    residuals for the frontend dossier.
    """

    if type(statute) is not IRStatute:
        raise TypeError("statute must be exactly IRStatute")
    if type(group) is not OperationGroup:
        raise TypeError("group must be exactly OperationGroup")
    # Stamp ephemeral, non-portable assessments onto members so phase-local
    # block admission can evaluate them. Group admission remains the group
    # gate; these assessments are not portable mutation permits.
    stamped_group = replace(
        group,
        members=tuple(
            replace(
                member,
                operation=replace(
                    member.operation,
                    execution_authorization=_group_member_assessment(
                        group.group_id, member.operation
                    ),
                ),
            )
            for member in group.members
        ),
    )
    profile = ApplyProfile(
        jurisdiction="JP",
        materializer=_materialize_japanese_operation,
        region_metric=IR_STATUTE_PATH_METRIC,
        boundary_mode="block" if strict else "observe",
        closure_mode="observe",
        footprint_mode="observe",
        recover=_raise_recovery if strict else _skip_recovery,
        emit_receipts=True,
        authorization_resolver=read_op_execution_authorization,
        phase_local_admission_validator=default_phase_local_admission,
        phase_local_admission_mode="observe",
        renumber_migration_rule_ids=("japan.renumber.migration.v1",),
    )
    result = apply_operation_group(
        statute,
        stamped_group,
        profile=profile,
        source_statute=statute.statute_id,
    )
    residuals = tuple(
        Residual(
            kind=f"japan_replay_operation_group_{issue.code}",
            reason=issue.detail,
            scope=group.group_id,
            text=issue.detail,
            blocking=issue.blocking,
        )
        for issue in result.issues
    )
    return JPReplayGroupResult(
        group=group,
        before=statute,
        after=result.after,
        committed=result.status is OperationGroupStatus.COMMITTED,
        result=result,
        residuals=residuals,
        migration_events=migration_events,
    )


def _materialize_japanese_operation(
    statute: IRStatute, operation: LegalOperation
) -> MaterializeResult[IRStatute]:
    if operation.action is StructuralAction.REPEAL:
        return _materialize_repeal(statute, operation)
    if operation.action is StructuralAction.REPLACE:
        return _materialize_replace(statute, operation)
    if operation.action is StructuralAction.INSERT:
        return _materialize_insert(statute, operation)
    if operation.action is StructuralAction.RENUMBER:
        return _materialize_renumber(statute, operation)
    if operation.action is StructuralAction.MOVE:
        return _materialize_move(statute, operation)
    if operation.action is not StructuralAction.TEXT_PATCH:
        return MaterializeResult(
            new_state=statute,
            applied=False,
            failure=ApplyFailure(
                op=operation,
                reason_code="japan_replay_action_family_unimplemented",
                message=(
                    "Japan replay does not yet own this structural action family"
                ),
                state=statute,
            ),
        )
    patch = operation.text_patch
    if patch is None or patch.kind is not TextPatchKindEnum.REPLACE:
        return MaterializeResult(
            new_state=statute,
            applied=False,
            failure=ApplyFailure(
                op=operation,
                reason_code="japan_replay_text_patch_untyped",
                message="exact quote replay requires a typed replacement TextPatchSpec",
                state=statute,
            ),
        )
    root, setter = _operation_root(statute, operation)
    if root is None:
        return MaterializeResult(
            new_state=statute,
            applied=False,
            failure=ApplyFailure(
                op=operation,
                reason_code="japan_replay_compartment_unresolved",
                message="the exact-quote target compartment is not available",
                state=statute,
            ),
        )
    replacement = patch.replacement
    if replacement is None:
        return MaterializeResult(
            new_state=statute,
            applied=False,
            failure=ApplyFailure(
                op=operation,
                reason_code="japan_replay_replacement_missing",
                message="replacement text is required for exact quote replay",
                state=statute,
            ),
        )
    # tree_ops.find is first-match and is not authority for this write.
    # The address is exact: one resolved node, or a named refusal.
    resolved = _resolve_unique_phrase_target(root, operation.target)
    if resolved.node is None:
        return MaterializeResult(
            new_state=statute,
            applied=False,
            failure=ApplyFailure(
                op=operation,
                reason_code=resolved.reason_code or "japan_replay_target_missing",
                message=resolved.detail,
                state=statute,
            ),
        )
    node = resolved.node
    admitted = _admitted_phrase_replacement(node.text, patch.selector, replacement)
    if admitted is None:
        count = node.text.count(patch.selector.match_text)
        return MaterializeResult(
            new_state=statute,
            applied=False,
            failure=ApplyFailure(
                op=operation,
                reason_code="japan_replay_quote_precondition",
                message=_phrase_precondition_message(count, patch.selector),
                state=statute,
            ),
        )
    updated = replace(node, text=admitted)
    if not _admits_each_phrase_occurrence(patch.selector):
        updated = _project_unique_descendant_occurrence(
            updated, patch.selector.match_text, replacement
        )
    rewritten = _splice_unique_phrase_target(root, operation.target, updated)
    if rewritten.root is None:
        return MaterializeResult(
            new_state=statute,
            applied=False,
            failure=ApplyFailure(
                op=operation,
                reason_code=rewritten.reason_code or "japan_replay_target_path_unresolved",
                message=rewritten.detail,
                state=statute,
            ),
        )
    return MaterializeResult(
        new_state=setter(rewritten.root),
        applied=True,
    )


def _materialize_repeal(
    statute: IRStatute, operation: LegalOperation
) -> MaterializeResult[IRStatute]:
    if operation.payload is not None:
        return _failure(statute, operation, "japan_replay_repeal_payload_forbidden", "repeal must not carry a replacement payload")
    root, setter = _operation_root(statute, operation)
    if root is None:
        return _failure(statute, operation, "japan_replay_compartment_unresolved", "target compartment is not available")
    if not operation.target.path or tree_ops.resolve_address(root, operation.target) is None:
        return _failure(statute, operation, "japan_replay_target_missing", f"target path does not resolve: {operation.target}")
    new_root = tree_ops.remove_at_address_required(root, operation.target)
    return MaterializeResult(new_state=setter(new_root), applied=True)


def _materialize_replace(
    statute: IRStatute, operation: LegalOperation
) -> MaterializeResult[IRStatute]:
    payload = operation.payload
    if payload is None:
        return _failure(statute, operation, "japan_replay_replace_payload_missing", "structural replace requires a typed payload")
    root, setter = _operation_root(statute, operation)
    if root is None:
        return _failure(statute, operation, "japan_replay_compartment_unresolved", "target compartment is not available")
    target = tree_ops.resolve_address(root, operation.target)
    if target is None:
        return _failure(statute, operation, "japan_replay_target_missing", f"target path does not resolve: {operation.target}")
    if str(target.kind) != str(payload.kind) or (target.label or "") != (payload.label or ""):
        return _failure(
            statute,
            operation,
            "japan_replay_replace_granularity_mismatch",
            "replacement payload kind/label does not exactly match the target",
        )
    new_root = tree_ops.replace_at_address_required(root, operation.target, payload)
    return MaterializeResult(new_state=setter(new_root), applied=True)


def _materialize_insert(
    statute: IRStatute, operation: LegalOperation
) -> MaterializeResult[IRStatute]:
    payload = operation.payload
    anchor = operation.anchor
    if payload is None:
        return _failure(
            statute,
            operation,
            "japan_replay_insert_payload_missing",
            "insert requires a typed payload",
        )
    root, setter = _operation_root(statute, operation)
    if root is None:
        return _failure(statute, operation, "japan_replay_compartment_unresolved", "target compartment is not available")
    if operation.insert_order is None:
        return _failure(
            statute,
            operation,
            "japan_replay_insert_order_missing",
            "insert requires an explicit typed sibling-placement carrier",
        )
    if not operation.target.path:
        return _failure(
            statute,
            operation,
            "japan_replay_insert_destination_missing",
            "insert requires a non-empty destination path",
        )
    destination_kind, destination_label = operation.target.path[-1]
    if str(payload.kind) != destination_kind or (payload.label or "") != destination_label:
        return _failure(statute, operation, "japan_replay_insert_granularity_mismatch", "insert payload does not name the declared destination")
    if operation.insert_order is InsertOrder.SORTED_FAMILY:
        if anchor is not None:
            return _failure(
                statute,
                operation,
                "japan_replay_sorted_insert_anchor_unexpected",
                "sorted-family insertion must not carry a sibling anchor",
            )
        if tree_ops.resolve_address(root, operation.target) is not None:
            return _failure(statute, operation, "japan_replay_insert_destination_occupied", "insert destination is already occupied")
        parent_address = operation.target.parent()
        if parent_address is None:
            parent_address = LegalAddress(path=(), root=operation.target.root)
        if tree_ops.resolve_address(root, parent_address) is None:
            return _failure(
                statute,
                operation,
                "japan_replay_sorted_insert_parent_missing",
                "sorted-family insertion parent does not resolve",
            )
        new_root = tree_ops.insert_sorted_address_required(
            root, parent_address, payload, tree_ops.default_label_sort_key
        )
        return MaterializeResult(new_state=setter(new_root), applied=True)
    if anchor is None:
        return _failure(statute, operation, "japan_replay_insert_anchor_missing", "anchored insert requires a typed sibling anchor")
    anchor_node = tree_ops.resolve_address(root, anchor)
    if anchor_node is None:
        return _failure(statute, operation, "japan_replay_insert_anchor_missing", f"insert anchor does not resolve: {anchor}")
    if tree_ops.resolve_address(root, operation.target) is not None:
        return _failure(statute, operation, "japan_replay_insert_destination_occupied", "insert destination is already occupied")
    if not operation.target.path or operation.target.parent() != anchor.parent():
        return _failure(statute, operation, "japan_replay_insert_parent_mismatch", "insert target and anchor must share one parent")
    if operation.insert_order is InsertOrder.BEFORE_ANCHOR:
        new_root = tree_ops.insert_before_address_once(root, anchor, payload)
    elif operation.insert_order is InsertOrder.AFTER_ANCHOR:
        new_root = tree_ops.insert_after_address_once(root, anchor, payload)
    else:
        return _failure(
            statute,
            operation,
            "japan_replay_insert_order_unsupported",
            f"Japan replay does not own insert order {operation.insert_order.value!r}",
        )
    if new_root is None:
        return _failure(statute, operation, "japan_replay_insert_anchor_ambiguous", "insert anchor was not unique")
    return MaterializeResult(new_state=setter(new_root), applied=True)


def _materialize_renumber(
    statute: IRStatute, operation: LegalOperation
) -> MaterializeResult[IRStatute]:
    if operation.range_migration is not None:
        if type(operation.range_migration) is not RangeMigrationSpec:
            return _failure(
                statute,
                operation,
                "japan_replay_range_migration_untyped",
                "range renumber requires the core RangeMigrationSpec carrier",
            )
        root, setter = _operation_root(statute, operation)
        if root is None:
            return _failure(
                statute,
                operation,
                "japan_replay_compartment_unresolved",
                "target compartment is not available",
            )
        result = tree_ops.relabel_range_atomic(root, operation.range_migration)
        if result.status != "applied" or result.node is None:
            return _failure(
                statute,
                operation,
                result.reason_code,
                result.detail,
            )
        return MaterializeResult(new_state=setter(result.node), applied=True)
    destination = operation.destination
    if destination is None:
        return _failure(statute, operation, "japan_replay_renumber_destination_missing", "renumber requires a typed destination")
    root, setter = _operation_root(statute, operation)
    if root is None:
        return _failure(statute, operation, "japan_replay_compartment_unresolved", "target compartment is not available")
    source = tree_ops.resolve_address(root, operation.target)
    if source is None:
        return _failure(statute, operation, "japan_replay_target_missing", "renumber source does not resolve")
    if operation.target.path[:-1] != destination.path[:-1]:
        return _failure(statute, operation, "japan_replay_renumber_reparent_unimplemented", "cross-parent renumber requires a migration/move lowering")
    if tree_ops.resolve_address(root, destination) is not None:
        return _failure(statute, operation, "japan_replay_renumber_destination_occupied", "renumber destination is occupied")
    new_source = IRNode(
        kind=source.kind,
        label=destination.path[-1][1],
        text=source.text,
        attrs=dict(source.attrs),
        children=source.children,
    )
    new_root = tree_ops.replace_at_address_required(root, operation.target, new_source)
    return MaterializeResult(new_state=setter(new_root), applied=True)


def _materialize_move(
    statute: IRStatute, operation: LegalOperation
) -> MaterializeResult[IRStatute]:
    """Reparent exactly one subtree into one existing destination container.

    The neutral MOVE destination names the *parent*, matching the canonical
    intent contract.  The moved node keeps its kind, label, text, attributes
    and descendants.  Destination ordering uses the shared structural sort
    key; no source text or rendered/oracle projection participates in the
    decision.
    """

    destination = operation.destination
    if destination is None:
        return _failure(
            statute,
            operation,
            "japan_replay_move_destination_missing",
            "move requires a typed destination parent",
        )
    root, setter = _operation_root(statute, operation)
    if root is None:
        return _failure(
            statute,
            operation,
            "japan_replay_compartment_unresolved",
            "target compartment is not available",
        )
    if not operation.target.path or not destination.path:
        return _failure(
            statute,
            operation,
            "japan_replay_move_address_empty",
            "move source and destination parent must be structural addresses",
        )
    source = tree_ops.resolve_address(root, operation.target)
    parent = tree_ops.resolve_address(root, destination)
    if source is None:
        return _failure(
            statute,
            operation,
            "japan_replay_target_missing",
            "move source does not resolve",
        )
    if parent is None:
        return _failure(
            statute,
            operation,
            "japan_replay_move_destination_missing",
            "move destination parent does not resolve",
        )
    source_parent_path = operation.target.path[:-1]
    if source_parent_path == destination.path:
        return _failure(
            statute,
            operation,
            "japan_replay_move_same_parent",
            "same-parent relocation is a relabel/renumber operation",
        )
    if len(destination.path) >= len(operation.target.path) and destination.path[: len(operation.target.path)] == operation.target.path:
        return _failure(
            statute,
            operation,
            "japan_replay_move_destination_inside_source",
            "move destination parent cannot be inside the moved subtree",
        )
    destination_leaf = (str(source.kind), source.label or "")
    if any(
        str(child.kind) == destination_leaf[0]
        and (child.label or "") == destination_leaf[1]
        for child in parent.children
    ):
        return _failure(
            statute,
            operation,
            "japan_replay_move_destination_occupied",
            "move destination already contains the moved kind/label",
        )

    # Remove and re-resolve the destination after the copy-on-write update;
    # this keeps the mutation boundary explicit and avoids stale node paths.
    without_source = tree_ops.remove_at_address_required(root, operation.target)
    parent_after = tree_ops.resolve_address(without_source, destination)
    if parent_after is None:
        return _failure(
            statute,
            operation,
            "japan_replay_move_destination_disappeared",
            "move destination disappeared after source removal",
        )
    with_source = tree_ops.insert_sorted_address_required(
        without_source, destination, source
    )
    moved_path = destination.path + (destination_leaf,)
    if tree_ops.resolve(with_source, moved_path) is None:
        return _failure(
            statute,
            operation,
            "japan_replay_move_write_not_landed",
            "move insertion did not produce the declared destination child",
        )
    return MaterializeResult(new_state=setter(with_source), applied=True)


def _failure(
    statute: IRStatute,
    operation: LegalOperation,
    reason_code: str,
    message: str,
) -> MaterializeResult[IRStatute]:
    return MaterializeResult(
        new_state=statute,
        applied=False,
        failure=ApplyFailure(
            op=operation,
            reason_code=reason_code,
            message=message,
            state=statute,
        ),
    )


def _operation_root(
    statute: IRStatute, operation: LegalOperation
) -> tuple[IRNode | None, Callable[[IRNode], IRStatute]]:
    if operation.target.root in {None, "body"}:
        return statute.body, lambda root: replace(statute, body=root)
    if operation.target.root == "supplements":
        root = IRNode(kind=IRNodeKind.HCONTAINER, children=statute.supplements)
        return root, lambda new_root: replace(statute, supplements=new_root.children)
    return None, lambda _root: statute


def _insert_after_once(root: IRNode, anchor_path: tuple[tuple[str, str], ...], payload: IRNode) -> IRNode | None:
    """Insert after exactly one anchor without touching siblings elsewhere."""
    parent_path = anchor_path[:-1]
    anchor_kind, anchor_label = anchor_path[-1]
    parent = tree_ops.resolve(root, parent_path)
    if parent is None:
        return None
    matches = [
        index
        for index, child in enumerate(parent.children)
        if str(child.kind) == anchor_kind and (child.label or "") == anchor_label
    ]
    if len(matches) != 1:
        return None
    index = matches[0]
    children = parent.children[: index + 1] + (payload,) + parent.children[index + 1 :]
    updated_parent = tree_ops.with_children(parent, children)
    return tree_ops.replace_at_required(root, parent_path, updated_parent) if parent_path else updated_parent


def _insert_before_once(root: IRNode, anchor_path: tuple[tuple[str, str], ...], payload: IRNode) -> IRNode | None:
    """Insert before exactly one anchor without touching siblings elsewhere."""
    parent_path = anchor_path[:-1]
    anchor_kind, anchor_label = anchor_path[-1]
    parent = tree_ops.resolve(root, parent_path)
    if parent is None:
        return None
    matches = [
        index
        for index, child in enumerate(parent.children)
        if str(child.kind) == anchor_kind and (child.label or "") == anchor_label
    ]
    if len(matches) != 1:
        return None
    index = matches[0]
    children = parent.children[:index] + (payload,) + parent.children[index:]
    updated_parent = tree_ops.with_children(parent, children)
    return tree_ops.replace_at_required(root, parent_path, updated_parent) if parent_path else updated_parent


def _resolve_unique_phrase_target(
    root: IRNode, address: LegalAddress
) -> "_JPPhraseTarget":
    """Resolve one declared phrase target, or refuse an ambiguous path.

    Duplicate labels are not settled by first match.  An ordinal selects one
    sibling; without an ordinal, more than one completed path is a refusal.
    """

    matches = _collect_phrase_targets(root, address)
    if not matches:
        return _JPPhraseTarget(
            node=None,
            reason_code="japan_replay_target_missing",
            detail=f"target path does not resolve: {address}",
        )
    if len(matches) > 1:
        return _JPPhraseTarget(
            node=None,
            reason_code="japan_replay_target_path_ambiguous",
            detail=(
                "target path resolves to multiple duplicate-label branches: "
                f"{address.path!r}"
            ),
        )
    return _JPPhraseTarget(node=matches[0])


def _splice_unique_phrase_target(
    root: IRNode, address: LegalAddress, updated: IRNode
) -> "_JPPathRewriteResult":
    """Install ``updated`` at one unique address without rewriting ancestors.

    Ancestor ``.text`` is left untouched.  Paragraph and item surfaces repeat
    descendant sentences, so a first-hit replace on those surfaces would edit
    a different sentence than the addressed target.
    """

    candidates = _splice_phrase_target(root, address, updated, 0)
    if not candidates:
        return _JPPathRewriteResult(
            root=None,
            reason_code="japan_replay_target_path_missing",
            detail=f"target path does not resolve: {address.path!r}",
        )
    if len(candidates) > 1:
        return _JPPathRewriteResult(
            root=None,
            reason_code="japan_replay_target_path_ambiguous",
            detail=(
                "target path resolves to multiple duplicate-label branches: "
                f"{address.path!r}"
            ),
        )
    return _JPPathRewriteResult(root=candidates[0])


def _collect_phrase_targets(root: IRNode, address: LegalAddress) -> tuple[IRNode, ...]:
    return _collect_phrase_targets_at(root, address, 0)


def _collect_phrase_targets_at(
    node: IRNode, address: LegalAddress, depth: int
) -> tuple[IRNode, ...]:
    path = address.path
    if depth == len(path):
        return (node,)
    found: list[IRNode] = []
    for index in _phrase_child_indexes(node, address, depth):
        found.extend(
            _collect_phrase_targets_at(node.children[index], address, depth + 1)
        )
    return tuple(found)


def _splice_phrase_target(
    node: IRNode, address: LegalAddress, updated: IRNode, depth: int
) -> tuple[IRNode, ...]:
    if depth == len(address.path):
        return (updated,)
    candidates: list[IRNode] = []
    for index in _phrase_child_indexes(node, address, depth):
        for rewritten_child in _splice_phrase_target(
            node.children[index], address, updated, depth + 1
        ):
            children = list(node.children)
            children[index] = rewritten_child
            candidates.append(replace(node, children=tuple(children)))
    return tuple(candidates)


def _phrase_child_indexes(node: IRNode, address: LegalAddress, depth: int) -> tuple[int, ...]:
    kind, label = address.path[depth]
    ordinal = _phrase_ordinal(address, depth)
    indexes = tuple(
        index
        for index, child in enumerate(node.children)
        if str(child.kind) == kind and (child.label or "") == label
    )
    if ordinal is None:
        return indexes
    if ordinal > len(indexes):
        return ()
    return (indexes[ordinal - 1],)


def _phrase_ordinal(address: LegalAddress, depth: int) -> int | None:
    for index, ordinal in address.ordinals:
        if index == depth:
            return ordinal
    return None


def _project_unique_descendant_occurrence(
    node: IRNode, old: str, replacement: str
) -> IRNode:
    """Project one unique nested holder of the same admitted occurrence.

    Paragraph-sentence targets keep a nested sentence with the same wording.
    That leaf is updated only when it is the sole descendant containing the
    needle exactly once.  Any second descendant is a different sentence and
    stays unchanged.
    """

    holders = _descendant_phrase_holders(node, old)
    if len(holders) != 1 or holders[0].text.count(old) != 1:
        return node
    return _replace_phrase_holder(node, holders[0], holders[0].text.replace(old, replacement, 1))


def _descendant_phrase_holders(node: IRNode, old: str) -> tuple[IRNode, ...]:
    found: list[IRNode] = []
    for child in node.children:
        if old in child.text:
            found.append(child)
        found.extend(_descendant_phrase_holders(child, old))
    return tuple(found)


def _replace_phrase_holder(node: IRNode, holder: IRNode, new_text: str) -> IRNode:
    if node is holder:
        return replace(node, text=new_text)
    children: list[IRNode] = []
    changed = False
    for child in node.children:
        rewritten = _replace_phrase_holder(child, holder, new_text)
        children.append(rewritten)
        changed = changed or rewritten is not child
    if not changed:
        return node
    return replace(node, children=tuple(children))


def _admits_each_phrase_occurrence(selector: TextSelector) -> bool:
    """``occurrence=-1`` under Auto is the typed each-occurrence admission."""

    return selector.occurrence == -1 and selector.occurrence_mode == "Auto"


def _admitted_phrase_replacement(
    text: str, selector: TextSelector, replacement: str
) -> str | None:
    """Replace only the admitted occurrences inside the resolved target text.

    A single admission rewrites the one match.  A second hit is a refusal,
    not a rewrite of both hits and not a first-match edit.  Each-occurrence
    rewrites every hit in this text and nowhere else.
    """

    old = selector.match_text
    count = text.count(old)
    if _admits_each_phrase_occurrence(selector):
        if count < 1:
            return None
        return text.replace(old, replacement)
    if selector.occurrence > 1 or count != 1:
        return None
    return text.replace(old, replacement, 1)


def _phrase_precondition_message(count: int, selector: TextSelector) -> str:
    if _admits_each_phrase_occurrence(selector):
        admitted = "each occurrence"
    elif selector.occurrence > 1:
        admitted = (
            f"occurrence {selector.occurrence}, which is not a unique selection"
        )
    else:
        admitted = "one occurrence"
    return (
        f"target text contains {count} occurrences of the quoted wording; "
        f"admitted selection is {admitted}"
    )


@dataclass(frozen=True, slots=True)
class _JPPhraseTarget:
    """One uniquely resolved phrase-replacement node, or a named refusal."""

    node: IRNode | None
    reason_code: str | None = None
    detail: str = ""

    def __post_init__(self) -> None:
        if self.node is None:
            if not self.reason_code or not self.detail:
                raise ValueError("unresolved Japan phrase target requires a named detail")
        elif self.reason_code is not None or self.detail:
            raise ValueError("resolved Japan phrase target cannot carry failure detail")


@dataclass(frozen=True, slots=True)
class _JPPathRewriteResult:
    """Typed outcome for duplicate-label-aware text-path reconstruction."""

    root: IRNode | None
    reason_code: str | None = None
    detail: str = ""

    def __post_init__(self) -> None:
        if self.root is None:
            if not self.reason_code or not self.detail:
                raise ValueError("failed Japan path rewrite requires a named detail")
        elif self.reason_code is not None or self.detail:
            raise ValueError("successful Japan path rewrite cannot carry failure detail")



def _group_member_assessment(group_id: str, operation: LegalOperation) -> ExecutionAuthorization:
    """Ephemeral non-granting assessment bound to one admitted group member."""

    return ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="japan_operation_group_member_assessment",
        authorization_rule_id="japan.replay.operation_group.member.v1",
        owner_phase="japan.replay",
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.RECORD,
        required_proofs=(
            "japan.replay.operation_group_admission",
            "japan.replay.exact_member_operation",
        ),
        safe_default="reject_without_group_admission_and_phase_local_gate",
        forbidden_shortcuts=(
            "group_membership_as_portable_execution_authorization",
            "raw_text_as_operation_authority",
        ),
        detail={
            "frontend": "japan",
            "group_id": group_id,
            "op_id": operation.op_id,
        },
    )


def _positive_assessment(
    admission: JPReplayAdmission | None,
) -> ExecutionAuthorization:
    if admission is None:
        raise ValueError("a positive replay assessment requires a typed admission")
    return ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="japan_source_chain_validated",
        authorization_rule_id=admission.rule_id,
        owner_phase="Lower",
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.RECORD,
        validator_status="phase_local_only",
        required_proofs=(
            *admission.proof_ids,
            "japan.replay.exact_subject_operation",
            "japan.replay.exact_source_witness",
        ),
        safe_default="reject_without_exact_source_target_temporal_proofs",
        forbidden_shortcuts=(
            "checkpoint_agreement_as_replay_authority",
            "raw_text_as_operation_authority",
            "metadata_date_as_commencement_proof",
        ),
        detail={
            "frontend": "japan",
            "scope": "experimental_exact_quote",
            "admission": admission.as_dict(),
        },
    )


def _skip_recovery(_failure: ApplyFailure) -> RecoveryDecision[IRStatute]:
    return RecoveryDecision(action="skip")


def _raise_recovery(failure: ApplyFailure) -> RecoveryDecision[IRStatute]:
    return RecoveryDecision(action="raise")


__all__ = ["JPReplayAdmission", "JPReplayResult", "replay_japanese_operation"]
