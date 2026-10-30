"""Bounded replay seams for Korean typed amendment claims.

The source-language parser lives in the Korean replay_parser module; this
module lowers its typed claims through the immutable IR/tree-ops seam against
two observed snapshots. The Legalize detail cache is useful source footing,
but it is not by itself an authority-bearing Gazette stream. Exact semantic
matches therefore remain distinct from strict admission, and unrelated
source residuals stay visible instead of authorizing replay.
"""

import hashlib
import json
import re
import sys
from argparse import Namespace
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation, TextOccurrenceSelection
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import StructuralAction, TextPatchKindEnum
from lawvm.core.tree_ops import (
    AmbiguousLookupError,
    MissingPathError,
    insert_sorted_witnessed,
    remove_at_witnessed,
    replace_at_witnessed,
    resolve_required,
)
from lawvm.korea.replay_transport import (
    _allows_comma_conjunction_normalization,
    _allows_dot_variant_normalization,
    _allows_form_prefix_normalization,
    _allows_list_separator_normalization,
    _allows_whitespace_normalization,
    _replace_comma_conjunction_variant_text,
    _replace_dot_payload_variant_from_post,
    _replace_dot_payload_variant_text,
    _replace_dot_variant_operation_text,
    _replace_dot_variant_text,
    _replace_form_prefix_variant_text,
    _replace_list_separator_variant_text,
    _replace_quoted_insertion_text,
    _replace_whitespace_variant_text,
)
from lawvm.korea.replay_parser import (
    KoreanArticleInsertionClaim,
    KoreanArticleInsertionGroupClaim,
    KoreanArticleRepealClaim,
    KoreanArticleReplacementClaim,
    KoreanArticleReplacementGroupClaim,
    KoreanGazetteWitness,
    KoreanQuotedDeletionClaim,
    KoreanQuotedInsertion,
    KoreanQuotedInsertionClaim,
    KoreanQuotedInsertionGroupClaim,
    KoreanQuotedReplacement,
    KoreanQuotedReplacementClaim,
    KoreanQuotedTarget,
    KoreanQuotedTargetSet,
    KoreanReplayBatchParseResult,
    KoreanReplayClaim,
    KoreanReplayFinding,
    KoreanReplayParseResult,
    KoreanReplayStatus,
    KoreanRevisionChainWitness,
    KoreanScopedInsertionClaim,
    KoreanScopedInsertionGroupClaim,
    KoreanScopedRepealClaim,
    KoreanScopedReplacementClaim,
    KoreanScopedReplacementGroupClaim,
    KoreanStrictStatus,
    KoreanTargetDistribution,
    _finding,
    _structured_article_payload,
    _structured_scoped_payload,
    parse_korean_quoted_replacement,
    parse_korean_quoted_replacement_batch,
)
from lawvm.korea.observed_state import (
    KoreanObservedNode,
    KoreanObservedState,
    observe_korean_archive_locator,
)
from lawvm.korea.replay_lowering import (
    _hash_map,
    _lower_unique_descendant_text_targets,
    _make_operations,
    _map_operations_to_observed_targets,
    _observed_target,
    _repeal_placeholder_reuse_paths,
    _resolve_optional,
    _state_to_effective_ir,
    _state_to_ir,
)
from lawvm.korea.replay_normalization import (
    _batch_target_children_unowned,
    _article_insertion_structured_finding,
    _article_replacement_structured_finding,
    _continuation_deletion_text,
    _heading_facet_has_editorial_marker,
    _heading_facet_projection_text,
    _normalize_article_insertion_operations,
    _normalize_article_replacement_operations,
    _normalize_scoped_operations,
    _replace_heading_facet_text,
    _replace_surface_occurrences,
    _scoped_insertion_structured_finding,
    _scoped_replacement_structured_finding,
    _surface_occurrence_count,
)
_DETAIL_LOCATOR_RE = re.compile(r"^kr://legalize/cache/detail/[0-9]+\.xml$")

@dataclass(frozen=True, slots=True)
class KoreanReplayTargetDigest:
    """Before/replayed/after hashes for one exact claim target."""

    address: LegalAddress
    pre_sha256: str
    replayed_sha256: str
    post_sha256: str

    @property
    def exact(self) -> bool:
        return self.replayed_sha256 == self.post_sha256

    def to_jsonable(self) -> dict[str, object]:
        return {
            "address": str(self.address),
            "pre_sha256": self.pre_sha256,
            "replayed_sha256": self.replayed_sha256,
            "post_sha256": self.post_sha256,
            "exact": self.exact,
        }


@dataclass(frozen=True, slots=True)
class KoreanReplayAccount:
    """Semantic replay account plus strict-admission residuals."""

    source_locator: str
    pre_locator: str
    post_locator: str
    replay_status: KoreanReplayStatus
    strict_status: KoreanStrictStatus
    target: LegalAddress | None
    operations: tuple[LegalOperation, ...]
    applied_operations: tuple[LegalOperation, ...]
    changed_paths: tuple[str, ...]
    pre_root_sha256: str
    replayed_root_sha256: str
    post_root_sha256: str
    pre_target_sha256: str
    replayed_target_sha256: str
    post_target_sha256: str
    target_exact: bool
    findings: tuple[KoreanReplayFinding, ...]
    claim: KoreanReplayClaim | None = None
    gazette_witness: KoreanGazetteWitness | None = None
    chain_witness: KoreanRevisionChainWitness | None = None
    target_digests: tuple[KoreanReplayTargetDigest, ...] = ()
    migration_events: tuple[MigrationEvent, ...] = ()

    @property
    def blocking(self) -> bool:
        return self.strict_status is KoreanStrictStatus.BLOCKED

    def as_summary(self) -> dict[str, object]:
        return {
            "schema": "lawvm.kr.replay_account.v1",
            "rule_id": self.claim.rule_id if self.claim is not None else "kr.replay.unknown.v1",
            "source_locator": self.source_locator,
            "pre_locator": self.pre_locator,
            "post_locator": self.post_locator,
            "replay_status": self.replay_status.value,
            "strict_status": self.strict_status.value,
            "target": str(self.target) if self.target else None,
            "candidate_operation_count": len(self.operations),
            "replay_operation_count": len(self.applied_operations),
            "changed_paths": list(self.changed_paths),
            "pre_root_sha256": self.pre_root_sha256,
            "replayed_root_sha256": self.replayed_root_sha256,
            "post_root_sha256": self.post_root_sha256,
            "pre_target_sha256": self.pre_target_sha256,
            "replayed_target_sha256": self.replayed_target_sha256,
            "post_target_sha256": self.post_target_sha256,
            "target_exact": self.target_exact,
            "target_count": len(self.target_digests) or (1 if self.target else 0),
            "target_digests": [digest.to_jsonable() for digest in self.target_digests],
            "findings": len(self.findings),
            "blocking_findings": sum(1 for finding in self.findings if finding.blocking),
            "authority": "conditional_replay_candidate",
            "replay_authorized": False,
            "gazette_witness": self.gazette_witness.to_jsonable() if self.gazette_witness else None,
            "chain_witness": self.chain_witness.to_jsonable() if self.chain_witness else None,
            "migration_events": [
                {
                    "event_id": event.event_id,
                    "kind": event.kind,
                    "from_address": str(event.from_address),
                    "to_address": str(event.to_address),
                    "effective": event.effective,
                    "source_statute": event.source_statute,
                }
                for event in self.migration_events
            ],
        }

    def to_jsonable(self) -> dict[str, object]:
        operations = [
            {
                "op_id": operation.op_id,
                "sequence": operation.sequence,
                "action": operation.action.value,
                "target": str(operation.target),
                "destination": str(operation.destination) if operation.destination else None,
                "witness_rule_id": operation.witness_rule_id,
                "raw_text": operation.raw_text,
                "text_patch": (
                    {
                        "kind": operation.text_patch.kind.value,
                        "match_text": operation.text_patch.selector.match_text,
                        "replacement": operation.text_patch.replacement,
                    }
                    if operation.text_patch is not None
                    else None
                ),
                "payload": operation.payload.to_jsonable_dict() if operation.payload is not None else None,
            }
            for operation in self.operations
        ]
        return {
            **self.as_summary(),
            "claim": self.claim.to_jsonable() if self.claim else None,
            "operations": operations,
            "applied_operation_ids": [operation.op_id for operation in self.applied_operations],
            "findings_detail": [finding.to_jsonable() for finding in self.findings],
        }


# IR conversion, target resolution, and typed operation lowering live in
# replay_lowering.py; the orchestrator below consumes those helpers.

@dataclass(frozen=True, slots=True)
class KoreanBatchReplayAccount:
    """Observation-only fold of all typed claims in one amendment.

    The ordinary replay account is intentionally target-scoped: it answers
    whether one claim can explain its target while preserving unrelated
    operations as a residual.  This carrier records the separate proof that a
    *set* of already-typed claims composes to the observed post-state.  It does
    not carry Gazette/history witnesses and therefore never grants strict
    authority.
    """

    source_locator: str
    replay_status: KoreanReplayStatus
    pre_root_sha256: str
    replayed_root_sha256: str
    post_root_sha256: str
    applied_operations: tuple[LegalOperation, ...]
    findings: tuple[KoreanReplayFinding, ...]
    migration_events: tuple[MigrationEvent, ...] = ()

    @property
    def exact(self) -> bool:
        return self.replay_status is KoreanReplayStatus.EXACT

    @property
    def blocking(self) -> bool:
        return any(finding.blocking for finding in self.findings)

    def as_summary(self) -> dict[str, object]:
        return {
            "schema": "lawvm.kr.replay_batch_account.v1",
            "source_locator": self.source_locator,
            "replay_status": self.replay_status.value,
            "pre_root_sha256": self.pre_root_sha256,
            "replayed_root_sha256": self.replayed_root_sha256,
            "post_root_sha256": self.post_root_sha256,
            "applied_operation_count": len(self.applied_operations),
            "findings": len(self.findings),
            "blocking_findings": sum(1 for finding in self.findings if finding.blocking),
            "authority": "conditional_replay_candidate",
            "replay_authorized": False,
            "migration_event_count": len(self.migration_events),
        }


def _migration_events_for_operations(
    operations: tuple[LegalOperation, ...] | list[LegalOperation],
    state: KoreanObservedState,
) -> tuple[MigrationEvent, ...]:
    """Project landed typed renumber operations into lineage evidence."""

    identity = state.identity
    if identity is None:
        return ()
    effective = identity.effective_date
    if len(effective) == 8 and effective.isdigit():
        effective = f"{effective[:4]}-{effective[4:6]}-{effective[6:]}"
    events: list[MigrationEvent] = []
    for operation in operations:
        if operation.action is not StructuralAction.RENUMBER:
            continue
        destination = operation.destination
        if destination is None:
            continue
        digest = hashlib.sha256(
            f"{identity.law_id}\0{operation.op_id}\0{operation.target}\0{destination}".encode()
        ).hexdigest()[:24]
        events.append(
            MigrationEvent(
                event_id=f"kr-renumber-{digest}",
                kind="renumber",
                from_address=operation.target,
                to_address=destination,
                effective=effective,
                source_statute=identity.law_id,
                witness=operation.parse_witness,
            )
        )
    return tuple(events)


_KOREAN_PARAGRAPH_MARKERS = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"


def _renumbered_marker_text(
    text: str,
    *,
    source: LegalAddress,
    destination: LegalAddress,
) -> str:
    """Carry a typed child relabel through its rendered ordinal marker."""

    if not text or source.leaf_kind() != destination.leaf_kind():
        return text
    old_label = source.leaf_label()
    new_label = destination.leaf_label()
    if source.leaf_kind() == "paragraph":
        if not old_label.isdigit() or not new_label.isdigit():
            return text
        old_number = int(old_label)
        new_number = int(new_label)
        if not (1 <= old_number <= len(_KOREAN_PARAGRAPH_MARKERS)):
            return text
        if not (1 <= new_number <= len(_KOREAN_PARAGRAPH_MARKERS)):
            return text
        old_marker = _KOREAN_PARAGRAPH_MARKERS[old_number - 1]
        new_marker = _KOREAN_PARAGRAPH_MARKERS[new_number - 1]
    elif source.leaf_kind() in {"item", "subitem"}:
        old_marker = f"{old_label}."
        new_marker = f"{new_label}."
    else:
        return text
    if not text.startswith(old_marker):
        return text
    return new_marker + text[len(old_marker) :]


def korea_occurrence_selection(occurrence: int) -> TextOccurrenceSelection | None:
    """Korea legacy integer: -1 replaces every hit.

    Any other integer keeps the unique-cardinality refusal. It is not an
    each-place reading of 0, and it is not a first-of-many reading.
    """

    if occurrence == -1:
        return TextOccurrenceSelection.EACH
    return None


def _korea_replace_last_literal(text: str, needle: str, replacement: str) -> str | None:
    if not needle:
        return None
    start = text.rfind(needle)
    if start < 0:
        return None
    return text[:start] + replacement + text[start + len(needle) :]


def _apply_korean_batch_operation(
    current: IRNode,
    operation: LegalOperation,
    *,
    observed_post_text: str | None = None,
) -> tuple[IRNode, KoreanReplayFinding | None]:
    """Apply one already-lowered operation with an auditable tree write.

    ``observed_post_text`` is an evidence-only transport witness for typed
    quoted replacements.  It is deliberately not used to resolve targets or
    choose an operation.
    """

    path = operation.target.path
    operation_finding: KoreanReplayFinding | None = None
    if operation.action is StructuralAction.REPLACE:
        if operation.payload is None:
            return current, _finding(
                "kr.replay.batch_apply.payload_missing",
                "batch operation has no structural replacement payload",
                snippet=operation.raw_text or str(operation.target),
            )
        try:
            outcome = replace_at_witnessed(
                current,
                path,
                operation.payload,
                op_id=operation.op_id,
                helper="lawvm.korea.replay.batch_replace",
            )
        except (MissingPathError, AmbiguousLookupError) as exc:
            return current, _finding(
                "kr.replay.batch_apply.target_unresolved",
                "batch replacement target is absent or ambiguous",
                snippet=f"{path}: {exc}",
            )
    elif operation.action is StructuralAction.INSERT:
        if operation.payload is None:
            return current, _finding(
                "kr.replay.batch_apply.payload_missing",
                "batch operation has no structural insertion payload",
                snippet=operation.raw_text or str(operation.target),
            )
        if _resolve_optional(current, path) is not None:
            return current, _finding(
                "kr.replay.batch_apply.target_occupied",
                "batch insertion target is already occupied",
                snippet=str(operation.target),
            )
        try:
            outcome = insert_sorted_witnessed(
                current,
                path[:-1],
                operation.payload,
                op_id=operation.op_id,
                helper="lawvm.korea.replay.batch_insert",
            )
        except (MissingPathError, AmbiguousLookupError) as exc:
            return current, _finding(
                "kr.replay.batch_apply.parent_unresolved",
                "batch insertion parent is absent or ambiguous",
                snippet=f"{path[:-1]}: {exc}",
            )
    elif operation.action is StructuralAction.REPEAL:
        try:
            outcome = remove_at_witnessed(
                current,
                path,
                op_id=operation.op_id,
                helper="lawvm.korea.replay.batch_repeal",
            )
        except (MissingPathError, AmbiguousLookupError) as exc:
            return current, _finding(
                "kr.replay.batch_apply.target_unresolved",
                "batch repeal target is absent or ambiguous",
                snippet=f"{path}: {exc}",
            )
    elif operation.action is StructuralAction.RENUMBER:
        destination = operation.destination
        if destination is None:
            return current, _finding(
                "kr.replay.batch_apply.renumber_destination_missing",
                "typed renumber operation has no destination address",
                snippet=operation.raw_text or str(operation.target),
            )
        if path[:-1] != destination.path[:-1]:
            return current, _finding(
                "kr.replay.batch_apply.renumber_scope_unsupported",
                "Korea replay only admits same-parent typed child relabels",
                snippet=f"{operation.target}->{destination}",
            )
        try:
            source_node = resolve_required(current, path)
        except (MissingPathError, AmbiguousLookupError) as exc:
            return current, _finding(
                "kr.replay.batch_apply.target_unresolved",
                "batch renumber source is absent or ambiguous",
                snippet=f"{path}: {exc}",
            )
        if _resolve_optional(current, destination.path) is not None:
            return current, _finding(
                "kr.replay.batch_apply.renumber_destination_occupied",
                "typed renumber destination is already occupied",
                snippet=str(destination),
            )
        relabeled = IRNode(
            kind=source_node.kind,
            label=destination.leaf_label(),
            text=_renumbered_marker_text(
                source_node.text,
                source=operation.target,
                destination=destination,
            ),
            attrs=source_node.attrs,
            children=source_node.children,
        )
        outcome = replace_at_witnessed(
            current,
            path,
            relabeled,
            op_id=operation.op_id,
            helper="lawvm.korea.replay.batch_renumber",
        )
        if outcome.audit.audit_status == "violation":
            return current, _finding(
                "kr.replay.batch_apply.tree_write_audit_violation",
                "shared tree-op write receipt did not cover the typed renumber mutation",
                snippet=str(outcome.audit),
            )
        return outcome.tree, _finding(
            "kr.replay.renumber.migration_event.v1",
            "typed same-parent relabel landed with an explicit migration path",
            snippet=f"{operation.target}->{destination}",
            blocking=False,
        )
    elif operation.action is StructuralAction.TEXT_PATCH:
        patch = operation.text_patch
        if patch is None:
            return current, _finding(
                "kr.replay.batch_apply.patch_missing",
                "batch text operation has no typed patch payload",
                snippet=operation.raw_text or str(operation.target),
            )
        try:
            target = resolve_required(current, path)
        except (MissingPathError, AmbiguousLookupError) as exc:
            return current, _finding(
                "kr.replay.batch_apply.target_unresolved",
                "batch text target is absent or ambiguous",
                snippet=f"{path}: {exc}",
            )
        match_text = patch.selector.match_text
        occurrence = patch.selector.occurrence
        selection = patch.selector.selection
        replace_each = selection is TextOccurrenceSelection.EACH or (
            selection is None
            and korea_occurrence_selection(occurrence) is TextOccurrenceSelection.EACH
        )
        count = (
            target.text.count(match_text)
            if replace_each or selection is TextOccurrenceSelection.LAST
            else _surface_occurrence_count(target.text, match_text)
        )
        boundary_resolved = (
            not replace_each
            and selection is not TextOccurrenceSelection.LAST
            and selection is not TextOccurrenceSelection.NTH
            and selection is not TextOccurrenceSelection.FIRST
            and target.text.count(match_text) != count
        )
        if operation.witness_rule_id == "kr.replay.heading_replacement.v1":
            heading_variant = _replace_heading_facet_text(
                target.text,
                match_text,
                patch.replacement or "",
            )
            if heading_variant is None:
                return current, _finding(
                    "kr.replay.batch_apply.heading_facet_cardinality",
                    "typed heading replacement did not resolve exactly one title-facet span",
                    snippet=match_text,
                )
            new_text = heading_variant.text
            operation_finding = _finding(
                "kr.replay.heading_replacement.facet.v1",
                "typed heading replacement was confined to the article title facet",
                snippet=match_text,
                blocking=False,
            )
            if heading_variant.dot_variant:
                operation_finding = _finding(
                    "kr.replay.quoted_replacement.dot_variant.v1",
                    "typed heading replacement matched after middle-dot transport normalization",
                    snippet=match_text,
                    blocking=False,
                )
            elif heading_variant.whitespace_variant:
                operation_finding = _finding(
                    "kr.replay.heading_replacement.facet_whitespace_transport.v1",
                    "typed heading replacement matched one title-facet span after whitespace transport normalization",
                    snippet=match_text,
                    blocking=False,
                )
        elif operation.witness_rule_id in {
            "kr.replay.quoted_insertion.v1",
            "kr.replay.quoted_insertion.group.v1",
        }:
            # The lowering seam carries a typed insertion as an anchored
            # replacement template (``anchor + insertion`` or
            # ``insertion + anchor``).  Recover placement from that typed
            # shape, never from the raw amendment prose, then route the
            # actual write through the same transport-safe helper as direct
            # replay.  A template that has both/none of the anchor boundaries
            # is an owned residual rather than an accidental replacement.
            replacement_template = patch.replacement or ""
            starts_with_anchor = replacement_template.startswith(match_text)
            ends_with_anchor = replacement_template.endswith(match_text)
            if starts_with_anchor == ends_with_anchor:
                return current, _finding(
                    "kr.replay.batch_apply.insertion_template_unresolved",
                    "typed insertion replacement template does not identify one placement",
                    snippet=replacement_template,
                )
            placement = "after" if starts_with_anchor else "before"
            insertion_text = (
                replacement_template[len(match_text) :]
                if starts_with_anchor
                else replacement_template[: -len(match_text)]
            )
            insertion_variant = _replace_quoted_insertion_text(
                target.text,
                match_text,
                insertion_text,
                placement=placement,
            )
            if insertion_variant is None:
                return current, _finding(
                    "kr.replay.batch_apply.old_text_cardinality",
                    "typed insertion anchor did not resolve exactly once",
                    snippet=match_text,
                )
            new_text = insertion_variant.text
            used_dot_variant = insertion_variant.dot_variant
            separator_cleanup = insertion_variant.separator_cleanup
            used_whitespace_variant = insertion_variant.whitespace_variant
            used_list_separator_variant = insertion_variant.list_separator_variant
            used_boundary_whitespace_variant = insertion_variant.boundary_whitespace_variant
            if separator_cleanup:
                operation_finding = _finding(
                    "kr.replay.quoted_insertion.trailing_separator.v1",
                    "typed insertion retained one list separator after a trailing-dot anchor",
                    snippet=match_text,
                    blocking=False,
                )
            elif used_dot_variant:
                operation_finding = _finding(
                    "kr.replay.quoted_replacement.dot_variant.v1",
                    "typed insertion anchor matched after middle-dot transport normalization",
                    snippet=match_text,
                    blocking=False,
                )
            elif used_whitespace_variant:
                operation_finding = _finding(
                    "kr.replay.quoted_insertion.whitespace_transport.v1",
                    "typed insertion anchor matched after bounded whitespace transport normalization",
                    snippet=match_text,
                    blocking=False,
                )
            elif used_list_separator_variant:
                operation_finding = _finding(
                    "kr.replay.quoted_insertion.list_separator_transport.v1",
                    "typed insertion payload matched the observed neighboring list separator",
                    snippet=match_text,
                    blocking=False,
                )
            elif used_boundary_whitespace_variant:
                operation_finding = _finding(
                    "kr.replay.quoted_insertion.boundary_whitespace_transport.v1",
                    "typed insertion preserved the observed word boundary after an anchor",
                    snippet=match_text,
                    blocking=False,
                )
        elif operation.witness_rule_id == "kr.replay.quoted_replacement.mixed_continuation.v1":
            if count != 1:
                return current, _finding(
                    "kr.replay.batch_apply.old_text_cardinality",
                    f"mixed continuation replacement anchor occurs {count} times; expected exactly one",
                    snippet=match_text,
                )
            payload_variant = _replace_dot_payload_variant_from_post(
                target.text,
                observed_post_text,
                match_text,
                patch.replacement or "",
            )
            if payload_variant is None:
                payload_variant = _replace_dot_payload_variant_text(
                    target.text,
                    match_text,
                    patch.replacement or "",
                )
            if payload_variant is not None:
                new_text, _ = payload_variant
                operation_finding = _finding(
                    "kr.replay.quoted_replacement.mixed_continuation.dot_payload_transport.v1",
                    "mixed continuation replacement adopted the observed middle-dot spelling",
                    snippet=match_text,
                    blocking=False,
                )
            else:
                new_text = _replace_surface_occurrences(
                    target.text,
                    match_text,
                    patch.replacement or "",
                    replace_all=False,
                )
        elif (
            # Nth occurrence >= 2 asks for a later hit than this one match.
            # Occurrence 1 is that hit. Selection None keeps the integer path.
            occurrence != -1
            and count == 1
            and not (selection is TextOccurrenceSelection.NTH and occurrence >= 2)
            and operation.witness_rule_id is not None
            and operation.witness_rule_id.startswith("kr.replay.quoted_replacement.")
            and patch.kind is TextPatchKindEnum.REPLACE
            and patch.replacement is not None
        ):
            payload_variant = _replace_dot_payload_variant_from_post(
                target.text,
                observed_post_text,
                match_text,
                patch.replacement,
            )
            if payload_variant is None:
                payload_variant = _replace_dot_payload_variant_text(
                    target.text,
                    match_text,
                    patch.replacement,
                )
            if payload_variant is not None:
                new_text, _ = payload_variant
                operation_finding = _finding(
                    "kr.replay.quoted_replacement.dot_payload_transport.v1",
                    "typed replacement adopted the observed middle-dot spelling for a newly dotted payload",
                    snippet=match_text,
                    blocking=False,
                )
            else:
                new_text = _replace_surface_occurrences(
                    target.text,
                    match_text,
                    patch.replacement,
                    replace_all=False,
                )
        elif replace_each:
            if count < 1:
                dot_variant = (
                    _replace_dot_variant_operation_text(
                        target.text,
                        match_text,
                        patch.replacement or "",
                        rule_id=operation.witness_rule_id,
                        replace_all=True,
                    )
                    if _allows_dot_variant_normalization(operation.witness_rule_id)
                    else None
                )
                if dot_variant is None:
                    return current, _finding(
                        "kr.replay.batch_apply.old_text_cardinality",
                        "batch each-occurrence text operation found no anchor",
                        snippet=match_text,
                    )
                new_text, _ = dot_variant
                operation_finding = _finding(
                    "kr.replay.quoted_replacement.dot_variant.v1",
                    "quoted each-occurrence replacement matched after middle-dot transport normalization",
                    snippet=match_text,
                    blocking=False,
                )
            else:
                replacement = patch.replacement or ""
                new_text = _replace_surface_occurrences(
                    target.text,
                    match_text,
                    replacement,
                    replace_all=True,
                )
        elif selection is TextOccurrenceSelection.NTH:
            return current, _finding(
                "kr.replay.batch_apply.selection_unapplied",
                "Korea text apply cannot apply an Nth selection",
                snippet=match_text,
            )
        elif selection is TextOccurrenceSelection.FIRST and count != 1:
            return current, _finding(
                "kr.replay.batch_apply.selection_unapplied",
                f"Korea text apply cannot apply first-of-many; anchor occurs {count} times",
                snippet=match_text,
            )
        elif selection is TextOccurrenceSelection.LAST:
            replaced_last = _korea_replace_last_literal(
                target.text,
                match_text,
                patch.replacement or "",
            )
            if replaced_last is None:
                return current, _finding(
                    "kr.replay.batch_apply.old_text_cardinality",
                    "batch last-occurrence text operation found no anchor",
                    snippet=match_text,
                )
            new_text = replaced_last
        elif count != 1:
            dot_variant = (
                _replace_dot_variant_operation_text(
                    target.text,
                    match_text,
                    patch.replacement or "",
                    rule_id=operation.witness_rule_id,
                    replace_all=False,
                )
                if _allows_dot_variant_normalization(operation.witness_rule_id)
                else None
            )
            if dot_variant is not None:
                new_text, _ = dot_variant
                operation_finding = _finding(
                    "kr.replay.quoted_replacement.dot_variant.v1",
                    "quoted replacement matched one exact span after middle-dot transport normalization",
                    snippet=match_text,
                    blocking=False,
                )
            else:
                list_variant = (
                    _replace_list_separator_variant_text(
                        target.text,
                        match_text,
                        patch.replacement or "",
                    )
                    if _allows_list_separator_normalization(operation.witness_rule_id)
                    else None
                )
                if list_variant is None:
                    comma_variant = (
                        _replace_comma_conjunction_variant_text(
                            target.text,
                            match_text,
                            patch.replacement or "",
                        )
                        if _allows_comma_conjunction_normalization(
                            operation.witness_rule_id
                        )
                        else None
                    )
                    if comma_variant is not None:
                        new_text, _ = comma_variant
                        operation_finding = _finding(
                            "kr.replay.quoted_replacement.comma_conjunction_transport.v1",
                            "typed text anchor matched after comma-before-conjunction transport normalization",
                            snippet=match_text,
                            blocking=False,
                        )
                    else:
                        form_prefix_variant = (
                            _replace_form_prefix_variant_text(
                                target.text,
                                match_text,
                                patch.replacement or "",
                            )
                            if _allows_form_prefix_normalization(operation.witness_rule_id)
                            else None
                        )
                        if form_prefix_variant is not None:
                            new_text, _ = form_prefix_variant
                            operation_finding = _finding(
                                "kr.replay.quoted_replacement.form_prefix_transport.v1",
                                "typed text anchor matched after omission of the 별지 form-reference prefix",
                                snippet=match_text,
                                blocking=False,
                            )
                        else:
                            whitespace_variant = (
                                _replace_whitespace_variant_text(
                                    target.text,
                                    match_text,
                                    patch.replacement or "",
                                )
                                if _allows_whitespace_normalization(operation.witness_rule_id)
                                else None
                            )
                            if whitespace_variant is None:
                                return current, _finding(
                                    "kr.replay.batch_apply.old_text_cardinality",
                                    f"batch text anchor occurs {count} times; expected exactly one",
                                    snippet=match_text,
                                )
                            new_text, _ = whitespace_variant
                            operation_finding = _finding(
                                "kr.replay.quoted_replacement.whitespace_transport.v1",
                                "typed text anchor matched one exact span after whitespace transport normalization",
                                snippet=match_text,
                                blocking=False,
                            )
                else:
                    new_text, _ = list_variant
                    operation_finding = _finding(
                        "kr.replay.quoted_replacement.list_separator_transport.v1",
                        "typed text anchor matched one ordered list after separator transport normalization",
                        snippet=match_text,
                        blocking=False,
                    )
        elif patch.kind is TextPatchKindEnum.APPEND:
            if patch.replacement is None:
                return current, _finding(
                    "kr.replay.batch_apply.replacement_missing",
                    "batch append operation has no replacement text",
                    snippet=match_text,
                )
            new_text = target.text + patch.replacement
        else:
            replacement = patch.replacement or ""
            new_text = _replace_surface_occurrences(
                target.text,
                match_text,
                replacement,
                replace_all=False,
            )
            if (
                patch.kind is TextPatchKindEnum.DELETE
                and operation.witness_rule_id
                == "kr.replay.quoted_replacement.continuation_deletion.v1"
            ):
                new_text, separator_cleanup = _continuation_deletion_text(
                    target.text,
                    match_text,
                )
                if separator_cleanup:
                    operation_finding = _finding(
                        "kr.replay.quoted_replacement.continuation_deletion.list_separator_cleanup.v1",
                        "one list separator adjacent to a typed continuation deletion was retained",
                        snippet=match_text,
                        blocking=False,
                            )
        replaced = IRNode(
            kind=target.kind,
            label=target.label,
            text=new_text,
            attrs=target.attrs,
            children=target.children,
        )
        if boundary_resolved and operation_finding is None:
            operation_finding = _finding(
                "kr.replay.quoted_replacement.surface_boundary.v1",
                "typed quoted text matched one standalone Korean span after lexical-boundary resolution",
                snippet=match_text,
                blocking=False,
            )
        try:
            outcome = replace_at_witnessed(
                current,
                path,
                replaced,
                op_id=operation.op_id,
                helper="lawvm.korea.replay.batch_text_patch",
            )
        except (MissingPathError, AmbiguousLookupError) as exc:
            return current, _finding(
                "kr.replay.batch_apply.target_unresolved",
                "batch text write target is absent or ambiguous",
                snippet=f"{path}: {exc}",
            )
    else:
        return current, _finding(
            "kr.replay.batch_apply.action_unowned",
            "batch operation action is outside the Korea replay fold",
            snippet=operation.raw_text or str(operation.action),
        )
    if outcome.audit.audit_status == "violation":
        return current, _finding(
            "kr.replay.batch_apply.tree_write_audit_violation",
            "shared tree-op write receipt did not cover the composed mutation",
            snippet=str(outcome.audit),
        )
    return outcome.tree, operation_finding


def replay_korean_claim_batch(
    pre_state: KoreanObservedState,
    post_state: KoreanObservedState,
    claims: tuple[KoreanReplayClaim, ...],
) -> KoreanBatchReplayAccount:
    """Fold all typed claims from one act and compare the composed root.

    This is an evidence-plane composition check.  It deliberately accepts only
    the canonical typed claims emitted by ``parse_korean_quoted_replacement_batch``;
    unsupported source text remains outside the fold and is reported by the
    parser's own residual ledger.
    """

    pre_ir = _state_to_ir(pre_state)
    post_ir = _state_to_ir(post_state)
    pre_root = structural_subtree_hash(pre_ir)
    post_ir_for_compare = (
        _state_to_effective_ir(post_state)
        if any(isinstance(claim, (KoreanArticleRepealClaim, KoreanScopedRepealClaim)) for claim in claims)
        else post_ir
    )
    post_root = structural_subtree_hash(post_ir_for_compare)
    findings: list[KoreanReplayFinding] = []
    if not claims:
        findings.append(
            _finding(
                "kr.replay.batch_apply.claims_missing",
                "composed replay requires at least one typed claim",
                snippet=post_state.source_locator,
            )
        )
        return KoreanBatchReplayAccount(
            source_locator=post_state.source_locator,
            replay_status=KoreanReplayStatus.BLOCKED,
            pre_root_sha256=pre_root,
            replayed_root_sha256="",
            post_root_sha256=post_root,
            applied_operations=(),
            findings=tuple(findings),
        )
    if pre_state.identity is None or post_state.identity is None:
        findings.append(
            _finding(
                "kr.replay.batch_apply.source_identity_missing",
                "pre/post source identity is missing",
                snippet=post_state.source_locator,
            )
        )
    elif pre_state.identity.law_id != post_state.identity.law_id:
        findings.append(
            _finding(
                "kr.replay.batch_apply.law_identity_mismatch",
                "pre/post law IDs differ",
                snippet=f"{pre_state.identity.law_id}->{post_state.identity.law_id}",
            )
        )
    insertion_paths = tuple(
        target.address().path
        for claim in claims
        if isinstance(
            claim,
            (
                KoreanArticleInsertionClaim,
                KoreanArticleInsertionGroupClaim,
                KoreanScopedInsertionClaim,
                KoreanScopedInsertionGroupClaim,
            ),
        )
        for target in claim.targets
    )
    placeholder_paths = _repeal_placeholder_reuse_paths(pre_state, insertion_paths)
    current = _state_to_effective_ir(pre_state) if placeholder_paths else pre_ir
    applied: list[LegalOperation] = []
    if not findings:
        for claim in claims:
            target_state = (
                post_state
                if isinstance(
                    claim,
                    (
                        KoreanArticleInsertionClaim,
                        KoreanArticleInsertionGroupClaim,
                        KoreanScopedInsertionClaim,
                        KoreanScopedInsertionGroupClaim,
                    ),
                )
                else pre_state
            )
            observed_targets: list[
                tuple[tuple[tuple[str, str], ...], KoreanObservedNode]
            ] = []
            target_resolution_failed = False
            for claim_target in claim.targets:
                observed = _observed_target(
                    target_state,
                    claim_target,
                    allow_implicit_paragraph_projection=isinstance(
                        claim,
                        (
                            KoreanQuotedDeletionClaim,
                            KoreanQuotedInsertionClaim,
                            KoreanQuotedInsertionGroupClaim,
                            KoreanQuotedReplacementClaim,
                        ),
                    ),
                )
                if isinstance(observed, KoreanReplayFinding):
                    findings.append(observed)
                    target_resolution_failed = True
                    break
                if observed[0] != claim_target.address().path:
                    findings.append(
                        _finding(
                            "kr.replay.target_resolution.implicit_paragraph_container.v1",
                            "explicit paragraph target resolved through the observed implicit container marker",
                            snippet=claim.clause_text,
                            blocking=False,
                        )
                    )
                observed_targets.append(observed)
            if target_resolution_failed:
                continue
            claim_paths = (
                tuple(target.address().path for target in claim.targets)
                if isinstance(
                    claim,
                    (
                        KoreanArticleInsertionClaim,
                        KoreanArticleInsertionGroupClaim,
                        KoreanScopedInsertionClaim,
                        KoreanScopedInsertionGroupClaim,
                    ),
                )
                else ()
            )
            claim_placeholder_paths = tuple(
                path for path in placeholder_paths if path in claim_paths
            )
            if claim_placeholder_paths:
                findings.append(
                    _finding(
                        (
                            "kr.replay.article_insertion.repeal_placeholder_reuse.v1"
                            if isinstance(
                                claim,
                                (KoreanArticleInsertionClaim, KoreanArticleInsertionGroupClaim),
                            )
                            else "kr.replay.scoped_insertion.repeal_placeholder_reuse.v1"
                        ),
                        "typed repeal placeholder occupancy was projected out before the explicit insertion",
                        snippet=claim.clause_text,
                        blocking=False,
                    )
                )
            structural_finding = _batch_target_children_unowned(claim, pre_ir, post_ir)
            if structural_finding is not None:
                findings.append(structural_finding)
                if structural_finding.blocking:
                    continue
            operations = _make_operations(claim, post_state)
            operations = _map_operations_to_observed_targets(
                claim,
                operations,
                tuple(observed_targets),
            )
            operations, payload_findings = _normalize_article_replacement_operations(
                claim,
                post_ir,
                operations,
            )
            findings.extend(payload_findings)
            operations, payload_findings = _normalize_article_insertion_operations(
                claim,
                post_ir,
                operations,
            )
            findings.extend(payload_findings)
            operations, payload_findings = _normalize_scoped_operations(
                claim,
                post_ir,
                operations,
            )
            findings.extend(payload_findings)
            operations, lowering_findings = _lower_unique_descendant_text_targets(
                pre_ir,
                operations,
            )
            findings.extend(lowering_findings)
            if not operations:
                findings.append(
                    _finding(
                        "kr.replay.batch_apply.operations_missing",
                        "typed claim lowered to no operations",
                        snippet=claim.clause_text,
                    )
                )
                continue
            for operation in operations:
                observed_post_target = _resolve_optional(post_ir, operation.target.path)
                current, failure = _apply_korean_batch_operation(
                    current,
                    operation,
                    observed_post_text=(
                        observed_post_target.text if observed_post_target is not None else None
                    ),
                )
                if failure is not None:
                    findings.append(failure)
                    if failure.blocking:
                        break
                applied.append(operation)
            if any(finding.blocking for finding in findings):
                break
    blocking_findings = any(finding.blocking for finding in findings)
    replayed_root = structural_subtree_hash(current) if not blocking_findings else ""
    if blocking_findings:
        status = KoreanReplayStatus.BLOCKED
    elif replayed_root == post_root:
        status = KoreanReplayStatus.EXACT
    else:
        status = KoreanReplayStatus.DIVERGENT
        findings.append(
            _finding(
                "kr.replay.batch_apply.post_state_divergence",
                "composed typed operations do not equal the post-observed root",
                snippet=post_state.source_locator,
            )
        )
    return KoreanBatchReplayAccount(
        source_locator=post_state.source_locator,
        replay_status=status,
        pre_root_sha256=pre_root,
        replayed_root_sha256=replayed_root,
        post_root_sha256=post_root,
        applied_operations=tuple(applied),
        findings=tuple(findings),
        migration_events=_migration_events_for_operations(applied, post_state),
    )


def replay_korean_quoted_replacement(
    pre_state: KoreanObservedState,
    post_state: KoreanObservedState,
    claim: KoreanReplayClaim,
    *,
    gazette_witness: KoreanGazetteWitness | None = None,
    chain_witness: KoreanRevisionChainWitness | None = None,
) -> KoreanReplayAccount:
    """Replay one typed claim and compare the resulting IR with the post state."""

    findings: list[KoreanReplayFinding] = []
    target = claim.target.address()
    if pre_state.identity is None or post_state.identity is None:
        findings.append(_finding("kr.replay.source_identity_missing", "pre/post source identity is missing"))
    elif pre_state.identity.law_id != post_state.identity.law_id:
        findings.append(_finding("kr.replay.law_identity_mismatch", "pre/post law IDs differ"))
    pre_ir = _state_to_ir(pre_state)
    post_ir = _state_to_ir(post_state)
    post_replay_ir = (
        _state_to_effective_ir(post_state)
        if isinstance(claim, (KoreanArticleRepealClaim, KoreanScopedRepealClaim))
        else post_ir
    )
    pre_root = structural_subtree_hash(pre_ir)
    post_root = structural_subtree_hash(post_ir)
    if findings:
        return KoreanReplayAccount(
            source_locator=post_state.source_locator,
            pre_locator=pre_state.source_locator,
            post_locator=post_state.source_locator,
            replay_status=KoreanReplayStatus.BLOCKED,
            strict_status=KoreanStrictStatus.BLOCKED,
            target=target,
            operations=(),
            applied_operations=(),
            changed_paths=(),
            pre_root_sha256=pre_root,
            replayed_root_sha256="",
            post_root_sha256=post_root,
            pre_target_sha256="",
            replayed_target_sha256="",
            post_target_sha256="",
            target_exact=False,
            findings=tuple(findings),
            claim=claim,
            gazette_witness=gazette_witness,
            chain_witness=chain_witness,
        )
    observed_targets: list[tuple[tuple[tuple[str, str], ...], KoreanObservedNode]] = []
    for claim_target in claim.targets:
        observed = _observed_target(
            post_state
            if isinstance(
                claim,
                (
                    KoreanArticleInsertionClaim,
                    KoreanArticleInsertionGroupClaim,
                    KoreanScopedInsertionClaim,
                    KoreanScopedInsertionGroupClaim,
                ),
            )
            else pre_state,
            claim_target,
            allow_implicit_paragraph_projection=isinstance(
                claim,
                (
                    KoreanQuotedDeletionClaim,
                    KoreanQuotedInsertionClaim,
                    KoreanQuotedInsertionGroupClaim,
                    KoreanQuotedReplacementClaim,
                ),
            ),
        )
        if isinstance(observed, KoreanReplayFinding):
            findings.append(observed)
            return KoreanReplayAccount(
                source_locator=post_state.source_locator,
                pre_locator=pre_state.source_locator,
                post_locator=post_state.source_locator,
                replay_status=KoreanReplayStatus.UNRESOLVED,
                strict_status=KoreanStrictStatus.BLOCKED,
                target=target,
                operations=(),
                applied_operations=(),
                changed_paths=(),
                pre_root_sha256=pre_root,
                replayed_root_sha256="",
                post_root_sha256=post_root,
                pre_target_sha256="",
                replayed_target_sha256="",
                post_target_sha256="",
                target_exact=False,
                findings=tuple(findings),
                claim=claim,
                gazette_witness=gazette_witness,
                chain_witness=chain_witness,
            )
        if observed[0] != claim_target.address().path:
            findings.append(
                _finding(
                    "kr.replay.target_resolution.implicit_paragraph_container.v1",
                    "explicit paragraph target resolved through the observed implicit container marker",
                    snippet=claim.clause_text,
                    blocking=False,
                )
            )
        observed_targets.append(observed)
    target_paths = tuple(path for path, _ in observed_targets)
    post_target_paths = target_paths
    if (
        isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.continuation_renumber is not None
    ):
        source_path = claim.continuation_renumber.source.address().path
        destination_path = claim.continuation_renumber.destination.address().path
        post_target_paths = tuple(
            destination_path if path == source_path else path
            for path in target_paths
        )
    try:
        pre_targets = (
            tuple()
            if isinstance(
                claim,
                (
                    KoreanArticleInsertionClaim,
                    KoreanArticleInsertionGroupClaim,
                    KoreanScopedInsertionClaim,
                    KoreanScopedInsertionGroupClaim,
                ),
            )
            else tuple(resolve_required(pre_ir, path) for path in target_paths)
        )
        post_targets = (
            ()
            if isinstance(claim, (KoreanArticleRepealClaim, KoreanScopedRepealClaim))
            else tuple(resolve_required(post_replay_ir, path) for path in post_target_paths)
        )
    except (MissingPathError, AmbiguousLookupError) as exc:
        findings.append(_finding("kr.replay.ir_target_unresolved", str(exc), snippet=str(target)))
        return KoreanReplayAccount(
            source_locator=post_state.source_locator,
            pre_locator=pre_state.source_locator,
            post_locator=post_state.source_locator,
            replay_status=KoreanReplayStatus.UNRESOLVED,
            strict_status=KoreanStrictStatus.BLOCKED,
            target=target,
            operations=(),
            applied_operations=(),
            changed_paths=(),
            pre_root_sha256=pre_root,
            replayed_root_sha256="",
            post_root_sha256=post_root,
            pre_target_sha256="",
            replayed_target_sha256="",
            post_target_sha256="",
            target_exact=False,
            findings=tuple(findings),
            claim=claim,
            gazette_witness=gazette_witness,
            chain_witness=chain_witness,
        )
    placeholder_paths = (
        _repeal_placeholder_reuse_paths(pre_state, target_paths)
        if isinstance(
            claim,
            (
                KoreanArticleInsertionClaim,
                KoreanArticleInsertionGroupClaim,
                KoreanScopedInsertionClaim,
                KoreanScopedInsertionGroupClaim,
            ),
        )
        else ()
    )
    replay_pre_ir = _state_to_effective_ir(pre_state) if placeholder_paths else pre_ir
    if placeholder_paths:
        findings.append(
            _finding(
                (
                    "kr.replay.article_insertion.repeal_placeholder_reuse.v1"
                    if isinstance(
                        claim,
                        (KoreanArticleInsertionClaim, KoreanArticleInsertionGroupClaim),
                    )
                    else "kr.replay.scoped_insertion.repeal_placeholder_reuse.v1"
                ),
                "typed repeal placeholder occupancy was projected out before the explicit insertion",
                snippet=claim.clause_text,
                blocking=False,
            )
        )
    if isinstance(
        claim,
        (KoreanArticleReplacementClaim, KoreanArticleReplacementGroupClaim),
    ):
        replacement_texts = (
            claim.replacement_texts
            if isinstance(claim, KoreanArticleReplacementGroupClaim)
            else (claim.replacement_text,)
        )
        for index, (pre_target, post_target) in enumerate(
            zip(pre_targets, post_targets, strict=True)
        ):
            replacement_text = replacement_texts[index]
            if (
                pre_target.children
                or post_target.children
                or _structured_article_payload(replacement_text, claim.targets[index])
                is not None
            ):
                findings.append(
                    _article_replacement_structured_finding(
                        claim,
                        claim.targets[index],
                        pre_target,
                        post_target,
                        replacement_text,
                    )
                )
    if isinstance(
        claim,
        (KoreanArticleInsertionClaim, KoreanArticleInsertionGroupClaim),
    ):
        insertion_texts = (
            claim.insertion_texts
            if isinstance(claim, KoreanArticleInsertionGroupClaim)
            else (claim.insertion_text,)
        )
        for index, post_target in enumerate(post_targets):
            if post_target.children or _structured_article_payload(
                insertion_texts[index], claim.targets[index]
            ) is not None:
                findings.append(
                    _article_insertion_structured_finding(
                        claim,
                        claim.targets[index],
                        post_target,
                        insertion_texts[index],
                    )
                )
    if isinstance(
        claim,
        (KoreanScopedInsertionClaim, KoreanScopedInsertionGroupClaim),
    ):
        insertion_texts = (
            claim.insertion_texts
            if isinstance(claim, KoreanScopedInsertionGroupClaim)
            else (claim.insertion_text,)
        )
        findings.extend(
            _scoped_insertion_structured_finding(
                claim,
                claim.targets[index],
                post_targets[index],
                insertion_texts[index],
            )
            for index in range(len(post_targets))
            if post_targets[index].children
            or _structured_scoped_payload(insertion_texts[index], claim.targets[index]) is not None
        )
    if isinstance(
        claim,
        (KoreanScopedReplacementClaim, KoreanScopedReplacementGroupClaim),
    ):
        replacement_texts = (
            claim.replacement_texts
            if isinstance(claim, KoreanScopedReplacementGroupClaim)
            else (claim.replacement_text,)
        )
        findings.extend(
            _scoped_replacement_structured_finding(
                claim,
                claim.targets[index],
                pre_targets[index],
                post_targets[index],
                replacement_texts[index],
            )
            for index in range(len(pre_targets))
            if pre_targets[index].children
            or post_targets[index].children
            or _structured_scoped_payload(replacement_texts[index], claim.targets[index]) is not None
        )
    if isinstance(claim, (KoreanArticleRepealClaim, KoreanScopedRepealClaim)):
        post_effective_targets = tuple(
            candidate
            for path in target_paths
            if (candidate := _resolve_optional(post_replay_ir, path)) is not None
        )
        if post_effective_targets:
            findings.append(
                _finding(
                    (
                        "kr.replay.article_repeal.post_target_still_live"
                        if isinstance(claim, KoreanArticleRepealClaim)
                        else "kr.replay.scoped_repeal.post_target_still_live"
                    ),
                    (
                        "whole-article repeal post snapshot still carries a live target"
                        if isinstance(claim, KoreanArticleRepealClaim)
                        else "scoped repeal post snapshot still carries a live target"
                    ),
                    snippet=claim.clause_text,
                )
            )
    raw_pre_occupied_paths = tuple(
        path for path in target_paths if _resolve_optional(pre_ir, path) is not None
    )
    if (
        isinstance(claim, (KoreanArticleInsertionClaim, KoreanArticleInsertionGroupClaim))
        and any(path not in placeholder_paths for path in raw_pre_occupied_paths)
    ):
        findings.append(
            _finding(
                "kr.replay.article_insertion.pre_target_occupied",
                "whole-article insertion target is already occupied in the pre snapshot",
                snippet=claim.clause_text,
            )
        )
    if isinstance(
        claim,
        (KoreanScopedInsertionClaim, KoreanScopedInsertionGroupClaim),
    ) and any(
        path not in placeholder_paths
        for path in raw_pre_occupied_paths
    ):
        findings.append(
            _finding(
                "kr.replay.scoped_insertion.pre_target_occupied",
                "scoped insertion target is already occupied in the pre snapshot",
                snippet=claim.clause_text,
            )
        )
    current = replay_pre_ir
    operations = _make_operations(claim, post_state)
    operations = _map_operations_to_observed_targets(claim, operations, tuple(observed_targets))
    operations, payload_findings = _normalize_article_replacement_operations(
        claim,
        post_ir,
        operations,
    )
    findings.extend(payload_findings)
    operations, payload_findings = _normalize_article_insertion_operations(
        claim,
        post_ir,
        operations,
    )
    findings.extend(payload_findings)
    operations, payload_findings = _normalize_scoped_operations(
        claim,
        post_ir,
        operations,
    )
    findings.extend(payload_findings)
    operations, lowering_findings = _lower_unique_descendant_text_targets(
        replay_pre_ir,
        operations,
    )
    findings.extend(lowering_findings)
    applied_operations: list[LegalOperation] = []
    operation_index = 0
    if isinstance(
        claim,
        (
            KoreanArticleInsertionClaim,
            KoreanArticleInsertionGroupClaim,
            KoreanScopedInsertionClaim,
            KoreanScopedInsertionGroupClaim,
        ),
    ):
        for target_path, operation in zip(target_paths, operations, strict=True):
            payload = operation.payload
            if payload is None:
                findings.append(
                    _finding(
                        (
                            "kr.replay.article_insertion.payload_missing"
                            if isinstance(
                                claim,
                                (KoreanArticleInsertionClaim, KoreanArticleInsertionGroupClaim),
                            )
                            else "kr.replay.scoped_insertion.payload_missing"
                        ),
                        (
                            "whole-article insertion did not carry a typed payload"
                            if isinstance(
                                claim,
                                (KoreanArticleInsertionClaim, KoreanArticleInsertionGroupClaim),
                            )
                            else "scoped insertion did not carry a typed payload"
                        ),
                        snippet=claim.clause_text,
                    )
                )
                break
            outcome = insert_sorted_witnessed(
                current,
                target_path[:-1],
                payload,
                op_id=operation.op_id,
                helper=(
                    "lawvm.korea.replay.article_insertion"
                    if isinstance(
                        claim,
                        (KoreanArticleInsertionClaim, KoreanArticleInsertionGroupClaim),
                    )
                    else "lawvm.korea.replay.scoped_insertion"
                ),
            )
            if outcome.audit.audit_status == "violation":
                findings.append(
                    _finding(
                        "kr.replay.tree_write_audit_violation",
                        "shared tree-op write receipt did not cover the observed mutation",
                        snippet=str(outcome.audit),
                    )
                )
                break
            current = outcome.tree
            applied_operations.append(operation)
    elif isinstance(claim, (KoreanArticleRepealClaim, KoreanScopedRepealClaim)):
        helper = (
            "lawvm.korea.replay.article_repeal"
            if isinstance(claim, KoreanArticleRepealClaim)
            else "lawvm.korea.replay.scoped_repeal"
        )
        for target_path, operation in zip(target_paths, operations, strict=True):
            try:
                outcome = remove_at_witnessed(
                    current,
                    target_path,
                    op_id=operation.op_id,
                    helper=helper,
                )
            except (MissingPathError, AmbiguousLookupError) as exc:
                findings.append(
                    _finding(
                        "kr.replay.replayed_target_unresolved",
                        "typed repeal target disappeared or became ambiguous during the operation fold",
                        snippet=f"{target_path}: {exc}",
                    )
                )
                break
            if outcome.audit.audit_status == "violation":
                findings.append(
                    _finding(
                        "kr.replay.tree_write_audit_violation",
                        "shared tree-op write receipt did not cover the observed mutation",
                        snippet=str(outcome.audit),
                    )
                )
                break
            current = outcome.tree
            applied_operations.append(operation)
    elif isinstance(claim, KoreanArticleReplacementGroupClaim):
        if not any(finding.blocking for finding in findings):
            for target_path, operation in zip(target_paths, operations, strict=True):
                payload = operation.payload
                if payload is None:
                    findings.append(
                        _finding(
                            "kr.replay.article_replacement.payload_missing",
                            "coordinated whole-article replacement did not carry a typed payload",
                            snippet=claim.clause_text,
                        )
                    )
                    break
                outcome = replace_at_witnessed(
                    current,
                    target_path,
                    payload,
                    op_id=operation.op_id,
                    helper="lawvm.korea.replay.article_replacement",
                )
                if outcome.audit.audit_status == "violation":
                    findings.append(
                        _finding(
                            "kr.replay.tree_write_audit_violation",
                            "shared tree-op write receipt did not cover the observed mutation",
                            snippet=str(outcome.audit),
                        )
                    )
                    break
                current = outcome.tree
                applied_operations.append(operation)
    elif isinstance(claim, KoreanArticleReplacementClaim):
        if not any(finding.blocking for finding in findings):
            operation = operations[0]
            payload = operation.payload
            if payload is None:
                findings.append(
                    _finding(
                        "kr.replay.article_replacement.payload_missing",
                        "flat whole-article replacement did not carry a typed payload",
                        snippet=claim.clause_text,
                    )
                )
            else:
                outcome = replace_at_witnessed(
                    current,
                    target_paths[0],
                    payload,
                    op_id=operation.op_id,
                    helper="lawvm.korea.replay.article_replacement",
                )
                if outcome.audit.audit_status == "violation":
                    findings.append(
                        _finding(
                            "kr.replay.tree_write_audit_violation",
                            "shared tree-op write receipt did not cover the observed mutation",
                            snippet=str(outcome.audit),
                        )
                    )
                else:
                    current = outcome.tree
                    applied_operations.append(operation)
    elif isinstance(claim, KoreanScopedReplacementGroupClaim):
        if not any(finding.blocking for finding in findings):
            for target_path, operation in zip(target_paths, operations, strict=True):
                payload = operation.payload
                if payload is None:
                    findings.append(
                        _finding(
                            "kr.replay.scoped_replacement.payload_missing",
                            "scoped replacement group did not carry a typed payload",
                            snippet=claim.clause_text,
                        )
                    )
                    break
                outcome = replace_at_witnessed(
                    current,
                    target_path,
                    payload,
                    op_id=operation.op_id,
                    helper="lawvm.korea.replay.scoped_replacement",
                )
                if outcome.audit.audit_status == "violation":
                    findings.append(
                        _finding(
                            "kr.replay.tree_write_audit_violation",
                            "shared tree-op write receipt did not cover the observed mutation",
                            snippet=str(outcome.audit),
                        )
                    )
                    break
                current = outcome.tree
                applied_operations.append(operation)
    elif isinstance(claim, KoreanScopedReplacementClaim):
        if not any(finding.blocking for finding in findings):
            operation = operations[0]
            payload = operation.payload
            if payload is None:
                findings.append(
                    _finding(
                        "kr.replay.scoped_replacement.payload_missing",
                        "flat scoped replacement did not carry a typed payload",
                        snippet=claim.clause_text,
                    )
                )
            else:
                outcome = replace_at_witnessed(
                    current,
                    target_paths[0],
                    payload,
                    op_id=operation.op_id,
                    helper="lawvm.korea.replay.scoped_replacement",
                )
                if outcome.audit.audit_status == "violation":
                    findings.append(
                        _finding(
                            "kr.replay.tree_write_audit_violation",
                            "shared tree-op write receipt did not cover the observed mutation",
                            snippet=str(outcome.audit),
                        )
                    )
                else:
                    current = outcome.tree
                    applied_operations.append(operation)
    elif isinstance(claim, KoreanQuotedDeletionClaim):
        if not findings:
            for operation in operations:
                target_path = operation.target.path
                try:
                    current_target = resolve_required(current, target_path)
                except (MissingPathError, AmbiguousLookupError) as exc:
                    findings.append(
                        _finding(
                            "kr.replay.replayed_target_unresolved",
                            "typed deletion target disappeared or became ambiguous during the operation fold",
                            snippet=f"{target_path}: {exc}",
                        )
                    )
                    break
                count = _surface_occurrence_count(
                    current_target.text,
                    claim.deleted_text,
                )
                dot_variant = False
                list_separator_variant = False
                form_prefix_variant_used = False
                whitespace_variant_used = False
                if count != 1:
                    variant = (
                        _replace_dot_variant_text(
                            current_target.text,
                            claim.deleted_text,
                            "",
                        )
                        if _allows_dot_variant_normalization(claim.rule_id)
                        else None
                    )
                    if variant is None:
                        list_variant = (
                            _replace_list_separator_variant_text(
                                current_target.text,
                                claim.deleted_text,
                                "",
                            )
                            if _allows_list_separator_normalization(claim.rule_id)
                            else None
                        )
                        if list_variant is not None:
                            replacement_text, list_separator_variant = list_variant
                        else:
                            comma_variant = (
                                _replace_comma_conjunction_variant_text(
                                    current_target.text,
                                    claim.deleted_text,
                                    "",
                                )
                                if _allows_comma_conjunction_normalization(claim.rule_id)
                                else None
                            )
                            if comma_variant is not None:
                                replacement_text, _ = comma_variant
                                findings.append(
                                    _finding(
                                        "kr.replay.quoted_replacement.comma_conjunction_transport.v1",
                                        "quoted deletion matched after comma-before-conjunction transport normalization",
                                        snippet=claim.deleted_text,
                                        blocking=False,
                                    )
                                )
                            else:
                                form_prefix_variant = (
                                    _replace_form_prefix_variant_text(
                                        current_target.text,
                                        claim.deleted_text,
                                        "",
                                    )
                                    if _allows_form_prefix_normalization(claim.rule_id)
                                    else None
                                )
                                if form_prefix_variant is not None:
                                    replacement_text, form_prefix_variant_used = form_prefix_variant
                                else:
                                    whitespace_variant = (
                                        _replace_whitespace_variant_text(
                                            current_target.text,
                                            claim.deleted_text,
                                            "",
                                        )
                                        if _allows_whitespace_normalization(claim.rule_id)
                                        else None
                                    )
                                    if whitespace_variant is not None:
                                        replacement_text, whitespace_variant_used = whitespace_variant
                                    else:
                                        findings.append(
                                            _finding(
                                                "kr.replay.old_text_cardinality",
                                                f"typed deleted text occurs {count} times at the target; expected exactly one",
                                                snippet=claim.deleted_text,
                                            )
                                        )
                                        break
                    else:
                        replacement_text, dot_variant = variant
                else:
                    replacement_text = _replace_surface_occurrences(
                        current_target.text,
                        claim.deleted_text,
                        "",
                        replace_all=False,
                    )
                replaced = IRNode(
                    kind=current_target.kind,
                    label=current_target.label,
                    text=replacement_text,
                    attrs=current_target.attrs,
                    children=current_target.children,
                )
                outcome = replace_at_witnessed(
                    current,
                    target_path,
                    replaced,
                    op_id=operation.op_id,
                    helper="lawvm.korea.replay.quoted_deletion",
                )
                if outcome.audit.audit_status == "violation":
                    findings.append(
                        _finding(
                            "kr.replay.tree_write_audit_violation",
                            "shared tree-op write receipt did not cover the observed mutation",
                            snippet=str(outcome.audit),
                        )
                    )
                    break
                current = outcome.tree
                applied_operations.append(operation)
                if dot_variant:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_replacement.dot_variant.v1",
                            "quoted deletion matched one exact span after middle-dot transport normalization",
                            snippet=claim.deleted_text,
                            blocking=False,
                        )
                    )
                if list_separator_variant:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_replacement.list_separator_transport.v1",
                            "quoted deletion matched one ordered list after separator transport normalization",
                            snippet=claim.deleted_text,
                            blocking=False,
                        )
                    )
                if form_prefix_variant_used:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_replacement.form_prefix_transport.v1",
                            "quoted deletion matched after omission of the 별지 form-reference prefix",
                            snippet=claim.deleted_text,
                            blocking=False,
                        )
                    )
                if whitespace_variant_used:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_replacement.whitespace_transport.v1",
                            "quoted deletion matched one exact span after whitespace transport normalization",
                            snippet=claim.deleted_text,
                            blocking=False,
                        )
                    )
                continue
    elif isinstance(claim, KoreanQuotedInsertionGroupClaim):
        if not findings:
            operation_index = 0
            for target_path in target_paths:
                for insertion in claim.insertions:
                    operation = operations[operation_index]
                    operation_index += 1
                    target_path = operation.target.path
                    try:
                        current_target = resolve_required(current, target_path)
                    except (MissingPathError, AmbiguousLookupError) as exc:
                        findings.append(
                            _finding(
                                "kr.replay.replayed_target_unresolved",
                                "typed insertion-group target disappeared or became ambiguous during the operation fold",
                                snippet=f"{target_path}: {exc}",
                            )
                        )
                        break
                    variant = _replace_quoted_insertion_text(
                        current_target.text,
                        insertion.anchor_text,
                        insertion.insertion_text,
                        placement=insertion.placement,
                    )
                    if variant is None:
                        count = current_target.text.count(insertion.anchor_text)
                        findings.append(
                            _finding(
                                "kr.replay.old_text_cardinality",
                                f"typed insertion-group anchor occurs {count} times at the target; expected exactly one",
                                snippet=insertion.anchor_text,
                            )
                        )
                        break
                    replacement_text = variant.text
                    dot_variant = variant.dot_variant
                    separator_cleanup = variant.separator_cleanup
                    whitespace_variant = variant.whitespace_variant
                    list_separator_variant = variant.list_separator_variant
                    boundary_whitespace_variant = variant.boundary_whitespace_variant
                    replaced = IRNode(
                        kind=current_target.kind,
                        label=current_target.label,
                        text=replacement_text,
                        attrs=current_target.attrs,
                        children=current_target.children,
                    )
                    outcome = replace_at_witnessed(
                        current,
                        target_path,
                        replaced,
                        op_id=operation.op_id,
                        helper="lawvm.korea.replay.quoted_insertion_group",
                    )
                    if outcome.audit.audit_status == "violation":
                        findings.append(
                            _finding(
                                "kr.replay.tree_write_audit_violation",
                                "shared tree-op write receipt did not cover the observed mutation",
                                snippet=str(outcome.audit),
                            )
                        )
                        break
                    current = outcome.tree
                    applied_operations.append(operation)
                    if dot_variant:
                        findings.append(
                            _finding(
                                "kr.replay.quoted_replacement.dot_variant.v1",
                                "quoted insertion-group anchor matched after middle-dot transport normalization",
                                snippet=insertion.anchor_text,
                                blocking=False,
                            )
                        )
                    if whitespace_variant:
                        findings.append(
                            _finding(
                                "kr.replay.quoted_insertion.whitespace_transport.v1",
                                "typed insertion-group anchor matched after bounded whitespace transport normalization",
                                snippet=insertion.anchor_text,
                                blocking=False,
                            )
                        )
                    if list_separator_variant:
                        findings.append(
                            _finding(
                                "kr.replay.quoted_insertion.list_separator_transport.v1",
                                "typed insertion-group payload matched the observed neighboring list separator",
                                snippet=insertion.anchor_text,
                                blocking=False,
                            )
                        )
                    if boundary_whitespace_variant:
                        findings.append(
                            _finding(
                                "kr.replay.quoted_insertion.boundary_whitespace_transport.v1",
                                "typed insertion-group payload preserved the observed word boundary after an anchor",
                                snippet=insertion.anchor_text,
                                blocking=False,
                            )
                        )
                    if separator_cleanup:
                        findings.append(
                            _finding(
                                "kr.replay.quoted_insertion.trailing_separator.v1",
                                "quoted insertion retained one typed list separator after a trailing-dot anchor",
                                snippet=insertion.anchor_text,
                                blocking=False,
                            )
                        )
                for replacement in claim.continuation_replacements:
                    operation = operations[operation_index]
                    operation_index += 1
                    target_path = operation.target.path
                    try:
                        current_target = resolve_required(current, target_path)
                    except (MissingPathError, AmbiguousLookupError) as exc:
                        findings.append(
                            _finding(
                                "kr.replay.replayed_target_unresolved",
                                "mixed continuation replacement target disappeared or became ambiguous during the operation fold",
                                snippet=f"{target_path}: {exc}",
                            )
                        )
                        break
                    count = _surface_occurrence_count(
                        current_target.text,
                        replacement.old_text,
                    )
                    if count != 1:
                        findings.append(
                            _finding(
                                "kr.replay.old_text_cardinality",
                                f"mixed continuation replacement anchor occurs {count} times at the target; expected exactly one",
                                snippet=replacement.old_text,
                            )
                        )
                        break
                    payload_variant = _replace_dot_payload_variant_text(
                        current_target.text,
                        replacement.old_text,
                        replacement.new_text,
                    )
                    if payload_variant is not None:
                        replacement_text, _ = payload_variant
                        findings.append(
                            _finding(
                                "kr.replay.quoted_replacement.mixed_continuation.dot_payload_transport.v1",
                                "mixed continuation replacement adopted the observed neighboring middle-dot spelling",
                                snippet=replacement.old_text,
                                blocking=False,
                            )
                        )
                    else:
                        replacement_text = _replace_surface_occurrences(
                            current_target.text,
                            replacement.old_text,
                            replacement.new_text,
                            replace_all=False,
                        )
                    replaced = IRNode(
                        kind=current_target.kind,
                        label=current_target.label,
                        text=replacement_text,
                        attrs=current_target.attrs,
                        children=current_target.children,
                    )
                    outcome = replace_at_witnessed(
                        current,
                        target_path,
                        replaced,
                        op_id=operation.op_id,
                        helper="lawvm.korea.replay.quoted_replacement.mixed_continuation",
                    )
                    if outcome.audit.audit_status == "violation":
                        findings.append(
                            _finding(
                                "kr.replay.tree_write_audit_violation",
                                "shared tree-op write receipt did not cover the observed mutation",
                                snippet=str(outcome.audit),
                            )
                        )
                        break
                    current = outcome.tree
                    applied_operations.append(operation)
                if any(finding.blocking for finding in findings):
                    break
    elif isinstance(claim, KoreanQuotedInsertionClaim):
        if not findings:
            for operation in operations:
                target_path = operation.target.path
                try:
                    current_target = resolve_required(current, target_path)
                except (MissingPathError, AmbiguousLookupError) as exc:
                    findings.append(
                        _finding(
                            "kr.replay.replayed_target_unresolved",
                            "typed insertion target disappeared or became ambiguous during the operation fold",
                            snippet=f"{target_path}: {exc}",
                        )
                    )
                    break
                variant = _replace_quoted_insertion_text(
                    current_target.text,
                    claim.anchor_text,
                    claim.insertion_text,
                    placement=claim.placement,
                )
                if variant is None:
                    count = current_target.text.count(claim.anchor_text)
                    findings.append(
                        _finding(
                            "kr.replay.old_text_cardinality",
                            f"typed insertion anchor occurs {count} times at the target; expected exactly one",
                            snippet=claim.anchor_text,
                        )
                    )
                    break
                replacement_text = variant.text
                dot_variant = variant.dot_variant
                separator_cleanup = variant.separator_cleanup
                whitespace_variant = variant.whitespace_variant
                list_separator_variant = variant.list_separator_variant
                boundary_whitespace_variant = variant.boundary_whitespace_variant
                replaced = IRNode(
                    kind=current_target.kind,
                    label=current_target.label,
                    text=replacement_text,
                    attrs=current_target.attrs,
                    children=current_target.children,
                )
                outcome = replace_at_witnessed(
                    current,
                    target_path,
                    replaced,
                    op_id=operation.op_id,
                    helper="lawvm.korea.replay.quoted_insertion",
                )
                if outcome.audit.audit_status == "violation":
                    findings.append(
                        _finding(
                            "kr.replay.tree_write_audit_violation",
                            "shared tree-op write receipt did not cover the observed mutation",
                            snippet=str(outcome.audit),
                        )
                    )
                    break
                current = outcome.tree
                applied_operations.append(operation)
                if dot_variant:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_replacement.dot_variant.v1",
                            "quoted insertion anchor matched after middle-dot transport normalization",
                            snippet=claim.anchor_text,
                            blocking=False,
                        )
                    )
                if whitespace_variant:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_insertion.whitespace_transport.v1",
                            "typed insertion anchor matched after bounded whitespace transport normalization",
                            snippet=claim.anchor_text,
                            blocking=False,
                        )
                    )
                if list_separator_variant:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_insertion.list_separator_transport.v1",
                            "typed insertion payload matched the observed neighboring list separator",
                            snippet=claim.anchor_text,
                            blocking=False,
                        )
                    )
                if boundary_whitespace_variant:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_insertion.boundary_whitespace_transport.v1",
                            "typed insertion payload preserved the observed word boundary after an anchor",
                            snippet=claim.anchor_text,
                            blocking=False,
                        )
                    )
                if separator_cleanup:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_insertion.trailing_separator.v1",
                            "quoted insertion retained one typed list separator after a trailing-dot anchor",
                            snippet=claim.anchor_text,
                            blocking=False,
                        )
                    )
    else:
        for target_path in target_paths:
            for replacement in claim.replacements:
                operation = operations[operation_index]
                operation_index += 1
                target_path = operation.target.path
                dot_variant = False
                payload_dot_variant = False
                list_separator_variant = False
                form_prefix_variant_used = False
                whitespace_variant_used = False
                heading_facet = False
                heading_whitespace_variant = False
                try:
                    current_target = resolve_required(current, target_path)
                except (MissingPathError, AmbiguousLookupError) as exc:
                    findings.append(
                        _finding(
                            "kr.replay.replayed_target_unresolved",
                            "typed replay target disappeared or became ambiguous during the operation fold",
                            snippet=f"{target_path}: {exc}",
                        )
                    )
                    break
                observed_post_path = (
                    post_target_paths[0]
                    if len(post_target_paths) == 1
                    else target_path
                )
                observed_post_target = _resolve_optional(post_ir, observed_post_path)
                observed_post_text = (
                    observed_post_target.text if observed_post_target is not None else None
                )
                count = (
                    current_target.text.count(replacement.old_text)
                    if claim.replace_all_occurrences
                    else _surface_occurrence_count(
                        current_target.text,
                        replacement.old_text,
                    )
                )
                boundary_resolved = (
                    not claim.replace_all_occurrences
                    and current_target.text.count(replacement.old_text) != count
                )
                if claim.rule_id == "kr.replay.heading_replacement.v1":
                    heading_variant = _replace_heading_facet_text(
                        current_target.text,
                        replacement.old_text,
                        replacement.new_text,
                    )
                    if heading_variant is None:
                        findings.append(
                            _finding(
                                "kr.replay.heading_replacement.facet_cardinality",
                                "typed heading replacement did not resolve exactly one title-facet span",
                                snippet=replacement.old_text,
                            )
                        )
                        break
                    replacement_text = heading_variant.text
                    dot_variant = heading_variant.dot_variant
                    heading_whitespace_variant = heading_variant.whitespace_variant
                    heading_facet = True
                elif claim.replace_all_occurrences:
                    if count < 1:
                        findings.append(
                            _finding(
                                "kr.replay.old_text_cardinality",
                                "typed each-occurrence replacement found no old text at the target",
                                snippet=replacement.old_text,
                            )
                        )
                        break
                    replacement_text = _replace_surface_occurrences(
                        current_target.text,
                        replacement.old_text,
                        replacement.new_text,
                        replace_all=True,
                    )
                else:
                    if count != 1:
                        variant = (
                            _replace_dot_variant_text(
                                current_target.text,
                                replacement.old_text,
                                replacement.new_text,
                            )
                            if _allows_dot_variant_normalization(claim.rule_id)
                            else None
                        )
                        if variant is None:
                            list_variant = (
                                _replace_list_separator_variant_text(
                                    current_target.text,
                                    replacement.old_text,
                                    replacement.new_text,
                                )
                                if _allows_list_separator_normalization(claim.rule_id)
                                else None
                            )
                            if list_variant is not None:
                                replacement_text, _ = list_variant
                                list_separator_variant = True
                            else:
                                comma_variant = (
                                    _replace_comma_conjunction_variant_text(
                                        current_target.text,
                                        replacement.old_text,
                                        replacement.new_text,
                                    )
                                    if _allows_comma_conjunction_normalization(claim.rule_id)
                                    else None
                                )
                                if comma_variant is not None:
                                    replacement_text, _ = comma_variant
                                    list_separator_variant = False
                                    findings.append(
                                        _finding(
                                            "kr.replay.quoted_replacement.comma_conjunction_transport.v1",
                                            "quoted replacement matched after comma-before-conjunction transport normalization",
                                            snippet=replacement.old_text,
                                            blocking=False,
                                        )
                                    )
                                else:
                                    form_prefix_variant = (
                                        _replace_form_prefix_variant_text(
                                            current_target.text,
                                            replacement.old_text,
                                            replacement.new_text,
                                        )
                                        if _allows_form_prefix_normalization(claim.rule_id)
                                        else None
                                    )
                                    if form_prefix_variant is not None:
                                        replacement_text, _ = form_prefix_variant
                                        form_prefix_variant_used = True
                                    else:
                                        whitespace_variant = (
                                            _replace_whitespace_variant_text(
                                                current_target.text,
                                                replacement.old_text,
                                                replacement.new_text,
                                            )
                                            if _allows_whitespace_normalization(claim.rule_id)
                                            else None
                                        )
                                        if whitespace_variant is not None:
                                            replacement_text, _ = whitespace_variant
                                            whitespace_variant_used = True
                                        else:
                                            findings.append(
                                                _finding(
                                                    "kr.replay.old_text_cardinality",
                                                    f"typed old text occurs {count} times at the target; expected exactly one",
                                                    snippet=replacement.old_text,
                                                )
                                            )
                                            break
                        else:
                            replacement_text, dot_variant = variant
                    else:
                        payload_variant = _replace_dot_payload_variant_from_post(
                            current_target.text,
                            observed_post_text,
                            replacement.old_text,
                            replacement.new_text,
                        )
                        if payload_variant is None:
                            payload_variant = _replace_dot_payload_variant_text(
                                current_target.text,
                                replacement.old_text,
                                replacement.new_text,
                            )
                        if payload_variant is not None:
                            replacement_text, _ = payload_variant
                            payload_dot_variant = True
                        else:
                            replacement_text = _replace_surface_occurrences(
                                current_target.text,
                                replacement.old_text,
                                replacement.new_text,
                                replace_all=False,
                            )
                replaced = IRNode(
                    kind=current_target.kind,
                    label=current_target.label,
                    text=replacement_text,
                    attrs=current_target.attrs,
                    children=current_target.children,
                )
                outcome = replace_at_witnessed(
                    current,
                    target_path,
                    replaced,
                    op_id=operation.op_id,
                    helper="lawvm.korea.replay.quoted_replacement",
                )
                if outcome.audit.audit_status == "violation":
                    findings.append(
                        _finding(
                            "kr.replay.tree_write_audit_violation",
                            "shared tree-op write receipt did not cover the observed mutation",
                            snippet=str(outcome.audit),
                        )
                    )
                    break
                current = outcome.tree
                applied_operations.append(operation)
                if heading_facet:
                    findings.append(
                        _finding(
                            "kr.replay.heading_replacement.facet.v1",
                            "typed heading replacement was confined to the article title facet",
                            snippet=replacement.old_text,
                            blocking=False,
                        )
                    )
                if heading_whitespace_variant:
                    findings.append(
                        _finding(
                            "kr.replay.heading_replacement.facet_whitespace_transport.v1",
                            "typed heading replacement matched one title-facet span after whitespace transport normalization",
                            snippet=replacement.old_text,
                            blocking=False,
                        )
                    )
                if dot_variant:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_replacement.dot_variant.v1",
                            "quoted replacement matched one exact span after middle-dot transport normalization",
                            snippet=replacement.old_text,
                            blocking=False,
                        )
                    )
                if payload_dot_variant:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_replacement.dot_payload_transport.v1",
                            "typed replacement adopted the observed middle-dot spelling for a newly dotted payload",
                            snippet=replacement.old_text,
                            blocking=False,
                        )
                    )
                if list_separator_variant:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_replacement.list_separator_transport.v1",
                            "quoted replacement matched one ordered list after separator transport normalization",
                            snippet=replacement.old_text,
                            blocking=False,
                        )
                    )
                if form_prefix_variant_used:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_replacement.form_prefix_transport.v1",
                            "quoted replacement matched after omission of the 별지 form-reference prefix",
                            snippet=replacement.old_text,
                            blocking=False,
                        )
                    )
                if whitespace_variant_used:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_replacement.whitespace_transport.v1",
                            "quoted replacement matched one exact span after whitespace transport normalization",
                            snippet=replacement.old_text,
                            blocking=False,
                        )
                    )
                if boundary_resolved:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_replacement.surface_boundary.v1",
                            "typed quoted text matched one standalone Korean span after lexical-boundary resolution",
                            snippet=replacement.old_text,
                            blocking=False,
                        )
                    )
            for deleted_text in claim.continuation_deletions:
                if any(finding.blocking for finding in findings):
                    break
                operation = operations[operation_index]
                operation_index += 1
                target_path = operation.target.path
                try:
                    current_target = resolve_required(current, target_path)
                except (MissingPathError, AmbiguousLookupError) as exc:
                    findings.append(
                        _finding(
                            "kr.replay.replayed_target_unresolved",
                            "typed continuation deletion target disappeared or became ambiguous during the operation fold",
                            snippet=f"{target_path}: {exc}",
                        )
                    )
                    break
                count = _surface_occurrence_count(
                    current_target.text,
                    deleted_text,
                )
                if count != 1:
                    findings.append(
                        _finding(
                            "kr.replay.old_text_cardinality",
                            f"typed continuation deletion text occurs {count} times at the target; expected exactly one",
                            snippet=deleted_text,
                        )
                    )
                    break
                replacement_text, separator_cleanup = _continuation_deletion_text(
                    current_target.text,
                    deleted_text,
                )
                replaced = IRNode(
                    kind=current_target.kind,
                    label=current_target.label,
                    text=replacement_text,
                    attrs=current_target.attrs,
                    children=current_target.children,
                )
                outcome = replace_at_witnessed(
                    current,
                    target_path,
                    replaced,
                    op_id=operation.op_id,
                    helper="lawvm.korea.replay.quoted_replacement.continuation_deletion",
                )
                if outcome.audit.audit_status == "violation":
                    findings.append(
                        _finding(
                            "kr.replay.tree_write_audit_violation",
                            "shared tree-op write receipt did not cover the continuation deletion",
                            snippet=str(outcome.audit),
                        )
                    )
                    break
                current = outcome.tree
                applied_operations.append(operation)
                if separator_cleanup:
                    findings.append(
                        _finding(
                            "kr.replay.quoted_replacement.continuation_deletion.list_separator_cleanup.v1",
                            "one list separator adjacent to a typed continuation deletion was retained",
                            snippet=deleted_text,
                            blocking=False,
                        )
                    )
            if (
                isinstance(claim, KoreanQuotedReplacementClaim)
                and claim.continuation_renumber is not None
                and not any(
                finding.blocking for finding in findings
                )
            ):
                if operation_index >= len(operations):
                    findings.append(
                        _finding(
                            "kr.replay.renumber.operation_missing",
                            "typed quoted renumber claim lowered without a renumber operation",
                            snippet=claim.clause_text,
                        )
                    )
                else:
                    operation = operations[operation_index]
                    operation_index += 1
                    current, renumber_finding = _apply_korean_batch_operation(
                        current,
                        operation,
                    )
                    if renumber_finding is not None:
                        findings.append(renumber_finding)
                    if renumber_finding is None or not renumber_finding.blocking:
                        applied_operations.append(operation)
            if any(finding.blocking for finding in findings):
                break
    replayed_targets: tuple[IRNode, ...] = ()
    try:
        if isinstance(
            claim,
            (
                KoreanArticleInsertionClaim,
                KoreanArticleInsertionGroupClaim,
                KoreanScopedInsertionClaim,
                KoreanScopedInsertionGroupClaim,
            ),
        ):
            replayed_targets = tuple(resolve_required(current, path) for path in post_target_paths)
            target_digests = tuple(
                KoreanReplayTargetDigest(
                    address=claim_target.address(),
                    pre_sha256="",
                    replayed_sha256=structural_subtree_hash(replayed_target),
                    post_sha256=structural_subtree_hash(post_target),
                )
                for claim_target, replayed_target, post_target in zip(
                    claim.targets, replayed_targets, post_targets, strict=True
                )
            )
        elif isinstance(claim, (KoreanArticleRepealClaim, KoreanScopedRepealClaim)):
            target_digests = tuple(
                KoreanReplayTargetDigest(
                    address=claim_target.address(),
                    pre_sha256=structural_subtree_hash(pre_target),
                    replayed_sha256="",
                    post_sha256="",
                )
                for claim_target, pre_target in zip(claim.targets, pre_targets, strict=True)
            )
        else:
            replayed_targets = tuple(resolve_required(current, path) for path in post_target_paths)
            target_digests = tuple(
                KoreanReplayTargetDigest(
                    address=(
                        claim.continuation_renumber.destination.address()
                        if isinstance(claim, KoreanQuotedReplacementClaim)
                        and claim.continuation_renumber is not None
                        and claim_target == claim.continuation_renumber.source
                        else claim_target.address()
                    ),
                    pre_sha256=structural_subtree_hash(pre_target),
                    replayed_sha256=structural_subtree_hash(replayed_target),
                    post_sha256=structural_subtree_hash(post_target),
                )
                for claim_target, pre_target, replayed_target, post_target in zip(
                    claim.targets, pre_targets, replayed_targets, post_targets, strict=True
                )
            )
    except (MissingPathError, AmbiguousLookupError) as exc:
        findings.append(
            _finding(
                "kr.replay.replayed_target_unresolved",
                "typed replay did not produce a uniquely resolvable target for its digest account",
                snippet=f"{target_paths}: {exc}",
            )
        )
        fallback_digests: list[KoreanReplayTargetDigest] = []
        for index, claim_target in enumerate(claim.targets):
            pre_sha256 = (
                structural_subtree_hash(pre_targets[index])
                if index < len(pre_targets)
                else ""
            )
            post_sha256 = (
                structural_subtree_hash(post_targets[index])
                if index < len(post_targets)
                else ""
            )
            fallback_digests.append(
                KoreanReplayTargetDigest(
                    address=claim_target.address(),
                    pre_sha256=pre_sha256,
                    replayed_sha256="",
                    post_sha256=post_sha256,
                )
            )
        target_digests = tuple(fallback_digests)
    first_digest = target_digests[0]
    pre_target_hash = first_digest.pre_sha256
    replayed_target_hash = first_digest.replayed_sha256
    post_target_hash = first_digest.post_sha256
    target_exact = all(digest.exact for digest in target_digests)
    if (
        not target_exact
        and isinstance(claim, KoreanQuotedReplacementClaim)
        and claim.rule_id == "kr.replay.heading_replacement.v1"
        and len(replayed_targets) == len(post_targets)
        and replayed_targets
    ):
        heading_facet_exact = all(
            (replayed_heading := _heading_facet_projection_text(replayed_target.text)) is not None
            and replayed_heading == _heading_facet_projection_text(post_target.text)
            for replayed_target, post_target in zip(replayed_targets, post_targets, strict=True)
        )
        if heading_facet_exact:
            target_exact = True
            findings.append(
                _finding(
                    "kr.replay.heading_replacement.facet_target_exact.v1",
                    "typed heading facet matches the post snapshot while body and editorial annotations remain outside the heading operation",
                    snippet=str(target),
                    blocking=False,
                )
            )
            if any(
                _heading_facet_has_editorial_marker(post_target.text)
                and not _heading_facet_has_editorial_marker(replayed_target.text)
                for replayed_target, post_target in zip(
                    replayed_targets,
                    post_targets,
                    strict=True,
                )
            ):
                findings.append(
                    _finding(
                        "kr.replay.heading_replacement.editorial_marker_transport.v1",
                        "the post heading carries a bounded editorial <개정 ...> marker outside the typed heading replacement span",
                        snippet=str(target),
                        blocking=False,
                    )
                )
    replayed_root = structural_subtree_hash(current)
    comparison_post_root = structural_subtree_hash(post_replay_ir)
    blocking_findings = any(finding.blocking for finding in findings)
    if not blocking_findings and replayed_root == comparison_post_root:
        replay_status = KoreanReplayStatus.EXACT
    elif not blocking_findings and target_exact:
        replay_status = KoreanReplayStatus.TARGET_EXACT
        findings.append(
            _finding(
                "kr.replay.post_state_other_operations",
                "typed target replay is exact, but the post snapshot contains other changes",
                snippet=str(target),
                blocking=False,
            )
        )
    elif blocking_findings:
        replay_status = KoreanReplayStatus.BLOCKED
    else:
        replay_status = KoreanReplayStatus.DIVERGENT
        findings.append(
            _finding(
                "kr.replay.post_state_divergence",
                "typed replay root does not equal the post-observed root",
                snippet=str(target),
            )
        )
    pre_hashes = _hash_map(pre_ir)
    replay_hashes = _hash_map(current)
    changed = tuple(
        sorted(
            path
            for path in set(pre_hashes) | set(replay_hashes)
            if pre_hashes.get(path) != replay_hashes.get(path)
        )
    )
    if pre_state.blocking or post_state.blocking:
        findings.append(
            _finding(
                "kr.replay.source_state_blocking_residual",
                "pre/post observed source carries blocking parser residuals",
                snippet=post_state.source_locator,
            )
        )
    if gazette_witness is None:
        findings.append(
            _finding(
                "kr.replay.gazette_witness_missing",
                "exact replay has no independent Gazette source locator",
                snippet=post_state.source_locator,
            )
        )
    if chain_witness is None:
        findings.append(
            _finding(
                "kr.replay.revision_chain_witness_missing",
                "pre/post revision adjacency has no independent history witness",
                snippet=post_state.source_locator,
            )
        )
    strict_status = (
        KoreanStrictStatus.EXACT
        if replay_status is KoreanReplayStatus.EXACT and not any(finding.blocking for finding in findings)
        else KoreanStrictStatus.BLOCKED
    )
    return KoreanReplayAccount(
        source_locator=post_state.source_locator,
        pre_locator=pre_state.source_locator,
        post_locator=post_state.source_locator,
        replay_status=replay_status,
        strict_status=strict_status,
        target=target,
        operations=operations,
        applied_operations=tuple(applied_operations),
        changed_paths=changed,
        pre_root_sha256=pre_root,
        replayed_root_sha256=replayed_root,
        post_root_sha256=post_root,
        pre_target_sha256=pre_target_hash,
        replayed_target_sha256=replayed_target_hash,
        post_target_sha256=post_target_hash,
        target_exact=target_exact,
        findings=tuple(findings),
        claim=claim,
        gazette_witness=gazette_witness,
        chain_witness=chain_witness,
        target_digests=target_digests,
        migration_events=_migration_events_for_operations(
            tuple(applied_operations), post_state
        ),
    )


def korean_replay_manifest_bytes(account: KoreanReplayAccount) -> bytes:
    return json.dumps(
        account.to_jsonable(), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _mst_from_locator(locator: str) -> str | None:
    if _DETAIL_LOCATOR_RE.fullmatch(locator) is None:
        return None
    return locator.rsplit("/", 1)[-1][:-4]


def main(args: Namespace) -> None:
    """CLI entry point for one bounded Korea replay candidate."""

    from farchive import Farchive

    db_path = Path(str(args.db))
    if not db_path.exists():
        print(f"error: Korean farchive does not exist: {db_path}", file=sys.stderr)
        raise SystemExit(2)
    pre_locator = str(args.pre_locator)
    post_locator = str(args.post_locator)
    archive = Farchive(db_path, readonly=True)
    gazette_witness: KoreanGazetteWitness | None = None
    chain_witness: KoreanRevisionChainWitness | None = None
    try:
        pre_state = observe_korean_archive_locator(
            archive, pre_locator, mst=_mst_from_locator(pre_locator)
        )
        post_state = observe_korean_archive_locator(
            archive, post_locator, mst=_mst_from_locator(post_locator)
        )
        gazette_locator = str(args.gazette_locator)
        if gazette_locator:
            gazette_raw = archive.get(gazette_locator)
            if gazette_raw:
                gazette_witness = KoreanGazetteWitness(
                    locator=gazette_locator,
                    sha256=hashlib.sha256(gazette_raw).hexdigest(),
                    byte_length=len(gazette_raw),
                )
        history_locator = str(args.history_locator)
        if history_locator:
            history_raw = archive.get(history_locator)
            if history_raw:
                chain_witness = KoreanRevisionChainWitness(
                    pre_locator=pre_locator,
                    post_locator=post_locator,
                    history_locator=history_locator,
                    sha256=hashlib.sha256(history_raw).hexdigest(),
                    byte_length=len(history_raw),
                )
    finally:
        archive.close()
    parsed = parse_korean_quoted_replacement(post_state.amendment_text)
    if parsed.claim is None:
        account = KoreanReplayAccount(
            source_locator=post_locator,
            pre_locator=pre_locator,
            post_locator=post_locator,
            replay_status=KoreanReplayStatus.UNRESOLVED,
            strict_status=KoreanStrictStatus.BLOCKED,
            target=None,
            operations=(),
            applied_operations=(),
            changed_paths=(),
            pre_root_sha256="",
            replayed_root_sha256="",
            post_root_sha256="",
            pre_target_sha256="",
            replayed_target_sha256="",
            post_target_sha256="",
            target_exact=False,
            findings=parsed.findings,
            claim=None,
            gazette_witness=gazette_witness,
            chain_witness=chain_witness,
        )
    else:
        account = replay_korean_quoted_replacement(
            pre_state,
            post_state,
            parsed.claim,
            gazette_witness=gazette_witness,
            chain_witness=chain_witness,
        )
    if bool(args.store_manifest):
        from farchive import Farchive as WritableFarchive

        run_id = str(args.run_id) or datetime.now(UTC).strftime("kr-replay-%Y%m%dT%H%M%SZ")
        writable = WritableFarchive(db_path, readonly=False)
        try:
            writable.store(
                f"kr://runs/{run_id}/korean-replay.json",
                korean_replay_manifest_bytes(account),
                observed_at=datetime.now(UTC),
                storage_class="json",
                series_key="kr://runs/korean-replay",
                metadata={
                    "schema": "lawvm.kr.replay_account.v1",
                    "run_id": run_id,
                    "authority": "conditional_replay_candidate",
                    "replay_authorized": False,
                },
            )
        finally:
            writable.close()
    if bool(args.json):
        print(json.dumps(account.to_jsonable(), ensure_ascii=False, sort_keys=True))
    else:
        for key, value in account.as_summary().items():
            print(f"{key}={value}")
        for finding in account.findings:
            print(
                f"kr-replay finding={finding.code} blocking={str(finding.blocking).lower()} "
                f"reason={finding.message}"
            )
    if account.replay_status is not KoreanReplayStatus.EXACT or account.strict_status is KoreanStrictStatus.BLOCKED:
        raise SystemExit(1)


__all__ = [
    "KoreanBatchReplayAccount",
    "KoreanGazetteWitness",
    "KoreanArticleInsertionClaim",
    "KoreanArticleInsertionGroupClaim",
    "KoreanArticleRepealClaim",
    "KoreanArticleReplacementClaim",
    "KoreanArticleReplacementGroupClaim",
    "KoreanQuotedDeletionClaim",
    "KoreanQuotedInsertionClaim",
    "KoreanQuotedInsertion",
    "KoreanQuotedInsertionGroupClaim",
    "KoreanScopedRepealClaim",
    "KoreanScopedReplacementClaim",
    "KoreanScopedReplacementGroupClaim",
    "KoreanScopedInsertionClaim",
    "KoreanScopedInsertionGroupClaim",
    "KoreanQuotedReplacement",
    "KoreanQuotedReplacementClaim",
    "KoreanQuotedTarget",
    "KoreanQuotedTargetSet",
    "KoreanReplayAccount",
    "KoreanReplayBatchParseResult",
    "KoreanReplayFinding",
    "KoreanReplayClaim",
    "KoreanReplayParseResult",
    "KoreanReplayTargetDigest",
    "KoreanReplayStatus",
    "KoreanRevisionChainWitness",
    "KoreanStrictStatus",
    "KoreanTargetDistribution",
    "korean_replay_manifest_bytes",
    "main",
    "parse_korean_quoted_replacement",
    "parse_korean_quoted_replacement_batch",
    "replay_korean_claim_batch",
    "replay_korean_quoted_replacement",
]
