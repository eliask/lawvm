"""Conservative Polish replay over the shared apply seam.

The replay lane consumes only canonical ``LegalOperation`` objects.  It never
re-parses Polish prose.  Missing targets, occupied insert slots, ambiguous text
anchors and unsupported payload shapes are typed findings and leave the input
state unchanged for that operation.
"""

# Diagnostic/migration apply lane: materializes for corpus work but does not
# make a reliance-grade legal-state mutation claim while phase-local admission
# remains in observe mode.
POLAND_REPLAY_RELIANCE_NONCLAIM = "poland_replay.apply.nonclaim.not_reliance_grade_legal_state_mutation.v1"


from dataclasses import dataclass
from dataclasses import replace
from typing import cast

from lawvm.core import tree_ops
from lawvm.core.apply_seam import (
    AppliedOp,
    ApplyProfile,
    MaterializeResult,
    apply_op,
    default_phase_local_admission,
)
from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.poland.target_resolution import (
    _APPENDIX_AMBIGUOUS_REASON,
    _APPENDIX_AMBIGUOUS_RULE_ID,
    _POSITION_INSERT_RULE_ID,
    _UNSERVED_ADDRESS_REASON,
    _UNSERVED_ADDRESS_RULE_ID,
    _appendix_path,
    _resolve_poland_address,
    _unserved_operation_addresses,
)

POLAND_REPLAY_SCHEMA = "lawvm.poland.replay.v1"
_INSERT_AFTER_REPEALED_ANCHOR_RULE_ID = "POLAND.REPLAY.INSERT_AFTER_REPEALED_ANCHOR"
_APPLY_RECEIPT_PATH_AMBIGUOUS_RULE_ID = "POLAND.REPLAY.APPLY_RECEIPT_PATH_AMBIGUOUS"


@dataclass(frozen=True, slots=True)
class PLReplayFinding:
    """Typed non-authorizing replay observation/residual."""

    rule_id: str
    op_id: str
    reason: str
    target: str
    blocking: bool = False
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not self.rule_id.strip() or not self.op_id.strip():
            raise ValueError("PLReplayFinding requires rule_id and op_id")
        if not self.reason.strip():
            raise ValueError("PLReplayFinding.reason must be non-empty")
        if self.replay_authorized:
            raise ValueError("replay findings cannot authorize replay")


@dataclass(frozen=True, slots=True)
class PLReplayStep:
    """One operation's shared apply-seam result."""

    operation: LegalOperation
    result: AppliedOp[IRNode]


@dataclass(frozen=True, slots=True)
class PLReplayResult:
    state: IRNode
    steps: tuple[PLReplayStep, ...]
    findings: tuple[PLReplayFinding, ...]
    residuals: tuple[PLReplayFinding, ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "steps", tuple(self.steps))
        object.__setattr__(self, "findings", tuple(self.findings))
        object.__setattr__(self, "residuals", tuple(self.residuals))
        if self.replay_authorized:
            raise ValueError("PLReplayResult is an evidence carrier, not a permit")


def _finding(
    op: LegalOperation,
    *,
    rule_id: str,
    reason: str,
    blocking: bool = False,
) -> PLReplayFinding:
    return PLReplayFinding(
        rule_id=rule_id,
        op_id=op.op_id,
        reason=reason,
        target=str(op.target),
        blocking=blocking,
    )


def _replace_text_once(node: IRNode, op: LegalOperation) -> tuple[IRNode, PLReplayFinding | None]:
    patch = op.text_patch
    if patch is None:
        return node, _finding(
            op,
            rule_id="POLAND.REPLAY.TEXT_PATCH_MISSING",
            reason="TEXT_PATCH operation has no typed TextPatchSpec",
            blocking=True,
        )
    needle = patch.selector.match_text
    if patch.kind is TextPatchKindEnum.APPEND and needle == "TEXT_END":
        if patch.replacement is None:
            return node, _finding(
                op,
                rule_id="POLAND.REPLAY.TEXT_REPLACEMENT_MISSING",
                reason="typed append patch has no replacement text",
                blocking=True,
            )
        return (
            IRNode(
                kind=node.kind,
                label=node.label,
                text=node.text + patch.replacement,
                attrs=dict(node.attrs),
                children=node.children,
            ),
            None,
        )
    count = node.text.count(needle)
    if count != 1:
        return node, _finding(
            op,
            rule_id="POLAND.REPLAY.TEXT_SELECTOR_CARDINALITY",
            reason=(
                "exact text selector must match exactly one occurrence in the "
                f"declared target; observed {count}"
            ),
            blocking=True,
        )
    if patch.kind is TextPatchKindEnum.DELETE:
        replacement = ""
    elif patch.kind is TextPatchKindEnum.REPLACE:
        replacement = patch.replacement
        if replacement is None:
            return node, _finding(
                op,
                rule_id="POLAND.REPLAY.TEXT_REPLACEMENT_MISSING",
                reason="typed replacement patch has no replacement text",
                blocking=True,
            )
    elif patch.kind is TextPatchKindEnum.APPEND:
        replacement = needle + (patch.replacement or "")
    else:
        return node, _finding(
            op,
            rule_id="POLAND.REPLAY.TEXT_PATCH_KIND_UNSUPPORTED",
            reason=f"unsupported typed text patch kind {patch.kind!r}",
            blocking=True,
        )
    return (
        IRNode(
            kind=node.kind,
            label=node.label,
            text=node.text.replace(needle, replacement, 1),
            attrs=dict(node.attrs),
            children=node.children,
        ),
        None,
    )


def _materialize_poland_one(before: IRNode, op: LegalOperation) -> MaterializeResult[IRNode]:
    """Apply exactly one canonical op using only tree_ops."""

    unserved = _unserved_operation_addresses(op)
    if unserved:
        return MaterializeResult[IRNode](
            new_state=before,
            applied=False,
            findings=cast(tuple[Finding, ...], tuple(
                _finding(
                    op, rule_id=_UNSERVED_ADDRESS_RULE_ID, blocking=True,
                    reason=f"{component.value} {address!s}: {_UNSERVED_ADDRESS_REASON} {address.ordinals!r}",
                )
                for component, address in unserved
            )),
        )
    if not op.target.path:
        return MaterializeResult[IRNode](
            new_state=before,
            applied=False,
            findings=cast(tuple[Finding, ...], (
                _finding(
                    op,
                    rule_id="POLAND.REPLAY.TARGET_PATH_EMPTY",
                    reason="operation target address is empty",
                    blocking=True,
                ),
            )),
        )

    target_node = tree_ops.resolve(before, op.target.path)
    if op.action is StructuralAction.REPLACE:
        if target_node is None:
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (
                    _finding(
                        op,
                        rule_id="POLAND.REPLAY.REPLACE_TARGET_ABSENT",
                        reason="declared replace target is absent; no insert recovery is allowed",
                        blocking=True,
                    ),
                )),
            )
        if op.payload is None:
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (
                    _finding(
                        op,
                        rule_id="POLAND.REPLAY.REPLACE_PAYLOAD_MISSING",
                        reason="replace operation has no typed payload",
                        blocking=True,
                    ),
                )),
            )
        if op.payload.label != target_node.label:
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (
                    _finding(
                        op,
                        rule_id="POLAND.REPLAY.REPLACE_LABEL_MISMATCH",
                        reason="replace payload label does not equal the declared target label",
                        blocking=True,
                    ),
                )),
            )
        return MaterializeResult[IRNode](new_state=tree_ops.replace_at(before, op.target.path, op.payload))

    if op.action is StructuralAction.REPEAL:
        if target_node is None:
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (
                    _finding(
                        op,
                        rule_id="POLAND.REPLAY.REPEAL_TARGET_ABSENT",
                        reason="declared repeal target is absent",
                        blocking=True,
                    ),
                )),
            )
        return MaterializeResult[IRNode](new_state=tree_ops.remove_at(before, op.target.path))

    if op.action is StructuralAction.INSERT:
        if target_node is not None:
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (
                    _finding(
                        op,
                        rule_id="POLAND.REPLAY.INSERT_TARGET_OCCUPIED",
                        reason="insert target is occupied; replacement recovery is forbidden",
                        blocking=True,
                    ),
                )),
            )
        try:
            anchor_node = _resolve_poland_address(before, op.anchor) if op.anchor is not None else None
        except tree_ops.AmbiguousLookupError:
            if op.anchor is None or not _appendix_path(op.anchor):
                raise
            return MaterializeResult[IRNode](
                new_state=before, applied=False,
                findings=cast(tuple[Finding, ...], (_finding(
                    op, rule_id=_APPENDIX_AMBIGUOUS_RULE_ID, reason=_APPENDIX_AMBIGUOUS_REASON, blocking=True,
                ),)),
            )
        if op.anchor is not None and anchor_node is None:
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (
                    _finding(
                        op,
                        rule_id="POLAND.REPLAY.INSERT_ANCHOR_ABSENT",
                        reason=(
                            "declared insert anchor is absent; a root-level insert "
                            "cannot substitute for unresolved sibling context"
                        ),
                        blocking=True,
                    ),
                )),
            )
        if op.payload is None:
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (
                    _finding(
                        op,
                        rule_id="POLAND.REPLAY.INSERT_PAYLOAD_MISSING",
                        reason="insert operation has no typed payload",
                        blocking=True,
                    ),
                )),
            )
        target_parent = op.target.parent()
        if target_parent is not None:
            parent_path = target_parent.path
        elif op.anchor is not None:
            preceding_parent = op.anchor.parent()
            parent_path = preceding_parent.path if preceding_parent is not None else ()
        else:
            parent_path = ()
        if (
            op.witness_rule_id == _POSITION_INSERT_RULE_ID and op.anchor is not None
            and target_parent is not None and target_parent not in {op.anchor, op.anchor.parent()}
        ):
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (_finding(
                    op, rule_id="POLAND.REPLAY.POSITION_PARENT_CONTRADICTION", blocking=True,
                    reason="the position anchor and declared target parent name different frames",
                ),)),
            )
        if tree_ops.resolve(before, parent_path) is None and parent_path:
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (
                    _finding(
                        op,
                        rule_id="POLAND.REPLAY.INSERT_PARENT_ABSENT",
                        reason="declared insert parent is absent",
                        blocking=True,
                    ),
                )),
            )
        if tree_ops.resolve(before, parent_path + ((str(op.payload.kind), op.payload.label or ""),)) is not None:
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (
                    _finding(
                        op,
                        rule_id="POLAND.REPLAY.INSERT_DIRECT_CHILD_OCCUPIED",
                        reason="direct insert child is occupied",
                        blocking=True,
                    ),
                )),
            )
        return MaterializeResult[IRNode](new_state=tree_ops.insert_sorted_required(before, parent_path, op.payload))

    if op.action is StructuralAction.RENUMBER:
        if target_node is None:
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (
                    _finding(
                        op,
                        rule_id="POLAND.REPLAY.RENUMBER_TARGET_ABSENT",
                        reason="declared renumber source is absent",
                        blocking=True,
                    ),
                )),
            )
        if op.destination is None:
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (
                    _finding(
                        op,
                        rule_id="POLAND.REPLAY.RENUMBER_DESTINATION_MISSING",
                        reason="renumber operation has no typed destination",
                        blocking=True,
                    ),
                )),
            )
        nested_destination = (
            len(op.destination.path) > len(op.target.path)
            and op.destination.path[: len(op.target.path)] == op.target.path
        )
        if nested_destination:
            if op.witness_rule_id != "POLAND.AST.RENUMBER_CONTENT_TO_CHILD":
                return MaterializeResult[IRNode](
                    new_state=before,
                    applied=False,
                    findings=cast(tuple[Finding, ...], (
                        _finding(
                            op,
                            rule_id="POLAND.REPLAY.NESTED_RENUMBER_UNADMITTED",
                            reason=(
                                "nested renumber destination requires the typed "
                                "content-wrap witness; generic renumber cannot "
                                "reparent a source node"
                            ),
                            blocking=True,
                        ),
                    )),
                )
            if len(op.destination.path) != len(op.target.path) + 1:
                return MaterializeResult[IRNode](
                    new_state=before,
                    applied=False,
                    findings=cast(tuple[Finding, ...], (
                        _finding(
                            op,
                            rule_id="POLAND.REPLAY.NESTED_RENUMBER_DEPTH_UNADMITTED",
                            reason="content-wrap renumber admits exactly one new child level",
                            blocking=True,
                        ),
                    )),
                )
            if tree_ops.resolve(before, op.destination.path) is not None:
                return MaterializeResult[IRNode](
                    new_state=before,
                    applied=False,
                    findings=cast(tuple[Finding, ...], (
                        _finding(
                            op,
                            rule_id="POLAND.REPLAY.RENUMBER_DESTINATION_OCCUPIED",
                            reason="renumber destination is occupied",
                            blocking=True,
                        ),
                    )),
                )
            destination_kind_name, destination_label = op.destination.path[-1]
            try:
                destination_kind = IRNodeKind(destination_kind_name)
            except ValueError:
                return MaterializeResult[IRNode](
                    new_state=before,
                    applied=False,
                    findings=cast(tuple[Finding, ...], (
                        _finding(
                            op,
                            rule_id="POLAND.REPLAY.NESTED_RENUMBER_KIND_UNADMITTED",
                            reason=(
                                "content-wrap destination kind is not a canonical IR "
                                f"kind: {destination_kind_name!r}"
                            ),
                            blocking=True,
                        ),
                    )),
                )
            facets = tuple(
                child
                for child in target_node.children
                if child.kind in (IRNodeKind.HEADING, IRNodeKind.NUM)
            )
            content_children = tuple(
                child
                for child in target_node.children
                if child.kind not in (IRNodeKind.HEADING, IRNodeKind.NUM)
            )
            wrapped = IRNode(
                kind=destination_kind,
                label=destination_label,
                text=target_node.text,
                attrs=dict(target_node.attrs),
                children=content_children,
            )
            parent = IRNode(
                kind=target_node.kind,
                label=target_node.label,
                text="",
                attrs=dict(target_node.attrs),
                children=(*facets, wrapped),
            )
            return MaterializeResult[IRNode](
                new_state=tree_ops.replace_at(before, op.target.path, parent),
            )
        if tree_ops.resolve(before, op.destination.path) is not None:
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (
                    _finding(
                        op,
                        rule_id="POLAND.REPLAY.RENUMBER_DESTINATION_OCCUPIED",
                        reason="renumber destination is occupied",
                        blocking=True,
                    ),
                )),
            )
        renamed = IRNode(
            kind=target_node.kind,
            label=op.destination.leaf_label(),
            text=target_node.text,
            attrs=dict(target_node.attrs),
            children=target_node.children,
        )
        removed = tree_ops.remove_at(before, op.target.path)
        destination_parent = op.destination.parent()
        parent_path = destination_parent.path if destination_parent is not None else ()
        return MaterializeResult[IRNode](
            new_state=tree_ops.insert_sorted_required(removed, parent_path, renamed),
        )

    if op.action is StructuralAction.TEXT_PATCH:
        if target_node is None:
            return MaterializeResult[IRNode](
                new_state=before,
                applied=False,
                findings=cast(tuple[Finding, ...], (
                    _finding(
                        op,
                        rule_id="POLAND.REPLAY.TEXT_TARGET_ABSENT",
                        reason="declared text-patch target is absent",
                        blocking=True,
                    ),
                )),
            )
        patched, finding = _replace_text_once(target_node, op)
        if finding is not None:
            return MaterializeResult[IRNode](new_state=before, applied=False, findings=cast(tuple[Finding, ...], (finding,)))
        return MaterializeResult[IRNode](new_state=tree_ops.replace_at(before, op.target.path, patched))

    return MaterializeResult[IRNode](
        new_state=before,
        applied=False,
        findings=cast(tuple[Finding, ...], (
            _finding(
                op,
                rule_id="POLAND.REPLAY.ACTION_UNSUPPORTED",
                reason=f"Polish replay v1 does not admit action {op.action.value!r}",
                blocking=True,
            ),
        )),
    )


def _poland_authorization(op: LegalOperation) -> ExecutionAuthorization | None:
    """Return a non-granting assessment for a typed lowerer product."""

    if op.source is None or not op.raw_text or op.parse_witness is None:
        return None
    return ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="typed_poland_ast_lowering_assessment",
        authorization_rule_id="POLAND.REPLAY.TYPED_AST_V1",
        owner_phase="poland.lower",
        strict_disposition="record",
        required_proofs=("typed_ast", "target_address", "payload_or_patch"),
        safe_default="execute_only_after_phase_local_gate",
        forbidden_shortcuts=(
            "oracle_text_as_replay_authority",
            "raw_clause_rescan_after_lowering",
        ),
    )


def replay_poland_operations(
    state: IRNode,
    operations: tuple[LegalOperation, ...] | list[LegalOperation],
    *,
    strict: bool = False,
) -> PLReplayResult:
    """Replay an ordered operation stream through the universal apply seam."""

    if not isinstance(state, IRNode):
        raise TypeError("replay_poland_operations state must be IRNode")
    profile: ApplyProfile[IRNode] = ApplyProfile(
        jurisdiction="poland",
        materializer=_materialize_poland_one,
        boundary_mode="block" if strict else "observe",
        closure_mode="observe",
        footprint_mode="observe",
        authorization_resolver=_poland_authorization,
        phase_local_admission_validator=default_phase_local_admission,
        phase_local_admission_mode="observe",
    )
    current = state
    steps: list[PLReplayStep] = []
    findings: list[PLReplayFinding] = []
    residuals: list[PLReplayFinding] = []
    applied_repeal_paths: set[tuple[tuple[str, str], ...]] = set()
    for operation in operations:
        recovery_finding: PLReplayFinding | None = None
        replay_operation = operation
        if (
            operation.action is StructuralAction.INSERT and operation.anchor is not None
            and not _unserved_operation_addresses(operation)
        ):
            target_parent = operation.target.parent()
            anchor_parent = operation.anchor.parent()
            same_parent = (
                (target_parent is None and anchor_parent is None)
                or (
                    anchor_parent is not None
                    and (
                        target_parent is None
                        or target_parent.path == anchor_parent.path
                    )
                )
            )
            anchor_missing = tree_ops.resolve(current, operation.anchor.path) is None
            if (
                same_parent
                and anchor_missing
                and operation.anchor.path in applied_repeal_paths
            ):
                # The source-owned operation stream proved that this exact
                # sibling anchor was removed immediately earlier in the same
                # replay sequence.  Reuse the declared target parent and the
                # ordinary sorted insert seam; do not broaden to a root
                # fallback or infer a target from raw prose.
                recovered_target = operation.target
                if target_parent is None and anchor_parent is not None:
                    # Generic Polish insertion lowering keeps the inserted
                    # leaf root-relative and carries its containing context on
                    # the typed anchor.  Once that anchor is proved to have
                    # been repealed, make the parent context explicit on the
                    # recovery operation before entering the shared seam.
                    recovered_target = replace(
                        operation.target,
                        path=anchor_parent.path + (operation.target.path[-1],),
                    )
                replay_operation = replace(
                    operation,
                    target=recovered_target,
                    anchor=None,
                )
                recovery_finding = PLReplayFinding(
                    rule_id=_INSERT_AFTER_REPEALED_ANCHOR_RULE_ID,
                    op_id=operation.op_id,
                    reason=(
                        "exact anchor was removed by an earlier applied repeal in "
                        "the same operation sequence; insertion remains scoped to "
                        "the shared declared parent"
                    ),
                    target=str(operation.target),
                    blocking=False,
                )
        try:
            applied = apply_op(
                current,
                replay_operation,
                provenance=replay_operation.source,
                profile=profile,
                source_statute=(
                    replay_operation.source.statute_id
                    if replay_operation.source is not None
                    else ""
                ),
            )
        except tree_ops.AmbiguousLookupError as exc:
            if not str(exc).startswith(
                "receipt diff path is not a unique raw occurrence:"
            ):
                raise
            source_clause = operation.raw_text
            if not source_clause and operation.source is not None:
                source_clause = operation.source.raw_text
            residual = _finding(
                operation,
                rule_id=_APPLY_RECEIPT_PATH_AMBIGUOUS_RULE_ID,
                reason=(
                    "shared apply could not produce a unique raw-path write receipt; "
                    f"{exc}; source clause: {source_clause[:300]}"
                ),
                blocking=True,
            )
            findings.append(residual)
            residuals.append(residual)
            continue
        if recovery_finding is not None:
            applied = replace(
                applied,
                findings=(*applied.findings, cast(Finding, recovery_finding)),
            )
        steps.append(PLReplayStep(operation=operation, result=applied))
        current = applied.new_state
        if operation.action is StructuralAction.REPEAL and applied.applied:
            applied_repeal_paths.add(operation.target.path)
        for item in applied.findings:
            if isinstance(item, PLReplayFinding):
                findings.append(item)
                if item.blocking:
                    residuals.append(item)
    return PLReplayResult(
        state=current,
        steps=tuple(steps),
        findings=tuple(findings),
        residuals=tuple(residuals),
    )


__all__ = [
    "PLReplayFinding",
    "PLReplayResult",
    "PLReplayStep",
    "POLAND_REPLAY_SCHEMA",
    "replay_poland_operations",
]
