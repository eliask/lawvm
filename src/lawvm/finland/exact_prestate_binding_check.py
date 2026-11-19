"""Independent checker for Finland exact-prestate binding accounts.

The detached path checks every retained row and root without importing the
producer's enumerator, binder, or root helpers.  When the ephemeral immutable
prestate snapshot is supplied, the checker reconstructs the complete closed
body denominator from ``IRNode`` primitives and compares every row, terminal,
selection, envelope, and root.  The snapshot is checker input only; it is not
stored on the binding account.
"""


from dataclasses import dataclass

from lawvm.core.ir import IRNode
from lawvm.core.occupancy import OccupancyClass, OccupancyPolicy
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    ImmutableIRStateSnapshot,
    IRStateSnapshotError,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.finland.exact_prestate_binding import (
    FINLAND_EXACT_PRESTATE_BINDING_RULE_ID,
    FINLAND_EXACT_PRESTATE_CLOSED_PROFILE_NONCLAIMS,
    FINLAND_EXACT_PRESTATE_PROFILE_ID,
    FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS,
    FinlandExactPrestateBinding,
    FinlandExactPrestateBindingTerminal,
    FinlandExactPrestateEligibilityTerminal,
    FinlandExactPrestateEnvelopeUniverse,
    FinlandExactPrestateOccupancyProfile,
    FinlandExactPrestatePlanningEnvelope,
    FinlandPlannedExactSectionReplaceSubject,
    FinlandExactPrestateScopeDisposition,
    FinlandExactPrestateScopeProfile,
    FinlandExactPrestateTargetKindDisposition,
    FinlandExactPrestateTargetKindProfile,
    FinlandExactPrestateTargetPredicateDisposition,
    FinlandPlanEquivalentCandidate,
    FinlandExactPrestateSectionLabel,
    FinlandSnapshotLocalPathStep,
    FinlandSnapshotLocalCoordinateStep,
)
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.scoped_section_resolver import (
    is_checked_whole_section_path,
    is_statute_body_section,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

_BINDING_DOMAIN = "fi.exact_prestate_binding.v4"
_CANDIDATE_DOMAIN = "fi.exact_prestate_plan_equivalent_candidate.v4"
_OCCUPANCY_DOMAIN = "fi.exact_prestate_occupancy_fact.v3"
_ENVELOPE_DOMAIN = "fi.exact_prestate_planning_envelope.v3"
_ZERO_HASH = "sha256:" + ("00" * 32)

def finland_exact_prestate_candidate_matches_declared_target(
    *,
    canonical_address: tuple[tuple[str, str], ...] | None,
    declared_target_path: tuple[tuple[str, str], ...],
) -> bool:
    """Producer-facing exact-target relation owned by the binding checker.

    The closed profile declares one root or chapter-scoped section. A candidate is
    exact only when its complete normalized canonical address equals that
    declaration.  The transparent-wrapper policy is closed separately; an
    address-bearing ancestor therefore remains part of ``canonical_address``.
    """

    if not is_checked_whole_section_path(declared_target_path):
        raise ValueError(
            "closed exact-prestate relation requires one declared section target"
        )
    if canonical_address is None:
        return False
    if type(canonical_address) is not tuple or not canonical_address:
        raise ValueError("candidate canonical address must be a non-empty tuple")
    for step in canonical_address:
        if (
            type(step) is not tuple
            or len(step) != 2
            or type(step[0]) is not str
            or type(step[1]) is not str
            or not step[0].strip()
            or step[0] != step[0].strip()
            or not step[1].strip()
            or step[1] != step[1].strip()
        ):
            raise ValueError("candidate canonical address is not normalized")
    return canonical_address == declared_target_path


def _candidate_address_joins_declared_target(
    *,
    canonical_address: tuple[tuple[str, str], ...] | None,
    declared_target_path: tuple[tuple[str, str], ...],
) -> bool:
    """Independently reconstruct the producer-facing exact-target relation."""

    return (
        is_checked_whole_section_path(declared_target_path)
        and canonical_address == declared_target_path
    )


def recompute_finland_exact_prestate_operation_identity(
    subject: FinlandPlannedExactSectionReplaceSubject,
) -> str:
    """Recompute operation identity from the planned exact subject."""

    return leaf_hash(
        "fi.exact_prestate_operation_identity.v2",
        {
            "subject_root": subject.subject_root,
            "plan_member_ref": subject.plan_member.member_ref,
            "occurrence_id": subject.compiled_occurrence.occurrence_id,
            "replace_action_root": subject.construction.replace_action_root,
            "target": {
                "root": subject.target.address.root,
                "path": [list(step) for step in subject.target.address.path],
                "ordinals": [
                    list(pair) for pair in subject.target.address.ordinals
                ],
                "special": (
                    subject.target.address.special.value
                    if subject.target.address.special is not None
                    else None
                ),
            },
        },
    )


def recompute_finland_exact_prestate_transaction_identity(
    *,
    subject: FinlandPlannedExactSectionReplaceSubject,
    state_revision: int,
    prestate_snapshot_root: str,
    attempt_order: int,
) -> str:
    """Recompute transaction identity from typed binding coordinates."""

    return leaf_hash(
        "fi.exact_prestate_transaction_identity.v2",
        {
            "subject_root": subject.subject_root,
            "transition_instant": subject.transition_instant,
            "state_revision": state_revision,
            "prestate_snapshot_root": prestate_snapshot_root,
            "attempt_order": attempt_order,
        },
    )


def _require_hash(value: object, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{field_name} must be a sha256 digest")
    if any(char not in "0123456789abcdef" for char in value[7:]):
        raise ValueError(f"{field_name} must be a sha256 digest")
    return value


def _path_json(
    path: tuple[tuple[str, str], ...] | None,
) -> list[list[str]] | None:
    if path is None:
        return None
    return [list(step) for step in path]


def _coordinate_json(
    coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
) -> list[dict[str, JsonValue]]:
    return [
        {
            "kind": step.kind,
            "label": step.label.value,
            "sibling_ordinal": step.sibling_ordinal,
        }
        for step in coordinate
    ]


def _envelope_root(envelope: FinlandExactPrestatePlanningEnvelope) -> str:
    """Checker-owned envelope recipe; this does not call the producer root."""

    return leaf_hash(
        _ENVELOPE_DOMAIN,
        {
            "profile_id": FINLAND_EXACT_PRESTATE_PROFILE_ID,
            "subject_root": envelope.subject.subject_root,
            "affected_work_id": envelope.affected_work_id,
            "member_identity": envelope.member_identity,
            "member_effect_root": envelope.member_effect_root,
            "operation_identity": envelope.operation_identity,
            "declared_target_path": _path_json(envelope.declared_target_path),
            "prestate_snapshot_root": envelope.prestate_snapshot_root,
            "prestate_node_count": envelope.prestate_node_count,
            "universe": envelope.universe.value,
            "target_kind_profile": envelope.target_kind_profile.value,
            "scope_profile": envelope.scope_profile.value,
            "occupancy_profile": envelope.occupancy_profile.value,
            "target_label": envelope.target_label,
            "nonclaims": FINLAND_EXACT_PRESTATE_CLOSED_PROFILE_NONCLAIMS,
        },
    )


def _candidate_root_from_fields(
    *,
    section_label: FinlandExactPrestateSectionLabel,
    declared_target_path: tuple[tuple[str, str], ...],
    resolved_path: tuple[tuple[str, str], ...] | None,
    target_subtree_root: str,
    prestate_snapshot_root: str,
    planning_envelope_root: str,
    snapshot_local_coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
    target_kind_disposition: FinlandExactPrestateTargetKindDisposition,
    scope_disposition: FinlandExactPrestateScopeDisposition,
    source_target_predicate_disposition: FinlandExactPrestateTargetPredicateDisposition,
    eligibility_terminal: FinlandExactPrestateEligibilityTerminal,
    eligibility_reason: str,
) -> str:
    _require_hash(target_subtree_root, "target_subtree_root")
    _require_hash(prestate_snapshot_root, "prestate_snapshot_root")
    _require_hash(planning_envelope_root, "planning_envelope_root")
    if type(section_label) is not FinlandExactPrestateSectionLabel:
        raise TypeError("section_label must be exactly typed")
    return leaf_hash(
        _CANDIDATE_DOMAIN,
        {
            "profile_id": FINLAND_EXACT_PRESTATE_PROFILE_ID,
            "label": section_label.value,
            "declared_target_path": _path_json(declared_target_path),
            "resolved_path": _path_json(resolved_path),
            "target_subtree_root": target_subtree_root,
            "prestate_snapshot_root": prestate_snapshot_root,
            "planning_envelope_root": planning_envelope_root,
            "snapshot_local_coordinate": _coordinate_json(snapshot_local_coordinate),
            "target_kind_disposition": target_kind_disposition.value,
            "scope_disposition": scope_disposition.value,
            "source_target_predicate_disposition": (
                source_target_predicate_disposition.value
            ),
            "eligibility_terminal": eligibility_terminal.value,
            "eligibility_reason": eligibility_reason,
            "plan_equivalence": "closed_replace_node_target",
        },
    )


def _candidate_root(candidate: FinlandPlanEquivalentCandidate) -> str:
    """Checker-owned candidate-row recipe, including exact prestate root."""

    return _candidate_root_from_fields(
        section_label=candidate.section_label,
        declared_target_path=candidate.declared_target_path,
        resolved_path=candidate.resolved_path,
        target_subtree_root=candidate.target_subtree_root,
        prestate_snapshot_root=candidate.prestate_snapshot_root,
        planning_envelope_root=candidate.planning_envelope_root,
        snapshot_local_coordinate=candidate.snapshot_local_coordinate,
        target_kind_disposition=candidate.target_kind_disposition,
        scope_disposition=candidate.scope_disposition,
        source_target_predicate_disposition=candidate.source_target_predicate_disposition,
        eligibility_terminal=candidate.eligibility_terminal,
        eligibility_reason=candidate.eligibility_reason,
    )


def _occupancy_root(
    *,
    label: str,
    affected_work_id: str,
    occupancy_class: OccupancyClass,
    resolved_path: tuple[tuple[str, str], ...],
) -> str:
    policy = OccupancyPolicy.same_slot_replace()
    return leaf_hash(
        _OCCUPANCY_DOMAIN,
        {
            "label": label,
            "affected_work_id": affected_work_id,
            "occupancy_class": occupancy_class.value,
            "resolved_path": _path_json(resolved_path),
            "primary_expected_from": sorted(
                item.value for item in policy.primary_expected_from
            ),
            "allowed_from": sorted(item.value for item in policy.allowed_from),
            "result": policy.result.value,
        },
    )


def recompute_finland_exact_prestate_binding_root(
    binding: FinlandExactPrestateBinding,
) -> str:
    """Recompute the binding root with checker-local root semantics."""

    if type(binding) is not FinlandExactPrestateBinding:
        raise TypeError("binding must be exactly FinlandExactPrestateBinding")
    return leaf_hash(
        _BINDING_DOMAIN,
        {
            "profile_id": FINLAND_EXACT_PRESTATE_PROFILE_ID,
            "subject_root": binding.subject.subject_root,
            "transition_instant": binding.subject.transition_instant,
            "label": binding.label,
            "member_identity": binding.member_identity,
            "member_effect_root": binding.member_effect_root,
            "affected_work_id": binding.affected_work_id,
            "attempt_order": binding.attempt_order,
            "state_revision": binding.state_revision,
            "prestate_snapshot_root": binding.prestate_snapshot_root,
            "prestate_node_count": binding.prestate_node_count,
            "planning_envelope_root": (
                None
                if binding.planning_envelope is None
                else binding.planning_envelope.envelope_root
            ),
            "declared_target_path": _path_json(binding.declared_target_path),
            "candidate_roots": [
                candidate.candidate_root for candidate in binding.candidate_population
            ],
            "selected_candidate_root": (
                None
                if binding.selected_candidate is None
                else binding.selected_candidate.candidate_root
            ),
            "occupancy_root": binding.occupancy_root,
            "operation_identity": binding.operation_identity,
            "transaction_identity": binding.transaction_identity,
            "branch_provenance": binding.branch_provenance,
            "terminal": binding.terminal.value,
            "detail": binding.detail,
            "rule_id": FINLAND_EXACT_PRESTATE_BINDING_RULE_ID,
        },
    )


@dataclass(frozen=True, slots=True)
class _ExpectedCandidateFacts:
    section_label: FinlandExactPrestateSectionLabel
    resolved_path: tuple[tuple[str, str], ...] | None
    target_subtree_root: str
    planning_envelope_root: str
    occupancy_class: OccupancyClass
    snapshot_local_coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...]
    target_kind_disposition: FinlandExactPrestateTargetKindDisposition
    scope_disposition: FinlandExactPrestateScopeDisposition
    source_target_predicate_disposition: FinlandExactPrestateTargetPredicateDisposition
    eligibility_terminal: FinlandExactPrestateEligibilityTerminal
    eligibility_reason: str
    candidate_root: str


def _section_occurrences(
    root: IRNode,
) -> list[
    tuple[
        tuple[FinlandSnapshotLocalPathStep, ...],
        IRNode,
        tuple[FinlandSnapshotLocalCoordinateStep, ...],
    ]
]:
    """Independently enumerate every section in the complete body envelope."""

    if type(root) is not IRNode:
        raise TypeError("checker snapshot root must be exactly IRNode")
    rows: list[
        tuple[
            tuple[FinlandSnapshotLocalPathStep, ...],
            IRNode,
            tuple[FinlandSnapshotLocalCoordinateStep, ...],
        ]
    ] = []

    def _walk(
        node: IRNode,
        path: tuple[FinlandSnapshotLocalPathStep, ...],
        coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
    ) -> None:
        kind = node.kind.value if type(node.kind) is IRNodeKind else str(node.kind)
        if kind == "section":
            rows.append((path, node, coordinate))
        sibling_counts: dict[FinlandSnapshotLocalPathStep, int] = {}
        for child in node.children:
            child_kind = (
                child.kind.value if type(child.kind) is IRNodeKind else str(child.kind)
            )
            child_label = FinlandExactPrestateSectionLabel(child.label)
            sibling_key = FinlandSnapshotLocalPathStep(
                kind=child_kind,
                label=child_label,
            )
            ordinal = sibling_counts.get(sibling_key, 0) + 1
            sibling_counts[sibling_key] = ordinal
            _walk(
                child,
                path + (sibling_key,),
                coordinate
                + (
                    FinlandSnapshotLocalCoordinateStep(
                        kind=child_kind,
                        label=child_label,
                        sibling_ordinal=ordinal,
                    ),
                ),
            )

    root_kind = root.kind.value if type(root.kind) is IRNodeKind else str(root.kind)
    if root_kind == "body":
        _walk(root, (), ())
    else:
        _walk(
            root,
            (
                FinlandSnapshotLocalPathStep(
                    kind=root_kind,
                    label=FinlandExactPrestateSectionLabel(root.label),
                ),
            ),
            (
                FinlandSnapshotLocalCoordinateStep(
                    kind=root_kind,
                    label=FinlandExactPrestateSectionLabel(root.label),
                    sibling_ordinal=1,
                ),
            ),
        )
    return rows


def _capture_target(node: IRNode) -> tuple[str, OccupancyClass, str]:
    try:
        snapshot = ImmutableIRStateSnapshot(exclusively_owned_root=node)
    except (IRStateSnapshotError, TypeError, ValueError) as error:
        detail = str(error)
        return (
            _ZERO_HASH,
            OccupancyClass.ABSENT,
            detail[:200] if detail else "section subtree snapshot is unavailable",
        )
    return snapshot.snapshot_root, OccupancyClass.SUBSTANTIVE, ""


def _legal_path_from_snapshot(
    path: tuple[FinlandSnapshotLocalPathStep, ...],
) -> tuple[tuple[str, str], ...] | None:
    projected: list[tuple[str, str]] = []
    for step in path:
        if step.kind in FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS:
            continue
        if not step.label.has_legal_target_text:
            return None
        label = step.label.value
        if label is None:
            return None
        projected.append((step.kind, label))
    return tuple(projected) if projected else None


def _legal_path_from_coordinate(
    coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
) -> tuple[tuple[str, str], ...] | None:
    projected: list[tuple[str, str]] = []
    for step in coordinate:
        if step.kind in FINLAND_EXACT_PRESTATE_TRANSPARENT_WRAPPER_KINDS:
            continue
        if not step.label.has_legal_target_text:
            return None
        label = step.label.value
        if label is None:
            return None
        projected.append((step.kind, label))
    return tuple(projected) if projected else None


def _snapshot_path_from_coordinate(
    root: IRNode,
    coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
) -> tuple[FinlandSnapshotLocalPathStep, ...] | None:
    """Walk snapshot IR along a snapshot-local coordinate."""

    if type(root) is not IRNode:
        raise TypeError("checker snapshot root must be exactly IRNode")
    if not coordinate:
        return None

    path: list[FinlandSnapshotLocalPathStep] = []
    node = root
    root_kind = root.kind.value if type(root.kind) is IRNodeKind else str(root.kind)
    coord_index = 0
    if root_kind != "body":
        first = coordinate[0]
        node_kind = node.kind.value if type(node.kind) is IRNodeKind else str(node.kind)
        node_label = FinlandExactPrestateSectionLabel(node.label)
        if (
            first.kind != node_kind
            or first.label != node_label
            or first.sibling_ordinal != 1
        ):
            return None
        path.append(FinlandSnapshotLocalPathStep(kind=node_kind, label=node_label))
        coord_index = 1

    for step in coordinate[coord_index:]:
        sibling_counts: dict[FinlandSnapshotLocalPathStep, int] = {}
        matched: IRNode | None = None
        for child in node.children:
            child_kind = (
                child.kind.value if type(child.kind) is IRNodeKind else str(child.kind)
            )
            child_label = FinlandExactPrestateSectionLabel(child.label)
            sibling_key = FinlandSnapshotLocalPathStep(
                kind=child_kind,
                label=child_label,
            )
            ordinal = sibling_counts.get(sibling_key, 0) + 1
            sibling_counts[sibling_key] = ordinal
            if (
                step.kind == child_kind
                and step.label == child_label
                and step.sibling_ordinal == ordinal
            ):
                matched = child
                path.append(sibling_key)
                break
        if matched is None:
            return None
        node = matched
    return tuple(path)


def _resolved_legal_path_from_snapshot_coordinate(
    root: IRNode,
    coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
) -> tuple[tuple[str, str], ...] | None:
    snapshot_path = _snapshot_path_from_coordinate(root, coordinate)
    if snapshot_path is None:
        return None
    return _legal_path_from_snapshot(snapshot_path)


def _require_candidate_resolved_path_joins_coordinate(
    *,
    resolved_path: tuple[tuple[str, str], ...] | None,
    coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
    snapshot_root: IRNode | None,
) -> None:
    if snapshot_root is not None:
        derived = _resolved_legal_path_from_snapshot_coordinate(
            snapshot_root,
            coordinate,
        )
    else:
        derived = _legal_path_from_coordinate(coordinate)
    if derived != resolved_path:
        raise ValueError(
            "candidate resolved path does not join snapshot-local coordinate"
        )


def _expected_candidate(
    *,
    section_label: FinlandExactPrestateSectionLabel,
    declared_target_path: tuple[tuple[str, str], ...],
    resolved_path: tuple[tuple[str, str], ...] | None,
    target_subtree_root: str,
    prestate_snapshot_root: str,
    planning_envelope_root: str,
    occupancy_class: OccupancyClass,
    coordinate: tuple[FinlandSnapshotLocalCoordinateStep, ...],
    unavailable_detail: str,
) -> _ExpectedCandidateFacts:
    label_matches = section_label.value == declared_target_path[-1][1]
    exact_match = finland_exact_prestate_candidate_matches_declared_target(
        canonical_address=resolved_path,
        declared_target_path=declared_target_path,
    )
    if label_matches and resolved_path is None:
        eligibility = FinlandExactPrestateEligibilityTerminal.UNAVAILABLE
        reason = (
            "same-label section has no complete normalized canonical address"
        )
    elif not label_matches:
        eligibility = FinlandExactPrestateEligibilityTerminal.REJECTED_BY_EXACT_PREDICATE
        reason = "section occurrence label differs from the declared target"
    elif not exact_match:
        eligibility = FinlandExactPrestateEligibilityTerminal.REJECTED_BY_EXACT_PREDICATE
        reason = (
            "same-label section canonical address is outside the declared "
            "target scope"
        )
    elif unavailable_detail:
        eligibility = FinlandExactPrestateEligibilityTerminal.UNAVAILABLE
        reason = unavailable_detail
    elif occupancy_class is OccupancyClass.TOMBSTONE:
        eligibility = FinlandExactPrestateEligibilityTerminal.UNAVAILABLE
        reason = "exact chapter section is a repeal placeholder"
    else:
        eligibility = FinlandExactPrestateEligibilityTerminal.ELIGIBLE
        reason = "candidate canonical address equals the declared target"
    target_kind_disposition = FinlandExactPrestateTargetKindDisposition.SECTION
    scope_disposition = FinlandExactPrestateScopeDisposition.IN_ENVELOPE
    predicate_disposition = (
        FinlandExactPrestateTargetPredicateDisposition.EXACT_MATCH
        if exact_match
        else FinlandExactPrestateTargetPredicateDisposition.CANONICAL_ADDRESS_UNAVAILABLE
        if label_matches and resolved_path is None
        else FinlandExactPrestateTargetPredicateDisposition.REJECTED_CANONICAL_SCOPE_MISMATCH
        if label_matches
        else FinlandExactPrestateTargetPredicateDisposition.REJECTED_LABEL_MISMATCH
    )
    return _ExpectedCandidateFacts(
        section_label=section_label,
        resolved_path=resolved_path,
        target_subtree_root=target_subtree_root,
        planning_envelope_root=planning_envelope_root,
        occupancy_class=occupancy_class,
        snapshot_local_coordinate=coordinate,
        target_kind_disposition=target_kind_disposition,
        scope_disposition=scope_disposition,
        source_target_predicate_disposition=predicate_disposition,
        eligibility_terminal=eligibility,
        eligibility_reason=reason,
        candidate_root=_candidate_root_from_fields(
            section_label=section_label,
            declared_target_path=declared_target_path,
            resolved_path=resolved_path,
            target_subtree_root=target_subtree_root,
            prestate_snapshot_root=prestate_snapshot_root,
            planning_envelope_root=planning_envelope_root,
            snapshot_local_coordinate=coordinate,
            target_kind_disposition=target_kind_disposition,
            scope_disposition=scope_disposition,
            source_target_predicate_disposition=predicate_disposition,
            eligibility_terminal=eligibility,
            eligibility_reason=reason,
        ),
    )


def _check_binding_selected_declared_target_relation(
    binding: FinlandExactPrestateBinding,
) -> None:
    """Independently bind selected, binding, and subject addresses."""

    declared_target = tuple(binding.subject.target.address.path)
    if binding.declared_target_path != declared_target:
        raise ValueError("binding declared target does not join planned subject")
    selected = binding.selected_candidate
    if selected is None:
        return
    if (
        selected.declared_target_path != declared_target
        or selected.resolved_path != declared_target
    ):
        raise ValueError(
            "selected candidate canonical address does not equal declared target"
        )


def _check_envelope(
    *,
    binding: FinlandExactPrestateBinding,
    envelope: FinlandExactPrestatePlanningEnvelope | None,
) -> None:
    if binding.prestate_snapshot_root == _ZERO_HASH:
        if envelope is not None:
            raise ValueError("unavailable binding cannot carry a planning envelope")
        return
    if type(envelope) is not FinlandExactPrestatePlanningEnvelope:
        raise TypeError("captured binding requires an exact typed planning envelope")
    _require_hash(envelope.envelope_root, "planning_envelope.envelope_root")
    if envelope.envelope_root != _envelope_root(envelope):
        raise ValueError("planning envelope root does not close envelope fields")
    if envelope.subject != binding.subject:
        raise ValueError("planning envelope subject does not join binding")
    if envelope.affected_work_id != binding.affected_work_id:
        raise ValueError("planning envelope affected work does not join binding")
    if envelope.member_identity != binding.member_identity:
        raise ValueError("planning envelope member does not join binding")
    if envelope.member_effect_root != binding.member_effect_root:
        raise ValueError("planning envelope member effect does not join binding")
    if envelope.operation_identity != binding.operation_identity:
        raise ValueError("planning envelope operation does not join binding")
    if envelope.declared_target_path != binding.declared_target_path:
        raise ValueError("planning envelope target does not join binding")
    if envelope.target_label != binding.label:
        raise ValueError("planning envelope label does not join binding")
    if envelope.prestate_snapshot_root != binding.prestate_snapshot_root:
        raise ValueError("planning envelope prestate root does not join binding")
    if envelope.prestate_node_count != binding.prestate_node_count:
        raise ValueError("planning envelope node count does not join binding")
    if envelope.universe is not FinlandExactPrestateEnvelopeUniverse.COMPLETE_BODY_SECTION_OCCURRENCES:
        raise ValueError("unsupported exact-prestate envelope universe")
    if envelope.target_kind_profile is not FinlandExactPrestateTargetKindProfile.SECTION_ONLY:
        raise ValueError("unsupported exact-prestate target-kind profile")
    if envelope.scope_profile is not FinlandExactPrestateScopeProfile.COMPLETE_IMMEDIATE_BODY:
        raise ValueError("unsupported exact-prestate scope profile")
    if envelope.occupancy_profile is not FinlandExactPrestateOccupancyProfile.SAME_SLOT_SUBSTANTIVE:
        raise ValueError("unsupported exact-prestate occupancy profile")


def _check_detached_rows(binding: FinlandExactPrestateBinding) -> None:
    if binding.prestate_snapshot_root != _ZERO_HASH:
        _require_hash(binding.prestate_snapshot_root, "prestate_snapshot_root")
    roots: list[str] = []
    for candidate in binding.candidate_population:
        if type(candidate) is not FinlandPlanEquivalentCandidate:
            raise TypeError("candidate must be exactly FinlandPlanEquivalentCandidate")
        _require_hash(candidate.candidate_root, "candidate_root")
        if candidate.candidate_root != _candidate_root(candidate):
            raise ValueError("candidate root does not close candidate fields")
        if candidate.prestate_snapshot_root != binding.prestate_snapshot_root:
            raise ValueError("candidate row does not join exact prestate root")
        if binding.planning_envelope is None:
            raise ValueError("captured candidate rows require a planning envelope")
        if candidate.planning_envelope_root != binding.planning_envelope.envelope_root:
            raise ValueError("candidate row does not join planning envelope root")
        if candidate.declared_target_path != binding.declared_target_path:
            raise ValueError("candidate declared target does not join binding")
        if candidate.declared_target_path[-1][0] != "section":
            raise ValueError("declared target leaf is not the closed section label")
        if candidate.resolved_path is not None:
            if candidate.resolved_path[-1] != ("section", candidate.section_label.value):
                raise ValueError("candidate resolved path does not join row label")
        elif candidate.section_label.has_legal_target_text:
            if _legal_path_from_coordinate(candidate.snapshot_local_coordinate) is not None:
                raise ValueError("labeled candidate without legal path is malformed")
        _require_candidate_resolved_path_joins_coordinate(
            resolved_path=candidate.resolved_path,
            coordinate=candidate.snapshot_local_coordinate,
            snapshot_root=None,
        )
        if not candidate.snapshot_local_coordinate:
            raise ValueError("candidate row lacks a snapshot-local coordinate")
        if candidate.snapshot_local_coordinate[-1].kind != "section":
            raise ValueError("candidate coordinate leaf is not a section")
        if candidate.snapshot_local_coordinate[-1].label != candidate.section_label:
            raise ValueError("candidate coordinate does not join row label")
        if candidate.target_kind_disposition is not FinlandExactPrestateTargetKindDisposition.SECTION:
            raise ValueError("candidate row has unsupported target kind")
        if candidate.scope_disposition is not FinlandExactPrestateScopeDisposition.IN_ENVELOPE:
            raise ValueError("candidate row has unsupported scope")
        label_matches = candidate.section_label.value == binding.label
        exact = finland_exact_prestate_candidate_matches_declared_target(
            canonical_address=candidate.resolved_path,
            declared_target_path=binding.declared_target_path,
        )
        expected_predicate = (
            FinlandExactPrestateTargetPredicateDisposition.EXACT_MATCH
            if exact
            else FinlandExactPrestateTargetPredicateDisposition.CANONICAL_ADDRESS_UNAVAILABLE
            if label_matches and candidate.resolved_path is None
            else FinlandExactPrestateTargetPredicateDisposition.REJECTED_CANONICAL_SCOPE_MISMATCH
            if label_matches
            else FinlandExactPrestateTargetPredicateDisposition.REJECTED_LABEL_MISMATCH
        )
        if candidate.source_target_predicate_disposition is not expected_predicate:
            raise ValueError(
                "candidate row exact-target predicate does not join canonical address"
            )
        if exact:
            if candidate.eligibility_terminal not in {
                FinlandExactPrestateEligibilityTerminal.ELIGIBLE,
                FinlandExactPrestateEligibilityTerminal.UNAVAILABLE,
            }:
                raise ValueError(
                    "exact-match rows remain eligible or explicitly unavailable; "
                    "multiplicity is binding-level"
                )
        elif (
            candidate.source_target_predicate_disposition
            is FinlandExactPrestateTargetPredicateDisposition.CANONICAL_ADDRESS_UNAVAILABLE
        ):
            if (
                candidate.eligibility_terminal
                is not FinlandExactPrestateEligibilityTerminal.UNAVAILABLE
            ):
                raise ValueError(
                    "candidate with unavailable canonical address must remain unavailable"
                )
        elif candidate.eligibility_terminal not in {
            FinlandExactPrestateEligibilityTerminal.REJECTED_BY_EXACT_PREDICATE,
            FinlandExactPrestateEligibilityTerminal.UNAVAILABLE,
        }:
            raise ValueError("nonmatching rows retain a rejected or unavailable predicate")
        roots.append(candidate.candidate_root)
    if len(set(roots)) != len(roots):
        raise ValueError("candidate rows must remain root-distinct, including equal content")


def _compare_candidate(
    actual: FinlandPlanEquivalentCandidate,
    expected: _ExpectedCandidateFacts,
    *,
    declared_target_path: tuple[tuple[str, str], ...],
    prestate_snapshot_root: str,
) -> None:
    if actual.section_label != expected.section_label:
        raise ValueError("candidate denominator label differs from independent enumeration")
    if actual.declared_target_path != declared_target_path:
        raise ValueError("candidate declared target differs from independent enumeration")
    if actual.resolved_path != expected.resolved_path:
        raise ValueError("candidate resolved path differs from independent enumeration")
    if actual.target_subtree_root != expected.target_subtree_root:
        raise ValueError("candidate subtree root differs from independent enumeration")
    if actual.prestate_snapshot_root != prestate_snapshot_root:
        raise ValueError("candidate prestate root differs from independent enumeration")
    if actual.planning_envelope_root != expected.planning_envelope_root:
        raise ValueError("candidate envelope root differs from independent enumeration")
    if actual.occupancy_class is not expected.occupancy_class:
        raise ValueError("candidate occupancy differs from independent enumeration")
    if actual.snapshot_local_coordinate != expected.snapshot_local_coordinate:
        raise ValueError("candidate coordinate differs from independent enumeration")
    if actual.target_kind_disposition is not expected.target_kind_disposition:
        raise ValueError("candidate target kind differs from independent enumeration")
    if actual.scope_disposition is not expected.scope_disposition:
        raise ValueError("candidate scope differs from independent enumeration")
    if actual.source_target_predicate_disposition is not expected.source_target_predicate_disposition:
        raise ValueError("candidate exact predicate differs from independent enumeration")
    if actual.eligibility_terminal is not expected.eligibility_terminal:
        raise ValueError("candidate eligibility differs from independent enumeration")
    if actual.eligibility_reason != expected.eligibility_reason:
        raise ValueError("candidate eligibility reason differs from independent enumeration")
    if actual.candidate_root != expected.candidate_root:
        raise ValueError("candidate root differs from independent enumeration")


def check_finland_exact_prestate_binding(
    binding: FinlandExactPrestateBinding,
    *,
    prestate_snapshot: ImmutableIRStateSnapshot | None = None,
    planning_envelope: FinlandExactPrestatePlanningEnvelope | None = None,
) -> None:
    """Check a binding, optionally re-enumerating its ephemeral exact prestate.

    The detached invocation remains useful to downstream phase checks.  The
    production binder invokes this same function with its ephemeral snapshot
    and envelope, which is the full denominator proof boundary.
    """

    if type(binding) is not FinlandExactPrestateBinding:
        raise TypeError("binding must be exactly FinlandExactPrestateBinding")
    if prestate_snapshot is not None and type(prestate_snapshot) is not ImmutableIRStateSnapshot:
        raise TypeError("prestate_snapshot must be exactly ImmutableIRStateSnapshot or None")
    supplied_envelope = planning_envelope
    if supplied_envelope is None:
        supplied_envelope = binding.planning_envelope
    elif type(supplied_envelope) is not FinlandExactPrestatePlanningEnvelope:
        raise TypeError(
            "planning_envelope must be exactly FinlandExactPrestatePlanningEnvelope or None"
        )
    if binding.prestate_snapshot_root != _ZERO_HASH:
        if type(binding.planning_envelope) is not FinlandExactPrestatePlanningEnvelope:
            raise TypeError("captured binding must retain its typed planning envelope")
        if supplied_envelope != binding.planning_envelope:
            raise ValueError("checker planning envelope differs from binding envelope")
    _require_hash(binding.member_identity, "member_identity")
    _require_hash(binding.member_effect_root, "member_effect_root")
    _require_hash(binding.prestate_snapshot_root, "prestate_snapshot_root")
    _require_hash(binding.occupancy_root, "occupancy_root")
    _require_hash(binding.operation_identity, "operation_identity")
    _require_hash(binding.transaction_identity, "transaction_identity")
    if (
        binding.operation_identity
        != recompute_finland_exact_prestate_operation_identity(binding.subject)
    ):
        raise ValueError("operation identity does not join planned subject")
    if binding.transaction_identity != recompute_finland_exact_prestate_transaction_identity(
        subject=binding.subject,
        state_revision=binding.state_revision,
        prestate_snapshot_root=binding.prestate_snapshot_root,
        attempt_order=binding.attempt_order,
    ):
        raise ValueError("transaction identity does not join subject and prestate")
    _check_envelope(binding=binding, envelope=supplied_envelope)
    _check_detached_rows(binding)

    if binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE:
        if binding.selected_candidate is not None:
            raise ValueError("unavailable binding cannot retain a selected candidate")
        if binding.occupancy_root != _ZERO_HASH:
            raise ValueError("unavailable binding cannot retain an occupancy selection")
        if binding.prestate_snapshot_root == _ZERO_HASH:
            if binding.candidate_population:
                raise ValueError("unavailable binding without prestate cannot retain candidates")
            if prestate_snapshot is not None:
                raise ValueError("unavailable binding without prestate cannot use a snapshot")
    elif binding.terminal is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE:
        if binding.selected_candidate is None:
            raise ValueError("binding_exactly_one requires a selected candidate")
        selected_roots = tuple(
            candidate.candidate_root
            for candidate in binding.candidate_population
            if candidate.candidate_root == binding.selected_candidate.candidate_root
        )
        if selected_roots != (binding.selected_candidate.candidate_root,):
            raise ValueError("binding_exactly_one requires one selected denominator row")
        if binding.selected_candidate.eligibility_terminal is not FinlandExactPrestateEligibilityTerminal.ELIGIBLE:
            raise ValueError("binding_exactly_one requires an eligible row")
        if binding.selected_candidate.occupancy_class is not OccupancyClass.SUBSTANTIVE:
            raise ValueError("binding_exactly_one requires substantive occupancy")
        if binding.selected_candidate.resolved_path is None:
            raise ValueError("binding_exactly_one requires a resolved legal path")
        _check_binding_selected_declared_target_relation(binding)
        expected_occupancy = _occupancy_root(
            label=binding.label,
            affected_work_id=binding.affected_work_id,
            occupancy_class=binding.selected_candidate.occupancy_class,
            resolved_path=binding.selected_candidate.resolved_path,
        )
        if binding.occupancy_root != expected_occupancy:
            raise ValueError("occupancy root does not close selected occupancy")
    elif binding.terminal in {
        FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE,
        FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS,
    }:
        if binding.prestate_snapshot_root == _ZERO_HASH:
            raise ValueError(
                "non-positive binding requires a captured prestate commitment"
            )
        if binding.selected_candidate is not None:
            raise ValueError("non-positive binding cannot retain a selected candidate")
        if binding.occupancy_root != _ZERO_HASH:
            raise ValueError("non-positive binding cannot retain an occupancy selection")
    else:
        raise ValueError(f"unknown binding terminal {binding.terminal!r}")

    if recompute_finland_exact_prestate_binding_root(binding) != binding.binding_root:
        raise ValueError("binding_root does not recompute from detached fields")
    if binding.authorizes_mutation or binding.replay_authorized or binding.grants_execution_permit:
        raise ValueError("exact-prestate binding must remain nonauthorizing")

    if prestate_snapshot is None:
        return
    if binding.prestate_snapshot_root == _ZERO_HASH:
        raise ValueError("captured checker snapshot cannot pair with zero prestate root")
    if supplied_envelope is None:
        raise ValueError("full denominator check requires a planning envelope")
    if prestate_snapshot.snapshot_root != prestate_snapshot.recompute_root():
        raise ValueError("checker prestate snapshot root is not reproducible")
    if prestate_snapshot.snapshot_root != binding.prestate_snapshot_root:
        raise ValueError("checker prestate root differs from binding commitment")
    if prestate_snapshot.node_count != binding.prestate_node_count:
        raise ValueError("checker prestate node count differs from binding")

    snapshot_root = prestate_snapshot.to_ir_node()
    scoped = len(binding.declared_target_path) == 2
    if scoped and snapshot_root.kind is not IRNodeKind.BODY:
        raise ValueError("chapter-scoped binding requires the statute body as prestate root")
    for candidate in binding.candidate_population:
        _require_candidate_resolved_path_joins_coordinate(
            resolved_path=candidate.resolved_path,
            coordinate=candidate.snapshot_local_coordinate,
            snapshot_root=snapshot_root,
        )

    enumerated = _section_occurrences(snapshot_root)
    expected_rows: list[_ExpectedCandidateFacts] = []
    for snapshot_path, node, coordinate in enumerated:
        section_label = FinlandExactPrestateSectionLabel(node.label)
        resolved_path = _legal_path_from_snapshot(snapshot_path)
        target_root, occupancy_class, unavailable_detail = _capture_target(node)
        if scoped and occupancy_class is OccupancyClass.SUBSTANTIVE and node.attrs.get("lawvm_repeal_placeholder") == "1":
            occupancy_class = OccupancyClass.TOMBSTONE
        expected_rows.append(
            _expected_candidate(
                section_label=section_label,
                declared_target_path=binding.declared_target_path,
                resolved_path=resolved_path,
                target_subtree_root=target_root,
                prestate_snapshot_root=binding.prestate_snapshot_root,
                planning_envelope_root=supplied_envelope.envelope_root,
                occupancy_class=occupancy_class,
                coordinate=coordinate,
                unavailable_detail=unavailable_detail,
            )
        )
    if len(binding.candidate_population) != len(expected_rows):
        raise ValueError("candidate denominator size differs from independent enumeration")
    for actual, expected in zip(binding.candidate_population, expected_rows, strict=True):
        _compare_candidate(
            actual,
            expected,
            declared_target_path=binding.declared_target_path,
            prestate_snapshot_root=binding.prestate_snapshot_root,
        )

    expected_eligible = tuple(
        expected
        for expected in expected_rows
        if expected.eligibility_terminal is FinlandExactPrestateEligibilityTerminal.ELIGIBLE
    )
    blocking_unavailable = any(
        expected.source_target_predicate_disposition
        in {
            FinlandExactPrestateTargetPredicateDisposition.EXACT_MATCH,
            FinlandExactPrestateTargetPredicateDisposition.CANONICAL_ADDRESS_UNAVAILABLE,
        }
        and expected.eligibility_terminal is FinlandExactPrestateEligibilityTerminal.UNAVAILABLE
        and (
            not scoped
            or is_statute_body_section(step.kind for step in expected.snapshot_local_coordinate)
        )
        for expected in expected_rows
    )
    competing_scope = scoped and bool(expected_eligible) and sum(
        _norm_num_token(node.label or "") == _norm_num_token(binding.label)
        and is_statute_body_section(step.kind for step in coordinate)
        for _, node, coordinate in enumerated
    ) > 1
    expected_terminal = (
        FinlandExactPrestateBindingTerminal.BINDING_UNAVAILABLE
        if blocking_unavailable
        else FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS
        if competing_scope
        else (
            FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
            if len(expected_eligible) == 1
            else FinlandExactPrestateBindingTerminal.BINDING_NO_ELIGIBLE_CANDIDATE
            if not expected_eligible
            else FinlandExactPrestateBindingTerminal.BINDING_WITHHELD_AMBIGUOUS
        )
    )
    expected_selected_root = (
        expected_eligible[0].candidate_root
        if expected_terminal
        is FinlandExactPrestateBindingTerminal.BINDING_EXACTLY_ONE
        else None
    )
    if binding.terminal is not expected_terminal:
        raise ValueError("binding terminal differs from independent denominator selection")
    if (
        None
        if binding.selected_candidate is None
        else binding.selected_candidate.candidate_root
    ) != expected_selected_root:
        raise ValueError("binding selection differs from independent denominator selection")
    expected_detail = (
        "exact target row unavailable; complete section denominator retained"
        if blocking_unavailable
        else "competing body sections for bare selector; complete section denominator retained"
        if competing_scope
        else "exact prestate bound; one eligible row selected from complete denominator"
        if len(expected_eligible) == 1
        else "no eligible exact target row; complete section denominator retained"
        if not expected_eligible
        else "ambiguous exact target rows; complete section denominator retained"
    )
    if binding.detail != expected_detail:
        raise ValueError("binding terminal detail differs from independent denominator")


__all__ = [
    "check_finland_exact_prestate_binding",
    "finland_exact_prestate_candidate_matches_declared_target",
    "recompute_finland_exact_prestate_operation_identity",
    "recompute_finland_exact_prestate_binding_root",
    "recompute_finland_exact_prestate_transaction_identity",
]
