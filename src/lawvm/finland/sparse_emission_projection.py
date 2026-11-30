"""Process-local expression projection custody, without replay authority.

The original sparse proof retains the applied operation.  This account adds
the actual sanitizer successor and checks the finite expression-only delta.
"""

from dataclasses import dataclass, replace
from collections.abc import Callable
from enum import StrEnum
from typing import TYPE_CHECKING

from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.phase_result import Finding
from lawvm.core.promotion_chain_carriers.state_snapshot import ImmutableIRStateSnapshot
from lawvm.core.timeline_results import (
    TimelineProjectedSparseAttributeRemoval,
    TimelineProjectedSparseNodeDelta,
    TimelineProjectedSparseOperationPair,
    TimelineParentProjectedSparseProcessAccount,
    TimelineParentProjectedSparseTargetRegion,
    TimelineParentProcessExecutionEvidence,
    TimelineParentUnresolvedMemberEmissionReason,
)
from lawvm.finland.replay_history_emission import (
    FiAppliedMemberEmissionCapture,
    FiUnassignedSparsePreserveProjection,
    FI_TIMELINE_EXPRESSION_PAYLOAD_PROJECTION_MARKER_STRIP_RULE_ID,
)
from lawvm.finland.source_model import (
    EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR,
    EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID,
)
from lawvm.finland.subsection_context_account import checked_historical_sparse_target

if TYPE_CHECKING:
    from lawvm.finland.process_result_builder import FinlandCompositionProcessEvidence


class FiSparseProjectionReason(StrEnum):
    PAIR_MISSING = "projection_pair_missing"
    ENDPOINT_MISMATCH = "projection_endpoint_mismatch"
    POLICY_UNSUPPORTED = "projection_policy_unsupported"
    DELTA_MISMATCH = "projection_delta_mismatch"
    STATE_REGION_MISMATCH = "projection_state_region_mismatch"
    POPULATION = "unsupported_population_transformation"
    HISTORICAL_CITATION_CUSTODY = "historical_citation_custody_unresolved"


@dataclass(frozen=True, slots=True)
class FiSparseProjectionResidual:
    reason: FiSparseProjectionReason | TimelineParentUnresolvedMemberEmissionReason
    path: str
    detail: str
    operation: LegalOperation | None = None
    affected_operations: tuple[LegalOperation, ...] = ()

    def findings(self, source_work_id: str) -> tuple[Finding, ...]:
        """Project known subjects without selecting a target for the residual.

        A process-wide failure retains its full typed subject population. Each
        reporting row cites an actual operation; missing subjects retain the
        unscoped obligation. Neither projection resolves the custody failure.
        """
        if not self.affected_operations:
            return (self.finding(source_work_id),)
        return tuple(
            replace(self, operation=operation).finding(source_work_id)
            for operation in self.affected_operations
        )

    def finding(self, source_work_id: str) -> Finding:
        operation = self.operation
        return Finding(
            kind="FI_SPARSE_EMISSION_CUSTODY_UNRESOLVED",
            role="obligation",
            stage="process_projection",
            source_statute=(operation.source.statute_id if operation is not None and operation.source is not None else source_work_id),
            blocking=True,
            detail={
                "rule_id": "fi.emission.sparse_custody_account.v1",
                "family": "ontology_normalization",
                "reason": self.reason.value,
                "path": self.path,
                "message": self.detail,
                "op_id": operation.op_id if operation is not None else "",
                "target_section": next((label for kind, label in operation.target.path if kind == "section"), "") if operation is not None else "",
                "source_snippet": operation.source.raw_text[:400] if operation is not None and operation.source is not None else "",
                "source_evidence_absent": operation is None or operation.source is None,
                "affected_subject_count": len(self.affected_operations),
                "authorizes_mutation": False,
            },
        )


@dataclass(frozen=True, slots=True)
class FiEmissionSanitizerPair:
    """Actual input and return retained at one sanitizer invocation."""

    candidate_operation: LegalOperation
    emitted_operation: LegalOperation
    payload_delta: TimelineProjectedSparseNodeDelta | None
    provenance_before: tuple[str, ...]
    provenance_after: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.candidate_operation) is not LegalOperation or type(self.emitted_operation) is not LegalOperation:
            raise TypeError("sanitizer pair requires exact operation endpoints")
        if self.payload_delta is not None and type(self.payload_delta) is not TimelineProjectedSparseNodeDelta:
            raise TypeError("sanitizer pair requires an exact recursive delta or absence")
        if type(self.provenance_before) is not tuple or type(self.provenance_after) is not tuple or any(type(tag) is not str for tag in (*self.provenance_before, *self.provenance_after)):
            raise TypeError("sanitizer provenance must be exact ordered text tuples")


@dataclass(frozen=True, slots=True)
class FiProjectedSparseMemberEmissionCapture:
    """The unchanged local proof and its actual non-identity successor."""

    original_capture: FiAppliedMemberEmissionCapture
    sanitizer_pair: FiEmissionSanitizerPair

    def __post_init__(self) -> None:
        if type(self.original_capture) is not FiAppliedMemberEmissionCapture:
            raise TypeError("projected sparse capture requires its actual local capture")
        if type(self.original_capture.projection) is not FiUnassignedSparsePreserveProjection:
            raise TypeError("projected sparse capture requires the exact sparse proof")
        if type(self.sanitizer_pair) is not FiEmissionSanitizerPair:
            raise TypeError("projected sparse capture requires an actual sanitizer pair")


@dataclass(frozen=True, slots=True)
class FiSparseProjectionRegion:
    capture: FiProjectedSparseMemberEmissionCapture
    storage_root_prefix: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        if type(self.capture) is not FiProjectedSparseMemberEmissionCapture:
            raise TypeError("projection region requires its exact original capture")
        if type(self.storage_root_prefix) is not tuple or any(type(step) is not tuple or len(step) != 2 or any(type(value) is not str for value in step) for step in self.storage_root_prefix):
            raise TypeError("projection region prefix requires explicit typed path steps")


@dataclass(frozen=True, slots=True)
class FiProcessEmissionProjectionAccount:
    """Complete actual call population plus original state operands."""

    pairs: tuple[FiEmissionSanitizerPair, ...]
    regions: tuple[FiSparseProjectionRegion, ...]
    before_apply_state: ImmutableIRStateSnapshot
    before_apply_revision: int
    attempted_state: ImmutableIRStateSnapshot
    attempted_revision: int
    returned_state: ImmutableIRStateSnapshot
    returned_revision: int

    def __post_init__(self) -> None:
        if type(self.pairs) is not tuple or any(type(pair) is not FiEmissionSanitizerPair for pair in self.pairs):
            raise TypeError("projection account requires exact ordered actual pairs")
        if type(self.regions) is not tuple or any(type(region) is not FiSparseProjectionRegion for region in self.regions):
            raise TypeError("projection account requires exact ordered region proposals")
        if any(type(snapshot) is not ImmutableIRStateSnapshot for snapshot in (self.before_apply_state, self.attempted_state, self.returned_state)):
            raise TypeError("projection account requires exact state snapshots")
        if any(type(revision) is not int or revision < 0 for revision in (self.before_apply_revision, self.attempted_revision, self.returned_revision)):
            raise TypeError("projection account requires nonnegative process revisions")


def original_member_capture(
    capture: FiAppliedMemberEmissionCapture | FiProjectedSparseMemberEmissionCapture,
) -> FiAppliedMemberEmissionCapture:
    if type(capture) is FiProjectedSparseMemberEmissionCapture:
        return capture.original_capture
    if type(capture) is FiAppliedMemberEmissionCapture:
        return capture
    raise TypeError("unknown member emission capture variant")


def sanitize_with_custody(
    operation: LegalOperation,
    pairs: list[FiEmissionSanitizerPair],
) -> LegalOperation:
    from lawvm.finland.replay_history_emission import sanitize_timeline_projection_operation

    emitted = sanitize_timeline_projection_operation(operation)
    pairs.append(FiEmissionSanitizerPair(
        operation,
        emitted,
        capture_node_delta(operation.payload, emitted.payload)
        if emitted is not operation and operation.payload is not None and emitted.payload is not None
        else None,
        operation.provenance_tags,
        emitted.provenance_tags,
    ))
    return emitted


def capture_node_delta(before: IRNode, after: IRNode) -> TimelineProjectedSparseNodeDelta:
    """Propose structural evidence from the actual endpoints, without permission."""
    return TimelineProjectedSparseNodeDelta(
        before_node=before,
        after_node=after,
        removed_attributes=tuple(
            TimelineProjectedSparseAttributeRemoval(name=key, original_value=before.attrs[key])
            for key in sorted(before.attrs) if key not in after.attrs
        ),
        child_deltas=tuple(capture_node_delta(a, b) for a, b in zip(before.children, after.children, strict=False)),
    )


def neutral_projection_pair(pair: FiEmissionSanitizerPair) -> TimelineProjectedSparseOperationPair:
    return TimelineProjectedSparseOperationPair(
        candidate_operation=pair.candidate_operation,
        final_operation=pair.emitted_operation,
        payload_delta=pair.payload_delta,
        provenance_before=pair.provenance_before,
        provenance_after=pair.provenance_after,
    )


def neutral_projection_account(
    account: FiProcessEmissionProjectionAccount,
    pairs: tuple[TimelineProjectedSparseOperationPair, ...],
) -> TimelineParentProjectedSparseProcessAccount:
    """Copy the proposed regions and actual operands; no validation verdict."""
    regions: list[TimelineParentProjectedSparseTargetRegion] = []
    for region in account.regions:
        pair_matches = tuple(neutral for original, neutral in zip(account.pairs, pairs, strict=True) if original is region.capture.sanitizer_pair)
        original = region.capture.original_capture
        projection = original.projection
        if type(projection) is not FiUnassignedSparsePreserveProjection:
            raise TypeError("projected capture lost its sparse projection variant")
        before_node = projection.before_target
        attempted_node = projection.after_target
        returned_node = region.capture.sanitizer_pair.emitted_operation.payload
        # Preserve a foreign or ambiguous pair as a foreign neutral occurrence.
        # The independent copy and process checks own its refusal; projection
        # must retain the region even when its join or returned node is absent.
        region_pair = (
            pair_matches[0]
            if len(pair_matches) == 1
            else neutral_projection_pair(region.capture.sanitizer_pair)
        )
        regions.append(TimelineParentProjectedSparseTargetRegion(
            operation_pair=region_pair,
            storage_path=region.storage_root_prefix + projection.target_path,
            before_node=before_node,
            attempted_node=attempted_node,
            returned_node=returned_node,
        ))
    return TimelineParentProjectedSparseProcessAccount(
        pairs=pairs,
        target_regions=tuple(regions),
        before_apply_state=account.before_apply_state,
        before_apply_revision=account.before_apply_revision,
        attempted_state=account.attempted_state,
        attempted_revision=account.attempted_revision,
        returned_state=account.returned_state,
        returned_revision=account.returned_revision,
    )


def check_projection_account_copy(
    process: "FinlandCompositionProcessEvidence",
    execution: TimelineParentProcessExecutionEvidence,
    refuse: Callable[[str, str], None],
) -> None:
    """Check every new copy field and live association against the original."""
    original = process.emission_projection_account
    neutral = execution.projected_sparse_process_account
    path = "source_terminals.projection"
    if original is None or neutral is None:
        if original is not None or neutral is not None:
            refuse(f"{path}.pairs.missing", "projection_pair_missing: original and neutral account presence differ")
        return
    if neutral.before_apply_state is not original.before_apply_state or neutral.attempted_state is not original.attempted_state or neutral.returned_state is not original.returned_state:
        refuse(f"{path}.state_regions.endpoints", "projection_endpoint_mismatch: state operand references changed")
    if (neutral.before_apply_revision, neutral.attempted_revision, neutral.returned_revision) != (original.before_apply_revision, original.attempted_revision, original.returned_revision):
        refuse(f"{path}.state_regions.revisions", "projection_state_region_mismatch: revisions changed")
    if len(original.pairs) != len(neutral.pairs):
        refuse(f"{path}.population", "projection pair population changed cardinality")
    for actual, proposed in zip(original.pairs, neutral.pairs, strict=False):
        if proposed.candidate_operation is not actual.candidate_operation or proposed.final_operation is not actual.emitted_operation:
            refuse(f"{path}.pairs.endpoints", "projection_endpoint_mismatch: actual call endpoints changed")
        if proposed.payload_delta is not actual.payload_delta or proposed.provenance_before != actual.provenance_before or proposed.provenance_after != actual.provenance_after:
            refuse(f"{path}.delta", "projection_delta_mismatch: actual recursive delta/provenance changed")
    if len(original.regions) != len(neutral.target_regions):
        refuse(f"{path}.state_regions", "projection_state_region_mismatch: region population changed cardinality")
    for actual_region, proposed_region in zip(original.regions, neutral.target_regions, strict=False):
        capture = actual_region.capture.original_capture
        pair = actual_region.capture.sanitizer_pair
        projection = capture.projection
        if type(projection) is not FiUnassignedSparsePreserveProjection:
            refuse(f"{path}.state_regions", "projection_state_region_mismatch: original region lost its sparse projection variant")
            continue
        if proposed_region.storage_path != actual_region.storage_root_prefix + projection.target_path or proposed_region.before_node is not projection.before_target or proposed_region.attempted_node is not projection.after_target or proposed_region.returned_node is not pair.emitted_operation.payload:
            refuse(f"{path}.state_regions", "projection_state_region_mismatch: original region fields changed")
        matches = tuple(proposed for actual, proposed in zip(original.pairs, neutral.pairs, strict=False) if actual is pair)
        if len(matches) != 1 or proposed_region.operation_pair is not matches[0]:
            refuse(f"{path}.pairs.endpoints", "projection_endpoint_mismatch: region pair association changed")


def _delta_witness_matches_actual(pair: FiEmissionSanitizerPair) -> bool:
    delta = pair.payload_delta
    if pair.candidate_operation is pair.emitted_operation:
        return delta is None and pair.provenance_before == pair.provenance_after == pair.candidate_operation.provenance_tags
    if delta is None or delta.before_node is not pair.candidate_operation.payload or delta.after_node is not pair.emitted_operation.payload:
        return False

    def check(current: TimelineProjectedSparseNodeDelta) -> bool:
        before, after = current.before_node, current.after_node
        if (before.kind, before.label, before.text) != (after.kind, after.label, after.text):
            return False
        marker = EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR
        expected_names = (marker,) if marker in before.attrs else ()
        if tuple(row.name for row in current.removed_attributes) != expected_names:
            return False
        if any(row.original_value != before.attrs[row.name] for row in current.removed_attributes):
            return False
        if dict(after.attrs) != {key: value for key, value in before.attrs.items() if key != marker}:
            return False
        if len(before.children) != len(after.children) or len(current.child_deltas) != len(before.children):
            return False
        return all(child.before_node is a and child.after_node is b and check(child) for child, a, b in zip(current.child_deltas, before.children, after.children, strict=True))

    return check(delta) and pair.provenance_before == pair.candidate_operation.provenance_tags and pair.provenance_after == pair.emitted_operation.provenance_tags


def projected_captures(
    captures: tuple[FiAppliedMemberEmissionCapture, ...],
    pairs: tuple[FiEmissionSanitizerPair, ...],
) -> tuple[FiAppliedMemberEmissionCapture | FiProjectedSparseMemberEmissionCapture, ...]:
    """Attach a pair to its existing capture; never recapture the successor."""
    result: list[FiAppliedMemberEmissionCapture | FiProjectedSparseMemberEmissionCapture] = []
    for capture in captures:
        matches = tuple(pair for pair in pairs if pair.candidate_operation is capture.emitted_operation)
        if len(matches) == 1 and matches[0].emitted_operation is not capture.emitted_operation and type(capture.projection) is FiUnassignedSparsePreserveProjection:
            result.append(FiProjectedSparseMemberEmissionCapture(capture, matches[0]))
        else:
            result.append(capture)
    return tuple(result)


def projection_regions(
    captures: tuple[FiAppliedMemberEmissionCapture | FiProjectedSparseMemberEmissionCapture, ...],
) -> tuple[FiSparseProjectionRegion, ...]:
    from lawvm.finland.checked_transition_history_ingress_check import (
        _finland_parent_storage_root_prefix_from_original_capture,
    )

    regions: list[FiSparseProjectionRegion] = []
    for capture in captures:
        if type(capture) is FiProjectedSparseMemberEmissionCapture:
            prefix = _finland_parent_storage_root_prefix_from_original_capture(capture.original_capture)
            if prefix is not None:
                regions.append(FiSparseProjectionRegion(capture, prefix))
    return tuple(regions)


def _expression_only_projection(node: IRNode) -> IRNode:
    """Independent finite reconstruction; permission is checked separately."""
    children = tuple(_expression_only_projection(child) for child in node.children)
    attrs = dict(node.attrs)
    attrs.pop(EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR, None)
    if attrs == node.attrs and all(a is b for a, b in zip(children, node.children, strict=True)):
        return node
    return replace(node, attrs=attrs, children=children)


def _expression_policy_holds(node: IRNode) -> bool:
    marker = EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_ATTR
    if marker in node.attrs and node.attrs[marker] != EXPRESSION_PAYLOAD_OPERATION_STRUCTURE_PROJECTION_RULE_ID:
        return False
    if "lawvm_source_positional_label" in node.attrs and node.attrs.get("lawvm_expression_payload_source_positional_witness") is not True:
        return False
    return all(_expression_policy_holds(child) for child in node.children)


def _unchanged_operation_fields(before: LegalOperation, after: LegalOperation) -> bool:
    """Include equality-excluded occurrence and scope riders explicitly."""
    return (
        replace(after, payload=before.payload, provenance_tags=before.provenance_tags) == before
        and after.producer_occurrence_derivation is before.producer_occurrence_derivation
        and after.scope_confidence is before.scope_confidence
    )


def check_finland_emission_projection(
    process: "FinlandCompositionProcessEvidence",
) -> tuple[FiSparseProjectionResidual, ...]:
    """Independently check original custody, FI permission and full state closure."""
    from lawvm.core import tree_ops
    from lawvm.finland.checked_transition_history_ingress_check import (
        _finland_parent_storage_root_prefix_from_original_capture,
        _finland_parent_unique_literal_storage_route_node,
        _finland_parent_unassigned_sparse_rows_project_carried_slots,
        finland_parent_unassigned_sparse_subsection_member_emission_profile_supported,
    )
    from lawvm.finland.replay_history_emission import (
        _expression_payload_projection_is_proved,
        _unassigned_sparse_preserve_projection_is_proved,
    )
    from lawvm.finland.source_normalize import strip_fi_projection_markers
    from lawvm.finland.sparse_source_lo_transport import recheck_sparse_source_lo_transport

    residuals: list[FiSparseProjectionResidual] = []
    affected: list[LegalOperation] = []
    # Preserve every known occurrence, including unjoined and rejected lanes;
    # the projected subset is not the affected population of a state failure.
    for rop in (*process.resolved_operations, *(m.rop for m in process.applied_members), *(m.source_rop for m in process.applied_members if m.source_rop is not None)):
        if rop.op.lo is not None and not any(rop.op.lo is op for op in affected):
            affected.append(rop.op.lo)
    for operation in (*process.candidate_admission.input_items, *process.candidate_admission.accepted_items, *(r.item for r in process.candidate_admission.rejected_items), *process.emitted_operations):
        if not any(operation is op for op in affected):
            affected.append(operation)
    affected_operations = tuple(affected)

    def refuse(reason: FiSparseProjectionReason | TimelineParentUnresolvedMemberEmissionReason, path: str, detail: str, operation: LegalOperation | None = None) -> None:
        residuals.append(FiSparseProjectionResidual(
            reason, f"projection.{path}", detail, operation,
            (operation,) if operation is not None else affected_operations,
        ))

    def same(left: tuple[LegalOperation, ...], right: tuple[LegalOperation, ...]) -> bool:
        return len(left) == len(right) and all(a is b for a, b in zip(left, right, strict=True))

    wrappers = tuple(c for c in process.member_emission_captures if type(c) is FiProjectedSparseMemberEmissionCapture)
    for member in process.applied_members:
        completeness = member.rop.payload_completeness
        if completeness is None or "unassigned_sparse_payload_slots" not in completeness.reasons:
            continue
        captures = tuple(c for c in process.member_emission_captures if original_member_capture(c).applied_member is member)
        source = member.source_rop
        if not captures and source is not None and source.target_version_statute_id is not None:
            authored = source.resolved_target_address
            target = checked_historical_sparse_target(member)
            if authored is not None and target is not None and target != authored.path:
                path = "/".join(f"{kind}:{label}" for kind, label in target)
                refuse(
                    FiSparseProjectionReason.HISTORICAL_CITATION_CUSTODY,
                    "capture.historical_citation",
                    f"Finnish replay resolved {path} using its local insertion record for {source.target_version_statute_id}. "
                    "Checked dated history still needs source evidence that the replacement cites that insertion "
                    "and that the insertion was effective earlier.",
                    member.rop.op.lo,
                )
                continue
        if len(captures) != 1:
            refuse(
                TimelineParentUnresolvedMemberEmissionReason.ABSENT_ORIGINALS if not captures else TimelineParentUnresolvedMemberEmissionReason.AMBIGUOUS_OCCURRENCE_JOIN,
                "capture",
                "sparse applied member lacks exactly one original producer capture; retain its full unjoined population",
                member.rop.op.lo,
            )
    account = process.emission_projection_account
    if account is None:
        if wrappers or not same(process.candidate_admission.accepted_items, process.emitted_operations):
            refuse(FiSparseProjectionReason.PAIR_MISSING, "pairs.missing", "actual sanitizer call population is absent")
        return tuple(residuals)
    pairs = account.pairs
    inputs = tuple(pair.candidate_operation for pair in pairs)
    outputs = tuple(pair.emitted_operation for pair in pairs)
    if len(pairs) < len(process.candidate_admission.accepted_items):
        refuse(FiSparseProjectionReason.PAIR_MISSING, "pairs.missing", "an accepted occurrence, including identity, lacks its actual pair")
    if not same(inputs, process.candidate_admission.accepted_items) or not same(outputs, process.emitted_operations):
        refuse(FiSparseProjectionReason.POPULATION, "population", "pair inputs/outputs differ from ordered accepted/final occurrences")
    if len({id(op) for op in inputs}) != len(inputs) or len({id(op) for op in outputs}) != len(outputs):
        refuse(FiSparseProjectionReason.ENDPOINT_MISMATCH, "pairs.endpoints", "pair endpoints repeat actual occurrences")
    if any(any(pair.candidate_operation is rejected.item for rejected in process.candidate_admission.rejected_items) for pair in pairs):
        refuse(FiSparseProjectionReason.POPULATION, "population", "rejected candidate has a final-output pair")
    for pair in pairs:
        before, after = pair.candidate_operation, pair.emitted_operation
        if not _delta_witness_matches_actual(pair):
            refuse(FiSparseProjectionReason.DELTA_MISMATCH, "delta", "retained recursive delta/provenance differs from actual permitted endpoints", before)
        if before is after:
            continue
        joined = tuple(c for c in wrappers if c.sanitizer_pair is pair and c.original_capture.emitted_operation is before)
        if len(joined) != 1:
            refuse(FiSparseProjectionReason.ENDPOINT_MISMATCH, "pairs.endpoints", "non-identity pair lacks one exact original sparse capture", before)
            continue
        capture = joined[0].original_capture
        projection = capture.projection
        if type(projection) is not FiUnassignedSparsePreserveProjection:
            refuse(FiSparseProjectionReason.POLICY_UNSUPPORTED, "policy", "projected capture lost its sparse projection", before)
            continue
        member = capture.applied_member
        if sum(m is member for m in process.applied_members) != 1:
            refuse(FiSparseProjectionReason.ENDPOINT_MISMATCH, "pairs.endpoints", "capture member does not belong uniquely to this process", before)
            continue
        if member.source_rop is None or member.source_rop.source_lo_transport is None:
            refuse(FiSparseProjectionReason.POLICY_UNSUPPORTED, "policy.source_lo_transport", "projected sparse capture lacks its original source-LO transport proof", before)
        else:
            transport = member.source_rop.source_lo_transport
            checked_transport = recheck_sparse_source_lo_transport(transport, member=member)
            if not checked_transport.accounted or transport.transported_operation is not capture.source_operation or member.rop.source_lo_transport is not transport:
                refuse(FiSparseProjectionReason.POLICY_UNSUPPORTED, "policy.source_lo_transport", "source-owned LO transport no longer joins the original preparation and source/normalized occurrences", before)
        for name, rop in (("source_scope", member.source_rop), ("normalized_scope", member.rop)):
            if not finland_parent_unassigned_sparse_subsection_member_emission_profile_supported(rop):
                refuse(FiSparseProjectionReason.POLICY_UNSUPPORTED, f"policy.{name}", "original operation fails the bounded sparse profile", before)
        exact = member.exact_target_state
        prefix = _finland_parent_storage_root_prefix_from_original_capture(capture)
        if exact is None or prefix is None:
            refuse(FiSparseProjectionReason.STATE_REGION_MISMATCH, "state_regions.storage_route", "original capture has no exact storage route", before)
            continue
        proved = _unassigned_sparse_preserve_projection_is_proved(member.rop, member, target_path=exact.path, path_state=exact)
        rows_ok, rows_detail = _finland_parent_unassigned_sparse_rows_project_carried_slots(capture, projection, storage_root_prefix=prefix)
        if proved != projection or not rows_ok or capture.source_operation.payload != capture.normalized_operation.payload or before.payload != capture.normalized_operation.payload:
            refuse(FiSparseProjectionReason.POLICY_UNSUPPORTED, "policy.source_proof", rows_detail or "original full-IR sparse proof does not hold on the candidate", before)
        if before.payload is None or after.payload is None:
            refuse(FiSparseProjectionReason.DELTA_MISMATCH, "delta.payload", "projection requires both complete payload operands", before)
            continue
        if not _expression_payload_projection_is_proved(member.rop, exact.after_node, canonical_payload=capture.normalized_operation.payload) or not _expression_policy_holds(before.payload):
            refuse(FiSparseProjectionReason.POLICY_UNSUPPORTED, "policy", "original source/export proof or expression-only marker permission fails", before)
        expected = _expression_only_projection(before.payload)
        if expected == before.payload or expected != after.payload:
            refuse(FiSparseProjectionReason.DELTA_MISMATCH, "delta.payload", "recursive payload delta is not exactly the registered expression-marker removal", before)
        projection = strip_fi_projection_markers(before.payload)
        if projection.native_changed or projection.node != expected:
            refuse(FiSparseProjectionReason.POLICY_UNSUPPORTED, "policy", "native or mixed sanitizer changes are unsupported", before)
        if not _unchanged_operation_fields(before, after):
            refuse(FiSparseProjectionReason.DELTA_MISMATCH, "delta.operation_riders", "an operation field outside payload/provenance changed", before)
        expected_tags = tuple(dict.fromkeys((*before.provenance_tags, FI_TIMELINE_EXPRESSION_PAYLOAD_PROJECTION_MARKER_STRIP_RULE_ID)))
        if after.provenance_tags != expected_tags:
            refuse(FiSparseProjectionReason.DELTA_MISMATCH, "delta.provenance", "provenance is not the incumbent ordered expression-strip update", before)
    for wrapper in wrappers:
        if sum(pair is wrapper.sanitizer_pair for pair in pairs) != 1:
            refuse(FiSparseProjectionReason.ENDPOINT_MISMATCH, "pairs.endpoints", "capture references a foreign or duplicated actual pair", wrapper.original_capture.emitted_operation)
    if account.before_apply_state is not process.before_apply_state or account.attempted_state is not process.attempted_state or account.returned_state is not process.returned_state:
        refuse(FiSparseProjectionReason.ENDPOINT_MISMATCH, "state_regions.endpoints", "projection snapshots are not the actual process operands")
    if (account.before_apply_revision, account.attempted_revision, account.returned_revision) != (process.before_apply_revision, process.attempted_revision, process.returned_revision) or account.attempted_revision != account.returned_revision:
        refuse(FiSparseProjectionReason.STATE_REGION_MISMATCH, "state_regions.revisions", "projection changed or detached process revisions")
    if not wrappers and all(pair.candidate_operation is pair.emitted_operation for pair in pairs):
        # Direct identity evidence retains the incumbent whole-state equality.
        if not process.attempted_state.same_canonical_tree(process.returned_state):
            refuse(FiSparseProjectionReason.STATE_REGION_MISMATCH, "state_regions.returned_body", "identity pairs cannot explain a changed returned state")
        return tuple(residuals)
    before_tree = process.before_apply_state.to_ir_node()
    attempted = process.attempted_state.to_ir_node()
    returned = process.returned_state.to_ir_node()
    if _expression_only_projection(before_tree) != before_tree or strip_fi_projection_markers(before_tree).node != before_tree:
        refuse(FiSparseProjectionReason.STATE_REGION_MISMATCH, "state_regions.before_apply_fixed_point", "before-apply state is not a fixed point of the projection")
    if len(account.regions) != len(wrappers) or any(sum(region.capture is wrapper for region in account.regions) != 1 for wrapper in wrappers):
        refuse(FiSparseProjectionReason.STATE_REGION_MISMATCH, "state_regions", "region population does not biject with non-identity sparse captures")
    paths: list[tuple[tuple[str, str], ...]] = []
    reconstructed = attempted
    for region in account.regions:
        wrapper = region.capture
        if not any(wrapper is item for item in wrappers):
            refuse(FiSparseProjectionReason.ENDPOINT_MISMATCH, "state_regions.endpoints", "region belongs to a foreign capture")
            continue
        capture = wrapper.original_capture
        pair = wrapper.sanitizer_pair
        projection = capture.projection
        if type(projection) is not FiUnassignedSparsePreserveProjection:
            refuse(FiSparseProjectionReason.POLICY_UNSUPPORTED, "state_regions.projection", "projected capture lost its sparse projection", pair.candidate_operation)
            continue
        path = region.storage_root_prefix + projection.target_path
        if _finland_parent_storage_root_prefix_from_original_capture(capture) != region.storage_root_prefix:
            refuse(FiSparseProjectionReason.STATE_REGION_MISMATCH, "state_regions.storage_route", "region prefix differs from original proved route", pair.candidate_operation)
            continue
        if any(path[:len(old)] == old or old[:len(path)] == path for old in paths):
            refuse(FiSparseProjectionReason.STATE_REGION_MISMATCH, "state_regions.overlap", "regions overlap or repeat", pair.candidate_operation)
            continue
        paths.append(path)
        landed = _finland_parent_unique_literal_storage_route_node(attempted, path, storage_root_prefix=region.storage_root_prefix)
        final = _finland_parent_unique_literal_storage_route_node(returned, path, storage_root_prefix=region.storage_root_prefix)
        if landed is None or landed != pair.candidate_operation.payload or landed != projection.after_target or final is None or final != pair.emitted_operation.payload:
            refuse(FiSparseProjectionReason.STATE_REGION_MISMATCH, "state_regions.landed_target", "attempted/final target does not equal its original candidate/successor", pair.candidate_operation)
            continue
        past_member = False
        for member in process.applied_members:
            if member is capture.applied_member:
                past_member = True
                continue
            if not past_member:
                continue
            receipt = member.write_receipt
            if receipt is None:
                refuse(FiSparseProjectionReason.STATE_REGION_MISMATCH, "state_regions.intervening_write", "later member lacks its write receipt", pair.candidate_operation)
                continue
            writes = (*receipt.created_paths, *receipt.replaced_paths, *receipt.removed_paths, *receipt.consumed_paths, *(p for ends in receipt.renumbered_paths for p in ends))
            canonical = projection.target_path
            if any(p[:len(canonical)] == canonical or canonical[:len(p)] == p or p[:len(path)] == path or path[:len(p)] == p for p in writes):
                refuse(FiSparseProjectionReason.STATE_REGION_MISMATCH, "state_regions.intervening_write", "a later write intersects a projected target", pair.candidate_operation)
        if pair.emitted_operation.payload is not None:
            reconstructed = tree_ops.replace_at_required(reconstructed, path, pair.emitted_operation.payload)
    if reconstructed != returned:
        refuse(FiSparseProjectionReason.STATE_REGION_MISMATCH, "state_regions.untargeted_delta", "target-region replacement does not reproduce the entire returned tree")
    if _expression_only_projection(attempted) != returned or strip_fi_projection_markers(attempted).node != returned:
        refuse(FiSparseProjectionReason.STATE_REGION_MISMATCH, "state_regions.returned_body", "returned tree differs from the permitted whole-state projection")
    return tuple(residuals)


def emission_projection_findings(
    process: "FinlandCompositionProcessEvidence", source_work_id: str,
) -> tuple[Finding, ...]:
    """Transport checked custody residuals into the process finding ledger."""
    return tuple(
        finding
        for residual in check_finland_emission_projection(process)
        for finding in residual.findings(source_work_id)
    )
