"""UK replay target lookup helpers."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple, Protocol, cast

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.target_resolution import (
    SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
    SCOPE_CONFIDENCE_FALLBACK,
    TARGET_AMBIGUOUS,
    TARGET_RECOVERED,
    TargetResolutionCandidate,
    TargetResolutionCoverage,
)
from lawvm.core.semantic_types import FacetKind, legacy_text_action_value
from lawvm.core.timeline_addresses import legal_address_identity_token
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.addressing import _action_name, _addr_container, _addr_leaf_kind, _addr_leaf_label, _uk_kind_value
from lawvm.uk_legislation.canonicalize import (
    UKCanonicalNodeMatch,
    UK_SUPPLEMENTS_ROOT,
    canonicalize_uk_address,
    uk_compound_subsection_candidate,
    uk_recursive_kind_match,
    uk_recursive_kind_match_all,
    uk_schedule_ordinal_paragraph_matches,
    uk_schedule_partition_schedule_entry_matches,
    uk_schedule_partition_transparent_matches,
    uk_schedule_root_candidates,
)
from lawvm.uk_legislation.replay_records import (
    _append_uk_replay_adjudication,
    uk_replay_action_target_detail,
    uk_replay_blocking_action_target_detail,
    uk_replay_recovery_action_target_detail,
)
from lawvm.uk_legislation.replay_state import NodeLookupResult, TargetLookupKey, _RecursiveMatchAllKey
from lawvm.uk_legislation.replay_target_gaps import (
    uk_existing_target_insert_gap,
    uk_is_explicit_direct_section_paragraph_target,
)
from lawvm.uk_legislation.source_context import _source_parent_range_label
from lawvm.uk_legislation.source_parent_payloads import UK_SOURCE_PARENT_SUBSTITUTION_RANGE_PAYLOAD_RULE_ID as _UK_SOURCE_PARENT_SUBSTITUTION_RANGE_PAYLOAD_RULE_ID
from lawvm.uk_legislation.target_anchors import uk_match_kind_label
from lawvm.uk_legislation.uk_grafter import _clean_num
from lawvm.core.quirks_disposition import QuirksDisposition

_UK_REPLAY_SCHEDULE_ITEM_TARGET_FROM_PARENT_SUBSTITUTION_RULE_ID = (
    "uk_replay_schedule_item_target_from_parent_substitution_resolved"
)
_UK_REPLAY_SCHEDULE_P1GROUP_PARAGRAPH_WRAPPER_RESOLVED_RULE_ID = (
    "uk_replay_schedule_p1group_paragraph_wrapper_resolved"
)
UK_REPLAY_SCHEDULE_PARTITION_TRANSPARENT_PARAGRAPH_RESOLVED_RULE_ID = (
    "uk_replay_schedule_partition_transparent_paragraph_resolved"
)
UK_REPLAY_SCHEDULE_PARTITION_TRANSPARENT_SCHEDULE_ENTRY_RESOLVED_RULE_ID = (
    "uk_replay_schedule_partition_transparent_schedule_entry_resolved"
)
UK_REPLAY_TARGET_RESOLVED_BY_RECURSIVE_DESCENT_RULE_ID = (
    "uk_replay_target_resolved_by_recursive_descent"
)
# A source-named body target is often represented below a jurisdiction-local
# ``part``/``crossheading``/``p1group`` wrapper in the enacted IR.  The target
# resolver owns the exact node binding; replay uses this rule to carry the
# physical path into the per-op boundary audit without treating the wrapper as
# an unowned sibling mutation.
UK_REPLAY_TARGET_PHYSICAL_PATH_BOUND_RULE_ID = (
    "uk_replay_target_physical_path_bound"
)
UK_REPLAY_TARGET_AMBIGUOUS_RECURSIVE_DESCENT_RULE_ID = (
    "uk_replay_target_ambiguous_recursive_descent"
)
UK_REPLAY_TARGET_AMBIGUOUS_DIRECT_SIBLING_RULE_ID = (
    "uk_replay_target_ambiguous_direct_sibling"
)
UK_REPLAY_MALFORMED_STATUTE_METADATA_RULE_ID = (
    "uk_replay_malformed_statute_metadata"
)
UK_REPLAY_MALFORMED_TARGET_ADDRESS_RULE_ID = (
    "uk_replay_malformed_target_address"
)
_UK_REPLAY_ALLOWED_ROOTS = frozenset({"body", "supplements"})


def _uk_replay_target_resolution_recovery_action_detail(
    op: LegalOperation,
) -> dict[str, str]:
    return {
        "action": legacy_text_action_value(op),
        "op_id": op.op_id,
        "recovery_family": "target_resolution_recovery",
    }


def _uk_replay_schedule_partition_transparent_target_resolution_coverage(
    *,
    partition_rule_id: str,
    target: LegalAddress,
    op: LegalOperation,
    is_schedule_entry: bool,
    paragraph_label: str,
    wrapper_kind: str,
) -> TargetResolutionCoverage:
    """Build schedule partition-transparent recovery coverage as typed carrier."""

    source_target = legal_address_identity_token(target)
    candidate_reason = (
        "schedule_partition_transparent_single_definition_entry"
        if is_schedule_entry
        else "schedule_partition_transparent_single_paragraph"
    )
    return TargetResolutionCoverage(
        rule_id=partition_rule_id,
        phase="replay",
        reason="explicit_schedule_target_resolved_through_partition_wrappers",
        resolution_status=TARGET_RECOVERED,
        source_target=source_target,
        candidate_count=1,
        candidates=(
            TargetResolutionCandidate(
                target=source_target,
                reason=candidate_reason,
                detail={
                    "paragraph_label": paragraph_label,
                    "wrapper_kind": wrapper_kind,
                },
            ),
        ),
        selected_target=source_target,
        scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
        blocking=False,
        strict_disposition="record",
        quirks_disposition=QuirksDisposition.APPLY,
        detail=_uk_replay_target_resolution_recovery_action_detail(op),
    )


def _uk_replay_schedule_p1group_paragraph_wrapper_target_resolution_coverage(
    *,
    target: LegalAddress,
    op: LegalOperation,
    paragraph_label: str,
) -> TargetResolutionCoverage:
    """Build p1group paragraph-wrapper recovery coverage as typed carrier."""

    source_target = legal_address_identity_token(target)
    return TargetResolutionCoverage(
        rule_id=_UK_REPLAY_SCHEDULE_P1GROUP_PARAGRAPH_WRAPPER_RESOLVED_RULE_ID,
        phase="replay",
        reason="explicit_schedule_paragraph_resolved_through_unlabeled_wrapper",
        resolution_status=TARGET_RECOVERED,
        source_target=source_target,
        candidate_count=1,
        candidates=(
            TargetResolutionCandidate(
                target=source_target,
                reason="unlabeled_p1group_single_paragraph_child",
                detail={
                    "paragraph_label": paragraph_label,
                    "wrapper_kind": "p1group",
                },
            ),
        ),
        selected_target=source_target,
        scope_confidence=SCOPE_CONFIDENCE_EXPLICIT_SOURCE_WITH_CONTEXT,
        blocking=False,
        strict_disposition="record",
        quirks_disposition=QuirksDisposition.APPLY,
        detail=_uk_replay_target_resolution_recovery_action_detail(op),
    )


def _uk_replay_recursive_descent_resolved_target_resolution_coverage(
    *,
    target: LegalAddress,
    op: LegalOperation,
    recovered_target: str,
    recovered_kind: str,
    recovered_label: str,
) -> TargetResolutionCoverage:
    """Build unique recursive-descent recovery coverage as typed carrier."""

    return TargetResolutionCoverage(
        rule_id=UK_REPLAY_TARGET_RESOLVED_BY_RECURSIVE_DESCENT_RULE_ID,
        phase="replay",
        reason="unique_recursive_descendant_matched_failed_target_step",
        resolution_status=TARGET_RECOVERED,
        source_target=legal_address_identity_token(target),
        candidate_count=1,
        candidates=(
            TargetResolutionCandidate(
                target=recovered_target,
                reason="recursive_descendant_kind_label_match",
                detail={
                    "recovered_kind": recovered_kind,
                    "recovered_label": recovered_label,
                },
            ),
        ),
        selected_target=recovered_target,
        scope_confidence=SCOPE_CONFIDENCE_FALLBACK,
        blocking=False,
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.APPLY,
        detail=_uk_replay_target_resolution_recovery_action_detail(op),
    )


def _uk_replay_ambiguous_direct_sibling_target_resolution_coverage(
    *,
    target: LegalAddress,
    op: LegalOperation,
    candidate_count: int,
    candidates: tuple[TargetResolutionCandidate, ...],
) -> TargetResolutionCoverage:
    """Build ambiguous direct-sibling coverage as a typed carrier."""

    return TargetResolutionCoverage(
        rule_id=UK_REPLAY_TARGET_AMBIGUOUS_DIRECT_SIBLING_RULE_ID,
        phase="replay",
        reason="multiple_direct_siblings_matched_target_step",
        resolution_status=TARGET_AMBIGUOUS,
        source_target=legal_address_identity_token(target),
        candidate_count=candidate_count,
        candidates=candidates,
        scope_confidence=SCOPE_CONFIDENCE_FALLBACK,
        blocking=True,
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.RECORD,
        detail=_uk_replay_target_resolution_recovery_action_detail(op),
    )


def _uk_replay_ambiguous_recursive_descent_target_resolution_coverage(
    *,
    target: LegalAddress,
    op: LegalOperation,
    candidate_count: int,
    candidates: tuple[TargetResolutionCandidate, ...],
) -> TargetResolutionCoverage:
    """Build ambiguous recursive-descent coverage as typed carrier."""

    return TargetResolutionCoverage(
        rule_id=UK_REPLAY_TARGET_AMBIGUOUS_RECURSIVE_DESCENT_RULE_ID,
        phase="replay",
        reason="multiple_recursive_descendants_matched_failed_target_step",
        resolution_status=TARGET_AMBIGUOUS,
        source_target=legal_address_identity_token(target),
        candidate_count=candidate_count,
        candidates=candidates,
        scope_confidence=SCOPE_CONFIDENCE_FALLBACK,
        blocking=True,
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.RECORD,
        detail=_uk_replay_target_resolution_recovery_action_detail(op),
    )


def uk_target_lookup_root(target: LegalAddress) -> str:
    """Return the explicit UK forest compartment used for EID lookup.

    Rootless addresses are legacy source witnesses: a schedule-shaped path is
    normalized to the supplements compartment, while every other UK path is
    the body compartment.  Callers must pass this result to the EID lookup
    waist; a global index is only valid for diagnostics that have no target
    coordinate.
    """

    if target.root is not None:
        if target.root not in _UK_REPLAY_ALLOWED_ROOTS:
            # Unknown compartments are not legacy rootless witnesses.  Fail
            # before any EID lookup can turn the malformed address into a
            # body/supplements guess.  The normal production seam emits the
            # typed ``root_unknown_for_uk_statute`` finding; direct resolver
            # callers get the same fail-loud contract instead of a silent
            # cross-compartment candidate.
            raise ValueError(
                "UK replay target root is not an allowed forest compartment: "
                f"{target.root!r}"
            )
        return target.root
    first_kind = str(target.path[0][0]).casefold() if target.path else ""
    return UK_SUPPLEMENTS_ROOT if first_kind == "schedule" else "body"


@dataclass(frozen=True, slots=True)
class UKTargetAddressShapeError:
    """One typed failure in the LegalAddress carrier at the replay waist."""

    field: str
    reason_code: str
    raw_witness: str


def _uk_target_address_raw_witness(raw: object) -> str:
    """Return a bounded witness without using the value for resolution."""

    if raw is None:
        return "<missing>"
    return str(raw)[:120]


def _uk_target_address_shape_error(
    target: object,
) -> UKTargetAddressShapeError | None:
    """Reject malformed LegalAddress carriers before target lookup can coerce them."""

    if not isinstance(target, LegalAddress):
        return UKTargetAddressShapeError(
            field="target",
            reason_code="target_not_legal_address",
            raw_witness=type(target).__name__,
        )
    path = target.path
    if not isinstance(path, tuple):
        return UKTargetAddressShapeError(
            field="path",
            reason_code="path_not_tuple",
            raw_witness=_uk_target_address_raw_witness(path),
        )
    for index, entry in enumerate(path):
        if not isinstance(entry, tuple) or len(entry) != 2:
            return UKTargetAddressShapeError(
                field=f"path[{index}]",
                reason_code="path_entry_not_pair",
                raw_witness=_uk_target_address_raw_witness(entry),
            )
        kind, label = entry
        if not isinstance(kind, str):
            return UKTargetAddressShapeError(
                field=f"path[{index}].kind",
                reason_code="path_kind_not_string",
                raw_witness=_uk_target_address_raw_witness(kind),
            )
        if not kind:
            return UKTargetAddressShapeError(
                field=f"path[{index}].kind",
                reason_code="path_kind_empty",
                raw_witness="",
            )
        if not isinstance(label, str):
            return UKTargetAddressShapeError(
                field=f"path[{index}].label",
                reason_code="path_label_not_string",
                raw_witness=_uk_target_address_raw_witness(label),
            )
    if target.special is not None and not isinstance(target.special, FacetKind):
        return UKTargetAddressShapeError(
            field="special",
            reason_code="special_not_facet",
            raw_witness=_uk_target_address_raw_witness(target.special),
        )
    if target.root is not None and not isinstance(target.root, str):
        return UKTargetAddressShapeError(
            field="root",
            reason_code="root_not_string",
            raw_witness=_uk_target_address_raw_witness(target.root),
        )
    if target.root == "":
        return UKTargetAddressShapeError(
            field="root",
            reason_code="root_empty",
            raw_witness="",
        )
    if target.root is not None and target.root not in _UK_REPLAY_ALLOWED_ROOTS:
        return UKTargetAddressShapeError(
            field="root",
            reason_code="root_unknown_for_uk_statute",
            raw_witness=_uk_target_address_raw_witness(target.root),
        )
    first_kind = str(path[0][0]).casefold() if path else ""
    if target.root == "body" and first_kind == "schedule":
        return UKTargetAddressShapeError(
            field="root",
            reason_code="root_path_mismatch_body_schedule",
            raw_witness=legal_address_identity_token(target),
        )
    if target.root == "supplements" and path and first_kind != "schedule":
        return UKTargetAddressShapeError(
            field="root",
            reason_code="root_path_mismatch_supplements_non_schedule",
            raw_witness=legal_address_identity_token(target),
        )
    ordinals = target.ordinals
    if not isinstance(ordinals, tuple):
        return UKTargetAddressShapeError(
            field="ordinals",
            reason_code="ordinals_not_tuple",
            raw_witness=_uk_target_address_raw_witness(ordinals),
        )
    seen_ordinal_path_indices: set[int] = set()
    for ordinal_index, pair in enumerate(ordinals):
        if not isinstance(pair, tuple) or len(pair) != 2:
            return UKTargetAddressShapeError(
                field=f"ordinals[{ordinal_index}]",
                reason_code="ordinal_entry_not_pair",
                raw_witness=_uk_target_address_raw_witness(pair),
            )
        path_index, ordinal = pair
        if type(path_index) is not int:
            return UKTargetAddressShapeError(
                field=f"ordinals[{ordinal_index}].path_index",
                reason_code="ordinal_path_index_not_integer",
                raw_witness=_uk_target_address_raw_witness(path_index),
            )
        if type(ordinal) is not int:
            return UKTargetAddressShapeError(
                field=f"ordinals[{ordinal_index}].ordinal",
                reason_code="ordinal_not_integer",
                raw_witness=_uk_target_address_raw_witness(ordinal),
            )
        if not 0 <= path_index < len(path):
            return UKTargetAddressShapeError(
                field=f"ordinals[{ordinal_index}].path_index",
                reason_code="ordinal_path_index_out_of_range",
                raw_witness=_uk_target_address_raw_witness(path_index),
            )
        if ordinal < 1:
            return UKTargetAddressShapeError(
                field=f"ordinals[{ordinal_index}].ordinal",
                reason_code="ordinal_not_positive",
                raw_witness=_uk_target_address_raw_witness(ordinal),
            )
        if path_index in seen_ordinal_path_indices:
            return UKTargetAddressShapeError(
                field=f"ordinals[{ordinal_index}].path_index",
                reason_code="ordinal_path_index_duplicate",
                raw_witness=_uk_target_address_raw_witness(path_index),
            )
        seen_ordinal_path_indices.add(path_index)
    return None


def append_uk_replay_malformed_target_address_adjudication(
    adjudications_out: list[CompileAdjudication] | None,
    *,
    op: LegalOperation,
    error: UKTargetAddressShapeError,
) -> CompileAdjudication:
    """Emit the one canonical blocking receipt for a malformed target carrier."""

    return _append_uk_replay_adjudication(
        adjudications_out,
        kind=UK_REPLAY_MALFORMED_TARGET_ADDRESS_RULE_ID,
        message=(
            "UK replay blocked an operation with a malformed LegalAddress "
            "target carrier; no target resolver may coerce its path, facet, "
            "root, or ordinal fields."
        ),
        op=op,
        detail=uk_replay_blocking_action_target_detail(
            op,
            op.target,
            family="target_address_decode",
            reason_code=error.reason_code,
            target_field=error.field,
            target_field_raw=error.raw_witness,
            strict_disposition="block",
            quirks_disposition=QuirksDisposition.RECORD,
        ),
    )


def _uk_statute_is_eur_metadata(statute: IRStatute) -> bool:
    """Read the parser-owned EUR marker without truthy coercion.

    The UK grafter emits a JSON boolean.  Missing metadata remains the legacy
    non-EUR shape; a present malformed value is reported by the replay
    executor's pre-dispatch guard before this conservative false result can
    influence target resolution.
    """

    raw = statute.metadata.get("is_eur", False)
    return raw if type(raw) is bool else False


def _uk_node_in_target_root(
    statute: IRStatute,
    target: LegalAddress,
    node: IRNode,
) -> bool:
    """Prove an EID/global lookup candidate belongs to the address root."""

    first_kind = str(target.path[0][0]).casefold() if target.path else ""
    supplements = target.root == "supplements" or (
        target.root is None and first_kind == "schedule"
    )
    roots = statute.supplements if supplements else (statute.body,)
    stack = list(roots)
    while stack:
        current = stack.pop()
        if current is node:
            return True
        stack.extend(current.children)
    return False


def uk_schedule_p1group_wrapper_path_matches_target(
    path: TreePath,
    target: LegalAddress,
) -> bool:
    """Prove one direct anonymous schedule ``p1group`` carrier prefix.

    Some enacted schedules store a source-named paragraph below exactly one
    unlabeled ``p1group`` (``schedule -> p1group -> paragraph``), while the
    typed source address omits that presentation wrapper.  This helper only
    recognizes the path already selected by replay's typed resolver: the
    wrapper must be the direct child of the schedule root, its next child must
    be a paragraph, and the wrapper-stripped physical path must be a prefix of
    the source target.  It never searches, ordinal-selects, or widens a target.
    """

    if not isinstance(target, LegalAddress) or len(path) < 3 or not target.path:
        return False
    if str(path[0][0]).casefold() != "schedule":
        return False
    if str(path[1][0]).casefold() != "p1group" or str(path[1][1]).strip():
        return False
    if str(path[2][0]).casefold() != "paragraph":
        return False
    logical_physical_prefix = (
        (str(target.path[0][0]), str(target.path[0][1])),
        tuple((str(kind), str(label)) for kind, label in path[2:]),
    )
    flattened_prefix = (logical_physical_prefix[0], *logical_physical_prefix[1])
    target_prefix = tuple(
        (str(kind), str(label))
        for kind, label in target.path[: len(flattened_prefix)]
    )
    return flattened_prefix == target_prefix


def uk_schedule_part_p1group_wrapper_path_matches_target(
    path: TreePath,
    target: LegalAddress,
) -> bool:
    """Prove one schedule/part/anonymous-``p1group`` carrier binding.

    A subset of enacted schedules places source-named paragraphs below a
    transparent ``part`` and one unlabeled ``p1group``.  The typed resolver
    selects the exact paragraph (or its logical parent for an insertion); this
    predicate only validates the already-selected physical path.  It accepts
    the carrier itself for a paragraph insertion whose logical parent is the
    schedule, and a descendant path when the logical address names that
    descendant.  It never searches, ordinal-selects, or compares sibling
    candidates.
    """

    if not isinstance(target, LegalAddress) or not target.path:
        return False
    if str(target.path[0][0]).casefold() != "schedule":
        return False
    if len(path) < 3:
        return False
    if str(path[0][0]).casefold() != "schedule":
        return False
    if str(path[1][0]).casefold() != "part":
        return False
    if str(path[2][0]).casefold() != "p1group" or str(path[2][1]).strip():
        return False

    # ``schedule/part/p1group`` is the exact physical parent for a new
    # logical schedule paragraph.  Existing descendants must retain the
    # source-named path after the two transparent wrappers are stripped.
    if len(path) == 3:
        return len(target.path) == 1
    logical_suffix = tuple(
        (str(kind), str(label)) for kind, label in path[3:]
    )
    target_suffix = tuple(
        (str(kind), str(label)) for kind, label in target.path[1:]
    )
    return logical_suffix == target_suffix


def uk_schedule_part_p1group_heading_path_matches_target(
    path: TreePath,
    target: LegalAddress,
) -> bool:
    """Prove a schedule/part/anonymous-``p1group`` heading carrier.

    Some schedule headings are carried by the one anonymous ``p1group``
    whose sole structural child is the source-named paragraph.  The typed
    heading target therefore marks ``FacetKind.HEADING`` on a path ending at
    that paragraph, while the selected physical carrier path ends at the
    ``p1group``; copy-on-write owns the enclosing schedule ``part``. Target
    resolution has already proved the unique child/heading relationship before
    this shape check runs. This predicate only validates the rooted
    schedule/part wrapper and heading target form; it never searches or chooses
    a sibling carrier.
    """

    if (
        not isinstance(target, LegalAddress)
        or target.root not in (None, "supplements")
        or target.special is not FacetKind.HEADING
    ):
        return False
    if len(path) != 3 or len(target.path) < 2:
        return False
    if (
        str(path[0][0]).casefold() != "schedule"
        or str(path[1][0]).casefold() != "part"
        or str(path[2][0]).casefold() != "p1group"
        or str(path[2][1]).strip()
    ):
        return False
    if (
        str(target.path[0][0]).casefold() != "schedule"
        or str(target.path[-1][0]).casefold() != "paragraph"
    ):
        return False
    return _clean_num(str(path[0][1])) == _clean_num(str(target.path[0][1]))


def uk_schedule_part_structured_tail_parent_path_matches_target(
    path: TreePath,
    target: LegalAddress,
) -> bool:
    """Prove a Schedule/Part storage parent for a structured-tail child.

    Source-carried structured-tail substitutions name a logical child such as
    ``schedule/paragraph/item`` while enacted schedules may store its parent
    below one transparent ``part`` wrapper.  The typed recovery resolver has
    already selected the exact parent node; this predicate only checks that
    its physical path is ``schedule/part/<logical-parent>`` and that the
    target names one child below that parent.  It does not search, choose a
    part, or widen the target to a sibling.
    """

    if (
        not isinstance(target, LegalAddress)
        or target.root not in (None, "supplements")
        or len(target.path) < 3
        or len(path) < 3
    ):
        return False
    if str(target.path[0][0]).casefold() != "schedule":
        return False
    if (
        str(path[0][0]).casefold() != "schedule"
        or str(path[1][0]).casefold() != "part"
        or not str(path[1][1]).strip()
    ):
        return False
    logical_parent = tuple(
        (str(kind), str(label)) for kind, label in target.path[1:-1]
    )
    physical_suffix = tuple(
        (str(kind), str(label)) for kind, label in path[2:]
    )
    return bool(logical_parent) and physical_suffix == logical_parent


def uk_schedule_direct_path_matches_target(
    path: TreePath,
    target: LegalAddress,
    *,
    parent: bool,
) -> bool:
    """Prove a direct schedule path whose root label has presentation noise.

    The enacted IR may label its root ``SCHEDULE 26`` while a lowered source
    address carries ``schedule:26``.  This helper compares only the already
    selected path (or selected insertion parent) and normalizes labels with
    the existing UK numeric/alphanumeric cleaner.  It never searches for a
    schedule or admits a different descendant.
    """

    if (
        not isinstance(target, LegalAddress)
        or target.root not in (None, "supplements")
        or not target.path
        or not path
        or str(path[0][0]).casefold() != "schedule"
        or str(target.path[0][0]).casefold() != "schedule"
    ):
        return False
    expected = target.path[:-1] if parent else target.path
    if len(path) != len(expected):
        return False
    if _clean_num(str(path[0][1])) != _clean_num(str(expected[0][1])):
        return False
    return all(
        str(path[index][0]).casefold() == str(expected[index][0]).casefold()
        and _clean_num(str(path[index][1]))
        == _clean_num(str(expected[index][1]))
        for index in range(1, len(path))
    )


def uk_schedule_partition_heading_path_matches_target(
    path: TreePath,
    target: LegalAddress,
) -> bool:
    """Prove a schedule heading carrier below a partition wrapper.

    A source-named paragraph heading can be carried by an anonymous
    ``schedule/[part]/crossheading`` node while copy-on-write reports the
    enclosing schedule.  The heading resolver has already selected this exact
    carrier from the named paragraph; this predicate validates only the
    supplements root, schedule label, and partition-wrapper shape.  It does
    not search for a paragraph or choose a sibling carrier.
    """

    if (
        not isinstance(target, LegalAddress)
        or target.root not in (None, "supplements")
        or target.special is not FacetKind.HEADING
        or len(target.path) < 2
        or str(target.path[0][0]).casefold() != "schedule"
        or str(target.path[1][0]).casefold() != "paragraph"
        or len(path) < 2
        or str(path[0][0]).casefold() != "schedule"
        or str(path[-1][0]).casefold() != "crossheading"
        or any(
            str(kind).casefold() not in {"part", "crossheading"}
            for kind, _label in path[1:]
        )
    ):
        return False
    return _clean_num(str(path[0][1])) == _clean_num(str(target.path[0][1]))


def uk_schedule_partition_paragraph_path_matches_target(
    path: TreePath,
    target: LegalAddress,
) -> bool:
    """Prove a selected paragraph below schedule partition wrappers.

    The implicit-first-subparagraph recovery mutates the source-named
    paragraph's intro text when the first subparagraph is represented inline.
    This shape proof admits only the already-selected
    ``schedule/[part]/crossheading/paragraph`` path and the exact schedule and
    paragraph labels from the target.  It never broadens the target or walks
    another partition.
    """

    if (
        not isinstance(target, LegalAddress)
        or target.root not in (None, "supplements")
        or len(target.path) < 2
        or str(target.path[0][0]).casefold() != "schedule"
        or str(target.path[1][0]).casefold() != "paragraph"
        or len(path) < 3
        or str(path[0][0]).casefold() != "schedule"
        or str(path[-1][0]).casefold() != "paragraph"
        or any(
            str(kind).casefold() not in {"part", "crossheading"}
            for kind, _label in path[1:-1]
        )
    ):
        return False
    return (
        _clean_num(str(path[0][1])) == _clean_num(str(target.path[0][1]))
        and _clean_num(str(path[-1][1])) == _clean_num(str(target.path[1][1]))
    )


def uk_body_pgroup_wrapper_path_matches_target(
    path: TreePath,
    target: LegalAddress,
) -> bool:
    """Prove one body ``part/.../p1group/section/pgroup`` carrier binding.

    Body provisions in the enacted UK IR may be nested below an optional
    ``chapter`` and ``crossheading`` before one anonymous ``p1group``; the
    section then owns an anonymous ``pgroup`` containing the source-named
    subsection/item descendants.  The typed resolver has already selected the
    physical node or insertion parent.  This predicate strips only those two
    transparent carriers and requires the remaining path to equal the logical
    body target (or its logical parent for an insert).  It never searches or
    chooses among wrappers.
    """

    if not isinstance(target, LegalAddress) or not target.path:
        return False
    if target.root not in (None, "body"):
        return False
    if str(target.path[0][0]).casefold() != "section":
        return False
    if len(path) < 4 or str(path[0][0]).casefold() != "part":
        return False

    cursor = 1
    if cursor < len(path) and str(path[cursor][0]).casefold() == "chapter":
        cursor += 1
    if cursor < len(path) and str(path[cursor][0]).casefold() == "crossheading":
        cursor += 1
    if (
        cursor >= len(path)
        or str(path[cursor][0]).casefold() != "p1group"
        or str(path[cursor][1]).strip()
    ):
        return False
    cursor += 1
    if (
        cursor + 1 >= len(path)
        or str(path[cursor][0]).casefold() != "section"
        or str(path[cursor + 1][0]).casefold() != "pgroup"
        or str(path[cursor + 1][1]).strip()
    ):
        return False

    logical_path = (
        (str(path[cursor][0]), str(path[cursor][1])),
        tuple((str(kind), str(label)) for kind, label in path[cursor + 2 :]),
    )
    flattened_path = (logical_path[0], *logical_path[1])
    target_path = tuple(
        (str(kind), str(label)) for kind, label in target.path
    )
    return flattened_path == target_path


def uk_body_crossheading_p1group_path_matches_target(
    path: TreePath,
    target: LegalAddress,
    *,
    parent: bool,
) -> bool:
    """Prove the direct body ``crossheading/p1group/section`` carrier.

    A small set of enacted UK bodies omits the outer ``part``/``chapter``
    carrier used by the other body-wrapper predicates.  The source-named
    section is instead stored below one transparent crossheading and one
    anonymous ``p1group``.  The target resolver has already selected this
    physical node (or its exact insertion parent); this predicate only strips
    those two wrappers and compares the remaining path to the logical target.

    ``parent=True`` is used for structural insertion, where *path* ends at the
    selected parent and the final target step is the new child.  No recursive
    search, sibling selection, or target widening occurs here.
    """

    if not isinstance(target, LegalAddress) or not target.path:
        return False
    if target.root not in (None, "body"):
        return False
    if len(path) < 3:
        return False
    if (
        str(path[0][0]).casefold() != "crossheading"
        or str(path[1][0]).casefold() != "p1group"
        or str(path[1][1]).strip()
        or str(path[2][0]).casefold() != "section"
    ):
        return False
    expected = target.path[:-1] if parent else target.path
    if not expected or str(expected[0][0]).casefold() != "section":
        return False
    logical_path = tuple((str(kind), str(label)) for kind, label in path[2:])
    expected_path = tuple((str(kind), str(label)) for kind, label in expected)
    if len(logical_path) != len(expected_path):
        return False
    return all(
        str(left_kind).casefold() == str(right_kind).casefold()
        and _clean_num(str(left_label)) == _clean_num(str(right_label))
        for (left_kind, left_label), (right_kind, right_label) in zip(
            logical_path,
            expected_path,
            strict=True,
        )
    )


def uk_body_chapter_p1group_path_matches_target(
    path: TreePath,
    target: LegalAddress,
) -> bool:
    """Prove a body ``part/chapter/p1group/section`` carrier without ``pgroup``.

    A second enacted shape keeps source-named subsection descendants directly
    under the section after the anonymous ``p1group``.  It is intentionally
    separate from :func:`uk_body_pgroup_wrapper_path_matches_target`: the
    storage owner is the transparent chapter in this shape, while the nested
    ``pgroup`` shape is owned by the section.  The already-selected physical
    path must match the logical target after only the named wrappers are
    removed; no search or sibling selection occurs here.
    """

    if not isinstance(target, LegalAddress) or not target.path:
        return False
    if target.root not in (None, "body"):
        return False
    if str(target.path[0][0]).casefold() != "section":
        return False
    if len(path) < 4 or str(path[0][0]).casefold() != "part":
        return False

    cursor = 1
    if cursor >= len(path) or str(path[cursor][0]).casefold() != "chapter":
        return False
    cursor += 1
    if cursor < len(path) and str(path[cursor][0]).casefold() == "crossheading":
        cursor += 1
    if (
        cursor >= len(path)
        or str(path[cursor][0]).casefold() != "p1group"
        or str(path[cursor][1]).strip()
    ):
        return False
    cursor += 1
    if cursor >= len(path) or str(path[cursor][0]).casefold() != "section":
        return False
    if any(
        str(kind).casefold() == "pgroup"
        for kind, _label in path[cursor + 1 :]
    ):
        return False

    logical_path = (
        (str(path[cursor][0]), str(path[cursor][1])),
        tuple((str(kind), str(label)) for kind, label in path[cursor + 1 :]),
    )
    flattened_path = (logical_path[0], *logical_path[1])
    target_path = tuple(
        (str(kind), str(label)) for kind, label in target.path
    )
    return flattened_path == target_path


def uk_body_chapter_p1group_pgroup_path_matches_target(
    path: TreePath,
    target: LegalAddress,
) -> bool:
    """Prove a body ``part/chapter/p1group/section/pgroup`` insert parent.

    This is the nested-``pgroup`` counterpart to
    :func:`uk_body_chapter_p1group_path_matches_target`.  The latter is used
    for the enacted shape whose transparent chapter owns the write directly;
    this proof is deliberately narrower and admits only an already-selected
    anonymous ``pgroup`` parent at the end of the path.  The chapter is the
    copy-on-write storage owner for this exact insert carrier, so callers may
    declare the ``part/chapter`` prefix without widening the logical target.
    No lookup or sibling selection occurs here.
    """

    if not isinstance(target, LegalAddress) or not target.path:
        return False
    if target.root not in (None, "body"):
        return False
    if str(target.path[0][0]).casefold() != "section":
        return False
    # ``crossheading`` is an optional transparent carrier.  The minimal
    # enacted shape is therefore ``part/chapter/p1group/section/pgroup``
    # (five segments); a crossheading-bearing path has one additional step.
    if len(path) < 5 or str(path[0][0]).casefold() != "part":
        return False

    cursor = 1
    if cursor >= len(path) or str(path[cursor][0]).casefold() != "chapter":
        return False
    cursor += 1
    if cursor < len(path) and str(path[cursor][0]).casefold() == "crossheading":
        cursor += 1
    if (
        cursor >= len(path)
        or str(path[cursor][0]).casefold() != "p1group"
        or str(path[cursor][1]).strip()
    ):
        return False
    cursor += 1
    if (
        cursor + 1 >= len(path)
        or str(path[cursor][0]).casefold() != "section"
        or str(path[cursor + 1][0]).casefold() != "pgroup"
        or str(path[cursor + 1][1]).strip()
        or len(path) != cursor + 2
    ):
        return False

    target_path = tuple(
        (str(kind), str(label)) for kind, label in target.path
    )
    return target_path == (
        (str(path[cursor][0]), str(path[cursor][1])),
    )


def uk_body_pgroup_heading_path_matches_target(
    path: TreePath,
    target: LegalAddress,
) -> bool:
    """Prove a body subsection-heading carrier below an anonymous ``pgroup``.

    The heading-facet resolver has already selected the exact ``pgroup`` whose
    text owns the source-named subsection heading.  In the enacted UK IR that
    carrier can sit below ``part/[chapter]/[crossheading]/p1group/section``;
    copy-on-write then owns the enclosing section rather than the pgroup path
    itself.  This predicate only validates that rooted wrapper shape and the
    logical section label.  It never searches for, or chooses among, carriers.
    """

    if (
        not isinstance(target, LegalAddress)
        or target.root not in (None, "body")
        or target.special is not FacetKind.HEADING
        or len(target.path) < 2
        or str(target.path[0][0]).casefold() != "section"
        or len(path) < 4
        or str(path[0][0]).casefold() != "part"
    ):
        return False

    cursor = 1
    if cursor < len(path) and str(path[cursor][0]).casefold() == "chapter":
        cursor += 1
    if cursor < len(path) and str(path[cursor][0]).casefold() == "crossheading":
        cursor += 1
    if (
        cursor >= len(path)
        or str(path[cursor][0]).casefold() != "p1group"
        or str(path[cursor][1]).strip()
    ):
        return False
    cursor += 1
    if (
        cursor + 1 >= len(path)
        or str(path[cursor][0]).casefold() != "section"
        or str(path[cursor + 1][0]).casefold() != "pgroup"
        or str(path[cursor + 1][1]).strip()
        or len(path) != cursor + 2
    ):
        return False
    return _clean_num(str(path[cursor][1])) == _clean_num(str(target.path[0][1]))


def _uk_statute_metadata_shape_error(statute: IRStatute) -> tuple[str, str] | None:
    """Return a present UK statute metadata field with an invalid shape."""

    if "is_eur" not in statute.metadata:
        return None
    raw = statute.metadata.get("is_eur")
    if type(raw) is bool:
        return None
    return "is_eur", "<missing>" if raw is None else str(raw)[:120]


class _ExistingInsertTargetResolution(NamedTuple):
    node: IRNode | None
    parent: IRNode | None
    index: int | None
    reason: str


class _ScheduleItemTargetCandidate(NamedTuple):
    node: IRNode
    parent: IRNode
    index: int


def _resolved_path_ordinals(
    resolved_path: TreePath,
    source_address: LegalAddress | None,
) -> tuple[tuple[int, int], ...]:
    """Carry source duplicate selectors onto a recovered physical path.

    Transparent enacted wrappers (for example ``part``) may prefix a path that
    the source names directly.  A recovered diagnostic must shift the sparse
    ordinal coordinates with that prefix; otherwise selecting the second
    duplicate source section is reported as the unqualified first-looking
    physical section.  Only a proven contiguous suffix/prefix relationship is
    admitted; an unrelated path stays unqualified rather than inventing a
    coordinate frame.
    """

    if source_address is None or not source_address.ordinals:
        return ()
    source_path = source_address.path
    if not source_path or not resolved_path:
        return ()
    max_offset = len(resolved_path) - len(source_path)
    if max_offset >= 0:
        for offset in range(max_offset + 1):
            if resolved_path[offset:] == source_path:
                return tuple(
                    (index + offset, ordinal)
                    for index, ordinal in source_address.ordinals
                )
    # A recovery may select an ancestor of the source target.  Preserve only
    # ordinal coordinates that belong to that proven common prefix.
    for offset in range(len(resolved_path)):
        matched = len(resolved_path) - offset
        if matched <= len(source_path) and resolved_path[offset:] == source_path[:matched]:
            return tuple(
                (index + offset, ordinal)
                for index, ordinal in source_address.ordinals
                if index < matched
            )
    return ()


def _target_resolution_address_for_node(
    statute: IRStatute,
    target_node: IRNode,
    path_resolver: Callable[[IRNode], TreePath | None] | None = None,
    *,
    root_selector: str | None = None,
    source_address: LegalAddress | None = None,
) -> str:
    """Return a diagnostic legal-address string for a mutable replay node."""
    # ``LegalAddress.__str__`` is a display form and intentionally omits sparse
    # ordinals.  Recovery candidates are identity-bearing evidence, so render
    # them with the stable token that carries duplicate occurrence selectors.
    from lawvm.core.timeline_addresses import legal_address_identity_token

    if path_resolver is not None and isinstance(target_node, IRNode):
        resolved_path = path_resolver(target_node)
        if resolved_path is not None:
            resolved_root = (
                None
                if resolved_path and resolved_path[0][0] == "lawvm_root"
                else root_selector
            )
            return legal_address_identity_token(
                LegalAddress(
                    path=resolved_path,
                    ordinals=_resolved_path_ordinals(resolved_path, source_address),
                    root=resolved_root,
                )
            )

    def _walk(
        node: IRNode,
        path: tuple[tuple[str, str], ...],
        walk_root: str | None,
    ) -> str:
        if node is target_node:
            return legal_address_identity_token(
                LegalAddress(
                    path=path,
                    ordinals=_resolved_path_ordinals(path, source_address),
                    # A direct diagnostic caller may omit ``root_selector``.
                    # The selected forest root is still typed evidence: do not
                    # render a supplement node as a rootless body address just
                    # because the caller used the legacy helper signature.
                    root=root_selector if root_selector is not None else walk_root,
                )
            )
        for child in node.children:
            child_path = path
            child_kind = _uk_kind_value(child.kind)
            if child_kind.lower() != "body":
                child_path = (*path, (child_kind, str(child.label or "")))
            found = _walk(child, child_path, walk_root)
            if found:
                return found
        return ""

    for root in (statute.body, *statute.supplements):
        root_kind = _uk_kind_value(root.kind)
        root_path = ()
        walk_root = root_selector
        if root_kind.lower() != "body":
            root_path = ((root_kind, str(root.label or "")),)
            if walk_root is None:
                walk_root = UK_SUPPLEMENTS_ROOT
        found = _walk(root, root_path, walk_root)
        if found:
            return found
    return ""


class _TargetLookupSelf(Protocol):
    @property
    def statute(self) -> IRStatute: ...
    @property
    def adjudications_out(self) -> list[CompileAdjudication]: ...

    def _derive_target_eid(self, addr: LegalAddress) -> str: ...

    def _find_node_and_parent_statute(
        self,
        eid: str,
        *,
        allow_sequence_match: bool = True,
        root: str | None = None,
    ) -> NodeLookupResult: ...

    def _eid_candidate_matches_target_leaf(self, node: IRNode, target: LegalAddress) -> bool: ...

    def _target_lookup_cache_key(
        self,
        target: LegalAddress,
        *,
        allow_compound_subsection_alias: bool,
        allow_recursive_match: bool,
    ) -> TargetLookupKey: ...

    def _cached_target_lookup(self, key: TargetLookupKey) -> NodeLookupResult | None: ...

    def _store_target_lookup_cache(self, key: TargetLookupKey, result: NodeLookupResult) -> None: ...

    def _recursive_match_cache_key(
        self,
        node: IRNode,
        *,
        kind: str,
        label: str,
    ) -> tuple[int, str, str]: ...

    def _cached_recursive_match(self, key: tuple[int, str, str]) -> NodeLookupResult | None: ...

    def _store_recursive_match_cache(self, key: tuple[int, str, str], result: NodeLookupResult) -> None: ...

    def _cached_recursive_match_all(self, key: _RecursiveMatchAllKey) -> tuple[UKCanonicalNodeMatch, ...] | None: ...

    def _store_recursive_match_all_cache(self, key: _RecursiveMatchAllKey, matches: tuple[UKCanonicalNodeMatch, ...]) -> None: ...

    def _find_node_by_target(
        self,
        target: LegalAddress,
        *,
        allow_compound_subsection_alias: bool = False,
        allow_recursive_match: bool = True,
        target_resolution_op: LegalOperation | None = None,
    ) -> NodeLookupResult: ...

    def _tree_path_for_mutable_node(self, node: IRNode) -> TreePath | None: ...

    def _find_compound_subsection_candidate(
        self,
        curr_node: IRNode,
        label: str,
    ) -> UKCanonicalNodeMatch: ...

    def _find_recursive_match(
        self,
        node: IRNode,
        kind: str,
        label: str,
    ) -> NodeLookupResult: ...

    def _refuse_ambiguous_direct_siblings(
        self,
        *,
        target: LegalAddress,
        op: LegalOperation | None,
        matches: list[UKCanonicalNodeMatch],
        step_kind: str,
        step_label: str,
    ) -> None: ...

    def _unordinaled_direct_sibling_collision(
        self,
        target: LegalAddress,
    ) -> bool: ...


class UKReplayTargetLookupMixin:
    statute: IRStatute
    adjudications_out: list[CompileAdjudication]

    def _find_existing_insert_target_by_explicit_parent_leaf(
        self: _TargetLookupSelf,
        target: LegalAddress,
        op: LegalOperation,
    ) -> _ExistingInsertTargetResolution:
        if _action_name(op.action) != "insert" or op.payload is None:
            return _ExistingInsertTargetResolution(None, None, None, "")
        parent_addr = target.parent() if len(target.path) > 1 else None
        leaf_kind = _addr_leaf_kind(target)
        leaf_label = _addr_leaf_label(target)
        if parent_addr is None or not leaf_kind or not leaf_label:
            return _ExistingInsertTargetResolution(None, None, None, "")
        parent_candidate: IRNode | None = None
        parent_eid = self._derive_target_eid(parent_addr)
        if parent_eid:
            parent_candidate, _, _ = self._find_node_and_parent_statute(
                parent_eid,
                allow_sequence_match=False,
                root=uk_target_lookup_root(parent_addr),
            )
            if parent_candidate is not None and (
                not _uk_node_in_target_root(self.statute, parent_addr, parent_candidate)
                or not self._eid_candidate_matches_target_leaf(parent_candidate, parent_addr)
            ):
                parent_candidate = None
        if parent_candidate is None:
            parent_candidate, _, _ = self._find_node_by_target(
                parent_addr,
                allow_recursive_match=False,
            )
        if parent_candidate is None:
            return _ExistingInsertTargetResolution(None, None, None, "")
        for child_idx, child in enumerate(parent_candidate.children):
            if uk_match_kind_label(child, leaf_kind, leaf_label) and uk_existing_target_insert_gap(
                target,
                child,
                op,
            ):
                return _ExistingInsertTargetResolution(
                    child,
                    parent_candidate,
                    child_idx,
                    "explicit_parent_leaf_same_kind_label",
                )
        return _ExistingInsertTargetResolution(None, None, None, "")

    def _find_compound_subsection_candidate(
        self,
        curr_node: IRNode,
        label: str,
    ) -> UKCanonicalNodeMatch:
        """Match malformed UK shapes like legal subsection 8A stored as 8 -> a."""
        return uk_compound_subsection_candidate(
            curr_node,
            label,
            match_kind_label=uk_match_kind_label,
        )

    def _refuse_ambiguous_direct_siblings(
        self: _TargetLookupSelf,
        *,
        target: LegalAddress,
        op: LegalOperation | None,
        matches: list[UKCanonicalNodeMatch],
        step_kind: str,
        step_label: str,
    ) -> None:
        """Record a direct-sibling collision and leave the target unresolved.

        Same refusal as recursive descent: several matches and no ordinal do
        not authorize ``matches[0]``.
        """
        if op is None:
            return
        candidate_paths = tuple(
            f"{str(match[0].kind)}:{str(match[0].label or '')}" if match[0] is not None else "?"
            for match in matches
        )
        target_resolution_candidates = tuple(
            TargetResolutionCandidate(
                target=(
                    _target_resolution_address_for_node(
                        self.statute,
                        match[0],
                        path_resolver=self._tree_path_for_mutable_node,
                        root_selector=target.root,
                        source_address=target,
                    )
                    or (
                        f"{str(match[0].kind)}:{str(match[0].label or '')}"
                        if match[0] is not None
                        else "?"
                    )
                    if match[0] is not None
                    else "?"
                ),
                reason="direct_sibling_kind_label_match",
                detail={
                    "recovered_kind": (
                        str(match[0].kind) if match[0] is not None else ""
                    ),
                    "recovered_label": (
                        str(match[0].label or "")
                        if match[0] is not None
                        else ""
                    ),
                },
            )
            for match in matches
        )
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind=UK_REPLAY_TARGET_AMBIGUOUS_DIRECT_SIBLING_RULE_ID,
            message=(
                "UK replay refused a direct-sibling target: multiple children "
                "matched the expected kind/label and no ordinal selected one — "
                "ambiguous, not applied."
            ),
            op=op,
            detail=uk_replay_action_target_detail(
                op,
                target,
                blocking=True,
                family="target_resolution_recovery",
                original_target_path=legal_address_identity_token(target),
                recovered_path_step_kind=str(step_kind),
                recovered_path_step_label=str(step_label),
                candidate_count=len(matches),
                candidate_paths=candidate_paths,
                target_resolution=_uk_replay_ambiguous_direct_sibling_target_resolution_coverage(
                    target=target,
                    op=op,
                    candidate_count=len(matches),
                    candidates=target_resolution_candidates,
                ).to_diagnostic_detail(),
            ),
        )

    def _unordinaled_direct_sibling_collision(
        self: _TargetLookupSelf,
        target: LegalAddress,
    ) -> bool:
        """True when an unordinaled step has several direct kind/label matches.

        An eId hit is not an occurrence selector. The path walk refuses this
        shape; the eId fast path must not apply the first sibling instead.
        """

        if target.ordinals or not target.path:
            return False
        if _uk_target_address_shape_error(target) is not None:
            return False
        path = list(target.path)
        container = _addr_container(target)
        if container == "schedule":
            sched_label = path[0][1] if path else None
            remaining = path[1:]
            roots = uk_schedule_root_candidates(
                cast(list[IRNode], self.statute.supplements),
                sched_label=sched_label,
                remaining_path=tuple(remaining),
                match_kind_label=uk_match_kind_label,
            )
            path = remaining
        else:
            roots = [UKCanonicalNodeMatch(self.statute.body, None, None)]
        curr_nodes = [node for node, _, _ in roots if node is not None]
        if not curr_nodes:
            return False
        is_eur = _uk_statute_is_eur_metadata(self.statute)
        for p_kind, p_label in path:
            next_nodes: list[IRNode] = []
            for curr_node in curr_nodes:
                direct: list[IRNode] = []
                for child in curr_node.children:
                    if is_eur:
                        child_kind = _uk_kind_value(child.kind).lower()
                        target_kind = str(p_kind).lower()
                        if child_kind == "paragraph" and target_kind == "subsection":
                            continue
                        if child_kind == "subsection" and target_kind == "paragraph":
                            continue
                    if uk_match_kind_label(child, p_kind, p_label):
                        direct.append(child)
                if len(direct) > 1:
                    return True
                next_nodes.extend(direct)
            if not next_nodes:
                return False
            curr_nodes = next_nodes
        return False

    def _find_node_by_target(
        self: _TargetLookupSelf,
        target: LegalAddress,
        *,
        allow_compound_subsection_alias: bool = False,
        allow_recursive_match: bool = True,
        target_resolution_op: LegalOperation | None = None,
    ) -> NodeLookupResult:
        """Find a node and its parent by LegalAddress path."""
        # Keep direct helper callers behind the same typed root/shape firewall
        # as ``UKReplayExecutor.apply_op``.  Without this early guard a helper
        # invoked during insertion/recovery could bypass the executor's
        # diagnostic path and silently search the wrong compartment.
        if _uk_target_address_shape_error(target) is not None:
            return NodeLookupResult(node=None, parent=None, index=None)
        cache_key = None
        if target_resolution_op is None:
            cache_key = self._target_lookup_cache_key(
                target,
                allow_compound_subsection_alias=allow_compound_subsection_alias,
                allow_recursive_match=allow_recursive_match,
            )
            cached = self._cached_target_lookup(cache_key)
            if cached is not None:
                return cached
            target_eid = self._derive_target_eid(target)
            # An EID identifies a node, but it does not identify the ordinal
            # occurrence of a duplicate label at a path step.  Bypass the
            # fast path whenever the source carried an explicit ordinal so a
            # sibling-aware path walk remains authoritative.
            if (
                target_eid
                and not target.ordinals
                and not self._unordinaled_direct_sibling_collision(target)
            ):
                node, parent, idx = self._find_node_and_parent_statute(
                    target_eid,
                    allow_sequence_match=False,
                    root=uk_target_lookup_root(target),
                )
                if node is not None and _uk_node_in_target_root(self.statute, target, node) and self._eid_candidate_matches_target_leaf(node, target):
                    result = NodeLookupResult(node=node, parent=parent, index=idx)
                    self._store_target_lookup_cache(cache_key, result)
                    return result

        def _find(address: LegalAddress) -> NodeLookupResult:
            path = list(address.path)
            container = _addr_container(address)
            path_index_offset = 1 if container == "schedule" and path else 0

            # 1. Resolve top-level container
            roots: list[UKCanonicalNodeMatch] = []
            if container == "schedule":
                # First path segment is ("schedule", label)
                sched_label = path[0][1] if path else None
                remaining = path[1:]
                root_ordinal = address.ordinal_at(0) if path else None
                if root_ordinal is None:
                    roots = uk_schedule_root_candidates(
                        cast(list[IRNode], self.statute.supplements),
                        sched_label=sched_label,
                        remaining_path=tuple(remaining),
                        match_kind_label=uk_match_kind_label,
                    )
                else:
                    # ``uk_schedule_root_candidates`` deliberately stops at
                    # the first matching label for legacy, ordinal-free
                    # addresses.  An explicit LegalAddress ordinal instead
                    # selects the requested occurrence among all matching
                    # schedule roots, keeping duplicate schedule labels
                    # addressable and preventing a first-match fallback.
                    schedules = cast(list[IRNode], self.statute.supplements)
                    if sched_label:
                        roots = [
                            UKCanonicalNodeMatch(schedule, None, index)
                            for index, schedule in enumerate(schedules)
                            if uk_match_kind_label(schedule, "schedule", sched_label)
                        ]
                        if not roots and len(schedules) == 1:
                            schedule = schedules[0]
                            if not _clean_num(str(schedule.label or "")):
                                roots = [UKCanonicalNodeMatch(schedule, None, 0)]
                    else:
                        roots = [
                            UKCanonicalNodeMatch(schedule, None, index)
                            for index, schedule in enumerate(schedules)
                            if not _clean_num(str(schedule.label or ""))
                        ]
                    if not 1 <= root_ordinal <= len(roots):
                        return NodeLookupResult(node=None, parent=None, index=None)
                    roots = [roots[root_ordinal - 1]]
                if sched_label and roots and not remaining:
                    sch, _, idx = roots[0]
                    return NodeLookupResult(node=cast(IRNode, sch), parent=None, index=idx)
                if not sched_label and len(roots) == 1 and not remaining:
                    sch, _, idx = roots[0]
                    return NodeLookupResult(node=cast(IRNode, sch), parent=None, index=idx)
                path = remaining
            else:
                roots = [UKCanonicalNodeMatch(self.statute.body, None, None)]
            if not roots:
                return NodeLookupResult(node=None, parent=None, index=None)

            is_eur = _uk_statute_is_eur_metadata(self.statute)
            curr_cands = roots
            for path_step, (p_kind, p_label) in enumerate(path):
                legal_ordinal = address.ordinal_at(path_index_offset + path_step)
                next_cands: list[UKCanonicalNodeMatch] = []
                ambiguous_direct: list[UKCanonicalNodeMatch] = []
                for curr_node, _, _ in curr_cands:
                    if curr_node is None:
                        continue
                    direct_matches: list[UKCanonicalNodeMatch] = []
                    for i, child in enumerate(curr_node.children):
                        if is_eur:
                            nk = _uk_kind_value(child.kind).lower()
                            tk = str(p_kind).lower()
                            if nk == "paragraph" and tk == "subsection":
                                continue
                            if nk == "subsection" and tk == "paragraph":
                                continue
                        if uk_match_kind_label(child, p_kind, p_label):
                            direct_matches.append(UKCanonicalNodeMatch(child, curr_node, i))
                    if direct_matches:
                        if legal_ordinal is None and len(direct_matches) > 1:
                            ambiguous_direct.extend(direct_matches)
                        elif legal_ordinal is None:
                            next_cands.extend(direct_matches)
                        elif legal_ordinal <= len(direct_matches):
                            next_cands.append(direct_matches[legal_ordinal - 1])
                    elif allow_compound_subsection_alias and p_kind.lower() == "subsection" and p_label:
                        compound = self._find_compound_subsection_candidate(curr_node, p_label)
                        if compound[0] is not None and legal_ordinal in (None, 1):
                            next_cands.append(compound)
                if ambiguous_direct:
                    self._refuse_ambiguous_direct_siblings(
                        target=target,
                        op=target_resolution_op,
                        matches=ambiguous_direct,
                        step_kind=str(p_kind),
                        step_label=str(p_label),
                    )
                    return NodeLookupResult(node=None, parent=None, index=None)
                if not next_cands:
                    if container == "schedule":
                        if str(p_kind).lower() == "schedule_entry":
                            partition_matches = (
                                uk_schedule_partition_schedule_entry_matches(
                                    curr_cands,
                                    p_label=p_label,
                                    match_kind_label=uk_match_kind_label,
                                )
                            )
                            partition_rule_id = (
                                UK_REPLAY_SCHEDULE_PARTITION_TRANSPARENT_SCHEDULE_ENTRY_RESOLVED_RULE_ID
                            )
                        else:
                            partition_matches = uk_schedule_partition_transparent_matches(
                                curr_cands,
                                p_kind=p_kind,
                                p_label=p_label,
                                match_kind_label=uk_match_kind_label,
                            )
                            partition_rule_id = (
                                UK_REPLAY_SCHEDULE_PARTITION_TRANSPARENT_PARAGRAPH_RESOLVED_RULE_ID
                            )
                        if legal_ordinal is not None:
                            partition_matches = (
                                [partition_matches[legal_ordinal - 1]]
                                if legal_ordinal <= len(partition_matches)
                                else []
                            )
                        if len(partition_matches) == 1:
                            resolved_node, resolved_parent, _resolved_idx = partition_matches[0]
                            if (
                                target_resolution_op is not None
                                and resolved_node is not None
                            ):
                                is_schedule_entry = (
                                    str(p_kind).lower() == "schedule_entry"
                                )
                                _append_uk_replay_adjudication(
                                    self.adjudications_out,
                                    kind=partition_rule_id,
                                    message=(
                                        "UK replay resolved an explicit schedule "
                                        f"{'definition entry' if is_schedule_entry else 'paragraph'} "
                                        "target by descending transparently through Part/"
                                        "crossheading partition wrappers to the single "
                                        f"matching {'definition entry' if is_schedule_entry else 'paragraph'}."
                                    ),
                                    op=target_resolution_op,
                                    detail=uk_replay_action_target_detail(
                                        target_resolution_op,
                                        target,
                                        blocking=False,
                                        paragraph_label=str(p_label),
                                        definition_term=(
                                            str(p_label) if is_schedule_entry else ""
                                        ),
                                        wrapper_kind=_uk_kind_value(resolved_parent.kind)
                                        if resolved_parent is not None
                                        else "",
                                        family="target_resolution_recovery",
                                        quirks_disposition=QuirksDisposition.APPLY,
                                        target_resolution=_uk_replay_schedule_partition_transparent_target_resolution_coverage(
                                            partition_rule_id=partition_rule_id,
                                            target=target,
                                            op=target_resolution_op,
                                            is_schedule_entry=is_schedule_entry,
                                            paragraph_label=str(p_label),
                                            wrapper_kind=(
                                                _uk_kind_value(resolved_parent.kind)
                                                if resolved_parent is not None
                                                else ""
                                            ),
                                        ).to_diagnostic_detail(),
                                    ),
                                )
                            next_cands = partition_matches
                    if not next_cands and container == "schedule":
                        ordinal_matches = uk_schedule_ordinal_paragraph_matches(
                            curr_cands,
                            p_kind=p_kind,
                            p_label=p_label,
                        )
                        if legal_ordinal is not None:
                            ordinal_matches = (
                                [ordinal_matches[legal_ordinal - 1]]
                                if legal_ordinal <= len(ordinal_matches)
                                else []
                            )
                        if ordinal_matches:
                            if target_resolution_op is not None:
                                for resolved_node, resolved_parent, _resolved_idx in ordinal_matches:
                                    if resolved_node is None:
                                        continue
                                    if (
                                        _uk_kind_value(resolved_node.kind) == "paragraph"
                                        and resolved_parent is not None
                                        and _uk_kind_value(resolved_parent.kind) == "p1group"
                                        and not _clean_num(str(resolved_parent.label or ""))
                                    ):
                                        _append_uk_replay_adjudication(
                                            self.adjudications_out,
                                            kind=_UK_REPLAY_SCHEDULE_P1GROUP_PARAGRAPH_WRAPPER_RESOLVED_RULE_ID,
                                            message=(
                                                "UK replay resolved an explicit schedule paragraph "
                                                "target through an unlabeled p1group wrapper with a "
                                                "single exactly labelled paragraph child."
                                            ),
                                            op=target_resolution_op,
                                            detail=uk_replay_action_target_detail(
                                                target_resolution_op,
                                                target,
                                                blocking=False,
                                                paragraph_label=str(p_label),
                                                wrapper_kind="p1group",
                                                family="target_resolution_recovery",
                                                quirks_disposition=QuirksDisposition.APPLY,
                                                target_resolution=_uk_replay_schedule_p1group_paragraph_wrapper_target_resolution_coverage(
                                                    target=target,
                                                    op=target_resolution_op,
                                                    paragraph_label=str(p_label),
                                                ).to_diagnostic_detail(),
                                            ),
                                        )
                                        break
                            next_cands = ordinal_matches
                    if not next_cands:
                        if allow_recursive_match:
                            all_recursive: list[UKCanonicalNodeMatch] = []
                            for curr_node, _, _ in curr_cands:
                                if curr_node is None:
                                    continue
                                # Short-circuit: once we have ≥2 matches we
                                # already know the result is ambiguous.
                                if len(all_recursive) >= 2:
                                    break
                                rma_key: _RecursiveMatchAllKey = (
                                    id(curr_node),
                                    str(p_kind),
                                    str(p_label),
                                )
                                cached_all = self._cached_recursive_match_all(rma_key)
                                if cached_all is not None:
                                    all_recursive.extend(cached_all)
                                else:
                                    per_node: list[UKCanonicalNodeMatch] = []
                                    uk_recursive_kind_match_all(
                                        curr_node,
                                        kind=str(p_kind),
                                        label=str(p_label),
                                        match_kind_label=uk_match_kind_label,
                                        out=per_node,
                                    )
                                    self._store_recursive_match_all_cache(
                                        rma_key, tuple(per_node)
                                    )
                                    all_recursive.extend(per_node)
                            if legal_ordinal is not None:
                                all_recursive = (
                                    [all_recursive[legal_ordinal - 1]]
                                    if legal_ordinal <= len(all_recursive)
                                    else []
                                )
                            if len(all_recursive) == 1:
                                res_node, res_p, res_i = all_recursive[0]
                                if target_resolution_op is not None:
                                    recovered_target = _target_resolution_address_for_node(
                                        self.statute,
                                        cast(IRNode, res_node),
                                        path_resolver=self._tree_path_for_mutable_node,
                                        root_selector=target.root,
                                        source_address=target,
                                    ) or legal_address_identity_token(target)
                                    _append_uk_replay_adjudication(
                                        self.adjudications_out,
                                        kind=UK_REPLAY_TARGET_RESOLVED_BY_RECURSIVE_DESCENT_RULE_ID,
                                        message=(
                                            "UK replay resolved a target step by recursive "
                                            "descent because the direct path failed but exactly "
                                            "one deeper descendant matched the expected "
                                            "kind/label."
                                        ),
                                        op=target_resolution_op,
                                        detail=uk_replay_recovery_action_target_detail(
                                            target_resolution_op,
                                            target,
                                            family="target_resolution_recovery",
                                            recovered_kind=str(res_node.kind) if res_node is not None else "",
                                            recovered_label=str(res_node.label or "") if res_node is not None else "",
                                            original_target_path=legal_address_identity_token(
                                                target
                                            ),
                                            recovered_path_step_kind=str(p_kind),
                                            recovered_path_step_label=str(p_label),
                                            recovered_target=recovered_target,
                                            target_resolution=_uk_replay_recursive_descent_resolved_target_resolution_coverage(
                                                target=target,
                                                op=target_resolution_op,
                                                recovered_target=recovered_target,
                                                recovered_kind=(
                                                    str(res_node.kind) if res_node is not None else ""
                                                ),
                                                recovered_label=(
                                                    str(res_node.label or "")
                                                    if res_node is not None
                                                    else ""
                                                ),
                                            ).to_diagnostic_detail(),
                                        ),
                                    )
                                next_cands.append(
                                    UKCanonicalNodeMatch(
                                        cast(IRNode, res_node),
                                        res_p,
                                        res_i,
                                    )
                                )
                            elif len(all_recursive) > 1:
                                candidate_paths = tuple(
                                    f"{str(m[0].kind)}:{str(m[0].label or '')}" if m[0] is not None else "?"
                                    for m in all_recursive
                                )
                                target_resolution_candidates = tuple(
                                    TargetResolutionCandidate(
                                        target=(
                                            _target_resolution_address_for_node(
                                                self.statute,
                                                match[0],
                                                path_resolver=self._tree_path_for_mutable_node,
                                                root_selector=target.root,
                                                source_address=target,
                                            )
                                            or (
                                                f"{str(match[0].kind)}:{str(match[0].label or '')}"
                                                if match[0] is not None
                                                else "?"
                                            )
                                            if match[0] is not None
                                            else "?"
                                        ),
                                        reason="recursive_descendant_kind_label_match",
                                        detail={
                                            "recovered_kind": (
                                                str(match[0].kind) if match[0] is not None else ""
                                            ),
                                            "recovered_label": (
                                                str(match[0].label or "")
                                                if match[0] is not None
                                                else ""
                                            ),
                                        },
                                    )
                                    for match in all_recursive
                                )
                                if target_resolution_op is not None:
                                    _append_uk_replay_adjudication(
                                        self.adjudications_out,
                                        kind=UK_REPLAY_TARGET_AMBIGUOUS_RECURSIVE_DESCENT_RULE_ID,
                                        message=(
                                            "UK replay refused recursive-descent target "
                                            "recovery: multiple descendants matched the "
                                            "expected kind/label — ambiguous, not applied."
                                        ),
                                        op=target_resolution_op,
                                        detail=uk_replay_action_target_detail(
                                            target_resolution_op,
                                            target,
                                            blocking=True,
                                            family="target_resolution_recovery",
                                            original_target_path=legal_address_identity_token(
                                                target
                                            ),
                                            recovered_path_step_kind=str(p_kind),
                                            recovered_path_step_label=str(p_label),
                                            candidate_count=len(all_recursive),
                                            candidate_paths=candidate_paths,
                                            target_resolution=_uk_replay_ambiguous_recursive_descent_target_resolution_coverage(
                                                target=target,
                                                op=target_resolution_op,
                                                candidate_count=len(all_recursive),
                                                candidates=target_resolution_candidates,
                                            ).to_diagnostic_detail(),
                                        ),
                                    )
                                # Do not populate next_cands — ambiguity means no resolution
                if not next_cands:
                    return NodeLookupResult(node=None, parent=None, index=None)
                curr_cands = next_cands
            if not curr_cands:
                return NodeLookupResult(node=None, parent=None, index=None)
            node, parent, idx = curr_cands[0]
            if node is None:
                return NodeLookupResult(node=None, parent=None, index=None)
            return NodeLookupResult(
                node=node,
                parent=parent,
                index=idx,
            )

        if uk_is_explicit_direct_section_paragraph_target(target):
            raw_node = _find(target)
            if raw_node[0] is not None:
                if cache_key is not None:
                    self._store_target_lookup_cache(cache_key, raw_node)
                return raw_node
        result = _find(canonicalize_uk_address(target))
        if cache_key is not None:
            self._store_target_lookup_cache(cache_key, result)
        return result

    def _find_unique_schedule_item_for_source_parent_substitution_range_target(
        self: _TargetLookupSelf,
        target: LegalAddress,
        op: LegalOperation,
    ) -> NodeLookupResult:
        """Resolve feed `Sch. N para. (d)` shape to a unique schedule item.

        This recovery is available only for ops whose lowering witness proved a
        source-parent sibling-range substitution. It does not authorize general
        schedule paragraph-to-item fallback.
        """
        if op.witness_rule_id != _UK_SOURCE_PARENT_SUBSTITUTION_RANGE_PAYLOAD_RULE_ID:
            return NodeLookupResult(node=None, parent=None, index=None)
        if _addr_container(target) != "schedule" or len(tuple(target.path)) != 2:
            return NodeLookupResult(node=None, parent=None, index=None)
        schedule_label = target.path[0][1]
        target_kind, target_label_raw = target.path[1]
        target_label = _source_parent_range_label(target_label_raw)
        if target_kind != "paragraph" or not re.fullmatch(r"[a-z]", target_label, re.I):
            return NodeLookupResult(node=None, parent=None, index=None)
        if op.payload is not None:
            payload_kind = _uk_kind_value(op.payload.kind).lower()
            payload_label = _source_parent_range_label(op.payload.label or "")
            if payload_kind != "item" or payload_label != target_label:
                return NodeLookupResult(node=None, parent=None, index=None)

        roots = uk_schedule_root_candidates(
            cast(list[IRNode], self.statute.supplements),
            sched_label=schedule_label,
            remaining_path=(),
            match_kind_label=uk_match_kind_label,
        )
        candidates: list[_ScheduleItemTargetCandidate] = []

        def _walk(parent: IRNode) -> None:
            for child_idx, child in enumerate(parent.children):
                if (
                    _uk_kind_value(child.kind).lower() == "item"
                    and _source_parent_range_label(child.label or "") == target_label
                ):
                    candidates.append(_ScheduleItemTargetCandidate(child, parent, child_idx))
                _walk(child)

        for root, _root_parent, _root_idx in roots:
            _walk(cast(IRNode, root))
        if len(candidates) != 1:
            return NodeLookupResult(node=None, parent=None, index=None)
        recovered_node, recovered_parent, recovered_idx = candidates[0]
        recovered_target = _target_resolution_address_for_node(
            self.statute,
            recovered_node,
            path_resolver=self._tree_path_for_mutable_node,
            root_selector=target.root,
            source_address=target,
        ) or legal_address_identity_token(target)
        _append_uk_replay_adjudication(
            self.adjudications_out,
            kind=_UK_REPLAY_SCHEDULE_ITEM_TARGET_FROM_PARENT_SUBSTITUTION_RULE_ID,
            message=(
                "UK replay resolved a source-parent substitution-range target "
                "whose effect feed names a schedule item as a schedule paragraph."
            ),
            op=op,
            detail=uk_replay_recovery_action_target_detail(
                op,
                target,
                family="target_resolution_recovery",
                recovered_kind=_uk_kind_value(recovered_node.kind),
                recovered_label=recovered_node.label or "",
                recovery_target=recovered_target,
                source_shape="source_parent_substitution_range_payload",
                source_rule_id=_UK_SOURCE_PARENT_SUBSTITUTION_RANGE_PAYLOAD_RULE_ID,
            ),
        )
        return NodeLookupResult(
            node=recovered_node,
            parent=recovered_parent,
            index=recovered_idx,
        )

    def _find_recursive_match(
        self: _TargetLookupSelf, node: IRNode, kind: str, label: str
    ) -> NodeLookupResult:
        cache_key = self._recursive_match_cache_key(node, kind=kind, label=label)
        cached = self._cached_recursive_match(cache_key)
        if cached is not None:
            return cached
        result = uk_recursive_kind_match(
            node,
            kind=str(kind),
            label=label,
            match_kind_label=uk_match_kind_label,
        )
        typed_result = NodeLookupResult(
            node=result[0],
            parent=result[1],
            index=result[2],
        )
        self._store_recursive_match_cache(cache_key, typed_result)
        return typed_result

    def _empty_schedule_root_shape_gap(self, target: LegalAddress) -> bool:
        """Return True when a descendant target lands under an empty schedule root."""
        if _addr_container(target) != "schedule" or len(target.path) <= 1:
            return False
        sched_label = target.path[0][1] if target.path else None
        if not sched_label:
            return False
        for sch in self.statute.supplements:
            if uk_match_kind_label(sch, "schedule", sched_label):
                return len(sch.children) == 0
        return False
